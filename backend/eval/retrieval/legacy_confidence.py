"""The confidence heuristic B2 replaced on Day 26, reproduced from a served hybrid_retrieve payload.

The retrieval eval reports it next to the fitted score, so one run shows before and after on identical
retrieval. That matters for `--config web`, whose Tavily results differ from run to run, so two runs on two
commits would compare different inputs. Exact: on 2026-12-24 it reproduced every served confidence of the
last run on the old code (`results/2026-12-24-baseline-before-confidence.json`, all 61 questions).
"""
from typing import Any, Dict, List

FORCED_WEB_CAP = 30.0
WEB_RESCORE_BELOW = 40.0
WEB_CONFIDENCE_FLOOR = 40.0
WEB_CONFIDENCE_CEILING = 75.0
EXAMPLE_WORDS = ("example", "numeric", "calculate", "show me", "demonstrate", "instance", "case", "illustration")


def legacy_confidence(query: str, served: Dict[str, Any], top_k: int) -> float:
    """``served["all_candidates"]``'s local entries are the fused top-k in order, each with its hybrid score as
    ``score``; ``served["results"]`` is the reranked top 5."""
    combined: List[Dict[str, Any]] = [c for c in served["all_candidates"] if c["metadata"].get("source_type") != "web"]
    confidence = 0.0
    if combined:
        best = combined[0]["score"]
        score_part = min(50.0, best * 50)
        count_part = min(30.0, sum(1 for c in combined if c["score"] > 0.3) / top_k * 30)
        if len(combined) >= 2:
            top3 = sum(c["score"] for c in combined[:3]) / min(3, len(combined))
            distribution_part = min(20.0, top3 / best * 20) if best > 0 else 0.0
        else:
            distribution_part = 0.0
        confidence = score_part + count_part + distribution_part

    query_lower = query.lower()
    keywords = [w for w in query_lower.split() if len(w) > 4]
    needs_example = any(word in query_lower for word in EXAMPLE_WORDS)
    texts = [c.get("text", "").lower() for c in combined]
    has_match = any(any(k in t for k in keywords) for t in texts)
    has_example = any("example" in t or "e.g." in t or any(ch.isdigit() for ch in t) for t in texts)
    forced = False
    if keywords and not has_match:
        confidence *= 0.5
        forced = True
    elif needs_example and not has_example:
        confidence *= 0.6
        forced = True
    if forced:
        confidence = min(confidence, FORCED_WEB_CAP)
    confidence = max(0.0, min(100.0, confidence))

    reranked = served["results"]
    if any(r["metadata"].get("source_type") == "web" for r in reranked) and confidence < WEB_RESCORE_BELOW:
        top_scores = [r.get("score", 0) for r in reranked[:3]]
        average = sum(top_scores) / len(top_scores) if top_scores else 0
        confidence = max(confidence, min(WEB_CONFIDENCE_CEILING, WEB_CONFIDENCE_FLOOR + len(reranked) * 5 + average * 20))
    return confidence
