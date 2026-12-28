"""The retrieval confidence scale and every threshold compared against it (B2).

Confidence is 0–100. Comparing it against 0–1 literals is how B2 happened (0.7 / 0.3 grounding on POST /chat,
a 0.3 forced-web cap), so code compares only against these names.

Since Day 26 (Decision 7A) the score is a fitted probability that the user's documents hold the answer: P(a
labelled page is in the served top 5) × 100, from raw retrieval signals of the user's documents only. The
heuristic it replaced (best normalised score + counts, halved and capped by a keyword / example check) had an
AUC of 0.267 on the golden set, i.e. it ranked misses above hits; the fit has 0.989 (held out).
"""
import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, Literal, Mapping, Sequence, Tuple, Union

CONFIDENCE_MIN = 0.0
CONFIDENCE_MAX = 100.0

GROUNDING_STRICT_MIN = 70.0
GROUNDING_LOOSE_MIN = 30.0
# Answers below this are logged to failed_queries for later analysis.
LOW_CONFIDENCE_BELOW = 30.0

# Below this, retrieval asks Tavily for 3 web results instead of 2 (the keyword / example heuristic asks for 3
# too). It decides the web result count only, never the score.
WEB_FALLBACK_BELOW = 60.0
# Decision 9: the score measures the user's documents only. When web chunks made the served top 5 and the
# documents score below loose, the turn grounds loose: never "none" (the web pages were found and are
# given), never "strict" (they are not the student's material, and strict forbids bridging them).
WEB_ONLY_CONFIDENCE = GROUNDING_LOOSE_MIN

GroundingLevel = Literal["strict", "loose", "none"]

# The margin compares the best cosine with the 5th best (production serves a top 5): a question the
# documents answer has one passage that stands out, an off-topic one gets a flat list.
MARGIN_RANK = 5

# The fit (python -m eval.confidence_fit, 2026-12-24, eval/results/2026-12-24-confidence-fit.md): logistic
# regressions on retrieval_v1 (50 hits, 5 misses, 6 negatives), golden_v1 held out. PROVISIONAL: 5 misses and
# 6 negatives is thin. Re-fitted on the pool of 20 on Day 28 and not adopted: golden AUC against misses and
# negatives fell from 0.989 to 0.985 (eval/results/2026-12-28-pool-20-confidence-fit.md).
# Full model: cosine, ts_rank_cd and the margin (AUC hit vs miss + negatives 0.989 / golden 0.985).
FIT_INTERCEPT = -9.519
FIT_COSINE = 10.326
FIT_KEYWORD = 1.045
FIT_MARGIN = 63.732
# Cosine-only model (0.882 / golden 0.978). It is the guard that holds in any scope: the best cosine of an
# off-topic question can only fall when the scope shrinks (a maximum over fewer chunks), while the margin
# grows (a few chunks spread more than many), so the margin alone must never make a turn strict.
COSINE_INTERCEPT = -12.828
COSINE_WEIGHT = 20.590


@dataclass(frozen=True)
class RetrievalSignals:
    """Raw retrieval scores of one query, before min-max normalisation. Normalised scores always put the
    best candidate at 1.0, so they can't say whether the best candidate is any good (B2); these can."""
    best_cosine: float  # pgvector cosine similarity of the best vector candidate (0 without an embedding)
    best_keyword: float  # ts_rank_cd of the best full-text candidate (0 when nothing matches)
    cosine_margin: float  # best cosine − the MARGIN_RANK-th best; 0 with fewer candidates (not measurable)
    vector_candidates: int  # how many vector candidates the search returned

    def as_dict(self) -> Dict[str, Union[float, int]]:
        return asdict(self)


def signals_from(vector_scores: Sequence[float], keyword_scores: Sequence[float]) -> RetrievalSignals:
    cosines = sorted(vector_scores, reverse=True)
    best = cosines[0] if cosines else 0.0
    margin = best - cosines[MARGIN_RANK - 1] if len(cosines) >= MARGIN_RANK else 0.0
    return RetrievalSignals(
        best_cosine=best, best_keyword=max(keyword_scores, default=0.0), cosine_margin=margin,
        vector_candidates=len(cosines),
    )


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z)) if z >= -700 else 0.0


def combined_score(p_full: float, p_cosine: float, vector_candidates: int) -> float:
    """The 0–100 score from the two fitted probabilities (eval.confidence_fit uses this too, with fresh fits).

    With MARGIN_RANK or more candidates: 100 × min(P_full, P_cosine), so strict needs both the full model and
    a cosine above every off-topic question seen (P_cosine ≥ 0.7 ⇔ cosine ≥ 0.664; negatives reached 0.624).
    With fewer (a scope of 1–4 chunks, or a client asking top_k < 5), the margin can't be measured: the score
    is GROUNDING_STRICT_MIN × P_cosine, continuous and always below strict, because a handful of chunks can't
    show that one passage stands out."""
    if vector_candidates < MARGIN_RANK:
        return GROUNDING_STRICT_MIN * p_cosine
    return CONFIDENCE_MAX * min(p_full, p_cosine)


def score_from_signals(signals: RetrievalSignals) -> float:
    p_full = _sigmoid(
        FIT_INTERCEPT + FIT_COSINE * signals.best_cosine + FIT_KEYWORD * signals.best_keyword
        + FIT_MARGIN * signals.cosine_margin
    )
    p_cosine = _sigmoid(COSINE_INTERCEPT + COSINE_WEIGHT * signals.best_cosine)
    return combined_score(p_full, p_cosine, signals.vector_candidates)


def grounding_level(confidence: float) -> GroundingLevel:
    if confidence >= GROUNDING_STRICT_MIN:
        return "strict"
    if confidence >= GROUNDING_LOOSE_MIN:
        return "loose"
    return "none"


def with_web_pages(document_confidence: float, served: Sequence[Mapping[str, Any]]) -> Tuple[float, bool]:
    """Decision 9 applied to the chunks that are served: (the turn's confidence, whether web pages set it)."""
    web_only = document_confidence < GROUNDING_LOOSE_MIN and any(
        c["metadata"].get("source_type") == "web" for c in served
    )
    return (WEB_ONLY_CONFIDENCE if web_only else document_confidence), web_only
