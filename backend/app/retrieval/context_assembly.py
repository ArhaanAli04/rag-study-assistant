"""Turn a question into the context the model sees: decompose → hybrid retrieve per sub-query →
parent-page expansion → compression.

The chat (services/chat_pipeline.py) and the retrieval eval (eval/retrieval/) both call this, so
the eval measures exactly what the chat sends to the model.
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List

from app.core.tracing import NOOP_TRACER, Tracer
from app.db.scope import DocumentScope
from app.retrieval.context_compressor import SimpleContextCompressor
from app.retrieval.query_decomposer import QueryDecomposer
from app.retrieval.reranker import RerankBudget
from app.retrieval.retrieval_service import RetrievalService
from app.retrieval.trace_views import chunk_views

# How many chunks a chat turn asks each search for. The only definition: no client can choose it, and the evals and
# the CI gate import it, so a change here is measured (Day 27: the frontend, the route and the eval each had a copy).
CHAT_TOP_K = 5
RERANK_TOP_K = 5
MAX_PARENT_BLOCKS = 3


@dataclass
class AssembledContext:
    chunks: List[Dict[str, Any]]
    confidence: float
    fallback_used: bool
    sub_queries: List[str] = field(default_factory=list)
    # One entry per sub-query, in order: its raw retrieval signals (confidence.RetrievalSignals).
    signals: List[Dict[str, float]] = field(default_factory=list)


def assemble_context(
    retrieval_service: RetrievalService,
    query_decomposer: QueryDecomposer,
    compressor: SimpleContextCompressor,
    query: str,
    user_id: str,
    doc_version: int,
    top_k: int,
    scope: DocumentScope,
    tracer: Tracer = NOOP_TRACER,
) -> AssembledContext:
    """``scope``: which of the user's documents every sub-query may search (Day 18).

    ``tracer`` (Day 23): the chat passes its own, so these steps appear in the chat's trace; the eval
    leaves the no-op default and is never traced."""
    all_context_chunks: List[Dict[str, Any]] = []
    confidence = 0.0
    fallback_used = False
    signals: List[Dict[str, float]] = []
    with tracer.span("decomposition", input=tracer.content(query)) as span:
        sub_queries = query_decomposer.decompose(query)
        span.update(output=tracer.content(list(sub_queries)), metadata={"sub_queries": len(sub_queries)})

    rerank_budget = RerankBudget()  # one for the whole turn
    for subq in sub_queries:
        with tracer.span("retrieve", as_type="retriever", input=tracer.content(subq)) as span:
            retrieval_result = retrieval_service.hybrid_retrieve(
                query=subq, user_id=user_id, doc_version=doc_version, scope=scope,
                top_k=top_k, rerank_top_k=RERANK_TOP_K, rerank_budget=rerank_budget,
            )
            child_chunks = retrieval_result["results"]
            span.update(
                output=chunk_views(child_chunks, tracer),
                metadata={
                    "from_l1_cache": bool(retrieval_result.get("from_l1_cache")),
                    "confidence": round(retrieval_result["confidence"], 2),
                    "web_fallback": retrieval_result["fallback_used"],
                    # Decision 9: grounded loose on web pages, not logged as a failed query; findable here.
                    "web_only": bool(retrieval_result.get("web_only")),
                    "signals": retrieval_result["signals"],
                    "results": len(child_chunks),
                },
            )
        all_candidates = retrieval_result.get("all_candidates", child_chunks)

        with tracer.span("parent_expansion") as span:
            parent_chunks = retrieval_service.expand_to_parent_context(
                top_results=child_chunks,
                all_results=all_candidates,
                max_parents=MAX_PARENT_BLOCKS,
            )
            span.update(output=chunk_views(parent_chunks, tracer), metadata={"parents": len(parent_chunks)})
        all_context_chunks.extend(child_chunks + parent_chunks)
        confidence = max(confidence, retrieval_result["confidence"])
        signals.append(retrieval_result["signals"])
        fallback_used = fallback_used or retrieval_result["fallback_used"]

    with tracer.span("compression") as span:
        compressed = compressor.compress(all_context_chunks)
        # The only span with passage text: exactly what the model is given (under the content switch).
        span.update(
            output=tracer.content([c.get("text", "") for c in compressed]),
            metadata={"chunks_in": len(all_context_chunks), "chunks_out": len(compressed),
                      "chunks": chunk_views(compressed, tracer)},
        )

    return AssembledContext(
        chunks=compressed,
        confidence=confidence,
        fallback_used=fallback_used,
        sub_queries=list(sub_queries),
        signals=signals,
    )
