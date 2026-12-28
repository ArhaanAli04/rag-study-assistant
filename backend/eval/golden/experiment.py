"""The golden set as a Langfuse dataset, and runs of it as Langfuse experiments (Day 26, Decision 3A).

- `records`: one dataset item per golden item, id = the golden id, so a re-sync updates in place. The input
  is what the pipeline gets (question, scripted history, mode, scope); the expected output is what the judge
  scores against (points, labelled pages). The golden set is committed text, written from the eval corpus
  and reworded owner questions with nothing personal, so it may live in rag-dev.
- `run_experiment`: each item runs through `evaluate_item` (the same code as a plain run) inside the
  tracer's experiment, so its trace holds the served retrieval, the pipeline's spans, the answer call on a
  cache miss (`eval_generation`), the answer and every judge verdict; its scores are the item's metrics. The
  run still writes the usual results JSON / Markdown. How the Operations dashboard keeps these traces out:
  docs/runbooks/deploy.md, Dashboards (widgets can't filter on environment).
- `plan`: the exact Gemini calls a run would make, from the caches, without making any.
"""
import logging
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core.tracing import DatasetRecord, ExperimentReport, ItemOutcome, ItemScore, Tracer
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.query_decomposer import QueryDecomposer
from app.services.answer_preparation import prepare_answer
from eval.generation.runner import _git_state, _prompt_record, cached_answer
from eval.golden.dataset import GoldenItem
from eval.golden.runner import (
    GoldenContext,
    GoldenResult,
    GoldenRun,
    evaluate_item,
    faithfulness_material,
    finish_run,
    judged_question,
    log_item,
)
from eval.retrieval.generate_questions import DailyQuotaExhausted

logger = logging.getLogger("eval.golden")

DATASET_DESCRIPTION = (
    "Golden eval set (Day 26, E3): single, conversation, opinion and negative items over the eval corpus. "
    "Source of truth: backend/eval/datasets/<dataset name>.jsonl (the file and the dataset share a name); "
    "released versions are never edited."
)


def records(items: Sequence[GoldenItem]) -> List[DatasetRecord]:
    return [
        DatasetRecord(
            id=item.id,
            input={
                "question": item.question,
                "history": [{"user": t.user, "assistant": t.assistant} for t in item.history],
                "mode": item.mode, "scope": item.scope,
            },
            expected_output={
                "points": list(item.expected_points),
                "relevant": [[r.file_name, r.page] for r in item.relevant],
            },
            metadata={
                "type": item.type, "source": item.source, "mode": item.mode, "scope": item.scope,
                "retrieval_scored": item.scores_retrieval,
            },
        )
        for item in items
    ]


def _labels(values: Sequence[str]) -> str:
    return ", ".join(f"{n} {label}" for label, n in Counter(values).most_common())


def scores(result: GoldenResult) -> List[ItemScore]:
    """The item's metrics as Langfuse scores. Comments hold labels and counts only, never text: the
    trace's judge span holds the claims and points (under the content switch)."""
    out: List[ItemScore] = [
        ItemScore("confidence", result.confidence, "NUMERIC"),
        ItemScore("grounding", result.grounding, "CATEGORICAL"),
    ]
    for name, value in (("hit_at_5", result.hit_at_5), ("recall_at_5", result.recall_at_5), ("mrr_at_5", result.mrr_at_5)):
        if value is not None:
            out.append(ItemScore(name, value, "NUMERIC"))
    if result.error is not None:
        return out
    passes = len(result.faithfulness_replicas)
    if result.faithfulness is not None:
        out.append(ItemScore(
            "faithfulness", result.faithfulness, "NUMERIC",
            comment=f"pass 0 claims: {_labels([c['verdict'] for c in result.claims])}"
            + (f"; passes {' / '.join(f'{v:.2f}' for v in result.faithfulness_replicas if v is not None)}" if passes > 1 else ""),
        ))
    if result.relevance is not None:
        out.append(ItemScore(
            "relevance", result.relevance, "CATEGORICAL",
            comment=f"passes {' / '.join(result.relevance_labels)}" if passes > 1 else None,
        ))
    # Negatives' coverage is not used for decisions (owner, Day 26), so it is not a score either.
    if result.coverage is not None and result.type != "negative":
        out.append(ItemScore(
            "coverage", result.coverage, "NUMERIC",
            comment="points (majority): " + ", ".join(f"{n} {v}" for n, v in enumerate(result.point_majority, start=1)),
        ))
    return out


def outcome(result: GoldenResult) -> ItemOutcome:
    output: Dict[str, Any] = {"answer": result.answer, "grounding": result.grounding, "confidence": result.confidence}
    if result.error is not None:
        output["error"] = result.error
    return ItemOutcome(output=output, scores=scores(result))


def run_name(config: str, label: Optional[str]) -> str:
    """`{config}-{commit}[-dirty][-label]`. Runs with the same name on the same dataset are one experiment
    in Langfuse, so a second run of one commit needs a label."""
    git = _git_state()
    return f"{config}-{git['commit'][:7]}" + ("-dirty" if git["dirty"] else "") + (f"-{label}" if label else "")


def experiment_metadata(ctx: GoldenContext) -> Dict[str, str]:
    judge = ctx.eval.judge
    prompt = _prompt_record(ctx.eval.llm_client.chat_prompt())
    return {
        "config": ctx.config_name, "commit": str(_git_state()["commit"]),
        "generator": f"{ctx.eval.llm_client.model_name} {prompt['name']} {prompt['version']}",
        "judge": f"{judge.model} {judge.faithfulness_version}", "replicas": str(ctx.eval.replicas),
    }


def run_experiment(
    ctx: GoldenContext, tracer: Tracer, items: Sequence[GoldenItem], meta: Dict[str, Any], name: str, label: Optional[str],
) -> Tuple[GoldenRun, ExperimentReport]:
    by_id = {item.id: item for item in items}
    results: List[GoldenResult] = []

    def task(item_id: str) -> ItemOutcome:
        item = by_id[item_id]
        result = evaluate_item(ctx, item)
        results.append(result)
        log_item(len(results), len(items), item, result)
        return outcome(result)

    complete = True
    report = ExperimentReport(experiment_id=None, url=None, unlinked=[i.id for i in items])
    experiment = run_name(ctx.config_name, label)
    try:
        report = tracer.run_experiment(
            dataset=name, run_name=experiment,
            description=f"golden eval, retrieval config {ctx.config_name}, {ctx.eval.replicas} judge pass(es)",
            metadata=experiment_metadata(ctx), item_ids=[i.id for i in items], task=task,
        )
    except DailyQuotaExhausted as exc:
        logger.error("%s: stopping after %d items; re-run after the reset (cached items cost nothing)", exc, len(results))
        complete = False
    run_result = finish_run(ctx, results, complete, {**meta, "langfuse": {
        "dataset": name, "run_name": experiment, "experiment_id": report.experiment_id,
        "unlinked": report.unlinked,
    }})
    return run_result, report


# ---------- plan: what a run would cost, before it runs ----------

# Observations per item, counted on the Day 26 spike's trace and the spans this module adds:
# experiment-item-run, experiment-item-task, served_retrieval + its 5 retrieval spans, answer, decomposition,
# compression, judge, experiment-item-evaluation + its evaluator span; 6 per sub-query (retrieve, its 5
# spans); parent_expansion per sub-query, or one rerank + one parent_expansion per turn with a reranker
# (Day 28); 3 judge spans per pass; 1 eval_generation per uncached answer.
FIXED_OBSERVATIONS = 14
PER_SUB_QUERY = 6
RERANKED_TURN = 2
PER_JUDGE_PASS = 3


@dataclass
class Plan:
    items: int
    answers: int
    judge_calls: int
    observations: int
    scores: int

    @property
    def gemini_calls(self) -> int:
        return self.answers + self.judge_calls

    @property
    def langfuse_units(self) -> int:
        """Langfuse's billable units: traces + observations + scores."""
        return self.items + self.observations + self.scores


def _planned_scores(item: GoldenItem) -> int:
    retrieval = 3 if item.scores_retrieval else 0
    coverage = 0 if item.type == "negative" else 1
    return 2 + retrieval + 2 + coverage  # confidence, grounding; hit/recall/mrr; faithfulness, relevance; coverage


def plan(ctx: GoldenContext, items: Sequence[GoldenItem]) -> Plan:
    """Prepare each item's prompt (retrieval only: the embeddings come from their cache) and look the answer
    and every verdict up in the cache. An uncached answer means 1 call plus all its judge calls."""
    result = Plan(items=len(items), answers=0, judge_calls=0, observations=0, scores=0)
    per_answer_judges = PER_JUDGE_PASS * ctx.eval.replicas
    for item in items:
        prepared = prepare_answer(
            ctx.eval.retrieval_service, QueryDecomposer(), SimpleContextCompressor(), ctx.eval.llm_client,
            query=item.question, user_id=ctx.eval.user_id, doc_version=0, top_k=ctx.eval.top_k,
            mode=item.mode, recent_messages=item.recent_messages(), scope=ctx.corpus.scope(item.scope),
            project_instructions=None,
        )
        answer = cached_answer(replace(ctx.eval, mode=item.mode), prepared.prompt)
        if answer is None:
            result.answers += 1
            result.judge_calls += per_answer_judges
        else:
            result.judge_calls += ctx.eval.judge.uncached_calls(
                material=faithfulness_material(item, prepared.context.chunks), question=judged_question(item),
                points=item.expected_points, answer=answer, replicas=ctx.eval.replicas,
            )
        parts = len(prepared.context.sub_queries)
        result.observations += (
            FIXED_OBSERVATIONS + PER_SUB_QUERY * parts + per_answer_judges
            + (RERANKED_TURN if prepared.context.ranking is not None else parts)
            + (1 if answer is None else 0)
        )
        result.scores += _planned_scores(item)
    return result
