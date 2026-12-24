# Retrieval eval — web — 2026-12-24

production fusion with Tavily on: where the flat 0.5 web score lands. Dataset `retrieval_v1.jsonl` (10 questions, sha256 `048a64094f77`), commit `e09f292`. Served pass top_k=5, deep pass top_k=10. Embedding cache: 454 hits, 18 API calls.

**How to read this.** Means with 95% bootstrap intervals over questions.

- **Hit@5** (any relevant page in the top 5) and **MRR@5** are the headline numbers. Both come from the served pass, exactly what the chat sends the model, and one answering page in that context is usually enough.
- **Recall@5** matters only for two-part questions (the *two-part* row): each part is answered on its own page, so finding one half is a partial answer. A single-intent question with several answering pages (work stealing is explained on three HPC slides) should be judged on Hit@5, not Recall: one of the three is a full answer.
- Recall@10, MRR@10 and nDCG@10 come from the deep pass (top 10) and show whether a miss was near.
- Labels are (document, page) and may be incomplete: a fact repeated on an unlabelled page counts as a miss.

## Ranking

| Slice | n | **Hit@5** | **MRR@5** | Recall@5 | Recall@10 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|---|---|
| all answerable | 10 | 1.000 [1.00–1.00] | 0.883 [0.72–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 0.900 [0.75–1.00] | 0.926 [0.82–1.00] |
| type: generated | 10 | 1.000 [1.00–1.00] | 0.883 [0.72–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 0.900 [0.75–1.00] | 0.926 [0.82–1.00] |
| doc: B11-02 BDA Exp10.pdf | 6 | 1.000 [1.00–1.00] | 0.917 [0.75–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 0.917 [0.75–1.00] | 0.938 [0.82–1.00] |
| doc: B11-02-NLP Exp4.pdf | 4 | 1.000 [1.00–1.00] | 0.833 [0.50–1.00] | 1.000 [1.00–1.00] | 1.000 [1.00–1.00] | 0.875 [0.62–1.00] | 0.908 [0.72–1.00] |

## Does confidence predict a hit?

AUC (confidence of Hit@5 questions vs misses): **–** (0.5 = no signal, 1.0 = perfect separation).

| Grounding band | Questions | Hit@5 rate |
|---|---|---|
| strict | 10 | 1.000 |
| loose | 0 | – |
| none | 0 | – |

AUC with the negatives counted as misses: **–**. Turns grounded loose on web pages only (Decision 9): 0.

**Before (the heuristic B2 replaced, on this same retrieval):** AUC –; bands (questions / hits) strict 6 / 6, loose 4 / 4, none 0 / 0; negatives {'strict': 0, 'loose': 0, 'none': 0}.

## Does compression cut answer spans?

Of 10 answerable questions with an evidence quote: survived 9, truncated 1. `survived` = the quote is in the compressed context; `truncated` = its chunk was retrieved but the 800-character cut removed it; `dropped` = its chunk lost to the 6-chunk limit; `not_retrieved` = no served chunk on a relevant page holds the quote.

## Where does the flat 0.5 web score land?

Local candidates' hybrid scores: p25 0.132, median 0.316, p75 0.610, p90 0.947; 0.680 of them score below 0.5.
Web chunks take 0.180 of the top-5 slots, in 3 of 10 questions.

Questions the decomposer split into several sub-queries: 4.
