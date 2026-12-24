"""Generation metrics and agreement statistics in plain Python.

Faithfulness is supported claims / all claims of one answer, so a long answer can't hide one
invented fact behind many true ones any more than a short one can. Claim-level rates
(contradicted, not_in_context) are pooled over all claims of a slice.
"""
import random
from collections import Counter
from statistics import fmean, median
from typing import Dict, Hashable, List, Optional, Sequence, Tuple

from eval.generation.judge import FaithfulnessVerdict

GROUNDING_BANDS = ("strict", "loose", "none")


def faithfulness_score(verdict: FaithfulnessVerdict) -> Optional[float]:
    """None for an answer with no claims (a pure refusal): there is nothing to be faithful about."""
    if not verdict.claims:
        return None
    return sum(1 for c in verdict.claims if c.verdict == "supported") / len(verdict.claims)


def faithfulness_label(verdict: FaithfulnessVerdict) -> str:
    """The answer's worst claim: the label calibration compares with the references and replicas are
    compared on."""
    verdicts = {c.verdict for c in verdict.claims}
    if not verdicts:
        return "no_claims"
    if "contradicted" in verdicts:
        return "contradicted"
    if "not_in_context" in verdicts:
        return "not_in_context"
    return "supported"


COVERAGE_WEIGHTS: Dict[str, float] = {"present": 1.0, "partial": 0.5, "missing": 0.0}


def coverage_score(verdicts: Sequence[str]) -> float:
    """Share of expected points the answer covers, a partial point counting half (cov-v1, Decision 5A)."""
    if not verdicts:
        raise ValueError("coverage of no points")
    return sum(COVERAGE_WEIGHTS[v] for v in verdicts) / len(verdicts)


def median_of(values: Sequence[Optional[float]]) -> Optional[float]:
    """The decision value of several judge passes' scores (Day 26). Claims are split differently on each
    pass, so there is no per-claim majority; the median of the per-answer scores is what a majority of
    passes reach (with 3 passes, the middle one). Passes with no score (a refusal has no claims) are
    left out; None when none scored."""
    scored = [v for v in values if v is not None]
    return median(scored) if scored else None


def rate(numerator: int, denominator: int) -> Optional[float]:
    return numerator / denominator if denominator else None


# ---------- judge replicas (Day 26) ----------

# One judge pass is a screening number; anything that decides something (the strict-band gate, a
# before/after faithfulness claim) takes the majority of DECISION_REPLICAS passes (owner, Day 26:
# calibration v2 passed at exactly 0.85 with one pass, and both "stricter" disagreements were one
# pass that its replica didn't repeat).
DECISION_REPLICAS = 3
NO_MAJORITY = "no_majority"
Agreement = str  # "unanimous" | "majority" | "no_majority"


def majority(labels: Sequence[str]) -> Tuple[str, Agreement]:
    """The label more than half the replicas gave, or NO_MAJORITY. A tie never picks a side: with
    an even count or three different labels there is no majority, and the item is reported as split."""
    if not labels:
        raise ValueError("majority of no labels")
    label, count = Counter(labels).most_common(1)[0]
    if count == len(labels):
        return label, "unanimous"
    if count * 2 > len(labels):
        return label, "majority"
    return NO_MAJORITY, "no_majority"


# ---------- agreement ----------

def percent_agreement(a: Sequence[Hashable], b: Sequence[Hashable]) -> float:
    _check_pairs(a, b)
    return sum(1 for x, y in zip(a, b) if x == y) / len(a)


def cohen_kappa(a: Sequence[Hashable], b: Sequence[Hashable]) -> Optional[float]:
    """κ = (pₒ − pₑ) / (1 − pₑ). None when pₑ = 1 (both raters used one and the same label for
    everything): agreement is then guaranteed and says nothing about the judge."""
    _check_pairs(a, b)
    n = len(a)
    observed = percent_agreement(a, b)
    count_a, count_b = Counter(a), Counter(b)
    expected = sum(count_a[label] * count_b[label] for label in set(a) | set(b)) / (n * n)
    if expected >= 1.0:
        return None
    return (observed - expected) / (1 - expected)


def weighted_kappa(a: Sequence[Hashable], b: Sequence[Hashable], order: Sequence[Hashable]) -> Optional[float]:
    """Linearly weighted κ for ordinal labels: a one-step disagreement (full vs partial) costs half
    of a two-step one (full vs off_topic)."""
    _check_pairs(a, b)
    position = {label: i for i, label in enumerate(order)}
    unknown = (set(a) | set(b)) - set(position)
    if unknown:
        raise ValueError(f"labels outside the order: {sorted(map(str, unknown))}")
    steps = max(len(order) - 1, 1)
    n = len(a)

    def disagreement(x: Hashable, y: Hashable) -> float:
        return abs(position[x] - position[y]) / steps

    observed = sum(disagreement(x, y) for x, y in zip(a, b)) / n
    count_a, count_b = Counter(a), Counter(b)
    expected = sum(count_a[x] * count_b[y] * disagreement(x, y) for x in count_a for y in count_b) / (n * n)
    if expected == 0:
        return None
    return 1 - observed / expected


def _check_pairs(a: Sequence[Hashable], b: Sequence[Hashable]) -> None:
    if len(a) != len(b) or not a:
        raise ValueError("agreement needs two equally long, non-empty label lists")


# ---------- paired comparison ----------

def paired_difference(
    after: Sequence[float], before: Sequence[float], resamples: int = 2000, alpha: float = 0.05, seed: int = 0
) -> Tuple[float, Tuple[float, float]]:
    """Mean of (after − before) over questions both models answered, with a percentile bootstrap
    interval that resamples questions, keeping each pair together. Seeded: a re-run gives the
    same interval."""
    if len(after) != len(before) or not after:
        raise ValueError("a paired difference needs two equally long, non-empty lists")
    diffs = [x - y for x, y in zip(after, before)]
    rng = random.Random(seed)
    means = sorted(fmean(rng.choices(diffs, k=len(diffs))) for _ in range(resamples))
    low = means[int((alpha / 2) * resamples)]
    high = means[min(resamples - 1, int((1 - alpha / 2) * resamples))]
    return fmean(diffs), (low, high)


def by_band(values: Sequence[Tuple[str, Optional[float]]]) -> Dict[str, List[float]]:
    """(grounding band, score) pairs → scores per band, dropping answers with no score."""
    bands: Dict[str, List[float]] = {band: [] for band in GROUNDING_BANDS}
    for band, score in values:
        if score is not None:
            bands.setdefault(band, []).append(score)
    return bands
