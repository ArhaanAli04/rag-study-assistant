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

### Day 27 — 2026-12-26 — CI eval gate and semantic-cache threshold (E3, CO5 part 1)
- Takeaway: I tried to find the similarity score at which two questions "mean the same", and there wasn't one, so the assistant now reuses an answer only when the question really is the same; and every code change is now blocked automatically if it makes search worse.
- Numbers: 80 labelled question pairs: at the old threshold (0.92) the cache served 5 of 43 different questions and 7 of 10 follow-ups another question's answer, and caught 5 of 27 real repeats; the threshold with no false hits (0.9893) caught 0 of 27. "GRU instead of an LSTM?" vs the reverse 0.979, "What is gradient descent?" vs its lower-case form 0.861. Gate: baseline Recall@5 0.882 / MRR@5 0.744; halving the results → recall 0.608 (blocked); reversed vector scores → recall unchanged, MRR 0.283 (blocked only because MRR counts too); 2 s in CI; tests 855 → 886.
- Capture now (only what depends on today's app state and can't be recreated later):
  - [ ] GitHub: the throwaway PR (`CHAT_TOP_K = 2`) with `backend` red, the merge blocked and the gate's table on the run's summary page, before closing it
- Make when writing the post (recreatable any time from git, the brief or this log):
  - [ ] Chart: cosine of same / different / follow-up pairs as three strips that overlap (eval/results/2026-12-26-cache-threshold.md)
  - [ ] Table card: the three deliberate breaks vs the two metrics
  - [ ] Code card: semantic_cache.normalize_question with "C" vs "C#"
- Lesson / quote: the first version of the gate scored a perfect 1.000 and let a real old bug straight through; a test you haven't tried to break doesn't tell you much.
- Concept source: docs/briefs/day27.md#the-concept

### Day 28 — 2026-12-27 … 2026-12-28 — A real reranker, built, measured and switched off (R1)
- Takeaway: I built a step where a small model re-sorts the search results before the answer. It clearly improved the order, but on the free tier it was too slow to rely on, so it ships switched off and the assistant got the cheap half of the gain: it now looks at 20 candidates instead of 5.
- Numbers: 55 answerable questions, MRR@5 0.808 → 0.902 with up to 4 s per call (and a second try for some questions, so close to "unlimited time"); 0.868 under a real 2.5 s limit, with only 40 of 101 turns (40%) reranked in time (29 of 61 on this set). Failures: 52 timeouts, 9 × 503; p50 2.40 s, p95 2.71 s, max 3.09 s per turn. Needed: 80% in time. What shipped (pool of 20, no model): Hit@5 0.909 → 0.927, Recall@5 0.897 → 0.921, MRR@5 0.808 → 0.796.
- Capture now (only what depends on today's app state and can't be recreated later):
  - [ ] nothing today
- Make when writing the post (recreatable any time from git, the brief or this log):
  - [ ] Table card: today / pool of 20 / reranked with time / reranked in 2.5 s
  - [ ] Chart: seconds per rerank call against the 2.5 s line (needs the local results JSON; the .md reports hold p50 / p95 / max)
  - [ ] Card: the adoption rules, written before measuring, with pass / fail
  - [ ] Diagram: sub-queries → merged pool of 20 → one call → five passages, with the fallback arrow
- Lesson / quote: dropped because free-tier Gemini timeouts made the 2.5 s limit unreachable, not because reranking doesn't work. And the first latency figure was too kind: second tries later in the same run hid 9 of 17 failed first tries. The cheap half has a price too: asked live, one test question (public wifi and websites) is now refused, because its page slipped from 5th to 6th place.
- Concept source: docs/briefs/day28.md#the-concept

### Day 29 — 2026-12-31 — Fusion weights instead of RRF, and answers that start sooner (R4, CO2)
- Takeaway: the textbook method for merging two search results (rank fusion) lost to simply trusting the better search more, and answers now start sooner because the assistant stopped doing things one after another that could run side by side.
- Numbers: 55 answerable questions, MRR@5 0.796 → 0.832 with the weights 0.6 / 0.4 → 0.8 / 0.2 (6 better, 0 worse; Hit@5 0.927 and Recall@5 0.921 unchanged). Ten exact-term questions: 1.000 for all three fusions, so no evidence that keyword search helps. Wait before the answer starts, mean of four two-part questions, one run each way on a development machine: 8.3 → 3.7 s with web search, 3.2 → 0.5 s without; one question got slower (4.3 → 4.9 s). Web search: 2 of 26 live searches returned an allowed page.
- Capture now (only what depends on today's app state and can't be recreated later):
  - [ ] nothing today
- Make when writing the post (recreatable any time from git, the brief or this log):
  - [ ] Table card: 0.6 / 0.4, 0.8 / 0.2, RRF and vector only, side by side (docs/briefs/day29.md)
  - [ ] Diagram: a turn before and after, as two timelines (tag → search → search → answer; everything side by side)
  - [ ] Code card: `rank` with the strict deadline
- Lesson / quote: I wrote ten questions to prove that keyword search earns its place, and all ten were too easy to prove anything. The choice was settled by a tie rule written down before the test, and I say so.
- Concept source: docs/briefs/day29.md#the-concept
