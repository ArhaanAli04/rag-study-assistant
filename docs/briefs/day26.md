# Day 26 — Golden eval set as a Langfuse dataset (E3)
Date: 2026-12-19 · Phase 9 — Evaluation at scale · Items: E3, B2 (threshold validation, the open half)
Branch: feature/day26-e3-golden-set

Carried in (Day 24 findings for today): stale calibration labels (4 of 20), the judge's replica split
(g-020), the confidence heuristic (strict refusal on an opinion question; an off-topic question at loose).
First commit on the branch: `98e8d04` (Day 25 post-merge record).

## Scope

1. **Golden set, 30–50 items from the real course material** (the six eval-corpus files): question, expected
   answer points, expected document + page, answer mode, and multi-turn conversations.
2. **Langfuse dataset + runner**: upload the set as a Langfuse dataset; a runner executes the chat's own
   pipeline per item, links each run to its dataset item, and attaches the Day 12 judge scores and the Day 11
   retrieval metrics as scores.
3. **Confidence calibration (closes B2)**: measure confidence vs Recall@5 / Hit@5, then **replace** the
   heuristic (the timeline says replace, not re-tune) and re-derive the 70 / 30 grounding thresholds from
   data.
4. **Verify**: two runs on different configs can be compared side by side in Langfuse.
5. **Carried in, needed before the judge can be trusted for 1–2**: relabel the 20 calibration references
   blind (Claude) with owner adjudication (Day 24 decision), and have the runner report replica agreement
   instead of one judge pass (Day 24 g-020 finding).

Not today: the CI gate and cache threshold (Day 27), a real reranker (Day 28), history-aware retrieval
(C2). The golden set will *measure* the follow-up-question gap C2 fixes; it won't fix it.

## Current behavior

- **Question sets.** `backend/eval/datasets/retrieval_v1.jsonl` has 61 items (43 generated, 12 hard,
  6 negative), single-turn, labelled (document, page) + an evidence quote. There are no expected answer
  points, no modes and no conversations (`eval/retrieval/dataset.py:3-14`). The calibration set is 20 ids
  with three labels each (`eval/datasets/generation_calibration_v1.labels.jsonl`). It was labelled on
  2026-11-10, before Day 15's pgvector retrieval.
- **Runners.** `eval/retrieval/runner.py:141-185` runs a served pass (top 5), a deep pass (top 10) and
  `assemble_context` per question, then writes local JSON/MD. `eval/generation/runner.py:164-201` runs
  `prepare_answer` → `stream_answer` → citation check → faithfulness + relevance judge, one pass,
  `recent_messages=[]` (line 118), so no multi-turn. Both use `NoopTracer` (no Langfuse) and write files
  only.
- **Langfuse.** `core/tracing.py` is the only door to the SDK (`build_tracer`, line 770; the client has its
  own `TracerProvider`, line 792). Nothing creates datasets or experiments. langfuse 5.3.0 has
  `create_dataset`, `create_dataset_item`, `get_dataset` and `run_experiment`. There is **no
  dataset-run-item endpoint in its low-level API** (`langfuse.api` has `datasets`, `dataset_items`,
  `experiments`, but no `dataset_run_items`), and a run is linked to its item by OTel attributes that
  `_process_experiment_item` sets on an `experiment-item-run` span. So linking goes through
  `run_experiment`, or through hand-written HTTP.
- **Confidence.** `retrieval_service._fuse_and_score` (`retrieval/retrieval_service.py:466-532`) builds
  0–100 from **min-max-normalised** fused scores: best × 50 + count above 0.3 × 30 + top-3 spread × 20,
  then ×0.5 / ×0.6 and a cap of 30 from a keyword / example heuristic. `hybrid_retrieve` lifts it into
  40–75 when web chunks make the top 5 (lines 365-383). `context_assembly.py:77` takes the max over
  sub-queries. `confidence.grounding_level` (`retrieval/confidence.py:30`) maps it to strict ≥ 70 /
  loose ≥ 30 / none. The latest baseline (`eval/results/2026-12-13-baseline-after-co4.md`): **AUC 0.328**,
  strict band Hit@5 0.840 vs loose 0.967 (ordered backwards), negatives mean 41.0 / max 65.4, 4 of 6 loose.
- **Where confidence is used.** Grounding level (`answer_preparation`), web result count (3 below 60),
  `failed_queries` below 30 (`chat_pipeline.py:426`), the Day 24 failed_query score, and concept maps' stored
  confidence. The UI shows it only on maps: "N% confident" (`MapListView.js:147`, `ConceptMapViewer.js:352`,
  `utils/formatConfidence.js`). The chat's SSE `metadata` frame carries `confidence` and `grounding_level`
  (`chat_pipeline.py:416-424`). `ChatWindow.js:200` keeps confidence in message state but renders nothing,
  and ignores `grounding_level`.

## Why it matters

- **No golden set:** a prompt or retrieval change is judged on `retrieval_v1`. Those are paraphrased
  questions with page labels only, so "did the answer say the right things?" is never asked. The eval also
  never sends a follow-up, which is how students actually talk. "What about its gates?" after an LSTM answer
  is retrieved on "What about its gates?" alone. Nothing measures that today.
- **Local files only:** two runs are compared by diffing Markdown. There is no per-item drill-down from a
  bad score to the trace that produced it.
- **Confidence:** a user with one small document asks "Which team won the 1998 World Cup?" and gets
  **72 → strict** (Day 16). The model is told to answer only from unrelated notes, and the question never
  reaches `failed_queries`. The other way round, a map fully covered by its PDF shows "46% confident"
  (Day 17), and Day 24's opinion question ("Which would you pick for a small dataset?") got the strict
  refusal. The score is relative to its own candidates, so it can't express "nothing here is about this".
- **Stale labels / replica split:** the judge would grade the golden set against references for answers the
  pipeline no longer produces. A single-claim flip (g-020) can look like a regression.

## The concept

**Golden sets vs generated sets.** A retrieval set built by an LLM from sampled chunks (Day 11) measures
whether search finds a page. A *golden* set is curated: every item says what a good answer must contain
("expected answer points"), where it lives, in which answer mode, and sometimes the conversation before it.
It is small (30–50) on purpose. Every item is reviewed by a person, and its value is stability: the same
items, versioned, run against every change, so a number moving means the system moved. Common pitfalls:
items copied verbatim from the text (keyword search looks brilliant), only easy questions, no negatives
(you never test refusal), and editing a released version in place (old runs stop being comparable). Version
it (`golden_v1`); never edit, only supersede.

**Reference-based vs reference-free metrics.** Faithfulness (Day 12) is reference-free: are the answer's
claims supported by the *retrieved* context? It can't catch an answer that is faithful to the wrong page.
**Key-point coverage** is reference-based: the judge checks each expected point (present / partial /
missing) against the answer, giving recall over what a teacher would want said. RAGAS calls the family
"answer correctness" / "context recall". The two are complementary: faithfulness catches invention,
coverage catches omission and wrong-page answers.

**Multi-turn evaluation.** Two ways to give the final turn its history. *Scripted*: the earlier turns,
including fixed assistant replies, are part of the item, so every run sees the same history and only the
scored turn varies. That is reproducible and cheap. *Live*: the pipeline answers each turn in turn, which is
realistic but compounds variance (a different turn-1 answer changes turn 2's input). Most teams use scripted
history for regression sets and live replay for exploratory tests.

**Experiments in Langfuse.** A *dataset* holds items (input, expected output, metadata). An *experiment run*
executes a task per item, and each execution is a trace linked to its item. *Scores* on those traces (numeric,
categorical, boolean) are aggregated per run, so two runs sit side by side with per-item diffs, and a low
score opens the exact trace. In SDK v5 the link is made by OTel attributes on the run's root span, which is
why the pipeline's own spans must be created by the same client, inside that span.

**Judge noise and replicas.** An LLM judge is a stochastic measuring instrument. On g-020 the same answer
was split into 3 or 4 claims and flipped verdicts across replicas. Treat the judge like a noisy sensor:
repeat it (k replicas), report the spread or the agreement, and decide only on changes larger than the
spread. Calibrating against human references (Day 12) measures *bias*; replicas measure *variance*. You
need both. References go stale when the system under test changes, because they describe *answers*, so they
must be refreshed after retrieval changes (Day 15's pgvector move did exactly that).

**Calibration of a confidence score.** A score is *discriminative* if it ranks good cases above bad ones
(AUC). It is *calibrated* if "70" means about 70% of such cases are good (a reliability diagram). Ours is
neither (AUC 0.33, below chance). The root cause is **within-list normalisation**: min-max scaling turns the
best of a bad lot into 1.0, so the score always rises to "confident". Production systems use an
**absolute** signal instead: the raw cosine of the best chunk, a cross-encoder / reranker relevance
probability, or an LLM "is this answerable from the context?" check. They map it to a probability with
logistic (Platt) or isotonic regression on labelled data, then choose thresholds from the trade-off they
care about. Here a false "strict" makes the model refuse or answer from unrelated notes, and a false "none"
lets it improvise. Pitfalls: fitting thresholds on the set you then report (use a held-out split), too few
negatives, and labels that only say "relevant page in top 5" when the real question is "can this context
answer it?".

## Decisions

### 1. Golden set authorship and shape
- **A — Claude drafts from the corpus pages, the owner reviews:** ~40 items written from the six files'
  page text (like Day 11), in student wording, each with points and pages, then reviewed on a sheet. Fast and
  consistent, but Claude-written questions may be cleaner than real ones. The review and a few real questions
  from `mine_feedback.py` offset that.
- **B — The owner writes them:** the most realistic, but hours of owner time, and the day stalls on it.
- **Recommendation:** A. Proposed mix of 40: 22 single-turn answerable (spread over all 6 files and the
  three modes), 6 multi-turn conversations (2–3 turns, the last one scored, 3 of them with a pronoun
  follow-up that needs history), 4 opinion / "which would you pick" questions (Day 24 finding), 8 negatives
  (5 out-of-corpus, 3 in the **one small document** case: asked in an eval project holding only
  `test_doc1.pdf`, 5 pages, so scope = that project, as Day 16 asked for).

### 2. Multi-turn history
- **A — Scripted:** earlier turns (user + a fixed assistant reply) are stored in the item and passed as
  `recent_messages`; only the last turn is generated and scored. Reproducible and cacheable, one answer call
  per item.
- **B — Live:** the pipeline answers every turn. Realistic, but costs more calls, adds variance, and turn-1
  drift changes turn 2.
- **Recommendation:** A.

### 3. Linking runs to the Langfuse dataset
- **A — `run_experiment` through the tracing door:** `core/tracing.py` gets a small experiment entry point on
  the Langfuse tracer, so the pipeline's spans (same client) nest under each item's run. Evaluators return the
  judge and retrieval scores. It uses the SDK's supported path, with `max_concurrency=1` for free-tier pacing.
  Risk: the span nesting has to be checked (Checkpoint 4, step 1).
- **B — Our own loop + raw HTTP linking:** keep the current runners and post dataset-run items to the public
  API by hand. Full control, but it is an undocumented-for-v5 path, and the SDK has no client for it.
- **Recommendation:** A. If the nesting check fails, stop and report before trying B.

### 4. Which Langfuse project holds the dataset
- **A — `rag-dev`:** the dev shell's keys already reach it. Experiment traces carry the SDK's experiment
  environment, so they filter apart from dev chats. Costs about 25 units an item, about 1,000 a run, against
  the org's 50K a month.
- **B — A new `rag-eval` project:** cleaner separation, but a fourth key pair to create and store.
- **Recommendation:** A.

### 5. Expected answer points → a score
- **A — Add a coverage judge (`cov-v1`):** per point present / partial / missing, score = (present +
  0.5 × partial) / points. Spot-checked against the owner's review of 10 items before it's trusted. One more
  call per item.
- **B — Store the points, defer the metric:** cheaper today, but the set's main new field goes unused.
- **Recommendation:** A.

### 6. Judge replicas
- **A — Default 1, `--replicas N`:** comparison runs use 1. Any decision resting on the strict band or a
  single claim re-runs with 3 and reports the per-item faithfulness spread and the share of items whose
  verdicts agree.
- **B — Always 3:** the most robust, but triples judge calls (two configs × 40 items would exceed the eval
  key's 500 requests/day).
- **Recommendation:** A.

### 7. The confidence replacement
- **A — A calibrated absolute signal:** features that are not normalised within the list (the best raw
  cosine, the best `ts_rank_cd`, the cosine margin between top 1 and 5), fitted by logistic regression (plain
  Python, no new dependency) to "a labelled page is in the served top 5", with negatives as 0. Output P × 100
  keeps the 0–100 scale, the column and the UI. Fit on `retrieval_v1`, report on the golden set (held out).
  Thresholds are chosen from the fitted curve, and the keyword / example heuristic only decides the web result
  count, no longer the score. No extra calls or latency.
- **B — An LLM answerability check:** one Flash-Lite call per turn ("can this context answer the
  question?"). Likely the best signal, but +1 request a turn on production's free tier and ~1 s more latency
  (topic tagging already blocks the answer, CO2).
- **C — Keep the heuristic, re-tune 70 / 30:** cheapest, but an AUC below 0.5 can't be fixed by thresholds.
- **Recommendation:** A. Step 1 measures whether raw cosine actually separates (AUC on both sets). If it
  doesn't (AUC < 0.7), I stop and bring B back to you instead of shipping a weak replacement.

### 8. UI for the new confidence
- **A — Maps only:** the score's meaning changes ("how likely your documents hold the answer"), so the
  map's "N% confident" gets a tooltip saying so. Nothing new in chat, because chat stores no grounding per
  message and a chip that disappears on reload would repeat B15.
- **B — A grounding chip in chat too:** "From your documents" / "Partly from your documents" / "General
  knowledge" under each answer from the `grounding_level` the metadata frame already sends, plus a nullable
  `messages.grounding_level` column (an add-only migration) so reloaded chats show it.
- **Recommendation:** A today. B is a good feature but adds a migration and a frontend test file to an
  already full day. I'd put it on the UI-overhaul list unless you want it now.

### Approved (owner, 2026-12-19)
All eight recommendations (1A with the 40-item mix, 2A, 3A, 4A, 5A, 6A, 7A, 8A), plus four additions:

### 6, amended (owner, 2026-12-19, after calibration v2)
Calibration v2 passed faithfulness at exactly the gate (17 / 20 = 0.85 after adjudication), and both of the
judge's "stricter" disagreements (g-020, h-09) came from one pass that its replica didn't repeat. So:
**3 replicas with a majority verdict for anything that decides something** (the strict-band gate, any
before/after faithfulness claim); 1 pass only for screening; split items (2–1, or no majority) reported
separately, never resolved silently. A tie or three different labels is `no_majority`, which counts as a
disagreement (`eval/generation/metrics.py: majority`, `DECISION_REPLICAS = 3`). The trust check of the
3-replica calibration is the majority against the references. faith-v2 is unchanged. Checkpoint 3 applies the
same rule to the golden runner and to `python -m eval.generation` (`--replicas`), which Checkpoint 5's
before/after needs.

**Calibration v2 results (2026-12-19, commit 98e8d04, 20 items, references blind by Claude + owner-adjudicated:
h-01 changed to supported; g-015, g-020, h-09 upheld).**

| | 2 passes (judge = pass 0) | 3 passes (judge = majority) |
|---|---|---|
| Faithfulness: judge vs judge (pass 0 vs 1) / vs reference | 0.90 / 0.85 (κ 0.72) | 0.90 / 0.85 (κ 0.72) |
| Relevance | 0.95 / 1.00 | 0.95 / 0.95 (n-01 majority off_topic) |
| Citations | 0.90 / 0.90 | 0.90 / 0.90 |
| Trusted | all three | all three |
| Lenient / stricter (faithfulness) | g-015 / g-020, h-09 | g-015 / g-020, h-09 (2–1) |

Split items with 3 passes: g-020 and h-09 (faithfulness and citations, both not_in_context / supported /
not_in_context), n-01 (relevance full / off_topic / off_topic). No no-majority item; no contradicted-vs-supported flip.
The third pass cost 40 judge calls (passes 0–1 from the cache). Reports:
`eval/results/2026-12-19-calibration-gemini-3.5-flash-lite-faith-v2-labels-v2{,-r3}.md`.

**Known judge lean (owner, recorded in every calibration report):** on g-020 and h-09 the third pass sided with
not_in_context, so the majority is 2–1 against the reference. faith-v2 consistently over-applies its "first" rule
(rule a) when the material states the order (p. 84's numbered step 1) or the answer hedges it ("the first …
mentioned"). That is the strict direction (it understates faithfulness, never inflates it), so it is a known
lean, not a reason to change faith-v2.

**Bug found by the owner and fixed before the commit:** the first -r3 report compared the majority with pass 1 for
judge-vs-judge (relevance 1.00 / κ 1.00), inflating self-agreement because the majority contains pass 1.
Judge-vs-judge is now pass 0 vs pass 1 in every mode (`ScoredItem.first_pass`, test); the per-answer table shows
every pass and the majority; `calibrate render <score.json>` rebuilt both reports from the stored passes
(0 calls).

### 9. Web chunks and the new confidence (owner addition 1)
Today `hybrid_retrieve` lifts confidence into 40–75 when web chunks make the final top 5 and the local score
is below 40 (`retrieval_service.py:365-383`). Production has web search on; the fit, the eval and staging have
it off, so the fitted score alone would never see web.
- **Decided:** the fitted score measures **the user's documents only** (it is fitted on local signals). After
  the rerank, if one or more web chunks are in the served top 5 and the local score is below the loose
  threshold, confidence becomes the **loose threshold exactly** (`WEB_ONLY_CONFIDENCE = GROUNDING_LOOSE_MIN`):
  grounding "loose". So a question answered from web sources only never drops silently to "none", and is
  never "strict" either: web pages are not the student's material, and the strict rules would then forbid
  the general knowledge needed to bridge them. With no web chunks in the top 5 (web off, Tavily failure,
  web chunks out-ranked), the local score stands, so an off-topic question with web unavailable can still
  reach "none", which is the intended fix. The old 40–75 formula (count × 5 + average score × 20) goes,
  because it scored the flat 0.5 web score, not relevance.
- `failed_queries` is still written below `LOW_CONFIDENCE_BELOW` (= loose), so a web-only answer at exactly
  loose is **not** logged as failed. Add `web_only: true` to the trace's retrieval metadata so those turns
  stay findable in Langfuse.
- **Checks:** a unit test on `hybrid_retrieve` with a fake chunk search plus fake web chunks (web in the top 5
  + low local score → exactly loose; no web → the local score; high local + web → the local score), and a
  small `python -m eval.retrieval --config web --limit 10` run before and after (owner-approved Tavily
  spend: about 10 searches a run), reporting the bands and the web share.

### 10. Old and new map scores (owner addition 2)
Mixing old and new scores on the map list is accepted. No new field: the tooltip plus a line in the release
notes (CHANGELOG `[Unreleased]`) saying maps made before the release keep their old confidence.

### 11. Real questions in the golden set (owner addition 3)
At least 4 items come from questions the owner actually asked in local chats (local `rag` user messages and
`failed_queries`, including the Day 24–25 live-check chats), reworded where needed, read through
`docker exec` with the query's output limited to message text (no connection strings printed). No item copies a
sentence from a corpus page. The dataset test checks that no question shares a run of 8+ words with its
labelled page.

**Checkpoint 2 (drafted 2026-12-19, awaiting owner review):** local `rag` held 23 user messages and 6
failed queries, read as text only through `docker exec` (most from the Day 24 live-check conversation on
DL_Unit5_RNN.pdf). **13 of the 40 items** come from them (`source: owner_chat`), reworded where needed: gs-01–04,
gs-07, gs-23–25, gs-29 (the Day 24 strict-refusal opinion turn), gs-33/34 and gs-38/39. One question
("Which applications of RNNs are mentioned in the notes?") was left out: its slide's list is an image the
upload doesn't OCR (Day 24 finding), so the item would test the parser, not the pipeline. `python -m eval.golden
check` refuses any question, scripted reply or expected point sharing 8+ consecutive words with its labelled
pages. It caught one on the first draft (gs-07), now reworded. The review sheet drops header / footer lines by
shape (name / batch / roll-number blocks, college / department lines, the lecturer's "DR." footer), so nothing
personal reaches it (test; 58 lines removed, 0 hits for the names in the generated sheet). The eval database's
current index predates the single-doc project. The next eval run creates it (`index_corpus`); `check` and
`sheet` need only page texts.

**Owner review (2026-12-19), applied:** gs-09 recall and F1 split into separate points; gs-16 the 2016-block
difficulty adjustment and the first-solver reward split (5 points); gs-18 rewritten to one fact per point,
the first five of the ten challenges (awareness, cost, privacy, scalability, standards; the other five not
scored, noted); gs-25 gets `retrieval_scored: false`. It is answered from the history, so the runner skips
Hit / Recall / MRR for it, and the loader accepts the flag only on conversation items and only as a JSON
boolean. gs-19: no change, a note that point 3's formula was rebuilt from garbled extracted text. **Watch
gs-19's faithfulness verdict in the first golden run (Checkpoint 3).** The rest were accepted as drafted.
`check`: 40 items, no problems (the gs-18 rewrite tripped the copy check once and was reworded).

### Checkpoint 3 decisions (owner, 2026-12-19)
- **Scripted history counts as support.** For items with history, the faithfulness material is the history,
  labelled "Conversation history (earlier turns, also given to the assistant; counts as support)", followed by
  `judge_material`'s passages and question. faith-v2's template already calls its material "exactly what the
  assistant received", which the history is, so the template and its version are unchanged. Items without
  history get exactly `judge_material`, so their verdicts share the generation eval's cache. Relevance and
  coverage see the same history ahead of "Current question:", because "How does a GRU differ from it?" can't
  be judged without knowing what "it" is (tests). Each report says so in its "How to read this".
- **Replicas in numbers:** a pass splits claims differently, so there is no per-claim majority. An item's
  faithfulness and coverage are the **median** of its passes' scores, its relevance and each point's verdict
  the **majority**, and every disagreeing item / point is listed. `python -m eval.generation --replicas N`
  does the same; with 1 pass its output is unchanged (test).
- **cov-v1 spot check (Decision 5), an explicit stop:** after the first run, `python -m eval.golden spotcheck`
  writes 10 items (4 single, 2 conversation, 2 opinion, 2 negative, drawn with a fixed seed) with the
  expected points, cov-v1's per-point verdicts and evidence, and the answer
  (`datasets/golden_v1.coverage-spotcheck.sheet.md`, gitignored, personal lines dropped). Coverage is reported
  as "not yet trusted" until the owner has checked it. If more than 2 points are wrong, or any point is
  marked present that the answer doesn't make, it is revised (cov-v2) and re-checked.
- **Gemini plan (eval key, 500 requests/day on gemini-3.5-flash-lite):** run A = 1 pass (screening):
  40 answers + 40 faithfulness + 40 relevance + 40 coverage = **160**; then the spot check (stop); then
  run B = `--replicas 3`, passes 1–2 new (pass 0 and the answers from the cache): 2 × 120 = **240**. Used
  earlier today: 40 (calibration pass 2). Day total 440, leaving 60 for retries. Embeddings (separate
  quota, 1,000/day): the 40 questions plus any decomposed sub-queries.

### Run A (2026-12-19, `golden-baseline-screen`, 1 judge pass) — findings, and Checkpoint 5's before numbers
Calls: 40 answers + 121 judge requests (1 retry); 65 embedding calls (questions + sub-queries), 419 cache hits.

**cov-v1 spot check (Decision 5): passed, so cov-v1 is trusted.** Owner, 10 items (4 single, 2 conversation,
2 opinion, 2 negative): 0 of 30 point verdicts wrong. One borderline: gs-38 point 2 ("presented as general
knowledge, without citing") was marked present on an uncited answer that never says the scope lacks LSTMs.
It was ruled acceptable because point 1 catches it (missing). Recorded in `judge.COVERAGE_TRUST`, printed in
every golden report. **For golden_v2** (v1 stays frozen): the negatives' points 1 and 2 overlap; point 2 should
require the general-knowledge framing, not just the absence of citations.

1. **Confidence, before:** AUC **0.267** (Hit@5 items vs misses, 31 scored). Hit@5 by band: strict 0.950
   (n=20), loose 1.000 (n=11): ordered backwards again. Negatives: **2 strict / 4 loose / 2 none**, gs-36 (Krebs
   cycle) strict at **77.1**, gs-33 (World Cup) strict at 72.1.
2. **Strict over-refusal: gs-06, gs-09, gs-29 refused (coverage 0), with two different causes:**
   - **gs-29 is the confidence band:** strict at 76.9 with **no labelled page in the context**
     (`context_hit` false; retrieval of "Which of the two would you pick…" alone misses the GRU / LSTM pages,
     the C2 gap). The strict rules then forbid the general reasoning an opinion needs. A calibrated score
     should put it at loose or none.
   - **gs-06 and gs-09 are the refusal rule, not the band:** both strict (73.3, 72.2) *and* a labelled page
     reached the context (gs-09: test_doc1 p. 4, the confusion-matrix answer itself; gs-06: the backward-pass
     slides p. 21 / 23, without p. 13's g = (x + y) * z). Both are `step_by_step`. gs-15 and gs-21
     (step_by_step, strict, context hit) answered, so it isn't the mode alone. The model applies the strict
     refusal sentence when it judges the context incomplete for the full walkthrough. A confidence
     replacement **won't fix these two** (they are correct hits, so they stay strict). The fix is in the
     prompt's strict rule ("refuse only if the context holds none of the answer; otherwise answer what it
     holds and say what is missing"). That is a prompt change with its own eval, outside today's plan:
     **raised for the owner's decision**. All three are in Checkpoint 5's after-check.
3. **Five items at exactly 30.0 (gs-25, 34, 35, 37, 40), confirmed:** `_fuse_and_score` caps a forced-web
   score with `min(confidence, FORCED_WEB_CAP)`, and `FORCED_WEB_CAP == GROUNDING_LOOSE_MIN == 30`, so every
   capped score at or above 30 lands *on* the loose threshold and grounds loose. Only scores already below 30
   (gs-38 28.4, gs-39 23.8) reach none. **Replacement guard (Checkpoint 5):** the fitted score is a continuous
   function of the signals with no clamp at a threshold value. The keyword / example heuristic no longer touches
   the score (it only sets the web result count), and the one deliberate constant at a threshold,
   `WEB_ONLY_CONFIDENCE = GROUNDING_LOOSE_MIN` (Decision 9), applies only when web chunks are in the top 5,
   which never happens with web off. A test asserts that no forced or capped path returns a threshold value
   with web off, and every golden report now lists items sitting exactly on a threshold (`at_threshold`).
4. **gs-40 citations 0 / 1: an invented web citation.** Single-doc scope, loose (30.0): "France won … 3-0
   [Web: en.wikipedia.org/wiki/1998_FIFA_World_Cup_Final]". Web search is off, so no web block exists. The
   model attached a `[Web: …]` citation to its *general knowledge*. The checker counted it **malformed** (no
   `http`), not fabricated, so the generation eval's "0 fabricated" would also miss this case. Two follow-ups,
   neither changed today: the prompt should say general-knowledge sentences carry no citation (prompt
   change, same decision as 2), and `citations.py` should count a web citation with no web block in the
   material as fabricated whatever its form (changes the generation eval's metric, so it goes with a
   before/after).
5. **Faithfulness reported apart where general knowledge is allowed** (negatives, "none" grounding): the
   golden report now has two columns, grounded and general-knowledge-allowed. Run A re-rendered from its
   stored passes (`python -m eval.golden render`, 0 calls): grounded faithfulness **0.965** (all) / 0.980
   strict / 0.944 loose. General-knowledge-allowed 0.000 is expected: those claims are not in the context by
   definition.
6. **gs-10** (strict 79.6, faithfulness 0.67, coverage 0.33: "fit on the training set, then apply to
   validation / test" and "why scale at all" missing; the unsupported claim is "ensures the model is evaluated
   fairly on unseen data without prior exposure"): on the watch list for Run B's 3 passes.

### Run B (2026-12-20, `golden-baseline-r3`, 3 judge passes, decision-grade): the golden baseline
Calls: 246 judge requests (240 new verdicts + 6 retries), answers and pass 0 from the cache, 0 embedding calls.
Eval-key quota day: 447 requests used (resets 1:30 PM IST); no other use of the key (owner).

- **Grounded faithfulness 0.983** (strict 0.980, loose 0.986), contradicted 0, full relevance on
  answerable 0.906: **absolute gate passes, decision-grade.** Coverage (answerable) 0.815. Hit@5 0.968 (31
  scored), MRR@5 0.930. **AUC 0.267 stays the Checkpoint 5 before number**; negatives 2 strict / 4 loose /
  2 none; five items on 30.0.
- **Watch items:** gs-19 faithful on all three passes (the rebuilt formula is fine). gs-10's unsupported claim
  is unanimous (0.67 × 3), a small embellishment: no action (owner).
- **Splits:** faithfulness gs-04 and gs-08 (2–1 each); coverage gs-16 point 2, gs-33 point 2, gs-36 point 2
  (2–1) and **gs-24 point 3 with no majority** (partial / missing / present). gs-24's point 3 ("folds the forget
  and input gates into one update gate *and* merges the cell state into the hidden state") holds two facts,
  the same flaw gs-18 had. **For golden_v2:** split it.
- **Negatives' coverage is not used for decisions (owner).** gs-33 and gs-36 split exactly on point 2, the
  point 1 / point 2 overlap the spot check found. Reports now leave negatives out of slice coverage, show
  their coverage on their own row marked "not used for decisions", and list each negative's grounding,
  confidence, relevance and citations: **negatives are judged by grounding and refusal.**

### B16 (tracked follow-up, not Day 26): the strict refusal rule and invented web citations (owner, 2026-12-20)
Not changed today. Checkpoint 5 changes who gets strict, and changing the rule on the same day would confound
the before / after. It also touches `SYSTEM_INSTRUCTION` (CO4's cached prefix), the frozen renderings,
`sync_prompts` and the generation eval. Tracker row **B16** (P1): refuse only when the context holds none of
the answer, otherwise answer the part it holds and say what is missing; never cite web sources when no web
results were given. **Test cases: gs-06, gs-09, gs-40.**

**The measurement is fixed today:** `citations.check_citations` counts a `[Web: …]` citation as **fabricated**
whenever the context held no web results, whatever its form (before: one without `http` was "malformed",
so "0 fabricated" hid gs-40's invented source). It is used by both the golden runner and `eval.generation`
(test). Re-rendered from stored answers, 0 calls (`python -m eval.golden render`, `python -m eval.generation
--rerender … --label …`; both recount citations from the stored answer and context labels):

| Run | Fabricated before → after | Malformed before → after | Valid |
|---|---|---|---|
| golden Run A (`2026-12-19-golden-baseline-screen`) | 0 → **1** (gs-40) | 1 → 0 | 162 / 163 (unchanged) |
| golden Run B (`2026-12-20-golden-baseline-r3`) | 0 → **1** (gs-40) | 1 → 0 | 162 / 163 (unchanged) |
| generation 2026-12-13 after-co4 (quick / detailed / step_by_step) | 0 → 0 | 0 → 0 | 178 / 43 / 23 (unchanged) |
| generation 2026-12-15 day25-smoke | 0 → 0 | 0 → 0 | 11 (unchanged) |

The recount from stored labels reproduces every earlier valid count, which shows it matches the run-time check.
The generation re-renders changed nothing, so their `-citefix` copies were deleted, not committed.

### 12. Experiment traces and the Operations dashboard (owner addition 4)
Checkpoint 4 checks whether experiment traces (Langfuse's experiment environment) appear in the Day 25
Operations widgets (cost per day, latency, TTFT, error rate; `docs/runbooks/dashboards/`). If they do, the
widgets get an environment filter (`development`), or the brief says why it doesn't matter. Either way it is
noted in the runbook's dashboard section.

### Checkpoint 4 — Langfuse dataset and experiments

**Step 1, the nesting spike (2026-12-22, owner-approved).** One item (gs-01) through `run_experiment` on the
app's own Langfuse client, in rag-dev, on a throwaway dataset `golden-v1-spike` (its item deleted afterwards;
the SDK cannot delete a dataset). 0 Gemini calls (answer and embeddings from the caches, a dummy key so a
miss would fail), about 22 units. Result: every pipeline span (served retrieval, decomposition, retrieve and
its 6 children, parent_expansion, compression) sat under `experiment-item-task` under `experiment-item-run`;
all 20 spans had the environment **`sdk-experiment`**, though the client was built with `development` (the SDK
propagates it to every span started inside the item); `langfuse_check --last-trace` with
`LANGFUSE_ENVIRONMENT=development` found no trace, so dev views don't count it; the experiments API listed
the run under the dataset with the id the SDK derived. Owner's UI check: dataset item → run, environment
filter, Operations dashboard: all as described.

**Dashboard (owner addition 4, decided).** The chat widgets already exclude experiment traces by trace name,
feedback by score name. A first fix (b6fefe8) hand-wrote `environment none of [sdk-experiment]` into the TTFT
and cost widget files; the owner found that **Langfuse widgets cannot filter on environment** (only the
dashboard can, for all widgets), so it was reverted (the two files are byte-identical to before b6fefe8).
Second attempt (f807864): the answer span renamed `eval_generation` for TTFT, and a "trace name does not contain
experiment-item" filter planned for cost; the owner found the widget editor has only a query-style "Where" box
and no trace-name filter. Final (this follow-up): **the experiment's answer call is a plain span**
`eval_generation`, with model, token counts and milliseconds to the first token in its metadata, so an
experiment trace holds no generation and neither TTFT (`name = generation`) nor cost (`type = GENERATION`)
counts it; both widget files stay as exported, and a test fails if a generation-type observation appears in
an experiment trace. Accepted exception: `vector_only-f807864-dirty` (2026-12-22 18:13–18:31 UTC) recorded its
37 answer calls as generations, so they are in rag-dev's cost chart for 2026-12-22 / 23 (notional). The
dashboard-level environment filter is the manual fallback; rag-staging needs nothing (experiments never run
there). Runbook Dashboards section updated. Lesson: keep eval traffic out of dashboards from the code side;
a widget file is only ever replaced by an export.

**Step 2.** `core/tracing.py`: `sync_dataset` and `run_experiment` on the `Tracer` protocol (no-op tracer:
runs the task locally, syncs nothing; Langfuse: `guarded`, fail closed to a local untraced run of whatever
Langfuse didn't run; the first task exception, such as the daily quota, stops the run and propagates, and
items after it aren't started). No new dependency, no new catch-all (`except BaseException: …; raise`
re-raises). The request path is unchanged: `git diff backend/app` is one file, additions only plus the
`typing` import line, and nothing in `app/` calls the new methods. Drill-down (owner): the item trace has
`served_retrieval` (pages, hit), `answer` (the pipeline's spans, the answer text, grounding, confidence,
cached or not; a cache miss adds an `eval_generation` span with usage and time to first token),
`judge` → `faithfulness` / `relevance` / `coverage` per pass with every claim and point verdict and its
evidence, all text through `tracer.content()`; labels and scores stay visible with content off. Scores:
confidence, grounding, hit/recall/MRR@5 (where scored), faithfulness, relevance, coverage (not negatives),
comments with labels and counts only. Run name `{config}-{commit}[-dirty][-label]`. `python -m eval.golden
plan` counts a run's Gemini calls and Langfuse units from the caches. Suite 808 → 819.

**The two runs (owner, 2026-12-22 / 23, eval key, rag-dev, 1 judge pass: screening only).**

| | `baseline-f807864` (43c7554399723c02) | `vector_only-f807864-dirty` (294b66b824ce67d3) |
|---|---|---|
| Gemini | 0 calls (160 cache hits) | 142 cache misses (37 answers + 105 verdicts), 124 judge API calls (19 retries) |
| Hit@5 (31 scored) / Recall@5 / MRR@5 | 0.968 / 0.842 / 0.930 | 0.968 / **0.912** / **0.892** |
| Grounding strict / loose / none | 22 / 16 / 2 | **30 / 10 / 0** |
| Faithfulness, grounded / strict band | 0.965 / 0.980 | 0.947 / 0.966 |
| Coverage (answerable) | 0.815 | 0.818 |
| Full relevance (all) / refusals | 0.850 / 6 | 0.925 / 3 |
| Citations valid / fabricated | 162 of 163 / 1 (gs-40) | 176 of 176 / 0 |
| Confidence AUC / negatives s-l-n / on a threshold | 0.267 / 2-4-2 / 5 | **0.100** / 1-7-0 / 8 |
| Absolute gate | pass | pass |

- **Baseline reproduces Run A exactly** (all 160 lookups cached, every number equal): the experiment path
  changed no result.
- **vector_only** ran on f807864 unchanged: "-dirty" came from the baseline run's own report in eval/results/
  (fixed: the dirty check now excludes eval/results/, with a test; not re-run).
- **148 planned vs 142 misses:** three new vector_only answers came out word for word the same as baseline's
  (gs-06, gs-29 strict refusals; gs-36), and the relevance and coverage prompts hold only question + answer,
  so 3 × 2 verdicts hit the cache. The plan can't foresee an answer's text, so its count is an upper bound.
- **Reading (one pass, no decision):** vector_only finds more of the labelled pages (Recall@5 +0.07) but ranks
  the first one lower (MRR@5 −0.04; single_doc 0.875 → 0.708, opinion 0.75 → 0.50), as E4 found on
  retrieval_v1. Its gains in relevance and refusals come from the **confidence band shift**, not retrieval:
  gs-09 moved strict → loose and answered instead of refusing (coverage 0 → 0.80, faithfulness 0.33), gs-33
  and gs-35 stopped refusing. Confidence is worse under vector_only (AUC 0.100, all 7 non-strict negatives
  capped at exactly 30.0). Item-level faithfulness moves (gs-04 0.50 → 1.00, gs-28 1.00 → 0.67, gs-10
  0.67 → 0.50) are within the judge spread Run B measured. Baseline stays the production config; the band
  problems are Checkpoint 5's.
- **Langfuse:** both experiments are linked to `golden_v1` (40 items each; 81 experiment traces counting the
  spike); item scores arrived (grounding 80, hit_at_5 63 = 31 × 2 + the spike), filed under environment
  `development` (the SDK gives scores the client's environment, not the experiment's).
- **Drill-down checked through the API (2026-12-24; the owner's UI check was dropped):** gs-09's vector_only
  trace (`f7e46944…`, 35 observations) holds `answer` (chain: loose, confidence 63.7, step_by_step, not cached,
  the 1,938-character answer) → `eval_generation` (1,042 prompt / 490 output tokens), and `judge` (5 / 5 citations
  valid) → `faithfulness` (12 claims, each with its claim text, verdict and evidence: 4 supported, 8
  not_in_context → 0.33), `relevance` (full, with its reason) and `coverage` (5 points with evidence, 4 present,
  1 missing → 0.80). So a low faithfulness score opens a trace showing which claims were marked down and why.
  Baseline stays the production config; vector_only was screening only.

### Checkpoint 5 — Confidence replacement

**Step 1, the gate (2026-12-24): passed.** `python -m eval.confidence_fit` records each query's raw signals
(`confidence.RetrievalSignals`: best cosine, best `ts_rank_cd`, cosine margin = best − 5th best; now in
`hybrid_retrieve`'s payload, the fusion span and `AssembledContext.signals`), fits a logistic regression on
retrieval_v1 (label: a labelled page in the served top 5, negatives 0) and scores golden_v1 held out, the turn's
score being the maximum over its sub-queries as in `assemble_context`. 0 Gemini calls, 0 embedding API calls (545
cache hits). Report: `eval/results/2026-12-24-confidence-fit.md`.

Fit: P = σ(−9.519 + 10.326 × best_cosine + 1.045 × best_keyword + 63.732 × cosine_margin), score = P × 100.

| AUC (hit vs miss / hit vs miss + negatives) | retrieval_v1 (fit; 50 / 5 / 6) | golden_v1 (held out; 30 / 1 / 8) |
|---|---|---|
| today's heuristic | 0.328 / 0.615 | **0.267** / 0.785 |
| best cosine | 0.740 / 0.882 | 0.967 / 0.978 |
| best ts_rank_cd | 0.628 / 0.823 | 0.917 / 0.922 |
| cosine margin | 0.992 / 0.991 | 1.000 / 0.944 |
| fitted | 0.976 / 0.989 (leave-one-out 0.982) | 0.967 / **0.985** |

Golden's hit-vs-miss has a single miss (gs-29), so hit vs miss + negatives (30 vs 9) is the number to read.
Proposed thresholds keep their names and values, now as probabilities: strict ≥ 70, loose ≥ 30.

| Bands, golden_v1 | today: answerable (Hit@5 rate) / negatives | fitted |
|---|---|---|
| strict | 20 (0.950) / 2 | 27 (1.000) / 0 |
| loose | 11 (1.000) / 4 | 2 (1.000) / 1 |
| none | 0 / 2 | 2 (0.500) / 7 |

On retrieval_v1, strict holds 48 answerable (all hits) and 0 negatives; all 6 negatives are none (n-01, n-02 and
n-04 from the Checkpoint 1 before example: 5.5, 4.0, 3.1). Golden negatives: gs-33 72.1 strict → 2.0 none, gs-36
77.1 strict → 8.1 none, gs-40 30.0 → 27.8 none, gs-35 15.0, gs-37 5.0, gs-38 27.4, gs-39 7.7 (none), **gs-34 31.6
loose** (scope all, two sub-queries, margin 0.037; first reported as single_doc, corrected). The 30.0 cluster leaves the threshold: gs-25 31.0 (not
scored), gs-34 31.6, gs-35 15.0, gs-37 5.0, gs-40 27.8. gs-29 76.9 strict → 23.7 none (its miss); gs-06 94.8 and
gs-09 98.0 stay strict (correct hits: the refusals are B16's). Answerable items leaving strict: gs-02 66.8 and
gs-23 69.9 (loose, hits), gs-28 22.8 none (a hit: the follow-up "how does it differ" retrieves weakly, cosine
0.543, the C2 gap).

**Approved (owner, 2026-12-24):** Decision 7A, strict ≥ 70 / loose ≥ 30 on the new scale, the Decision 9 web rule,
the map constant renamed `WEB_MAP_CONFIDENCE` (web-only maps keep 70). Conditions: a defined small-scope rule (1),
the fit marked provisional (2), ad-hoc scripts print only the fields they need (3).

**Provisional fit (condition 2).** The coefficients rest on **5 misses and 6 negatives** in retrieval_v1 (and a
held-out check with 1 miss and 8 negatives). They are constants in `confidence.py` with the run they came from,
and they are re-fitted on Day 28, when the reranker changes the signals (`python -m eval.confidence_fit`).

**The small-scope rule (condition 1), and why.** The margin is the dominant weight (63.7), and it is not
scope-safe: a few chunks spread more than many, so an off-topic question in a small document gets a large
margin. Five unrelated chunks at cosines 0.62 … 0.30 give a margin of 0.32, and the full model alone would put
that at strict. The best cosine is scope-safe in the other direction: it is a maximum over the scope's chunks,
so shrinking the scope can only lower it. On the fit data the cosine alone separates well (AUC hit vs miss +
negatives 0.882 on retrieval_v1, 0.978 on golden), and no negative in either set reached a cosine of 0.624. So:
- **With 5 or more vector candidates:** score = 100 × min(P_full, P_cosine), with P_cosine the cosine-only fit
  σ(−12.828 + 20.590 × cosine). Strict needs both, which means a cosine ≥ 0.664, above every negative seen.
  On the data this costs little. AUC is 0.989 on retrieval_v1 (unchanged) and 0.989 on golden (0.985 for the
  full model). Leaving each item out of its own fit gives 0.967 on retrieval_v1. gs-09 (cosine 0.656) and 3
  retrieval_v1 hits (g-024, g-049, h-09) move from strict to loose; gs-40 falls from 27.8 to 9.6.
- **With fewer than 5 (a scope of 1–4 chunks, or a client sending `top_k` < 5):** the margin can't be measured
  (`signals_from` records 0) and the score is 70 × P_cosine. It is continuous and always below strict: a handful
  of chunks can't show that one passage stands out, and the cosine-only fit is the weaker model. On the fit data
  this rule would put every answerable item at loose and 12 of 14 negatives at none. No eval row has fewer than
  5 candidates (the report lists them: none), so the rule is guarded by tests. For 1, 2 and 4 chunks, even a
  cosine of 1.0 with any margin scores below strict, and an off-topic cosine scores none. One unrelated document
  of 1, 2, 4 or 5 chunks never grounds strict. The Day 16 case (one small document, the World Cup question)
  grounds none and is logged as a failed query.
- **Limit:** "never strict when off-topic" rests on off-topic cosines staying below 0.664 with gemini-embedding-001,
  measured on this corpus. A different embedding model or dimension needs a re-fit.

**Code (Checkpoint 5).** `confidence.py`: `RetrievalSignals` (+ `vector_candidates`), `signals_from`,
`combined_score`, `score_from_signals`, the fitted constants, `WEB_ONLY_CONFIDENCE = GROUNDING_LOOSE_MIN`; the old
`FORCED_WEB_CAP` / `WEB_RESCORE_*` / `WEB_CONFIDENCE_*` constants are gone. `hybrid_retrieve`: confidence =
`score_from_signals`; `_fuse` returns the fused list and `force_web` (3 web results instead of 2); after the
rerank, web chunks in the top 5 with documents below loose give exactly `WEB_ONLY_CONFIDENCE` and `web_only: true`
(payload, and the `retrieve` span's metadata with the signals). Concept maps: `WEB_MAP_CONFIDENCE`; the "N%
confident" badge (`MapListView.js`) and the viewer's Confidence (`ConceptMapViewer.js`) carry a tooltip, "How
likely your documents hold this topic", or for a web-only map "Built from web sources only: no documents were
searched, so this is a fixed value" (`utils/formatConfidence.js`, tests). CHANGELOG `[Unreleased]`: the
behaviour change and the maps' old scores. The retrieval eval reports the heuristic it replaced next to the
new score on the same retrieval (`eval/retrieval/legacy_confidence.py`). Two runs of `--config web` fetch
different Tavily results, so a single run has to show before and after. It reproduced all 61 old scores of
`2026-12-24-baseline-before-confidence` exactly. `test_round_trips` pins the score of its answered turn (the
fake embedder's cosines now score it below the failed-query line, which adds one INSERT).

**Retrieval eval, before → after** (`2026-12-24-baseline-{before,after}-confidence`, 0 calls): Hit@5 0.909 and
MRR@5 0.808 unchanged (identical served pages: the ranking is untouched). AUC hit vs miss **0.328 → 0.976**
(0.989 with the negatives). Bands (questions, Hit@5 rate): strict 25 (0.840) → 45 (1.000), loose 30 (0.967) →
9 (0.556), none 0 → 1 (0.000). Negatives strict / loose / none 0 / 4 / 2 → **0 / 0 / 6**. With the production
constants, golden_v1 gives AUC 0.967 / 0.989, strict 26 (all hits) and negatives 0 strict / 1 loose (gs-34
31.6) / 7 none (`2026-12-24-after-confidence-fit.md`).

**The after-runs (owner, 2026-12-24, eval key, commit e09f292).**

| Run | Result |
|---|---|
| Generation eval, 3 passes (`2026-12-24-generation-…-after-confidence-r3`, decision-grade) | **Absolute gate: pass.** Strict-band faithfulness 1.000 (n=43; before: Run B's golden strict 0.980, Day 24's generation 0.990), contradicted rate 0.005 (1 claim of 208: g-038, on 1 of 3 passes), full relevance on answerable 0.964. Negatives: 0 of 6 refused, all 6 none (before: 4 loose, 2 none). 33 new answers (grounding changed) + judge calls, about 303 requests |
| Golden after-check, 1 pass (`baseline-e09f292-after-confidence`, Langfuse experiment; screening) | AUC 0.967 (before 0.267), strict 26 / 26 hits, negatives 0 / 1 / 7 (before 2 / 4 / 2), **refusals 6 → 1** (gs-06, the B16 refusal rule; gs-09 now loose and answers), fabricated citations 1 → 0 (gs-40 now none, cites nothing), grounded faithfulness 0.966 (Run A 0.965), coverage 0.848 (0.815), gate pass (screening). Watch: two answerable items at none, one a hit (gs-28, the C2 follow-up gap: "how does it differ…"
retrieves weakly) and one gs-29's miss (correctly none, and it now answers); and the loose band's faithfulness is 0.833 on only 5 items, too few to read. About 68 requests |
| Web, 10 questions (`2026-12-24-web-after-confidence`) | All 10 strict, so Decision 9 never applied. Tavily worked: 18 embedding API calls for web chunks, web chunks in the top 5 of 3 questions (web share 0.18) |
| Web, the 6 negatives (`2026-12-24-web-negatives`, `--ids`, new) | All 6 none (5.5, 4.0, 1.4, 3.1, 6.4, 25.3). Web chunks in **0** top-5 slots, **0** embedding API calls: no web chunk was produced at all, so Decision 9 wasn't exercised |

**Why the negatives got no web chunk (investigated without a re-run).** Not a cache: the eval's web cache lives
in the process, and any new web chunk would have cost an embedding call (0 were made). Web search did run: config
`web` sets `web_search_enabled`, and the 10-question run with the same key used Tavily earlier in the day. That
leaves two causes the stored data cannot separate. Either Tavily raised (a quota or HTTP error), or every result
was dropped by the domain allowlist (or had no text). `hybrid_retrieve` caught **any** exception with `except
Exception`, logged nothing, and only marked an (untraced) span, and the eval writes no log file. The allowlist
explanation is implausible for "who won the 2022 football world cup" (n-02) and "explain photosynthesis in
plants" (n-04), where Tavily normally returns Wikipedia or .edu pages. So the likely cause is a swallowed Tavily
error, which is a silent failure in production too. **Fixed (an eval and observability bug):** the catch is now
`(*WEB_SEARCH_ERRORS, EmbeddingError)`, the same as the concept-map path. It logs `Web search failed (<class>)`,
and the payload carries `web_search: {ran, chunks, error}`. `WebSearchClient.search` logs "N results, M on the
domain allowlist" (counts only), and the retrieval eval reports failures and empty searches per run (test). The
re-run of the 6 negatives tells which cause it was.

**Re-run (owner, `2026-12-24-web-negatives-2`, commit 1c6cb59, clean): the guess above was wrong.** All 6 searched
(`ran: true`), **0 errors**, and 0 usable chunks each. So Tavily answered, and every result was dropped by the
domain allowlist (or had no text). The run's log has the "N results, M on the domain allowlist" lines if the
split matters. This is **expected behaviour, not a bug**: the fallback asks for 3 results, and the allowlist holds
6 domains (wikipedia.org, .edu, arxiv.org, stackexchange.com, stackoverflow.com, geeksforgeeks.org). For an
off-topic query ("hello how are you", the World Cup, photosynthesis) Tavily's top 3 are typically news, sport or
encyclopedia sites outside it. **In production, an off-topic question with no allowlisted web result grounds
none, and Decision 9 applies only when an allowlisted page ranks in the served top 5.** The rule's three cases
are unit-tested (`test_confidence.py`: web-only → exactly loose; no web chunks → the documents' score; strong
documents + web → the documents' score), and one live web-on check is on the owner's list. The logging fix stays:
the catch-all also hid real failures.

**Hardening before the merge (owner).** Production has web search on, so the narrowed catch must never turn a
Tavily failure into a failed chat turn. `WebSearchClient.search` now turns every failure it can meet into
`WEB_SEARCH_ERRORS`, at the client boundary, with no catch-all:
- tavily-python's own errors (its `TimeoutError` wraps requests' timeouts; 400 / 401 / 403 / 429 / 432 / 433);
- requests' `RequestException` (connection, SSL, a non-JSON body, 5xx via `raise_for_status`);
- the two the library leaks on a reply it doesn't expect, converted to a new `WebSearchError`: `TypeError`
  (a 1xx / 3xx status ends in `raise None`) and `AttributeError` (a JSON body that isn't an object);
- odd items are skipped (not a dict, no string URL), and non-string titles and contents become "".

The Redis web cache fails open: a read error is a miss and a write error is skipped. Render's shared 25 MB Key
Value can refuse a `SETEX` when full, which the catch-all used to hide. `tests/test_web_search_failures.py` runs
the real tavily-python client over a faked `requests.post`: 13 failure shapes, all a web-search error, and odd
items skipped. A chat on a document where Tavily raises a raw connection or read-timeout error still answers
from the document (SSE contract intact, local sources only), and logs `Web search failed (<class>)`. Suite 839 → 855.

## Plan

**Checkpoint 1 — Fresh calibration references (carried in), about 5 files**
- `eval/generation/calibrate.py`: a `--version v2` name (no overwrite of v1, which stays the Day 12 record)
- `eval/datasets/generation_calibration_v2.labels.jsonl` (+ the sheet, gitignored): the same 20 ids, fresh
  answers, Claude's blind labels → the owner adjudicates disagreements
- `eval/results/…-calibration-…-faith-v2-v2labels.md`: judge vs the new references
- Gemini: 20 answers (cached where the prompt is unchanged) + 2 passes × 40 judge calls ≈ 100 requests

**Checkpoint 2 — The golden set, about 6 files**
- `eval/golden/__init__.py`, `eval/golden/dataset.py`: schema `golden_v1.jsonl`: `id`, `type`
  (`single` / `conversation` / `opinion` / `negative`), `turns` (earlier `{user, assistant}` pairs + the
  final `question`), `mode`, `expected_points` (2–5 short strings), `relevant` (document, page), `scope`
  (`all` | `single_doc`), `notes`. Loader + validation against the corpus pages (reusing
  `problems_against_corpus`). Released versions are never edited.
- `eval/retrieval/corpus.py`: an optional eval project holding `test_doc1.pdf` for the `single_doc` scope
  (scope `all` still searches everything, so `retrieval_v1` results don't move, which I'll check)
- `eval/datasets/golden_v1.jsonl` (committed, like `retrieval_v1`) + a review sheet (gitignored) for the owner
- `tests/test_golden_dataset.py`

**Checkpoint 3 — Golden runner (local), about 6 files**
- `eval/generation/judge.py`: `cov-v1` coverage prompt + verdict schema
- `eval/golden/runner.py`: per item: `prepare_answer` with the scripted history and the item's mode + scope →
  answer → citations → faithfulness, relevance, coverage (× replicas) + the served-pass retrieval metrics
  (Hit@5, Recall@5, MRR@5) + confidence; aggregates by type; answers and verdicts cached like Day 12
- `eval/golden/__main__.py`: `python -m eval.golden run --config baseline [--replicas N] [--label]`
- `tests/test_golden_runner.py` (fake Gemini, fake judge)

**Checkpoint 4 — Langfuse dataset + experiments, about 6 files**
- Step 1 (gate for Decision 3): a one-item spike checking that pipeline spans nest under
  `experiment-item-run` in rag-dev. Report before going on.
- `core/tracing.py`: `Tracer.run_experiment(...)` (no-op on `NoopTracer`: runs the task locally and
  returns the results) + `sync_dataset(name, items)` (idempotent: item id = golden id, so a re-sync
  updates instead of duplicating), both `guarded` where they touch the network
- `eval/golden/experiment.py`: task = the Checkpoint 3 item runner; evaluators → scores `faithfulness`,
  `coverage`, `relevance` (categorical), `hit_at_5`, `recall_at_5`, `mrr_at_5`, `confidence`,
  `grounding` (categorical); the run name is `{config}-{commit}[-label]`; run metadata = config,
  commit, prompt versions, judge versions
- `eval/golden/__main__.py`: `sync` and `run --langfuse`
- `tests/test_tracing.py` / `tests/test_golden_experiment.py`: in-memory exporter, no network
- Verify: `baseline` and `vector_only` runs side by side in rag-dev (owner screenshot)

**Checkpoint 5 — Confidence replacement (B2), about 8 files**
- Step 1 (gate for Decision 7): `eval/retrieval/runner.py` records the raw signals per question; a new
  `eval/confidence_fit.py` reports the AUC of each signal on `retrieval_v1` and on the golden set. Report
  before going on.
- `retrieval/confidence.py`: the fitted coefficients + `score_from_signals()` + re-derived thresholds,
  each with the run it came from in a comment
- `retrieval/retrieval_service.py`: confidence from the raw signals. The keyword / example heuristic and the
  web rescore decide only the web result count. Same return shape.
- `tests/test_confidence.py`, `tests/test_retrieval_service.py` (or the existing equivalents): the World Cup
  / one-small-document case scores below loose; an exact hit scores strict
- Frontend: `MapListView.js` / `ConceptMapViewer.js` tooltip on "N% confident"; `MapListView.test.js`
- Web (Decision 9): `WEB_ONLY_CONFIDENCE` in `confidence.py`, the unit test on `hybrid_retrieve` with fake
  web chunks, `web_only` in the fusion/trace metadata, `--config web --limit 10` before and after
- `CHANGELOG.md` `[Unreleased]`: the confidence change + "maps made before this release keep their old score"
- Before / after: retrieval eval (AUC, bands, negatives), generation eval (the absolute gate), golden run

**Checkpoint 6 — Close-out**
- `## Outcome` in this brief, `docs/posts/` material logs, `docs/learning/ai-concepts.md`

New dependencies: **none** (logistic regression and AUC in plain Python, like `eval/retrieval/metrics.py`).

## UI integration

| Deliverable | UI |
|---|---|
| Golden set, runner, Langfuse experiments, relabelled calibration | backend-only (eval tooling, not in the image, no endpoint) |
| New confidence (same field, same 0–100 scale, new meaning) | Concept maps: "N% confident" on `MapListView.js` and `ConceptMapViewer.js` gets a tooltip, "How likely your documents hold this topic". There's no new loading, empty or error state (the value is always present on a map). Chat: grounding changes behaviour (refuses or answers more appropriately), no new control (Decision 8). |
| Grounding thresholds | backend behaviour only. No field changes, the SSE contract is unchanged. |

## Verification

- **Tests:** dataset validation (malformed items, unknown scope, a page not in the corpus), the runner with
  fakes (scripted history reaches `recent_messages`, mode and scope are honoured, replica aggregation), the
  tracer's experiment no-op path and its spans on the in-memory exporter, and the confidence function
  (monotone in cosine, the clamps, the Day 16 case). Whole suite + `ruff check .` + frontend tests/build.
- **Calibration:** judge vs v2 references, faithfulness agreement ≥ 0.85 and no contradicted-vs-supported
  flips, or I stop and report.
- **Golden:** a full local run on `baseline`, then `--langfuse` on `baseline` and `vector_only`: both runs
  in the rag-dev dataset view with per-item scores, and a low score opens its trace (owner screenshot).
- **Confidence, before → after:** on `retrieval_v1` and the golden set: AUC (target ≥ 0.7), Hit@5 per band
  (strict must be ≥ loose), negatives' grounding (target: none at strict, most at none). The generation eval
  absolute gate must still pass. Hit@5 / MRR@5 must not move (ranking is untouched).
- **Before example (Checkpoint 1, 2026-12-19, calibration v2 sample):** 3 of the 4 negatives in the sample got
  **loose**, not none: n-01 "hello how are you" (passages: four BCT pages holding only "=>" and a GRU title
  slide), n-02 "who won the 2022 football world cup" (DL title slides "MOVIE PREDICTION", "BACKWARD PASS"),
  n-04 "explain photosynthesis in plants" (BCT mining / module lists); only n-06 (self-attention) got none.
  After the replacement, n-01, n-02 and n-04 should score none. (n-04 also refused under loose, which the
  prompt allows to be answered from general knowledge.)
- **Checkpoint 5 after-check, golden items (from Run A):** gs-29 leaves strict (loose or none) and answers;
  gs-06 and gs-09 are reported (expected to stay strict and still refuse unless the strict-rule prompt change
  is approved); gs-33 and gs-36 leave strict; no item sits exactly on a threshold (`at_threshold` empty with
  web off); negatives mostly none. Grounded faithfulness and coverage don't drop beyond the 3-pass spread.
- **Live (owner):** the Day 16 repro: one small document + the World Cup question → not strict, logged to
  failed_queries. A covered question → strict.

## Risks & open questions

- **Gemini budget (eval key, 500 requests/day on Flash-Lite).** Calibration ≈ 100, a golden run ≈ 40 answers
  + 120 judge calls, a second config ≈ 160 more, and the before/after generation eval ≈ 180. That doesn't fit
  in one day. The caches make every re-run free, so the work may span two calendar days. The quota stop
  resumes.
- **Span nesting under `run_experiment`** (Decision 3) is unverified. `run_experiment` is async with a
  concurrency limit, and our tracer's spans rely on the OTel context. Checkpoint 4, step 1 checks it first.
- **Fitting on 61 items with 6 negatives and 5 misses is thin.** The held-out golden set (8 negatives) is the
  real check, and the coefficients must be re-fitted when a reranker lands (Day 28 changes the signals).
- **Behaviour change in production:** more answers will become "none" or "loose" for users with few
  documents, and more questions will reach `failed_queries`. That is intended, but it reaches users at the
  next release. Release notes should say so.
- **The keyword / example heuristic** stays for web result counts only. Removing it entirely is a separate
  measurement (with `--config web`).
- **Concept maps** reuse the same score, so stored maps keep their old confidence (snapshots). New maps get
  the new one, and a list can mix both meanings. **Answered (owner):** acceptable, no new field; the tooltip +
  a release-notes line (Decision 10).
- **Langfuse units:** about 1,000 a run. Fine for Hobby, but don't loop runs.
- Stop points kept (owner): Checkpoint 4 step 1 (span nesting) and Checkpoint 5 step 1 (AUC < 0.7), each
  reported with its numbers.

## Outcome

Day 26 ran 2026-12-19 → 2026-12-24 on `feature/day26-e3-golden-set`, PR #43 (draft, into `develop`), 9 commits
(`44cbb97` … `3349b9a`). E3's golden set and Langfuse experiments are done; B2's open half (validate or replace
the confidence) is done by replacement. Details per checkpoint are in the Decisions section above.

**Files, by checkpoint**
- **1 (calibration v2):** `eval/generation/calibrate.py` (sets, `--replicas`, `render`), `eval/generation/metrics.py`
  (majority, median, `DECISION_REPLICAS`), `eval/datasets/generation_calibration_v2.labels.jsonl`, the calibration
  reports, `tests/test_generation_eval.py`.
- **2 (golden set):** `eval/golden/{__init__,dataset,__main__}.py`, `eval/datasets/golden_v1.jsonl`,
  `eval/retrieval/corpus.py` (single-doc project), `tests/test_golden_dataset.py`.
- **3 (runner):** `eval/golden/runner.py`, `eval/generation/judge.py` (cov-v1, history as support),
  `eval/generation/citations.py` (web citation without web results = fabricated), `eval/generation/runner.py`
  (`--replicas`), `tests/test_golden_runner.py`; Run A / Run B reports.
- **4 (Langfuse):** `app/core/tracing.py` (`sync_dataset`, `run_experiment`), `eval/golden/experiment.py`,
  drill-down spans in the golden runner, `eval_generation` as a plain span, the dirty check in
  `eval/retrieval/runner.py`, `docs/runbooks/deploy.md` (Dashboards), `tests/test_golden_experiment.py`; the baseline
  and vector_only reports.
- **5 (confidence):** `app/retrieval/confidence.py` (signals, fits, `combined_score`, `WEB_ONLY_CONFIDENCE`),
  `app/retrieval/retrieval_service.py` (score from signals, `_fuse`, the Decision 9 rule, web failures logged and
  recorded), `app/retrieval/context_assembly.py` (signals, `web_only` in the trace),
  `app/retrieval/concept_map_retriever.py` (`WEB_MAP_CONFIDENCE`), `app/retrieval/web/search_client.py`
  (allowlist counts logged), `eval/confidence_fit.py`, `eval/retrieval/legacy_confidence.py`,
  `eval/retrieval/{runner,__main__}.py` (signals, legacy score, web step, `--ids`); frontend
  `utils/formatConfidence.js`, `components/MapListView.js`, `components/ConceptMapViewer.js`,
  `components/MapListView.test.js`; tests `test_confidence.py` (rewritten), `test_answer_preparation.py`,
  `test_generation_eval.py`, `test_round_trips.py`, `test_feedback_scores.py`; `CHANGELOG.md` `[Unreleased]`;
  `CLAUDE.md` (owner's "Planned external skills", unchanged); the confidence and after-run reports.

**Checks:** backend suite 768 → 839 passed (Postgres, local); ruff clean; frontend 154 → 159 tests, build compiles;
CI green on every pushed commit (on `3349b9a` see the PR). Evals: calibration v2 (trusted), golden Run A / Run B,
two Langfuse experiments plus the after-run, retrieval eval before/after (0 calls), generation gate 3 passes
(pass), web 10 questions and the 6 negatives.

**UI integration**

| Backend change | Frontend | What the user sees |
|---|---|---|
| Confidence is a fitted probability (same field, same 0–100 scale) | `MapListView.js`, `ConceptMapViewer.js`, `utils/formatConfidence.js` | "N% confident" on a map card and the viewer's Confidence carry a tooltip: "How likely your documents hold this topic", or for a web-only map "Built from web sources only: no documents were searched, so this is a fixed value". No new loading / empty / error state (the value is always present). |
| Grounding bands from the new score; web-only → loose | none (Decision 8A) | Chat behaviour: off-topic questions answer from general knowledge instead of refusing; SSE contract unchanged |
| Golden set, runner, judge, experiments, `confidence_fit`, legacy score, `web_search` / `signals` / `web_only` in payloads and traces | backend-only | Eval tooling and trace metadata, not in the image's API responses |

**Before / after (tracker Notes, B2 and E3):** confidence AUC golden 0.267 → 0.967 (0.989 with negatives),
retrieval_v1 0.328 → 0.976; strict band Hit@5 rate 0.84 → 1.00; negatives strict golden 2 → 0, retrieval_v1
loose/none 4/2 → 0/6; golden refusals 6 → 1; fabricated citations 1 → 0; Hit@5 / MRR@5 unchanged (0.909 /
0.808). Generation gate (3 passes): strict faithfulness 1.000 (n=43), contradicted 0.005, full relevance 0.964.
Golden baseline (Run B, 3 passes): grounded faithfulness 0.983, coverage 0.815. Calibration v2: faithfulness
agreement 0.85 (κ 0.72).

**Deferred or open**
- **Decision 9 live check:** the rule is covered by unit tests (web-only → exactly loose; no web → the
  documents' score; strong documents + web → the documents' score; a failed search is logged and recorded),
  but no eval run has exercised it. Re-run the 6 negatives with the fixed logging (owner command), and check
  it once live on the next web-on environment.
- **B16** (strict refusal rule, invented web citations): tracked, not today. gs-06 is the one golden refusal left.
- **golden_v2 notes:** the negatives' point 1 / 2 overlap; split gs-24 point 3.
- **C2:** follow-up questions retrieve weakly (gs-28 at none, gs-29's miss).
- **Re-fit on Day 28** (reranker): the coefficients are provisional (5 misses + 6 negatives).
- The empty `golden-v1-spike` dataset in rag-dev (the SDK can't delete a dataset).
