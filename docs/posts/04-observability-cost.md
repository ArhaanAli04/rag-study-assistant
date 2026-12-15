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

### Day 24 — 2026-12-13 — Tokens, cost and cache-friendly prompts (CO4) + feedback scores
- Takeaway: once the start of the prompt stopped changing from one message to the next, Google's model
  began reusing most of it: by the 12th message of a long chat, three quarters of what it read was
  served from its cache.
- Numbers:
  - live, 12 detailed turns in one chat (free tier, `gemini-3.5-flash-lite`), prompt / cached tokens:
    turn 1 1,274 / 0 · turn 6 4,690 / 0 · turn 7 5,246 / 2,015 · turn 8 6,343 / 4,037 · turn 12 8,124 / 6,051
    (74% cached); caching starts once the shared prefix passes Google's 4,096-token minimum;
  - notional cost per trace (Langfuse model definition, paid-tier prices; real cost $0 on the free tier):
    turn 12 $0.001, an off-topic answer $0.00078, a topic tag $0.000053;
  - quality before → after the layout change (61 questions, same judge input): faithfulness 0.914 → 0.939,
    unsupported claims 16/185 → 11/195, 0 contradicted, full relevance 0.927 → 0.945, citations 163 → 178
    valid / 0 fabricated; retrieval unchanged (Hit@5 0.909, MRR@5 0.808);
  - thumbs → score: up then down on one answer = one `user_feedback` score, value 0 (the vote overwrote);
  - tests 577 → 657.
- Capture now (only what depends on today's app state and can't be recreated later):
  - [x] Langfuse `rag-dev` → the 12-turn session: the generations' token columns showing cached tokens from
        turn 7, and the session's total cost (demo PDF `DL_Unit5_RNN.pdf`, throwaway account; crop the URL)
        → `docs/posts/assets/post04-langfuse-session-cached-tokens.png`
  - Skipped (owner, 2026-12-13): turn 12's Scores tab (`user_feedback` False + `failed_query`
    `negative_feedback`); the scores are recorded in docs/briefs/day24.md (Outcome, Live check)
- Make when writing the post (recreatable any time from git, the brief or this log):
  - [ ] chart: prompt vs cached tokens per turn, 1–12 (the table in docs/briefs/day24.md, Outcome)
  - [ ] diagram: prompt layout before / after (system instruction per grounding × mode = 9 variants →
        one constant; grounding + mode moved after the question; history trimmed in blocks of 10)
  - [ ] table card: the before / after eval table
  - [ ] code card: `TokenUsage.as_langfuse_usage()` (exclusive buckets: input = prompt − cached)
  - [ ] terminal card: `python -m scripts.langfuse_check --last-trace` with the usage + cost column
- Lesson / quote: "The model only reuses what starts the same, so one changing sentence at the top of the
  prompt was costing the whole conversation."
- Concept source: docs/briefs/day24.md#the-concept

### Day 25 — 2026-12-15 — Prompt management, structured logs and dashboards
- Takeaway: the assistant's instructions now live in a versioned prompt store with the repo as the source of
  truth, so a wording change is reviewed, measured and then rolled out (or rolled back) without redeploying
  the app — and every answer records which wording version produced it.
- Numbers:
  - relabel without a deploy (`rag-dev`, 2026-12-15): topic tag "Machine Learning" on v1 → "DATA STRUCTURES"
    once the `experiment` label moved to v2 (no restart) → "Data Structures" after moving it back;
  - moving the prompts into the store changed nothing the model sees: 32 frozen prompt renderings identical,
    and a 3-question eval re-run answered entirely from its cache (9 hits, 0 misses, 0 model calls);
  - prompt fetches cost 0 Langfuse units (5 prompts every 60 s ≈ 7,200 fetches a day per instance, unlimited
    on the free plan);
  - logs: one JSON line per event carrying `request_id` and `trace_id`; a Gemini 503 ("high demand") showed
    up as one ERROR line whose `trace_id` led straight to its trace;
  - dashboard, Dec 12–15: chat latency p50/p95, time to first token, 1 ERROR (that 503), notional cost
    ≈ $0.030 on Dec 13, thumbs average 0 on n = 1;
  - tests 657 → 768.
- Capture now (only what depends on today's app state and can't be recreated later):
  - [ ] Langfuse `rag-dev` → Dashboards → Operations with Dec 12–15 data (crop the URL / project id)
  - [ ] Langfuse `rag-dev` → Prompts → `topic-classifier`: the version list (v1 `production` + `experiment`,
        v2 with the UPPERCASE rule and no label) and `chat-answer` → Metrics showing v1
  - [ ] the sidebar with "DATA STRUCTURES" next to normal-case tags, if those chats still exist (demo account)
- Make when writing the post (recreatable any time from git, the brief or this log):
  - [ ] diagram: repo copy → `sync_prompts --apply` (only setter of `production`) → Langfuse versions + labels
        → background fetch every 60 s → contract check → served version or repo copy
  - [ ] code card: a prompt's contract (`PromptSpec` for `chat-answer`: the refusal sentence, citation formats,
        turn-rules header) and the single-pass `render`
  - [ ] terminal card: `python -m scripts.sync_prompts` dry run → `--apply` → `unchanged` (re-runnable)
  - [ ] terminal card: `langfuse_check --last-trace` showing `| prompt topic-classifier v2`
  - [ ] code card: one JSON log line next to the trace id it points at
- Lesson / quote: "Putting prompts in a web UI is the easy part; deciding that the repo stays the source of
  truth, and that a fetched version must still say the exact sentences the code depends on, is what makes
  it safe."
- Concept source: docs/briefs/day25.md#the-concept
