"""What retrieval spans say about a chunk (Day 23, O1): ids, page, source, scores and length.

Never the chunk's text: retrieval spans show *which* passages ranked where. The text the model
actually saw is recorded once, on the compression span, under the content switch. A file name or URL
is user data too, so it goes through ``tracer.content`` (its length only when content is off).
"""
from typing import Any, Dict, List, Sequence

from app.core.tracing import MAX_LIST_ITEMS, Tracer

SCORE_KEYS = ("score", "hybrid_score", "vector_score", "keyword_score")


def chunk_view(chunk: Dict[str, Any], tracer: Tracer) -> Dict[str, Any]:
    meta = chunk.get("metadata") or {}
    source = meta.get("source_type", "local")
    name = meta.get("url") if source == "web" else meta.get("file_name")
    view: Dict[str, Any] = {
        "id": meta.get("id"),
        "document_id": meta.get("document_id"),
        "page": meta.get("page_num") or meta.get("parent_page"),
        "source": source,
        "name": tracer.content(name) if name else None,
        "chars": len(chunk.get("text") or ""),
    }
    for key in SCORE_KEYS:
        if key in chunk:
            view[key] = round(float(chunk[key]), 4)
    return view


def chunk_views(chunks: Sequence[Dict[str, Any]], tracer: Tracer) -> List[Dict[str, Any]]:
    return [chunk_view(c, tracer) for c in chunks[:MAX_LIST_ITEMS]]
