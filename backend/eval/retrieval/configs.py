"""Named retrieval configurations. `baseline` is production's retrieval with web search off."""
from dataclasses import dataclass
from typing import Dict

from app.retrieval.context_assembly import CHAT_TOP_K
from app.retrieval.retrieval_service import FUSION_KEYWORD_WEIGHT, FUSION_VECTOR_WEIGHT

# Production's own value, never a copy: a copy kept every eval green while the chat's value changed (Day 27).
SERVED_TOP_K = CHAT_TOP_K
# Where Hit / Recall / MRR "@5" are cut. Fixed: it must not follow the served top_k, or Recall@5 would become
# Recall@10 the day the chat retrieves 10.
METRIC_K = 5
DEEP_TOP_K = 10


@dataclass(frozen=True)
class RetrievalConfig:
    name: str
    description: str
    vector_weight: float = FUSION_VECTOR_WEIGHT
    keyword_weight: float = FUSION_KEYWORD_WEIGHT
    web_search_enabled: bool = False
    top_k: int = SERVED_TOP_K  # each search's depth and the pool after fusion; 5 are served from it either way
    rerank: bool = False


CONFIGS: Dict[str, RetrievalConfig] = {
    config.name: config
    for config in (
        RetrievalConfig("baseline", f"production: a pool of {SERVED_TOP_K} by fusion "
                        f"({FUSION_VECTOR_WEIGHT} vector / {FUSION_KEYWORD_WEIGHT} full-text), web off"),
        RetrievalConfig("vector_only", "vector half alone (1.0 / 0.0), web off", 1.0, 0.0),
        RetrievalConfig("keyword_only", "BM25 half alone (0.0 / 1.0), web off", 0.0, 1.0),
        RetrievalConfig(
            "web", "production fusion with Tavily on: how many of the five places web pages take",
            web_search_enabled=True,
        ),
        # Day 28 (R1): the pool of 20 the chat adopted, as measured then, and the same pool with the model on top.
        RetrievalConfig("fusion_20", "production fusion over a pool of 20, no reranker, web off", top_k=20),
        RetrievalConfig("rerank_20", "a pool of 20 reranked by Gemini, web off", top_k=20, rerank=True),
        RetrievalConfig(
            "web_rerank_20", "a pool of 20 documents plus Tavily's chunks, reranked together",
            web_search_enabled=True, top_k=20, rerank=True,
        ),
    )
}
