# Day 25 — Prompt management, structured logs and dashboards
Date: 2026-12-14 · Phase 8 — Observability with Langfuse · Items: none (follows O1 / CO4)
Branch: feature/day25-prompts-dashboards

> Reminder: **Render hours check is due Monday 2026-12-15** (Current Status). Not part of today.
> Day 24 carry-over, confirmed by the owner 2026-12-14: staging smoke run 49094212201 PASSED on commit
> `ff0d90d` (schema at revision `7987fdd4542d`): "health ok, commit ff0d90d, tracing on". No price entry
> needed in `rag-staging`: Langfuse's maintained `gemini-3.5-flash-lite` definition (pattern
> `(?i)^(google(ai)?/)?(gemini-3.5-flash-lite)$`) already prices `input`, `input_cached_tokens`, `output`,
> `output_reasoning_tokens` at $0.30 / $0.03 / $2.50 per 1M (matches rag-dev's $0.00078 for 859 in / 209
> out). deploy.md's v0.5.0 step and the Day 24 record are corrected in checkpoint 1.

## Approval (2026-12-14)

Decisions 1A, 3A, 4A, 5A approved. Decision 2 changed to **B** (reasoning under Decision 2). Relabel
check: uppercase topics on `rag-dev`, reverted after. Additions required by the owner:
1. **Governance** — the repo copy is the source of truth. `scripts/sync_prompts.py` pushes committed
   prompts and is the **only** thing that sets the `production` label; it prints prompt, version and git
   commit. UI edits go only on non-production labels, for experiments. A prompt change that reaches
   production must have passed the generation eval as on Day 24. Written into the runbook (checkpoint 4).
2. **Caching** — a Langfuse-served `chat-answer` keeps the system instruction constant; per-turn values
   only in the final user turn. Test: the compiled system instruction is identical across turns, grounding
   levels and modes, also when it comes from a (fake) Langfuse version (checkpoint 3).
3. **G8 in JSON logs** — redaction applies to the JSON output; test that a token and an email in a message
   are redacted in the JSON line (checkpoint 1). Note: today's G8 filter redacts JWTs and `*token=`
   parameters, not emails (emails are masked only in traces, `core/tracing.py`). Adding email redaction to
   the log filter is the smallest change that makes this test true; it applies to text logs too.
4. **Eval provenance** — the eval renders the repo copies and records prompt name + version (`repo`) in
   its results meta (checkpoint 3).

## Scope

1. **Prompts in Langfuse prompt management.** The chat answer prompt (system instruction + grounding
   directives + answer modes), the topic classifier, the concept extractor and the quiz prompts become
   versioned Langfuse prompts with `production` / `staging` labels. Local copies in the repo keep the app
   working when Langfuse is unreachable, slow, or serves a broken version.
2. **Generations linked to prompt versions**, so Langfuse can compare latency, tokens, cost and scores
   (thumbs, `failed_query`) per version.
3. **Request-ID middleware** — *already done* (Day 7, `core/request_id.py`). What is left: **JSON logs**
   carrying `request_id` and `trace_id`, and the request id on the trace (Day 23's docstring says traces
   carry it; they don't — no `request_id` anywhere under `services/` or `core/tracing.py`).
4. **Dashboards** in Langfuse: latency p50/p95, error rate, cost per day (notional), thumbs-up ratio. Built
   by the owner in the Langfuse UI from a spec in the runbook (there is no API to create them).
5. **Verify:** moving a label in Langfuse changes behaviour without a deploy, after the cache TTL.

Not in scope: `generate_followups` / `verify_answer` (no callers; G2 owns `verify_answer`), the eval
judge's prompts (the eval must measure the repo, not whatever Langfuse serves), quiz tracing beyond what
linking needs (Decision 4).

## Current behavior

- **Prompts are Python strings in four places.** `generation/llm_client.py:20` `SYSTEM_INSTRUCTION`,
  `:45` `GROUNDING_DIRECTIVES`, `:130` `_mode_instructions`, `:151` `_turn_rules` (CO4 shape: one constant
  system instruction + per-turn rules last). `generation/topic_classifier.py:30` (f-string with the query).
  `generation/concept_extractor.py:118` `_build_extraction_prompt` (topic, numbered context, limits, a JSON
  schema with literal braces). `services/quiz_service.py:44` `build_quiz_prompt` (two format variants) and
  `:101` `build_project_quiz_prompt` (source rules, `NOT_COVERED`, fenced passages). Changing any wording
  needs a PR, CI and a deploy (release.yml for production).
- **Code depends on exact strings in them.** `STRICT_REFUSAL` (pinned by `test_answer_preparation.py`),
  `NOT_COVERED` (`quiz_service.py:185` checks the reply), the concept JSON keys (`off_topic`, `source_ids`,
  parsed in `concept_extractor.py`), the quiz line format (parsed by `QuizDisplay.js`).
- **Generation spans exist but carry no prompt.** `chat_pipeline.py:441` (`generation`),
  `:282` (`topic_tagging`), `concept_map_service.py:145` (`extract_concepts`); the quiz has no trace
  (dropped Day 23). `_LangfuseSpan.child` / `LangfuseTracer._current` (`core/tracing.py:526`, `:569`) pass no
  `prompt=`.
- **Logs are text.** `core/logging.py:115`: `asctime - level - name - [request_id] - message`, on a
  rotating file and the console (Render keeps the console). No trace id. uvicorn's own handlers keep
  uvicorn's format (`install_log_redaction` only adds filters to them).
- **Request id.** `RequestIdMiddleware` (`core/request_id.py:35`, outermost, pure ASGI) sets a ContextVar
  for the whole request including the SSE stream; `X-Request-ID` echoed. Traces never record it.
- **Dashboards.** None. Day 24 added usage + notional cost and the `user_feedback` / `failed_query` scores;
  nothing charts them.

## Why it matters

1. **Prompts.** A wording fix (say the strict refusal is too abrupt) today means branch → PR → CI → merge →
   release → deploy, and there is no record tying an answer to the wording that produced it beyond the git
   commit in `release`. Rolling back a bad wording is another deploy.
2. **Linking.** Without the link, "did v3 of the answer prompt get more thumbs-down than v2?" can't be
   asked; Day 24's scores sit on traces that don't say which prompt they used.
3. **Logs.** A user reports an error at 14:02. Render's log view is plain text search; the line that says
   `Streaming LLM call failed` can be found, but not joined to its Langfuse trace (no trace id), and a
   multi-line or comma-laden message can't be filtered by field. JSON with `request_id` + `trace_id` turns
   "find the trace for this log line" into a copy-paste.
4. **Dashboards.** Today, answering "is p95 latency worse since the release?" or "what does a day of chat
   cost?" means opening traces one by one.
5. **Verify.** If a label move doesn't take effect, prompt management is decoration.

## The concept

**Prompt management.** Prompts are configuration that changes more often than code and is tuned by
looking at outputs, so production LLM systems keep them in a registry: each save is an immutable
*version*; *labels* (`production`, `staging`, `latest`) are movable pointers to a version. The app asks
for "the `production` version of `chat-answer`", so promoting or rolling back is a label move, not a
deploy. The SDK caches prompts in process (Langfuse: 60 s TTL by default) and refreshes stale entries in a
background thread (stale-while-revalidate), so after the first fetch a lookup costs no network round trip.
Pitfalls, each handled below:
- **Cold start blocks.** The very first `get_prompt` for a name, with nothing cached, is a synchronous
  HTTP call (5 s timeout, retries). On a chat path that is user-visible latency.
- **Outage behaviour.** If that fetch fails and a fallback is given, the SDK returns the fallback but
  caches nothing, so every later request tries the network again and waits for the timeout. A registry
  needs its own "Langfuse is down, don't ask again for a while" memory.
- **Contracts.** Code parses what a prompt makes the model emit (the refusal sentence, `NOT_COVERED`, the
  JSON schema, the quiz format). A version edited in a web UI can silently break a parser. Treat a
  fetched prompt as untrusted input: validate it against what the code needs, fall back if it fails.
- **Drift.** Once Langfuse serves a prompt, editing the repo copy changes nothing in production until the
  Langfuse version changes too. A sync step and a "served version differs from the repo copy" signal keep
  the two honest.
- **Templating and injection.** Langfuse templates use `{{variable}}`. Substitution must be single-pass
  (user text containing `{{context}}` must not expand) and user content should be data in the final user
  turn, never in the system instruction (G5, unchanged).
- **Caching interplay (CO4).** The system instruction is the cacheable prefix. A label move changes it
  once; Gemini's implicit cache warms again on the next turns. Fine — but never template per-turn values
  into it.
- **Evals.** An eval that fetched prompts from a registry would measure whatever the label points at
  today. Ours renders the repo copies, so a result belongs to a commit.

**Linking generations to prompts.** Langfuse stores `prompt.name` + `prompt.version` on a generation
observation; the prompt's page then shows per-version metrics (latency, tokens, cost, scores of the traces
those generations belong to). The SDK never links a fallback prompt (`is_fallback`), which is right: a
local copy is not a Langfuse version.

**Structured logging.** One JSON object per line (`ts`, `level`, `logger`, `message`, `request_id`,
`trace_id`, and `exc_type` when there is an exception) can be parsed and filtered by field, by Render's
log stream, `jq`, or a future log store. Correlation ids are the join keys: `request_id` ties together
every line of one HTTP request (and the client's `X-Request-ID`), `trace_id` ties a line to its Langfuse
trace. Pitfalls: (1) context propagation — Python's `contextvars` are copied into each threadpool call, so
a value *set* inside one step of a streaming response is gone in the next; a mutable per-request holder set
once at the top solves it, because every copy points at the same holder object; (2) never log secrets in
fields either (the G8 redaction filter must run before formatting); (3) keep messages human-readable — JSON
is for machines, so local dev keeps the text format.

**Dashboards and the four golden signals.** Latency (p50 and p95 — the mean hides the slow tail),
traffic, errors (rate, not count) and saturation; for LLM apps add cost and a quality signal (thumbs-up
ratio). Pitfall: a ratio over a handful of events is noise; show the count next to it.

## Decisions

### 1. How the chat prompt is split into Langfuse prompts
- **A — One `chat-answer` prompt:** its text is the system instruction; its `config` JSON holds the turn
  rules (header, the three grounding directives, the three answer modes, the closing line). One version
  covers all chat wording, so each chat generation links to exactly the prompt that shaped it; editing a
  mode means editing JSON in the config field, which is less pleasant in the UI.
- **B — Separate prompts** (`chat-system`, `chat-turn-rules`, `chat-modes`): each editable as plain text,
  but a generation links to one prompt only, so per-version comparison would cover only part of what the
  model saw.
- **Recommendation:** A. "Compare scores per version" (bullet 2) only means something if the version
  identifies all the wording.

### 2. Which label each environment reads
- **A — `LANGFUSE_PROMPT_LABEL` setting:** default `production`; staging (`render.yaml`) reads `staging`.
  Each environment's Langfuse project holds its own copies (separate projects since Day 23); a candidate is
  labelled `staging` in `rag-staging`, checked there, then synced to `rag-prod` as `production` at a release.
- **B — Every environment reads `production`** in its own project; the `staging` label exists only as a
  marker. Simpler, but then "staging" means nothing to the running app.
- **Recommendation:** A. It is what the timeline's two labels are for, and a dev shell can point at
  `staging` to try a candidate locally.
- **Owner decision: B.** A doesn't survive the owner's point: the three Langfuse projects already separate
  environments, so a `staging` label inside `rag-staging` only duplicates what the project says, and with
  the governance rule (only the sync script sets `production`) it would be a second label to keep in step.
  Kept from A, as the experiment path: the setting `LANGFUSE_PROMPT_LABEL` stays, default `production`,
  set on **no** deployed service (`render.yaml` unchanged). Only a dev shell overrides it (e.g.
  `experiment`) to try a UI-edited version, which is also how the relabel check runs without touching
  `production`: `rag-dev` reads `experiment`, the owner moves `experiment` from v1 to the uppercase v2 in
  the UI, behaviour changes without a restart, then moves it back.

### 3. What happens when Langfuse is slow, down, or serves a broken prompt
- **A — Never block a request; validate; local copy otherwise.** A registry warms every prompt in a
  background thread at startup; until a name is cached, and whenever Langfuse failed in the last 60 s, the
  request uses the repo copy. A fetched version must pass the prompt's contract (required `{{variables}}`,
  required literals such as `STRICT_REFUSAL` / `NOT_COVERED` / `"off_topic"`, required config keys) or it is
  rejected (WARNING once per name+version) and the repo copy is used. Spans record `prompt_source`
  (`langfuse` / `local`) and, if rejected, why.
- **B — The SDK's own fallback:** `get_prompt(..., fallback=local)` on the request path. Fewer lines, but
  the first request per prompt per process waits on the network, an outage costs every request the fetch
  timeout, and a broken version reaches the model.
- **Recommendation:** A. The chat's latency and correctness can't depend on a third-party API answering.
  Cost: the first requests after a deploy use the repo copy (unlinked) for a second or two.

### 4. The quiz
- **A — Manage the quiz prompts and give the quiz a minimal trace:** a `quiz` root with one `generation`
  span (model, usage, counts, linked prompt; content-switched like the rest), so its version link exists.
- **B — Manage the quiz prompts without a trace:** the wording is editable, but nothing links a quiz to a
  version (Day 23 dropped quiz tracing; Day 46 rebuilds quizzes).
- **Recommendation:** A — two spans, and the timeline names the quiz among the prompts whose versions should
  be comparable. ~3 units per quiz on the Hobby plan.

### 5. Log format switch
- **A — `LOG_FORMAT` = `text` | `json`:** default `text` (venv, readable); the Dockerfile sets `json`, so
  Render (staging and production) and compose get JSON with no dashboard step. Applied to our handlers and
  to uvicorn's (`uvicorn`, `uvicorn.error`, `uvicorn.access`), so Render's stream is uniformly JSON.
- **B — JSON everywhere:** one path, but reading the dev console gets worse for no benefit.
- **Recommendation:** A. Formatter written with the standard library (`json`), no new dependency.

## Plan

No new dependencies (langfuse 5.3.0 already has prompt management; JSON logging is stdlib).

### Checkpoint 1 — structured logs + request id on traces (≈ 8 file operations)
- `backend/app/core/request_id.py`: a per-request `RequestContext` holder (`request_id`, `trace_id`) in the
  ContextVar, set once by the middleware; `set_trace_id()` writes into the holder (survives the SSE
  generator's thread hops); `current_request_id()` unchanged for callers.
- `backend/app/core/logging.py`: `RequestIdFilter` also stamps `trace_id` (`-` outside a trace);
  `JsonLogFormatter` (`ts` ISO-8601 UTC, `level`, `logger`, `message`, `request_id`, `trace_id`, `exc_type`
  only — never the traceback text in JSON, same rule as spans); `setup_logging` picks the format from
  settings and applies it to uvicorn's handlers too; redaction still runs first (it is a filter).
- `backend/app/core/config.py` + `.env.example`: `LOG_FORMAT` (`text`|`json`, validated).
- `Dockerfile`: `ENV LOG_FORMAT=json`.
- `backend/app/core/tracing.py`: when a trace root starts, record its trace id in the request holder; every
  trace gets `request_id` in its trace metadata (in `trace_attributes`, so all three roots get it).
- Tests: `tests/test_logging.py` (extend or new `test_json_logs.py`): JSON shape, redaction still applied,
  trace id visible on a line logged from a later stream step, `-` outside requests; a tracing test that the
  root carries `request_id`; **G8 in JSON** (approval 3): a JWT, a `token=` parameter and an email in a
  message come out redacted in the JSON line (email redaction added to `redact_secrets`).
- Docs fix (owner, 2026-12-14): `docs/runbooks/deploy.md` v0.5.0 step → "confirm Langfuse's built-in
  `gemini-3.5-flash-lite` definition covers the four usage keys"; a dated note in `docs/briefs/day24.md`.

### Checkpoint 2 — the prompt registry (≈ 7 file operations)
- `backend/app/core/prompts.py` (new): `PromptSpec` (name, type text, repo copy, variables, required
  literals, required config keys), `render()` (single-pass `{{var}}`, only declared variables),
  `ResolvedPrompt` (text, config, version or None, `source`, opaque link handle), `PromptRegistry`
  (background warm-up, 60 s failure back-off, contract check, warn-once, drift flag = served text ≠ repo
  copy), `LocalPrompts` (repo copies only — tests, eval, scripts).
- `backend/app/core/tracing.py`: `Tracer.fetch_prompt(name, label, ttl)` (Langfuse: `get_prompt` guarded,
  returns raw text + config + version + handle; Noop: None); `prompt=` on `span` / `child` / `child_span`,
  passed to the SDK only for a Langfuse-sourced prompt.
- `backend/app/core/config.py` + `.env.example`: `LANGFUSE_PROMPT_LABEL` (default `production`, set on no
  deployed service — Decision 2B; a dev shell's experiment label), `LANGFUSE_PROMPT_CACHE_TTL` (default 60 s).
- `backend/app/generation/prompt_specs.py` (new): the five specs with today's text moved verbatim —
  `chat-answer` (+ config), `topic-classifier`, `concept-extractor`, `quiz` (+ config: difficulty texts, the
  two format blocks), `quiz-project-rules`.
- Tests: `tests/test_prompts.py` — render is single-pass, contract rejects (missing variable / literal /
  config key), back-off, never blocks (fake tracer with a slow fetch), drift flag, Noop tracer → local.

### Checkpoint 3 — wire prompts into the four call sites + linking (≈ 9 file operations)
- `generation/llm_client.py`, `topic_classifier.py`, `concept_extractor.py`, `services/quiz_service.py`:
  take the registry (constructor / argument), build from the resolved prompt; constants that code checks
  (`STRICT_REFUSAL`, `NOT_COVERED`, `TURN_RULES_HEADER`) stay in code as the contract.
- `services/chat_pipeline.py`, `concept_map_service.py`, `api/routes/quiz.py` (+ quiz trace, Decision 4):
  generation spans get `prompt=` and metadata `prompt_name`, `prompt_version`, `prompt_source`.
- `services/container.py` + `main.py` lifespan: one registry, warm-up started after `build_services()`.
- `eval/` constructors: `LocalPrompts` (explicit); results meta (JSON + Markdown header) records each
  prompt's name and version `repo` (approval 4).
- **Caching test** (approval 2): with a fake Langfuse-served `chat-answer`, the system instruction is one
  string across history lengths, all grounding levels and all modes, and equals the served text; per-turn
  values appear only in the final user turn.
- **Guarantee:** with repo copies, every prompt is byte-identical to today's — the existing pinned tests
  (`test_answer_preparation.py`, `test_llm_modes.py`, quiz / concept tests) pass unchanged, plus one test per
  prompt comparing against a frozen copy of today's output.

### Checkpoint 4 — sync script, runbook, owner steps (≈ 4 file operations)
- `backend/scripts/sync_prompts.py` (new): for the project whose keys the shell has, compare each repo copy
  with the version under the label; dry run lists `same` / `differs` / `missing`; `--apply` creates a new
  version labelled `production` (commit message = git short sha); prints prompt, version and commit for each
  change. Refuses a dirty working tree for the prompt module (only committed text is pushed). Never prints
  keys. It is the only thing that sets `production` (approval 1).
- `docs/runbooks/deploy.md`: "Prompts" — governance (repo = source of truth; production only via the sync
  script; UI edits only on non-production labels; a prompt change reaching production must pass the
  generation eval as on Day 24), the flow (edit in repo → eval → PR → merge → sync each project; rollback =
  revert commit + sync, or in an emergency move `production` back to the previous version and record it),
  drift warning meaning; "Logs" (fields,
  finding a trace from a log line), "Dashboards" (the widget spec below), release checklist line.
- Owner steps (pasted output before I treat them as done): sync `rag-dev` (+ `rag-staging` after merge);
  add label `experiment` to `topic-classifier` v1 in `rag-dev`; the relabel verify; build the dashboard in `rag-dev` (and `rag-staging`).

Dashboard spec (one "Operations" dashboard per project):
| Widget | Source | Measure | Filter / breakdown |
|---|---|---|---|
| Latency p50 / p95 | Traces | latency p50, p95, by day | name = `chat` |
| Time to first token p50 / p95 | Observations | time-to-first-token | name = `generation` |
| Error rate | Traces | count, by level, by day (ERROR ÷ total, with the counts shown) | name = `chat` |
| Cost per day (notional) | Observations | total cost, by day | type = generation |
| Thumbs-up ratio | Scores | average of `user_feedback` (0/1), by day, + count | — |
| Per prompt version | Prompts page → Metrics (built in) | latency, tokens, cost, scores per version | — |

### Checkpoint 5 — close-out
Outcome, post 04 + post 9 material, learning notes; owner updates tracker / Current Status.

## UI integration

Backend-only — no user-visible change. Prompt management, structured logs and dashboards are operator
tooling (Langfuse UI, Render logs). No endpoint, response field, status or flag changes; the `X-Request-ID`
header already exists. The quiz trace (Decision 4) adds nothing to the response. A prompt edited in
Langfuse changes answers, but through the same screens. One user-visible consequence to state honestly: a
bad wording can now reach users without a PR, which is why the contract check exists.

## Verification

- Checkpoint tests above; whole suite on `rag_test` (657 today); `ruff check .`; `alembic check` unaffected
  (no schema change).
- **Byte-identical prompts** with repo copies (tests) ⇒ no eval re-run needed; the retrieval eval and
  generation eval caches key on the prompt, so a spot run `--ids g-001,h-01,n-01 --label day25-smoke` must
  be 100 % cache hits (0 Gemini calls) — that proves it on the eval path too.
- **Local live check** (dev, web search off, `rag-dev` keys): after `sync_prompts --apply`,
  a chat turn's `generation` span shows `chat-answer` v1 linked, `prompt_source: langfuse`; Docker logs are
  JSON with matching `request_id` (= response header) and `trace_id` (= the trace's id).
- **Relabel verify (timeline):** the dev shell runs with `LANGFUSE_PROMPT_LABEL=experiment`. In `rag-dev`,
  create `topic-classifier` v2 asking for the category in UPPERCASE and move `experiment` to it (never
  `production`); within ≤ 60 s (TTL) + one refresh, a new chat's sidebar topic is uppercase and its
  `topic_tagging` span links v2 — no restart. Move `experiment` back to v1; confirm v1 returns.
- **Outage check:** wrong `LANGFUSE_HOST` port in a local shell → app starts, chat answers with
  `prompt_source: local`, one WARNING per name, no added latency (turn time within noise of a normal turn).
- **Broken version check:** a `chat-answer` version without the refusal sentence, labelled `experiment` in `rag-dev` →
  rejected, local copy used, WARNING names the version. Relabel back.
- Staging after merge: smoke PASSED, `rag-staging` synced (`production`), one trace linked.

## Risks & open questions

- **Units on Langfuse Hobby (50K/month, shared) — answered 2026-12-15 (owner's checkpoint 3 question):
  prompt fetches are not units.** Langfuse's billable-units page defines "`Units` = `Traces` + `Observations` +
  `Scores` + `Facet results`" (https://langfuse.com/docs/administration/billable-units), and the pricing page's
  feature table lists "Prompt fetching | Unlimited" on Hobby (https://langfuse.com/pricing). The API limits
  page gives prompt GETs their own bucket with "No limit" on every plan, separate from the General API's 30
  req/min on Hobby (https://langfuse.com/faq/all/api-limits). So 5 prompts every 60 s (≈ 7,200 fetches a day
  per instance) costs no units and hits no rate limit: **the 60 s TTL stays** for deployed services. The docs
  don't say in so many words that fetches are excluded; it follows from the unit definition and the
  "Unlimited" row. Confirm once on the `rag-dev` usage page after checkpoint 4's live check (units should
  grow only with traces). The quiz trace adds units: root + generation (+ the retrieval spans of a project
  quiz) per quiz.
- **Drift.** After syncing, repo edits to a prompt don't reach production until synced. Mitigated by the
  `differs` flag on spans and the sync script's dry run in the release checklist; still a new manual step.
- **Production stays untraced until v0.5.0 (Day 32)** — so production keeps using the repo copies until
  then (no keys → Noop → local). Nothing changes there today.
- **Who can change prompts.** Anyone with access to the Langfuse project can now change what the model is
  told, with no CI. Today that's only the owner; the contract check limits damage but can't judge wording.
- **uvicorn access log in JSON.** Applying our formatter to uvicorn's handlers relies on uvicorn having
  configured logging before `app.main` is imported (true today; `install_log_redaction` already relies on
  it). The redundant access line stays (our `REQ …` line duplicates it); dropping one is out of scope.
- **First requests after a deploy** use repo copies until the warm-up finishes (≈ 1 s); those generations
  are unlinked. Accepted (Decision 3).
- Open question: is `topic-classifier` UPPERCASE a fine visible marker for the relabel verify, or would you
  prefer a change to `chat-answer` (e.g. a fixed sign-off line)?

## Owner steps (checkpoint 4)

Rules for every step: one command per line, run from the repo root unless a step says otherwise. Langfuse
keys come only from `.env` (`rag-dev`) or from hidden prompts (`rag-staging`, after the merge); the
backend of steps 2–4 runs on the eval Gemini key from a hidden prompt, never `.env`'s production key;
never paste a key anywhere. Everything the steps ask you to paste back holds no secret: project and prompt
names, versions, ids, timings, one JSON log line whose message is a path.

Before step 1, nothing else is needed: `.env` already has the `rag-dev` keys (Day 23).

### Step 1 — sync `rag-dev` (terminal 2)
```powershell
.\venv\Scripts\Activate.ps1
cd backend
python -m scripts.sync_prompts
python -m scripts.sync_prompts --apply
python -m scripts.sync_prompts
cd ..
```
Expected: the first run says `Langfuse project rag-dev …`, five `missing` lines and `Dry run: 5 to push`;
`--apply` prints five `… -> created v1, labelled production, from commit <sha>`; the last run, five
`unchanged (production v1 is the repo copy)`.
**Paste back:** the output of all three runs.

### Step 2 — one chat on the synced prompts, JSON logs (terminal 1, then terminal 2)
Terminal 1:
```powershell
docker compose up -d postgres redis
docker compose up -d --no-deps frontend
docker compose stop backend
.\venv\Scripts\Activate.ps1
$env:WEB_SEARCH_ENABLED = "false"
$env:LOG_FORMAT = "json"
$k = Read-Host "EVAL Gemini key" -AsSecureString
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", $k).Password
Remove-Variable k
cd backend
uvicorn app.main:app --port 8000
```
The backend runs on the **eval project's** Gemini key, typed into a hidden prompt for this shell only:
local checks never use `.env`'s production key (owner's correction, 2026-12-15; a real environment
variable wins over `.env`). Steps 3–4 reuse this shell, so the key stays set until step 4d removes it.
Wait for the JSON line with `Application startup complete`. In the browser (http://localhost:3000): log in
with the Day 24 live-check account, open a **new chat**, ask one question about `DL_Unit5_RNN.pdf`, wait
for the answer.

Terminal 2:
```powershell
cd backend
python -m scripts.langfuse_check --last-trace
cd ..
```
Expected: the tree's `topic_tagging` line ends `| prompt topic-classifier v1`, the `generation` line ends
`| prompt chat-answer v1`, and the first line ends `trace id <32 hex>`.
**Paste back:**
- terminal 2's output;
- from terminal 1, the one JSON line whose `message` starts with `REQ GET /chat/stream` (its `trace_id`
  must equal the trace id above);
- `prompt warnings in terminal 1: none` — or every terminal-1 line whose message starts with `Prompt `.

Leave uvicorn running.

### Step 3 — relabel without a deploy: uppercase topics on `rag-dev`
3a. Langfuse → `rag-dev` → Prompts → `topic-classifier` → version 1 → add the label `experiment` (keep
`production` on it).

3b. Terminal 1: stop uvicorn with Ctrl+C, then:
```powershell
$env:LANGFUSE_PROMPT_LABEL = "experiment"
$env:LANGFUSE_PROMPT_CACHE_TTL = "5"
uvicorn app.main:app --port 8000
```
Expected at startup: four WARNING lines `Prompt chat-answer / concept-extractor / quiz / quiz-project-rules
has no version labelled experiment …` (only `topic-classifier` has that label; the others serve their repo
copies). That is also the live check of "one warning per prompt".

3c. Browser: a **new chat**, ask "What is gradient descent?". The sidebar topic tag is in normal case
(e.g. `Machine Learning`).

3d. Langfuse → `topic-classifier` → **New version**: keep the text, and in the `Rules:` list add one line
after `- Be specific but concise`:
`- Write the category name in UPPERCASE letters`
Labels for the new version: **never `production`** (if the dialog has a "production" checkbox, leave it
unticked). Save: it becomes version 2. Then open version 2 and add the label `experiment` (if the dialog
already let you set it, skip this); the label moves off version 1.

3e. Wait 15 seconds. Browser: a **new chat**, ask "What is backpropagation?". If its tag is still in
normal case, open **one more new chat** and ask "What is a hash table?": the first request after the TTL
starts the background refresh and is answered with the old version (stale-while-revalidate). The tag is
now UPPERCASE (e.g. `DEEP LEARNING`). No restart, no deploy.

3f. Terminal 2:
```powershell
cd backend
python -m scripts.langfuse_check --last-trace
cd ..
```
**Paste back:**
- the topic tag text from 3c and the UPPERCASE one from 3e, as the sidebar shows them;
- terminal 2's `topic_tagging` line (expected: `| prompt topic-classifier v2`);
- every terminal-1 line whose message starts with `Prompt ` (expected: the four from 3b plus one
  `Prompt topic-classifier version 2 (label experiment) differs from the repo copy`).

### Step 4 — revert, and confirm topic tags are back to normal
4a. Langfuse → `topic-classifier` → version 1 → add the label `experiment` again (it moves off version 2).
Check the prompt's version list: v1 has `production` and `experiment`, v2 has no label.

4b. Wait 15 seconds. Browser: a **new chat**, ask "What is gradient descent?"; if the tag is still
UPPERCASE, one more new chat ("What is a linked list?"). The tag is back to normal case.

4c. Terminal 2:
```powershell
cd backend
python -m scripts.langfuse_check --last-trace
cd ..
```
4d. Terminal 1: stop uvicorn with Ctrl+C, then:
```powershell
Remove-Item Env:LANGFUSE_PROMPT_LABEL
Remove-Item Env:LANGFUSE_PROMPT_CACHE_TTL
Remove-Item Env:LOG_FORMAT
Remove-Item Env:WEB_SEARCH_ENABLED
Remove-Item Env:GEMINI_API_KEY
cd ..
docker compose up -d backend
```
**Paste back:**
- the normal-case topic tag from 4b;
- terminal 2's `topic_tagging` line (expected: `| prompt topic-classifier v1`);
- one line: `topic-classifier labels: v1 production + experiment, v2 none`.
The chats from steps 3–4 can be deleted from the sidebar afterwards; nothing else keeps the UPPERCASE tags.

### Step 5 — the Operations dashboard in `rag-dev`
Build it from the table in `docs/runbooks/deploy.md`, "Dashboards (Langfuse, Day 25)": Langfuse → `rag-dev`
→ Dashboards → New dashboard `Operations` → Add widget, five widgets (the sixth row is the built-in
Metrics tab of each prompt: open `chat-answer` → Metrics and check it lists v1).
**Paste back:** the five widget titles as created, `chat-answer Metrics shows v1: yes/no`, and for any
widget the UI couldn't build as specified, what you did instead (I'll update the runbook to match).

### After the merge into `develop` (with checkpoint 5)
Sync `rag-staging` with the hidden-prompt commands in the runbook ("Prompts", Changing a prompt), check
the staging smoke still PASSES (`gh run list --workflow post-deploy.yml --limit 3`), and build the same
dashboard in `rag-staging`.

Not run live (covered by tests): the outage check (wrong host → repo copies, one warning per prompt, no
added latency: `test_prompts.py` slow-Langfuse and missing-prompt tests) and the broken-version check
(`test_a_broken_version_is_rejected_once_and_the_repo_copy_served`, `test_a_check_that_raises_…`).

## Outcome

Branch `feature/day25-prompts-dashboards`, PR #41 (draft into `develop`). Commits: `fc729b3` (checkpoint 1 +
brief), `03a5d81` (2), `17ef46e` (3 + the `PromptContractError` fix + the smoke eval result), `a2abe49` (4),
and the close-out commit (owner-step results, hint wording, dashboards section, this Outcome, posts, tracker,
CLAUDE.md).

### Files changed
- Checkpoint 1 — structured logs, request id on traces:
  - `backend/app/core/request_id.py`: a mutable per-request `RequestContext` (`request_id`, `trace_id`) in the
    ContextVar; `set_trace_id` (first trace wins), `current_trace_id`.
  - `backend/app/core/logging.py`: email redaction added to `redact_secrets` (G8); `RequestIdFilter` stamps
    `trace_id`; `JsonLogFormatter` (`ts`, `level`, `logger`, `message`, `request_id`, `trace_id`, `exc_type`);
    `LOG_FORMAT` picks text / JSON, JSON also on uvicorn's handlers.
  - `backend/app/core/tracing.py`: a trace root records its id for the request's log lines; every trace gets
    `request_id` in its metadata; email masking now comes from `redact_secrets`.
  - `backend/app/core/config.py`, `.env.example`, `Dockerfile` (`ENV LOG_FORMAT=json`).
  - `docs/runbooks/deploy.md` + `docs/briefs/day24.md`: the price-entry correction (Langfuse's built-in definition).
  - Tests: `test_json_logs.py` (new), `test_log_redaction.py`, `test_tracing.py`.
- Checkpoint 2 — the prompt registry:
  - `backend/app/core/prompts.py` (new): `PromptSpec` / `ConfigRule` contracts, single-pass `render`,
    `ResolvedPrompt`, `LocalPrompts`, `PromptRegistry` (background fetch, TTL refresh, 60 s back-off).
  - `backend/app/generation/prompt_specs.py` (new): the five repo copies, moved verbatim, and their assemblers.
  - `backend/app/core/tracing.py`: `FetchedPrompt`, `fetch_prompt`, `prompt=` link on spans.
  - `config.py` / `.env.example`: `LANGFUSE_PROMPT_LABEL`, `LANGFUSE_PROMPT_CACHE_TTL`.
  - Tests: `test_prompts.py` (new), `samples/prompts_frozen_day24.json` (today's prompts, frozen), `test_tracing.py`.
- Checkpoint 3 — wiring and linking:
  - `generation/llm_client.py`, `topic_classifier.py`, `concept_extractor.py`, `services/quiz_service.py`: render
    the managed prompts; no copy of the wording left (re-exported names point at `prompt_specs`).
  - `services/chat_pipeline.py`, `concept_map_service.py`, `answer_preparation.py`, `api/routes/quiz.py`:
    generation spans link the version and record `prompt_name` / `prompt_version` / `prompt_source` /
    `prompt_matches_repo`; each quiz is one trace (`quiz` → `generation`, counts only).
  - `services/container.py` (`build_prompts`; prompts closed before the tracer), `main.py` (`warm()` at startup).
  - `core/tracing.py`: `PromptUnavailable` (a 404 is `missing`, logged by nobody but the registry), a filter
    for the SDK's per-fetch log lines; `core/prompts.py`: one warning per prompt per outage, `close()`,
    `PromptContractError` / `accept_version` (a bad or unreadable version is a rejection, never a dead thread).
  - `eval/generation/runner.py`: renders the repo copies explicitly and records `prompt chat-answer version repo`.
  - Tests: `test_prompts.py`, `test_tracing.py`, `test_chat_tracing.py`, `test_container_close.py` (new).
  - `backend/eval/results/2026-12-15-generation-gemini-3.5-flash-lite-day25-smoke.md` (evidence).
- Checkpoint 4 — operator tooling:
  - `backend/scripts/sync_prompts.py` (new): dry run / `--apply`, the only setter of `production`, committed
    text only, prints prompt + version + commit; `test_sync_prompts.py` (new).
  - `backend/scripts/langfuse_check.py`: `--last-trace` prints the linked prompt and the trace id; test updated.
  - `docs/runbooks/deploy.md`: Prompts (governance, changing, syncing, rollback, log messages), Logs, Dashboards,
    the v0.5.0 sync item.
- Close-out:
  - `backend/app/core/prompts.py`: the missing-label hint depends on the label (owner, step 3): `production`
    → "not synced yet: python -m scripts.sync_prompts --apply"; any other → "add the label to a version in the
    Langfuse UI, or unset LANGFUSE_PROMPT_LABEL"; test added.
  - `docs/runbooks/deploy.md`: Dashboards rewritten to what was built; error-rate definition; the widget files.
  - `docs/runbooks/dashboards/*.json` (new): the six Operations widgets exported from `rag-dev`.
  - Render hours check (owner, 2026-12-15, the last scheduled look): 4.93 / 750 h, pipeline 9 / 500 min,
    bandwidth 2 MB — no action, staging stays.

### Checks
- Suite 657 → **768** passed (rag_test); `ruff check .` clean; CI green on every push (backend / frontend /
  docker). `docker build` of the backend image passed (checkpoint 1, `LOG_FORMAT=json` in the image).
- Byte-identical prompts: the 32 frozen renderings, `test_answer_preparation.py`, `test_llm_modes.py` and
  `test_quiz.py` pass unchanged (`git diff` empty on all four).
- Generation eval spot run (`--ids g-001,h-01,n-01 --label day25-smoke`): **9 cache hits, 0 misses, 0 Gemini
  calls** (answers and judge verdicts) — the prompts are byte-identical on the eval path too; result meta
  `prompt chat-answer version repo`.
- Units: prompt fetches are not Langfuse units and have no rate limit (Risks; Langfuse docs). TTL stays 60 s.

### Owner steps — results (`rag-dev`, 2026-12-15)
1. **Sync:** dry run 5 `missing` → `--apply` created v1 of all five, labelled `production`, from commit
   `a2abe49` → dry run 5 `unchanged`.
2. **Chat on synced prompts, JSON logs, eval key:** the first attempt hit a Gemini `503 UNAVAILABLE` ("high
   demand"; logged as one ERROR JSON line carrying its `request_id` and `trace_id`; topic tagging had already
   succeeded). Retry OK: trace `4ab6735fcb01d0155df3c11b3be7590f`, 13 spans (retrieval was an L1 hit left by the
   failed attempt), `topic_tagging | prompt topic-classifier v1`, `generation | prompt chat-answer v1`; the
   `REQ GET /chat/stream` JSON line carries the same `trace_id`; no `Prompt …` warnings.
3. **Relabel without a deploy:** with the shell reading `experiment` (TTL 5 s): tag "Machine Learning" (v1);
   after v2 (UPPERCASE rule) took the `experiment` label: "DATA STRUCTURES", `topic_tagging | prompt
   topic-classifier v2`, **no restart**. Logs: 4 × "no version labelled experiment … serving the repo copy"
   (chat-answer, concept-extractor, quiz, quiz-project-rules: one each, the live check of "one warning per
   prompt") + 1 × "topic-classifier version 2 (label experiment) differs from the repo copy". The answer's
   generation had no prompt link (chat-answer served from the repo copy) — correct. Owner's wording fix (the
   sync hint was wrong for a non-production label): done in the close-out.
4. **Revert:** `experiment` back on v1 → tag "Data Structures" (normal case), `topic-classifier v1`; labels v1
   `production` + `experiment`, v2 none. Docker backend restored.
5. **Dashboard "Operations"** built with Langfuse's Halo assistant: Chat trace latency (p50/p95), TTFT
   (p50/p95), Chat observations by level per day (`BAR_TIME_SERIES`, dimension level, DEBUG excluded),
   Generation cost per day, `user_feedback` average + count. All show data (Dec 12 / 13 / 15; 1 ERROR on Dec 15
   = the 503; cost Dec 13 ≈ $0.030 notional; thumbs average 0, n = 1). `chat-answer` → Metrics shows v1.
   Finding: Halo built the "error" widget as observations by level, not chat turns — the runbook now says how
   to read it and defines the error rate per turn (root `chat` ERROR ÷ root `chat`, a multi-query widget).

### UI integration
| Backend change | Frontend file | What the user sees |
|---|---|---|
| JSON logs, `trace_id` in logs, `request_id` on traces | none | backend-only: operator logs; `X-Request-ID` header unchanged |
| Managed prompts (Langfuse, repo copies as fallback) | none | backend-only: the same chat, map and quiz screens; wording changes reach them only through a synced, eval-checked version |
| Prompt-version links on generations, quiz trace | none (`/quiz` response unchanged) | backend-only: Langfuse |
| `sync_prompts`, `langfuse_check` prompt column, dashboards | none | operator tooling |

### Deferred / dropped
- Done after the first draft of this Outcome (owner, 2026-12-15): the sixth widget, "Chat error rate (%)"
  (multi-query on root `chat` observations, `B.count / A.count * 100`), and all six widget exports committed
  in `docs/runbooks/dashboards/` (valid JSON, no project ids, URLs or keys; checked by the owner's advisor and
  by a scan before the commit); the runbook's Dashboards table references each file (import = drop it onto
  a dashboard).
- `rag-staging`: sync + dashboard after the merge; `rag-prod`: at v0.5.0 (checklist).
- Live outage and broken-version checks: covered by tests only (owner-steps note).
- The quiz route's first log line ("Generating a … quiz") shows trace `-`: written before the trace opens.

### After the merge — staging, and a latency finding (2026-12-15)
- Merged as `e14c927` (PR #41). Staging smoke 49576254258 **PASSED** on `e14c927`, `tracing on`; staging logs
  are JSON. The five "Prompt … not synced yet" warnings were logged together at 15:28:04 (background fetch
  done, repo copies served), as designed.
- **Finding (pre-existing, not Day 25): the topic tag can hold the whole answer back.** That smoke's chat
  took 52.2 s (earlier smokes 3–4.5 s); 46.45 s of it was `topic_tagging` (its usage line at 15:29:29: 179
  in / 2 out), i.e. one slow Gemini call. Topic tagging runs synchronously in `ChatPipeline._answer`
  (`services/chat_pipeline.py`, `_classify_topic`) *before* retrieval and the stream, and nothing bounds it:
  `core/gemini.py` builds the client with no `HttpOptions`, so google-genai makes a single attempt (no
  retries: "If None, the 'never retry' stop strategy will be used") with **no request timeout**. A cosmetic
  sidebar label can therefore delay the answer by as long as Gemini takes. Options for the latency day:
  (a) a short per-call timeout and a single attempt, falling back to "General"; (b) tag after the answer
  has streamed (or in parallel with retrieval). Not fixed today; recorded on the CO2 row.
- **`rag-staging` synced (owner):** dry run 5 `missing` → `--apply` created v1 of all five, labelled
  `production`, from commit `e14c927` → final dry run 5 `unchanged`; the keys came from hidden prompts and
  were removed afterwards. Prompt links confirmed on staging traces: `topic_tagging` → `topic-classifier` v1,
  `generation` → `chat-answer` v1 (shown in the span's detail panel, not in the tree).
- **Operations dashboard in `rag-staging`:** built by dropping the six files from `docs/runbooks/dashboards/`
  onto a new dashboard; all six imported. Finding: "Chat error rate (%)" is **empty when there are no failed
  turns** (query B returns no rows, so the formula has no value) — empty means 0 errors, not missing data;
  documented in the runbook.
- **Manual staging smokes (Gemini slow all evening):** 49579064438 PASSED (chat 20.8 s); 49580972241 FAILED at
  the chat on a Gemini `503 UNAVAILABLE` ("high demand"; trace `030ffeacb2a2…`) → issue #42 opened
  automatically → 49581800020 PASSED (chat 16.3 s) → #42 closed automatically. The Day 22 loop worked as
  designed; the failure was the provider, not the release. Together with the merge smoke's 46 s topic tag,
  this is the evidence for the CO2-row finding above.

### Numbers for the tracker (O1 notes)
Suite 657 → 768; eval spot run 9 / 9 cache hits, 0 Gemini calls (prompts byte-identical); live: prompt
relabel took effect without a restart (topic-classifier v1 → v2 → v1), 4 + 1 prompt warnings exactly as
designed; dashboard data Dec 12 – 15 (1 ERROR = a Gemini 503, notional cost Dec 13 ≈ $0.030).
