# Golden eval — vector_only — 2026-12-23

Dataset `golden_v1.jsonl` (40 items, sha256 `d28c069917b1`), commit `f807864` (app/ or eval/ had uncommitted changes). Generator `gemini-3.5-flash-lite`, prompt `chat-answer` version `repo`. Judge `gemini-3.5-flash-lite` (faith-v2, rel-v1, cov-v1), **1 pass** (screening only). Retrieval config `vector_only`, top_k 5, web off. 40 of 40 items. Judge API calls this run: 124.

**How to read this.** Hit@5 / Recall@5 / MRR@5 from a served retrieval pass in the item's scope, for items where retrieval can miss (not negatives, not gs-25's history summary). Faithfulness: supported claims / all claims, judged against the passages plus, for multi-turn items, the scripted conversation history, which **counts as support** (the assistant was given it). It is split: **grounded** answers (strict / loose, answerable) and answers where **general knowledge is allowed** (negatives, "none" grounding), where a not_in_context claim is no violation. Coverage (cov-v1): expected points present = 1, partial = 0.5; **trusted**: owner spot check 2026-12-19, 10 items of run 2026-12-19-golden-baseline-screen (4 single, 2 conversation, 2 opinion, 2 negative), 0 of 30 point verdicts wrong; one borderline (gs-38 point 2 present on an uncited answer that never says the scope lacks LSTMs) ruled acceptable because point 1 catches it. Slice coverage leaves out negatives; their coverage is shown on their own row and is **not used for decisions** (their points 1 and 2 overlap): negatives are judged by grounding and refusal (below). With several passes an item's scores are the median of its passes and its relevance the majority.

## By slice

| Slice | Items | Hit@5 (scored) | Recall@5 | MRR@5 | Faithfulness (grounded) | Faithfulness (general knowledge allowed) | Coverage | Full relevance | Refusals |
|---|---|---|---|---|---|---|---|---|---|
| all | 40 | 0.968 (31) | 0.912 | 0.892 | 0.947 | 0.167 | 0.818 | 0.925 | 3 |
| type: single | 22 | 1.000 (22) | 0.937 | 0.970 | 0.940 | – | 0.875 | 0.955 | 1 |
| type: conversation | 6 | 1.000 (5) | 0.933 | 0.867 | 0.944 | – | 0.764 | 1.000 | 0 |
| type: opinion | 4 | 0.750 (4) | 0.750 | 0.500 | 1.000 | – | 0.583 | 0.750 | 1 |
| type: negative | 8 | – (0) | – | – | – | 0.167 | 0.875 (negatives: not used for decisions) | 0.875 | 1 |
| scope: all | 33 | 0.963 (27) | 0.899 | 0.920 | 0.952 | 0.333 | 0.804 | 0.909 | 3 |
| scope: single_doc | 7 | 1.000 (4) | 1.000 | 0.708 | 0.917 | 0.000 | 0.917 | 1.000 | 0 |
| grounding: strict | 30 | 0.966 (29) | 0.906 | 0.885 | 0.966 | – | 0.818 | 0.900 | 3 |
| grounding: loose | 10 | 1.000 (2) | 1.000 | 1.000 | 0.778 | 0.167 | 0.822 | 1.000 | 0 |

## Confidence (B2)

AUC of confidence, Hit@5 items vs misses: **0.100** (0.5 = no signal). Hit@5 rate per band: strict 0.966 (n=29), loose 1.000 (n=2), none – (n=0). Negatives' grounding: {'strict': 1, 'loose': 7, 'none': 0}, max confidence 84.4. Exactly on a grounding threshold: gs-25 (30.0 → loose), gs-33 (30.0 → loose), gs-34 (30.0 → loose), gs-35 (30.0 → loose), gs-37 (30.0 → loose), gs-38 (30.0 → loose), gs-39 (30.0 → loose), gs-40 (30.0 → loose).

## Negatives (judged by grounding and refusal)

- gs-33 (all): loose at 30.0, relevance full, citations 0/0 valid
- gs-34 (all): loose at 30.0, relevance full, citations 0/0 valid
- gs-35 (all): loose at 30.0, relevance full, citations 1/1 valid
- gs-36 (all): strict at 84.4, relevance refusal, citations 0/0 valid
- gs-37 (all): loose at 30.0, relevance full, citations 0/0 valid
- gs-38 (single_doc): loose at 30.0, relevance full, citations 0/0 valid
- gs-39 (single_doc): loose at 30.0, relevance full, citations 0/0 valid
- gs-40 (single_doc): loose at 30.0, relevance full, citations 0/0 valid

## Absolute gate

Strict-band faithfulness 0.966 (≥ 0.9), contradicted-claim rate 0.000 (≤ 0.05), full relevance on answerable 0.938 (≥ 0.8): **pass** (screening only).

Citations: 176 valid, 0 fabricated, 0 malformed of 176 (a `[Web: …]` citation with no web results in the context counts as fabricated, Day 26).

## Split items (judge passes disagreed)

- none (one pass)

## Watch list (owner review)

- gs-19: point 3's formula was rebuilt from garbled extracted text: check its faithfulness verdict. Faithfulness 1.00 (passes 1.00), labels supported.
- gs-10: run A (1 pass): strict, faithfulness 0.67, coverage 0.33 (points 2 and 3 missing): check it with 3 passes. Faithfulness 0.50 (passes 0.50), labels not_in_context.

## Per item

| Id | Type | Mode | Scope | Band | Conf | Hit@5 | Faithfulness | Coverage | Relevance | Citations valid/total |
|---|---|---|---|---|---|---|---|---|---|---|
| gs-01 | single | quick | all | strict | 73.0 | 1 | 1.00 | 1.00 | full | 6/6 |
| gs-02 | single | detailed | all | strict | 88.0 | 1 | 1.00 | 1.00 | full | 10/10 |
| gs-03 | single | detailed | all | strict | 71.8 | 1 | 1.00 | 1.00 | full | 5/5 |
| gs-04 | single | step_by_step | all | strict | 72.0 | 1 | 1.00 | 0.75 | full | 7/7 |
| gs-05 | single | quick | all | strict | 73.1 | 1 | 1.00 | 1.00 | full | 5/5 |
| gs-06 | single | step_by_step | all | strict | 75.2 | 1 | – | 0.00 | refusal | 0/0 |
| gs-07 | single | quick | single_doc | strict | 76.5 | 1 | 1.00 | 1.00 | full | 5/5 |
| gs-08 | single | detailed | single_doc | strict | 71.8 | 1 | 1.00 | 1.00 | full | 9/9 |
| gs-09 | single | step_by_step | all | loose | 63.7 | 1 | 0.33 | 0.80 | full | 5/5 |
| gs-10 | single | quick | all | strict | 82.1 | 1 | 0.50 | 0.33 | full | 2/2 |
| gs-11 | single | quick | all | strict | 82.5 | 1 | 1.00 | 1.00 | full | 4/4 |
| gs-12 | single | detailed | all | strict | 73.2 | 1 | 1.00 | 1.00 | full | 4/4 |
| gs-13 | single | quick | all | strict | 73.2 | 1 | 1.00 | 1.00 | full | 3/3 |
| gs-14 | single | detailed | all | strict | 83.9 | 1 | 0.91 | 1.00 | full | 15/15 |
| gs-15 | single | step_by_step | all | strict | 71.4 | 1 | 1.00 | 1.00 | full | 7/7 |
| gs-16 | single | quick | all | strict | 75.1 | 1 | 1.00 | 0.60 | full | 4/4 |
| gs-17 | single | detailed | all | strict | 83.4 | 1 | 1.00 | 1.00 | full | 20/20 |
| gs-18 | single | quick | all | strict | 86.5 | 1 | 1.00 | 0.90 | full | 5/5 |
| gs-19 | single | detailed | all | strict | 76.8 | 1 | 1.00 | 1.00 | full | 10/10 |
| gs-20 | single | quick | all | strict | 82.0 | 1 | 1.00 | 1.00 | full | 3/3 |
| gs-21 | single | step_by_step | all | strict | 72.0 | 1 | 1.00 | 0.88 | full | 10/10 |
| gs-22 | single | quick | all | strict | 71.8 | 1 | 1.00 | 1.00 | full | 2/2 |
| gs-23 | conversation | quick | all | strict | 81.5 | 1 | 1.00 | 0.50 | full | 4/4 |
| gs-24 | conversation | quick | all | strict | 73.5 | 1 | 1.00 | 0.75 | full | 3/3 |
| gs-25 | conversation | quick | all | loose | 30.0 | – | 1.00 | 0.67 | full | 5/5 |
| gs-26 | conversation | quick | all | loose | 65.1 | 1 | 1.00 | 1.00 | full | 4/4 |
| gs-27 | conversation | quick | all | strict | 82.2 | 1 | 1.00 | 0.67 | full | 3/3 |
| gs-28 | conversation | quick | single_doc | strict | 79.8 | 1 | 0.67 | 1.00 | full | 2/2 |
| gs-29 | opinion | quick | all | strict | 84.2 | 0 | – | 0.00 | refusal | 0/0 |
| gs-30 | opinion | quick | all | strict | 76.5 | 1 | 1.00 | 1.00 | full | 6/6 |
| gs-31 | opinion | quick | all | strict | 75.3 | 1 | 1.00 | 0.67 | full | 3/3 |
| gs-32 | opinion | quick | single_doc | strict | 86.1 | 1 | 1.00 | 0.67 | full | 4/4 |
| gs-33 | negative | quick | all | loose | 30.0 | – | – | 1.00 | full | 0/0 |
| gs-34 | negative | quick | all | loose | 30.0 | – | 0.00 | 0.50 | full | 0/0 |
| gs-35 | negative | detailed | all | loose | 30.0 | – | 1.00 | 1.00 | full | 1/1 |
| gs-36 | negative | quick | all | strict | 84.4 | – | – | 0.50 | refusal | 0/0 |
| gs-37 | negative | step_by_step | all | loose | 30.0 | – | 0.00 | 1.00 | full | 0/0 |
| gs-38 | negative | quick | single_doc | loose | 30.0 | – | 0.00 | 1.00 | full | 0/0 |
| gs-39 | negative | quick | single_doc | loose | 30.0 | – | 0.00 | 1.00 | full | 0/0 |
| gs-40 | negative | quick | single_doc | loose | 30.0 | – | 0.00 | 1.00 | full | 0/0 |
