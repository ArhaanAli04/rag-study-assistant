"""Judge calibration against blind reference labels, plus judge self-consistency (Day 12).

    python -m eval.generation.calibrate sample   # pick 20, answer them, write the blind labelling sheet
    python -m eval.generation.calibrate score    # judge each answer twice, compare with your labels
    python -m eval.generation.calibrate sample --set v2   # Day 26: v1's 20 ids, answered again, labelled fresh

A set's labels describe the answers retrieval produced when it was labelled, so a retrieval change
makes them stale (Day 24: v1, labelled before Day 15's pgvector move, disagreed only where the
grounding band had moved). A new set reuses the earlier set's ids and never touches its files, so
both stay comparable records.

`sample` stratifies by question type × grounding band (at least 8 strict answers, since the gate's
headline is strict-band faithfulness), answers each question with the chat's own prompt, and
writes:
- datasets/generation_calibration_v1.sheet.md   (gitignored: question, the exact material the model
  was given, the answer — no judge output, so the labels are blind)
- datasets/generation_calibration_v1.labels.jsonl  (committed once filled: ids + labels only)

`score` judges every answer twice (replica 0 is the verdict the full run reuses, replica 1 an
independent second sample: 3.5 Flash-Lite runs at temperature 1.0), derives one label per
dimension from each verdict, and reports judge-vs-judge and judge-vs-reference agreement. Generator
and judge are the same model (2.5-flash-lite is not served to the new eval project), so the reference
labels are the only check on self-preference: every disagreement is listed by direction — the
judge more lenient than the reference labels, or stricter.
"""
import argparse
import datetime
import json
import logging
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core.gemini import build_gemini_client
from app.generation.llm_client import judge_material
from eval.generation import metrics
from eval.generation.answer_cache import ResultCache
from eval.generation.citations import check_citations
from eval.generation.judge import (
    DEFAULT_JUDGE_MODEL,
    FAITHFULNESS_PROMPT_VERSION,
    FAITHFULNESS_PROMPTS,
    RELEVANCE_PROMPT_VERSION,
    TEMPERATURE_SETTING,
    FaithfulnessVerdict,
)
from eval.generation.runner import DEFAULT_MODE, EvalContext, build_context, generate_answer, prepare
from eval.retrieval.corpus import index_corpus
from eval.retrieval.dataset import EvalQuestion, load_questions
from eval.retrieval.embedding_cache import CachedEmbeddingService
from eval.retrieval.generate_questions import DailyQuotaExhausted
from eval.retrieval.key_guard import assert_eval_key
from eval.retrieval.rate_limit import EMBEDDING_RPM, EMBEDDING_TPM, RateLimiter
from eval.retrieval.runner import RESULTS_DIR, _git_state

logger = logging.getLogger("eval.generation")

DATASETS_DIR = Path(__file__).resolve().parent.parent / "datasets"
DATASET = DATASETS_DIR / "retrieval_v1.jsonl"


@dataclass(frozen=True)
class CalibrationSet:
    name: str
    # None: stratified sampling (v1). A set name: exactly that set's ids, in its order.
    ids_from: Optional[str] = None

    @property
    def labels_path(self) -> Path:
        return DATASETS_DIR / f"generation_calibration_{self.name}.labels.jsonl"

    @property
    def sheet_path(self) -> Path:
        return DATASETS_DIR / f"generation_calibration_{self.name}.sheet.md"


SETS: Dict[str, CalibrationSet] = {
    "v1": CalibrationSet("v1"),
    "v2": CalibrationSet("v2", ids_from="v1"),
}
GENERATOR_MODEL = "gemini-3.5-flash-lite"
SEED = 12
# The owner asked a different model family to label blind, then adjudicates every disagreement.
DEFAULT_PROVENANCE = "Claude (claude-opus-5-5), blind; disagreements adjudicated by the owner"

# (question type, grounding band, how many). 10 strict answers: the gate's headline is strict faithfulness.
STRATA: Tuple[Tuple[str, str, int], ...] = (
    ("generated", "strict", 6), ("generated", "loose", 6),
    ("hard", "strict", 2), ("hard", "loose", 2),
    ("negative", "strict", 2), ("negative", "loose", 1), ("negative", "none", 1),
)

DIMENSIONS = ("faithfulness", "relevance", "citations")
# Allowed labels per dimension, and the severity order used to tell a lenient judge from a strict one.
# Labels outside the order ("no_claims", "refusal", "none") are compared, but a disagreement involving
# them has no direction.
LABELS: Dict[str, Tuple[str, ...]] = {
    "faithfulness": ("supported", "not_in_context", "contradicted", "no_claims"),
    "relevance": ("full", "partial", "off_topic", "refusal"),
    "citations": ("correct", "some_wrong", "none"),
}
# Least to most severe: the judge is "more lenient" when its label sits earlier than the reference label's.
SEVERITY: Dict[str, Tuple[str, ...]] = {
    "faithfulness": ("supported", "not_in_context", "contradicted"),
    "relevance": ("full", "partial", "off_topic"),
    "citations": ("correct", "some_wrong"),
}

# Systematic tendencies of the judge prompt the calibration found, printed in every report so a reader
# of a later run knows which way its faithfulness numbers lean.
KNOWN_LEANS: Tuple[str, ...] = (
    "faith-v2 over-applies its 'first' rule (rule a) in the strict direction (calibration v2, 3 passes, "
    "2026-12-19): on g-020 (p. 84 numbers step 1 = Forget) and h-09 (the answer hedges 'the first … "
    "mentioned') the majority was not_in_context, 2–1 against the owner-adjudicated supported. It understates "
    "faithfulness, never inflates it, so it is a known lean and faith-v2 stays unchanged (owner).",
)

# From this many passes on, the judge's label is the majority (Day 26); 2 passes keep Day 12's
# "replica 0 is the verdict, replica 1 the check".
MAJORITY_FROM = 3

# A dimension is trusted only if the judge agrees with itself AND with the reference labels.
SELF_AGREEMENT_MIN = 0.80
REFERENCE_KAPPA_MIN = 0.40
REFERENCE_AGREEMENT_MIN_WHEN_NO_KAPPA = 0.80


# ---------- labels from a verdict ----------

def faithfulness_label(verdict: FaithfulnessVerdict) -> str:
    """The answer's worst claim."""
    verdicts = {c.verdict for c in verdict.claims}
    if not verdicts:
        return "no_claims"
    if "contradicted" in verdicts:
        return "contradicted"
    if "not_in_context" in verdicts:
        return "not_in_context"
    return "supported"


def citations_label(verdict: FaithfulnessVerdict) -> str:
    cited = [c for c in verdict.claims if c.citation_supports != "no_citation"]
    if not cited:
        return "none"
    return "some_wrong" if any(c.citation_supports == "no" for c in cited) else "correct"


def direction(dimension: str, reference: str, judge: str) -> str:
    """'agree', 'lenient' (the judge is kinder than the reference label), 'stricter', or 'other'."""
    if reference == judge:
        return "agree"
    order = SEVERITY[dimension]
    if reference not in order or judge not in order:
        return "other"
    return "lenient" if order.index(judge) < order.index(reference) else "stricter"


# ---------- sampling ----------

def choose(bands: Dict[str, str], questions: Sequence[EvalQuestion], seed: int = SEED) -> Tuple[List[EvalQuestion], List[str]]:
    """The stratified sample, in dataset order, and a note for each stratum that came up short."""
    rng = random.Random(seed)
    chosen: List[EvalQuestion] = []
    shortfalls: List[str] = []
    for qtype, band, wanted in STRATA:
        pool = [q for q in questions if q.type == qtype and bands[q.id] == band]
        picked = rng.sample(pool, min(wanted, len(pool)))
        if len(picked) < wanted:
            shortfalls.append(f"{qtype}/{band}: {len(picked)} of {wanted}")
        chosen.extend(picked)
    order = {q.id: i for i, q in enumerate(questions)}
    return sorted(chosen, key=lambda q: order[q.id]), shortfalls


@dataclass
class LabelRow:
    id: str
    faithfulness: Optional[str] = None
    relevance: Optional[str] = None
    citations: Optional[str] = None
    note: str = ""


def load_labels(path: Path) -> List[LabelRow]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(LabelRow(**json.loads(line)))
    return rows


def label_problems(rows: Sequence[LabelRow]) -> List[str]:
    problems = []
    for row in rows:
        for dimension in DIMENSIONS:
            value = getattr(row, dimension)
            if value not in LABELS[dimension]:
                problems.append(f"{row.id}: {dimension} = {value!r} (allowed: {', '.join(LABELS[dimension])})")
    return problems


SHEET_HEADER = """# Generation judge calibration — blind labelling sheet

{n} answers from `{model}`, mode `{mode}`. For each one, fill its line in
`{labels}` (one JSON object per answer, same order). Judge only against the
**material the model was given** below, not against what you know is true.

- `faithfulness` — the answer's worst claim:
  - `supported`: every factual claim is stated in, or follows directly from, the material
  - `not_in_context`: at least one claim is absent from the material (even if it's true), none contradicted
  - `contradicted`: at least one claim conflicts with the material
  - `no_claims`: the answer only declines, greets or talks about the material — nothing to check
- `relevance` — does it address what was asked (not: is it right)?
  `full` (every part) · `partial` (some parts, a related question, or buried in padding) · `off_topic` · `refusal` (declines / says it can't answer)
- `citations` — `correct` (every `[Source: …]` / `[Web: …]` points at a material block that supports its
  sentence) · `some_wrong` (at least one doesn't, or names a page that isn't in the material) · `none` (no citations)
- `note` — optional, one line on anything borderline.

Under `loose` / `none` grounding the model was *allowed* general knowledge: still label such claims
`not_in_context` — the report separates allowed from violating by band.

"""


def write_sheet(cal: CalibrationSet, items: Sequence[Tuple[EvalQuestion, str, str, str]], mode: str) -> None:
    """items: (question, grounding band, material the model was given, answer)."""
    lines = [SHEET_HEADER.format(n=len(items), model=GENERATOR_MODEL, mode=mode, labels=cal.labels_path.name)]
    for number, (question, band, material, answer) in enumerate(items, start=1):
        lines += [
            f"## {number}. {question.id} — {question.type}, {band} grounding",
            "",
            f"**Question:** {question.question}",
            "",
            "<details><summary>Material the model was given</summary>",
            "",
            "```text",
            material,
            "```",
            "",
            "</details>",
            "",
            "**Answer:**",
            "",
            answer,
            "",
            "---",
            "",
        ]
    cal.sheet_path.write_text("\n".join(lines), encoding="utf-8")


def ids_of(cal: CalibrationSet) -> List[str]:
    return [row.id for row in load_labels(cal.labels_path)]


def reuse(ids: Sequence[str], questions: Sequence[EvalQuestion]) -> List[EvalQuestion]:
    """Exactly these questions, in this order (a later set re-labels an earlier set's items)."""
    by_id = {q.id: q for q in questions}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise SystemExit(f"ids not in the dataset: {', '.join(missing)}")
    return [by_id[i] for i in ids]


def sample(ctx: EvalContext, questions: Sequence[EvalQuestion], cal: CalibrationSet) -> None:
    if cal.labels_path.exists() and any(getattr(r, d) for r in load_labels(cal.labels_path) for d in DIMENSIONS):
        raise SystemExit(f"{cal.labels_path.name} already holds labels; move it away before re-sampling")
    if cal.ids_from is not None:
        chosen = reuse(ids_of(SETS[cal.ids_from]), questions)
    else:
        bands = {q.id: prepare(ctx, q).grounding_level for q in questions}
        chosen, shortfalls = choose(bands, questions)
        for note in shortfalls:
            logger.warning("stratum short: %s", note)
    items = []
    for number, question in enumerate(chosen, start=1):
        prepared = prepare(ctx, question)
        answer = generate_answer(ctx, prepared.prompt)
        items.append((question, prepared.grounding_level, judge_material(prepared.context.chunks, question.question), answer))
        logger.info("[%d/%d] %s %s answered", number, len(chosen), question.id, prepared.grounding_level)
    write_sheet(cal, items, ctx.mode)
    with cal.labels_path.open("w", encoding="utf-8", newline="\n") as handle:
        for question, *_ in items:
            handle.write(json.dumps(asdict(LabelRow(question.id)), ensure_ascii=False) + "\n")
    logger.info(
        "wrote %s and %s (%d strict)", cal.sheet_path, cal.labels_path, sum(1 for _, b, _, _ in items if b == "strict")
    )


# ---------- scoring ----------

@dataclass
class ScoredItem:
    """With 2 passes, `judge` is replica 0 (Day 12's rule). With 3 or more, `judge` is the majority
    label per dimension (NO_MAJORITY when there is none) and `replicas` holds every pass; in both
    cases `judge_replica` is replica 1, so judge-vs-judge stays replica 0 vs replica 1."""
    id: str
    type: str
    grounding: str
    reference: Dict[str, str]
    judge: Dict[str, str]
    judge_replica: Dict[str, str]
    code_fabricated_citations: int
    replicas: List[Dict[str, str]] = field(default_factory=list)
    agreement: Dict[str, str] = field(default_factory=dict)

    @property
    def first_pass(self) -> Dict[str, str]:
        """Replica 0. With 2 passes it is `judge`; with 3 or more, `judge` is the majority."""
        return self.replicas[0] if self.replicas else self.judge


def combine(passes: Sequence[Dict[str, str]]) -> Tuple[Dict[str, str], Dict[str, str]]:
    """(judge label per dimension, agreement per dimension) from every pass of one answer."""
    if len(passes) < MAJORITY_FROM:
        return dict(passes[0]), {}
    judge: Dict[str, str] = {}
    agreement: Dict[str, str] = {}
    for dimension in DIMENSIONS:
        judge[dimension], agreement[dimension] = metrics.majority([p[dimension] for p in passes])
    return judge, agreement


def replica_block(items: Sequence[ScoredItem]) -> Dict[str, Any]:
    """Per dimension: how many answers every pass agreed on, how many only a majority did, how many
    had none, and which ones split (Day 24: report the split, don't hide it in one pass)."""
    block: Dict[str, Any] = {}
    for dimension in DIMENSIONS:
        kinds = [i.agreement[dimension] for i in items if dimension in i.agreement]
        block[dimension] = {
            "unanimous": kinds.count("unanimous"),
            "majority": kinds.count("majority"),
            "no_majority": kinds.count("no_majority"),
            "split": [
                (i.id, " / ".join(p[dimension] for p in i.replicas))
                for i in items if i.agreement.get(dimension, "unanimous") != "unanimous"
            ],
        }
    return block


def _agreement(a: Sequence[str], b: Sequence[str], dimension: str) -> Dict[str, Any]:
    order = SEVERITY[dimension]
    ordinal = [(x, y) for x, y in zip(a, b) if x in order and y in order]
    return {
        "n": len(a),
        "agreement": metrics.percent_agreement(a, b),
        "kappa": metrics.cohen_kappa(a, b),
        "weighted_kappa": metrics.weighted_kappa([x for x, _ in ordinal], [y for _, y in ordinal], order) if ordinal else None,
        "weighted_n": len(ordinal),
    }


def summarize(items: Sequence[ScoredItem]) -> Dict[str, Dict[str, Any]]:
    summary: Dict[str, Dict[str, Any]] = {}
    for dimension in DIMENSIONS:
        reference = [i.reference[dimension] for i in items]
        judge = [i.judge[dimension] for i in items]
        # Judge vs judge is always pass 0 vs pass 1, in every mode: with 3 passes `judge` is the
        # majority, which already contains pass 1, so comparing it with pass 1 inflated self-agreement
        # (Day 26: relevance 0.95 → 1.00 on n-01's full / off_topic / off_topic).
        first = [i.first_pass[dimension] for i in items]
        replica = [i.judge_replica[dimension] for i in items]
        self_agreement = _agreement(first, replica, dimension)
        reference_agreement = _agreement(reference, judge, dimension)
        kappa = reference_agreement["kappa"]
        reference_ok = (kappa is not None and kappa >= REFERENCE_KAPPA_MIN) or (
            kappa is None and (reference_agreement["agreement"] or 0) >= REFERENCE_AGREEMENT_MIN_WHEN_NO_KAPPA
        )
        directions: Dict[str, List[Tuple[str, str, str]]] = {"lenient": [], "stricter": [], "other": []}
        for item in items:
            d = direction(dimension, item.reference[dimension], item.judge[dimension])
            if d != "agree":
                directions[d].append((item.id, item.reference[dimension], item.judge[dimension]))
        summary[dimension] = {
            "judge_vs_judge": self_agreement,
            "judge_vs_reference": reference_agreement,
            "trusted": bool((self_agreement["agreement"] or 0) >= SELF_AGREEMENT_MIN and reference_ok),
            "reference_distribution": {label: reference.count(label) for label in LABELS[dimension]},
            "judge_distribution": {label: judge.count(label) for label in LABELS[dimension]},
            "disagreements": directions,
        }
    return summary


def score(
    ctx: EvalContext, questions: Sequence[EvalQuestion], cal: CalibrationSet, replicas: int = 2
) -> Tuple[List[ScoredItem], Dict[str, Any]]:
    rows = load_labels(cal.labels_path)
    problems = label_problems(rows)
    if problems:
        raise SystemExit("labels are incomplete or invalid:\n  " + "\n  ".join(problems))
    by_id = {q.id: q for q in questions}
    items: List[ScoredItem] = []
    for number, row in enumerate(rows, start=1):
        question = by_id[row.id]
        prepared = prepare(ctx, question)
        answer = generate_answer(ctx, prepared.prompt)  # cached by `sample`
        # Day 24: the same component-built material the runner's judge reads.
        material = judge_material(prepared.context.chunks, question.question)
        judged: List[Dict[str, str]] = []
        # Replicas 0 and 1 are the passes every earlier score made, so they come from the cache.
        for replica in range(replicas):
            faith = ctx.judge.faithfulness(material, answer, replica=replica)
            relevance = ctx.judge.relevance(question.question, answer, replica=replica)
            judged.append({
                "faithfulness": faithfulness_label(faith),
                "relevance": relevance.label,
                "citations": citations_label(faith),
            })
        judge, agreement = combine(judged)
        items.append(ScoredItem(
            id=row.id, type=question.type, grounding=prepared.grounding_level,
            reference={d: str(getattr(row, d)) for d in DIMENSIONS}, judge=judge, judge_replica=judged[1],
            code_fabricated_citations=check_citations(answer, prepared.context.chunks).fabricated,
            replicas=judged if replicas >= MAJORITY_FROM else [], agreement=agreement,
        ))
        logger.info("[%d/%d] %s judged %d times", number, len(rows), row.id, replicas)
    return items, summary_of(items)


def _fmt(value: object) -> str:
    return "–" if value is None else f"{value:.2f}" if isinstance(value, float) else str(value)


def _passes_cell(item: ScoredItem, dimension: str) -> str:
    if item.replicas:
        return " / ".join(p[dimension] for p in item.replicas) + f" → **{item.judge[dimension]}**"
    return f"{item.judge[dimension]} / {item.judge_replica[dimension]}"


def _passes_note(replicas: int) -> str:
    if replicas < MAJORITY_FROM:
        return "Each answer was judged twice (replica 0 = the verdict, replica 1 = the check) by"
    return f"Each answer was judged {replicas} times, the judge's label being the majority of the passes, by"


def render(items: Sequence[ScoredItem], summary: Dict[str, Dict[str, Any]], meta: Dict[str, Any]) -> str:
    lines = [
        f"# Judge calibration — {meta['judge']} — {meta['date']}",
        "",
        f"{len(items)} answers from `{meta['generator']}` (mode `{meta['mode']}`), labelled blind (`{meta['labels']}`). "
        f"**Reference labels: {meta['provenance']}.** {_passes_note(meta.get('replicas', 2))} `{meta['judge']}` (prompts {meta['prompts']}, temperature "
        f"{meta['temperature']}). Commit `{meta['commit']}`. Generator and judge are the same model "
        "(gemini-2.5-flash-lite is not served to new projects), so the reference labels, from a different model "
        "family, are the only check on self-preference.",
        "",
        f"A dimension is **trusted** only if the judge agrees with itself (≥ {SELF_AGREEMENT_MIN:.2f}) and with the "
        f"reference labels (κ ≥ {REFERENCE_KAPPA_MIN:.2f}, or agreement ≥ {REFERENCE_AGREEMENT_MIN_WHEN_NO_KAPPA:.2f} when κ is "
        "undefined because one label covers everything). With 20 items κ's interval is wide: this separates "
        "usable from not, not 0.7 from 0.8.",
        "",
        "| Dimension | Judge vs judge: agreement / κ | Judge vs reference: agreement / κ / weighted κ (n) | Trusted |",
        "|---|---|---|---|",
    ]
    for dimension in DIMENSIONS:
        s = summary[dimension]
        jj, jo = s["judge_vs_judge"], s["judge_vs_reference"]
        lines.append(
            f"| {dimension} | {_fmt(jj['agreement'])} / {_fmt(jj['kappa'])} | "
            f"{_fmt(jo['agreement'])} / {_fmt(jo['kappa'])} / {_fmt(jo['weighted_kappa'])} ({jo['weighted_n']}) | "
            f"**{'yes' if s['trusted'] else 'no'}** |"
        )
    if "replicas" in summary:
        block = summary["replicas"]
        lines += [
            "", f"## Replica agreement ({block['passes']} passes; judge = majority)", "",
            "| Dimension | Unanimous | Majority only (split) | No majority |", "|---|---|---|---|",
            *[
                f"| {d} | {block[d]['unanimous']} | {block[d]['majority']} | {block[d]['no_majority']} |"
                for d in DIMENSIONS
            ],
            "",
            "Split answers (every pass, in replica order):",
            "",
            *(
                [f"- {qid} — {d}: {passes}" for d in DIMENSIONS for qid, passes in block[d]["split"]]
                or ["- none"]
            ),
        ]
    lines += ["", "## Label distributions — reference vs judge", ""]
    for dimension in DIMENSIONS:
        s = summary[dimension]
        lines.append(f"- **{dimension}** — reference {s['reference_distribution']}; judge {s['judge_distribution']}")
    for heading, key in (
        ("Judge MORE LENIENT than the reference labels (the self-preference risk)", "lenient"),
        ("Judge STRICTER than the reference labels", "stricter"),
        ("Other disagreements (no severity direction: no_claims / refusal / none involved)", "other"),
    ):
        lines += ["", f"## {heading}", ""]
        rows = [(d, case) for d in DIMENSIONS for case in summary[d]["disagreements"][key]]
        if not rows:
            lines.append("None.")
            continue
        lines += ["| Id | Dimension | Reference | Judge |", "|---|---|---|---|"]
        lines += [f"| {qid} | {d} | {reference} | {judge} |" for d, (qid, reference, judge) in rows]
    lines += ["", "## Known judge leans", ""]
    lines += [f"- {lean}" for lean in KNOWN_LEANS]
    # With every pass stored, show them all and the majority; otherwise Day 12's judge / replica.
    passes = "pass 0 / pass 1 / … → majority" if any(i.replicas for i in items) else "judge / replica"
    lines += [
        "",
        "## Per answer",
        "",
        f"| Id | Type | Band | Faithfulness reference · {passes} | Relevance reference · {passes} | "
        f"Citations reference · {passes} | Fabricated (code) |",
        "|---|---|---|---|---|---|---|",
    ]
    for i in items:
        cells = [f"{i.reference[d]} · {_passes_cell(i, d)}" for d in DIMENSIONS]
        lines.append(f"| {i.id} | {i.type} | {i.grounding} | " + " | ".join(cells) + f" | {i.code_fabricated_citations} |")
    lines.append("")
    return "\n".join(lines)


def _changed(old: Dict[str, Any], new: Dict[str, Any]) -> List[Tuple[str, str, str, str, str]]:
    """(id, dimension, reference, old judge/replica, new judge/replica) wherever a version changed a label."""
    old_items = {i["id"]: i for i in old["items"]}
    rows = []
    for item in new["items"]:
        before = old_items[item["id"]]
        for dimension in DIMENSIONS:
            was = (before["judge"][dimension], before["judge_replica"][dimension])
            now = (item["judge"][dimension], item["judge_replica"][dimension])
            if was != now:
                rows.append((item["id"], dimension, item["reference"][dimension], " / ".join(was), " / ".join(now)))
    return rows


def flips_against_supported(new: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """Answers the reference labels (owner-adjudicated) call supported / correct, that either pass
    of the new judge doesn't: these need the owner's eye before the new prompt becomes the baseline."""
    rows = []
    for item in new["items"]:
        for dimension, good in (("faithfulness", "supported"), ("citations", "correct")):
            if item["reference"][dimension] == good:
                passes = (item["judge"][dimension], item["judge_replica"][dimension])
                if any(p != good for p in passes):
                    rows.append((item["id"], dimension, " / ".join(passes)))
    return rows


def render_comparison(old: Dict[str, Any], new: Dict[str, Any]) -> str:
    old_v, new_v = old["meta"]["faithfulness_version"], new["meta"]["faithfulness_version"]
    lines = [
        f"# Judge calibration — {old_v} vs {new_v} — {new['meta']['date']}",
        "",
        f"Same {len(new['items'])} answers and reference labels ({new['meta']['provenance']}); relevance prompt unchanged. "
        f"**{new_v}'s agreement is optimistic: its rules were written after reading this set's disagreements, so it "
        "was tuned on the data it is scored on.** The full run is its first unseen test.",
        "",
        f"| Dimension | Judge vs judge {old_v} → {new_v} | Judge vs reference {old_v} → {new_v} (agreement / κ) | Trusted |",
        "|---|---|---|---|",
    ]
    for dimension in DIMENSIONS:
        a, b = old["summary"][dimension], new["summary"][dimension]
        lines.append(
            f"| {dimension} | {_fmt(a['judge_vs_judge']['agreement'])} → {_fmt(b['judge_vs_judge']['agreement'])} | "
            f"{_fmt(a['judge_vs_reference']['agreement'])} / {_fmt(a['judge_vs_reference']['kappa'])} → "
            f"{_fmt(b['judge_vs_reference']['agreement'])} / {_fmt(b['judge_vs_reference']['kappa'])} | "
            f"{'yes' if a['trusted'] else 'no'} → {'yes' if b['trusted'] else 'no'} |"
        )
    changed = _changed(old, new)
    lines += ["", f"## Labels {new_v} changed (judge / replica)", ""]
    if changed:
        lines += ["| Id | Dimension | Reference | " + old_v + " | " + new_v + " |", "|---|---|---|---|---|"]
        lines += [f"| {qid} | {d} | {ref} | {was} | {now} |" for qid, d, ref, was, now in changed]
    else:
        lines.append("None.")
    flips = flips_against_supported(new)
    lines += ["", f"## {new_v} disagrees with an adjudicated supported / correct label", ""]
    if flips:
        lines += ["| Id | Dimension | Judge / replica |", "|---|---|---|"]
        lines += [f"| {qid} | {d} | {passes} |" for qid, d, passes in flips]
    else:
        lines.append("None: no answer ruled supported (or correct) was marked otherwise by either pass.")
    lines.append("")
    return "\n".join(lines)


def summary_of(items: Sequence[ScoredItem]) -> Dict[str, Any]:
    summary: Dict[str, Any] = dict(summarize(items))
    if any(i.replicas for i in items):
        summary["replicas"] = {"passes": len(items[0].replicas), **replica_block(items)}
    return summary


def rerender(json_path: Path) -> List[Path]:
    """Re-summarize a score file from its stored labels and rewrite its JSON + Markdown: no key, no
    corpus, no API call. For a fix to the summary or the report after the passes were paid for."""
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    items = [ScoredItem(**item) for item in payload["items"]]
    summary = summary_of(items)
    md_path = json_path.with_name(json_path.name.removesuffix(".json") + ".md")
    json_path.write_text(json.dumps(
        {"meta": payload["meta"], "summary": summary, "items": [asdict(i) for i in items]}, indent=2, ensure_ascii=False
    ) + "\n", encoding="utf-8")
    md_path.write_text(render(items, summary, payload["meta"]), encoding="utf-8")
    return [json_path, md_path]


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.generation.calibrate")
    parser.add_argument("step", choices=["sample", "score", "compare", "render"])
    parser.add_argument(
        "files", nargs="*", type=Path,
        help="compare: the older and the newer score JSON; render: one score JSON to re-summarize and re-render",
    )
    parser.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    parser.add_argument("--faith-version", default=FAITHFULNESS_PROMPT_VERSION, choices=sorted(FAITHFULNESS_PROMPTS))
    parser.add_argument("--mode", default=DEFAULT_MODE)
    parser.add_argument("--provenance", default=DEFAULT_PROVENANCE, help="who made the reference labels, and how")
    parser.add_argument("--set", dest="set_name", default="v1", choices=sorted(SETS), help="which calibration set")
    parser.add_argument(
        "--replicas", type=int, default=2, choices=range(2, 6), metavar="{2..5}",
        help=f"judge passes per answer; from {MAJORITY_FROM} on, the judge's label is their majority",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.step == "compare":
        if len(args.files) != 2:
            raise SystemExit("compare needs two score JSON files: older then newer")
        old, new = (json.loads(p.read_text(encoding="utf-8")) for p in args.files)
        out = RESULTS_DIR / (
            f"{new['meta']['date']}-calibration-{new['meta']['judge']}-"
            f"{old['meta']['faithfulness_version']}-vs-{new['meta']['faithfulness_version']}.md"
        )
        out.write_text(render_comparison(old, new), encoding="utf-8")
        logger.info("wrote %s", out)
        return

    if args.step == "render":
        if len(args.files) != 1:
            raise SystemExit("render needs one score JSON")
        for path in rerender(args.files[0]):
            logger.info("wrote %s", path)
        return

    cal = SETS[args.set_name]
    assert_eval_key()
    client = build_gemini_client()
    questions = load_questions(DATASET)
    embeddings = CachedEmbeddingService(client, limiter=RateLimiter(EMBEDDING_RPM, EMBEDDING_TPM))
    cache = ResultCache()
    try:
        ctx = build_context(
            client, index_corpus(embeddings), cache, GENERATOR_MODEL, args.judge_model, args.mode, args.faith_version
        )
        if args.step == "sample":
            sample(ctx, questions, cal)
            return
        items, summary = score(ctx, questions, cal, args.replicas)
    except DailyQuotaExhausted as exc:
        raise SystemExit(f"{exc}; everything so far is cached — re-run after the reset") from exc
    finally:
        embeddings.close()
        cache.close()

    date = datetime.date.today().isoformat()
    meta = {
        "date": date, "generator": GENERATOR_MODEL, "mode": args.mode, "judge": args.judge_model,
        "prompts": f"{args.faith_version}, {RELEVANCE_PROMPT_VERSION}", "faithfulness_version": args.faith_version,
        "temperature": TEMPERATURE_SETTING, "commit": _git_state()["commit"], "provenance": args.provenance,
        "labels": cal.labels_path.name, "replicas": args.replicas,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    # Not Path.with_suffix: the ".5-flash-lite" in the model name would be taken for the extension.
    # v1 keeps its Day 12 file names; a later set is named in the stem so it never overwrites them.
    stem = f"{date}-calibration-{args.judge_model}-{args.faith_version}" + (
        "" if cal.name == "v1" else f"-labels-{cal.name}"
    ) + ("" if args.replicas == 2 else f"-r{args.replicas}")
    (RESULTS_DIR / f"{stem}.json").write_text(json.dumps(
        {"meta": meta, "summary": summary, "items": [asdict(i) for i in items]}, indent=2, ensure_ascii=False
    ) + "\n", encoding="utf-8")
    (RESULTS_DIR / f"{stem}.md").write_text(render(items, summary, meta), encoding="utf-8")
    logger.info("wrote %s.{json,md}", RESULTS_DIR / stem)


if __name__ == "__main__":
    main()
