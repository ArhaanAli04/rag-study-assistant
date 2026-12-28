# Golden set, retrieval only — rerank_20 — 2026-12-28

Dataset `golden_v1.jsonl` (40 items, sha256 `99344bacd112`), commit `a11d4b1`, pool of 20, web off. No answers, no judge.

| Scored items | Hit@5 | MRR@5 | Recall@5 | Recall of the pool |
|---|---|---|---|---|
| 31 | 0.968 | 0.935 | 0.880 | 0.957 |

## Against `baseline` (2026-12-24), question by question

| Metric | Before | After | Better | Worse | Sign test p |
|---|---|---|---|---|---|
| hit_at_5 | 0.968 | 0.968 | 0 | 0 | 1.000 |
| mrr_at_5 | 0.930 | 0.935 | 2 (gs-03, gs-28) | 2 (gs-12, gs-13) | 1.000 |
| recall_at_5 | 0.842 | 0.880 | 4 (gs-02, gs-04, gs-06, gs-21) | 1 (gs-26) | 0.375 |

31 questions in both runs.

## What the reranker costs

One call per chat turn, deadline 2.5 s. **Reranked in time: 11 of 40 turns (28%)**, among them 3 of 12 split into sub-queries. Requests sent in this run: 40 (the rest replayed stored replies with their first latency).

| Seconds per turn | p50 | p95 | max |
|---|---|---|---|
| rerank | 2.42 | **2.79** | 3.09 |

Failures: {'timeout': 26, 'Gemini 503': 3}. Served in fusion order because of one: gs-01, gs-02, gs-03, gs-04, gs-07, gs-08, gs-10, gs-11, gs-12, gs-13, gs-14, gs-15, gs-16, gs-17, gs-18, gs-19, gs-23, gs-24, gs-25, gs-27, gs-28, gs-29, gs-30, gs-31, gs-32, gs-33, gs-34, gs-35, gs-36.

Prompt: 9129 characters, 2028 tokens on average, 2488 at most; output 48 tokens.
