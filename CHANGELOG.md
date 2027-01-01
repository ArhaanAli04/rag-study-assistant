# Changelog

What changed for users and operators, release by release. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions: [SemVer](https://semver.org/) (MINOR for timeline releases, PATCH for hotfixes, below 1.0.0 until launch).

How a release works (since Day 22, `docs/runbooks/deploy.md`): the release PR (`develop` → `master`) turns
`## [Unreleased]` into `## [X.Y.Z] - YYYY-MM-DD`. Once CI passes on `master`, `release.yml` tags `vX.Y.Z`,
deploys that exact commit to production, waits for `/health` to report it, then publishes a GitHub Release
with this section plus the generated list of merged pull requests. A `master` commit whose newest version is
already tagged on another commit is refused before anything deploys. Entries before 0.4.1 were written on
Day 22 from the tags and the day briefs (`docs/briefs/`).

## [Unreleased]
### Changed
- Retrieval confidence is now a fitted estimate of how likely your documents hold the answer (raw search
  similarity and how far the best passage stands out), replacing a heuristic that ranked misses above hits.
  It decides how strictly an answer sticks to your documents: **more answers will be graded loose or none
  (general knowledge allowed) for users with few or unrelated documents**, and off-topic questions no longer
  get the strict refusal. An answer built from web sources only is graded loose. More low-confidence
  questions reach the failed-queries log.
- Concept maps: "N% confident" now means how likely your documents hold the topic (a tooltip says so; web-only
  maps keep a fixed 70%). Maps made before this release keep their old score.
- Repeated questions: a stored answer is now replayed only when a new chat starts with the same question
  (ignoring case, spacing and end punctuation). **Matching by meaning is off until the cache redesign (Day 32)**:
  on 80 labelled question pairs no similarity threshold was both safe and useful. "When should I use a GRU instead
  of an LSTM?" and the reverse question score 0.979, while "What is gradient descent?" and the same words in lower
  case score 0.861. At the old threshold (0.92) 5 of 43 different questions and 7 of 10 follow-ups such as "Why?"
  would have received another question's answer. Follow-ups in a chat are now always answered fresh.
- `GET /chat/stream` no longer accepts `top_k`.
- The chat looks at 20 candidates per search instead of 5 and still serves 5. More of the right pages reach the
  answer (Recall@5 0.897 → 0.921 and 0.842 → 0.872 on the two eval sets), while the first right page sits slightly
  lower on one of them (MRR@5 0.808 → 0.796; the next entry wins that back).
- Search by meaning now counts for 80% of a passage's score and exact words for 20% (was 60 / 40), so the right page
  ranks higher (MRR@5 0.796 → 0.832 on the larger eval set).
- Web pages are ranked by how close they are to the question, no longer by a fixed score, and take at most two of the
  five places when your documents cover the question.
- Chat answers start sooner: the parts of a question are searched at the same time, and the chat's topic label is worked
  out beside the answer instead of before it. Roughly, on four two-part questions: 8.3 → 3.7 s with web search, 3.2 → 0.5 s
  without (one run each way on a development machine).
- The CI retrieval gate has 33 questions instead of 17 and a new baseline (Recall@5 0.939, MRR@5 0.868).
### Added
- A Gemini reranker for the chat, **switched off** (`RERANK_ENABLED=false`): with time it ranks clearly better, but on the
  free tier only 40 of 101 test turns finished within its 2.5 s, now a strict limit for the whole call. No action needed; leave the variable unset.
### Fixed
- A project's concept map and a chat with the same words shared a cached search result, so the chat could be given
  the map's longer list.

## [0.4.1] - 2026-12-11
### Added
- Post-deploy checks: after every staging deploy a smoke test logs in as a test account, uploads a small
  PDF, asks one question about it in a streamed chat and cleans up; after a production release,
  `/health` must report the released commit. A failed check opens a `deploy-check` issue, and the next
  passing check closes it.
- Release automation: `release.yml` tags, deploys, verifies and publishes the GitHub Release from this
  file.
- `GET /health` reports the deployed commit (`commit`).
- `docs/runbooks/deploy.md`: how changes reach staging and production, rollback, and the migration rules.
### Changed
- Production deploys are triggered by `release.yml` through Render's deploy hook (the service's
  Auto-Deploy is off), instead of Render's "After CI Checks Pass".
- The container migrates with `python -m app.db.upgrade`: a database schema newer than the code (the
  previous release after a rollback) starts with a warning instead of failing, so Render's Rollback works
  across a backward-compatible migration. A test refuses migrations that would break the previous release
  unless marked `# contract:`.

## [0.4.0] - 2026-12-05
### Added
- Projects: one per course, with its own files, instructions, chats, concept maps and quizzes. A project
  chat searches only that project's files; a chat outside projects searches only unassigned files.
- Projects pages (`/projects`, `/projects/:id`), upload into a project, move files and chats between
  projects, a sidebar filter and title search, "Project: X" in chat exports.
- Concept maps and quizzes from one project's files ("Search in", "Questions from"); a quiz shows which
  files and pages it is based on.
### Changed
- The open chat is kept in the URL (`/chat?session=<id>`), so a refresh keeps it.
### Fixed
- Server times shown hours early on four screens (naive UTC read as local time).

## [0.3.1] - 2026-11-17
### Fixed
- Health checks timed out during long chats and uploads, and Render restarted the instance: blocking
  work moved off the event loop, and no database connection is held while embedding (B14).

## [0.3.0] - 2026-11-17
### Added
- Search and uploaded files survive restarts and deploys: chunks and vectors in Postgres (pgvector +
  full-text search), files in Supabase Storage.
- Concept maps from your own documents, with file and page on every node; topics your documents don't
  cover are refused.
- Re-uploads report new / changed / unchanged / re-indexed; deleting a document removes every version,
  its chunks and its files.
### Changed
- Faster uploads (stored vectors of identical text are reused) and fewer database round trips per chat
  turn (33 → 11).

## [0.2.2] - 2026-11-13
### Changed
- Production runs on Postgres (Supabase) instead of SQLite on Render's ephemeral disk: accounts, chats
  and documents survive deploys and restarts.
### Security
- Cached answers could reach a new user who received a reused user id; the caches were flushed and ids
  are never reused on Postgres (G9).

## [0.2.1] - 2026-11-11
### Changed
- Answers come from `gemini-3.5-flash-lite` (higher free-tier quota; passed the generation eval).
### Fixed
- Vector search ranked results backwards (distances fused as similarities); Hit@5 0.782 → 0.909 on the
  retrieval eval (B8).

## [0.2.0] - 2026-11-08
### Changed
- Docker images and compose stack, CI on every pull request, the backend restructured into one package,
  unused dependencies removed (Days 4–10). No user-visible change intended.
### Fixed
- Concept-map generation failed whenever a node had no sources (B4); the "step-by-step" answer mode got
  the detailed prompt.

## [0.1.1] - 2026-11-01
### Fixed
- The Vercel production build of the frontend.

## [0.1.0] - 2026-11-01
### Security
- Answers, uploaded files and caches are separated per user (G6, G7); secrets are redacted from logs
  (G8); a prompt-injection phrase guard (G1); deleting an account removes all of its data (B1).
