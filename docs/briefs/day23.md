# Day 23 — Trace every request with Langfuse Cloud (O1)
Date: 2026-12-12 · Phase 8 — Observability with Langfuse · Items: O1
Branch: feature/day23-langfuse-tracing

> **Reminder (owner's note 4): Render hours check is due Monday 2026-12-15.** Dashboard → Billing →
> "Monthly Included Usage". Paste back only the hours number (e.g. `12.4 / 750 h`). Above ~300 h →
> suspend staging (Settings → Suspend, not delete). Last reading: 2.15 / 750 h on 2026-12-09.

## Already done today (owner's note 1)

- Day 22's owner steps 4–7 are recorded in `docs/briefs/day22.md` ("Results so far", the bullets table,
  "Deferred, dropped, open") and in CLAUDE.md's Current Status (Last commit, Pushed: master = v0.4.1,
  Production = v0.4.1, the Day 22 line, Next).
- The memory note `day22-steps4-7-pending-record.md` is deleted, along with its line in `MEMORY.md`.
- These two files go into today's first commit.

## Scope

The timeline's bullets as deliverables:

1. **Langfuse Cloud projects for dev, staging and prod.** New settings `LANGFUSE_PUBLIC_KEY` /
   `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST`, in `.env`, on Render and in CLAUDE.md's env table. I add
   `LANGFUSE_ENVIRONMENT` and `LANGFUSE_CAPTURE_CONTENT` (Decision 2). The owner creates the projects and
   keys (owner runbook below). Production's keys are set at the v0.5.0 release (Day 32): production won't
   run this code until then.
2. **The `langfuse` Python SDK, a new dependency.** Needs your approval (Decision 1, with what it pulls in).
3. **One trace per chat request**, with spans for:
   - the safety check, the semantic-cache lookup, topic tagging, decomposition;
   - retrieval per sub-query: vector, keyword, fusion, web; then rerank and compression;
   - generation (streamed) and the cache store.
4. **Trace metadata:** internal `user_id` (never the email), `session_id`, `doc_version`, answer mode,
   grounding level, confidence. Also the project scope and the deployed commit, as the release.
5. **Also trace `/upload` indexing and concept-map generation.**
6. **Privacy:** mask JWTs and emails. Document that retrieved chunk text is sent to Langfuse (section
   "What goes to Langfuse").
7. **Verify:** one chat shows a full span tree with per-stage latency in the Langfuse UI.

Not in today's scope:
- **Token usage and cost:** Day 24 (CO4).
- **Thumbs as Langfuse scores, and `trace_id` on `Message`:** Day 24.
- **Prompt management and JSON logs with `trace_id`:** Day 25.
- **Quiz generation:** not in the timeline's list. Day 46 rebuilds quizzes; tracing it would be thrown
  away.
- Nothing in the code already covers a bullet: no `LANGFUSE_*` setting, env-table row or tracing code
  exists yet.

## Current behavior

- **No tracing at all** (O1, `docs/improvements.md:97`). Per-stage visibility today comes from log lines
  only:
  - the semantic cache's `CACHE HIT` / `CACHE MISS` lines (`services/caches/semantic_cache.py:113-117`);
  - the topic tag line (`services/chat_pipeline.py:221`);
  - `Document N: x chunks, y reused…` (`services/indexing_service.py:146`);
  - `REQ GET /chat/stream 200 9234ms` (`main.py:53`). That one is misleading for SSE: the middleware times
    until the response *starts*, not until the stream ends.
- **The chat path** (`services/chat_pipeline.py:110-162`):
  - guards (lines 131-137) → `_open_turn` (one commit, line 141) → `semantic_cache.lookup` (143);
  - `_classify_topic` (149) → `prepare_answer` (151) → `assemble_context`
    (`retrieval/context_assembly.py:27`): `decompose`, then per sub-query `hybrid_retrieve` +
    `expand_to_parent_context`, then `compress`;
  - inside `hybrid_retrieve` (`retrieval/retrieval_service.py:237-482`): L1 lookup → embed the query →
    `PgChunkSearch.search` (vector then keyword statement in one session, `pg_chunk_search.py:70-75`) →
    min-max + fusion → confidence heuristic → web chunks → "rerank" → L1 store;
  - `_generate` (279) streams from `LLMClient.stream_answer` (`generation/llm_client.py:286`), then
    `_close_turn` and `semantic_cache.store`.
- **Threading:** `answer()` runs in FastAPI's threadpool. The returned sync generator is then iterated by
  Starlette, one `next()` per threadpool call (`chat.py:33-37`, docstring). Each call runs in a *copy* of
  the context, so a context variable set during one `next()` is gone at the next. This decides how
  streamed spans must be built (The concept → "Context across a stream").
- **Upload:** `api/routes/documents.py:61-133`: project check → `register_upload` (store the file) →
  `local_copy` → `IndexingService.index_document` (parse + chunk → reuse lookup → embed → delete + insert)
  → `doc_version` bump + commit. No service orchestrates it; the route does.
- **Concept map:** `ConceptMapService.generate_concept_map` (`services/concept_map_service.py:75`):
  `ConceptMapRetriever` (the shared `RetrievalService`) → `ConceptExtractor` (one Gemini call,
  `generation/concept_extractor.py:324`) → save.
- **Secrets in the request:** the chat's JWT travels in `?token=` (`chat.py:26-27`). Logs strip it
  (`core/logging.py`: `redact_secrets`, `StripQueryStringFilter`). Nothing reads `User.email` on the chat,
  upload or map paths.
- **`langsmith` is installed and unused** (`requirements.in:60`, "O1 tracing candidate"). Choosing
  Langfuse ends that candidacy (Plan, checkpoint 1).

## Why it matters

- **"Why was this answer slow?"** Today: `REQ /chat/stream 200 9234ms` covers the pre-stream part only.
  Was it Tavily, the query embedding, the topic tag, or the Supabase round trips? Day 22's local smoke
  had a 66 s stall "inside the turn's first Gemini call", and nobody could say which call (Day 22 brief,
  Deferred). A trace shows every stage with its duration.
- **"Why did it cite that page?"** A wrong citation can come from many places: keyword search outranking
  vector search, a web chunk winning the fake rerank, or parent expansion pulling in a neighbour. Today
  the intermediate rankings exist only in memory for a few milliseconds. Spans keep the candidates, their
  scores and what survived each step.
- **"Did the cache replay something stale?"** CO5's open item ("the silent scope miss in the
  semantic-cache log") needs to see, per turn, how many entries were compared and the best similarity. A
  span records both.
- **Uploads:** a 143 s HPC upload (Day 16) was attributed by hand, with timers added and removed. A trace
  per upload makes that permanent.
- **Days 24–27 build on this:**
  - token cost (Day 24) is reported on the generation spans built today;
  - feedback scores attach to today's trace ids;
  - the eval at scale (Day 26) compares traces;
  - without O1, every later "improvement" is measured by eye (`improvements.md` O1: "This makes every
    other improvement in this document hard to verify").

## The concept

### Traces, spans, observations
- A **trace** is the record of one unit of work: here one chat turn, one upload, one concept map.
- It is a tree of **spans**. Each span has a name, a start and an end (so a duration), a parent, and
  attributes (input, output, metadata, a level such as ERROR).
- The tree answers two questions at once: *what happened in what order* (structure) and *where the time
  went* (durations). Child spans that run one after another add up, roughly, to their parent's duration.
  The gap between them is untraced work.
- **Langfuse calls spans observations** and gives them types, so its UI can treat them differently:
  - `span`: generic work;
  - `generation`: an LLM call (model, prompt, completion, token usage, time to first token);
  - `embedding`: an embedding call;
  - `retriever`: a search step;
  - `guardrail`: a safety check;
  - `event`: a point in time, no duration.
- **Trace-level attributes** let you slice traces in the UI: `user_id` (the Users view), `session_id`
  (the Sessions view, which replays a multi-turn chat as one conversation), `tags`, `environment`,
  `release`.

### OpenTelemetry underneath
- Since v3, the Langfuse SDK is a thin layer over **OpenTelemetry (OTel)**, the industry standard for
  traces. Spans are OTel spans with `langfuse.*` attributes.
- They are queued in memory and sent in batches by a background thread, over OTLP/HTTP, to Langfuse's
  ingestion endpoint.
- Consequences:
  - **No network on the request path:** creating a span costs microseconds. If Langfuse is down, the
    exporter drops batches and logs a warning; the chat is unaffected.
  - **Buffered data can be lost on exit:** the queue must be flushed at shutdown. Render's free instance
    sleeps after idle, and its SIGTERM runs our lifespan's shutdown, where `flush()` goes.
  - **Any library with OTel instrumentation could add its spans to our traces,** and with them its data.
    Today: an export filter that sends Langfuse's own spans only (`should_export_span=is_langfuse_span`).
- **The "current span" is a context variable.** `with start_as_current_observation(...)` makes the new
  span the parent of anything started inside the block, even deep in another module, with no argument
  passing. That's why instrumentation can be added without threading a `span` parameter through every
  function.

### Context across a stream (this repo's main pitfall)
- **A context variable doesn't survive a hop between threads unless it is copied.** Starlette iterates a
  sync SSE generator with one threadpool call per `next()`, each in a fresh copy of the context.
- So inside the generator, `with start_as_current_observation(...)` across a `yield` breaks:
  - the span is attached in one context and detached in another (OTel logs "Failed to detach context");
  - spans started after the `yield` don't find their parent and become new, orphan traces.
- **The fix is explicit parents for anything that lives across a stream:**
  - the root span is created as a plain object (not "current") and ended by the generator's `finally`;
  - the pre-stream work (one threadpool call) runs with the root activated as current;
  - the generation span is an explicit child of the root, ended explicitly.
- `finally` also runs when the client disconnects: the generator is closed or garbage-collected, and
  `GeneratorExit` lands in it. The root still ends, marked as cancelled.

### What a trace may contain: privacy
- An LLM trace is only useful with content: the question, the retrieved passages, the prompt, the answer.
  That content is user data, and sending it to a third party is a data-processing decision, not a
  logging detail.
- How production systems handle it:
  - **masking functions** applied to every payload before export (secrets, emails, phone numbers);
  - **opaque identifiers** instead of identities (internal user id, never the email);
  - **a capture switch** per environment, for content-free production tracing where required;
  - **retention limits** on the vendor side;
  - **separate projects per environment,** so a staging key can't read production traces.
- **Pitfalls:**
  - secrets riding along in places nobody thinks of: URLs with `?token=`, exception messages, request
    headers;
  - high-cardinality or unbounded payloads (whole documents) that blow the quota and the UI;
  - masking applied to the trace input but not to span metadata.

### Sampling and quota
- Langfuse Cloud bills by **units**: each trace, observation and score is a unit.
- **Units per chat turn, measured at checkpoint 2.** The real tree, exported into memory through the real
  `/chat/stream` with the suite's fakes. Units = observations + 1 for the trace.

  | Turn | Web on (production) | Web off (staging, local checks) |
  |---|---|---|
  | 1 sub-query, follow-up turn | 18 obs → **19** | 17 obs → **18** |
  | 1 sub-query, first turn of a chat (+ `topic_tagging`) | 19 obs → **20** | 18 obs → **19** |
  | 2 sub-queries, follow-up turn | 27 obs → **28** | 25 obs → **26** |
  | 3 sub-queries, follow-up turn | 36 obs → **37** | 33 obs → **34** |
  | semantic-cache hit (new chat) | 6 obs → **7** | 6 obs → **7** |
  | refusal | 2 obs → **3** | 2 obs → **3** |

  - The first-turn row is derived: the follow-up turn + 1 for `topic_tagging`, the one span a first turn
    adds (it also appears in the 6-span cache-hit tree). The other rows are measured.
  - Each extra sub-query adds 9 observations (8 with web off): `retrieve`, `l1_cache`, `embed_query`,
    `vector_search`, `keyword_search`, `fusion`, `web_search`, `rerank`, `parent_expansion`.
  - An L1 hit returns before embedding, so that sub-query costs 3 (`retrieve`, `l1_cache`,
    `parent_expansion`). Not measured, read from the code.
- **Upload and concept-map traces, measured at checkpoint 3** (same method):

  | Operation | Observations | Units |
  |---|---|---|
  | new or changed upload (`upload` → `store`, `parse_chunk`, `reuse_lookup`, `embed`, `write_chunks`) | 6 | **7** |
  | upload whose vectors are all reused (no `embed` span) | 5 | **6** (read from the code) |
  | unchanged re-upload (`upload` → `store`) | 2 | **3** |
  | concept map, documents only (`concept_map` → retrieval spans + `extract_concepts`) | 8 | **9** |
  | concept map with web search | 9 | **10** |

  The new-upload and unchanged counts are asserted exactly in `test_upload_tracing.py`, so a change that
  adds spans shows up there.
- **Today's traffic, from production's database** (aggregate counts only, 2026-12-12):
  - 7 user chat turns in the last 30 days, which is also all-time (`rag` starts 2026-11-13);
  - 3 active days, peak 4 turns in a day, 2 in the last 7 days;
  - refused turns aren't stored, so they're not in these counts (3 units each).
- **Monthly units at that traffic:**
  - production: 7 turns × 37 (worst case, 3 sub-queries) = **259**; typical (1 sub-query, ~20) ≈ 140;
  - staging: one smoke chat per deploy (first turn, web off: 19). Even at 30 deploys a month that's
    **570**, plus the smoke's upload (7 units) = **780** at 30 deploys;
  - dev: local checks only, a few hundred at most;
  - production uploads and maps at today's rate add a few dozen (7–10 units each);
  - total: **about 1,000–1,300 units/month** (259 + 780 + a few hundred). Against the Hobby plan's limit
    (50,000 units a month, confirmed at owner step A), that's 2–3%. Worst case, 50,000 / 37 ≈ 1,350
    three-part chat turns a month before sampling would matter.
  - Confirmed at step A: the limit is **per organization, shared by the three projects** (billing per
    organization, broken down by project); billing period Dec 12 – Jan 12. Retention isn't shown on the
    billing page.
- High-traffic systems **sample** (trace a fraction of requests). At this app's traffic, 100% is right;
  `sample_rate` stays 1.0 and becomes a setting only if the quota ever demands it.

### Common pitfalls, summarised
- **Orphan spans** from lost context (threads, async, generators).
- **Spans never ended** (an exception path skips `end()`) → traces "in progress" forever. Context managers
  and `finally` prevent this.
- **Exporting on the request path** (a synchronous flush per request) → added latency. Flush only at
  shutdown and in scripts.
- **Tracing in tests** → noise in the dev project. Tests must have tracing off.
- **Timing the wrong thing:** the `REQ` log line above measures time to first byte of an SSE response, not
  the stream.

## What goes to Langfuse (owner's note 3)

Region and retention: Decision 4. Projects: `rag-dev`, `rag-staging`, `rag-prod`, one key pair each.

| Trace | Sent | Never sent |
|---|---|---|
| **Chat** | the question; sub-queries; the semantic-cache result (hit/miss, entries compared, best similarity); topic tag + confidence; per sub-query: candidate ids, file name, page, source type, URL (web), vector / keyword / hybrid scores, chunk counts; **the compressed context's text (≤ 6 chunks × 800 characters)**; the generation's input (system instruction, prior turns of this chat, final user turn = project instructions + context + question) and output (the answer); model name; time to first token. Metadata: internal user id (`"42"`), chat session id, `doc_version`, mode, grounding level, confidence, scope (`all` / `unassigned` / `p:<id>`), environment, release (commit) | email, name, password, JWT, request URL / headers / query string, API keys, database / Redis URLs, storage keys (`uploads/{user}/{uuid}`), raw chunk text in retrieval spans (ids and scores only there), embeddings |
| **Upload** | file name, size, extension, upload status (`new` / `changed` / …), document id, version, project id; chunk / reused / embedded / blank counts; durations of store, parse + chunk, reuse lookup, embed, write | **any document text**, the file itself, the storage key |
| **Concept map** | topic; retrieval spans as in chat (nested automatically); extraction: model, number of passages, node / edge counts, off-topic flag | the extraction prompt and raw JSON (they contain document text and are large; add only if debugging needs them) |
| **Refused chat** | a guardrail span with the reason (`injection` / `unsafe`); the question is replaced by its length | the question text |

How secrets and user data are kept out:
1. **No automatic HTTP instrumentation.** Spans are created only by our code, so the `?token=` URL and
   headers never enter a trace. An export filter drops any span that isn't one of ours (a library with
   OTel instrumentation, now or later).
2. **One masking function on every payload** (input, output, metadata), applied by our wrapper *before*
   handing values to the SDK, and passed to the SDK's `mask=` as a backstop. It runs the logs'
   `redact_secrets` (JWTs, `*token=` parameters), plus email addresses → `[email redacted]` and key-shaped
   strings (`AIza…`, `sk-lf-…`, `pk-lf-…`, `tvly-…`) → `[key redacted]`. Emails inside a lecture PDF are
   masked too, which is the point.
3. **Identity by internal id only.** The pipeline never reads `User.email` today; a test asserts that no
   exported attribute contains an `@` from the test user's email.
4. **Bounded payloads:** strings are cut at 10,000 characters (a whole prompt fits) and lists at 20 items, so a huge upload or a
   long chat can't blow the quota.
5. **Content is off unless turned on.** `LANGFUSE_CAPTURE_CONTENT` defaults to `false` in `Settings`
   (approval change 2): every content field (question, passages, prompt, answer, topic) is replaced by
   its length, keeping ids, scores and timings. It is set to `true` explicitly in `.env` (dev) and on
   staging (Render). Production gets its keys at v0.5.0 with content **off** until the owner decides then.
   So the "Sent" column above describes dev and staging; on production the chat row carries only ids,
   scores, counts, lengths and timings.
6. **Tracing never breaks a request** (approval change 3). Every tracer call fails closed: an exception
   inside the tracer, the masking or the SDK is caught in `core/tracing.py`, logged once as a WARNING, and
   the request carries on untraced. A test makes the tracer raise and checks the chat stream still
   completes with the normal frame order.
7. **Tracing off without keys.** Tests (conftest pins the keys empty, so `.env`'s dev keys never reach
   them), CI, the eval harness and any environment without keys use a no-op tracer that sends nothing.
8. **Keys:** `LANGFUSE_SECRET_KEY` is a `SecretStr`. The public key is a `str`: it identifies the project
   and can't read anything without the secret key. Keys reach `.env` through `Read-Host -AsSecureString`
   and Render through its dashboard form, never through chat. No key in tracked files (`render.yaml` gets
   `sync: false` entries).

## Decisions

### 1. The tracing dependency (owner's note 2: needs approval)
- **A — `langfuse==5.3.0`** (latest, resolved against today's lock in `python:3.11-slim`). It adds
  **13 new pins**: `langfuse`, `opentelemetry-api`, `opentelemetry-sdk`, `opentelemetry-semantic-conventions`,
  `opentelemetry-proto`, `opentelemetry-exporter-otlp-proto-http`, `opentelemetry-exporter-otlp-proto-common`,
  `opentelemetry-exporter-http-transport`, `opentelemetry-exporter-otlp-common`, `protobuf` (7.37.0),
  `googleapis-common-protos`, `backoff`, `wrapt`. Everything else it needs is already locked at the same
  versions: `httpx` 0.28.1, `pydantic` 2.12.4, `requests`, `packaging`, `typing-extensions`. No existing pin
  moves. It gives Langfuse's data model (generations, sessions, users, environments) on the standard OTel
  pipeline, and Days 24–25 (usage, scores, prompt management) use the same SDK.
- **B — Plain OpenTelemetry SDK + OTLP exporter straight to Langfuse's OTLP endpoint.** 12 of the same 13
  pins (no `langfuse`). We'd set Langfuse's attribute names by hand (`langfuse.observation.type`, …), and
  Days 24–25 would hand-roll scores and prompt fetching over HTTP.
- **Recommendation: A.** B saves one package but makes us maintain a private copy of the SDK's attribute
  contract. Also, `langsmith` loses its "O1 tracing candidate" reason in `requirements.in`. It stays
  locked, because `langchain-core` (via `langgraph`, A1) requires it; I'll check that and, if true, remove
  the direct line (the lock is unchanged).

### 2. How much content traces carry
- **A — Content on, masked and bounded, with a switch.** As in "What goes to Langfuse": question, final
  context text, prompt and answer in chat traces; retrieval spans carry ids and scores only; upload traces
  carry no text. `LANGFUSE_CAPTURE_CONTENT` switches content per environment (approved with change 2:
  default `false`; `true` on dev and staging only).
- **B — Metadata only, everywhere.** Ids, scores, counts, timings; no question, passages, prompt or answer.
  Safest, but a trace can't explain a bad answer, which is O1's main use.
- **Recommendation: A**, `true` on dev and staging (demo and throwaway accounts). For production you
  decide at the v0.5.0 release (Day 32); I'd say `true` too, since you are the main user and prod traces
  are where real failures show up, but it's one env var either way.

### 3. Instrumentation style
- **A — An app-owned tracer, injected.** `app/core/tracing.py` wraps the SDK behind a small interface
  (`start_trace`, `span`, explicit `child`, `update`, `end`), plus a no-op twin. One instance is built in
  `services/container.py` and passed to `ChatPipeline`, `RetrievalService`, `PgChunkSearch`,
  `SemanticCache`, `IndexingService` and `ConceptMapService` by constructor. The SSE generator uses
  explicit parents. Matches the repo's rules (no module-level clients; long-lived objects only from
  `container.py`), and masking happens in one place.
- **B — The SDK's `@observe` decorators and its global `get_client()`.** Fewer lines per function, but:
  - a module-level client that reads `LANGFUSE_*` from `os.environ` behind `Settings`' back;
  - decorators capture all arguments by default (the `db` session, the `User` object) unless each is
    configured;
  - they rely on the current context, which breaks across the SSE generator.
- **Recommendation: A.**

### 4. Langfuse Cloud region (can't be changed later without new projects)
- **A — EU (`https://cloud.langfuse.com`).** The SDK's default. Data stored in the EU under GDPR-grade
  processing terms. Export is asynchronous, so the distance from Render Singapore adds no request latency.
- **B — US (`https://us.cloud.langfuse.com`).** Same product; data stored in the US.
- **Recommendation: A.** Neither is closer to Singapore or Mumbai in a way that matters, and the EU terms
  are the stricter ones. Check the free (Hobby) plan's current limits when you sign up: monthly units,
  retention, seats. I describe them from memory only and won't put numbers in docs until you've seen
  them.

### 5. One project per environment, or one project with environments
- **A — Three projects (`rag-dev`, `rag-staging`, `rag-prod`), as the timeline says.** Each has its own
  keys, so a leaked staging or dev key can't read production traces; the same reasoning as staging's own
  Gemini project and JWT secret (Day 21). Each trace also carries `environment` and `release`.
- **B — One project, traces tagged by `environment`.** One dashboard, one key pair everywhere, but any key
  reads everything.
- **Recommendation: A.**

## Approval (2026-12-12)

Approved: 1A (yes to `langfuse==5.3.0` and the 13 pins as listed), 2A, 3A, 4A (EU), 5A, with four changes:
1. Remove `langsmith` from `requirements.in` in the same lock regeneration; report the lock diff (added /
   removed pins, nothing else moved).
2. `LANGFUSE_CAPTURE_CONTENT` defaults to `false` in `Settings`; `true` explicitly in `.env` (dev) and on
   staging. Production gets keys at v0.5.0 with content off until the owner decides then.
3. A test that a tracer which raises (e.g. in masking) never breaks a chat: the stream completes with the
   normal frame order. All tracer calls fail closed (log a warning, carry on).
4. After the staging deploy, the owner reads Render → staging → Metrics → Memory and pastes the peak MB
   next to the smoke result. **Changed at step E:** the free plan has no Metrics page, so the check is
   Render → staging → Events: no out-of-memory or instance-failed event.

The sections below are updated for these changes.

### Checkpoint 2 additions (owner, 2026-12-12)
1. **A raising tracer never breaks a chat.** `test_chat_tracing.py` runs the real `/chat/stream` with a
   tracer whose SDK raises on every call, and with one whose masking raises. Answer, cache replay and
   refusal all keep `metadata` → `token`… → `message_id` → `[DONE]`, and the answer is stored.
2. **One catch-all, at the tracing boundary.** `core/tracing.py`'s `guarded(operation, call, fallback)`
   is the only `except Exception` in the module (was 11). Every SDK call goes through it.
   - **This is the single approved exception to the "no bare `Exception`" rule.**
   - Why: tracing is optional and runs inside every request. The SDK and its OpenTelemetry layers can
     raise anything (a bad value, a full queue, a bug in a future version). A request must never fail
     because its trace did.
   - Nothing outside tracing may use `guarded`.
3. **Warnings once per kind per process.** `_warn` logs the first failure of each operation kind
   (`span start`, `span update`, `span end`, `flush`, …) with the exception class only, then stays quiet.
   Tested: 50 broken requests → one line per kind.
4. **A closed stream is "client disconnected"**, level DEFAULT, not ERROR (`exit_status`). The SSE
   generator catches `GeneratorExit`, records it on the root and the generation span, ends both and
   re-raises. Tested with the real pipeline: two frames read, then `close()`.
5. **`backend/scripts` and `CHANGELOG.md` mounted read-only** in `docker-compose.override.yml`, so the container suite
   collects the 4 test files that import `scripts.*` and `test_changelog` finds the repo's changelog (they failed there since Day 16 / 22;
   CI was never affected). Container 565 passed = venv 565 passed.
6. **CLAUDE.md:** `langsmith` left `requirements.in` on Day 23 and stays in the lock only via
   `langgraph` → `langchain-core` (the "Kept but not imported" list and the Dependencies decision).

### Checkpoint 3 additions (owner, 2026-12-12)
1. **`render.yaml`** (staging only, still): `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` as
   `sync: false`, set in the dashboard at step D; `LANGFUSE_HOST`, `LANGFUSE_ENVIRONMENT=staging` and
   `LANGFUSE_CAPTURE_CONTENT="true"` as plain values.
2. **`docs/runbooks/deploy.md`, "Tracing":** production's five variables for v0.5.0, with
   `LANGFUSE_CAPTURE_CONTENT=false` written explicitly, and the checklist line "Decide content capture
   for production".
3. **`backend/scripts/langfuse_check.py`** prints only:
   - "auth ok" or the failure's exception class;
   - the environment name and content on/off. These are switches, not secrets, and step B's paste-back
     needs them;
   - span names, types and milliseconds.

   It never prints a key, the host, a URL, or a span's input / output / metadata. Those are not even
   requested from the API (`fields="core,basic"`). httpx / langfuse log lines are silenced, because they
   can name the host. `test_langfuse_check.py` checks all of this (6 tests).
4. **Owner step A** also confirms the free-plan unit limit and whether it is shared across the three
   projects.

Two tracer refinements the upload and map traces needed:
- **An HTTP refusal is "HTTP 404" at WARNING (4xx) or ERROR (5xx)**, not ERROR "HTTPException". It is
  read from the exception's `status_code`, so core doesn't import FastAPI.
- **A level set by the code wins** over the exception class written on the way out. Example: "off topic"
  → WARNING stays WARNING when `NoConceptContext` propagates. A disconnect is always recorded.

**Fusion moved into `RetrievalService._fuse_and_score`** so the `fusion` span measures exactly that step,
with the code unchanged. Checked with the retrieval eval (owner's request): baseline config, cache only (a
deliberately non-working placeholder key, so any live call would have failed loudly instead of spending
quota), on `rag_eval`.

| Run | Hit@5 | MRR@5 | Recall@5 | Recall@10 | MRR@10 | nDCG@10 | API calls |
|---|---|---|---|---|---|---|---|
| Before: 2026-11-19 `baseline-day18-scope` | 0.909 (50/55) | 0.808 | 0.897 | 0.964 | 0.824 | 0.853 | 0 (588 cache hits) |
| After: 2026-12-12 `baseline-day23-fusion-span` | 0.909 (50/55) | 0.808 | 0.897 | 0.964 | 0.824 | 0.853 | 0 (588 cache hits) |

Question by question, **0 of 61 differ in any field** of the result JSON: candidate scores, confidence,
grounding, served and deep pages, sub-queries. Summary: `backend/eval/results/2026-12-12-baseline-day23-fusion-span.md`.

Also changed while building: strings in traces are cut at **10,000** characters, not 4,000. The
generation's input is the whole prompt (6 × 800-character passages + question + project instructions),
and the question sits at its end, so 4,000 would have cut exactly the part a trace is read for.

## Plan

### Checkpoint 1 — dependency, settings, tracer core (≈ 9 files)
- `requirements.in`: `langfuse==5.3.0` with its reason; the `langsmith` line removed in the same lock
  regeneration (approval change 1). The lock diff is reported: added / removed pins, nothing else moved.
- `requirements.txt`: regenerated in `python:3.11-slim` with the old lock as constraints (header command).
  The diff must be exactly the 13 additions.
- `backend/app/core/config.py`:
  - new fields `LANGFUSE_PUBLIC_KEY: str = ""`, `LANGFUSE_SECRET_KEY: SecretStr = ""`,
    `LANGFUSE_HOST: str = "https://cloud.langfuse.com"`, `LANGFUSE_ENVIRONMENT: str = "development"`,
    `LANGFUSE_CAPTURE_CONTENT: bool = False` (approval change 2: on only where set explicitly);
  - validation: both keys or neither; the environment must match Langfuse's rule (lowercase
    `[a-z0-9-_]`, not starting with `langfuse`); the host must be `https://` (or `http://localhost` for a
    self-hosted dev instance).
- `.env.example`: the five variables with placeholders and comments.
- `backend/app/core/tracing.py` (new):
  - `Tracer` (Langfuse-backed) and `NoopTracer`, with the same methods;
  - `mask_payload()` (`redact_secrets` + emails + key shapes + bounds);
  - `content()` (the capture switch);
  - `build_tracer(settings)` → `NoopTracer` without keys, else a `Langfuse` client with `mask=`,
    `should_export_span=is_langfuse_span`, `environment`, `release=RENDER_GIT_COMMIT or "local"`;
  - `flush()` / `shutdown()`.
- `backend/app/services/container.py`: build the tracer, add `tracer` to `Services`; `close()` flushes it.
- `backend/tests/conftest.py`: pin `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` empty, like
  `STORAGE_BACKEND`.
- `backend/tests/test_tracing.py` (new):
  - masking (JWT, `token=`, email, keys, truncation);
  - no keys → no-op; one key only → startup error;
  - a real `Langfuse` client with an in-memory OTel exporter (offline, nothing sent): spans, parents,
    masked attributes, the export filter.
- `backend/tests/test_config.py`: the new validation.

### Checkpoint 2 — the chat trace (≈ 9 files)
- `services/chat_pipeline.py`:
  - the root `chat` trace, activated for the pre-stream work, with spans `guardrail`, `open_turn`,
    `topic_tagging` (generation), `store`;
  - trace attributes (`user_id`, `session_id` once known, metadata) through the SDK's
    `propagate_attributes`;
  - an explicit `generation` child in `_generate` (model, prompt, answer, `completion_start_time` at the
    first token), ended in `finally` with the root;
  - refusals and cache replays end the root too; errors set level ERROR.
- `services/answer_preparation.py`, `retrieval/context_assembly.py`: a `tracer` keyword argument with the
  no-op default, so the eval stays untouched. Spans `decomposition`, `retrieve` (one per sub-query, type
  `retriever`), `parent_expansion`, `compression` (the context text, under the content switch).
- `retrieval/retrieval_service.py`: `tracer` in the constructor (no-op default for the eval). Spans
  `l1_cache` (hit / miss), `embed_query` (type `embedding`), `fusion` (counts, top scores),
  `web_search` (cache hit, URLs, count), `rerank`.
- `retrieval/pg_chunk_search.py`: `vector_search` and `keyword_search` spans around the two statements,
  still in one session (no extra round trip).
- `services/caches/semantic_cache.py`: `semantic_cache.lookup` span (entries compared, best similarity,
  hit) and `semantic_cache.store`.
- `services/container.py`: pass the tracer to each.
- `backend/tests/test_chat_tracing.py` (new), through the real `/chat/stream` with the suite's fakes and a
  recording tracer:
  - the span tree for a normal answer, a cache replay, a refusal and a mid-stream LLM error;
  - the root ends in every case;
  - metadata keys present, no email anywhere;
  - SSE frames byte-identical to today (`test_api_smoke.py` keeps guarding the contract);
  - **a tracer that raises on every call** (approval change 3, e.g. in masking): the chat stream still
    completes with `metadata` → `token`… → `message_id` → `[DONE]`, the answer is stored, and a WARNING is
    logged. The same for a refusal and a cache replay.

### Checkpoint 3 — upload, concept maps, ops files (≈ 9 files)
- `api/routes/documents.py`: the root `upload` trace (the route orchestrates uploads; no service to
  move it to), span `store`.
- `services/indexing_service.py`: `tracer` in the constructor; spans `parse_chunk`, `reuse_lookup`,
  `embed` (type `embedding`, count of texts), `write_chunks`.
- `services/concept_map_service.py`: `tracer` in the constructor; the root `concept_map` trace
  (retrieval spans nest by themselves) and an `extract_concepts` generation span (counts, no prompt).
- `backend/scripts/langfuse_check.py` (new): `python -m scripts.langfuse_check` prints
  `Langfuse auth: ok (environment <env>)` or the failure reason, never a key.
  `--last-trace` prints the newest trace's span tree: names, types and milliseconds only, no content.
  That's what you paste back.
- `backend/tests/test_upload_tracing.py` (new): the upload and concept-map trees, and no document text in
  the upload trace.
- `render.yaml`: staging gets `LANGFUSE_HOST`, `LANGFUSE_ENVIRONMENT=staging` and
  `LANGFUSE_CAPTURE_CONTENT="true"` (public values), and `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` as
  `sync: false`.
- `CLAUDE.md`: the env table (5 rows), Tech Stack (an Observability row), module map (`core/tracing.py`),
  a convention line ("spans through the injected tracer; content only through `content()`"), Key
  Commands (`langfuse_check`). Current Status stays yours.
- `docs/runbooks/deploy.md`: production's Langfuse variables for the v0.5.0 release (keys, host,
  `LANGFUSE_ENVIRONMENT=production`; `LANGFUSE_CAPTURE_CONTENT` left unset = off until the owner decides).

### Checkpoint 4 — owner runbook steps A–E, then the Outcome, post material, learning notes

### Dependencies
- `langfuse==5.3.0` + 12 transitive pins: **approved** (Decision 1A); `langsmith` removed from
  `requirements.in`. No other new dependency.

## UI integration

**Backend-only: no user-visible change.**
- Tracing adds no endpoint, response field, status or flag. The SSE frames are unchanged (a test asserts
  it).
- The traces are read by you in Langfuse's UI. Nothing in the app shows them.
- Day 24 stores `trace_id` on messages and turns thumbs into scores. That is where a user action first
  touches a trace, through the existing thumbs buttons in `MessageList.js`.

## Verification

- **Each checkpoint:**
  - `python -m py_compile` on changed files;
  - `ruff check .`;
  - the new tests, then the whole suite on `rag_test` (521 → about 545);
  - `test_round_trips.py` must keep its counts (spans add no SQL);
  - `test_event_loop.py` and `test_app_factory.py` must stay green (importing `app.main` builds no
    Langfuse client).
- **Checkpoint 1:**
  - the lock diff is exactly the 13 new pins plus whatever removing `langsmith` drops (reported pin by
    pin; no version of any other pin moves);
  - `docker compose build backend` succeeds;
  - the container starts with and without keys.
- **Checkpoint 4 (the timeline's Verify)**, owner steps C–E below:
  - a local chat appears in `rag-dev` with the full span tree and per-stage durations;
  - `--last-trace` prints the same tree;
  - a staging smoke chat appears in `rag-staging`.
- **Latency:** spans are in-memory and exported in the background. Before/after `/chat/stream` timings
  from the local smoke (`chat ok … ms`) are recorded only as a sanity check, not a benchmark.
- **No retrieval, prompt or cache *behaviour* changes,** so no eval run. The eval harness runs untraced
  (no-op default).

## Owner runbook (checkpoint 4)

Run steps B–D from the repo root in PowerShell. One command per line. Paste back only what each step
says: never a key, never a URL.

### Step A — Langfuse account and three projects (browser)
1. Sign up at Langfuse Cloud in the EU region (Decision 4A).
2. Create an organization, then three projects: `rag-dev`, `rag-staging`, `rag-prod`.
3. In `rag-dev` and `rag-staging`: Settings → API Keys → Create new API keys. Leave each page open until
   steps B and D; the secret key is shown once. `rag-prod`'s keys wait for the v0.5.0 release (Day 32).
4. On the pricing page, or the organization's Billing / Usage page, read the free (Hobby) plan's:
   - monthly unit limit;
   - whether that limit is per organization (**shared by the three projects**) or per project;
   - data retention.

**Paste back** (one line, no URLs): `A done: rag-dev, rag-staging, rag-prod in EU; Hobby <N> units/month,
<shared across projects | per project>, retention <N> days`.

### Step B — dev keys into `.env` (hidden prompts)
First, the guard: `.env` must hold no `LANGFUSE_` line yet, so nothing is appended twice. It must print
`0`; if it prints anything else, stop and tell me.
```powershell
(Select-String -Path .env -Pattern '^LANGFUSE_').Count
```
Then:
```powershell
if ((Get-Content .env -Raw) -notmatch "`n$") { Add-Content .env -Encoding utf8 "" }
$pk = Read-Host "rag-dev PUBLIC key (pk-lf-...)"
$sk = Read-Host "rag-dev SECRET key (sk-lf-...)" -AsSecureString
Add-Content .env -Encoding utf8 "LANGFUSE_PUBLIC_KEY=$pk"
Add-Content .env -Encoding utf8 ("LANGFUSE_SECRET_KEY=" + [System.Net.NetworkCredential]::new("", $sk).Password)
Add-Content .env -Encoding utf8 "LANGFUSE_HOST=https://cloud.langfuse.com"
Add-Content .env -Encoding utf8 "LANGFUSE_CAPTURE_CONTENT=true"
Remove-Variable pk, sk
cd backend
python -m scripts.langfuse_check
cd ..
```
**Paste back:** the single `Langfuse auth: …` line. It also shows `content on` / `content off`; dev must
say `content on`.

### Step C — one local chat, the timeline's Verify (backend from the venv)
The backend runs from the venv, not Docker. Compose passes no `WEB_SEARCH_ENABLED` to the Docker backend,
and `.env` doesn't set it, so the container would search the web with `.env`'s real Tavily key (owner's
correction). Postgres, Redis and the frontend stay in compose. The frontend needs `--no-deps`: it
`depends_on` the backend, so compose would otherwise start the Docker backend on port 8000.

Terminal 1, from the repo root:
```powershell
docker compose up -d postgres redis
docker compose up -d --no-deps frontend
docker compose stop backend
.\venv\Scripts\Activate.ps1
$env:WEB_SEARCH_ENABLED = "false"
cd backend
uvicorn app.main:app --port 8000
```
Wait for `Tracing to Langfuse: environment development, content on` and `Application startup complete`.

In the browser (http://localhost:3000): log in with a demo account, upload a demo PDF (an upload trace),
open a new chat, ask one question about it, wait for the answer.

Terminal 2, from the repo root:
```powershell
.\venv\Scripts\Activate.ps1
cd backend
python -m scripts.langfuse_check --last-trace
cd ..
```
Back in terminal 1: stop uvicorn with Ctrl+C, then:
```powershell
cd ..
Remove-Item Env:WEB_SEARCH_ENABLED
docker compose up -d backend
```
**Paste back:**
- terminal 1's `Tracing to Langfuse: …` line;
- terminal 2's printed tree (span names, types, ms; no content);
- after opening the chat trace in `rag-dev`, one line: `tree visible, user id + session id shown, no
  email seen`.

### Step D — staging keys on Render (before merging Day 23)
1. Dashboard → `rag-study-assistant-api-staging` → Environment → Add: `LANGFUSE_PUBLIC_KEY` and
   `LANGFUSE_SECRET_KEY` from `rag-staging`, typed into Render's form.
2. **Save only**, no deploy. `LANGFUSE_HOST`, `LANGFUSE_ENVIRONMENT=staging` and
   `LANGFUSE_CAPTURE_CONTENT=true` come from `render.yaml` when the Blueprint syncs after the merge. If
   they don't show up afterwards, add them by hand (host as in step B).

**Paste back:** `D done: staging has LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY` (names only).

### Step E — merge → staging smoke → staging trace
```powershell
gh run list --workflow post-deploy.yml --limit 3
```
after `/ship merge`. Then Render → `rag-study-assistant-api-staging` → **Events**: look for an
out-of-memory or "instance failed" event since the merge (approval change 4: the 13 new packages and the
exporter thread use memory on a 512 MB free instance). Render's free plan shows no Metrics page
("Upgrade to any paid compute plan to view application metrics"), so Events is the check.

Then Render → `rag-study-assistant-api-staging` → Logs, search `Tracing to Langfuse`.

**Paste back:**
- that list's newest line, with `OOM events: none` (or the event's name and time) on the same line;
- whether staging's log shows `Tracing to Langfuse: environment staging, content on` (yes/no; if it
  shows something else, paste that line, which holds no secret);
- `staging trace seen: yes/no (content shown: yes/no)` from `rag-staging`.

Production: nothing today. At v0.5.0 (Day 32): `rag-prod` keys, host, `LANGFUSE_ENVIRONMENT=production`,
`LANGFUSE_CAPTURE_CONTENT` unset (off) until you decide (`docs/runbooks/deploy.md`).

## Risks & open questions

- **Trace attributes set after the root starts.** The chat session id is known only after `_open_turn`
  (a new chat creates it). The plan is `propagate_attributes` around the rest of the turn, plus the same
  attributes on the root span. If Langfuse's UI doesn't show the session on the trace, the fallback is to
  start the root after `_open_turn` and record the guardrail as an earlier span. Checked offline at
  checkpoint 2, live at step C. **Resolved:** step C's trace in `rag-dev` shows the user id and the
  session id; no fallback needed.
- **SDK behaviour I've read but not yet run:** whether `mask=` also covers metadata (our wrapper masks
  first, so either way is safe); and whether a client built with an in-memory exporter makes no network
  calls (asserted in a test with sockets refused).
- **Client disconnects mid-stream:** the root ends when the generator is closed or collected. If
  Starlette keeps a reference, that is late; the trace then shows a long `generation`. Acceptable.
- **Quota:** measured at 19–37 units per answered turn, 7 per cache hit, 3 per refusal (The concept,
  "Sampling and quota"). About 1,000–1,300 units/month at today's traffic, 2–3% of the Hobby limit
  (50,000/month, shared by the organization's three projects; confirmed at step A). Above the limit,
  sampling becomes a setting.
- **Image size:** the 13 packages add a few MB (protobuf is the largest). Measured at checkpoint 1
  (`docker image ls`).
- **Developers' `.env` keys reach the compose backend** (`env_file`): the Docker dev stack traces into
  `rag-dev`, which is intended. Tests can't (conftest pins the keys empty). `python -m eval.cache_tuner`
  builds the real services and would trace into `rag-dev`; harmless, noted.
- **Production keeps running v0.4.1 untraced until v0.5.0 (Day 32).** Its Langfuse variables are added in
  that release's runbook (`docs/runbooks/deploy.md`). Remind at Day 32.
- **Day 21's "Dropped: staging Langfuse"** meant only "not on Day 21"; today brings it back.
- **Open from Days 21–22, unchanged:** B15 with B11 / B12; `doc_version` per user (CO5); the semantic-cache
  scope miss in the log (today's `semantic_cache.lookup` span records what it needs); `manifest.json` on
  previews; staging's S3 key also reaches `rag-prod`.

## Outcome

Steps A–C done by the owner on 2026-12-12. Steps D and E (staging keys, merge, staging smoke and trace) come
after `/ship commit`; their results are appended under "Staging (steps D–E)" below.

### Owner steps A–C (pasted back)
- **A:** `rag-dev`, `rag-staging`, `rag-prod` in the EU region (host `cloud.langfuse.com`). Hobby plan
  **50,000 units/month, shared across the organization** (billed per organization, broken down by project).
  Retention is not shown on the billing page. Billing period Dec 12 – Jan 12.
- **B:** `Langfuse auth: ok (environment development, content on)`.
- **C (the timeline's Verify):** the backend ran from the venv with web search off and logged
  `Tracing to Langfuse: environment development, content on`. One demo upload, then a new chat: "What is
  Photosynthesis?", answered citing `photosynthesis_basics.pdf` p. 1–2. In `rag-dev`: the tree is
  visible, the user id and session id are shown, and no email appears.
  `langfuse_check --last-trace` (shown in run order; the script's original output put `decomposition`
  and `l1_cache` one line late, see Findings):
  ```
  chat (chain) 3377 ms
    guardrail (guardrail) 0 ms
    open_turn (span) 58 ms
    semantic_cache.lookup (span) 35 ms
    topic_tagging (generation) 998 ms
    decomposition (span) 0 ms
    retrieve (retriever) 594 ms
      l1_cache (span) 0 ms
      embed_query (embedding) 492 ms
      vector_search (retriever) 72 ms
      keyword_search (retriever) 11 ms
      fusion (span) 17 ms
      rerank (span) 0 ms
    parent_expansion (span) 10 ms
    compression (span) 106 ms
    generation (generation) 930 ms
    store (span) 22 ms
    semantic_cache.store (span) 556 ms
  ```

  - **18 observations = the measured web-off first-turn count** ("Sampling and quota": 18 obs → 19 units).
  - Where the 3.4 s went: the two model calls (`topic_tagging` + `generation`) took 1,928 ms (57%). The
    two embeddings of the question (`embed_query` + `semantic_cache.store`) took 1,048 ms (31%). The two
    database searches took 83 ms.

### Findings
- **CO5: the question is embedded again to store it in the semantic cache.** `semantic_cache.store`
  (556 ms) ≈ `embed_query` (492 ms): `SemanticCache.store` calls `embed_texts([query])` itself
  (`services/caches/semantic_cache.py:162`).
  - `_lookup` (line 128) embeds it too, but only when the user has entries with the same `doc_version`,
    mode and scope (line 124). In step C the upload had just bumped `doc_version`, so the lookup took
    35 ms and embedded nothing.
  - So a turn embeds the same question **2 times** (after a document change, or a first question) or
    **3 times** (when entries exist and miss). That is CO5's "embeds up to 3 times" (Day 16), now
    measured: about 0.5 s and one free-tier embedding request each.
  - Direction for CO5 (Day 32): embed once per turn and pass the vector to the lookup, to retrieval (a
    single sub-query is the question itself) and to the store. **No fix today.**
- **`langfuse_check` printed siblings out of order** (`decomposition` after `retrieve`, `l1_cache` after
  `embed_query`). The script already sorted by start time. Langfuse keeps times to the millisecond, so a
  0 ms span ties with the sibling that starts right after it, and the API's order won. Fixed: ties break on
  end time (`_start_order`, `scripts/langfuse_check.py`). A new test reproduces the case (API order
  longer-first, same start millisecond) and an open span (sorted after its finished siblings).

### Files changed (branch `feature/day23-langfuse-tracing`, 3 commits + this one)
- `requirements.in`, `requirements.txt`: `langfuse==5.3.0` (+ 12 transitive pins, 13 in all, no other pin
  moved); `langsmith` left `requirements.in` (stays in the lock via `langgraph` → `langchain-core`).
- `backend/app/core/config.py`: five `LANGFUSE_*` settings, validation (both keys or neither, environment
  rule, https host), `tracing_enabled`.
- `backend/app/core/tracing.py` (new): masking, `content()` switch, `guarded()` (the one approved
  catch-all), warn once per kind, `exit_status`, no-op and Langfuse tracers, `child_span`, `build_tracer`.
- `backend/app/services/container.py`: builds the tracer, passes it to six services, shuts it down.
- `backend/app/services/chat_pipeline.py`: the chat trace (root, guardrail, open_turn, cache, topic tag,
  generation with time to first token, store); disconnect / error / refusal / replay paths end the root.
- `backend/app/services/answer_preparation.py`, `backend/app/retrieval/context_assembly.py`: decomposition,
  retrieve per sub-query, parent_expansion, compression spans (no-op default for the eval).
- `backend/app/retrieval/retrieval_service.py`: l1_cache, embed_query, fusion (`_fuse_and_score`, code
  unchanged), web_search, rerank spans.
- `backend/app/retrieval/pg_chunk_search.py`: vector_search / keyword_search spans in the same session.
- `backend/app/retrieval/trace_views.py` (new): chunk ids, pages, scores and lengths for spans, never text.
- `backend/app/services/caches/semantic_cache.py`: lookup span (entries stored / compared, best
  similarity, hit).
- `backend/app/services/indexing_service.py`, `backend/app/api/routes/documents.py`: the upload trace.
- `backend/app/services/concept_map_service.py`: the concept-map trace (counts only).
- `backend/scripts/langfuse_check.py` (new): auth check and the newest trace's tree; tie-break fix today.
- Tests: `test_tracing.py`, `test_chat_tracing.py`, `test_upload_tracing.py`, `test_langfuse_check.py`
  (new); `test_config.py`, `conftest.py` (keys pinned empty).
- `docker-compose.override.yml`: `backend/scripts` and `CHANGELOG.md` mounted read-only for the container
  suite.
- `render.yaml` (staging only), `.env.example`, `docs/runbooks/deploy.md` (Tracing, v0.5.0 checklist),
  `CLAUDE.md` (module map, Observability row, convention, commands, env table, langsmith lines).
- `backend/eval/results/2026-12-12-baseline-day23-fusion-span.md`: the eval check of the fusion move.
- `docs/briefs/day22.md` (Day 22 steps 4–7 recorded), this brief.

### Checks
| Check | Result |
|---|---|
| Suite, venv (Postgres `rag_test`) | 521 → **577** passed |
| Suite, container (`dev.ps1 test`, Linux / 3.11) | 576 = venv 576 at checkpoint 3 (was 515 + 4 uncollectable files) |
| `ruff check .` | clean |
| CI on PR #39 (3 checkpoints) | green each time: backend, frontend, docker (+ GitGuardian) |
| Retrieval eval, baseline, cache only | identical: Hit@5 50/55, MRR@5 0.808, 0 of 61 questions differ |
| Docker image | 535.2 → 538.6 MB (+3.4 MB); starts with "Tracing off (no Langfuse keys)" without keys |
| Live (step C) | full tree in `rag-dev`, user + session shown, no email; 18 spans |
| Staging (steps D–E) | 3 smokes PASSED on d58b6e3. Tracing reached staging only on deploy 3: the Blueprint sync had blanked the keys. See "Staging (steps D–E)" |

### UI integration
| Backend change | Frontend | What the user sees |
|---|---|---|
| Chat, upload and concept-map traces | none | Backend-only: no endpoint, field, status or flag changed; SSE frames byte-identical (`test_api_smoke.py`). Traces are read in Langfuse by the owner. Day 24 is the first user-facing link (thumbs → scores through `MessageList.js`'s existing buttons) |
| `scripts/langfuse_check.py` | none | Operator script, not in the image |

### Timeline bullets
- All 7 delivered (Scope 1–7). Production's Langfuse keys wait for v0.5.0 (Day 32), as planned; content
  capture there stays off until the owner decides (`docs/runbooks/deploy.md`).
- Deferred as planned: token usage and cost, thumbs as scores, `trace_id` on messages (Day 24); prompt
  management, JSON logs with `trace_id` (Day 25). Quiz tracing dropped (Day 46 rebuilds quizzes).

### Numbers for the tracker (O1 Notes)
- Units per trace (measured): answered turn 19–37 (web on) / 18–34 (web off), cache hit 7, refusal 3,
  new upload 7, unchanged re-upload 3, concept map 9–10. Today's traffic ≈ 1,000–1,300 units/month of
  50,000 (org-wide).
- Live first turn, local, web off: 3,377 ms; model calls 57%, two question embeddings 31% (CO5 finding).
- Eval unchanged (50/55, MRR@5 0.808); image +3.4 MB; suite 521 → 577.

### Staging (steps D–E)
Recorded on 2026-12-12, after the merge; committed with Day 24's first commit.

- **D:** both `rag-staging` keys typed into staging's Environment page, **Save only**, before `/ship merge`.
- **E:** PR #39 merged as `d58b6e3`. CI on `develop` (UTC): frontend 16:02:48, backend 16:03:32, docker
  16:05:07.

  | Deploy | Startup (UTC) | Log line | Smoke |
  |---|---|---|---|
  | 1: CI on `develop` | 16:04:29 | `Tracing off (no Langfuse keys)` | run 48995268118 PASSED: `/health` d58b6e3, upload 4.1 s, chat 3.0 s, codeword found |
  | 2: Blueprint sync applying `render.yaml` ("Deploy live 9:36 PM" IST) | 16:06:24 | `Tracing off (no Langfuse keys)` | run 48995470124 PASSED |
  | 3: keys re-entered, Save and deploy | 16:17:47 | `Tracing to Langfuse: environment staging, content on` | run 48996642487 PASSED: `/health` d58b6e3, upload 3.7 s, chat 3.2 s |

  - The smoke traces appear in `rag-staging`, **with content shown** (`LANGFUSE_CAPTURE_CONTENT=true`
    reached staging).
  - **Memory: no number available.** Render's free plan has no Metrics page ("Upgrade to any paid
    compute plan to view application metrics"). Used as a proxy instead: no out-of-memory or "instance
    failed" event in Render → Events since the merge, and 3 deploys and 3 smokes passed with the 13 new
    packages and the exporter thread on the 512 MB instance. Step E and approval change 4 now ask for that
    check, not a peak MB.
- **Finding: the Blueprint sync blanked the keys.**
  - After deploy 2, the Environment page listed `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` with
    **empty** values. The sync created the new `sync: false` variables empty, overwriting what step D had
    entered.
  - Startup didn't fail, because both keys empty is the valid "tracing off" (only one of the two refuses
    startup).
  - So two staging deploys ran untraced, with green smokes.
  - Fixed by re-entering the keys and deploying. Recorded in `docs/runbooks/deploy.md` (Tracing: set a new
    `sync: false` value after the sync deploy, redeploy, check the log line) and in a `render.yaml`
    comment.
  - Step D's order in this brief (keys before the merge) was wrong for `sync: false` variables that are
    new to an existing service.
- **Observed, not confirmed: staging deployed before every check had finished.** Deploy 1 was up at
  16:04:29, and the `docker` CI job finished at 16:05:07. This contradicts Day 22's note that "After CI
  Checks Pass" waits for all checks on a commit (`docs/runbooks/deploy.md`).
  - One observation, and the timings come from two systems (Render's log, GitHub's job times).
  - Low risk: Render builds the same Dockerfile, so a broken image would fail Render's build too.
  - Not acted on. Worth re-checking at the next staging deploy: compare Render's "Deploy started" with
    the last CI job's end time.
- **Screenshots** (gitignored, `docs/posts/assets/`): `post04-langfuse-chat-trace-dev.png` (step C's
  trace in `rag-dev`, tree + timeline, URL cropped) and `post04-langfuse-smoke-trace-staging.png`.

**Making "tracing off" visible to the smoke: Option A approved (owner, 2026-12-12), built on Day 24** as
a small item in the Day 24 brief. `/health` gains `"tracing": "on" | "off"`. Staging's smoke fails
unless it is `on`. Production's check expects `off` until v0.5.0, then `on`. The two options proposed:
- **A — `/health` reports it:** add `"tracing": "on" | "off"` to `/health` (a switch, never a key), and
  `post-deploy.yml` fails staging's smoke when it isn't `on`. Cheap and exact, but it makes a public
  endpoint reveal one internal setting, and production's check would need its own expectation.
- **B — the smoke asks Langfuse:** after the chat, the smoke uses `rag-staging`'s keys (new GitHub
  secrets on `api-staging`) to look for a trace carrying its codeword's session in the last few minutes.
  This proves end to end that the trace was exported, not just that tracing was on, but it adds two
  secrets, a Langfuse API dependency in CI, and a wait for the batch export.
