"""The golden set's retrieval alone: rankings in each item's scope and what reranking its chat turn costs.

No answer and no judge call, so a retrieval or latency question can be settled without spending the day's
quota on verdicts (Day 28). `python -m eval.golden retrieval --config rerank_20 --fresh-rerank`.
"""
import datetime
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import fmean
from typing import Any, Dict, List, Optional, Sequence

from app.retrieval.context_assembly import RERANK_TOP_K, assemble_context
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.query_decomposer import QueryDecomposer
from eval.golden.dataset import GoldenItem
from eval.retrieval import metrics
from eval.retrieval.configs import METRIC_K, RetrievalConfig
from eval.retrieval.corpus import IndexedCorpus
from eval.retrieval.reranking import CachedReranker, rerank_lines, rerank_summary
from eval.retrieval.runner import RESULTS_DIR, _git_state, build_retrieval_service, compare, comparison_lines, page_key

logger = logging.getLogger("eval.golden")

METRICS = ("hit_at_5", "mrr_at_5", "recall_at_5", "pool_recall")


@dataclass
class GoldenRetrieval:
    id: str
    type: str
    served_pages: List[List[Any]]
    hit_at_5: Optional[float]
    mrr_at_5: Optional[float]
    recall_at_5: Optional[float]
    pool_recall: Optional[float]  # of the candidates the five were picked from
    sub_queries: int
    rerank_failure: Optional[str] = None
    rerank_calls: List[Dict[str, Any]] = field(default_factory=list)


def run_retrieval(
    config: RetrievalConfig, corpus: IndexedCorpus, items: Sequence[GoldenItem], dataset: Dict[str, Any],
    reranker: Optional[CachedReranker] = None, against: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """``against``: an earlier golden results JSON (a judged run or one of these)."""
    service = build_retrieval_service(config, corpus, reranker=reranker)
    rows: List[GoldenRetrieval] = []
    for number, item in enumerate(items, start=1):
        scope = corpus.scope(item.scope)
        context = assemble_context(
            service, QueryDecomposer(), SimpleContextCompressor(),
            query=item.question, user_id=corpus.user_id, doc_version=0, top_k=config.top_k, scope=scope,
        )
        if context.ranking is not None:
            results, pool = context.ranking.served, context.ranking.pool
        else:
            served = service.hybrid_retrieve(
                item.question, corpus.user_id, doc_version=0, scope=scope, top_k=config.top_k, rerank_top_k=RERANK_TOP_K,
            )
            results, pool = served["results"], served["all_candidates"]
        pages, pool_pages = [page_key(r) for r in results], [page_key(c) for c in pool]
        relevant = item.relevant_keys
        scored = item.scores_retrieval
        rows.append(GoldenRetrieval(
            id=item.id, type=item.type, served_pages=[list(p) for p in pages],
            hit_at_5=metrics.hit_at_k(pages, relevant, METRIC_K) if scored else None,
            mrr_at_5=metrics.reciprocal_rank(pages, relevant, METRIC_K) if scored else None,
            recall_at_5=metrics.recall_at_k(pages, relevant, METRIC_K) if scored else None,
            pool_recall=metrics.recall_at_k(pool_pages, relevant, len(pool_pages)) if scored else None,
            sub_queries=len(context.sub_queries),
            rerank_failure=context.ranking.failure if context.ranking is not None else None,
            rerank_calls=[asdict(c) for c in reranker.take_calls()] if reranker is not None else [],
        ))
        logger.info("[%d/%d] %s  hit@5=%s", number, len(items), item.id, rows[-1].hit_at_5)

    scored_rows = [r for r in rows if r.hit_at_5 is not None]
    summary: Dict[str, Any] = {
        "scored": len(scored_rows),
        "metrics": {m: fmean(getattr(r, m) for r in scored_rows) for m in METRICS} if scored_rows else {},
        "rerank": rerank_summary(rows),
    }
    if against is not None:
        meta = against["meta"]
        summary["comparison"] = compare(
            rows, {"questions": against["results"], "config": {"name": meta["config"]}, "meta": meta},
        )
    return {
        "meta": {
            "date": datetime.date.today().isoformat(), "config": config.name, "top_k": config.top_k, "git": _git_state(),
            "dataset": dataset, "fresh_rerank": reranker.fresh if reranker is not None else None,
        },
        "summary": summary,
        "results": [asdict(r) for r in rows],
    }


def render(payload: Dict[str, Any]) -> str:
    """Ids and numbers only: the questions come from a private corpus."""
    m, s = payload["meta"], payload["summary"]
    lines = [
        f"# Golden set, retrieval only — {m['config']} — {m['date']}", "",
        f"Dataset `{m['dataset']['path']}` ({m['dataset']['items']} items, sha256 `{m['dataset']['sha256'][:12]}`), commit "
        f"`{m['git']['commit']}`{' (app/ or eval/ had uncommitted changes)' if m['git']['dirty'] else ''}, pool of {m['top_k']}, "
        "web off. No answers, no judge.", "",
        f"| Scored items | Hit@5 | MRR@5 | Recall@5 | Recall of the pool |\n|---|---|---|---|---|\n| {s['scored']} | "
        + " | ".join(f"{s['metrics'][name]:.3f}" if s["metrics"] else "–" for name in METRICS) + " |", "",
    ]
    if s.get("comparison"):
        lines += comparison_lines(s["comparison"])
    if s["rerank"]:
        lines += rerank_lines(s["rerank"])
    return "\n".join(lines)


def write_retrieval(payload: Dict[str, Any], results_dir: Path = RESULTS_DIR, label: Optional[str] = None) -> List[Path]:
    results_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{payload['meta']['date']}-golden-retrieval-{payload['meta']['config']}" + (f"-{label}" if label else "")
    json_path, md_path = results_dir / f"{stem}.json", results_dir / f"{stem}.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(render(payload), encoding="utf-8")
    return [json_path, md_path]
