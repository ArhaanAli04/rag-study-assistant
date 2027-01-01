# Day 29 — Reciprocal Rank Fusion and parallel sub-queries
Date: 2026-12-31 · Phase 10 — Retrieval quality · Items: R4, CO2 (+ R1's strict deadline)
Branch: feature/day29-r4-co2

## Scope

1. **Better fusion of the vector and keyword results (R4).** *The timeline's method fails its own test:* RRF with k = 60
   must beat `vector_only`, and it is clearly worse than both `vector_only` and today's fusion (Why it matters).
   Decision 1 asks what to do instead.
2. **A real score for web pages** instead of the flat 0.5 (Decision 2).
3. **Sub-queries searched at the same time (CO2).** *As written, not a fit:* `asyncio.gather` needs an async caller. The
   chat has been plain `def` in a thread pool since v0.3.1 (B14), so threads do the job (Decision 3).
4. **Topic tagging no longer delays the answer.** *Not in the timeline's bullets;* CO2's tracker row left it for this day
   (Decision 4).
5. **More gate questions,** so one lost page can't move Recall@5 by more than the 0.05 tolerance.
6. **q-14** (cafe wifi): win its page back, then check whether strict grounding is chosen when the answer's page was cut.
7. **Reranker (R1):** a strict total deadline. *No re-measure (owner):* nothing today can change its result.

Not today: query rewriting and the limit of 3 sub-questions (Day 30), near-empty chunks (Day 31), the strict refusal
rule itself (B16), a better keyword score (Postgres full-text has no IDF; an idea, not planned).

## Current behavior

- **Fusion** (`retrieval_service.py`, `_fuse`): each list of 20 is scaled so its best is 1 and its worst 0, then
  0.6 × vector + 0.4 × keyword. The best 20 are kept and 5 are served.
- **Web chunks** all score 0.5 (`hybrid_retrieve`, step 9.5). Each one is also embedded, one text at a time against the
  quota, and **nothing reads that embedding**.
- **Sub-queries run one after another** (`context_assembly.py`, `for subq in sub_queries`). Each one waits for an
  embedding, two database searches and a live Tavily search. Day 17 measured about 4.3 s for each extra sub-query.
- **Topic tagging** (`chat_pipeline.py`, `_classify_topic`) is a Gemini call with no timeout, made before retrieval, although
  the tag is only written after the answer. Staging: 3–4.5 s on a first turn, once 46 s (Day 25). It also delays cached answers.
- **The gate** has 17 questions; one lost page moves Recall@5 by 0.06.
- **The reranker's 2.5 s limit** applies to each phase of the HTTP call, so a turn could wait 3.09 s.
- **Other users of the fusion:** concept maps (15 results) and project quizzes (8). They get any fusion change too.

## Why it matters

Measured today from both raw lists of every question (cached vectors, read-only database, 0 API calls). The script
reproduces the official numbers of `baseline` and `vector_only` exactly. Each cell is Hit@5 / MRR@5 / Recall@5.

| Fusion of 20 + 20 | `retrieval_v1` (55) | golden (31) | gate (17) |
|---|---|---|---|
| Today, 0.6 / 0.4 | 0.927 / 0.796 / 0.921 | 0.968 / 0.935 / 0.872 | 0.824 / 0.732 / 0.824 |
| `vector_only` | 0.945 / 0.833 / 0.939 | 0.968 / 0.892 / 0.912 | 0.882 / 0.760 / 0.882 |
| **RRF, k = 60 (timeline)** | **0.855 / 0.684 / 0.848** | **0.903 / 0.847 / 0.770** | **0.765 / 0.721 / 0.735** |
| RRF, k = 20 | 0.873 / 0.688 / 0.867 | 0.903 / 0.847 / 0.770 | 0.765 / 0.721 / 0.735 |
| RRF, k = 60, weights 0.8 / 0.2 | 0.873 / 0.735 / 0.867 | 0.968 / 0.884 / 0.845 | 0.765 / 0.725 / 0.735 |
| Today's method, 0.7 / 0.3 | 0.927 / 0.832 / 0.921 | 0.968 / 0.968 / 0.894 | 0.882 / 0.744 / 0.882 |
| **Today's method, 0.8 / 0.2** | **0.927 / 0.832 / 0.921** | **0.968 / 0.935 / 0.904** | **0.882 / 0.744 / 0.882** |
| Today's method, 0.9 / 0.1 | 0.927 / 0.826 / 0.927 | 0.968 / 0.903 / 0.904 | 0.882 / 0.752 / 0.882 |

- **Why RRF loses.** It uses positions only, so the best keyword hit counts as much as the best vector hit. Here the best
  keyword hit is wrong for 33 of 55 questions, the best vector hit for 13. RRF also favours chunks that are in both lists:
  4.6 of the 5 served, against 3.3 today. A page that only the vector search finds is pushed out. Example: g-025's page is
  the **best** vector hit and shares no keyword; RRF puts it 9th.
- **RRF would make the chat refuse more.** On the two real sets, five questions would be graded strict with their page cut
  (g-021, g-025, g-029, gs-22, gs-27). Today and with 0.8 / 0.2: none.
- **The keyword half has too much weight today.** q-14's page is 4th in the vector list, absent from the keyword list, and
  ends 6th. With 0.8 / 0.2 it is served again.
- **Split questions wait in line.** "What is an LSTM and how does a GRU differ?" pays for two Tavily searches in a row.
- **One slow tagging call holds the whole answer,** for a label in the sidebar.

## The concept

**Rank fusion and score fusion.** Two searches return scores on different scales (cosine 0.5–0.8, `ts_rank_cd` 0–2).
*Score fusion* rescales them and adds them with weights. *RRF* ignores scores: each list gives a chunk 1 / (k + rank), and
the sums decide. k = 60 flattens the curve: rank 1 gives 0.0164, rank 20 still 0.0125. So being in *both* lists nearly
always beats being first in *one*.

**When RRF is right.** When both searches are about equally good, and you have no labelled data to set weights. Neither holds
here. The research agrees: Bruch, Gai and Ingber compared both and found that a weighted sum of normalized scores
beats RRF, that RRF is sensitive to its parameters, and that a small labelled set is enough to choose the weight
([An Analysis of Fusion Functions for Hybrid Retrieval](https://arxiv.org/abs/2210.11934)). "RRF is the standard" is a good
starting point, not a result.

**Look for a plateau, not a peak.** With 55 questions, the best of many settings is partly luck. A setting is trustworthy when
its neighbours do about as well. 0.70 to 0.85 all give MRR@5 0.826–0.832 on `retrieval_v1`.

**What the test sets don't show.** Their questions are mostly full sentences, where meaning wins. Keyword search earns its place on
exact terms (an error code, "BPTT", a formula's name). A set without such questions will always say "drop the keywords".

**Threads and waiting.** Sub-queries spend their time waiting for the network, where Python threads really do run side by side.
Total time becomes the slowest part instead of the sum. What to watch:
- **Shared limits:** each parallel search holds one of the pool's 10 database connections, so the number per turn is capped.
- **Context:** the current trace and request id live in `contextvars`, which a new thread doesn't get. Each task needs its own
  copy, or its spans start new traces.
- **Order:** results must be combined in question order, not in finishing order, or the same question gives different answers.
- **Shared objects:** a cache written by two threads needs a lock.

**The critical path.** Only work the first token depends on should run before it. The topic tag isn't, so it can run beside the
answer. A *deadline* is a limit on the whole wait; an HTTP timeout usually limits each phase, so the total can be longer.

## Decisions

**Approved 2026-12-31: 1B, 2A (fallback B), 3A, 4A,** with four changes from the owner. They win over the text further down.

1. **The B-or-C rule, fixed before any gate question was written.** On the new gate (about 32 questions, at least 6 exact-term, ids
   `x-NN`), B stays if its Recall@5 is at least `vector_only`'s on all questions **and** higher on the exact-term ones; otherwise C. A tie
   goes to B. I read the tie sentence as covering the exact-term part too, so equal there also means B. The questions are written and
   frozen first, then measured once.
2. **Reranker: build the strict deadline, skip the re-measure.** It has made one call per turn since Day 28, so nothing today can raise
   rule 7's share. **Re-measure only when something real changes: a paid tier, a faster model, or another provider.**
3. **Topic tagging must never delay `message_id` or `[DONE]`.** A tag that is ready when the answer ends is written with the answer (11 round
   trips, as today). A late one is collected after `[DONE]` and written on its own, which costs 3 round trips after `[DONE]` that nobody waits for. Such a
   turn makes 13 in all, not 14: 10 before `[DONE]`, because its last transaction has no topic UPDATE.
   Test: `[DONE]` arrives on time while tagging hangs.
4. **How a web chunk gets onto the documents' scale:** with `lo` and `hi` the lowest and highest cosine among that query's document
   vector candidates, its score is `0.8 × clip((cosine − lo) / (hi − lo), 0, 1)`: the same formula as a document's vector half, with no
   keyword part. So a web page can equal the best document match on meaning, never beat it, and a tie goes to the document. With no
   document candidates it is `0.8 × cosine`. Tested directly.

### 1. Fusion
- **A — RRF, k = 60, as in the timeline:** simple and standard. Measured, it lowers MRR@5 on 15 of 55 `retrieval_v1` questions and
  raises it on 1, and loses golden Recall@5 0.872 → 0.770.
- **B — Keep today's method, weights 0.8 / 0.2:** better than today on all three sets; no `retrieval_v1` question gets worse (6
  better), and q-14 is back. It costs one changed pair of numbers, but it only *ties* with `vector_only`, so it doesn't meet
  the timeline's "must beat" either.
- **C — `vector_only` for ranking, keywords only when the embedding fails:** simplest, and one page better than B on `retrieval_v1`
  (g-023). It ranks worse on golden (MRR@5 0.892 against 0.935) and gives up exact terms, which our sets hardly test.
- **Recommendation:** B, with a check that can still overturn it: the new gate questions include exact-term ones, written before I
  see any result. If `vector_only` has the higher Recall@5 on those too, I stop and we take C.
- *Caution:* I saw all three sets while comparing, so golden is not a clean held-out set for this choice. The weight itself
  follows `retrieval_v1` (0.70, 0.75 and 0.80 tie on MRR@5; 0.80 keeps the most right pages among the 20 candidates).

### 2. Web pages
- **A — Their own similarity:** score a web chunk by its cosine to the question, on the same scale as the documents' vector
  half, at most 2 of the 5 places when the documents score loose or better. It uses the embedding we already pay for.
- **B — Keep 0.5 and delete the unused embedding:** saves up to 0.75 s (Day 17) and quota on every search. The number stays
  arbitrary, and with 0.8 / 0.2 web would take about 38% of the places instead of 48% (simulated with 4 web chunks a question).
- **C — A third RRF list, as in the timeline:** only makes sense with RRF for the documents.
- **Recommendation:** A if it passes this rule, otherwise B. On the same stored web results, A must lose no labelled page that B
  serves, and an off-topic question that has web results must still get some. The cap is needed: in vectors left over from Day 26's
  web runs, more than five web chunks beat g-001's 5th-best document chunk, so web would have filled all five places.

### 3. How to run sub-queries in parallel
- **A — A small thread pool per turn, at most 3 at once:** fits the synchronous pipeline, and 3 is Day 30's limit too. A turn can
  hold 3 of the 10 database connections for a moment, instead of 1.
- **B — `asyncio.gather` with `to_thread`, as in the timeline:** the same threads underneath, plus an event loop started inside a
  worker thread for each turn. It would only pay off if the whole pipeline became async.
- **Recommendation:** A.

### 4. Topic tagging
- **A — Run it beside the answer:** it starts with retrieval, and the tag is collected without making the answer wait
  (change 3 above). If the call fails, the chat stays untagged and the next message tries again. The call also gets a 10 s timeout.
- **B — Keep it in front, with a timeout:** the smaller change, and it stops the 46 s case. Every first turn still waits 3–4 s.
- **C — Leave it for another day:** today stays with the timeline's bullets.
- **Recommendation:** A. For a one-part question this is the only speed-up of the day.

## Plan

New dependencies: **none.** No migration, no new setting.

**Checkpoint 1 — Gate questions first, on today's code** (so they can't be written to suit the new fusion)
- `eval/gate/questions.jsonl`: 17 → about 32, among them at least 6 exact-term questions and a few two-part ones; `corpus.jsonl` only
  if a topic has no page. With 32, one lost page costs 0.031 and two cost 0.063, which blocks.
- `eval/gate/vectors.npz` recorded with the eval key (about 20 embedding calls); `baseline.json` for today's fusion
- `tests/test_eval_gate.py`

**Checkpoint 2 — Fusion and web score**
- `app/retrieval/retrieval_service.py`: the two weights as named constants, 0.8 / 0.2; the web score (Decision 2)
- `eval/retrieval/configs.py`: imports the weights instead of copying them
- `eval/retrieval/runner.py`: web results stored on disk, so both options are compared on the same pages; the report's "flat 0.5" section
- `eval/gate/baseline.json` again, with the three known breaks still failing
- tests: `test_retrieval_switches.py`, `test_retrieval_eval.py`
- **I report the numbers and the two rules, then wait for you.**

**Checkpoint 3 — Parallel sub-queries and topic tagging**
- `app/retrieval/context_assembly.py`: the thread pool, a context copy per task, results in question order
- `app/retrieval/retrieval_service.py`: a lock around the L1 cache's writes
- `app/services/chat_pipeline.py`, `app/generation/topic_classifier.py`: tagging beside the answer, 10 s timeout
- `eval/retrieval/embedding_cache.py`: usable from several threads (sqlite refuses that today)
- `eval/turn_timing.py` (added during the work): the latency measurement, allowed in `scripts/eval.ps1`
- tests: `test_chat_tracing.py`, `test_event_loop.py`, `test_round_trips.py`, new `test_parallel_retrieval.py`

**Checkpoint 4 — Reranker deadline**
- `app/generation/passage_reranker.py`: one deadline for the whole call; `eval/retrieval/reranking.py` times it the same way
- tests for the deadline. No re-measure (change 2 above); the condition for one goes into the tracker's R1 row.

**Checkpoint 5 — Close-out**
- one judged golden pass (about 160 requests), a live chat on the local stack, `CHANGELOG.md`, `docs/architecture/layout.md`,
  `docs/improvements.md` (R4's direction says RRF), `## Outcome`, posts 5 and 9, learning notes

## Checkpoint 1 — results (2026-12-31)

- 16 new questions (6 student-worded, 10 exact-term `x-NN`), 33 in total, no new page; 16 embedding calls. Frozen at sha256 `5f108bf7b912`
  before any measurement and not changed since. One lost page now costs 0.030 of Recall@5, two cost 0.061 and block.
- **Baseline of today's fusion:** Recall@5 0.909, MRR@5 0.862. The three known breaks still fail it. All 16 new questions already find their
  pages; the only misses are the old q-13, q-14 and q-17. The means rose because the set changed, not because retrieval did.
- **The B-or-C measurement, run once:**

| | Recall@5, all 33 | Recall@5, 10 exact-term | MRR@5, all 33 |
|---|---|---|---|
| Today, 0.6 / 0.4 | 0.909 | 1.000 | 0.862 |
| B, 0.8 / 0.2 | 0.939 | 1.000 | 0.868 |
| C, `vector_only` | 0.939 | 1.000 | 0.876 |

- **Both parts are ties, so B stays only through the tie rule.** The exact-term questions turned out too easy: on 48 pages the vector search
  alone ranks every one of their pages first. So the gate gives **no evidence that keyword search helps**. It ranks C slightly
  higher (q-14, q-15, q-16). The argument for B remains golden MRR@5 (0.935 against 0.892).

## Checkpoint 2 — results (2026-12-31)

**Owner's decision: B (0.8 / 0.2).** The frozen reading of the tie rule stands. Kept honestly as cheap insurance for exact tokens:
- the exact-term gate questions hit the ceiling (1.000 for all three), so **keyword search's benefit is still unmeasured**;
- its only measured ranking edge over `vector_only` is golden MRR@5 (0.935 against 0.892), on a set that isn't clean for this choice.
- **Follow-up:** harder exact-term gate questions (pages that differ in one term, where vector search misses). If keywords still show no
  benefit, revisit C.

| Fusion | retrieval_v1 Hit@5 / MRR@5 / Recall@5 | Gate Recall@5 / MRR@5 (33 questions) |
|---|---|---|
| 0.6 / 0.4 | 0.927 / 0.796 / 0.921 | 0.909 / 0.862 |
| **0.8 / 0.2** | **0.927 / 0.832 / 0.921** | **0.939 / 0.868** (new baseline; the three known breaks still fail) |

Confidence AUC on retrieval_v1 is 0.956. The gate finds q-14 again; q-13 and q-17 still miss.

**Web pages: A is adopted, it passes the rule.** 26 live searches (25 for the 16 questions, because four of them split, and one trial;
the plan had counted 16). **Only 2 of the 26 returned a page on the domain allowlist**, so on real results the rule rests on two on-topic
questions. For the 14 others I added the introduction of one Wikipedia article each, chosen before any score was seen: a simulation of
a search that finds a good page.

| | A: own cosine, capped | B: flat 0.5 |
|---|---|---|
| Labelled pages lost, 10 on-topic questions | 0 | 0 |
| Web places of 50, on-topic | 8 | 11 |
| g-008 (real): spaCy question, Tavily returned the *Morgan Library & Museum* | 0 of its 3 chunks served | all 3 served |
| Off-topic questions that got a web page (simulated) | 6 of 6 | 3 of 6 (none for n-01, n-03, n-04) |

- The cap is a share, two of every five places, so a concept map with 15 places can hold six web chunks.
- If the question's embedding failed there is no cosine, and web pages come after the documents.
- A reranked turn isn't capped: the model compares the pages itself (it is off).
- Side effect: small talk like "hello how are you" is answered from a web page (loose) if the search finds one. It didn't in the live run.

**Found, not fixed today:**
- **Web search rarely contributes.** The search asks for 2 or 3 pages of the whole web and filters them afterwards. Tavily can restrict a search
  to given domains (`include_domains`), which would fill those places from the allowlist.
- **The app's scraper probably gets nothing from Wikipedia:** it sends the default `python-requests` client name, which Wikipedia's API
  refused with a 403 today. I didn't test the scraper itself.

## Checkpoint 3 — results (2026-12-31)

**Built:** the parts of a question are searched in up to 3 threads, with results in the question's order. Topic tagging runs in its own
thread beside the answer, with a 10 s limit. A tag that is ready goes into the turn's last transaction; a late one is written after
`[DONE]`.

**Round trips (tested exactly):** a normal turn 11. A late-tag turn 13: 10 before `[DONE]`, 3 after.

**Wait before the first frame,** four two-part questions, seconds, on the development machine (`eval/turn_timing.py`; reports in
`eval/results/2026-12-31-turn-timing-web-{on,off}.md`):

| Mean of 4 | Before: tag + retrieval | After | Retrieval alone, before → after |
|---|---|---|---|
| Web search on | 8.34 (2.44 + 5.89) | **3.72** | 5.89 → 3.72 |
| Web search off | 3.18 (2.20 + 0.98) | **0.52** | 0.98 → 0.52 |

- **Order matters with web on.** On all four questions the order that ran first had the slower retrieval, probably because Tavily answers
  a repeated query faster. The orders alternated, so the mean is balanced, but single rows aren't a fair comparison: g-052 got slower
  (4.25 → 4.91), with the new version running first.
- **These are rough numbers:** four questions, one run each way. They show the size of the gain, not its exact value. Production's times
  will differ.
- A question in one part gains only the tagging time.
- **Tavily:** 16 searches, as allowed; 42 today. The module refuses to start if a run needs more searches than `--max-searches`.

**The web cap** applies only when the documents score loose or better. Tested: a chat without documents and a web-only concept map aren't
capped.

**Known effect:** a late tag makes that turn's trace longer in Langfuse, although the user didn't wait.

**One failure, not reproduced:** in the full suite, run in three parts beside the evals, one test lost its database connection:
`psycopg.OperationalError: consuming input failed: server closed the connection unexpectedly`. So a dropped connection, not "too many
connections". Postgres logged `unexpected EOF on client connection with an open transaction` at that moment and no FATAL; it didn't crash.
The test then passed 10 of 10 times and its whole part passed again (970 in all). The cause of the drop isn't known.

## Checkpoint 4 — results (2026-12-31)

**A strict total deadline for the reranker** (still off). The call runs in its own thread and the turn stops waiting 2.5 s after `rank`
started, prompt building included. Before, the HTTP client limited each phase separately, and 8 of Day 28's 101 turns waited longer. An
abandoned call ends by itself and still counts against the quota. The evals apply the same limit, and keep the call's real time on disk.
**No re-measure** (owner): only when something real changes, such as a paid tier, a faster model or another provider.

**Can parallel searches fail a turn when the pool is busy?** Not by themselves. Tested on the real pool:
- With one free connection, a three-part turn finishes. A turn holds no connection while it waits for another, so it can't block itself.
- With none free, the searches wait and finish once connections come back. SQLAlchemy waits up to 30 s, then raises an error.
- Both tests use a pool of 5 (no overflow), because the local role allows only 10 connections and the running dev backend uses some.
- **The limit that does raise an error at once is the role's**, see Risks.

**Checks:** 974 tests passed, in parts; ruff clean. In the first run of three parts, 4 migration tests failed with `too many connections for
role "rag_app"`: the parts share that role's 10 connections. That third passed when rerun with less beside it. With the code broken on
purpose (waiting for the abandoned call; holding a second connection), the matching tests failed.

## Outcome (2027-01-01)

To be said plainly:
- **The latency numbers are rough:** one run each way on four questions, on the development machine. The mean wait fell from 8.3 to 3.7 s
  with web search and from 3.2 to 0.5 s without, but g-052 got slower with web search (4.3 → 4.9 s).
- **The web scoring evidence is mostly simulated:** only 2 of 26 live searches returned an allowed page. To confirm on the next web-on
  check on staging or production (Day 32 in the timeline).
- **Keyword search's benefit is still unmeasured:** the exact-term gate questions hit the ceiling (1.000 for all three fusions). Its only
  measured ranking edge is golden MRR@5 (0.935 against 0.892), on a set that isn't clean for this choice.
- **q-14 is only half won back.** Its page is served again, and the page holds the answer, but the chat still refuses (strict at 85, asked
  live). So it is now a plain B16 case, like gs-06: page in the context, refusal anyway. **q-13 and q-17** still miss their page in the
  gate: also B16 cases.

### Golden set, one judge pass (screening, not a comparison)

| | Day 28 | Day 29 |
|---|---|---|
| Hit@5 / MRR@5 / Recall@5 | 0.968 / 0.935 / 0.872 | 0.968 / 0.935 / 0.904 |
| Strict faithfulness / contradicted / full relevance | 0.980 / 0.000 / 0.969 | 1.000 / 0.000 / 0.969 |
| Coverage / refusals | 0.836 / 1 | 0.853 / 0 |

The absolute gate passes. gs-13, refused on Day 28, now gets a partial answer. gs-10's coverage fell 0.67 → 0.33. 88 requests of the eval
key. Report: `eval/results/2027-01-01-golden-baseline-fusion-80-20.md`.

### Live check (local stack, eval key, web search off)

A throwaway account with the 48 gate pages, three turns. Frames in order on all three, no warning or error in the log, account deleted.
- **First frame after 0.55–0.60 s** in the server's log. (My test client added 2 s of its own, resolving `localhost` on Windows.)
- **The late tag happened for real:** on the third turn tagging took 3.7 s, longer than the answer. It was saved after the answer. Before
  today that turn would have started 3.7 s later.
- **The two-part question** was answered in both parts, each with the right page.
- **The follow-up** "Explain the second one more simply" was answered about breathing instead of TLS, because the search sees only those
  words. Known gap: C2, Day 30. A good test case for it.
- **Not checked:** web search in the chat, and staging.

### Files

- **App:** `retrieval/{retrieval_service,context_assembly}.py`, `services/chat_pipeline.py`, `generation/{topic_classifier,passage_reranker}.py`
- **Evals:** `eval/gate/{questions.jsonl,vectors.npz,baseline.json}`, `eval/retrieval/{configs,runner,embedding_cache,reranking}.py`, new
  `eval/turn_timing.py` (allowed in `scripts/eval.ps1`), four reports in `eval/results/`
- **Tests:** new `test_parallel_retrieval.py`; eight files extended
- **Docs:** `CHANGELOG.md`, `CLAUDE.md`, `docs/{improvements,improvement-tracker,timeline}.md`,
  `docs/runbooks/deploy.md`, `docs/architecture/layout.md`, posts 5 and 9, the learning notes (local)

### Checks

- Backend suite, run once on its own: 974 passed in 3 min 44 s, none failed or skipped. Ruff clean. The gate passes (Recall@5 0.939, MRR@5 0.868).
- No frontend file changed, so its tests and build weren't run.

### Timeline bullets changed

- **RRF:** not adopted, 0.8 / 0.2 instead. **`asyncio.gather`:** threads instead. **R1's re-measure:** dropped until something real changes.

### For later days

- **Day 30:** B17 (`include_domains`), B18 (test the scraper first), and the follow-up above for C2.
- **Day 32:** confirm the web scoring on real results.
- **No day yet:** harder exact-term gate questions; the connection limits if traffic grows (`docs/improvements.md`, CO6).

## UI integration

| Deliverable | UI |
|---|---|
| Fusion weights, web score | Backend-only: same frames and fields. Some answers show other sources. |
| Parallel sub-queries | Backend-only: the same loading state, for a shorter time. |
| Topic tagging | No new control. The sidebar label appears after the answer, as today; if tagging was slow, at the list's next refresh. |
| Gate, reranker deadline (off) | Backend-only: CI and tooling. |

## Verification

- **Retrieval:** `retrieval_v1`, golden and gate before / after, with wins and losses per question. The committed evals must reproduce
  the 0.8 / 0.2 row above.
- **q-14:** its page is served. Strict grounding with the page cut: none on the real sets; the gate keeps q-13 and q-17 (their pages are
  6th in the vector list), which I record as test cases for B16.
- **Web:** 16 questions (g-001 to g-010 and the six off-topic ones), each searched once and stored.
- **Latency:** four two-part questions with live web search, one after another and in parallel, in alternating order; the time to the first
  frame of a first turn, before and after the tagging change. From this machine, not Render.
- **Tests:** results in question order when the first part is slowest; one failing part fails the turn as today; every span in the
  same trace; at most 3 at once; round trips still 11; `[DONE]` arrives on time
  while tagging hangs; a late tag is still saved.
- **Suite, ruff, gate.** To finish sooner, the suite runs as two halves at the same time, each on its own `*_test` database (the suite wipes
  its database, so two runs can't share one). Every test still runs.

## Risks & open questions

- **Tavily credits: approved** (owner, 2026-12-31): about 70 credits, at most the 35 live searches planned here for the web comparison and the
  timing. 906 of 1,000 were left in this cycle.
- **Gemini, eval key:** about 160 of 500 requests today, for the golden pass.
- **The gain is small in places.** 0.8 / 0.2 moves `retrieval_v1` MRR@5 by 0.036 (6 better, 0 worse, sign test p = 0.03), and golden Recall@5 by
  three questions (p = 0.25).
- **Keyword-heavy material** (code, formulas) could lose from less keyword weight. Six gate questions are a warning light, not proof.
- **Concept maps and quizzes** change too. Recall at their depths doesn't fall on any set (quiz 0.945 → 0.964 and 0.917 → 0.932, maps equal).
- **Parallel web searches** hit Tavily and Gemini in bursts of up to 3. A 429 on an embedding means keyword-only search for that part, as today.
- **Database connections.** One instance opens at most 10 (pool 5 + 5) and a turn now uses up to 3 at once, so the pool fills sooner. Past it
  a request waits up to 30 s. Two outer limits exist:
  - *The role's limit* (read from the catalog today): production 20, staging 10, local 10. Above it Postgres refuses at once with "too many
    connections for role". Production's 20 covers two full instances during a deploy, with nothing to spare. Staging's 10 is one full
    instance, so a busy staging could fail a request during a deploy.
  - *Supabase's session pooler:* 15 database connections per role and database by default on the free plan, below production's 20. Its FAQ
    says session mode queues clients for up to a minute. I didn't check this project's own setting, or what happens at the limit.
  - Neither matters at today's traffic. If it grows, raise the pooler's size or lower the pool before adding more parallel work.
- **A slow tagging call keeps its thread** until its 10 s timeout, after the answer is done.
- **The confidence score doesn't move:** it uses raw scores, not the fusion. No re-fit needed.
