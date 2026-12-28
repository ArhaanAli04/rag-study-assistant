"""Run the golden set through the chat's own pipeline and judge it (Day 26, E3).

Per item:
1. retrieval: a served hybrid_retrieve (production top_k, the item's scope) for Hit@5 / Recall@5 / MRR@5,
   skipped where they don't apply (negatives; items answered from their history, `retrieval_scored`);
2. prepare_answer with the item's scripted history, mode and scope: the prompt the chat would send;
3. the streamed answer (cached like the generation eval's);
4. citations checked in code against the passages;
5. per judge pass: faithfulness (faith-v2), relevance (rel-v1), coverage of the expected points (cov-v1).

History counts as support (owner, Day 26). A follow-up's answer may repeat what the conversation
established, and the assistant was given that history, so the faithfulness material is the labelled
history plus judge_material's passages and question. Relevance and coverage see the same history
ahead of the question: "How does a GRU differ from it?" can't be judged without knowing what "it" is.
Items without history get exactly judge_material, so their verdicts share the generation eval's cache.

With several judge passes (Decision 6, amended), an item's faithfulness and coverage are the median of
its passes' scores and its relevance the majority label; anything decided from a run needs
DECISION_REPLICAS passes. Split items are listed, never resolved silently.
"""
import datetime
import json
import logging
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from statistics import fmean
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.core.tracing import NOOP_TRACER, Tracer
from app.generation.llm_client import judge_material
from app.retrieval import confidence as confidence_scale
from app.retrieval.context_assembly import RERANK_TOP_K
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.query_decomposer import QueryDecomposer
from app.services.answer_preparation import prepare_answer
from eval.generation import metrics
from eval.generation.citations import check_citations, chunks_from_context_pages, citation_counts
from eval.generation.judge import (
    COVERAGE_PROMPT_VERSION,
    COVERAGE_TRUST,
    RELEVANCE_PROMPT_VERSION,
    CoverageVerdict,
    FaithfulnessVerdict,
    JudgeFailure,
)
from eval.generation.runner import (
    GATE_CONTRADICTED_RATE_MAX,
    GATE_FULL_RELEVANCE_MIN,
    GATE_STRICT_FAITHFULNESS_MIN,
    EvalContext,
    _git_state,
    _prompt_record,
    generate_answer,
)
from eval.golden.dataset import GoldenItem
from eval.retrieval import metrics as retrieval_metrics
from eval.retrieval.configs import METRIC_K
from eval.retrieval.corpus import IndexedCorpus
from eval.retrieval.generate_questions import DailyQuotaExhausted
from eval.retrieval.runner import RESULTS_DIR, page_key

logger = logging.getLogger("eval.golden")

HISTORY_LABEL = "Conversation history (earlier turns, also given to the assistant; counts as support):"
# Items the owner asked to watch in the first run (owner review, Day 26).
WATCH = {
    "gs-19": "point 3's formula was rebuilt from garbled extracted text: check its faithfulness verdict",
    "gs-10": "run A (1 pass): strict, faithfulness 0.67, coverage 0.33 (points 2 and 3 missing): check it with 3 passes",
}


def history_block(item: GoldenItem) -> str:
    lines = [HISTORY_LABEL]
    for turn in item.history:
        lines += [f"Student: {turn.user}", f"Assistant: {turn.assistant}"]
    return "\n".join(lines)


def faithfulness_material(item: GoldenItem, chunks: Sequence[Dict[str, Any]]) -> str:
    material = judge_material(list(chunks), item.question)
    return f"{history_block(item)}\n\n{material}" if item.history else material


def judged_question(item: GoldenItem) -> str:
    """The question as relevance and coverage see it: after the conversation, when there was one."""
    return f"{history_block(item)}\n\nCurrent question: {item.question}" if item.history else item.question


@dataclass
class GoldenResult:
    id: str
    type: str
    mode: str
    scope: str
    source: str
    grounding: str
    confidence: float
    served_pages: List[List[Any]]
    context_pages: List[str]
    context_hit: Optional[bool]
    hit_at_5: Optional[float]
    recall_at_5: Optional[float]
    mrr_at_5: Optional[float]
    answer: str = ""
    citations: Dict[str, int] = field(default_factory=dict)
    # One entry per judge pass; the plain fields are their median (scores) / majority (labels).
    faithfulness: Optional[float] = None
    faithfulness_replicas: List[Optional[float]] = field(default_factory=list)
    faithfulness_labels: List[str] = field(default_factory=list)
    claims: List[Dict[str, Any]] = field(default_factory=list)  # pass 0's
    relevance: Optional[str] = None
    relevance_labels: List[str] = field(default_factory=list)
    coverage: Optional[float] = None
    coverage_replicas: List[float] = field(default_factory=list)
    point_verdicts: List[List[str]] = field(default_factory=list)  # [pass][point]
    point_evidence: List[str] = field(default_factory=list)  # pass 0's evidence per point
    error: Optional[str] = None

    @property
    def point_majority(self) -> List[str]:
        return [metrics.majority([p[i] for p in self.point_verdicts])[0] for i in range(len(self.point_verdicts[0]))] if self.point_verdicts else []


@dataclass
class GoldenContext:
    """The generation eval's context (retrieval service, answering client, judge, cache, pacing) plus
    the corpus the items' scopes resolve against."""
    eval: EvalContext
    corpus: IndexedCorpus
    config_name: str
    # The Langfuse experiment's tracer (Day 26, `run --langfuse`); the retrieval service must be built with
    # the same one, so its spans land in the item's trace. A plain run keeps the no-op.
    tracer: Tracer = NOOP_TRACER


def _faithfulness_trace(tracer: Tracer, faith: FaithfulnessVerdict) -> Dict[str, Any]:
    return {
        "output": tracer.content([c.model_dump() for c in faith.claims]),
        "metadata": {"score": metrics.faithfulness_score(faith), "label": metrics.faithfulness_label(faith),
                     "verdicts": [c.verdict for c in faith.claims]},
    }


def _coverage_trace(tracer: Tracer, points: Sequence[str], coverage: CoverageVerdict) -> Dict[str, Any]:
    verdicts = [p.verdict for p in coverage.points]
    return {
        "output": tracer.content([
            {"point": point, "verdict": p.verdict, "evidence": p.evidence} for point, p in zip(points, coverage.points)
        ]),
        "metadata": {"score": metrics.coverage_score(verdicts), "verdicts": verdicts},
    }


def evaluate_item(ctx: GoldenContext, item: GoldenItem) -> GoldenResult:
    """One item. With a Langfuse tracer the trace shows why a score is low (owner, Day 26): served_retrieval
    (pages, hit), answer (the pipeline's spans, eval_generation on a cache miss, the answer text) and judge
    (each pass's verdict per claim and per point), content through tracer.content()."""
    tracer = ctx.tracer
    service = ctx.eval.retrieval_service
    scope = ctx.corpus.scope(item.scope)
    relevant = item.relevant_keys
    scored = item.scores_retrieval
    with tracer.span("served_retrieval", as_type="retriever", input=tracer.content(item.question)) as span:
        served = service.hybrid_retrieve(
            item.question, user_id=ctx.eval.user_id, doc_version=0, scope=scope, top_k=ctx.eval.top_k, rerank_top_k=RERANK_TOP_K,
        )
        served_pages = [page_key(r) for r in served["results"]]
        span.update(
            output=tracer.content([f"{f} p{p}" for f, p in served_pages]),
            metadata={"scored": scored, "hit_at_5": retrieval_metrics.hit_at_k(served_pages, relevant, METRIC_K) if scored else None},
        )

    with tracer.span("answer", as_type="chain", input=tracer.content(item.question)) as answer_span:
        prepared = prepare_answer(
            service, QueryDecomposer(), SimpleContextCompressor(), ctx.eval.llm_client,
            query=item.question, user_id=ctx.eval.user_id, doc_version=0, top_k=ctx.eval.top_k,
            mode=item.mode, recent_messages=item.recent_messages(), scope=scope, project_instructions=None,
            tracer=tracer,
        )
        answer, generation_error = "", None
        misses_before = ctx.eval.cache.misses
        try:
            # The answer cache keys on the mode, so each item's own mode gets its own entry.
            answer = generate_answer(replace(ctx.eval, mode=item.mode), prepared.prompt, tracer)
        except RuntimeError as exc:
            if isinstance(exc, DailyQuotaExhausted):
                raise
            generation_error = f"generation: {exc}"
        answer_span.update(
            output=tracer.content(answer),
            metadata={"grounding": prepared.grounding_level, "confidence": float(prepared.context.confidence),
                      "mode": item.mode, "history_turns": len(item.history),
                      "answer_cached": ctx.eval.cache.misses == misses_before},
            **({"level": "ERROR", "status_message": "no answer"} if generation_error else {}),
        )
    chunks = prepared.context.chunks
    if prepared.context.ranking is not None:  # the reranked five; the pass above is the fusion order
        served_pages = [page_key(r) for r in prepared.context.ranking.served]
    context_keys = {page_key(c) for c in chunks} | {
        (c["metadata"].get("file_name", ""), c["metadata"].get("parent_page")) for c in chunks
    }
    result = GoldenResult(
        id=item.id, type=item.type, mode=item.mode, scope=item.scope, source=item.source,
        grounding=prepared.grounding_level, confidence=float(prepared.context.confidence),
        served_pages=[list(p) for p in served_pages],
        context_pages=[f"{c['metadata'].get('file_name', '')} p{c['metadata'].get('page_num') or c['metadata'].get('parent_page')}" for c in chunks],
        context_hit=bool(context_keys & relevant) if item.answerable else None,
        hit_at_5=retrieval_metrics.hit_at_k(served_pages, relevant, METRIC_K) if scored else None,
        recall_at_5=retrieval_metrics.recall_at_k(served_pages, relevant, METRIC_K) if scored else None,
        mrr_at_5=retrieval_metrics.reciprocal_rank(served_pages, relevant, METRIC_K) if scored else None,
    )
    if generation_error is not None:
        result.error = generation_error
        return result
    result.answer = answer

    result.citations = citation_counts(check_citations(result.answer, chunks))
    judge = ctx.eval.judge
    material, question = faithfulness_material(item, chunks), judged_question(item)
    with tracer.span("judge", metadata={"passes": ctx.eval.replicas, "citations": result.citations}) as judge_span:
        try:
            for replica in range(ctx.eval.replicas):
                with tracer.span("faithfulness", as_type="evaluator", metadata={"pass": replica}) as span:
                    faith = judge.faithfulness(material, result.answer, replica=replica)
                    span.update(**_faithfulness_trace(tracer, faith))
                with tracer.span("relevance", as_type="evaluator", metadata={"pass": replica}) as span:
                    relevance = judge.relevance(question, result.answer, replica=replica)
                    span.update(output=tracer.content(relevance.reason), metadata={"label": relevance.label})
                with tracer.span("coverage", as_type="evaluator", metadata={"pass": replica}) as span:
                    coverage = judge.coverage(question, item.expected_points, result.answer, replica=replica)
                    span.update(**_coverage_trace(tracer, item.expected_points, coverage))
                if replica == 0:
                    result.claims = [c.model_dump() for c in faith.claims]
                    result.point_evidence = [p.evidence for p in coverage.points]
                result.faithfulness_replicas.append(metrics.faithfulness_score(faith))
                result.faithfulness_labels.append(metrics.faithfulness_label(faith))
                result.relevance_labels.append(relevance.label)
                verdicts = [p.verdict for p in coverage.points]
                result.point_verdicts.append(verdicts)
                result.coverage_replicas.append(metrics.coverage_score(verdicts))
        except JudgeFailure as exc:
            judge_span.update(level="ERROR", status_message="JudgeFailure")
            result.error = f"judge: {exc}"
            return result
    result.faithfulness = metrics.median_of(result.faithfulness_replicas)
    result.coverage = metrics.median_of(result.coverage_replicas)
    result.relevance = (
        result.relevance_labels[0] if ctx.eval.replicas == 1 else metrics.majority(result.relevance_labels)[0]
    )
    return result


# ---------- aggregation ----------

def _mean(values: Sequence[Optional[float]]) -> Optional[float]:
    present = [v for v in values if v is not None]
    return fmean(present) if present else None


def general_knowledge_allowed(r: GoldenResult) -> bool:
    """A negative (nothing in scope answers it) or a "none"-grounded answer: the prompt allows general
    knowledge there, so a not_in_context claim is no violation and its faithfulness is reported apart
    (owner, Day 26: kept out of the all / scope / type averages)."""
    return r.type == "negative" or r.grounding == "none"


def _block(rows: Sequence[GoldenResult]) -> Dict[str, Any]:
    judged = [r for r in rows if r.error is None]
    relevance = [r.relevance for r in judged if r.relevance is not None]
    return {
        "items": len(rows),
        "judged": len(judged),
        "hit_at_5": _mean([r.hit_at_5 for r in rows]),
        "recall_at_5": _mean([r.recall_at_5 for r in rows]),
        "mrr_at_5": _mean([r.mrr_at_5 for r in rows]),
        "retrieval_scored": sum(1 for r in rows if r.hit_at_5 is not None),
        "faithfulness": _mean([r.faithfulness for r in judged if not general_knowledge_allowed(r)]),
        "faithfulness_general_knowledge": _mean([r.faithfulness for r in judged if general_knowledge_allowed(r)]),
        # Negatives' coverage is reported but not used for decisions (owner, Day 26): their points 1 and 2
        # overlap, and Run B split exactly on point 2 (gs-33, gs-36). Negatives are judged by grounding / refusal.
        "coverage": _mean([r.coverage for r in judged if r.type != "negative"]),
        "coverage_negatives": _mean([r.coverage for r in judged if r.type == "negative"]),
        "full_relevance": metrics.rate(relevance.count("full"), len(relevance)),
        "refusals": relevance.count("refusal"),
    }


def _splits(rows: Sequence[GoldenResult]) -> List[Dict[str, Any]]:
    splits = []
    for r in rows:
        for dimension, labels in (("faithfulness", r.faithfulness_labels), ("relevance", r.relevance_labels)):
            if len(set(labels)) > 1:
                splits.append({"id": r.id, "dimension": dimension, "passes": labels, "agreement": metrics.majority(labels)[1]})
        for index in range(len(r.point_verdicts[0]) if r.point_verdicts else 0):
            labels = [p[index] for p in r.point_verdicts]
            if len(set(labels)) > 1:
                splits.append({
                    "id": r.id, "dimension": f"coverage point {index + 1}", "passes": labels,
                    "agreement": metrics.majority(labels)[1],
                })
    return splits


def _confidence_block(rows: Sequence[GoldenResult]) -> Dict[str, Any]:
    """The golden set's view of the B2 question: does confidence separate hits from misses, and where do
    the negatives land? (Checkpoint 5 reports this before and after the replacement.)"""
    scored = [r for r in rows if r.hit_at_5 is not None]
    negatives = [r for r in rows if r.type == "negative"]
    return {
        "auc_hit_vs_miss": retrieval_metrics.auc(
            [r.confidence for r in scored if r.hit_at_5], [r.confidence for r in scored if not r.hit_at_5]
        ),
        "bands": {
            band: {
                "items": len(b), "hit_at_5_rate": _mean([r.hit_at_5 for r in b]),
            }
            for band in metrics.GROUNDING_BANDS
            for b in [[r for r in scored if r.grounding == band]]
        },
        "negatives": {
            "items": len(negatives),
            "grounding": {band: sum(1 for r in negatives if r.grounding == band) for band in metrics.GROUNDING_BANDS},
            "max_confidence": max((r.confidence for r in negatives), default=None),
        },
        # Run A found five items at exactly 30.0: the forced-web cap equals the loose threshold, so a capped
        # score always lands on loose. Any item sitting exactly on a grounding threshold is listed.
        "at_threshold": [
            {"id": r.id, "confidence": r.confidence, "grounding": r.grounding}
            for r in rows if r.confidence in (confidence_scale.GROUNDING_STRICT_MIN, confidence_scale.GROUNDING_LOOSE_MIN)
        ],
    }


def _gate(rows: Sequence[GoldenResult], replicas: int) -> Dict[str, Any]:
    judged = [r for r in rows if r.error is None]
    strict = [r.faithfulness for r in judged if r.grounding == "strict" and r.faithfulness is not None]
    claims = [c for r in judged for c in r.claims]
    contradicted = metrics.rate(sum(1 for c in claims if c["verdict"] == "contradicted"), len(claims))
    answerable = [r.relevance for r in judged if r.type != "negative" and r.relevance is not None]
    full = metrics.rate(answerable.count("full"), len(answerable))
    strict_mean = fmean(strict) if strict else None
    return {
        "strict_faithfulness": strict_mean, "strict_faithfulness_min": GATE_STRICT_FAITHFULNESS_MIN,
        "contradicted_rate": contradicted, "contradicted_rate_max": GATE_CONTRADICTED_RATE_MAX,
        "full_relevance_answerable": full, "full_relevance_min": GATE_FULL_RELEVANCE_MIN,
        "passes": bool(
            strict_mean is not None and strict_mean >= GATE_STRICT_FAITHFULNESS_MIN
            and contradicted is not None and contradicted <= GATE_CONTRADICTED_RATE_MAX
            and full is not None and full >= GATE_FULL_RELEVANCE_MIN
        ),
        "decision_grade": replicas >= metrics.DECISION_REPLICAS,
    }


def aggregate(rows: Sequence[GoldenResult], replicas: int) -> Dict[str, Any]:
    return {
        "overall": _block(rows),
        "by_type": {t: _block([r for r in rows if r.type == t]) for t in ("single", "conversation", "opinion", "negative")},
        "by_scope": {s: _block([r for r in rows if r.scope == s]) for s in ("all", "single_doc")},
        "by_grounding": {b: _block([r for r in rows if r.grounding == b]) for b in metrics.GROUNDING_BANDS},
        "confidence": _confidence_block(rows),
        "gate": _gate(rows, replicas),
        "splits": _splits(rows),
        "errors": [{"id": r.id, "error": r.error} for r in rows if r.error is not None],
        "citations": {k: sum(r.citations.get(k, 0) for r in rows) for k in ("total", "valid", "fabricated", "malformed")},
    }


# ---------- run + write ----------

@dataclass
class GoldenRun:
    meta: Dict[str, Any]
    summary: Dict[str, Any]
    results: List[GoldenResult]
    complete: bool


def run(
    ctx: GoldenContext, items: Sequence[GoldenItem], meta: Dict[str, Any],
    on_item: Optional[Callable[[GoldenItem, GoldenResult], None]] = None,
) -> GoldenRun:
    results: List[GoldenResult] = []
    complete = True
    for number, item in enumerate(items, start=1):
        try:
            result = evaluate_item(ctx, item)
        except DailyQuotaExhausted as exc:
            logger.error("%s: stopping after %d items; re-run after the reset to resume from the cache", exc, len(results))
            complete = False
            break
        results.append(result)
        if on_item is not None:
            on_item(item, result)
        log_item(number, len(items), item, result)
    return finish_run(ctx, results, complete, meta)


def log_item(number: int, total: int, item: GoldenItem, result: GoldenResult) -> None:
    logger.info(
        "[%d/%d] %s %s %s hit@5=%s faith=%s cov=%s rel=%s%s", number, total, item.id, item.type,
        result.grounding, result.hit_at_5, _fmt(result.faithfulness, 2), _fmt(result.coverage, 2),
        result.relevance, f"  ERROR {result.error}" if result.error else "",
    )


def finish_run(ctx: GoldenContext, results: List[GoldenResult], complete: bool, meta: Dict[str, Any]) -> GoldenRun:
    """The run's metadata and summary, the same for a plain run and a Langfuse experiment."""
    judge = ctx.eval.judge
    full_meta = {
        **meta,
        "date": datetime.date.today().isoformat(),
        "git": _git_state(),
        "config": ctx.config_name,
        "top_k": ctx.eval.top_k,
        "generator": {
            "model": ctx.eval.llm_client.model_name, "prompt": _prompt_record(ctx.eval.llm_client.chat_prompt()),
        },
        "judge": {
            "model": judge.model, "replicas": ctx.eval.replicas,
            "prompts": {
                "faithfulness": judge.faithfulness_version, "relevance": RELEVANCE_PROMPT_VERSION,
                "coverage": COVERAGE_PROMPT_VERSION,
            },
            "api_calls": judge.api_calls,
        },
        "complete": complete,
        "cache": {"hits": ctx.eval.cache.hits, "misses": ctx.eval.cache.misses},
    }
    return GoldenRun(full_meta, aggregate(results, ctx.eval.replicas), results, complete)


def _fmt(value: Optional[float], digits: int = 3) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def render_markdown(run_result: GoldenRun) -> str:
    """Ids and numbers only: questions, answers and quotes come from the private corpus and stay in the
    gitignored JSON."""
    s, m = run_result.summary, run_result.meta
    replicas = m["judge"]["replicas"]
    gate = s["gate"]

    def coverage_cell(b: Dict[str, Any]) -> str:
        if b["coverage"] is not None or b.get("coverage_negatives") is None:
            return _fmt(b["coverage"])
        return f"{_fmt(b['coverage_negatives'])} (negatives: not used for decisions)"

    def row(label: str, b: Dict[str, Any]) -> str:
        return (
            f"| {label} | {b['items']} | {_fmt(b['hit_at_5'])} ({b['retrieval_scored']}) | {_fmt(b['recall_at_5'])} | "
            f"{_fmt(b['mrr_at_5'])} | {_fmt(b['faithfulness'])} | {_fmt(b.get('faithfulness_general_knowledge'))} | "
            f"{coverage_cell(b)} | {_fmt(b['full_relevance'])} | {b['refusals']} |"
        )

    header = (
        "| Slice | Items | Hit@5 (scored) | Recall@5 | MRR@5 | Faithfulness (grounded) | Faithfulness (general "
        "knowledge allowed) | Coverage | Full relevance | Refusals |\n"
        "|---|---|---|---|---|---|---|---|---|---|"
    )
    conf = s["confidence"]
    lines = [
        f"# Golden eval — {m['config']} — {m['date']}",
        "",
        f"Dataset `{m['dataset']['path']}` ({m['dataset']['items']} items, sha256 `{m['dataset']['sha256'][:12]}`), "
        f"commit `{m['git']['commit']}`{' (app/ or eval/ had uncommitted changes)' if m['git']['dirty'] else ''}. "
        f"Generator `{m['generator']['model']}`, prompt `{m['generator']['prompt']['name']}` version "
        f"`{m['generator']['prompt']['version']}`. Judge `{m['judge']['model']}` ({m['judge']['prompts']['faithfulness']}, "
        f"{m['judge']['prompts']['relevance']}, {m['judge']['prompts']['coverage']}), **{replicas} pass"
        f"{'es' if replicas > 1 else ''}** "
        f"({'decision-grade' if gate['decision_grade'] else 'screening only'}). Retrieval config `{m['config']}`, "
        f"top_k {m.get('top_k', METRIC_K)}, web off. {len(run_result.results)} of {m['dataset']['items']} items"
        f"{'' if m['complete'] else ' — INCOMPLETE (daily quota)'}. Judge API calls this run: {m['judge']['api_calls']}.",
        "",
        "**How to read this.** Hit@5 / Recall@5 / MRR@5 from a served retrieval pass in the item's scope, for items "
        "where retrieval can miss (not negatives, not gs-25's history summary). Faithfulness: supported claims / all "
        "claims, judged against the passages plus, for multi-turn items, the scripted conversation history, which "
        "**counts as support** (the assistant was given it). It is split: **grounded** answers (strict / loose, "
        "answerable) and answers where **general knowledge is allowed** (negatives, \"none\" grounding), where a "
        "not_in_context claim is no violation. Coverage (cov-v1): expected points present = 1, partial = 0.5; "
        f"{COVERAGE_TRUST}. Slice coverage leaves out negatives; their coverage is shown on their own row and is "
        "**not used for decisions** (their points 1 and 2 overlap): negatives are judged by grounding and refusal "
        "(below). With several passes an item's scores are the median of its passes and its relevance the majority.",
        "",
        "## By slice",
        "",
        header,
        row("all", s["overall"]),
        *[row(f"type: {t}", b) for t, b in s["by_type"].items() if b["items"]],
        *[row(f"scope: {k}", b) for k, b in s["by_scope"].items() if b["items"]],
        *[row(f"grounding: {k}", b) for k, b in s["by_grounding"].items() if b["items"]],
        "",
        "## Confidence (B2)",
        "",
        f"AUC of confidence, Hit@5 items vs misses: **{_fmt(conf['auc_hit_vs_miss'])}** (0.5 = no signal). "
        "Hit@5 rate per band: "
        + ", ".join(f"{band} {_fmt(b['hit_at_5_rate'])} (n={b['items']})" for band, b in conf["bands"].items())
        + f". Negatives' grounding: {conf['negatives']['grounding']}, max confidence {_fmt(conf['negatives']['max_confidence'], 1)}. "
        + (
            "Exactly on a grounding threshold: "
            + ", ".join(f"{x['id']} ({x['confidence']:.1f} → {x['grounding']})" for x in conf.get("at_threshold", []))
            + "."
            if conf.get("at_threshold") else "No item sits exactly on a grounding threshold."
        ),
        "",
        "## Negatives (judged by grounding and refusal)",
        "",
        *[
            f"- {r.id} ({r.scope}): {r.grounding} at {r.confidence:.1f}, relevance {r.relevance or '–'}, citations "
            f"{r.citations.get('valid', 0)}/{r.citations.get('total', 0)} valid"
            + (f", {r.citations['fabricated']} fabricated" if r.citations.get("fabricated") else "")
            for r in run_result.results if r.type == "negative"
        ],
        "",
        "## Absolute gate",
        "",
        f"Strict-band faithfulness {_fmt(gate['strict_faithfulness'])} (≥ {gate['strict_faithfulness_min']}), "
        f"contradicted-claim rate {_fmt(gate['contradicted_rate'])} (≤ {gate['contradicted_rate_max']}), "
        f"full relevance on answerable {_fmt(gate['full_relevance_answerable'])} (≥ {gate['full_relevance_min']}): "
        f"**{'pass' if gate['passes'] else 'fail'}** ({'decision-grade' if gate['decision_grade'] else 'screening only'}).",
        "",
        f"Citations: {s['citations']['valid']} valid, {s['citations']['fabricated']} fabricated, "
        f"{s['citations']['malformed']} malformed of {s['citations']['total']} (a `[Web: …]` citation with no web "
        "results in the context counts as fabricated, Day 26).",
        "",
        "## Split items (judge passes disagreed)",
        "",
        *([f"- {x['id']} — {x['dimension']}: {' / '.join(x['passes'])} ({x['agreement']})" for x in s["splits"]] or
          [f"- none{' (one pass)' if replicas == 1 else ''}"]),
        "",
        "## Watch list (owner review)",
        "",
        *[
            f"- {item_id}: {why}. Faithfulness {_fmt(r.faithfulness, 2)} "
            f"(passes {', '.join(_fmt(v, 2) for v in r.faithfulness_replicas)}), labels {' / '.join(r.faithfulness_labels) or '–'}."
            for item_id, why in WATCH.items() for r in run_result.results if r.id == item_id
        ],
        "",
        "## Per item",
        "",
        "| Id | Type | Mode | Scope | Band | Conf | Hit@5 | Faithfulness | Coverage | Relevance | Citations valid/total |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in run_result.results:
        lines.append(
            f"| {r.id} | {r.type} | {r.mode} | {r.scope} | {r.grounding} | {r.confidence:.1f} | {_fmt(r.hit_at_5, 0)} | "
            f"{_fmt(r.faithfulness, 2)} | {_fmt(r.coverage, 2)} | {r.relevance or '–'} | "
            f"{r.citations.get('valid', 0)}/{r.citations.get('total', 0)}{' — ' + r.error if r.error else ''} |"
        )
    if s["errors"]:
        lines += ["", f"Errors: {len(s['errors'])} (see the JSON)."]
    lines.append("")
    return "\n".join(lines)


def rerender(json_path: Path) -> List[Path]:
    """Re-aggregate a run from its stored passes and rewrite its JSON + Markdown: no key, no corpus, no API
    call. For a change to the summary or the report after the passes were paid for."""
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    results = [GoldenResult(**{k: v for k, v in r.items() if k != "point_majority"}) for r in payload["results"]]
    for r in results:
        # Citations are derived from the stored answer and context labels, so a fix to the check (Day 26: a
        # web citation with no web results is fabricated) reaches stored runs too.
        if r.answer:
            r.citations = citation_counts(check_citations(r.answer, chunks_from_context_pages(r.context_pages)))
    meta = payload["meta"]
    run_result = GoldenRun(meta, aggregate(results, meta["judge"]["replicas"]), results, meta["complete"])
    md_path = json_path.with_name(json_path.name.removesuffix(".json") + ".md")
    json_path.write_text(json.dumps(
        {"meta": meta, "summary": run_result.summary,
         "results": [{**asdict(r), "point_majority": r.point_majority} for r in results]},
        indent=2, ensure_ascii=False,
    ) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(run_result), encoding="utf-8")
    return [json_path, md_path]


def result_paths(results_dir: Path, date: str, config: str, label: Optional[str]) -> Tuple[Path, Path]:
    stem = f"{date}-golden-{config}" + (f"-{label}" if label else "")
    return results_dir / f"{stem}.json", results_dir / f"{stem}.md"


def write_results(run_result: GoldenRun, results_dir: Path = RESULTS_DIR, label: Optional[str] = None) -> List[Path]:
    results_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = result_paths(results_dir, run_result.meta["date"], run_result.meta["config"], label)
    payload = {
        "meta": run_result.meta, "summary": run_result.summary,
        "results": [{**asdict(r), "point_majority": r.point_majority} for r in run_result.results],
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(run_result), encoding="utf-8")
    return [json_path, md_path]
