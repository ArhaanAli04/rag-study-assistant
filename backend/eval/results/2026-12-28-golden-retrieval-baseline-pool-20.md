# Golden set, retrieval only — baseline — 2026-12-28

Dataset `golden_v1.jsonl` (40 items, sha256 `99344bacd112`), commit `19cbd98` (app/ or eval/ had uncommitted changes), pool of 20, web off. No answers, no judge.

| Scored items | Hit@5 | MRR@5 | Recall@5 | Recall of the pool |
|---|---|---|---|---|
| 31 | 0.968 | 0.935 | 0.872 | 0.957 |

## Against `baseline` (2026-12-24), question by question

| Metric | Before | After | Better | Worse | Sign test p |
|---|---|---|---|---|---|
| hit_at_5 | 0.968 | 0.968 | 0 | 0 | 1.000 |
| mrr_at_5 | 0.930 | 0.935 | 2 (gs-03, gs-28) | 2 (gs-12, gs-21) | 1.000 |
| recall_at_5 | 0.842 | 0.872 | 3 (gs-02, gs-04, gs-06) | 0 | 0.250 |

31 questions in both runs.
