# Post 4 — "What one RAG request actually costs"

Publish after: Day 25 · Fed by days: 23–25 · Format: text + 2–3 images

## Hook
One chat message in my study app makes N model calls and costs $X. I couldn't have told you
that before adding tracing — and one prompt-layout change cut the bill by Y%.

## Concepts to explain (plain words)
- Traces and spans — a timeline of one request, step by step
- Token accounting: prompt, output and cached tokens
- Implicit prompt caching — why a stable prompt prefix is cheaper
- Prompt management and versioning outside the code
- User feedback attached to the trace that produced the answer

## Outline
1. Hook with the cost number
2. Anatomy of one request (span tree)
3. Where the latency goes (p50/p95 per stage)
4. Where the tokens go
5. Prompt caching: before/after layout, cached-token %
6. Prompt versions and comparing them by score
7. Thumbs-down → trace: debugging a bad answer in one click
8. Lesson + repo link

## Visuals needed
- [ ] Screenshot: Langfuse trace tree (demo documents only)
- [ ] Chart: latency per stage
- [ ] Chart: cost per chat before/after the cache-friendly layout
- [ ] Diagram: prompt layout before/after (what stays constant)

## Material log
<!-- /run-day appends one entry per day below, newest last. -->

### Day 23 — 2026-12-12 — Trace every request with Langfuse Cloud (O1)
- Takeaway: every chat message now leaves a timeline of its 18 steps, and the first one showed that more
  than half of a 3.4-second answer is two model calls, while a third of it is the same question being
  turned into a vector twice.
- Numbers:
  - first live chat turn (local, web search off, "What is Photosynthesis?"): 3,377 ms total;
    topic tagging 998 ms + generation 930 ms = 57%; query embedding 492 ms + a second embedding of the
    same question for the semantic cache 556 ms = 31%; vector search 72 ms, keyword search 11 ms;
  - Langfuse units per trace (measured): 19–37 per answered turn, 7 per cache hit, 3 per refusal, 7 per
    new upload, 9–10 per concept map; about 1,000–1,300 units/month at today's traffic vs 50,000 free
    (shared by the dev / staging / prod projects);
  - retrieval eval unchanged after moving fusion into its own span (Hit@5 50/55, MRR@5 0.808, 0 of 61
    questions differ); Docker image +3.4 MB; tests 521 → 577.
- Capture now (only what depends on today's app state and can't be recreated later):
  - [x] Langfuse `rag-dev` → the "What is Photosynthesis?" chat trace: tree + timeline view, with the
        user id shown as the internal id (demo account, demo PDF only; crop out the project URL)
        → `docs/posts/assets/post04-langfuse-chat-trace-dev.png`
  - [x] after step E: the `rag-staging` smoke trace (web off, content on)
        → `docs/posts/assets/post04-langfuse-smoke-trace-staging.png`
- Staging (step E): 3 post-deploy smokes passed, but the first two deploys ran untraced. Render's
  Blueprint sync created the new secret variables empty and overwrote the keys typed in before the
  merge; both keys empty is a valid "tracing off", so nothing failed. Re-entered → deploy 3 logged
  "Tracing to Langfuse: environment staging, content on" (upload 3.7 s, chat 3.2 s).
  - Lesson: "a check that stays green while the feature is off is only checking the app, not the
    feature."
- Make when writing the post (recreatable any time from git, the brief or this log):
  - [ ] bar chart: latency per stage of the 3,377 ms turn (numbers above)
  - [ ] diagram: the chat span tree (guardrail → … → semantic_cache.store), retrieve expanded
  - [ ] table card: units per trace and the monthly total vs the free limit
  - [ ] code card: `guarded()`, the one catch-all, and why tracing must fail closed
  - [ ] terminal card: `python -m scripts.langfuse_check --last-trace` (names, types, ms; never content)
- Lesson / quote: "The first trace found a cost nobody had measured: the question is embedded once to
  search and again to cache the answer, half a second each."
- Concept source: docs/briefs/day23.md#the-concept
