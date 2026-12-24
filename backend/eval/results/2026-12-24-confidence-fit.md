# Confidence fit — 2026-12-24

Raw retrieval signals vs "a labelled page is in the served top 5" (B2, Decision 7). Fitted on retrieval_v1 (negatives = 0), golden_v1 held out. AUC 0.5 = no signal; **hit vs miss** is the definition of the reports' 0.267 (answerable items only), **hit vs rest** adds the negatives (the fit's target). Embedding API calls 0 (cache hits 545); no other Gemini call. "At collect time" is the confidence the code produced when the signals were collected (before Day 26's change: the old heuristic).

**Full model:** P_full = σ(-9.519 + 10.326 × best_cosine + 1.045 × best_keyword + 63.732 × cosine_margin)

**Cosine-only model:** P_cosine = σ(-12.828 + 20.590 × best_cosine)

**Production rule** (`confidence.combined_score`): with ≥ 5 vector candidates 100 × min(P_full, P_cosine); with fewer, 70 × P_cosine (never strict). A turn takes its sub-queries' maximum.

## retrieval_v1 (fit set): 50 hits, 5 misses, 6 negatives

| Signal | AUC hit vs miss | AUC hit vs rest |
|---|---|---|
| at collect time | 0.328 | 0.615 |
| best_cosine | 0.740 | 0.882 |
| best_keyword | 0.628 | 0.823 |
| cosine_margin | 0.992 | 0.991 |
| full model alone | 0.976 | 0.989 |
| fitted | 0.976 | 0.989 |
| fitted, leave-one-out | – | 0.967 |

Bands (strict ≥ 70, loose ≥ 30):

| Band | at collect time: answerable (Hit@5 rate) / negatives | fitted: answerable (Hit@5 rate) / negatives |
|---|---|---|
| strict | 25 (0.840) / 0 | 45 (1.000) / 0 |
| loose | 30 (0.967) / 4 | 9 (0.556) / 0 |
| none | 0 (–) / 2 | 1 (0.000) / 6 |

Negatives, misses, watched items, the 30.0 cluster and answerable items whose band changed:

| Item | Type | Label | At collect time | Fitted | best cosine | best ts_rank_cd | margin | sub-queries |
|---|---|---|---|---|---|---|---|---|
| g-012 | generated | 0 | 77.8 strict | 8.0 none | 0.615 | 0.500 | 0.003 | 1 |
| g-017 | generated | 0 | 62.7 loose | 55.4 loose | 0.709 | 1.500 | 0.013 | 1 |
| g-020 | generated | 0 | 73.3 strict | 48.7 loose | 0.740 | 0.900 | 0.014 | 1 |
| g-023 | generated | 0 | 71.4 strict | 53.2 loose | 0.757 | 0.900 | 0.014 | 1 |
| g-038 | generated | 0 | 86.0 strict | 58.0 loose | 0.714 | 0.800 | 0.026 | 1 |
| n-01 | negative | 0 | 30.0 loose | 5.5 none | 0.574 | 0.000 | 0.012 | 1 |
| n-02 | negative | 0 | 64.2 loose | 4.0 none | 0.501 | 0.200 | 0.015 | 1 |
| n-03 | negative | 0 | 30.0 loose | 1.4 none | 0.504 | 0.000 | 0.001 | 1 |
| n-04 | negative | 0 | 65.4 loose | 3.1 none | 0.526 | 0.600 | 0.000 | 1 |
| n-05 | negative | 0 | 28.0 none | 6.4 none | 0.517 | 0.000 | 0.023 | 1 |
| n-06 | negative | 0 | 28.2 none | 25.3 none | 0.624 | 0.400 | 0.025 | 1 |
| g-001 | generated | 1 | 63.9 loose | 74.8 strict | 0.684 | 0.600 | 0.046 | 1 |
| g-006 | generated | 1 | 57.1 loose | 94.8 strict | 0.764 | 1.500 | 0.088 | 1 |
| g-007 | generated | 1 | 54.2 loose | 95.6 strict | 0.773 | 0.800 | 0.117 | 1 |
| g-010 | generated | 1 | 63.5 loose | 72.7 strict | 0.671 | 0.800 | 0.134 | 1 |
| g-013 | generated | 1 | 66.5 loose | 95.1 strict | 0.767 | 1.200 | 0.130 | 1 |
| g-015 | generated | 1 | 56.0 loose | 86.7 strict | 0.714 | 0.700 | 0.092 | 1 |
| g-022 | generated | 1 | 64.7 loose | 95.6 strict | 0.773 | 1.200 | 0.068 | 1 |
| g-025 | generated | 1 | 69.6 loose | 92.5 strict | 0.764 | 0.800 | 0.052 | 1 |
| g-027 | generated | 1 | 55.3 loose | 96.2 strict | 0.780 | 1.000 | 0.073 | 1 |
| g-030 | generated | 1 | 65.0 loose | 79.8 strict | 0.690 | 0.900 | 0.146 | 1 |
| g-031 | generated | 1 | 55.4 loose | 71.2 strict | 0.667 | 1.700 | 0.031 | 1 |
| g-034 | generated | 1 | 55.6 loose | 98.5 strict | 0.828 | 0.900 | 0.092 | 1 |
| g-040 | generated | 1 | 70.5 strict | 52.1 loose | 0.760 | 0.700 | 0.016 | 1 |
| g-041 | generated | 1 | 54.1 loose | 96.1 strict | 0.778 | 1.400 | 0.056 | 1 |
| g-042 | generated | 1 | 63.6 loose | 94.1 strict | 0.758 | 0.700 | 0.074 | 1 |
| g-043 | generated | 1 | 64.6 loose | 98.8 strict | 0.839 | 1.200 | 0.133 | 1 |
| g-045 | generated | 1 | 63.6 loose | 96.7 strict | 0.787 | 1.600 | 0.055 | 1 |
| g-046 | generated | 1 | 57.9 loose | 97.5 strict | 0.801 | 1.700 | 0.060 | 1 |
| g-048 | generated | 1 | 64.9 loose | 78.4 strict | 0.686 | 2.700 | 0.098 | 1 |
| g-050 | generated | 1 | 63.6 loose | 77.2 strict | 0.682 | 1.200 | 0.075 | 1 |
| g-051 | generated | 1 | 56.1 loose | 89.4 strict | 0.726 | 1.300 | 0.107 | 1 |
| h-03 | hard | 1 | 65.0 loose | 96.7 strict | 0.786 | 1.400 | 0.075 | 1 |
| h-07 | hard | 1 | 63.3 loose | 95.7 strict | 0.802 | 0.300 | 0.063 | 1 |
| h-08 | hard | 1 | 56.4 loose | 98.8 strict | 0.836 | 1.100 | 0.070 | 1 |
| h-10 | hard | 1 | 66.0 loose | 95.2 strict | 0.768 | 1.400 | 0.084 | 1 |
| h-11 | hard | 1 | 68.1 loose | 95.7 strict | 0.773 | 1.300 | 0.141 | 1 |

Turns with a sub-query under 5 vector candidates (small-scope rule): none.

## golden_v1 (held out): 30 hits, 1 misses, 8 negatives

| Signal | AUC hit vs miss | AUC hit vs rest |
|---|---|---|
| at collect time | 0.267 | 0.785 |
| best_cosine | 0.967 | 0.978 |
| best_keyword | 0.917 | 0.922 |
| cosine_margin | 1.000 | 0.944 |
| full model alone | 0.967 | 0.985 |
| fitted | 0.967 | 0.989 |

Bands (strict ≥ 70, loose ≥ 30):

| Band | at collect time: answerable (Hit@5 rate) / negatives | fitted: answerable (Hit@5 rate) / negatives |
|---|---|---|
| strict | 20 (0.950) / 2 | 26 (1.000) / 0 |
| loose | 11 (1.000) / 4 | 3 (1.000) / 1 |
| none | 0 (–) / 2 | 2 (0.500) / 7 |

Negatives, misses, watched items, the 30.0 cluster and answerable items whose band changed:

| Item | Type | Label | At collect time | Fitted | best cosine | best ts_rank_cd | margin | sub-queries |
|---|---|---|---|---|---|---|---|---|
| gs-06 | single | 1 | 73.3 strict | 94.8 strict | 0.769 | 1.100 | 0.052 | 1 |
| gs-09 | single | 1 | 72.2 strict | 66.6 loose | 0.656 | 0.800 | 0.091 | 2 |
| gs-25 | conversation | – | 30.0 loose | 31.0 loose | 0.751 | 0.500 | 0.007 | 1 |
| gs-29 | opinion | 0 | 76.9 strict | 23.7 none | 0.629 | 0.400 | 0.022 | 2 |
| gs-33 | negative | 0 | 72.1 strict | 2.0 none | 0.478 | 0.200 | 0.008 | 1 |
| gs-34 | negative | 0 | 30.0 loose | 31.6 loose | 0.608 | 0.100 | 0.037 | 2 |
| gs-35 | negative | 0 | 30.0 loose | 15.0 none | 0.610 | 0.400 | 0.017 | 1 |
| gs-36 | negative | 0 | 77.1 strict | 8.1 none | 0.546 | 0.700 | 0.011 | 1 |
| gs-37 | negative | 0 | 30.0 loose | 5.0 none | 0.547 | 0.400 | 0.008 | 1 |
| gs-38 | negative | 0 | 28.4 none | 26.9 none | 0.574 | 0.000 | 0.041 | 1 |
| gs-39 | negative | 0 | 23.8 none | 7.7 none | 0.509 | 0.000 | 0.028 | 1 |
| gs-40 | negative | 0 | 30.0 loose | 9.6 none | 0.514 | 0.200 | 0.048 | 2 |
| gs-01 | single | 1 | 55.7 loose | 95.7 strict | 0.778 | 0.900 | 0.057 | 1 |
| gs-02 | single | 1 | 71.9 strict | 66.8 loose | 0.744 | 0.800 | 0.027 | 2 |
| gs-03 | single | 1 | 64.7 loose | 82.2 strict | 0.782 | 0.800 | 0.034 | 2 |
| gs-04 | single | 1 | 65.2 loose | 92.4 strict | 0.808 | 1.000 | 0.041 | 1 |
| gs-08 | single | 1 | 64.5 loose | 96.3 strict | 0.781 | 1.500 | 0.170 | 1 |
| gs-12 | single | 1 | 65.4 loose | 97.9 strict | 0.810 | 2.000 | 0.084 | 1 |
| gs-13 | single | 1 | 59.5 loose | 91.3 strict | 0.737 | 0.700 | 0.145 | 2 |
| gs-22 | single | 1 | 63.6 loose | 85.4 strict | 0.709 | 0.500 | 0.060 | 1 |
| gs-24 | conversation | 1 | 65.2 loose | 92.1 strict | 0.742 | 0.600 | 0.074 | 1 |
| gs-26 | conversation | 1 | 64.1 loose | 97.1 strict | 0.793 | 0.300 | 0.176 | 1 |
| gs-28 | conversation | 1 | 65.6 loose | 16.1 none | 0.543 | 0.100 | 0.041 | 1 |

Turns with a sub-query under 5 vector candidates (small-scope rule): none.
