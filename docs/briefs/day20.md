# Day 20 — Project scope everywhere — release
Date: 2026-12-04 · Phase 6 — Projects · Items: none (no tracker ID; notes on CO5, S1, B15)
Branch: feature/day20-projects-everywhere (the timeline says `feature/day20-projects-scope`; same day, the
name the owner created is kept)

**Approved 2026-12-04:** 1A, 2A, 3A, 4A, 6A. Owner's changes:
1. the backup command without inner double quotes: the owner's form that worked for v0.2.2 / v0.3.0,
   recorded in step 1 (the Day 17 runbook now points to it);
2. the tag on `origin/master` without a checkout;
3. release notes outside the repo;
4. `ON DELETE SET NULL` on `concept_maps.project_id` + a test for both delete modes;
5. B14: plain `def` routes confirmed;
6. stop after checkpoint 5 (the release in a fresh session).

## Scope

1. **Caches include the project.** Already done on Day 18 (pulled forward, Decision 5A): the L1 key and the
   semantic cache carry `scope.cache_key` (+ an instructions hash). Today: nothing to build. A concept map or
   quiz with a project scope gets a scoped L1 key for free, because it goes through `hybrid_retrieve`.
   `doc_version` stays per user (timeline). Kept as the cache-efficiency follow-up under CO5.
2. **Concept maps from a project's documents.** `POST /api/concepts/generate` takes `project_id`, searches
   that project's documents, and stores the map in the project. `GET /api/concepts/maps` returns each map's
   project and filters by `project_id`. This needs a column, so a new Alembic revision (Decision 1).
3. **Quizzes from a project's documents.** `POST /quiz` takes `project_id`. The quiz is then written from
   that project's passages and returns the files and pages it used. Without a project it is unchanged
   (general knowledge). Kept small on purpose: Day 46 rebuilds quizzes (persisted, adaptive, cited per
   question, S1).
4. **Session list filter and search by project.** The chat sidebar gets a project filter and a title search,
   both client-side (Decision 4). There is no session search today, so the search is new.
5. **Chat export includes the project name**, in Markdown and PDF.
6. **UI:**
   - the concept-map and quiz forms get a source picker with "from project";
   - the project page lists the project's maps and has "New map in this project";
   - the map list and viewer show each map's project.
7. **Docs.**
   - Update CLAUDE.md: Current Status (at the start, owner's note 1), data model, Data & State, API
     endpoints, Feature Status.
   - Posts mapping: `docs/posts/README.md` already maps Days 18–20 to post 10, so it needs no change. It
     will be checked, not edited.
8. **The deferred Day 19 live check** (13 steps) and **today's live check**, run in one session before the
   release (owner's note 2). Steps are under "Verification".
9. **Release v0.4.0** (owner-run runbook, owner's note 3):
   - production backup of `rag`;
   - staging gets today's new revision;
   - release PR, then `alembic upgrade head` through the image (`1e74b84340ae` + today's revision);
   - production checks, annotated tag.
10. **Close-out:**
    - Outcome, posts 9 and 10, learning notes;
    - the final text of post 2 in `docs/posts/02-measuring-retrieval.md` under
      `## Draft — post text (final, scheduled for 2026-12-08)`. The owner pastes the text when asked (owner's
      note 4).

## Current behavior

- **Concept maps search every document.** `retrieval/concept_map_retriever.py:53` passes
  `scope=DocumentScope.all()` ("until Day 20"). `ConceptMap` (`db/models/concept_map.py:11`) has no
  `project_id`. `GenerateConceptMapRequest` (`schemas/concept_maps.py:9`) has no project field.
- **Map listing.** `list_user_concept_maps` (`services/concept_map_service.py:238`) returns `id, topic,
  created_at, node_count, edge_count, sources, confidence`, with no project. The list route
  (`api/routes/concepts.py:91`) and the service's list / get / delete / stats functions catch bare
  `Exception`.
- **Quizzes ignore documents.** `services/quiz_service.py:53` sends one prompt built from the topic only.
  `POST /quiz` (`api/routes/quiz.py:16`) takes no DB session, and nothing in `backend/tests/` calls it.
- **Sessions.**
  - `GET /sessions` (`api/routes/sessions.py:17`) already returns `project_id` and `project_name`.
  - `SessionSidebar.js` groups by date and has no filter or search.
  - `ChatWindow.js:60` already knows `chatProjectName`.
- **Export.**
  - `exportChatAsMarkdown` / `exportChatAsPDF` (`utils/exportUtils.js:8,53`) take `(messages, title)`.
    Neither writes a project.
  - `exportSessionsListAsMarkdown` (`exportUtils.js:165`) has no caller.
- **Frontend pages.**
  - `CreateMapForm.js:37` counts indexed documents across every project. Its "Your documents" card has no
    project choice.
  - `ConceptMapPage.js` has list, create and viewer views, and no URL state.
  - `ProjectDetailPage.js` has Files, Instructions and Chats sections, and no maps.
- **Production.** Supabase `rag` is at `21f0595f83d5` (v0.3.1), `rag_staging` at `1e74b84340ae` (head
  until today).

## Why it matters

- **Maps cross projects.** A student with "DL Unit 5" and "BDA" asks for a map of "gradient descent" from
  their documents. The map mixes both courses' notes, while a chat in either project would not. The app
  gives two different answers to "which documents count".
- **Quiz claims vs. behaviour.** `QuizPage.js:86` says "from your study materials", but the quiz never reads
  them. A quiz on a course's material can ask about things the course never covered.
- **Sidebar.** With 30+ chats across three courses, the sidebar is one date-sorted list. Finding the BDA
  chat from last week means scrolling and reading badges.
- **Export.** An exported Markdown chat doesn't say which course's files it answered from, so the citations
  can't be traced back.
- **Release.** Projects (Days 18–19) are on `develop` only. Production users have none of it until v0.4.0,
  and every day `develop` and `master` drift further apart, which makes the release riskier.

## The concept

### Scope as a value, threaded to every reader
Day 18 made the search scope a value (`DocumentScope`). The route builds it after checking ownership, and it
is required all the way down to the SQL. Today's work is mostly that same discipline applied to two more
readers (maps and quizzes). The lesson is general for multi-tenant RAG: **every path that reads the index
is a place where scope can leak.**
- Chat was fixed on Day 18. Maps kept `all()` with a dated comment, a known, documented gap.
- Production systems pass a tenant/scope object down rather than raw ids. They make it a required argument,
  so a new caller can't forget it, and grep for every call site of the search function before a release.
  Today: `hybrid_retrieve` has 3 callers (chat via `assemble_context`, maps, now quizzes) plus the eval.

### Where a derived artefact "belongs"
A concept map is a **snapshot**: it was built from some documents at some time. Giving it a `project_id`
answers "where does it show up", not "is it still true".
- When a project is deleted, its maps follow the chats' rule (moved to no project, `ON DELETE SET NULL`).
  They aren't deleted, because the user may still want them.
- When a document moves out of a project, existing maps keep their node sources, because snapshots aren't
  rewritten. This is the same trade-off as the semantic cache replaying old sources (CO5).
- Real systems either version the snapshot (store the `doc_version` it was built at and mark it "stale")
  or rebuild on demand. We note "stale map" as a later idea, not today's work.

### Grounded generation vs. general knowledge, for non-chat features
A quiz from documents is RAG with a different output shape. The same rules apply:
- retrieve within the scope;
- put the passages **in the user turn, delimited** (they are untrusted, G5);
- tell the model to use only them;
- return what was used, so the user can check.

The extra pitfall for generated *questions*: a model asked for 10 questions from 3 short passages pads with
general knowledge. The mitigations are:
- a passage budget large enough for the question count;
- an explicit "fewer questions is better than off-material questions" rule;
- refusing (422) when nothing was retrieved, rather than silently falling back to general knowledge.

Day 46 goes further: per-question citations, structured output (S1), persistence.

### Client-side vs. server-side filtering
`GET /sessions` already returns every session with its project. A filter over data the client already has
costs no request and no backend change. It stops scaling at hundreds of rows (pagination, then a server
filter). Pick the cheapest correct layer, and write down when to move it.

### Expand-only migrations and release safety
Today's revision only **adds** a nullable column with an FK and an index:
- no backfill;
- no lock beyond a brief `ALTER TABLE`;
- old rows mean "no project".

The release then runs two revisions in one deploy. The image's `CMD` runs `alembic upgrade head` before
uvicorn, and `assert_schema_at_head` refuses to start a mismatched app. The consequence for rollback is that
the old image can't run on the new schema, so the plan is forward-fix, with a dump as the last resort.

Pitfalls:
- running a revision on production that staging never ran. This happened on Day 16: staging was silently
  two revisions behind. So the runbook pastes `alembic current` output instead of assuming;
- forgetting the dump.

## Decisions

### 1. Where a concept map's project is stored
- **A — New nullable column `concept_maps.project_id`** (FK `projects.id`, `ON DELETE SET NULL`, index).
  The map list and the project page can filter on it in SQL, and a deleted project's maps fall back to "no
  project" like its chats. The cost is a second revision in the release (`1e74b84340ae` + this one), so
  staging needs one more `alembic upgrade head` before the release PR.
- **B — No schema change:** keep only the scope used at generation time in the response, and don't list maps
  on the project page. No migration, but the timeline's "the Projects page lists the project's maps" can't
  be done, and the project of a map is lost once generated.
- **Recommendation: A.** It is the only way to meet the timeline bullet. An expand-only nullable column is
  the lowest-risk migration there is, and staging runs it first.

### 2. What a concept map searches when no project is chosen
- **A — Keep "All my documents" as the default, plus a picker of active projects.** The picker is
  "All my documents / <project> …". Today's behaviour is unchanged for anyone who doesn't pick a project,
  and maps stay a cross-course tool when wanted. It is not symmetric with chat (a chat outside projects
  searches unassigned files only).
- **B — Mirror the chat: no project = unassigned documents only.** Consistent with chat, but a user without
  projects loses nothing while a user with projects silently loses every project's files from
  "no project" maps, which is a behaviour change nobody asked for.
- **Recommendation: A.** Maps are an explicit "search these" action with a visible picker, not an implicit
  chat scope. The hint under the card says what will be searched ("Search 3 indexed documents in Biology" /
  "Search all 5 indexed documents").

### 3. How a project quiz uses the documents
- **A — Strict.** A project quiz retrieves up to 8 passages from the project (no web), writes questions only
  from them, returns the files and pages used, and refuses with 422 when nothing matches. The user sees
  exactly what the quiz is based on, and a quiz on a topic the course doesn't cover is refused instead of
  invented. The downside: a narrow topic with 1–2 passages gives fewer questions than asked (the prompt
  allows that).
- **B — Loose.** The project's passages are added as context, but general knowledge may fill the gaps (like
  chat's "loose" grounding). This always gives the requested number of questions, but the user can't tell
  which questions came from their course.
- **Recommendation: A.** "From project" should mean from the project. The general-knowledge quiz stays
  available as the picker's other option. Day 46 adds per-question citations on top of A.

### 4. Session filter and search
- **A — Client-side** filter (All chats / No project / each project that has chats) and a title search in
  the sidebar, over the list `GET /sessions` already returns. There's no backend change, and it's instant.
  It stops scaling at hundreds of sessions, which is noted for when pagination comes.
- **B — Server-side** `GET /sessions?project_id=&q=`. Ready for pagination, but it adds a request per
  keystroke or filter change and a backend change for a list that is fully loaded anyway.
- **Recommendation: A.**

### 5. The release's second revision and the runbook
Decision 1A changes the owner's note 3 ("migration `1e74b84340ae` through the image"): the image runs
`21f0595f83d5 → 1e74b84340ae → <today's revision>` in one deploy. The runbook therefore adds one owner step
before the release PR: `alembic upgrade head` on `rag_staging`, with the `alembic current` output pasted.
No decision unless you prefer B in Decision 1.

### 6. CO6 re-measure during the release (optional)
- **A — Run `scripts.measure_latency` on v0.4.0 after the deploy**, closing the open "CO6 chat re-measure"
  item. It spends 16 chat turns of production's Gemini free tier.
- **B — Skip it today**, and leave the item open.
- **Recommendation: A** if the production quota allows that day (one run). The numbers are comparable with
  Day 17's.

## Plan

Each checkpoint ends with the checks listed and a stop for your go-ahead. You commit (`/pre-commit`,
`/ship`). Checkpoint 1's commit includes the CLAUDE.md status update (owner's note 1).

### Checkpoint 1: concept maps per project (backend + migration) (≈ 10 file operations)
- `CLAUDE.md`: Current Status. develop = `6dcd0b3` (Day 19 merged, PR #29, CI green on develop), nothing
  uncommitted, Day 20 in progress.
- `backend/app/db/models/concept_map.py`: `project_id` (nullable FK `projects.id`, `ON DELETE SET NULL`,
  indexed).
- `alembic/versions/<rev>_concept_maps_project.py`: autogenerated against local `rag`, reviewed by hand
  (add column + FK + index only, nothing dropped). Then `upgrade head`, `check`, and
  `docker compose build backend`.
- `backend/app/schemas/concept_maps.py`:
  - request `project_id: int | None`;
  - summary and detail gain `project_id` and `project_name`.
- `backend/app/retrieval/concept_map_retriever.py`: takes a `scope: DocumentScope` (required, no default).
  The "until Day 20" comment goes.
- `backend/app/services/concept_map_service.py`:
  - `generate_concept_map(…, project: Project | None)` builds the scope (`project(id)` or `all()`) and saves
    `project_id`;
  - the list takes an optional `project_id` filter and joins the project name;
  - get returns the project.
  - The bare `except Exception` blocks in the functions touched go (errors propagate; the route maps
    `SQLAlchemyError`).
- `backend/app/api/routes/concepts.py`:
  - generate: `project_id` → `require_project_target` (404 not owned, 409 archived);
  - list: `?project_id=` → `project_service.require_owned` (404);
  - the bare excepts in these two routes are replaced.
- `backend/app/db/scope.py`: docstring of `all()` (maps no longer "until Day 20").
- `backend/tests/test_concept_maps.py`:
  - a project map cites only that project's file, never an unassigned one or another project's;
  - another user's / archived project → 404 / 409;
  - the list filter;
  - **(owner's change 4)** deleting a project with `documents=delete` and with `documents=unassign`: in
    both, its maps survive with `project_id = NULL` (listed under no project, still open). This is the
    `ON DELETE SET NULL` rule, the same as documents and sessions.
- **B14 (owner's change 5):** every new or changed route stays a plain `def` (generate, list, get, quiz).
  `tests/test_event_loop.py`'s guard runs in the suite. I confirm each route by name in the checkpoint
  summary.
- `backend/tests/test_migrations.py`: only if it enumerates revisions (checked when editing).
- Checks: `py_compile`, `pytest` (whole suite on `rag_test`), `ruff check .`, `alembic check`.

### Checkpoint 2: quizzes per project (backend + frontend) (≈ 8)
- `backend/app/schemas/quiz.py`:
  - `project_id: int | None`;
  - field limits (`topic` 1–200 characters, `num_questions` 3–10, as the UI already enforces);
  - response model with `sources` (`file_name`, `page`) and `project_name`.
- `backend/app/services/quiz_service.py`:
  - `retrieve_quiz_context(retrieval_service, user, scope)` → `hybrid_retrieve(include_web=False,
    top_k=8, rerank_top_k=8)`;
  - a grounded prompt: passages fenced in the user turn; "only from these passages; fewer questions rather
    than off-material ones"; G5;
  - `NoQuizContext` when empty;
  - the general-knowledge path unchanged.
- `backend/app/api/routes/quiz.py`: `db` dependency, `require_owned` (an archived project may still be
  quizzed; nothing is stored in it), 422 on no context, response with `sources`.
- `backend/tests/test_quiz.py` (new):
  - the general quiz is unchanged;
  - a project quiz's prompt holds only that project's passages, and `sources` lists only its file;
  - no passages → 422 and no LLM call;
  - another user's project → 404.
- `frontend/src/components/QuizGenerator.js`: "Questions from" picker, "General knowledge" or an active
  project (from `listProjects`), with loading / error ("Couldn't load your projects") / no-projects states.
- `frontend/src/pages/QuizPage.js`: sends `project_id`; the subtitle wording is made true;
  `?project=<id>` preselects.
- `frontend/src/components/QuizDisplay.js`: "Based on: Biology — photosynthesis_basics.pdf (p. 1, 2), …"
  under the title for a project quiz.
- `frontend/src/components/QuizGenerator.test.js` (new): picker states, `project_id` sent, the 422 message
  shown.

### Checkpoint 3: concept-map UI (≈ 9)
- `frontend/src/components/CreateMapForm.js`:
  - "Search in" picker under "Your documents": "All my documents" or an active project;
  - the indexed-document count recomputed per choice (`/documents` already returns `project_id`);
  - `project_id` sent;
  - an `initialProjectId` prop.
- `frontend/src/pages/ConceptMapPage.js`: `?project=<id>` opens the create view preselected; `?map=<id>`
  opens a map (so the project page can link to one).
- `frontend/src/components/MapListView.js`: a project badge per card ("📁 Biology").
- `frontend/src/components/ConceptMapViewer.js`: "Project: Biology" in the header when set.
- `frontend/src/pages/ProjectDetailPage.js`: a "Concept maps" section from `GET /api/concepts/maps?
  project_id=`, with:
  - loading, empty ("No maps yet") and error + retry states;
  - each map links to `/concept-maps?map=<id>`;
  - "New map in this project" → `/concept-maps?project=<id>`, disabled when archived.
- `frontend/src/services/conceptMapsApi.js` (new, small): `listMaps({ projectId })`.
- Tests:
  - `CreateMapForm.test.js`: picker, counts, `project_id` in the body;
  - `MapListView.test.js`: the badge;
  - `ProjectDetailPage.test.js`: maps section states and links.

### Checkpoint 4: sidebar filter + search, export, docs (≈ 7)
- `frontend/src/components/SessionSidebar.js`:
  - a filter select (All chats / No project / each project among the sessions);
  - a title search box;
  - "No chats match" with a "Clear filters" button;
  - date groups computed on the filtered list.
- `frontend/src/utils/exportUtils.js`:
  - `exportChatAsMarkdown` / `exportChatAsPDF` take the project name and write "Project: Biology" /
    "Project: none" under the title;
  - the unused `exportSessionsListAsMarkdown` is deleted (dead code, global rule).
- `frontend/src/components/ChatWindow.js`: passes `chatProjectName` to both exports.
- `frontend/src/components/SessionSidebar.test.js` (new): filter, search, empty state.
- `frontend/src/utils/exportUtils.test.js` (new): the Markdown export has the project line.
- `CLAUDE.md`: data model (`concept_maps.project_id`), Data & State, API endpoints (`project_id` on
  generate / maps / quiz), Feature Status (maps and quizzes per project, the sidebar filter), "How Requests
  Flow" (Concept map, Quiz), the `DocumentScope` convention ("`all()` … until Day 20" goes).
- Checks: `npm test -- --watchAll=false`, `CI=true npm run build`.

### Checkpoint 5: combined live check (owner in the browser, me on the servers)
Day 19's 13 steps + today's 8 steps, in the order under "Verification". Before it, a full backend suite and a
frontend run.

**Stop after checkpoint 5 (owner's change 6).** Checkpoint 6 runs at the start of a fresh session.

### Checkpoint 6: release v0.4.0 (owner-run; runbook below) and close-out — fresh session
- `docs/briefs/day20.md` Outcome.
- `docs/posts/09-launch-recap.md`, `10-projects-connectors-memory.md`: material logs.
- `docs/posts/02-measuring-retrieval.md`: the final post-2 text section (I'll ask you for the text).
- `docs/learning/ai-concepts.md` (gitignored).
- The CLAUDE.md Current Status close-out only if you ask.

**New dependencies: none.**

## UI integration

| Backend change | Frontend file | What the user sees |
|---|---|---|
| `POST /api/concepts/generate` `project_id` | `CreateMapForm.js` | "Search in: All my documents / Biology …" under "Your documents"; the hint counts that choice's indexed files; 404 / 409 / 422 messages in the existing error box; loading: "Checking your documents…" / projects failing → only "All my documents" with a note |
| `GET /api/concepts/maps` `project_id`, `project_name`; `?project_id=` | `MapListView.js`, `ProjectDetailPage.js` (via `conceptMapsApi.js`) | Project badge on map cards; the project page's "Concept maps (N)" with loading / empty / error + retry, links to each map, "New map in this project" |
| `GET /api/concepts/maps/{id}` `project_name` | `ConceptMapViewer.js` | "Project: Biology" in the viewer header |
| `POST /quiz` `project_id`, `sources`, `project_name` | `QuizGenerator.js`, `QuizPage.js`, `QuizDisplay.js` | "Questions from: General knowledge / Biology …"; "Based on: …" under a project quiz; 422 "No passages in Biology match this topic…" in the existing error box |
| `GET /sessions` (unchanged; `project_id` already there) | `SessionSidebar.js` | Filter + search above the list; "No chats match" + Clear |
| — (export is client-side) | `exportUtils.js`, `ChatWindow.js` | "Project: Biology" line in exported Markdown and PDF |
| Alembic revision `concept_maps.project_id` | — | Backend-only: schema; visible through the map rows above |
| L1 / semantic cache scope | — | Already done Day 18; backend-only |

## Verification

**Automated:**
- the backend suite (439 + today's tests) on `rag_test`;
- `alembic upgrade head` + `alembic check` on local `rag`, and in CI;
- ruff;
- frontend Jest (122 + today's);
- `CI=true npm run build`;
- CI on the PR (the three required jobs).

**No eval run:** the chat path, retrieval and prompts are untouched (E4 measures the chat's
`assemble_context`). The quiz prompt has no eval. Its strictness is checked by test and live.

**Combined live check (owner's note 2).** Setup as Day 19:
- venv backend on 8010 (the eval key, checked as not `.env`'s production key, printing only OK / STOP),
  `WEB_SEARCH_ENABLED=false`, `ALLOWED_ORIGINS=http://localhost:3010`, local `rag` at head (today's
  revision);
- CRA on 3010 (`PORT=3010`, `REACT_APP_API_URL=http://localhost:8010`, `BROWSER=none`);
- Redis up;
- one throwaway account, deleted at the end, then a row / file / Redis check.

Demo PDFs: `backend/data/demo/day19-live-check/`. I start and stop the servers; you do the browser steps.

Order: Day 19 steps 1–9, then today's steps 20.1–20.8 (they need Biology with both files and a chat), then
Day 19 steps 10–13 (move, archive, delete).

**Day 19 steps 1–9:** exactly as in `docs/briefs/day19.md`, "Deferred live check".

**Day 20 steps** (after Day 19 step 9, Biology has 2 files and 1 chat; `chlorophyll_control.pdf` is in No
project):

20.1. **Map from the project page.** In the Biology page's Concept maps section, check:
   - before generating, "No maps yet";
   - "New map in this project" → `/concept-maps?project=<id>`, with the create view preselected to Biology
     and the hint "Search 2 indexed documents in Biology";
   - turn web off and generate `chlorophyll and photosynthesis`;
   - every node source is a Biology file (`📄 photosynthesis_basics.pdf · page N` / `cellular_respiration`),
     **never** `chlorophyll_control.pdf`.

20.2. **Map lists:**
   - `/concept-maps` shows the map with a "Biology" badge;
   - the Biology page lists it, and its link opens the viewer with "Project: Biology".

20.3. **Contrast (optional, one more Gemini call):** the same topic with "All my documents" may cite
   `chlorophyll_control.pdf`. This shows the picker actually changes the scope.

20.4. **Quiz from the project:** `/quiz`, "Questions from: Biology", topic `photosynthesis`, 3 questions.
   - The questions are about the Biology files.
   - "Based on" lists only Biology files.
   - A topic the files don't cover (`French Revolution`) → the 422 message, no quiz.

20.5. **General quiz unchanged:** "General knowledge", any topic → a quiz with no "Based on".

20.6. **Semantic cache never crosses projects:**
   - New chat, No project. Ask the step 8 question again (`What role does chlorophyll play in
     photosynthesis?`).
   - The backend log shows `CACHE MISS` (not a replay of the Biology answer).
   - The answer cites `chlorophyll_control.pdf` only.
   - Then a second Biology chat with the same question → `CACHE HIT` and the Biology answer, which is the
     correct scope.

20.7. **Sidebar filter and search:**
   - filter "Biology" → only Biology chats;
   - "No project" → the 20.6 chat;
   - search `chloro` → only matching titles;
   - a nonsense search → "No chats match" + Clear.

20.8. **Export:** in the Biology chat, export Markdown and PDF. Both have "Project: Biology" under the
   title, and times match the local clock (the Day 19 fix).

**Then Day 19 steps 10–13**, plus one check at step 12: after deleting Biology with "keep files", its map
still opens and shows no project badge.

Close: delete the account from Account Settings, then check 0 rows, 0 files and 0 Redis keys for that user id.

## Release runbook v0.4.0 (owner-run)

PowerShell from the repo root. Never print a URL, key or `.env` value: secrets go through
`Read-Host -AsSecureString` into an env var that is removed afterwards. Paste back only success lines and
counts. One command per line.

**0. Preconditions** (paste the outputs):
- Day 20 merged into `develop`, CI green on `develop`.
- `rag_staging` at today's head. In a fresh shell, from the repo root:
  ```powershell
  .\venv\Scripts\Activate.ps1
  $secure = Read-Host "rag_staging DATABASE_URL (postgresql+psycopg://, session pooler)" -AsSecureString
  $env:DATABASE_URL = [System.Net.NetworkCredential]::new('', $secure).Password
  Remove-Variable secure
  $env:DATABASE_SCHEMA = "rag_staging"
  alembic upgrade head
  alembic current
  alembic check
  Remove-Item Env:DATABASE_URL, Env:DATABASE_SCHEMA
  ```
  Expect one "Running upgrade 1e74b84340ae -> <rev>" line, `current` = `<rev> (head)`, and
  "No new upgrade operations detected.". (`.env` holds `RAG_STAGING_DATABASE_URL`. Copying it by hand
  through `Read-Host` keeps it off the command line.)

**1. Back up production's `rag`** (v0.3.1, at `21f0595f83d5`), with the compose image's `pg_dump`:
**The form that worked for v0.2.2 and v0.3.0** (owner, recorded 2026-12-04). It is written down here
because the Day 17 runbook holds the broken form: `sh -c 'pg_dump "$DUMP_URL" …'`, whose inner double
quotes Windows PowerShell 5.1 mangles. Here the command is built in PowerShell variables, with no inner
double quotes and short lines. `$cmd` is single-quoted, so `$DUMP_URL` is expanded by `sh` inside the
container, from the env var passed by `-e DUMP_URL`; it never appears on a command line.
```powershell
$secure = Read-Host "Production DATABASE_URL (rag_app, session pooler)" -AsSecureString
$plain = [System.Net.NetworkCredential]::new('', $secure).Password
$env:DUMP_URL = $plain -replace '^postgresql\+psycopg://', 'postgresql://'
Remove-Variable secure, plain
New-Item -ItemType Directory -Force backend\data\backups | Out-Null
git check-ignore backend/data/backups/rag-prod-v0.3.1-<date>.dump
$img = 'pgvector/pgvector:0.8.2-pg17'
$vol = "${PWD}\backend\data\backups:/backup"
$cmd = 'pg_dump $DUMP_URL --schema=rag -Fc --no-owner -f /backup/rag-prod-v0.3.1-<date>.dump'
docker run --rm -e DUMP_URL -v $vol $img sh -c $cmd
"exit: $LASTEXITCODE"
Remove-Item Env:DUMP_URL
docker run --rm -v $vol $img pg_restore --list /backup/rag-prod-v0.3.1-<date>.dump | Select-String ' TABLE (DATA )?rag '
```
(`<date>` = the day you run it, e.g. `2026-12-05`, the same in all three places.)
- `check-ignore` prints the path, which means it is ignored.
- Expect 9 tables, each as `TABLE` and `TABLE DATA`: `users`, `sessions`, `messages`, `documents`,
  `document_chunks`, `failed_queries`, `concept_maps`, `concept_map_nodes`, `alembic_version`. No
  `projects` yet.
- A non-zero exit or a missing table means stop.

**2. Render env vars:** none new in v0.4.0. **Redis:** no flush (user ids weren't reset, so G9's condition
doesn't apply).

**3. Release PR** (`develop` → `master`, merge commit, never `--delete-branch`):
```powershell
gh pr create --base master --head develop --title "release v0.4.0" --body-file C:\Users\arhaa\release-notes-v0.4.0.md
gh pr checks <N> --watch
gh pr merge <N> --merge
```
(The release notes are written outside the repo, `C:\Users\arhaa\release-notes-v0.4.0.md`, so `develop` stays
clean after the merge. They are written at the start of the release session.)

**4. Watch the Render deploy log:**
- two lines: `Running upgrade 21f0595f83d5 -> 1e74b84340ae` and `Running upgrade 1e74b84340ae -> <rev>`;
- then uvicorn up;
- then check health:
```powershell
Invoke-RestMethod https://rag-study-assistant-api.onrender.com/health
```
Vercel redeploys the frontend from `master` at the same time.

**5. Production live check** (a demo account, demo PDFs, web on as in production):
   1. `/projects`: create `Demo course`, upload `photosynthesis_basics.pdf` into it → "Indexed N
      passages".
   2. "New chat in this project", ask a question → it cites only that file.
   3. A documents-only map from the project → its sources are only that file, and it is listed on the
      project page.
   4. A quiz from the project → "Based on" lists that file.
   5. Older v0.3.x chats and documents show "No project" and still work. Open one chat and ask one question.
   6. Delete the project with "Delete the files" → Supabase → Storage → `rag-prod` → `uploads/<user id>/`:
      its object is gone.

**6. CO6 re-measure** (Decision 6A; one run, a demo account's JWT):
```powershell
.\venv\Scripts\Activate.ps1
Set-Location backend
$secure = Read-Host "Demo account JWT" -AsSecureString
$env:RAG_LATENCY_TOKEN = [System.Net.NetworkCredential]::new('', $secure).Password
Remove-Variable secure
python -m scripts.measure_latency --base-url https://rag-study-assistant-api.onrender.com
Remove-Item Env:RAG_LATENCY_TOKEN
Set-Location ..
```

**7. Tag** (annotated):
No checkout: the tag goes on the fetched `origin/master` (the release merge commit).
```powershell
git fetch origin
git tag -a v0.4.0 origin/master -m "v0.4.0 - projects: courses with their own files, instructions, chats, maps and quizzes"
git push origin v0.4.0
```

**Rollback:**
- The v0.3.1 image refuses to start on a schema at the new head (`assert_schema_at_head`), so redeploying
  it is not a rollback. The plan is a forward fix on `hotfix/<slug>`.
- Last resort: an owner-run `alembic downgrade 21f0595f83d5` on `rag`. It drops `projects` and every
  `project_id`; documents, chats and maps survive as "no project". Then redeploy v0.3.1.
- Step 1's dump restores everything if a downgrade goes wrong (`pg_restore --clean --schema=rag`).

## Risks & open questions

- **Two revisions in one deploy** (Decision 1A). Both are expand-only: nullable columns and a new table on
  small tables. Staging runs the new one first (step 0). Production has 1 active document and few rows, so
  each `ALTER` is instant.
- **Concept maps are snapshots.** A map keeps its node sources after a document moves out of its project or
  is deleted. That is documented, not fixed today. A "stale map" marker (store the `doc_version` it was
  built at) is a later idea.
- **Quiz quality from few passages:** 8 passages at most. A broad topic on a large course will miss
  material. Day 46 replaces this flow.
- **Prompt change without an eval:** the quiz prompt is new text. It has no eval, only tests on its shape and
  the live check. Note it under S1 / Day 46.
- **`doc_version` per user** (timeline): any upload anywhere invalidates every scope's L1 and semantic-cache
  entries. Correct but wasteful, kept as the CO5 follow-up.
- **B15 / B11 / B12 still open:** reloaded chats show "Source" chips. Live steps judge citations from the
  live answer, as on Days 18–19.
- **Owner's note 3 said "migration `1e74b84340ae` through the image".** With Decision 1A it is two
  revisions. If you'd rather release without a new revision, choose 1B (then the project page can't list
  maps).
- **Found in checkpoint 2, fixed (test-only, outside the plan): a cross-test semantic-cache replay.**
  - Symptom: with `test_quiz.py` added, the full suite failed `test_round_trips.py::test_chat_turn_round_trips`.
    Its first chat turn made 9 round trips instead of 11, and the two retrieval statements were missing.
    It failed 3 times out of 3 in the full suite, and passed alone or next to `test_quiz.py` only.
  - Cause: `test_migrations.py` downgrades to base and upgrades again mid-session, which restarts every
    id sequence. The suite's one fake Redis (`conftest.redis_server`) kept `semantic_cache:{user_id}`
    entries. `test_quiz.py`'s new users shifted the sequence, so the round-trip test's user got an
    earlier user's id and replayed that user's cached answer.
  - This is G9 in miniature, and it is not a production bug: Postgres sequences never restart in
    production.
  - Fix: `test_migrations.py`'s `at_head_afterwards` fixture flushes the fake Redis after re-upgrading,
    the same rule as G9 ("when user ids restart, flush the caches"). Result: 456 passed.

- **Pre-existing, outside the plan:**
  - `ChatPage.js handleDeleteSession` `console.log`s;
  - the concept-map routes' get / delete / statistics bare `except Exception` (only the routes touched
    today are cleaned);
  - `retrieval_service.py`'s web step catching bare `Exception` (Day 17 note).

## Outcome

Done 2026-12-04 / 2026-12-05 on `feature/day20-projects-everywhere`, draft PR #30 into `develop`, CI green
(`backend`, `frontend`, `docker`) on all four commits:
- `b537266`: concept maps per project, backend and migration;
- `d1170e3`: quizzes from a project, plus the test-isolation fix;
- `3cb1b1d`: concept-map UI;
- `537408d`: sidebar filter and search, export, CLAUDE.md.

Decisions as approved: 1A, 2A, 3A, 4A, 6A. All six owner's changes applied.

**Live check: DONE 2026-12-05**, the deferred Day 19 check and today's together. It ran on a venv backend
on 8010 (eval key checked OK, web search off, local `rag` at `c9988b86e73e`) and a CRA dev server on 3010,
with one throwaway account (user id 36). Results:
- **Day 19's 13 steps: all ok.**
- **Day 20: 7 of 8 steps ok.** 20.3, the optional "All my documents" contrast map, was skipped. See
  "Combined live check" below.
- Account deletion verified independently.

**Release v0.4.0: done 2026-12-05**, in a fresh session (owner's change 6). See "Release v0.4.0" below.

### Release v0.4.0 (2026-12-05, release PR #31 `develop` → `master`, annotated tag `v0.4.0` on `b3fe40e`)

Owner-run from the runbook above. Results as reported by the owner, recorded on Day 21:

| Runbook step | Result |
|---|---|
| 0. `rag_staging` to head | upgraded to `c9988b86e73e` |
| 1. Production backup | `rag-prod-v0.3.1.dump` (gitignored, `backend/data/backups/`): 9 tables, as expected (no `projects` yet) |
| 2. Render env vars / Redis | none new; no flush (user ids not reset) |
| 3. Release PR | #31 merged with a merge commit → `b3fe40e` |
| 4. Render deploy | both migrations ran (`21f0595f83d5 → 1e74b84340ae → c9988b86e73e`), service up |
| 5. Production live check | **6 / 6**: projects page; upload into a project, stored in `rag-prod`; the project chat cites only its file; an older v0.3.x chat still works; delete the project with its files; the object is gone from the bucket |
| 6. CO6 re-measure | **skipped**, no new latency numbers. Day 17's v0.3.0 figures remain the latest |
| 7. Tag | annotated `v0.4.0` on `b3fe40e` (`origin/master`) |

Production has been v0.4.0 since then. Supabase `rag` is at `c9988b86e73e`.

### Changes from the plan
- **Test-isolation fix (checkpoint 2, outside the plan):** the cross-test semantic-cache replay under
  Risks. `test_migrations.py` now flushes the fake Redis after it restarts the id sequences.
- **`pages/QuizPage.test.js` instead of `QuizGenerator.test.js`:** it tests the page, picker and display
  together through fetch.
- **`pages/ConceptMapPage.test.js` added (not planned):** the project page's links depend on `?map=` and
  `?project=`.
- **`CreateMapForm`:** "Your documents" is derived (scope has files, and the user's own toggle), not set
  in an effect. My first version lagged one render behind the count, and an existing test caught it.
- **`QuizDisplay`'s header counts the questions actually parsed:** a strict project quiz may hold fewer
  than asked.
- **`ConceptMapPage`:** a `?map=` that 404s shows "That concept map was not found." on the list. The old
  `console.error` there is gone.
- **Removed bare `except Exception`** in the concept-map generate / list / get routes and in the service
  functions touched (save / list / get). Delete and statistics are left as they were (Risks).

### Files changed

**Checkpoint 1: concept maps per project** (`b537266`)
- `CLAUDE.md`: Current Status at the start (owner's note 1).
- `alembic/versions/c9988b86e73e_concept_maps_project.py` (new): `concept_maps.project_id`, FK to
  `projects` with `ON DELETE SET NULL`, index. Expand-only.
- `backend/app/db/models/concept_map.py`: the `project_id` column.
- `backend/app/schemas/concept_maps.py`: `project_id` on the request; `project_id` / `project_name` on the
  generate, summary and detail responses.
- `backend/app/retrieval/concept_map_retriever.py`: `scope` is required and keyword-only.
- `backend/app/services/concept_map_service.py`: the project's scope or `all`, `project_id` saved, the list
  filter and the project name joined.
- `backend/app/api/routes/concepts.py`: generate checks the project with `require_project_target`; the list
  takes `?project_id=` (`require_owned`).
- `backend/app/db/scope.py`, `retrieval/retrieval_service.py`, `tests/test_project_retrieval.py`: the
  "until Day 20" comments.
- `backend/tests/test_concept_maps.py`: +5 tests.
- `docs/briefs/day20.md`: this brief.

**Checkpoint 2: quizzes from a project** (`d1170e3`)
- `backend/app/services/quiz_service.py`: `generate_project_quiz`, `build_project_quiz_prompt` (fenced
  passages), `quiz_sources`, `NOT_COVERED` → `NoQuizContext`.
- `backend/app/schemas/quiz.py`: request limits and `project_id`; `QuizResponse` with `project_name` and
  `sources`.
- `backend/app/api/routes/quiz.py`: `db` dependency, `require_owned` (404), the connection released before
  retrieval and the LLM call, 422 / 503.
- `backend/tests/test_quiz.py` (new, 12).
- `backend/tests/test_migrations.py`: flush the fake Redis after the re-upgrade.
- `frontend/src/components/QuizGenerator.js`: the "Questions from" picker with its states and preselection.
- `frontend/src/pages/QuizPage.js`: `project_id`, `?project=`, the server's 422 detail, the subtitle.
- `frontend/src/components/QuizDisplay.js`: the "Based on …" box and the parsed count.
- `frontend/src/pages/QuizPage.test.js` (new, 8).
- `docs/briefs/day17.md`: correction note on its backup line.
- `docs/briefs/day20.md`: the backup form that worked.

**Checkpoint 3: concept-map UI** (`3cb1b1d`)
- `frontend/src/services/conceptMapsApi.js` (new): `listMaps({ projectId })`.
- `frontend/src/components/CreateMapForm.js`: "Search in" picker, per-scope counts, `project_id`,
  `initialProjectId`.
- `frontend/src/pages/ConceptMapPage.js`: `?map=` and `?project=` drive the view.
- `frontend/src/components/MapListView.js`: "📁 Project" badge.
- `frontend/src/components/ConceptMapViewer.js`: "Project: X" in the header.
- `frontend/src/pages/ProjectDetailPage.js`: the "Concept maps" section (loading, error and retry, empty,
  list, "New map in this project").
- Tests:
  - `CreateMapForm.test.js` (+6), `MapListView.test.js` (+1), `ProjectDetailPage.test.js` (+4, with a default
    maps reply in its strict mock);
  - `pages/ConceptMapPage.test.js` (new, 4).

**Checkpoint 4: sidebar, export, docs** (`537408d`)
- `frontend/src/components/SessionSidebar.js`: project filter, title search, "No chats match" and Clear
  filters, `filterSessions`.
- `frontend/src/utils/exportUtils.js`: the `chatMarkdown` / `projectLine` "Project: X" line in Markdown and
  PDF; the unused `exportSessionsListAsMarkdown` deleted.
- `frontend/src/components/ChatWindow.js`: passes `chatProjectName` to both exports.
- Tests: `components/SessionSidebar.test.js` (new, 6), `utils/exportUtils.test.js` (new, 2),
  `components/ChatWindow.test.js` (+1).
- `CLAUDE.md`: data model, Projects row, request flow (map, quiz), Feature Status, scope convention, Data &
  State (`rag_staging` one revision behind), API endpoints, frontend test list.

**Close-out** (this commit)
- `docs/briefs/day20.md`: this Outcome.
- `docs/briefs/day19.md`: its deferred live check marked done.
- `docs/posts/09-launch-recap.md`, `10-projects-connectors-memory.md`: material logs.
- `docs/posts/02-measuring-retrieval.md`: the final post-2 text (owner's note 4).
- `CLAUDE.md`: Current Status (owner's request).
- Not in git:
  - `docs/learning/ai-concepts.md`: §4, §14 and §18 Day 20 updates, and §10 written for the first time;
  - the screenshots in `docs/posts/assets/`.

### Checks

| Check | Result |
|---|---|
| Backend suite (`rag_test`) | **439 → 456 passed** (+5 concept maps, +12 quiz) |
| ruff 0.15.18 | clean |
| Alembic (local `rag`, CI) | `upgrade head` → `c9988b86e73e`; `alembic check`: no new operations. CI ran it from an empty database |
| B14 (owner's change 5) | Generate, list and get concept-map routes and `POST /quiz` are plain `def`; `test_event_loop.py` passes |
| Frontend tests | **122 → 154**, 16 → 20 suites |
| `CI=true npm run build` | compiles |
| CI on PR #30 | green on every commit |
| Live check | Day 19: 13 / 13. Day 20: 7 / 8, the optional 20.3 skipped |
| Account deletion (user 36) | 0 rows in every table, 0 orphaned map nodes, no upload folder, no `semantic_cache:36` in Redis DB 0 or 1 |

One frontend run failed 2 tests (`AccountSettingsModal`, `LoginPage`) while it shared the machine with the
backend suite, under load. Neither file changed. Both passed alone, and the full suite passed when re-run
on its own. From then on, the backend and frontend suites ran one after the other.

### Combined live check (2026-12-05, the owner in the browser)

| Step (brief number) | Result |
|---|---|
| Day 19 steps 1–9 (create, upload, upload times, instructions, project chat with 3 bullets, chat list, cards) | ok |
| 20.1–20.2: a map from the project page, preselected "Search in: Biology"; sources only Biology files; badge, project page list, `?map=` refresh | ok |
| 20.3: the "All my documents" contrast | skipped (optional) |
| 20.4–20.5: a Biology quiz with "Based on" only Biology files; `French Revolution` refused; general quiz without sources | ok |
| 20.6: same question, No project vs Biology | ok. No-project chat (session 27): no replay, full generation (3.9 s), cited only `chlorophyll_control.pdf`. Second Biology chat (session 28): `CACHE HIT … score=1.000` (1.6 s), Biology's answer |
| 20.7–20.8: sidebar filter and search; Markdown and PDF exports with "Project: Biology" / "Project: none" | ok |
| Day 19 steps 10–13 (move out; archive, with both "new" buttons disabled and the `?project=` fallbacks for chat and maps; delete with "keep files"; not found) | ok. After the delete, the map still opened, with no badge |

Found during the check: a miss caused by **scope** writes no log line. `lookup` filters entries by scope
before embedding the question and returns without logging (`semantic_cache.py:87–94`). Isolation is
correct, but the miss is invisible in the logs, the same gap Day 1 noted for an empty list. Left for
tracing (Day 23).

### UI integration

| Backend change | Frontend file | What the user sees |
|---|---|---|
| `POST /api/concepts/generate` `project_id` | `CreateMapForm.js`, `ConceptMapPage.js` | "Search in: All my documents / <project>", that choice's indexed count, "Add files to X" when empty, `?project=` preselection with a fallback note; 404 / 409 / 422 in the error box |
| `GET /api/concepts/maps` `?project_id=`, `project_id`, `project_name` | `ProjectDetailPage.js` (`conceptMapsApi.js`), `MapListView.js` | "Concept maps (N)" on the project page (loading, error and retry, empty, links, "New map in this project"); "📁 Project" badge on cards |
| `GET /api/concepts/maps/{id}` `project_id`, `project_name` | `ConceptMapViewer.js`, `ConceptMapPage.js` | "• Project: X" in the viewer header; `?map=<id>` opens a map, and a 404 shows "That concept map was not found." |
| `POST /quiz` `project_id`, `sources`, `project_name` | `QuizGenerator.js`, `QuizPage.js`, `QuizDisplay.js` | "Questions from: General knowledge / <project>" (loading, error, "Create a project", `?project=`); "Based on X: file (pp. …)"; the server's 422 text |
| `GET /sessions` (unchanged) | `SessionSidebar.js` | Filter by project, title search, "No chats match" and Clear filters |
| — (client-side) | `exportUtils.js`, `ChatWindow.js` | "Project: X" / "Project: none" in Markdown and PDF exports |
| Revision `c9988b86e73e` | — | Backend-only: schema; visible through the map rows above |

### Deferred, dropped, open
- **Deferred to a fresh session (owner's change 6):** release v0.4.0 (runbook above, steps 0–7). Done
  2026-12-05; see "Release v0.4.0". The CO6 re-measure (Decision 6A) was skipped in that session.
- **Dropped:** nothing from the timeline. "Caches include the project" had already been done on Day 18. The
  posts mapping already covered Days 18–20, so it was left unchanged.
- **Open:**
  - `doc_version` per user (CO5 follow-up);
  - maps as snapshots ("stale map" marker idea);
  - the silent scope miss (Day 23 tracing);
  - the quiz prompt has no eval (Day 46 / S1);
  - B15 / B11 / B12;
  - the pre-existing items under Risks.

### Numbers for the tracker
- Tests: backend 439 → 456, frontend 122 → 154 (16 → 20 suites).
- Live: Day 19 13 / 13; Day 20 7 / 8 (one optional step skipped).
- Semantic cache, live: cross-project replay 0 (No-project chat regenerated); same-scope repeat a hit,
  1.6 s vs 3.9 s for a full generation.
- No eval run: the chat's retrieval and prompts are unchanged; the quiz prompt has no eval.

### Lessons
- **A shared fake can carry a production bug into the tests.** One fake Redis for the whole run, plus a
  migration test that restarts user ids, recreated G9's "new user replays an old user's cached answer"
  inside the suite. New tests only made it show up. The fix is production's own rule: when ids restart,
  flush the caches.
- **"No log line" is not "nothing happened".** The cross-project check passed because a miss filtered by
  scope never reaches the line that logs misses. Correct behaviour can still be unobservable. The
  evidence came from the request's timing and its citations, not from a log line.
- **Derive UI state instead of syncing it.** Turning "Your documents" on in an effect after the count
  changed left one render where the card said "ready" but was off. Computing it from the scope's count
  and the user's own toggle removed the race.
