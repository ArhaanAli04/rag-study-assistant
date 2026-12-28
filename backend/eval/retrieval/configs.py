"""Named retrieval configurations. `baseline` is production's retrieval with web search off."""
from dataclasses import dataclass
from typing import Dict

from app.retrieval.context_assembly import CHAT_TOP_K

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
    vector_weight: float = 0.6
    keyword_weight: float = 0.4
    web_search_enabled: bool = False
    top_k: int = SERVED_TOP_K  # each search's depth and the pool after fusion; 5 are served from it either way
    rerank: bool = False


CONFIGS: Dict[str, RetrievalConfig] = {
    config.name: config
    for config in (
        RetrievalConfig("baseline", f"production: a pool of {SERVED_TOP_K} by fusion (0.6 vector / 0.4 full-text), web off"),
        RetrievalConfig("vector_only", "vector half alone (1.0 / 0.0), web off", 1.0, 0.0),
        RetrievalConfig("keyword_only", "BM25 half alone (0.0 / 1.0), web off", 0.0, 1.0),
        RetrievalConfig(
            "web", "production fusion with Tavily on: where the flat 0.5 web score lands",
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
