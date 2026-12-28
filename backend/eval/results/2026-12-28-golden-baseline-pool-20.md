# Golden eval — baseline — 2026-12-28

Dataset `golden_v1.jsonl` (40 items, sha256 `99344bacd112`), commit `19cbd98` (app/ or eval/ had uncommitted changes). Generator `gemini-3.5-flash-lite`, prompt `chat-answer` version `repo`. Judge `gemini-3.5-flash-lite` (faith-v2, rel-v1, cov-v1), **1 pass** (screening only). Retrieval config `baseline`, top_k 20, web off. 40 of 40 items. Judge API calls this run: 3.

**How to read this.** Hit@5 / Recall@5 / MRR@5 from a served retrieval pass in the item's scope, for items where retrieval can miss (not negatives, not gs-25's history summary). Faithfulness: supported claims / all claims, judged against the passages plus, for multi-turn items, the scripted conversation history, which **counts as support** (the assistant was given it). It is split: **grounded** answers (strict / loose, answerable) and answers where **general knowledge is allowed** (negatives, "none" grounding), where a not_in_context claim is no violation. Coverage (cov-v1): expected points present = 1, partial = 0.5; **trusted**: owner spot check 2026-12-19, 10 items of run 2026-12-19-golden-baseline-screen (4 single, 2 conversation, 2 opinion, 2 negative), 0 of 30 point verdicts wrong; one borderline (gs-38 point 2 present on an uncited answer that never says the scope lacks LSTMs) ruled acceptable because point 1 catches it. Slice coverage leaves out negatives; their coverage is shown on their own row and is **not used for decisions** (their points 1 and 2 overlap): negatives are judged by grounding and refusal (below). With several passes an item's scores are the median of its passes and its relevance the majority.

## By slice

| Slice | Items | Hit@5 (scored) | Recall@5 | MRR@5 | Faithfulness (grounded) | Faithfulness (general knowledge allowed) | Coverage | Full relevance | Refusals |
|---|---|---|---|---|---|---|---|---|---|
| all | 40 | 0.968 (31) | 0.872 | 0.935 | 0.942 | 0.186 | 0.836 | 0.975 | 1 |
| type: single | 22 | 1.000 (22) | 0.911 | 0.955 | 0.920 | – | 0.860 | 0.955 | 1 |
| type: conversation | 6 | 1.000 (5) | 0.867 | 1.000 | 1.000 | 1.000 | 0.806 | 1.000 | 0 |
| type: opinion | 4 | 0.750 (4) | 0.667 | 0.750 | 1.000 | 0.200 | 0.750 | 1.000 | 0 |
| type: negative | 8 | – (0) | – | – | – | 0.048 | 0.500 (negatives: not used for decisions) | 1.000 | 0 |
| scope: all | 33 | 0.963 (27) | 0.853 | 0.926 | 0.935 | 0.121 | 0.824 | 0.970 | 1 |
| scope: single_doc | 7 | 1.000 (4) | 1.000 | 1.000 | 1.000 | 0.250 | 0.917 | 1.000 | 0 |
| grounding: strict | 26 | 1.000 (26) | 0.899 | 0.962 | 0.980 | – | 0.841 | 0.962 | 1 |
| grounding: loose | 5 | 1.000 (3) | 0.889 | 1.000 | 0.703 | – | 0.804 | 1.000 | 0 |
| grounding: none | 9 | 0.500 (2) | 0.500 | 0.500 | – | 0.186 | 0.833 | 1.000 | 0 |

## Confidence (B2)

AUC of confidence, Hit@5 items vs misses: **0.967** (0.5 = no signal). Hit@5 rate per band: strict 1.000 (n=26), loose 1.000 (n=3), none 0.500 (n=2). Negatives' grounding: {'strict': 0, 'loose': 1, 'none': 7}, max confidence 31.6. No item sits exactly on a grounding threshold.

## Negatives (judged by grounding and refusal)

- gs-33 (all): none at 2.0, relevance full, citations 0/0 valid
- gs-34 (all): loose at 31.6, relevance full, citations 0/0 valid
- gs-35 (all): none at 15.0, relevance full, citations 2/2 valid
- gs-36 (all): none at 8.1, relevance full, citations 0/0 valid
- gs-37 (all): none at 5.0, relevance full, citations 0/0 valid
- gs-38 (single_doc): none at 26.9, relevance full, citations 0/0 valid
- gs-39 (single_doc): none at 7.7, relevance full, citations 0/0 valid
- gs-40 (single_doc): none at 9.6, relevance full, citations 0/0 valid

## Absolute gate

Strict-band faithfulness 0.980 (≥ 0.9), contradicted-claim rate 0.000 (≤ 0.05), full relevance on answerable 0.969 (≥ 0.8): **pass** (screening only).

Citations: 192 valid, 0 fabricated, 0 malformed of 192 (a `[Web: …]` citation with no web results in the context counts as fabricated, Day 26).

## Split items (judge passes disagreed)

- none (one pass)

## Watch list (owner review)

- gs-19: point 3's formula was rebuilt from garbled extracted text: check its faithfulness verdict. Faithfulness 1.00 (passes 1.00), labels supported.
- gs-10: run A (1 pass): strict, faithfulness 0.67, coverage 0.33 (points 2 and 3 missing): check it with 3 passes. Faithfulness 0.50 (passes 0.50), labels not_in_context.

## Per item

| Id | Type | Mode | Scope | Band | Conf | Hit@5 | Faithfulness | Coverage | Relevance | Citations valid/total |
|---|---|---|---|---|---|---|---|---|---|---|
| gs-01 | single | quick | all | strict | 95.7 | 1 | 1.00 | 0.67 | full | 4/4 |
| gs-02 | single | detailed | all | loose | 66.8 | 1 | 0.43 | 1.00 | full | 7/7 |
| gs-03 | single | detailed | all | strict | 82.2 | 1 | 1.00 | 1.00 | full | 8/8 |
| gs-04 | single | step_by_step | all | strict | 92.4 | 1 | 1.00 | 0.75 | full | 9/9 |
| gs-05 | single | quick | all | strict | 96.9 | 1 | 1.00 | 0.83 | full | 6/6 |
| gs-06 | single | step_by_step | all | strict | 94.8 | 1 | 1.00 | 0.90 | full | 9/9 |
| gs-07 | single | quick | single_doc | strict | 73.3 | 1 | 1.00 | 1.00 | full | 5/5 |
| gs-08 | single | detailed | single_doc | strict | 96.3 | 1 | 1.00 | 1.00 | full | 9/9 |
| gs-09 | single | step_by_step | all | loose | 66.6 | 1 | 0.38 | 0.80 | full | 5/5 |
| gs-10 | single | quick | all | strict | 70.1 | 1 | 0.50 | 0.67 | full | 2/2 |
| gs-11 | single | quick | all | strict | 97.0 | 1 | 1.00 | 1.00 | full | 5/5 |
| gs-12 | single | detailed | all | strict | 97.9 | 1 | 1.00 | 1.00 | full | 13/13 |
| gs-13 | single | quick | all | strict | 91.3 | 1 | – | 0.00 | refusal | 1/1 |
| gs-14 | single | detailed | all | strict | 93.3 | 1 | 1.00 | 1.00 | full | 15/15 |
| gs-15 | single | step_by_step | all | strict | 99.5 | 1 | 1.00 | 1.00 | full | 8/8 |
| gs-16 | single | quick | all | strict | 92.1 | 1 | 1.00 | 0.60 | full | 2/2 |
| gs-17 | single | detailed | all | strict | 73.1 | 1 | 1.00 | 1.00 | full | 15/15 |
| gs-18 | single | quick | all | strict | 90.0 | 1 | 1.00 | 0.70 | full | 4/4 |
| gs-19 | single | detailed | all | strict | 98.8 | 1 | 1.00 | 1.00 | full | 10/10 |
| gs-20 | single | quick | all | strict | 98.5 | 1 | 1.00 | 1.00 | full | 3/3 |
| gs-21 | single | step_by_step | all | strict | 98.8 | 1 | 1.00 | 1.00 | full | 10/10 |
| gs-22 | single | quick | all | strict | 85.4 | 1 | 1.00 | 1.00 | full | 2/2 |
| gs-23 | conversation | quick | all | loose | 69.9 | 1 | 1.00 | 0.75 | full | 5/5 |
| gs-24 | conversation | quick | all | strict | 92.1 | 1 | 1.00 | 0.75 | full | 3/3 |
| gs-25 | conversation | quick | all | loose | 31.0 | – | 1.00 | 0.67 | full | 5/5 |
| gs-26 | conversation | quick | all | strict | 97.1 | 1 | 1.00 | 1.00 | full | 4/4 |
| gs-27 | conversation | quick | all | strict | 71.6 | 1 | 1.00 | 0.67 | full | 5/5 |
| gs-28 | conversation | quick | single_doc | none | 16.1 | 1 | 1.00 | 1.00 | full | 4/4 |
| gs-29 | opinion | quick | all | none | 23.7 | 0 | 0.20 | 0.67 | full | 0/0 |
| gs-30 | opinion | quick | all | strict | 98.6 | 1 | 1.00 | 0.67 | full | 4/4 |
| gs-31 | opinion | quick | all | strict | 83.1 | 1 | 1.00 | 1.00 | full | 4/4 |
| gs-32 | opinion | quick | single_doc | strict | 77.6 | 1 | 1.00 | 0.67 | full | 4/4 |
| gs-33 | negative | quick | all | none | 2.0 | – | 0.00 | 0.50 | full | 0/0 |
| gs-34 | negative | quick | all | loose | 31.6 | – | – | 1.00 | full | 0/0 |
| gs-35 | negative | detailed | all | none | 15.0 | – | 0.29 | 0.00 | full | 2/2 |
| gs-36 | negative | quick | all | none | 8.1 | – | 0.00 | 0.50 | full | 0/0 |
| gs-37 | negative | step_by_step | all | none | 5.0 | – | – | 0.50 | full | 0/0 |
| gs-38 | negative | quick | single_doc | none | 26.9 | – | 0.00 | 0.50 | full | 0/0 |
| gs-39 | negative | quick | single_doc | none | 7.7 | – | 0.00 | 0.50 | full | 0/0 |
| gs-40 | negative | quick | single_doc | none | 9.6 | – | 0.00 | 0.50 | full | 0/0 |
