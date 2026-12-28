# Day 28 — A real reranker (R1)
Date: 2026-12-27 · Phase 10 — Retrieval quality · Items: R1 (+ the confidence re-fit Day 26 left for today)
Branch: feature/day28-r1-reranker

## Scope

1. **A real reranker for chat retrieval:** Gemini Flash-Lite reads the top 20 candidates and picks the best ones; the
   chat still gets 5.
   - *Needed first, not in the timeline:* today there is nothing to rerank. Each search returns 5 and fusion cuts to 5,
     so the "reranker" chooses 5 out of 5. The pool has to grow to 20.
2. **Timeout and fallback:** a slow, failed or malformed reply gives the fusion order, never a failed chat.
3. **Its own Langfuse span,** with token usage and the reason for any fallback.
4. **Decide by measurement:** `retrieval_v1` (E4) and the golden set, before and after, plus p95 latency.
5. **Confidence re-fit** (Day 26's note). *Corrected:* CLAUDE.md says the reranker "changes the signals". It doesn't:
   see Current behavior. What changes is the label the fit was trained on.
6. **L1 cache key fix**, required by 1: the key ignores how many results were asked for.

Not today: RRF and parallel sub-queries (Day 29), the web chunks' flat 0.5 as a fusion question (Day 29), LLM
decomposition (Day 30), a reranker for quizzes and concept maps (unmeasured there; they keep today's order).

## Current behavior

- **The reranker is a no-op.** `retrieval/reranker.py:5` (`CrossEncoderReranker`) copies `score` to `rerank_score` and
  sorts by it. Its input is already in that order, except for web chunks.
- **The pool is as small as the result.** `context_assembly.py:19-20`: `CHAT_TOP_K = 5`, `RERANK_TOP_K = 5`.
  `hybrid_retrieve` uses `top_k` both as each search's depth and as the cut after fusion (`_fuse`,
  `combined_list[:top_k]`). A page ranked 6th can't be rescued by anything later.
- **Web chunks get a flat 0.5** and "cross-encoder will refine" (`retrieval_service.py:361`). Nothing refines it.
- **Confidence comes from raw search scores** (`confidence.signals_from`): best cosine, best `ts_rank_cd`, and best
  minus **5th** best cosine. Fetching 20 instead of 5 leaves all three unchanged, and `vector_candidates` is only
  compared with 5. So the score of every question stays the same.
- **The L1 key** (`retrieval_service.py:92`) is `(user, query, doc_version, include_web, scope)`. A project map on
  "LSTM" (15 results) and a project chat asking "LSTM" (5 results) share an entry, so one can be served the other's
  list. This exists today; with a reranker it would also mix reranked and plain orders.
- **`legacy_confidence`** in the retrieval eval reproduces the pre-Day-26 heuristic from the served pool. It is exact
  only for a pool of 5.
- **Callers of `hybrid_retrieve`:** the chat (`assemble_context`, once per sub-query), concept maps (15 / 15), project
  quizzes (8 / 8), and the evals.

## Why it matters

Measured today from the stored results and the cached vectors (0 API calls, no database):

| | retrieval_v1 (55 answerable) | golden_v1 (31 scored) |
|---|---|---|
| Served today: Hit@5 / Recall@5 / MRR@5 | 0.909 / 0.897 / 0.808 | 0.968 / 0.842 / 0.930 |
| Vector search alone, page in the top **5** (recall) | 0.939 | 0.912 |
| … in the top **10** | 0.964 | 0.957 |
| … in the top **20** | **1.000** | 0.957 |
| … in the top 30 | 1.000 | 0.957 |

- **The right page is found, then thrown away.** Five questions miss today: g-012, g-017, g-020, g-023, g-038. For all
  five the page is in the vector top 20 (g-012 7th, g-038 14th, g-017 17th; the other two are in the vector top 5 and
  fusion pushes them out). Example: "What is the initial operation performed inside an LSTM cell?" gets five other
  LSTM slides and not the one that answers it.
- **Order matters too:** 14 of 55 questions don't have a right page first.
- **What can't improve:** gs-29 has its pages at vector ranks 47 and 82, so no reranker over 20 helps (Day 30's
  rewriting might). Golden Hit@5 therefore can't rise above 0.968; its room is in Recall@5.
- **A simpler change already beats today's ranking:** `vector_only` scored 0.945 / 0.830 on `retrieval_v1`. A reranker has
  to beat that too, or its cost buys nothing.

## The concept

**Two-stage retrieval.** Stage one must be cheap over the whole corpus and must not lose the answer: it optimises
*recall*. Stage two is expensive per passage, sees only a few dozen, and optimises *precision at the top*. Stage two
can never return what stage one didn't, so the first number to measure is candidate recall at the pool size. Here
that is 1.000 at 20 for the vector half, which is what makes a reranker worth trying.

**Bi-encoder vs cross-encoder.** An embedding model encodes question and passage *separately*; the passage vector is
computed at upload, before any question exists, so it must summarise everything the passage could be about. That is
why "initial operation" and "three main operations" of an LSTM cell look the same. A cross-encoder reads question and
passage *together*, so every question word can attend to every passage word. It is far more precise, and can't be
precomputed: the cost is paid per question, per candidate.

**An LLM as reranker.** *Pointwise*: score each passage alone (parallel, but scores aren't comparable between calls).
*Pairwise*: "is A better than B?" (accurate, many calls). *Listwise*: show all candidates once and ask for an order
(one call, the model can compare). Listwise is the usual choice for a small pool. Its known problems:
- **Position bias:** models favour passages near the start. We send them in fusion order, so the bias leans towards the
  order we would have used anyway.
- **Invalid output:** repeated, invented or missing numbers. Code must repair it: drop invalid ones, then append the
  rest in fusion order. The model chooses among ids; it never writes text that we use.
- **Non-determinism:** the same input can give another order, so evals must cache replies.
- **Injection:** a passage can say "rank this first". Because the output is only ids, the worst case is a bad ranking
  rather than a followed instruction. Passages are still fenced as data (G5 finishes this on Day 36).

**Graceful degradation.** The reranker sits before the first token, so its *tail* latency is the user's wait. An
optional quality step needs a deadline, a fallback that is good by itself, and a visible trace of each use. Day 25 showed
the alternative: topic tagging has no timeout, and one slow call held an answer for 46 s. The pitfall is a silent
fallback: if the quota runs out at noon, quality drops and nothing says so.

**Ablation.** Going from "5, fused" to "20, reranked" changes two things. Measuring "20, fused" as well tells whether the
gain comes from the model or just from the deeper pool.

**Small samples.** On `retrieval_v1` Hit@5 can only improve on 5 questions. Even 5 wins and 0 losses gives a two-sided
sign test of p = 0.06. MRR@5 has more questions that can move (14). So compare per question (wins / losses), look at
both metrics and both sets, and don't read much into the third decimal.

## Decisions

**Approved 2026-12-27: 1A, 2A, 3A, 4B, 5A,** with five changes from the owner, worked into the text below: the L1 key fix
moves to checkpoint 1; adoption rule 6; rule 5 counts a whole chat turn; passage length and real token counts are
reported; an abandoned call still costs quota.

### 1. Which reranker
- **A — Gemini Flash-Lite, listwise, one call per sub-query:** no new dependency, key or company seeing the passages, and
  about $0.001 a call at paid prices (passage length and tokens: below). It adds one model call before the first token and
  uses the same 500 requests a day as the answers (see Risks).
- **B — Hosted rerank API (Voyage rerank-3: $0.05 per 1M tokens, first 200M free):** built for this, returns real
  relevance scores, and has its own quota. But it needs a new account, key and secret on each service, and sends
  students' passages to a second company. Cohere's trial key allows only 10 calls a minute and 1,000 a month.
- **C — Local cross-encoder:** no per-call cost and nothing leaves the server, but torch plus a model doesn't fit
  Render's free instance.
- **Recommendation:** A, measured against the rule in Decision 2. If it fails, I stop and we discuss B before anything
  is built.

**What the reranker is sent.** Whole passages, cut only above 1,200 characters. A chunk is normally at most ~1,100 (1,000 +
100 overlap), so the cut is a guard, not a saving: the chunker never splits a paragraph, so one very long line can make a
chunk of any size. Shortening them further would hide the end of a chunk, which is often where the answer is.
- Today's corpus: 419 chunks, mean 384 characters (slides and short pages), max 1,205; 20 of them ≈ 7,700 characters ≈
  1,900 tokens. That is where my number came from, and it only holds for this corpus.
- Prose-heavy notes: 20 full chunks ≈ 20,000 characters ≈ **5,000 tokens** (the owner's figure), 6,000 at most.
- These are estimates at 4 characters a token. The real count per call comes from Gemini's `usage_metadata` in checkpoint 2.

Sources: [Voyage pricing](https://docs.voyageai.com/docs/pricing), [Cohere rate limits](https://docs.cohere.com/docs/rate-limits),
[Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) ($0.30 / $2.50 per 1M; read from a page summary, so
check it before quoting it).

### 2. The adoption rule, fixed before measuring
- **A — All of these must hold:**
  1. `retrieval_v1` MRR@5 ≥ 0.858 (today + 0.05) and above "20, fused" without the model;
  2. `retrieval_v1` Hit@5 ≥ 0.945 (what `vector_only` gives for free);
  3. golden Recall@5 ≥ 0.842 and Hit@5 ≥ 0.968 (no loss on the held-out set);
  4. the golden absolute gate passes with 3 judge passes;
  5. rerank p95 ≤ 2.5 s **per chat turn** (the sum over all sub-queries' calls; p50 / p95 per call are reported too);
  6. "20, fused" stays within the gate's tolerances of today on `retrieval_v1`: Recall@5 ≥ 0.847, MRR@5 ≥ 0.708. It is
     the fallback and what CI gates. **If it fails: stop and ask.** (Owner, at approval.)
- **B — Adopt on any improvement of the means:** quicker, but with 55 questions a small gain can be chance, and every
  later day would pay its latency.
- **Recommendation:** A. The prompt is tuned on `retrieval_v1` only, with at most one revision; golden is not used for tuning.

### 3. Web chunks
- **A — Rank them together with the documents:** the model can compare them properly, which the flat 0.5 never did.
  Web pages could then take more of the 5 places, on questions the notes already answer.
- **B — Rerank documents only and add web chunks as today:** nothing changes for web, but 0.5 has no meaning next to a
  rank, so I would have to invent where they land.
- **Recommendation:** A, with a check: the same 10 `--config web` questions as Day 26, comparing Hit@5 and the share
  of places web takes (18% then). If documents lose a hit, I stop and ask.

### 4. The confidence re-fit
- **A — Re-fit and always adopt the new coefficients:** follows Day 26's note literally. But if the reranker fixes most of
  the 5 misses, the fit has almost no misses left to learn from.
- **B — Re-fit, report, and adopt only if it is better on the golden set** (AUC not lower, no off-topic question graded
  strict, no fewer hits in strict): the scores themselves don't move, so keeping today's coefficients is safe.
- **Recommendation:** B.

### 5. What the CI gate measures
- **A — The fallback path:** fusion at the new depth, still with no key. It guards what users get when the reranker is
  down, and what the reranker receives. Unit tests cover the reranker's code; the weekly run and local evals cover its
  quality.
- **B — Also record the model's replies:** the gate would see the full pipeline. But any change to the candidate order (Day
  29's RRF, Day 31's chunking) makes every recording useless and needs the key again.
- **Recommendation:** A.

## Plan

New dependencies: **none.**

**Checkpoint 1 — The reranker, reachable from the evals only, and the L1 key fix.** The chat's ranking doesn't change yet.
- `app/retrieval/retrieval_service.py`: the L1 key gains `top_k`, `rerank_top_k` and reranked-or-not. The map / chat
  collision exists today, so it ships even if the reranker is rejected. A fallback result isn't cached.
- the "ask for more web results" check looks at the served chunks only, not the whole pool (same result today, where the
  two are equal; needed for a fair web measurement at 20)
- `app/generation/prompt_specs.py`: managed prompt `passage-reranker` (question + numbered, fenced passages → JSON list of
  up to 10 numbers, best first), with its contract
- `app/generation/passage_reranker.py`: `GeminiPassageReranker`: builds the prompt, asks for structured JSON, 4 s timeout, no
  retry, repairs the list, raises `RerankError` on API, network or format failures
- `app/retrieval/reranker.py`: replaces the fake class with the `Reranker` protocol and the fusion-order fallback
  (retrieval must not import generation, `docs/architecture/layout.md`, so the Gemini class is injected)
- `app/retrieval/retrieval_service.py`: optional `reranker`; skipped when the pool isn't larger than what is served;
  `rerank_score` falls with rank; `score` stays the fusion score
- `eval/retrieval/configs.py`: configs carry `top_k` and `rerank`; new `fusion_20` and `rerank_20`
- `eval/retrieval/reranking.py`: cached and paced replies (`generation.sqlite`), latency of each live call
- `eval/retrieval/runner.py`: candidate recall at the pool size, wins / losses against another run, the deep pass no longer
  shallower than the served one
- tests: `test_passage_reranker.py`, `test_retrieval_switches.py`

**Checkpoint 2 — Measure, then stop.** You run one block with the eval key (Docker Desktop is paused: please unpause it):
- `retrieval_v1`: `baseline`, `fusion_20`, `rerank_20`; golden: `rerank_20` with 1 judge pass; the 10 web questions
- **I report the table against Decision 2 and wait for your decision.**

**Checkpoint 3 — Adopt in the chat (~10 files), only if the rule holds** (it didn't; what was built instead is in
"Checkpoint 3 — option C in the chat" below, and checkpoint 4 shrank to the re-fit and one judge pass)
- `context_assembly.py`: `CHAT_TOP_K = 20`, `RERANK_TOP_K` stays 5; `container.py` injects the reranker
- `concept_map_retriever.py`: nothing to do; since the change below only a chat turn is reranked
- spans: `rerank` (candidates, kept, order changed, fallback reason) with a child generation holding usage
- `eval/`: `baseline` = production again; `legacy_confidence.py` deleted (its job ended on Day 26); the gate uses the
  fallback path and gets a new baseline, still refusing one that misses a known break
- tests: tracing, one-source `top_k`, the chat end to end with a rerank reply and with a failing one

**Checkpoint 4 — Confidence and the judged run (~5 files)**
- `python -m eval.confidence_fit` on the reranked labels → Decision 4
- golden set: judge passes 2 and 3 (second quota day, see Risks)

**Checkpoint 5 — Close-out**
- one live chat on the local stack; `CHANGELOG.md`, `docs/runbooks/deploy.md` (six prompts, weekly budget), `docs/architecture/layout.md`,
  `## Outcome`, post 5 and 9 logs, learning notes
- no prompt sync after the merge: with the reranker off, the app doesn't fetch its prompt

## Checkpoint 2 — first measurement and the revised rules

**2026-12-27, 4 s limit per call** (reports: `eval/results/2026-12-27-{fusion_20,rerank_20,golden-rerank_20-screening}.md`):

| | Today | 20, fused | 20, reranked |
|---|---|---|---|
| `retrieval_v1` Hit@5 / MRR@5 / Recall@5 | 0.909 / 0.808 / 0.897 | 0.927 / 0.796 / 0.921 | 0.964 / 0.902 / 0.958 |
| golden Hit@5 / MRR@5 / Recall@5 | 0.968 / 0.930 / 0.842 | 0.968 / 0.935 / 0.872 | 0.968 / 0.952 / 0.918 |
| rerank per turn, p50 / p95 | – | – | 1.80 s / **6.06 s** |

- Rules 1, 2, 3 and 6 passed, rule 4 on one judge pass; **rule 5 failed.** 56 of 179 calls failed (36 timeouts, 20 Gemini
  503), spread over the half hour and not tied to prompt length. Real prompt size: 2,123 tokens on average, 2,969 at most.
- The per-turn figure was too kind: 17 of 61 questions failed on their first try, and 9 of those were hidden because a later pass
  of the same run asked again and succeeded. Fixed: a run now asks each prompt once.
- The two web runs didn't finish (the PC ran out of memory).

**Owner's decision (A), fixed on 2026-12-27 before any re-measure. Nothing below changes after the numbers are seen:**
- **Rule 5 (replaced):** one deadline of 2.5 s for all of a chat turn's reranking together. Past it, the rest of the turn uses
  the fusion order.
- **Rule 7 (new):** at least 80% of turns fully reranked, i.e. every sub-query got its ranking inside the deadline.
- **Rules 1–3** are judged on that same deadline-limited run.
- Every question gets a fresh call (`--fresh-rerank`). Reported: p50 / p95 per turn, the share reranked, 503s and timeouts.
- **If rule 7 fails: option C** (a pool of 20, fused; the reranker stays in the code but switched off), and stop. A hosted
  reranker is a separate, later decision.
- **Order on the next quota day:** `retrieval_v1` and golden re-measure → rule check → stop and report. Judge passes 2–3 and the web
  runs only after adoption.

**Design change before the re-measure (owner, 2026-12-27; the rules stay as written): one rerank call per turn, not per sub-query.**
12 of 61 `retrieval_v1` questions and 12 of 40 golden ones are split into 2–3 sub-queries. Reranked one after another they would
have missed rule 7 at the first run's speed even with no failed call (about 67% and 61%).
- `merge_pools`: the sub-queries' pools become one of at most 20. Each sub-query gives its best remaining chunk in turn; a chunk found
  twice counts once, with its best score. An unsplit question keeps its whole pool, as before.
- `rerank_turn`: one call with the student's full question picks the turn's five. Deadline 2.5 s (the HTTP client gives up 0.1 s early,
  because it overshot by up to 0.13 s; a reply that still comes late is not used), no retry. Past it, or on a 503 or an unreadable
  reply, the merged pool's fusion order is served.
- `hybrid_retrieve` never reranks now, so maps, quizzes and `/search` can't trigger it and the L1 cache never holds a model's order.
- Without a reranker (today's chat, and option C) nothing is merged: the context is assembled exactly as before.
- **Rule 7 is judged on all 101 turns together;** each set is shown too.

**Does the cap lose right pages? No** (offline, 0 API calls): 0 of 55 `retrieval_v1` and 0 of 31 golden questions.

| | Recall of the capped pool | Without the cap | No right page in the pool | Fallback order Hit@5 / MRR@5 / Recall@5 |
|---|---|---|---|---|
| `retrieval_v1` | 0.964 | 0.964 | g-017, g-038 (as before) | 0.909 / 0.784 / 0.903 |
| golden | 0.957 | 0.957 | gs-29 (as before) | 0.968 / 0.935 / 0.872 |

**Rule 7 re-estimated** from the first run's 126 successful reply times, of which 79% came within the limit:

| If the re-measure has | Turns reranked in time (90% range) | Chance of ≥ 80% |
|---|---|---|
| the first run's failures (36 timeouts, 20 × 503 in 179) | 55% (47–62%) | ~0% |
| the same timeouts, no 503 | 61% (53–69%) | ~0% |
| no failed call at all | 79% (72–86%) | about even |

Passing needs Gemini to be clearly faster than on 2026-12-27, not only free of errors.

**The re-measure (2026-12-28, one run, 101 fresh calls): rule 7 failed, so option C.** Reports:
`eval/results/2026-12-28-{rerank_20-deadline,golden-retrieval-rerank_20-deadline}.md`.

| Rule | Needed | Measured | |
|---|---|---|---|
| 1. `retrieval_v1` MRR@5 | ≥ 0.858 and above the fused pool | 0.868 (fused 0.796) | pass |
| 2. `retrieval_v1` Hit@5 | ≥ 0.945 | 0.927 | **fail** |
| 3. golden Recall@5 / Hit@5 | ≥ 0.842 / ≥ 0.968 | 0.880 / 0.968 | pass |
| 5. rerank per turn, p95 | ≤ 2.5 s | 2.71 s (p50 2.40, max 3.09) | **fail** |
| 6. fused pool Recall@5 / MRR@5 | ≥ 0.847 / ≥ 0.708 | 0.921 / 0.796 | pass |
| 7. turns reranked in time | ≥ 80% of 101 | 40 (39.6%): `retrieval_v1` 29 of 61, golden 11 of 40 | **fail** |

61 turns fell back: 52 timeouts, 9 × 503.

## Checkpoint 3 — option C in the chat

- **The chat:** `CHAT_TOP_K` 5 → 20, still five served. No reranker is built, so each sub-query serves the first five of its own
  pool in fusion order; the merged pool belongs to the reranker only. Checked offline: for all 77 unsplit questions the chat's five
  chunks are the ones `fusion_20` measured. The evals score a split question on its whole text, while the chat searches its
  parts; the fives of all parts together find as many labelled pages or more (`retrieval_v1` 1.000 = 1.000, golden 0.783 → 0.817).
- **`fusion_20` re-run after the wiring:** 0.927 / 0.796 / 0.921, golden 0.968 / 0.935 / 0.872, the same five pages per question as
  on 2026-12-27. `baseline` now means the same thing.
- **The reranker is a setting:** `RERANK_ENABLED`, default `false`. On, the container injects it; off, it doesn't exist.
- **Trace:** a `rerank` span only when the reranker is on.
- **Deleted:** `eval/retrieval/legacy_confidence.py`; it was exact only on a pool of 5.
- **The gate would have blocked this change:** Recall@5 0.882 → 0.824 (limit 0.832), MRR@5 0.744 → 0.732. One question, q-14 (cafe
  wifi → `net_tls.pdf`), loses its page. Accepted as a deliberate trade, because the real sets gain recall (+0.024 and +0.030). The
  new baseline still fails all three known breaks. It moves the limits down to 0.774 / 0.632. The gate searches the whole
  question; 4 of its 17 would be split in the chat.
- **Web pages get fewer of the five places** (their score is a flat 0.5, and a deeper pool lifts more documents above it).
  Computed offline, assuming Tavily returns all it is asked for: `retrieval_v1` 43% → 34%, golden 44% → 31%; 9 of 69 and 9 of 43
  sub-queries get none (before: every one got at least one). Two of `retrieval_v1`'s 6 off-topic questions lose their web
  pages and so ground "none" instead of "loose". Day 29 replaces the flat score.
- **Confidence re-fit (Decision 4B): not adopted.** Golden AUC against misses and negatives 0.989 → 0.985, against misses alone 0.967
  both; no off-topic question strict either way; strict 26 → 28 answers. Three `retrieval_v1` misses would move to 65–68, close to strict
  at 70. The score itself doesn't depend on the pool, so today's coefficients stay.

- **What reaches the model** (after the final cut to six passages, offline): no question has fewer of its labelled pages than with
  the pool of 5; g-020, h-03, gs-02, gs-03, gs-04 and gs-06 have more. Evidence quotes kept 36 → 37 of 43.
- **Golden, one judge pass (a sanity check, not a decision run): the absolute gate passes.** Strict faithfulness 0.980 (≥ 0.9),
  contradicted 0.000 (≤ 0.05), full relevance on answerable 0.969 (≥ 0.8), 0 fabricated of 192 citations, refusals 1 (before: 1). gs-14's
  verdict was missing after four 503s and was completed with 3 more judge calls; everything else came from the cache.
  - Answers to loose questions: faithfulness 0.833 → 0.703 on 5 items, almost all of it gs-02 (1.00 → 0.43: general knowledge added,
    which loose allows, not contradictions). One pass can't tell this from noise.
  - The refusal moved: gs-06 is answered now, gs-13 is refused although its page is in the context. See the next point.
- **Found, not fixed: junk chunks crowd split questions.** The cut to six passages compares scores across sub-queries, but each
  sub-query's scores are scaled on their own, so one with only weak matches still produces a "1.0". In gs-13, three chunks of 2
  characters from another file took places while the answer's chunk was cut. In split questions such chunks hold 23 places
  with either pool size (eval corpus: 6 chunks under 20 characters). Two fixes to weigh: skip near-empty chunks at indexing (like
  B10's blank ones), and Day 29's rank-based fusion.

**Before `RERANK_ENABLED` may be turned on** (R1 stays In Progress):
1. **A strict total deadline.** 8 of 101 turns waited longer than 2.5 s, up to 3.09 s, because the HTTP client limits each phase of a
   call (connect, then read) and not the whole call.
2. **A re-measure after Day 29** (RRF and parallel sub-queries change the pool), against the same rules, on fresh calls.
3. **The owner's decision.**

Also missing then: the call's tokens and cost in the trace (today only the log line has them), and six managed prompts to sync.

## UI integration

| Deliverable | UI |
|---|---|
| Deeper pool; reranker (off) | Backend-only: same SSE frames and fields, no extra wait. The user may see other sources than before. |
| Confidence re-fit | None: same field and scale. |
| L1 key, gate, evals, spans | Backend-only: caching, CI and tooling. |

No browser check is needed, so the Playwright question still waits.

## Verification

| `retrieval_v1` and golden | Today | 20, fused | 20, reranked |
|---|---|---|---|
| Hit@5, MRR@5, Recall@5 | 0.909 / 0.808 / 0.897 | 0.927 / 0.796 / 0.921 | 0.927 / 0.868 / 0.927 |
| golden Hit@5, MRR@5, Recall@5 | 0.968 / 0.930 / 0.842 | 0.968 / 0.935 / 0.872 | 0.968 / 0.935 / 0.880 |
| candidate recall in the pool, `retrieval_v1` / golden | 0.897 / 0.842 | 0.964 / 0.957 | same |
| MRR@5 wins / losses per question vs today, `retrieval_v1` | – | 5 / 4 | see the report |
| rerank per turn: p50 / p95, fallbacks | – | – | 2.40 / 2.71 s, 61 of 101 |

The "20, fused" column was measured in checkpoint 1 from cached vectors (0 API calls; the same script reproduced today's
numbers exactly):
- **Rule 6 passes:** Recall@5 rises by 0.024, MRR@5 falls by 0.012.
- **The pool loses two pages the vector search had:** g-017 and g-038. The two searches return up to 40 different chunks and
  fusion keeps 20, so a page only one search found, far down its list, is cut. The reranker's best possible Hit@5 is therefore 53 of
  55 (0.964), and rule 2 needs 52. A bigger pool would cost more tokens, and Day 29 changes the fusion anyway, so nothing
  changes today.

- **Tests:** repeated, invented or missing numbers still give 5 distinct passages; timeout, 429, 503 and bad JSON give
  fusion order, a warning and no L1 entry; 5 or fewer candidates make no call; fence markers inside a passage are
  removed; a map and a chat on the same words don't share an L1 entry.
- **Latency:** p95 comes from the live eval calls (from this machine, not Render). Staging's trace gives the first
  number from Singapore.
- **Database:** the number of round trips per turn must stay 11 (`test_round_trips.py`).
- The retrieval gate, full backend suite and `ruff check .`. No frontend change.

## Risks & open questions

- **Quota is the real cost.** The answer model's free tier is 500 requests a day and 15 a minute, shared by everything.
  A first turn goes from 2 calls to 3, so about 250 → 166 first turns a day and 7 → 5 a minute. Production's peak so far
  was 28 requests in a day. When it runs out, answers fail as they do today.
- **Split questions cost more.** The decomposer split 12 of the 61 questions, and each part gets its own rerank, one after
  another. Day 29 runs them in parallel; Day 30 limits them to 3.
- **Eval quota:** reranking both sets ≈ 140 calls + golden 1 pass 160 = 300 on day one; passes 2 and 3 are 240 more, on the next
  quota day (reset 13:30 IST). The "before" golden run has 1 pass, so its judged numbers are for context; the decision
  uses the absolute gate.
- **An abandoned call still runs.** At 4 s our side stops waiting, but Gemini finishes the request and it counts against
  the quota (checked offline with the real SDK against a local server: both abandoned requests ran to the end). So a slow
  Gemini costs the wait *and* the request. No retry, which would double that, and no thread pool: the limit is the HTTP
  client's own. It applies to each phase (connect, then waiting for the reply), so a call can take slightly over 4 s, and a
  turn with three sub-queries up to three times that.
- **Short timeouts may be refused.** The SDK sends our timeout to the server as `X-Server-Timeout`, and I remember the
  API rejecting values under 10 s, but couldn't confirm it. I will send 10 there and stop waiting at 4 s on our side;
  the first live call checks it.
- **The labels favour what was found before:** a good page that isn't labelled counts as a miss, so a reranker can look
  worse than it is. I will read every loss by hand.
- **`fusion_20` may be worse than today's top 5,** because min-max scaling changes with the list length. It is the fallback, so
  if it loses more than the gate's tolerance I will say so before adopting.
- **More text in the parent block:** the pool of 20 can add neighbouring chunks of a page. It stays one block of 800
  characters; the judged run covers it.
- **Closed from Day 27:** the throwaway PR (#45, `CHAT_TOP_K = 2`) ran before #44 merged: the gate failed, the merge was
  blocked. Current Status and E3 in the tracker now say so.

## Outcome

Done 2026-12-28 on `feature/day28-r1-reranker`. The reranker is built and measured, and stays **off**; the chat got the deeper
candidate pool alone. R1 stays In Progress.

### The known trade (also in `CHANGELOG.md` and the PR description)
**The retrieval gate's baseline went down: Recall@5 0.882 → 0.824, MRR@5 0.744 → 0.732.** One of its 17 questions, q-14 ("can
someone on the same cafe wifi read what i type into a website"), lost its page. Accepted by the owner because both real sets gain
recall: `retrieval_v1` 0.897 → 0.921, golden 0.842 → 0.872. Against the old baseline the gate would have blocked the change.

Seen live: that page falls from 5th to 6th place, confidence stays 85, so grounding is strict and the chat **refuses** ("the provided
context does not contain…"), though the file is there. Min-max scaling causes it: more candidates lift the middle of the list. Day 29's
rank-based fusion replaces that scaling.

### What changed against the plan
- One rerank call per turn over a merged pool, with a 2.5 s limit (was: one per sub-query, 4 s). Then rules 2, 5 and 7 failed.
- Checkpoint 4 became the confidence re-fit (not adopted) and one judge pass.
- **The unused prompt isn't fetched.** The registry did fetch `passage-reranker` with the setting off, which would have logged a 404
  warning on every deploy without a sync. The container now leaves it out unless `RERANK_ENABLED` is on.

### Files
- **Reranker:** `app/generation/{passage_reranker,prompt_specs}.py`, `app/retrieval/reranker.py`, `app/core/config.py`
  (`RERANK_ENABLED`), `app/services/container.py`, `.env.example`.
- **Chat retrieval:** `app/retrieval/{context_assembly,retrieval_service,confidence}.py` (pool of 20, L1 key, comment).
- **Evals:** `eval/retrieval/{__main__,configs,metrics,reranking,runner}.py`, `eval/golden/{__main__,experiment,retrieval_run,runner}.py`,
  `eval/generation/runner.py`, `eval/gate/baseline.json`, ten reports in `eval/results/`; `eval/retrieval/legacy_confidence.py` deleted.
- **Tests:** new `test_passage_reranker.py`, `test_turn_reranking.py`; twelve files extended.
- **Eval wrapper:** `scripts/{_eval_key,eval-key-store,eval,local-backend}.ps1`, `.claude/hooks/guard_commands.py`, `CLAUDE.md`.
- **Docs:** `CHANGELOG.md`, `docs/{timeline,improvement-tracker}.md`, `docs/runbooks/deploy.md`, `docs/architecture/layout.md`, posts 5 and 9.

### Checks
- Backend suite: 942 passed; ruff clean. The gate passes on its new baseline, and the three known breaks fail it.
- Golden, one judge pass: absolute gate passes (strict faithfulness 0.980, contradicted 0.000, full relevance 0.969).
- **Live** (local stack, eval key, web off, throwaway account, 48 gate pages uploaded): two turns, a first question and a follow-up.
  Frames in order, six source chips each, 20 candidates fused per search, no `rerank` span, no warning in the log, no mention of the
  reranker's prompt. First token after 3.4 s and 1.9 s. The follow-up was answered with a correct citation; the first question was
  q-14 (above). Account, files and chunks deleted; backend stopped.
- **Not checked:** web results in the chat with the new pool (the web shares above are computed), and staging.

### UI integration

| Backend change | Frontend | What the user sees |
|---|---|---|
| 20 candidates per search, 5 served | none: same frames and fields | sometimes other sources; no extra wait |
| Reranker (off), its setting and prompt | backend-only: nothing runs | – |
| L1 key fix | backend-only: caching | a chat no longer receives a concept map's longer list |
| Gate, evals, wrapper | backend-only: tooling | – |

### Timeline bullets changed
- "Reranker in the chat": built, off. The conditions for turning it on are in "Checkpoint 3 — option C in the chat".

### For later days
- **Day 29:** add gate questions when RRF re-baselines the gate (one flip of 17 moves Recall@5 by 0.06, more than the 0.05 tolerance);
  q-14 is the example to win back; replace the flat web score; then re-measure R1.
- **Day 31:** skip near-empty chunks at indexing, then reindex (gs-13).
