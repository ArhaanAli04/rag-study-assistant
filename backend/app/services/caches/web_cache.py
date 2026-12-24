import json
import logging
from typing import Any, Dict, List, Optional

import redis

WEB_CACHE_TTL_SECONDS = 3600  # 1 hour

logger = logging.getLogger("rag_assistant.web_cache")


class WebCache:
    """Tavily chunks without embeddings (they are re-embedded on a hit), shared by all users.

    Fails open (Day 26): web results are optional, so a Redis error is a miss on read and a skipped write,
    never a failed chat turn. Before, hybrid_retrieve's catch-all hid these; the shared 25 MB Key Value can
    refuse a SETEX when it is full."""

    def __init__(self, redis_client: redis.Redis) -> None:
        self.redis = redis_client

    def get(self, query: str) -> Optional[List[Dict[str, Any]]]:
        try:
            val = self.redis.get(f"websearch:{query}")
        except redis.RedisError as exc:
            logger.warning("Web cache read failed (%s); treating it as a miss", type(exc).__name__)
            return None
        if not val:
            return None
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return None  # a corrupt entry is a miss; the fresh result overwrites it

    def set(self, query: str, results: List[Dict[str, Any]]) -> None:
        try:
            self.redis.setex(f"websearch:{query}", WEB_CACHE_TTL_SECONDS, json.dumps(results))
        except redis.RedisError as exc:
            logger.warning("Web cache write failed (%s); the result is not cached", type(exc).__name__)
