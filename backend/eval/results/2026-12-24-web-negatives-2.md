# Retrieval eval — web — 2026-12-24

production fusion with Tavily on: where the flat 0.5 web score lands. Dataset `retrieval_v1.jsonl` (6 questions, sha256 `048a64094f77`), commit `1c6cb59`. Served pass top_k=5, deep pass top_k=10. Embedding cache: 409 hits, 0 API calls.

**How to read this.** Means with 95% bootstrap intervals over questions.

- **Hit@5** (any relevant page in the top 5) and **MRR@5** are the headline numbers. Both come from the served pass, exactly what the chat sends the model, and one answering page in that context is usually enough.
- **Recall@5** matters only for two-part questions (the *two-part* row): each part is answered on its own page, so finding one half is a partial answer. A single-intent question with several answering pages (work stealing is explained on three HPC slides) should be judged on Hit@5, not Recall: one of the three is a full answer.
- Recall@10, MRR@10 and nDCG@10 come from the deep pass (top 10) and show whether a miss was near.
- Labels are (document, page) and may be incomplete: a fact repeated on an unlabelled page counts as a miss.

## Ranking

| Slice | n | **Hit@5** | **MRR@5** | Recall@5 | Recall@10 | MRR@10 | nDCG@10 |
|---|---|---|---|---|---|---|---|
| all answerable | 0 | – | – | – | – | – | – |

## Does confidence predict a hit?

AUC (confidence of Hit@5 questions vs misses): **–** (0.5 = no signal, 1.0 = perfect separation).

| Grounding band | Questions | Hit@5 rate |
|---|---|---|
| strict | 0 | – |
| loose | 0 | – |
| none | 0 | – |

Out-of-corpus negatives: 6, mean confidence 7.6, max 25.3; grounding {'strict': 0, 'loose': 0, 'none': 6}.

AUC with the negatives counted as misses: **–**. Turns grounded loose on web pages only (Decision 9): 0.

**Before (the heuristic B2 replaced, on this same retrieval):** AUC –; bands (questions / hits) strict 0 / 0, loose 0 / 0, none 0 / 0; negatives {'strict': 0, 'loose': 4, 'none': 2}.

## Does compression cut answer spans?

Of 0 answerable questions with an evidence quote: . `survived` = the quote is in the compressed context; `truncated` = its chunk was retrieved but the 800-character cut removed it; `dropped` = its chunk lost to the 6-chunk limit; `not_retrieved` = no served chunk on a relevant page holds the quote.

## Where does the flat 0.5 web score land?

Local candidates' hybrid scores: p25 0.163, median 0.430, p75 0.600, p90 0.600; 0.567 of them score below 0.5.
Web chunks take 0.000 of the top-5 slots, in 0 of 6 questions. Web search failed on no question; it returned nothing usable (nothing on the allowlist, or no text) on 6.

Questions the decomposer split into several sub-queries: 0.
