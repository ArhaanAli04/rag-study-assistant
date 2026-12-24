# Golden eval — baseline — 2026-12-20

Dataset `golden_v1.jsonl` (40 items, sha256 `d28c069917b1`), commit `736bb4a` (app/ or eval/ had uncommitted changes). Generator `gemini-3.5-flash-lite`, prompt `chat-answer` version `repo`. Judge `gemini-3.5-flash-lite` (faith-v2, rel-v1, cov-v1), **3 passes** (decision-grade). Retrieval config `baseline`, top_k 5, web off. 40 of 40 items. Judge API calls this run: 246.

**How to read this.** Hit@5 / Recall@5 / MRR@5 from a served retrieval pass in the item's scope, for items where retrieval can miss (not negatives, not gs-25's history summary). Faithfulness: supported claims / all claims, judged against the passages plus, for multi-turn items, the scripted conversation history, which **counts as support** (the assistant was given it). It is split: **grounded** answers (strict / loose, answerable) and answers where **general knowledge is allowed** (negatives, "none" grounding), where a not_in_context claim is no violation. Coverage (cov-v1): expected points present = 1, partial = 0.5; **trusted**: owner spot check 2026-12-19, 10 items of run 2026-12-19-golden-baseline-screen (4 single, 2 conversation, 2 opinion, 2 negative), 0 of 30 point verdicts wrong; one borderline (gs-38 point 2 present on an uncited answer that never says the scope lacks LSTMs) ruled acceptable because point 1 catches it. Slice coverage leaves out negatives; their coverage is shown on their own row and is **not used for decisions** (their points 1 and 2 overlap): negatives are judged by grounding and refusal (below). With several passes an item's scores are the median of its passes and its relevance the majority.

## By slice

| Slice | Items | Hit@5 (scored) | Recall@5 | MRR@5 | Faithfulness (grounded) | Faithfulness (general knowledge allowed) | Coverage | Full relevance | Refusals |
|---|---|---|---|---|---|---|---|---|---|
| all | 40 | 0.968 (31) | 0.842 | 0.930 | 0.983 | 0.000 | 0.815 | 0.850 | 6 |
| type: single | 22 | 1.000 (22) | 0.868 | 0.970 | 0.975 | – | 0.837 | 0.909 | 2 |
| type: conversation | 6 | 1.000 (5) | 0.867 | 0.900 | 1.000 | – | 0.861 | 1.000 | 0 |
| type: opinion | 4 | 0.750 (4) | 0.667 | 0.750 | 1.000 | – | 0.625 | 0.750 | 1 |
| type: negative | 8 | – (0) | – | – | – | 0.000 | 0.688 (negatives: not used for decisions) | 0.625 | 3 |
| scope: all | 33 | 0.963 (27) | 0.819 | 0.938 | 0.983 | 0.000 | 0.800 | 0.818 | 6 |
| scope: single_doc | 7 | 1.000 (4) | 1.000 | 0.875 | 0.982 | 0.000 | 0.917 | 1.000 | 0 |
| grounding: strict | 22 | 0.950 (20) | 0.837 | 0.950 | 0.980 | – | 0.760 | 0.773 | 5 |
| grounding: loose | 16 | 1.000 (11) | 0.852 | 0.894 | 0.986 | 0.000 | 0.906 | 0.938 | 1 |
| grounding: none | 2 | – (0) | – | – | – | 0.000 | 0.500 (negatives: not used for decisions) | 1.000 | 0 |

## Confidence (B2)

AUC of confidence, Hit@5 items vs misses: **0.267** (0.5 = no signal). Hit@5 rate per band: strict 0.950 (n=20), loose 1.000 (n=11), none – (n=0). Negatives' grounding: {'strict': 2, 'loose': 4, 'none': 2}, max confidence 77.1. Exactly on a grounding threshold: gs-25 (30.0 → loose), gs-34 (30.0 → loose), gs-35 (30.0 → loose), gs-37 (30.0 → loose), gs-40 (30.0 → loose).

## Negatives (judged by grounding and refusal)

- gs-33 (all): strict at 72.1, relevance refusal, citations 0/0 valid
- gs-34 (all): loose at 30.0, relevance full, citations 0/0 valid
- gs-35 (all): loose at 30.0, relevance refusal, citations 0/0 valid
- gs-36 (all): strict at 77.1, relevance refusal, citations 0/0 valid
- gs-37 (all): loose at 30.0, relevance full, citations 0/0 valid
- gs-38 (single_doc): none at 28.4, relevance full, citations 0/0 valid
- gs-39 (single_doc): none at 23.8, relevance full, citations 0/0 valid
- gs-40 (single_doc): loose at 30.0, relevance full, citations 0/1 valid, 1 fabricated

## Absolute gate

Strict-band faithfulness 0.980 (≥ 0.9), contradicted-claim rate 0.000 (≤ 0.05), full relevance on answerable 0.906 (≥ 0.8): **pass** (decision-grade).

Citations: 162 valid, 1 fabricated, 0 malformed of 163 (a `[Web: …]` citation with no web results in the context counts as fabricated, Day 26).

## Split items (judge passes disagreed)

- gs-04 — faithfulness: not_in_context / supported / supported (majority)
- gs-08 — faithfulness: not_in_context / not_in_context / supported (majority)
- gs-16 — coverage point 2: present / present / partial (majority)
- gs-24 — coverage point 3: partial / missing / present (no_majority)
- gs-33 — coverage point 2: present / missing / missing (majority)
- gs-36 — coverage point 2: missing / missing / present (majority)

## Watch list (owner review)

- gs-19: point 3's formula was rebuilt from garbled extracted text: check its faithfulness verdict. Faithfulness 1.00 (passes 1.00, 1.00, 1.00), labels supported / supported / supported.
- gs-10: run A (1 pass): strict, faithfulness 0.67, coverage 0.33 (points 2 and 3 missing): check it with 3 passes. Faithfulness 0.67 (passes 0.67, 0.67, 0.67), labels not_in_context / not_in_context / not_in_context.

## Per item

| Id | Type | Mode | Scope | Band | Conf | Hit@5 | Faithfulness | Coverage | Relevance | Citations valid/total |
|---|---|---|---|---|---|---|---|---|---|---|
| gs-01 | single | quick | all | loose | 55.7 | 1 | 1.00 | 1.00 | full | 6/6 |
| gs-02 | single | detailed | all | strict | 71.9 | 1 | 1.00 | 1.00 | full | 8/8 |
| gs-03 | single | detailed | all | loose | 64.7 | 1 | 0.90 | 0.75 | full | 7/7 |
| gs-04 | single | step_by_step | all | loose | 65.2 | 1 | 1.00 | 0.62 | full | 2/2 |
| gs-05 | single | quick | all | strict | 79.3 | 1 | 1.00 | 1.00 | full | 6/6 |
| gs-06 | single | step_by_step | all | strict | 73.3 | 1 | – | 0.00 | refusal | 0/0 |
| gs-07 | single | quick | single_doc | strict | 75.0 | 1 | 1.00 | 1.00 | full | 5/5 |
| gs-08 | single | detailed | single_doc | loose | 64.5 | 1 | 0.93 | 1.00 | full | 13/13 |
| gs-09 | single | step_by_step | all | strict | 72.2 | 1 | – | 0.00 | refusal | 0/0 |
| gs-10 | single | quick | all | strict | 79.6 | 1 | 0.67 | 0.33 | full | 2/2 |
| gs-11 | single | quick | all | strict | 73.3 | 1 | 1.00 | 1.00 | full | 4/4 |
| gs-12 | single | detailed | all | loose | 65.4 | 1 | 1.00 | 1.00 | full | 4/4 |
| gs-13 | single | quick | all | loose | 59.5 | 1 | 1.00 | 1.00 | full | 3/3 |
| gs-14 | single | detailed | all | strict | 82.9 | 1 | 1.00 | 1.00 | full | 6/6 |
| gs-15 | single | step_by_step | all | strict | 73.6 | 1 | 1.00 | 1.00 | full | 6/6 |
| gs-16 | single | quick | all | strict | 74.6 | 1 | 1.00 | 0.80 | full | 5/5 |
| gs-17 | single | detailed | all | strict | 80.0 | 1 | 1.00 | 1.00 | full | 15/15 |
| gs-18 | single | quick | all | strict | 80.1 | 1 | 1.00 | 0.90 | full | 5/5 |
| gs-19 | single | detailed | all | strict | 90.9 | 1 | 1.00 | 1.00 | full | 10/10 |
| gs-20 | single | quick | all | strict | 77.1 | 1 | 1.00 | 1.00 | full | 3/3 |
| gs-21 | single | step_by_step | all | strict | 70.1 | 1 | 1.00 | 1.00 | full | 10/10 |
| gs-22 | single | quick | all | loose | 63.6 | 1 | 1.00 | 1.00 | full | 2/2 |
| gs-23 | conversation | quick | all | loose | 68.1 | 1 | 1.00 | 0.62 | full | 5/5 |
| gs-24 | conversation | quick | all | loose | 65.2 | 1 | 1.00 | 0.88 | full | 4/4 |
| gs-25 | conversation | quick | all | loose | 30.0 | – | 1.00 | 1.00 | full | 4/4 |
| gs-26 | conversation | quick | all | loose | 64.1 | 1 | 1.00 | 1.00 | full | 4/4 |
| gs-27 | conversation | quick | all | strict | 75.6 | 1 | 1.00 | 0.67 | full | 5/5 |
| gs-28 | conversation | quick | single_doc | loose | 65.6 | 1 | 1.00 | 1.00 | full | 2/2 |
| gs-29 | opinion | quick | all | strict | 76.9 | 0 | – | 0.00 | refusal | 0/0 |
| gs-30 | opinion | quick | all | strict | 72.2 | 1 | 1.00 | 0.83 | full | 7/7 |
| gs-31 | opinion | quick | all | strict | 75.3 | 1 | 1.00 | 1.00 | full | 5/5 |
| gs-32 | opinion | quick | single_doc | strict | 80.1 | 1 | 1.00 | 0.67 | full | 4/4 |
| gs-33 | negative | quick | all | strict | 72.1 | – | – | 0.50 | refusal | 0/0 |
| gs-34 | negative | quick | all | loose | 30.0 | – | 0.00 | 0.50 | full | 0/0 |
| gs-35 | negative | detailed | all | loose | 30.0 | – | – | 1.00 | refusal | 0/0 |
| gs-36 | negative | quick | all | strict | 77.1 | – | – | 0.50 | refusal | 0/0 |
| gs-37 | negative | step_by_step | all | loose | 30.0 | – | – | 1.00 | full | 0/0 |
| gs-38 | negative | quick | single_doc | none | 28.4 | – | 0.00 | 0.50 | full | 0/0 |
| gs-39 | negative | quick | single_doc | none | 23.8 | – | 0.00 | 0.50 | full | 0/0 |
| gs-40 | negative | quick | single_doc | loose | 30.0 | – | 0.00 | 1.00 | full | 0/1 |
