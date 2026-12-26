# Day 27 — CI eval gate and semantic-cache threshold tuning (CO5, part 1)
Date: 2026-12-26 · Phase 9 — Evaluation at scale · Items: E3 (second half), CO5 (part 1)
Branch: feature/day27-eval-gate

## Scope

1. **CI eval gate.** About 12 questions, retrieval metrics only, no judge, no API key. A PR fails if Recall@5
   drops more than a set tolerance below a committed baseline.
   - *Changed from the timeline:* it can't use the existing corpus. **The repo is public and the corpus files are
     private** (gitignored since Day 11), so CI has neither the files nor their vectors (Decision 1).
   - *Changed from the timeline:* "on PRs touching retrieval/ or generation/" becomes every PR (Decision 2).
2. **One definition of the served `top_k`.** Not in the timeline, but its Verify bullet doesn't hold without it:
   production's value lives in three places and the eval has its own copy (see Current behavior).
3. **Weekly full golden run** on a schedule, with its Gemini budget (Decision 3).
4. **Cache threshold.** Labelled same-intent / different-intent pairs → precision and recall per threshold; pick
   one; decide whether answer caching stays (Decisions 4 and 5).
5. **Verify:** a PR that halves `top_k` is blocked.

Not today: the cache redesign (Postgres table, TTLs, rewritten queries, one embedding per turn: Day 32), CO1,
B16, C2, the confidence re-fit (Day 28).

## Current behavior

- **CI has no eval.** `.github/workflows/ci.yml` runs ruff, Alembic, pytest, the frontend and the Docker builds.
  The required checks on `develop` are exactly `backend`, `frontend`, `docker`.
  `test_retrieval_eval.py::test_end_to_end_run_is_deterministic` runs the harness on fake vectors: it proves the
  plumbing, not retrieval quality.
- **The retrieval eval needs private inputs.** `eval/retrieval/corpus.py` (`index_corpus`) reads
  `eval/corpus/*.pdf|pptx`, and `eval/retrieval/embedding_cache.py` reads `eval/.cache/embeddings.sqlite` (606
  vectors, 7.5 MB). Both are gitignored. A cache miss calls Gemini.
- **The key guard can't pass in CI.** `eval/retrieval/key_guard.py` (`assert_eval_key`) compares the key with
  `.env`'s and refuses when there is no `.env`.
- **`top_k` = 5 is defined four times:** `ChatWindow.js:174` (sent on every request), `api/routes/chat.py:19` (the
  default, always overridden by the frontend), `retrieval/context_assembly.py:17` (`RERANK_TOP_K`), and
  `eval/retrieval/configs.py:6` (`SERVED_TOP_K`, the eval's own copy). The eval would see a change to
  `RERANK_TOP_K`, but **not** one to the route or the frontend.
- **`SERVED_TOP_K` is also the metric cutoff** (`eval/retrieval/runner.py`, `evaluate_question`). If it followed
  production to 10, "Recall@5" would silently become Recall@10.
- **The golden runner** (`python -m eval.golden run`) exits non-zero only when a run is incomplete. A failed
  absolute gate still exits 0. Its log lines hold ids and scores only; its JSON holds answers and evidence quotes.
- **The semantic cache.** `SemanticCache.lookup` (`services/caches/semantic_cache.py:87`) returns the best entry
  with cosine ≥ `threshold = 0.92`, a default that was never measured. Entries match on user, `doc_version`, mode
  and scope. `ChatPipeline` calls it for every turn, follow-ups included, and stores every answer, follow-ups
  included. `eval/cache_tuner.py` replays identical queries (similarity 1.0), so it can't detect a false hit.

## Why it matters

- **No gate:** B8 (vector scores ranked backwards) reached production unnoticed until Day 11's eval found it. Days 28–31
  change the reranker, fusion, decomposition and chunking, and today nothing stops a regression from merging.
- **`top_k` copies:** someone sets the chat's `top_k` to 2 to save tokens. Every eval still reports Hit@5 0.909,
  because the eval asks for 5.
- **What halving costs.** Cutting the stored top 5 of the latest baseline
  (`2026-12-24-baseline-after-confidence`, 55 answerable questions, no API calls):

  | Results kept | 5 | 4 | 3 | 2 | 1 |
  |---|---|---|---|---|---|
  | Recall | 0.897 | 0.891 | 0.830 | **0.788** | 0.661 |
  | Questions losing a page | 0 | 1 | 5 | **8** | 16 |

  Only 8 of 55 questions notice a cut to 2, so ten questions picked at random might catch it once or not at all.
  The gate's questions have to be chosen to be sensitive. (This is an approximation: a real `top_k` = 2 also
  shrinks the candidate lists before fusion.)
- **Cache false hits.** Similarities from vectors already cached (0 API calls):

  | Pair | Same answer? | Cosine |
  |---|---|---|
  | "spark better than hadoop for twitter streaming? why" / "What makes Apache Spark perform better than Hadoop…" | yes | 0.924 |
  | "What is the **initial** operation…inside an LSTM cell?" / "What are the **three main** operations…by an LSTM cell?" | **no** | **0.872** |
  | five of the other six same-page pairs in retrieval_v1 | mostly | 0.713–0.843 |
  | "speedup and efficiency if 5 processors take 15s…" / its generated twin | yes | 0.848 |

  A different-intent pair scores above six of the seven paired questions, and at 0.92 only one of the seven would
  hit. The classes overlap, so no threshold may be both safe and useful. Seven pairs written for another purpose
  are a hint, not a result: that is what the labelled set is for.
- **Follow-ups break it at any threshold.** "Give me an example" after an LSTM answer is stored. The same words
  after a Bitcoin answer, in another chat outside projects, score 1.000 and replay the LSTM example.

## The concept

**Regression gates vs evaluations.** An evaluation asks "how good is it?" and wants a large, realistic set. A gate
asks "did this change break it?" and wants to be fast, deterministic, cheap and *sensitive*. A gate people don't
trust gets bypassed, so production systems layer them: a small deterministic check on every PR, a larger judged run
on a schedule, and online signals (thumbs, traces) after release. Today builds the first two; Days 23–25 built the
third.

**Determinism.** The gate has no model call. Text vectors are recorded once and replayed (the "record / replay" or
"cassette" pattern used for HTTP tests), so the only thing that varies between two runs is the code. The tolerance
is then not a noise allowance but a statement of how much loss a PR may trade away without discussion. The
pitfall is that a recording can hide what it replaces: a changed embedding model wouldn't be noticed. So a text
with no recorded vector must *fail* with instructions, never fall back.

**Baselines as code.** The expected numbers are a committed file. A PR that legitimately changes retrieval updates
the baseline in the same diff, so the reviewer sees "Recall@5 0.93 → 0.90" as a line to approve. The alternative,
comparing with the target branch at run time, costs two runs and hides slow drift.

**Saturated sets.** If every question scores 1.0 with room to spare, the set can't detect a small loss. Sensitivity
comes from questions needing several pages, from distractor pages on neighbouring topics, and from answers that
naturally rank 3rd–5th. The gate is itself tested by breaking the code on purpose (a small mutation test).

**Secrets and public CI.** On a public repo everything a job prints, uploads or summarises is public. Fork PRs get no
secrets, and GitHub Actions caches written on the default branch can be restored by PR runs, so a cache is no place
for private data either. Text embeddings can be partly inverted back to text, so vectors of private documents
count as private too. Hence: public, purpose-written data for the PR gate; private data only in a scheduled job that
no PR can trigger, behind a branch-restricted environment, printing aggregates only.

**Semantic cache as a classifier.** "Is this question the same as a stored one?" is a binary decision with a
similarity score, so a threshold trades precision (of the hits served, how many were right) against recall (of the
repeats, how many were caught). The costs are lopsided: a miss costs seconds, a false hit is a confident wrong answer.
So choose the lowest threshold that keeps precision near 1 on *hard* negatives (one word changed: overfitting /
underfitting), then ask whether the recall left over is worth the feature. Embeddings measure topical closeness, not
equivalence, which is why negation, swapped entities and quantities fool them. And a question whose meaning lives in
the conversation can't be cached by its text at all.

**Small samples.** Zero false hits in 40 different-intent pairs doesn't mean a zero rate: the 95% upper bound is
about 3 / 40 ≈ 7% (the "rule of three"). The report states that bound.

## Decisions

### 1. What the PR gate runs on
- **A — A public mini-corpus written for the gate:** about 24 short pages on course-like topics, written by Claude
  (no course material, no personal data), committed as text, turned into PDFs at run time and indexed through the
  real parser, chunker and Postgres search, with vectors recorded once from the eval key and committed (about 70
  vectors, ~0.4 MB). It needs no secret and works on any PR, but it measures a synthetic corpus, so its numbers say
  "changed", not "how good".
- **B — The real corpus, fetched from private storage in CI:** realistic, and comparable with the E4 numbers. But
  PR code would run with access to private files (a PR can print them into a public log), and fork or Dependabot
  PRs would fail or skip.
- **Recommendation:** A. The real corpus stays in the weekly run and in the owner's local evals.

### 2. Where the gate runs
- **A — A step inside the required `backend` job, on every PR:** it blocks merges immediately, with no
  branch-protection change, and reuses the job's Postgres and installed packages. I expect it to add well under a
  minute (measured in Checkpoint 2), also on PRs that can't affect retrieval.
- **B — Its own workflow with a path filter, made a required check:** it runs only when needed. But a required
  check that is skipped by a path filter stays "pending" forever, and the filter must also list `ingestion/`,
  `db/repositories/chunks.py`, the migrations and `requirements.txt`, or it misses real regressions.
- **Recommendation:** A. **Tolerance:** fail when Recall@5 is more than **0.05** below the baseline. MRR@5 is
  printed but doesn't block.

### 3. The weekly golden run
The golden set needs the private corpus, the eval key and a judge. Budget per run at 1 judge pass: 40 answers + 120
judge calls = **160 of the eval key's 500 requests a day**, plus retries (19 on Day 26's vector_only run). At 14
requests a minute that is at least 12 minutes. Three passes would be 400 plus retries: too close to the limit.
- **A — A scheduled GitHub workflow, corpus in a private GitHub repo:** you create a private repo with the six files
  and `embeddings.sqlite`; the job reads it with a read-only deploy key, runs `--langfuse` (~1,000 units of the
  50K a month), and publishes only the aggregate table. Needs four secrets from you (the deploy key, the eval Gemini
  key, rag-dev's two Langfuse keys) in a GitHub environment `eval` limited to `develop` and `master`.
- **B — No workflow; a documented weekly command you run locally:** no private data or keys leave your machine.
  But it depends on memory, so it isn't really scheduled.
- **Recommendation:** A, at 1 pass, Sundays 06:00 UTC: it uses what is left of the quota day before the 08:00 UTC
  reset. It is marked "screening"; a red run means "repeat locally with 3 passes", not "revert".
- **Limit either way:** GitHub runs schedules only from the default branch, so the workflow starts working when
  v0.5.0 (Day 32) reaches `master`, like the keep-alive did. It checks out `develop`.

### 4. How the threshold is chosen
- **A — Precision first:** the lowest threshold with no false hit on the different-intent pairs; recall is whatever
  is left, reported with its bound.
- **B — Best F1:** balances both and gives a higher hit rate, but accepts some wrong answers.
- **Recommendation:** A, because a wrong cached answer looks exactly like a right one to a student.

### 5. Is answer caching worth keeping?
Final answer after the measurement, but the options affect today's plan:
- **A — Keep it for first questions only:** apply the measured threshold, and skip both lookup and store on any turn
  that has history. This fixes the "give me an example" replay today in a few lines; Day 32 brings follow-ups back
  through rewritten queries (C2).
- **B — Turn answer caching off until Day 32:** the safest, and simpler. But exact repeats lose their speed-up (1.6 s
  instead of 3.9 s, Day 20).
- **C — Only change the number:** smallest diff, and the follow-up replay stays in production.
- **Recommendation:** A, with a rule fixed now: if the precision-first threshold catches **fewer than 20%** of the
  same-intent pairs, the cache is really an exact-match cache. I would then report that and ask you to choose
  between A and B before changing code.

### Approved (owner, 2026-12-26)
All five recommendations (1A, 2A, 3A, 4A, 5A with the 20% stop rule), with these changes. Where the Plan below
differs, these win:
1. **`top_k`:** the query parameter is removed from `/chat/stream`, not just its default. The backend uses
   `CHAT_TOP_K` only. FastAPI ignores unknown parameters, so an old frontend sending `top_k=5` keeps working; a test
   sends `top_k=2` and still gets `CHAT_TOP_K` results.
2. **Cache pairs** are embedded exactly as `SemanticCache` does: `EmbeddingService.embed_texts` on the raw question,
   same model and dimension. The report states that path.
3. **Threshold** = the highest different-intent similarity + 0.01, not the bare boundary. Recall is reported at that
   value with the rule-of-three bound. The LSTM pair (0.872) is in the different-intent set.
4. **Weekly run:** workflow, `--fail-on-gate`, key-guard change and runbook section are built today, YAML-checked and
   tested locally. The private corpus repo, the deploy key and the four secrets move to the owner's Day 32 (v0.5.0)
   list, with the decision about putting the course files on GitHub.
5. **Label review:** a sheet with Claude's label and a one-line reason per pair, hard or borderline ones first. The
   owner marks only disagreements.
6. **Gate:** Recall@5 above the baseline prints a "baseline stale, update it" warning, not a failure.

## Plan

New dependencies: **none**. PDFs come from the small builder already in `scripts/smoke.py` (`build_pdf`). Each gate
page is its own one-page PDF, so the builder needs no change.

**Checkpoint 1 — One `top_k`, and drafts of both datasets (~9 files)**
- `app/retrieval/context_assembly.py`: `CHAT_TOP_K = 5` beside `RERANK_TOP_K`
- `app/api/routes/chat.py`: the default becomes `CHAT_TOP_K`
- `frontend/src/components/ChatWindow.js`: stop sending `top_k`, so the backend's value is the real one;
  `ChatWindow.test.js` asserts it
- `eval/retrieval/configs.py`, `eval/retrieval/runner.py`: `SERVED_TOP_K` = production's constant; a fixed
  `METRIC_K = 5` for the metric cutoff. (`eval/golden/runner.py` uses `SERVED_TOP_K` as a cutoff too: same change)
- `eval/gate/corpus.jsonl` (the pages) and `eval/gate/questions.jsonl` (12 questions, at least 5 needing 2–3 pages)
- `eval/datasets/cache_pairs_v1.jsonl`: ~80 pairs: 30 same-intent (student rewordings), 40 different-intent (at
  least 20 one-word-apart), 10 context-dependent follow-ups, reported separately
- **Stop:** you review the pair labels. "Same" means "the stored answer would fully answer the new question".

**Checkpoint 2 — The gate (~8 files)**
- `eval/gate/__init__.py`, `eval/gate/__main__.py`: `python -m eval.gate` (check), `record` (embeds missing texts with
  the eval key), `baseline` (rewrites the baseline file)
- a replay-only embedder: a missing vector fails and names the command to run
- `eval/cache_threshold.py`: the pairs' similarities, precision / recall per threshold, a Markdown report
- **Owner step, one command block with the eval key:** record the gate's vectors and embed the pairs (about 70 +
  150 texts of the 1,000 a day)
- `eval/gate/vectors.npz`, `eval/gate/baseline.json`
- `.github/workflows/ci.yml`: create `rag_eval` on the job's Postgres, run the gate, write its table to the step summary
- `tests/test_eval_gate.py`

**Checkpoint 3 — Cache threshold (~6 files)**
- the committed report in `eval/results/` + Decision 5's final answer from you
- `services/caches/semantic_cache.py`: a named threshold constant citing that run
- `services/chat_pipeline.py`: skip lookup and store on turns with history (if 5A)
- `tests/test_semantic_cache.py`, `tests/test_api_smoke.py`; existing tests that rely on a repeat inside one chat are
  updated on purpose
- delete `eval/cache_tuner.py`, replaced by `cache_threshold.py` (CLAUDE.md mentions it: listed for your
  close-out edit)

**Checkpoint 4 — Weekly run (~5 files)**
- `.github/workflows/weekly-golden.yml` (schedule + manual; no artifact upload)
- `eval/golden/__main__.py`: `--fail-on-gate`, so a failed absolute gate turns the run red
- `eval/retrieval/key_guard.py`: accept the key when the job says it comes from the `eval` environment **and** no
  `.env` exists; tests
- `docs/runbooks/deploy.md`: an "Evals in CI" section (updating the baseline, a red weekly run, secrets, budget)

**Checkpoint 5 — Close-out**
- `## Outcome`, `CHANGELOG.md` `[Unreleased]` (the cache change), post 5 and 9 material logs, learning notes

## UI integration

| Deliverable | UI |
|---|---|
| `top_k` owned by the backend | `ChatWindow.js` stops sending the parameter. No visible change: the value stays 5. |
| Cache skips follow-ups, new threshold | Backend-only: same SSE frames and metadata, no "cached" marker exists today. A follow-up that used to replay another chat's answer is now generated. Loading and error states unchanged. |
| Gate, weekly run, threshold report | Backend-only: CI and eval tooling, not in the image. |

No browser check is needed today, so the Playwright question (planned `webapp-testing` skill) waits for the first
day that has one.

## Verification

- **The gate blocks what it should.** Locally, each change made temporarily and reverted: `CHAT_TOP_K` 5 → 2,
  `RERANK_TOP_K` 5 → 2, and vector scores reversed (the B8 bug). I report Recall@5 for each. The first two must
  fail. If the B8 replay passes, I say so and propose gating MRR@5 too.
- **On GitHub (your git step):** a throwaway PR into `develop` with `CHAT_TOP_K = 2` → `backend` red, merge blocked →
  close it and delete the branch.
- **The gate is stable:** two runs give identical numbers; it makes no network call; Windows and CI agree.
- **Nothing else moved:** `python -m eval.retrieval --config baseline` before and after Checkpoint 1: Hit@5 0.909 and
  MRR@5 0.808, 0 API calls (needs your eval key in the shell for the guard; bundled into the Checkpoint 2 step).
- **Cache:** the precision / recall table from 0.80 to 0.99, the context-dependent pairs shown separately. Tests: a
  follow-up with the same words in another chat isn't replayed; a repeated first question still is.
- **Weekly workflow:** it can't be started from GitHub until it is on `master`. Today: a YAML check, the same command
  run locally, and the key-guard tests. The first real run is after v0.5.0, on your list.
- Full backend suite, `ruff check .`, frontend tests and build.

## Risks & open questions

- **The gate can't see model-based steps.** Day 28's reranker and Day 30's rewriting call Gemini, and with no key the
  gate would measure their *fallback*. Those days must either record the model's replies as well or accept that the
  gate covers only the deterministic part. The weekly run and local evals cover the rest.
- **Re-recording:** Day 31's token-based chunking changes every chunk's text, so the gate will fail until the vectors
  are re-recorded and the baseline updated. That is intended, but it needs the eval key.
- **Synthetic pages may be too easy.** If the first recording gives Recall@5 = 1.0 and halving costs less than 0.10, I
  add distractors before freezing the baseline.
- **Private data:** the weekly job's log, summary and Langfuse trace must not carry course text into the public log.
  The runner logs ids and scores only (checked), and tracebacks are the remaining path. A private corpus repo also
  means the course files live on GitHub: fine for you?
- **The pairs are written by Claude,** so they may be cleaner than real repeats. Your label review helps; the real
  signal is the hit rate in Langfuse (`semantic_cache.lookup` spans), which has little traffic yet.
- **CLAUDE.md's Current Status** still says PR #43 isn't merged (it is: `a592571`). Not edited; tell me if you want it
  updated.

## Outcome

Done 2026-12-26 on `feature/day27-eval-gate`, PR #44 into `develop`, commits `3a813cf`, `6b81812`, `d0a882e` plus this
close-out. E3's second half is built: the gate runs on every PR, and the weekly run waits for `master` (v0.5.0).
CO5 part 1 is measured, and its answer replaced the plan.

### What changed against the plan
- **MRR@5 blocks too** (tolerance 0.10). Fusing the vector scores backwards (B8) left Recall@5 unchanged, on the first
  question set and on a harder one. `python -m eval.gate baseline` now refuses to write a baseline unless all three
  known breaks fail.
- **The corpus grew before the baseline was frozen:** 24 → 48 pages, 12 → 17 questions. The first version scored 1.000 /
  1.000. q-13 and q-17 miss today and stay in as headroom.
- **"Same intent" became symmetric** (owner): `same` only if each question's stored answer would fully answer the other,
  because the cache compares by similarity and can't see direction. s-02, s-04 and s-29 were relabelled. Final set:
  27 same / 43 different / 10 context.
- **Decision 5, final (owner): neither 5A nor 5B, but an exact-match cache on first questions.** The 20% stop rule
  triggered: the safe threshold (0.9893) caught 0 of 27. The key is the normalized question; no embedding call; lookup
  and store are skipped once a chat has history. Semantic matching stays off until Day 32.
- **The weekly job publishes filtered output only** (not in the plan): this repo's logs are public, and a database error
  can quote course text.

### Files
- **1:** `app/retrieval/context_assembly.py` (`CHAT_TOP_K`), `app/api/routes/chat.py` and `app/services/chat_pipeline.py` (no
  `top_k` parameter), `frontend/src/components/ChatWindow.js` + test, `eval/retrieval/{configs,runner}.py`,
  `eval/golden/runner.py`, `eval/confidence_fit.py` (`METRIC_K`), `tests/test_api_smoke.py`, `tests/test_chat_tracing.py`.
- **2:** `eval/gate/` (`runner.py`, `__main__.py`, `corpus.jsonl`, `questions.jsonl`, `vectors.npz`, `baseline.json`),
  `eval/retrieval/corpus.py` (`user_email`), `eval/retrieval/embedding_cache.py` (`embedding_key`),
  `.github/workflows/ci.yml` (step "Retrieval gate"), `tests/test_eval_gate.py`.
- **3:** `eval/cache_threshold.py`, `eval/datasets/cache_pairs_v1.jsonl`, `eval/results/2026-12-26-cache-threshold.md`,
  `app/services/caches/semantic_cache.py`, `app/services/chat_pipeline.py`, `app/services/container.py`, `CHANGELOG.md`,
  `docs/architecture/layout.md`; `eval/cache_tuner.py` deleted; tests `test_semantic_cache.py`, `test_api_smoke.py`,
  `test_project_retrieval.py`, `test_event_loop.py`, `test_chat_tracing.py`, `test_app_factory.py`.
- **4:** `.github/workflows/weekly-golden.yml`, `.github/scripts/weekly-golden.sh`, `eval/golden/__main__.py`
  (`--fail-on-gate`), `eval/retrieval/key_guard.py`, `docs/runbooks/deploy.md` ("Evals in CI"), `tests/test_golden_runner.py`,
  `tests/test_retrieval_eval.py`.
- **5:** this Outcome, post 5 and 9 material logs, learning notes (local).

### Numbers

| Gate | Recall@5 | MRR@5 | Result |
|---|---|---|---|
| Correct code = baseline | 0.882 | 0.744 | pass |
| Blocks below | 0.832 | 0.644 | |
| `CHAT_TOP_K` = 2 | 0.608 | 0.706 | fail |
| `RERANK_TOP_K` = 2 | 0.608 | 0.706 | fail |
| Vector scores reversed (B8) | 0.882 | 0.283 | fail |

| Cache on the 80 labelled pairs | Same caught (27) | Different served (43) | Follow-ups served (10) |
|---|---|---|---|
| Before: cosine ≥ 0.92 | 5 | 5 | 7 |
| Precision-first threshold 0.9893 | 0 | 0 | 0 |
| Now: exact normalized text, first questions only | 1 | 0 | 0 (5 match word for word; the history check blocks them) |

Zero false hits in 43 pairs bounds the true rate at about 7% (rule of three), for pairs like these.

### Checks
- Backend suite 855 → 886 passed; ruff clean. Frontend 159 tests and the build (Checkpoint 1; no frontend change since).
- Gate: two local runs identical, 0 network attempts, about 21 s each. In CI the same numbers and **2 s** added to the
  `backend` job.
- Retrieval eval after Checkpoint 1 (owner): Hit@5 0.909, MRR@5 0.808, 0 API calls: unchanged.
- Weekly job rehearsed locally without `.env`, with the network blocked and answers from the cache: 40 of 40 items, gate
  passes (strict faithfulness 0.987). Its filter published none of the fake private text. The course files give 419
  chunks on Linux / Python 3.11, all in the embedding cache.
- CI green on all three pushed commits.
- **Not checked yet:** the gate blocking a merge on GitHub (owner step 1 below), and the weekly job on GitHub.

### UI integration

| Backend change | Frontend | What the user sees |
|---|---|---|
| `top_k` removed from `/chat/stream` | `ChatWindow.js` no longer sends it | nothing: the value stays 5 |
| Cache matches exactly, first questions only | none: same SSE frames, and there has never been a "cached" marker | a follow-up is always answered fresh; a reworded repeat takes a normal turn instead of a replay |
| Gate, threshold report, weekly run | backend-only: CI and eval tooling, not in the image | – |

### Timeline bullets changed
- "On PRs touching retrieval/ or generation/" → every PR (Decision 2A). "~10 questions" → 17.
- "Pick a threshold" → none is usable, so semantic matching is off until Day 32.

### For later days
- **Day 28 / 30:** the reranker and query rewriting call Gemini. The gate can't see them unless their replies are recorded.
- **Day 31:** token-based chunking changes every chunk's text: re-record the vectors (eval key), then the baseline.
- **Day 32 (CO5):** rewording is common in the pairs (26 of 27 same-intent pairs now miss), but raw-question cosine can't
  separate them. Run `python -m eval.cache_threshold` on whatever the redesign compares before turning semantic matching
  back on. d-16 (0.979) is the pair to beat.

### Owner steps
1. **Before merging #44:** the throwaway PR with `CHAT_TOP_K = 2`: `backend` must turn red and the merge must be blocked.
2. **Day 32, before the release PR merges:** the weekly run's setup (`docs/runbooks/deploy.md`, "Weekly run: owner setup"),
   starting with whether the course files may be stored on GitHub.
