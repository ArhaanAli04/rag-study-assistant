# Retrieval eval — fusion_20 — 2026-12-28

production fusion over a pool of 20, no reranker, web off. Dataset `retrieval_v1.jsonl` (61 questions, sha256 `048a64094f77`), commit `19cbd98` (app/ or eval/ had uncommitted changes). Served pass top_k=20, deep pass top_k=20. Embedding cache: 588 hits, 0 API calls.

**How to read this.** Means with 95% bootstrap intervals over questions.

- **Hit@5** (any relevant page in the top 5) and **MRR@5** are the headline numbers. Both come from the served pass, exactly what the chat sends the model, and one answering page in that context is usually enough.
- **Recall@5** matters only for two-part questions (the *two-part* row): each part is answered on its own page, so finding one half is a partial answer. A single-intent question with several answering pages (work stealing is explained on three HPC slides) should be judged on Hit@5, not Recall: one of the three is a full answer.
- Recall@10, MRR@10 and nDCG@10 come from the deep pass (top 10) and show whether a miss was near.
- Labels are (document, page) and may be incomplete: a fact repeated on an unlabelled page counts as a miss.

## Ranking

| Slice | n | **Hit@5** | **MRR@5** | Recall@5 | Recall@10 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|---|---|
| all answerable | 55 | 0.927 [0.85–0.98] | 0.796 [0.71–0.88] | 0.921 [0.85–0.98] | 0.964 [0.91–1.00] | 0.801 [0.72–0.88] | 0.837 [0.77–0.91] |
| type: generated | 43 | 0.907 [0.81–0.98] | 0.751 [0.64–0.86] | 0.907 [0.81–0.98] | 0.953 [0.88–1.00] | 0.758 [0.65–0.86] | 0.805 [0.72–0.89] |
| type: hard | 12 | 1.000 [1.00–1.00] | 0.958 [0.88–1.00] | 0.972 [0.92–1.00] | 1.000 [1.00–1.00] | 0.958 [0.88–1.00] | 0.950 [0.88–1.00] |
| two-part questions | 5 | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 0.933 [0.80–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 0.961 [0.90–1.00] |
| doc: B11-02 BDA Exp10.pdf | 7 | 1.000 [1.00–1.00] | 0.929 [0.79–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 0.929 [0.79–1.00] | 0.947 [0.84–1.00] |
| doc: B11-02-NLP Exp4.pdf | 5 | 1.000 [1.00–1.00] | 0.900 [0.70–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 0.900 [0.70–1.00] | 0.926 [0.78–1.00] |
| doc: BCT mod2,3,6.pdf | 7 | 0.857 [0.57–1.00] | 0.762 [0.43–1.00] | 0.857 [0.57–1.00] | 1.000 [1.00–1.00] | 0.780 [0.50–1.00] | 0.831 [0.61–1.00] |
| doc: DL_Unit5_RNN.pdf | 11 | 0.818 [0.55–1.00] | 0.586 [0.34–0.84] | 0.788 [0.55–1.00] | 0.909 [0.73–1.00] | 0.602 [0.37–0.84] | 0.658 [0.46–0.85] |
| doc: HPC Lecture.pptx | 18 | 0.944 [0.83–1.00] | 0.778 [0.61–0.92] | 0.944 [0.83–1.00] | 0.944 [0.83–1.00] | 0.778 [0.61–0.92] | 0.818 [0.68–0.94] |
| doc: test_doc1.pdf | 7 | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] |

Labelled pages anywhere in the candidate pool of 20 (no order can serve more than this): **0.964**.

## Against `baseline` (2026-12-26), question by question

| Metric | Before | After | Better | Worse | Sign test p |
|---|---|---|---|---|---|
| hit_at_5 | 0.909 | 0.927 | 1 (g-020) | 0 | 1.000 |
| mrr_at_5 | 0.808 | 0.796 | 5 (g-009, g-015, g-016, g-020, g-029) | 4 (g-025, g-040, g-046, h-08) | 1.000 |
| recall_at_5 | 0.897 | 0.921 | 2 (g-020, h-03) | 0 | 0.500 |

55 questions in both runs.

## Same page, different wording

Each student-wording (hard) question next to the generated question about the same page. Hit@5: generated 7/7, student wording 7/7.

| Hard | Generated | Hit@5 hard / generated | First relevant rank (top 10) hard / generated |
|---|---|---|---|
| h-03 | g-019 | 1 / 1 | 1 / 2 |
| h-06 | g-002 | 1 / 1 | 1 / 1 |
| h-08 | g-036 | 1 / 1 | 2 / 1 |
| h-09 | g-030 | 1 / 1 | 1 / 1 |
| h-10 | g-046 | 1 / 1 | 1 / 2 |
| h-11 | g-008 | 1 / 1 | 1 / 1 |
| h-12 | g-049 | 1 / 1 | 1 / 1 |

## Does confidence predict a hit?

AUC (confidence of Hit@5 questions vs misses): **0.956** (0.5 = no signal, 1.0 = perfect separation).

| Grounding band | Questions | Hit@5 rate |
|---|---|---|
| strict | 45 | 1.000 |
| loose | 9 | 0.667 |
| none | 1 | 0.000 |

Out-of-corpus negatives: 6, mean confidence 7.6, max 25.3; grounding {'strict': 0, 'loose': 0, 'none': 6}.

AUC with the negatives counted as misses: **0.982**. Turns grounded loose on web pages only (Decision 9): 0.

## Does compression cut answer spans?

Of 43 answerable questions with an evidence quote: dropped 1, not_retrieved 4, survived 36, truncated 2. `survived` = the quote is in the compressed context; `truncated` = its chunk was retrieved but the 800-character cut removed it; `dropped` = its chunk lost to the 6-chunk limit; `not_retrieved` = no served chunk on a relevant page holds the quote.

## Where does the flat 0.5 web score land?

Local candidates' hybrid scores: p25 0.089, median 0.171, p75 0.365, p90 0.584; 0.865 of them score below 0.5.
Web search is off in this config; run `--config web` for the slot share.

Questions the decomposer split into several sub-queries: 12.
