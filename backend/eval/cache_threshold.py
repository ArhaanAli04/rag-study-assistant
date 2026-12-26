"""Is there a similarity threshold at which the semantic cache is safe and useful? (CO5, Day 27)

The first run said no, so the cache matches exactly until Day 32, which can re-run this on its own embeddings.

    python -m eval.cache_threshold [--label x]     (run from backend/, with the eval project's GEMINI_API_KEY)

A pair is (A, whose answer is stored; B, asked later). "same" = each one's stored answer fully answers the other. "context" =
the words match but the meaning is in the chat before them, so they are reported apart: no threshold can decide them.
Every text is embedded once (cached on disk afterwards); no database, no Redis, no LLM call.
"""
import argparse
import datetime
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Literal, Sequence, Tuple

import numpy as np

from app.core.gemini import build_gemini_client
from app.retrieval.embeddings import EMBEDDING_DIM, EMBEDDING_MODEL, EmbeddingService
from eval.retrieval.embedding_cache import CachedEmbeddingService
from eval.retrieval.key_guard import assert_eval_key
from eval.retrieval.rate_limit import EMBEDDING_RPM, EMBEDDING_TPM, RateLimiter
from eval.retrieval.runner import RESULTS_DIR

PAIRS_PATH = Path(__file__).resolve().parent / "datasets" / "cache_pairs_v1.jsonl"
THRESHOLDS = (0.80, 0.82, 0.84, 0.86, 0.88, 0.90, 0.92, 0.94, 0.95, 0.96, 0.97, 0.98, 0.99)
OLD_THRESHOLD = 0.92  # the cache's until Day 27, never measured before
SAFETY_MARGIN = 0.01  # above the most similar different-intent pair (owner, Day 27)
MIN_RECALL = 0.20  # below it the cache is an exact-match cache in practice: stop and ask the owner (Decision 5)
LISTED = 12

Label = Literal["same", "different", "context"]
logger = logging.getLogger("eval.cache_threshold")


@dataclass(frozen=True)
class Pair:
    id: str
    label: Label
    a: str
    b: str


@dataclass(frozen=True)
class Scored:
    pair: Pair
    similarity: float


def load_pairs(path: Path = PAIRS_PATH) -> List[Pair]:
    pairs: List[Pair] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        raw = json.loads(line)
        if raw["label"] not in ("same", "different", "context"):
            raise ValueError(f"line {number}: unknown label {raw['label']!r}")
        pairs.append(Pair(raw["id"], raw["label"], raw["a"], raw["b"]))
    if len({p.id for p in pairs}) != len(pairs):
        raise ValueError("duplicate pair ids")
    return pairs


def score(pairs: Sequence[Pair], embeddings: EmbeddingService) -> List[Scored]:
    """Cosine of the raw questions, embedded by EmbeddingService.embed_texts: as the semantic cache did until Day 27."""
    texts = sorted({t for p in pairs for t in (p.a, p.b)})
    vectors = dict(zip(texts, embeddings.embed_texts(texts)))

    def cosine(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))

    return [Scored(p, cosine(vectors[p.a], vectors[p.b])) for p in pairs]


def of(scored: Sequence[Scored], label: Label) -> List[Scored]:
    return sorted((s for s in scored if s.pair.label == label), key=lambda s: -s.similarity)


def chosen_threshold(scored: Sequence[Scored]) -> float:
    return of(scored, "different")[0].similarity + SAFETY_MARGIN


def at(scored: Sequence[Scored], threshold: float) -> Tuple[int, int]:
    """(right hits, false hits) the cache would serve at this threshold."""
    return (sum(1 for s in of(scored, "same") if s.similarity >= threshold),
            sum(1 for s in of(scored, "different") if s.similarity >= threshold))


def render(scored: Sequence[Scored], date: str) -> str:
    same, different, context = of(scored, "same"), of(scored, "different"), of(scored, "context")
    chosen = chosen_threshold(scored)
    right, _ = at(scored, chosen)
    recall = right / len(same)

    def row(name: str, threshold: float) -> str:
        hits, false = at(scored, threshold)
        precision = f"{hits / (hits + false):.3f}" if hits + false else "–"
        return f"| {name} | {hits} / {len(same)} ({hits / len(same):.2f}) | {false} / {len(different)} | {precision} |"

    def listing(rows: Sequence[Scored]) -> List[str]:
        return ["| Cosine | Pair | A (stored) | B (asked later) |", "|---|---|---|---|",
                *[f"| {s.similarity:.3f} | {s.pair.id} | {s.pair.a} | {s.pair.b} |" for s in rows], ""]

    lines = [
        f"# Semantic cache threshold — {date}",
        "",
        f"`{PAIRS_PATH.name}`: {len(same)} same-intent, {len(different)} different-intent, {len(context)} context-dependent "
        "pairs, written by Claude, labels reviewed by the owner.",
        "",
        f"**Embedding path:** `EmbeddingService.embed_texts` on the raw question ({EMBEDDING_MODEL}, {EMBEDDING_DIM} "
        "dimensions), as `SemanticCache` did until Day 27. No normalization of the text first (retrieval's own query "
        "embedding lower-cases and strips punctuation).",
        "",
        "## Result",
        "",
        f"- Highest different-intent similarity: **{different[0].similarity:.4f}** ({different[0].pair.id}). Threshold = that + "
        f"{SAFETY_MARGIN} = **{chosen:.4f}**.",
        f"- Recall at that threshold: **{right} of {len(same)} same-intent pairs ({recall:.2f})**. Stop rule (below "
        f"{MIN_RECALL:.2f}): {'**triggered**' if recall < MIN_RECALL else 'not triggered'}.",
        f"- False hits: 0 of {len(different)} by construction. Rule of three: the true rate on questions like these could still "
        f"be up to about 3 / {len(different)} = {3 / len(different):.1%} (95%), and the threshold was chosen on these same pairs.",
        "",
        "| Threshold | Same-intent caught (recall) | False hits | Precision |",
        "|---|---|---|---|",
        *[row(f"{t:.2f}{' (until Day 27)' if t == OLD_THRESHOLD else ''}", t) for t in THRESHOLDS],
        row(f"**{chosen:.4f} (chosen)**", chosen),
        "",
        "Precision here depends on this set's mix of pairs, not on real traffic: compare rows, don't quote it.",
        "",
    ]
    lines += [
        "## Context-dependent follow-ups", "",
        f"{sum(1 for s in context if s.similarity >= chosen)} of {len(context)} would hit at the chosen threshold, each with an "
        "answer about another topic. Only skipping turns with history prevents that.", "", *listing(context),
        "## Most similar different-intent pairs", "", *listing(different[:LISTED]),
        "## Same-intent pairs, most similar first", "", *listing(same),
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.cache_threshold", description=__doc__)
    parser.add_argument("--label", help="suffix for the report's file name")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    assert_eval_key()
    embeddings = CachedEmbeddingService(build_gemini_client(), limiter=RateLimiter(EMBEDDING_RPM, EMBEDDING_TPM))
    try:
        scored = score(load_pairs(), embeddings)
        calls = embeddings.api_calls
    finally:
        embeddings.close()
    date = datetime.date.today().isoformat()
    path = RESULTS_DIR / f"{date}-cache-threshold{'-' + args.label if args.label else ''}.md"
    path.write_text(render(scored, date), encoding="utf-8")
    counts: Dict[str, int] = {label: len(of(scored, label)) for label in ("same", "different", "context")}
    logger.info("threshold %.4f, pairs %s, %d API calls, wrote %s", chosen_threshold(scored), counts, calls, path.name)


if __name__ == "__main__":
    main()
