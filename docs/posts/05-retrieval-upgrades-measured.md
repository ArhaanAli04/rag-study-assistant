# Post 5 — "5 retrieval upgrades, measured one at a time"

Publish after: Day 32 (v0.5.0) · Fed by days: 26–32 · Format: text + 2–3 images

## Hook
Everyone lists RAG techniques. I added them one at a time to a real app and measured each on
a fixed golden set. Some helped a lot; one barely mattered.

## Concepts to explain (plain words)
- Golden set and a CI regression gate
- Confidence calibration
- Reranking: bi-encoder vs. cross-encoder vs. LLM listwise
- Reciprocal Rank Fusion vs. weighted score fusion
- History-aware query rewriting and LLM query decomposition
- Multi-query expansion and HyDE
- Token-based chunking and context budgets
- Semantic-cache threshold tuning (precision/recall of cache hits)

## Outline
1. Hook
2. The measuring stick: golden set + CI gate
3. One short section per technique: what it is, the delta it gave
4. Summary table: technique → Recall@5 / faithfulness / latency / cost change
5. What didn't help, and why
6. Lesson + repo link

## Visuals needed
- [ ] Table: cumulative results per technique
- [ ] Chart: Recall@5 and latency after each step
- [ ] Diagram: final retrieval pipeline
- [ ] Example: one follow-up question before/after query rewriting

## Material log
<!-- /run-day appends one entry per day below, newest last. -->

### Day 26 — 2026-12-19 … 2026-12-24 — Golden eval set as a Langfuse dataset (E3) + confidence replacement (B2)
- Takeaway: the "confidence" that decided whether the assistant sticks to your notes was ranking wrong answers above right ones; a small fitted model on raw search similarity fixed it, and a 40-question golden set run as a Langfuse experiment proved it.
- Numbers: confidence AUC on the held-out golden set 0.267 → 0.967 (0.989 counting off-topic questions); retrieval_v1 0.328 → 0.976; off-topic questions graded strict 2 → 0 (golden), retrieval_v1 negatives loose/none 4/2 → 0/6; golden refusals 6 → 1; fabricated citations 1 → 0; generation gate (3 judge passes) strict faithfulness 1.000 (n=43), contradicted rate 0.005, full relevance 0.964; Hit@5 / MRR@5 unchanged (0.909 / 0.808) because ranking was untouched; calibration v2 judge agreement 0.85 (κ 0.72).
- Capture now (only what depends on today's app state and can't be recreated later):
  - [ ] Langfuse rag-dev: dataset golden_v1 → Experiments → baseline-f807864 vs baseline-e09f292-after-confidence side by side (scores per item)
  - [ ] Langfuse: gs-09's trace drill-down (answer → judge → faithfulness claims with verdicts)
  - [ ] A concept map card with the new "N% confident" tooltip
- Make when writing the post (recreatable any time from git, the brief or this log):
  - [ ] Table card: before/after AUC per signal (eval/results/2026-12-24-confidence-fit.md)
  - [ ] Diagram: raw signals → two logistic fits → min(full, cosine) → bands; the small-scope rule
  - [ ] Code card: confidence.combined_score
  - [ ] Chart: bands before/after (strict hit rate 0.84 → 1.00)
- Lesson / quote: normalised scores always put the best result at 1.0, so they can't tell you whether the best result is any good, and the strongest new signal (the margin) was the one that broke in small scopes, which only showed up when the owner asked for 1-, 2- and 4-chunk cases.
- Concept source: docs/briefs/day26.md#the-concept
