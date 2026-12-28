# Confidence fit — 2026-12-28

Raw retrieval signals vs "a labelled page is in the served top 5" (B2, Decision 7). Fitted on retrieval_v1 (negatives = 0), golden_v1 held out. AUC 0.5 = no signal; **hit vs miss** is the definition of the reports' 0.267 (answerable items only), **hit vs rest** adds the negatives (the fit's target). Embedding API calls 0 (cache hits 545); no other Gemini call. "At collect time" is the confidence the code produced when the signals were collected (before Day 26's change: the old heuristic).

**Full model:** P_full = σ(-10.786 + 13.102 × best_cosine + 0.921 × best_keyword + 55.551 × cosine_margin)

**Cosine-only model:** P_cosine = σ(-14.026 + 22.634 × best_cosine)

**Production rule** (`confidence.combined_score`): with ≥ 5 vector candidates 100 × min(P_full, P_cosine); with fewer, 70 × P_cosine (never strict). A turn takes its sub-queries' maximum.

## retrieval_v1 (fit set): 51 hits, 4 misses, 6 negatives

| Signal | AUC hit vs miss | AUC hit vs rest |
|---|---|---|
| at collect time | 0.956 | 0.982 |
| best_cosine | 0.760 | 0.904 |
| best_keyword | 0.623 | 0.840 |
| cosine_margin | 0.980 | 0.980 |
| full model alone | 0.961 | 0.984 |
| fitted | 0.941 | 0.976 |
| fitted, leave-one-out | – | 0.941 |

Bands (strict ≥ 70, loose ≥ 30):

| Band | at collect time: answerable (Hit@5 rate) / negatives | fitted: answerable (Hit@5 rate) / negatives |
|---|---|---|
| strict | 45 (1.000) / 0 | 46 (1.000) / 0 |
| loose | 9 (0.667) / 0 | 8 (0.625) / 0 |
| none | 1 (0.000) / 6 | 1 (0.000) / 6 |

Negatives, misses, watched items, the 30.0 cluster and answerable items whose band changed:

| Item | Type | Label | At collect time | Fitted | best cosine | best ts_rank_cd | margin | sub-queries |
|---|---|---|---|---|---|---|---|---|
| g-012 | generated | 0 | 8.0 none | 11.0 none | 0.615 | 0.500 | 0.003 | 1 |
| g-017 | generated | 0 | 55.4 loose | 65.1 loose | 0.709 | 1.500 | 0.013 | 1 |
| g-023 | generated | 0 | 53.2 loose | 67.6 loose | 0.757 | 0.900 | 0.014 | 1 |
| g-038 | generated | 0 | 58.0 loose | 67.4 loose | 0.714 | 0.800 | 0.026 | 1 |
| n-01 | negative | 0 | 5.5 none | 6.8 none | 0.574 | 0.000 | 0.012 | 1 |
| n-02 | negative | 0 | 4.0 none | 3.9 none | 0.501 | 0.200 | 0.015 | 1 |
| n-03 | negative | 0 | 1.4 none | 1.6 none | 0.504 | 0.000 | 0.001 | 1 |
| n-04 | negative | 0 | 3.1 none | 3.5 none | 0.526 | 0.600 | 0.000 | 1 |
| n-05 | negative | 0 | 6.4 none | 6.2 none | 0.517 | 0.000 | 0.023 | 1 |
| n-06 | negative | 0 | 25.3 none | 29.5 none | 0.624 | 0.400 | 0.025 | 1 |
| g-049 | generated | 1 | 68.0 loose | 71.2 strict | 0.660 | 0.700 | 0.062 | 1 |

Turns with a sub-query under 5 vector candidates (small-scope rule): none.

## golden_v1 (held out): 30 hits, 1 misses, 8 negatives

| Signal | AUC hit vs miss | AUC hit vs rest |
|---|---|---|
| at collect time | 0.967 | 0.989 |
| best_cosine | 0.967 | 0.978 |
| best_keyword | 0.917 | 0.922 |
| cosine_margin | 1.000 | 0.944 |
| full model alone | 0.967 | 0.985 |
| fitted | 0.967 | 0.985 |

Bands (strict ≥ 70, loose ≥ 30):

| Band | at collect time: answerable (Hit@5 rate) / negatives | fitted: answerable (Hit@5 rate) / negatives |
|---|---|---|
| strict | 26 (1.000) / 0 | 28 (1.000) / 0 |
| loose | 3 (1.000) / 1 | 1 (1.000) / 1 |
| none | 2 (0.500) / 7 | 2 (0.500) / 7 |

Negatives, misses, watched items, the 30.0 cluster and answerable items whose band changed:

| Item | Type | Label | At collect time | Fitted | best cosine | best ts_rank_cd | margin | sub-queries |
|---|---|---|---|---|---|---|---|---|
| gs-06 | single | 1 | 94.8 strict | 96.1 strict | 0.769 | 1.100 | 0.052 | 1 |
| gs-09 | single | 1 | 66.6 loose | 69.7 loose | 0.656 | 0.800 | 0.091 | 2 |
| gs-29 | opinion | 0 | 23.7 none | 28.5 none | 0.629 | 0.400 | 0.022 | 2 |
| gs-33 | negative | 0 | 2.0 none | 2.0 none | 0.478 | 0.200 | 0.008 | 1 |
| gs-34 | negative | 0 | 31.6 loose | 33.9 loose | 0.608 | 0.100 | 0.037 | 2 |
| gs-35 | negative | 0 | 15.0 none | 18.3 none | 0.610 | 0.400 | 0.017 | 1 |
| gs-36 | negative | 0 | 8.1 none | 8.6 none | 0.546 | 0.700 | 0.011 | 1 |
| gs-37 | negative | 0 | 5.0 none | 5.7 none | 0.547 | 0.400 | 0.008 | 1 |
| gs-38 | negative | 0 | 26.9 none | 26.4 none | 0.574 | 0.000 | 0.041 | 1 |
| gs-39 | negative | 0 | 7.7 none | 7.1 none | 0.509 | 0.000 | 0.028 | 1 |
| gs-40 | negative | 0 | 9.6 none | 8.4 none | 0.514 | 0.200 | 0.048 | 2 |
| gs-02 | single | 1 | 66.8 loose | 76.5 strict | 0.744 | 0.800 | 0.027 | 2 |
| gs-23 | conversation | 1 | 69.9 loose | 74.3 strict | 0.684 | 1.200 | 0.032 | 1 |

Turns with a sub-query under 5 vector candidates (small-scope rule): none.
