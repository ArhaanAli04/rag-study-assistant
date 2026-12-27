"""python -m eval.golden check      the golden set against the indexed eval corpus (pages exist, single_doc
                                   items stay in their file, nothing copies 8+ words from its pages)
python -m eval.golden sheet      the owner's review sheet: datasets/golden_v1.sheet.md (gitignored)
python -m eval.golden run --config baseline [--replicas N] [--ids gs-01,gs-02] [--label …] [--force]
                                 answer and judge the set: results/{date}-golden-{config}[-label].{json,md}
python -m eval.golden run --langfuse …   the same run, also synced to the rag-dev dataset golden_v1 and recorded
                                 as a Langfuse experiment `{config}-{commit}[-label]` (keys from .env)
python -m eval.golden run --fail-on-gate …   exit 3 when the run is below the absolute gate, 2 when an item has no
                                 verdict (weekly-golden.yml)
python -m eval.golden plan --config … [--replicas N] [--ids …]
                                 the Gemini calls and Langfuse units a run would cost, from the caches (no call,
                                 except a rerank config's rankings: they shape the prompts, and the run reuses them)
python -m eval.golden retrieval --config … [--fresh-rerank] [--against <results.json>]
                                 rankings and the reranker's cost per chat turn only: no answers, no judge
python -m eval.golden sync       upsert the dataset into this shell's Langfuse project (no Gemini key needed)
python -m eval.golden render <results.json>    re-aggregate and re-render a run from its stored passes (no calls)
python -m eval.golden spotcheck <results.json>
                                 the owner's cov-v1 spot check: 10 items with every point's verdicts and the
                                 answer, datasets/golden_v1.coverage-spotcheck.sheet.md (gitignored)

Run from backend/ with EVAL_DATABASE_URL set. check, sheet and spotcheck read what is already indexed or
written: no Gemini key, no API call. run needs GEMINI_API_KEY = the eval project's key (the key guard refuses
.env's production key) and spends its free tier: 40 answers + 3 judge calls per item and pass.
"""
import argparse
import datetime
import json
import logging
import random
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Sequence

from app.core.config import settings
from app.core.gemini import build_gemini_client
from app.core.tracing import NOOP_TRACER, Tracer, build_tracer
from eval.generation.answer_cache import ResultCache
from eval.generation.judge import DEFAULT_JUDGE_MODEL
from eval.generation.runner import build_context
from eval.golden import experiment
from eval.golden.dataset import DEFAULT_PATH, GoldenItem, load_items, problems_against_corpus
from eval.golden.retrieval_run import run_retrieval, write_retrieval
from eval.golden.runner import GoldenContext, GoldenRun, judged_question, rerender, result_paths, run, write_results
from eval.retrieval.configs import CONFIGS
from eval.retrieval.corpus import SINGLE_DOC_FILE, index_corpus, indexed_page_texts, sha256_of
from eval.retrieval.database import eval_session_factory
from eval.retrieval.embedding_cache import CachedEmbeddingService
from eval.retrieval.key_guard import assert_eval_key
from eval.retrieval.generate_questions import DailyQuotaExhausted
from eval.retrieval.metrics import PageKey
from eval.retrieval.rate_limit import EMBEDDING_RPM, EMBEDDING_TPM, GENERATION_RPM, RateLimiter
from eval.retrieval.reranking import CachedReranker
from eval.retrieval.runner import RESULTS_DIR

logger = logging.getLogger("eval.golden")

# Not 1: that is also a crash's exit code, and the weekly job reports them differently.
EXIT_INCOMPLETE = 2
EXIT_BELOW_GATE = 3

PAGE_EXCERPT_CHARS = 1500
# Header and footer lines of the course files name people and an institution (a lab write-up's
# name / batch / roll-number block, a lecturer's footer on every slide). The sheet quotes pages, and
# nothing personal goes into it (owner, Day 26), so such lines are dropped by shape, never by name.
PERSONAL_LINE = re.compile(
    r"^\s*(name|roll\s*no|batch|sem|date|subject)\s*:|college|university|institute|department of|^\s*dr\.\s",
    re.IGNORECASE,
)
REDACTED = "[personal header line removed]"


def redact(text: str) -> str:
    return "\n".join(REDACTED if PERSONAL_LINE.search(line) else line for line in text.splitlines())

SHEET_HEADER = """# Golden set review — {name}

{n} items. For each one, check: **(1)** the question is worded like a student would ask it and copies no
sentence from the pages; **(2)** the labelled pages really answer it (negatives: nothing in scope does);
**(3)** the expected points are what a good answer must say, all supported by those pages, none missing,
none optional; **(4)** the mode and scope fit. Scripted history (earlier turns) is fixed text every run
sees, so it must be correct too.

Reply in chat, one line per item you want changed: `gs-NN: ok` is the default and needn't be written;
`gs-NN: <change>` (reword, add / drop a point, a page) or `gs-NN: drop`. I apply them, re-run
`python -m eval.golden check`, and the set is released as golden_v1 (never edited after its first run).

Mix: {mix}

"""


def _mix(items: Sequence[GoldenItem]) -> str:
    parts = []
    for name, values in (
        ("type", [i.type for i in items]), ("mode", [i.mode for i in items]),
        ("scope", [i.scope for i in items]), ("source", [i.source for i in items]),
        ("multi-turn", ["yes" if i.history else "no" for i in items]),
        ("file", [r.file_name for i in items for r in i.relevant[:1]]),
    ):
        parts.append(f"{name} " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(values).items())))
    return "; ".join(parts)


def render_sheet(name: str, items: Sequence[GoldenItem], page_texts: Dict[PageKey, str]) -> str:
    lines = [SHEET_HEADER.format(name=name, n=len(items), mix=_mix(items))]
    for item in items:
        lines += [
            f"## {item.id} — {item.type}, {item.mode}, scope {item.scope}, source {item.source}"
            + ("" if item.retrieval_scored else ", retrieval not scored"),
            "",
        ]
        for number, turn in enumerate(item.history, start=1):
            lines += [f"> **Turn {number}, student:** {turn.user}", ">", f"> **Turn {number}, assistant (scripted):** {turn.assistant}", ""]
        lines += [f"**Question (scored):** {item.question}", "", "**Expected points:**", ""]
        lines += [f"{n}. {point}" for n, point in enumerate(item.expected_points, start=1)]
        lines.append("")
        if item.notes:
            lines += [f"*Notes:* {item.notes}", ""]
        if item.relevant:
            lines += ["<details><summary>Labelled pages (indexed text)</summary>", ""]
            for page in item.relevant:
                text = redact(page_texts.get((page.file_name, page.page), "(page missing from the corpus)"))
                excerpt = text if len(text) <= PAGE_EXCERPT_CHARS else text[:PAGE_EXCERPT_CHARS] + " …"
                lines += [f"**{page.file_name}, page {page.page}**", "", "```text", excerpt, "```", ""]
            lines += ["</details>", ""]
        else:
            lines += ["*No labelled pages: nothing in scope should answer it.*", ""]
        lines += ["---", ""]
    return "\n".join(lines)


# Decision 5 spot check (owner, Day 26): a fixed mix, so the sample can't be picked to flatter cov-v1.
SPOTCHECK_MIX = {"single": 4, "conversation": 2, "opinion": 2, "negative": 2}
SPOTCHECK_SEED = 26

SPOTCHECK_HEADER = """# cov-v1 spot check — {results}

{n} items ({mix}), drawn with a fixed seed from the run's judged items. cov-v1 is **not trusted** until you
have checked these. For each point: does the verdict (present / partial / missing) match what the answer
says? Judge the answer only, against the point's wording, not against the pages.

Reply in chat with the points you disagree with only: `gs-NN point K: <your verdict> — <why>`. If cov-v1
gets more than 2 of the {points} points wrong, or any "present" for a point the answer doesn't make, it is
revised (cov-v2) and re-checked before coverage is reported as a number.

"""


def pick_spotcheck(results: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rng = random.Random(SPOTCHECK_SEED)
    chosen: List[Dict[str, Any]] = []
    for item_type, wanted in SPOTCHECK_MIX.items():
        pool = sorted((r for r in results if r["type"] == item_type and r["error"] is None), key=lambda r: r["id"])
        chosen += rng.sample(pool, min(wanted, len(pool)))
    return sorted(chosen, key=lambda r: r["id"])


def render_spotcheck(results_name: str, chosen: Sequence[Dict[str, Any]], items: Dict[str, GoldenItem]) -> str:
    mix = ", ".join(f"{t} {sum(1 for r in chosen if r['type'] == t)}" for t in SPOTCHECK_MIX)
    points = sum(len(items[r["id"]].expected_points) for r in chosen)
    lines = [SPOTCHECK_HEADER.format(results=results_name, n=len(chosen), mix=mix, points=points)]
    for r in chosen:
        item = items[r["id"]]
        lines += [f"## {item.id} — {item.type}, {item.mode}, grounding {r['grounding']}", "", "**Question as the judge saw it:**", "",
                  "```text", redact(judged_question(item)), "```", "", "| # | Expected point | cov-v1 passes → majority | Evidence (pass 0) |",
                  "|---|---|---|---|"]
        for index, point in enumerate(item.expected_points):
            passes = " / ".join(p[index] for p in r["point_verdicts"])
            evidence = r["point_evidence"][index].replace("|", "\\|").replace("\n", " ") if r["point_evidence"] else ""
            lines.append(f"| {index + 1} | {point} | {passes} → **{r['point_majority'][index]}** | {evidence or '–'} |")
        lines += ["", f"Coverage {r['coverage']:.2f} (passes {', '.join(f'{c:.2f}' for c in r['coverage_replicas'])}).", "",
                  "**Answer:**", "", redact(r["answer"]), "", "---", ""]
    return "\n".join(lines)


def selected(args: argparse.Namespace, items: List[GoldenItem]) -> List[GoldenItem]:
    if not args.ids:
        return items
    wanted = [i.strip() for i in args.ids.split(",") if i.strip()]
    by_id = {i.id: i for i in items}
    missing = [i for i in wanted if i not in by_id]
    if missing:
        raise SystemExit(f"unknown item ids: {', '.join(missing)}")
    return [by_id[i] for i in wanted]


def dataset_name(args: argparse.Namespace) -> str:
    """The Langfuse dataset has the file's name: golden_v1.jsonl → golden_v1."""
    return args.dataset.name.removesuffix(".jsonl")


def langfuse_tracer() -> Tracer:
    """rag-dev's tracer, from the Langfuse keys in .env (Settings). Refuses to go on without one: a
    `--langfuse` run that silently recorded nothing would look like a finished experiment."""
    tracer = build_tracer(settings)
    if not tracer.enabled:
        raise SystemExit("no Langfuse tracer (keys missing, or the client failed to build: see the log above)")
    return tracer


def sync_step(args: argparse.Namespace, items: List[GoldenItem]) -> None:
    tracer = langfuse_tracer()
    try:
        synced = tracer.sync_dataset(dataset_name(args), description=experiment.DATASET_DESCRIPTION, records=experiment.records(items))
    finally:
        tracer.shutdown()
    if synced != len(items):
        raise SystemExit(f"synced {synced} of {len(items)} items to {dataset_name(args)} (see the warning above)")
    logger.info("synced %d items to Langfuse dataset %s", synced, dataset_name(args))


def exit_code(result: GoldenRun, fail_on_gate: bool) -> int:
    if not result.complete:
        return EXIT_INCOMPLETE
    if not fail_on_gate:
        return 0
    # The gate averages judged items only, so a run whose failing items got no verdict would pass it.
    if result.summary["errors"]:
        return EXIT_INCOMPLETE
    return 0 if result.summary["gate"]["passes"] else EXIT_BELOW_GATE


def live_step(args: argparse.Namespace, items: List[GoldenItem]) -> None:
    """`run` (plain or `--langfuse`) and `plan`: the indexed corpus, the caches and the eval context."""
    items = selected(args, items)
    if args.step == "run" and not args.force:
        existing = [p for p in result_paths(RESULTS_DIR, datetime.date.today().isoformat(), args.config, args.label) if p.exists()]
        if existing:
            raise SystemExit(f"{', '.join(p.name for p in existing)} already exist; pass --label or --force")

    assert_eval_key()
    tracer: Tracer = NOOP_TRACER
    if args.step == "run" and args.langfuse:
        tracer = langfuse_tracer()
    client = build_gemini_client()
    embeddings = CachedEmbeddingService(client, limiter=RateLimiter(EMBEDDING_RPM, EMBEDDING_TPM))
    cache = ResultCache()
    report = None
    try:
        corpus = index_corpus(embeddings)
        problems = problems_against_corpus(items, corpus.page_texts(), SINGLE_DOC_FILE)
        if problems:
            raise SystemExit("the golden set does not match the corpus:\n  " + "\n  ".join(problems))
        eval_ctx = build_context(
            client, corpus, cache, args.model, args.judge_model, "quick", replicas=args.replicas,
            config_name=args.config, tracer=tracer,
        )
        ctx = GoldenContext(eval_ctx, corpus, args.config, tracer)
        if args.step == "plan":
            p = experiment.plan(ctx, items)
            logger.info(
                "plan %s, %d item(s), %d judge pass(es): Gemini calls %d (answers %d + judge %d, before retries); "
                "embedding API calls %d; with --langfuse about %d Langfuse units (%d traces + %d observations + "
                "%d scores)", args.config, p.items, args.replicas, p.gemini_calls, p.answers, p.judge_calls,
                embeddings.api_calls, p.langfuse_units, p.items, p.observations, p.scores,
            )
            return
        meta = {"dataset": {"path": args.dataset.name, "sha256": sha256_of(args.dataset), "items": len(items)}}
        if args.langfuse:
            if tracer.sync_dataset(dataset_name(args), description=experiment.DATASET_DESCRIPTION, records=experiment.records(items)) != len(items):
                logger.warning("the dataset sync failed; items missing from it run untraced (listed below)")
            result, report = experiment.run_experiment(ctx, tracer, items, meta, dataset_name(args), args.label)
        else:
            result = run(ctx, items, meta)
        result.meta["embedding_cache"] = {"hits": embeddings.hits, "api_calls": embeddings.api_calls}
    finally:
        embeddings.close()
        cache.close()
        tracer.shutdown()
    for path in write_results(result, RESULTS_DIR, args.label):
        logger.info("wrote %s", path)
    logger.info(
        "judge API calls %d; answer + verdict cache misses %d (each miss is one Gemini request, plus retries); "
        "embedding API calls %d", result.meta["judge"]["api_calls"], result.meta["cache"]["misses"],
        result.meta["embedding_cache"]["api_calls"],
    )
    if report is not None:
        logger.info("Langfuse experiment %s (id %s)", result.meta["langfuse"]["run_name"], report.experiment_id)
        if report.unlinked:
            logger.warning("ran but not recorded in Langfuse: %s", ", ".join(report.unlinked))
    code = exit_code(result, args.fail_on_gate)
    if code:
        raise SystemExit(code)


def retrieval_step(args: argparse.Namespace, items: List[GoldenItem]) -> None:
    items = selected(args, items)
    against = json.loads(args.against.read_text(encoding="utf-8")) if args.against else None
    config = CONFIGS[args.config]
    assert_eval_key()
    client = build_gemini_client()
    embeddings = CachedEmbeddingService(client, limiter=RateLimiter(EMBEDDING_RPM, EMBEDDING_TPM))
    replies = ResultCache()
    reranker = CachedReranker(
        client, args.model, replies, RateLimiter(GENERATION_RPM), fresh=args.fresh_rerank,
    ) if config.rerank else None
    try:
        corpus = index_corpus(embeddings)
        problems = problems_against_corpus(items, corpus.page_texts(), SINGLE_DOC_FILE)
        if problems:
            raise SystemExit("the golden set does not match the corpus:\n  " + "\n  ".join(problems))
        dataset = {"path": args.dataset.name, "sha256": sha256_of(args.dataset), "items": len(items)}
        payload = run_retrieval(config, corpus, items, dataset, reranker, against)
    except DailyQuotaExhausted as exc:
        raise SystemExit(f"{exc}; nothing written, re-run after the reset") from exc
    finally:
        embeddings.close()
        replies.close()
    for path in write_retrieval(payload, RESULTS_DIR, args.label):
        logger.info("wrote %s", path)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.golden", description="Golden eval set (E3)")
    parser.add_argument("step", choices=["check", "sheet", "run", "plan", "retrieval", "sync", "spotcheck", "render"])
    parser.add_argument("results", nargs="?", type=Path, help="spotcheck / render: the run's results JSON")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--config", default="baseline", choices=sorted(n for n, c in CONFIGS.items() if not c.web_search_enabled))
    parser.add_argument("--model", default="gemini-3.5-flash-lite", help="the answering model")
    parser.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    parser.add_argument("--replicas", type=int, default=1, choices=range(1, 6), metavar="{1..5}")
    parser.add_argument("--ids", help="comma-separated item ids, in this order")
    parser.add_argument("--label", help="suffix for the result files")
    parser.add_argument("--force", action="store_true", help="overwrite today's results for this config/label")
    parser.add_argument("--fresh-rerank", action="store_true", help="retrieval: ignore stored rerank replies")
    parser.add_argument("--against", type=Path, help="retrieval: an earlier golden results JSON to compare with")
    parser.add_argument("--fail-on-gate", action="store_true", help="run: exit 3 below the absolute gate, 2 if an item has no verdict")
    parser.add_argument(
        "--langfuse", action="store_true",
        help="run: sync the dataset to this shell's Langfuse project (rag-dev) and record the run as an experiment",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.step == "render":
        if args.results is None:
            raise SystemExit("render needs the run's results JSON")
        for path in rerender(args.results):
            logger.info("wrote %s", path)
        return
    items = load_items(args.dataset)
    if args.step in ("run", "plan"):
        live_step(args, items)
        return
    if args.step == "retrieval":
        retrieval_step(args, items)
        return
    if args.step == "sync":
        sync_step(args, items)
        return
    if args.step == "spotcheck":
        if args.results is None:
            raise SystemExit("spotcheck needs the run's results JSON")
        payload = json.loads(args.results.read_text(encoding="utf-8"))
        chosen = pick_spotcheck(payload["results"])
        stem = args.dataset.name.removesuffix(".jsonl")
        out = args.dataset.with_name(f"{stem}.coverage-spotcheck.sheet.md")
        out.write_text(render_spotcheck(args.results.name, chosen, {i.id: i for i in items}), encoding="utf-8")
        logger.info("wrote %s (%s)", out, ", ".join(r["id"] for r in chosen))
        return

    page_texts = indexed_page_texts(eval_session_factory())
    problems: List[str] = problems_against_corpus(items, page_texts, SINGLE_DOC_FILE)
    if args.step == "check":
        if problems:
            raise SystemExit(f"{args.dataset.name}: {len(problems)} problem(s):\n  " + "\n  ".join(problems))
        logger.info("%s: %d items, no problems (%s)", args.dataset.name, len(items), _mix(items))
        return

    if problems:
        logger.warning("the sheet lists items with problems; run check:\n  %s", "\n  ".join(problems))
    stem = args.dataset.name.removesuffix(".jsonl")
    sheet = args.dataset.with_name(f"{stem}.sheet.md")
    sheet.write_text(render_sheet(stem, items, page_texts), encoding="utf-8")
    logger.info("wrote %s", sheet)


if __name__ == "__main__":
    main()
