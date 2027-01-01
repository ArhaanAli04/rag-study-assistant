# RAG Study Assistant
# CLAUDE.md — Project Memory & Conventions

> Read this entire file before touching any code in any session.
> It describes the code **as it actually is** (reviewed 2026-09-11). Where `README.md`
> disagrees, trust this file and the code. Line numbers cited here and in `docs/` drift —
> always read the real file before editing.
> The owner's global rules in `~/.claude/CLAUDE.md` (plan before multi-file changes, type
> hints, `logging` not `print`, no bare `except`, no new dependencies without asking,
> delete dead code) apply here and are not repeated.

---

## What This System Is

An AI study assistant. Users upload PDF/PPTX/DOCX study material; the backend chunks it,
embeds it with Gemini, and indexes it per user in FAISS + BM25. Chat answers questions with
hybrid retrieval plus Tavily web results, generates a cited answer with Gemini 3.5
Flash-Lite (since v0.2.1, B9), and streams it to a React app over SSE. Also: concept-map generation, quiz
generation, chat sessions with export, thumbs feedback, and email/password + Google OAuth
login.

- Backend: Render — https://rag-study-assistant-api.onrender.com
- Frontend: Vercel — https://rag-study-assistant-chi.vercel.app
- Repo: https://github.com/ArhaanAli04/rag-study-assistant (branch `master`)

---

## Current Status

Update this block at the start and end of every session.

```
Last commit:  develop = 7d141c6, the merge of PR #46 (Day 28)
Pushed:       master = v0.4.1 (tag v0.4.1 on f4bab39, release PR #38, 2026-12-10 UTC — the first release
              tagged and deployed by release.yml; v0.4.0 = tag on b3fe40e). develop = 7d141c6. Production =
              v0.4.1 (Day 22's release automation + rollback-tolerant startup on top of v0.4.0's projects);
              Supabase rag at c9988b86e73e, rag_staging at 7987fdd4542d (Day 24's add-only revision, migrated
              by staging's deploy after PR #40)
Deploys:      Production rag-study-assistant-api (Render free, Singapore, master, dashboard-managed):
              Auto-Deploy OFF since 2026-12-10 (Day 22 owner runbook step 3, after the Deploy Hook was confirmed
              and stored). It deploys only through release.yml (after CI on master: tag → Render deploy hook
              ?ref=<commit> → /health reports it → GitHub Release) or a manual dashboard deploy. Not "After CI
              Checks Pass": Render waits for ALL checks on a commit, and release.yml's own run is one
              (docs/runbooks/deploy.md). GitHub environments (Day 22): api-staging (secrets SMOKE_EMAIL,
              SMOKE_PASSWORD; var API_URL), api-production (secret RENDER_DEPLOY_HOOK; var API_URL). Staging
              rag-study-assistant-api-staging LIVE since 2026-12-06 (render.yaml,
              develop, After CI Checks Pass): https://rag-study-assistant-api-staging.onrender.com, rag_staging +
              bucket rag-staging + rag-study-redis DB 2/3 (FLUSHDB 2/3 only, never FLUSHALL), own Gemini project,
              web search off, email login only (Google values are placeholders). Vercel: Preview →
              REACT_APP_API_URL = staging; Production + Development → production (until Day 21 every preview
              called production). Render PR Previews off
Uncommitted:  none. Local rag (dev) holds throwaway smoke accounts (ids 37, 38) and the Day 24 live-check
              account (its Day 25 chats: one on DL_Unit5_RNN.pdf, the relabel-check chats). rag-dev Langfuse holds
              dataset golden_v1 (40 items, 3 experiments) and an empty golden-v1-spike dataset (the SDK can't
              delete one)
Untracked:    none. Local only (gitignored): the old SQLite files + backups in backend/data/ (refused by
              Settings since Day 15), the v0.2.2 and v0.3.1 production dumps in backend/data/backups/, the Day 19 demo
              PDFs + generator in backend/data/demo/day19-live-check/;
              backend/eval/corpus/* except manifest.json, eval/.cache/,
              eval/results/*.json, eval/datasets/{drafts, sheets, hard_candidates.jsonl}, docs/learning/.
              .env holds DATABASE_URL / DATABASE_SCHEMA (venv → compose Postgres), POSTGRES_PASSWORD,
              RAG_APP_PASSWORD, RAG_STAGING_DATABASE_URL, STORAGE_BUCKET=rag-staging + the four SUPABASE_S3_*
              values (never STORAGE_BACKEND). Compose Postgres has rag (dev, at 7987fdd4542d since Day 24),
              rag_test, rag_eval. The compose backend image was rebuilt for 7987fdd4542d (it bakes alembic/versions).
              Post 10 screenshots (Day 20) in docs/posts/assets/ (gitignored)
Day 18:       Projects core (no tracker ID; notes on I1, CO5, G5). projects table + nullable project_id on
              documents / sessions (revision 1e74b84340ae, NULL = no project, no backfill). API: /projects CRUD
              (+ files, chats, counts), PATCH /documents/{id} and /sessions/{id}/project (moves), project_id on
              upload and new chats; another user's project id → 404 on all 8 routes (tests). Versions per
              (user, project, name). DocumentScope (all / unassigned / project) required down to SQL, on the
              documents join; a chat outside projects searches unassigned documents only. Scope in the L1 key
              and the semantic cache (+ instructions hash; pulled forward from Day 20). Instructions fenced in
              the final user turn; prompt byte-identical without them. UI: Projects panel, upload / filter /
              move on Documents, chat project picker + header "Project: X" / "No project", sidebar move.
              E4 unchanged (50/55, MRR@5 0.808, 0 calls). Live 8/8 (owner). Suite 396 → 438, frontend 42 → 84.
              Notes in docs/briefs/day18.md
Day 19:       Projects UI (no tracker ID). /projects: course cards (name, description, N files · M chats,
              last activity), create with description, rename / archive / delete, archived section;
              /projects/:id: files (upload into the project, Move to No project, Delete), instructions +
              description editors ("Unsaved changes"), chat list, "New chat in this project", Project not
              found for 404 / non-numeric ids. Documents-page panel removed ("Manage projects →"); Projects in
              top nav + sidebar. Chat state in the URL: /chat?project=<id> (preselected; archived / unknown →
              No project + note), /chat?session=<id> (refresh keeps the chat). last_activity = newest message
              or newest active upload (backend, one statement). Naive UTC server times read as local on 4
              screens (documents, chat export: 5h30 early; map viewer, member since: date) → one helper,
              utils/serverTime.js. Suite 438 → 439, frontend 84 → 122. Live check deferred; done on Day 20
              (13/13). Notes in docs/briefs/day19.md
Day 20:       Project scope everywhere (no tracker ID). Concept maps per project: concept_maps.project_id
              (revision c9988b86e73e, ON DELETE SET NULL: a deleted project's maps survive in no project),
              generate takes project_id (404 / 409 archived) → scope project(id), else all (Decision 2A);
              GET /api/concepts/maps ?project_id= + project_name. Quizzes from a project (strict, 3A): ≤ 8
              passages fenced in the user turn, nothing found or NOT_COVERED → 422, response sources (file +
              pages). UI: map "Search in" picker, 📁 badge, maps section on the project page, /concept-maps
              ?map= / ?project=; quiz "Questions from" + "Based on"; sidebar project filter + title search
              (client-side, 4A); "Project: X" in exports. Test-only fix: fake Redis flushed after the
              migration test restarts user ids (a cross-test semantic-cache replay, G9 in miniature). Live
              (2026-12-05): Day 19 13/13, Day 20 7/8 (optional step skipped); No-project chat never replayed
              Biology's answer (3.9 s regenerated), same-scope repeat a 1.6 s hit; account delete left 0 rows /
              files / keys. Suite 439 → 456, frontend 122 → 154. Notes in docs/briefs/day20.md
Release:      v0.4.0 done 2026-12-05 (owner-run, docs/briefs/day20.md "Release v0.4.0"): rag_staging →
              c9988b86e73e, production backup rag-prod-v0.3.1.dump (9 tables), PR #31 merged, both migrations
              ran on Render, production check 6/6 (projects page, upload to rag-prod, project chat cites only
              its file, old chat works, delete with files, object gone from the bucket), tag on b3fe40e. CO6
              latency re-measure skipped (Day 17's v0.3.0 numbers are still the latest)
Day 21:       CI-gated deploys + staging (no tracker ID) — DONE. CI: Node 24 action
              majors (checkout v5, setup-python v6, setup-node v5, setup-buildx v4, build-push v7; 0 annotations),
              runner pinned ubuntu-24.04. ALLOWED_ORIGIN_REGEX (staging only; anchored, refuses a pattern matching
              https://example.com) → staging accepts this project's Vercel previews, production still refuses
              them (live preflight 400). render.yaml = staging only (Render applies a Blueprint to any existing
              service it names, so production stays out). Migrations stay in the image CMD (pre-deploy is
              paid-only). Runbook (docs/briefs/day21.md): steps 0–7 done — red commit a6b7ee2 (PR #34, ruff
              F401) never deployed; preview chat hit staging only, CACHE HIT score 1.000 on Redis DB 3; step 7
              (2026-12-06): PR #33 merge a468697, CI green 1:45:15 PM IST → staging "Deploy live" 1:46 PM,
              production no new event (recorded Day 22). Suite
              456 → 475. Dropped: staging Langfuse, Google login on staging. GitHub environments → Day 22
Day 22:       Post-deploy checks, release automation, rollback (no tracker ID) — DONE; owner steps 4–7 passed
              2026-12-10 UTC (recorded Day 23, docs/briefs/day22.md "Results so far"): first staging smoke
              PASSED for 7c151ae (/health commit present, upload 3.1 s, chat 11.0 s); broken bucket → smoke
              failed at upload (503), issue #36 opened, restore → green, #36 closed; v0.4.1 tagged, deployed
              through the hook and published by release.yml run 48633118635 (no fallback needed).
              post-deploy.yml: Render's deployment_status (staging, success/failure/error only; Vercel's events
              skip) → backend/scripts/smoke.py: /health reports the deployed commit → login → cleanup → upload
              a PDF with a random codeword → streamed chat must cite it and repeat the codeword → delete; a
              failure opens a `deploy-check` issue, a run that passed closes it. release.yml (workflow_run of CI,
              push to master): CHANGELOG.md version → tag (refuses an already-tagged version, nothing deploys)
              → deploy hook ?ref=<exact commit> → /health commit within 20 min → GitHub Release → issues.
              /health → {"status", "commit"} (RENDER_GIT_COMMIT). Rollback across a migration now works from
              v0.4.1 on: python -m app.db.upgrade (image CMD) and check_schema_at_startup accept a NEWER schema
              with a warning; test_migration_policy.py refuses drops / renames / NOT NULL without default after
              c9988b86e73e unless `# contract:`. CHANGELOG.md (v0.1.0 …), docs/runbooks/deploy.md. Local smoke
              PASSED ×2 (chat 70.6 s, then 4.2 s). Suite 475 → 521. Notes in docs/briefs/day22.md
Day 23:       Langfuse tracing (O1) — DONE, PR #39 merged as d58b6e3 (2026-12-12). langfuse 5.3.0 (+13 pins (langfuse + 12 dependencies);
              langsmith left requirements.in), Langfuse Cloud EU, projects rag-dev / rag-staging / rag-prod (Hobby
              50K units/month shared by the org). core/tracing.py: injected Tracer (no keys → no-op), masking,
              tracer.content() (LANGFUSE_CAPTURE_CONTENT, default off; on in .env and on staging), guarded() = the one
              approved catch-all (fails closed, warns once per kind), disconnect = "client disconnected". Traces: chat
              (guardrail → … → generation → semantic_cache.store), upload (no document text), concept map (counts
              only). Live (owner step C): 18 spans, 3,377 ms first turn, web off; user + session shown, no email.
              Staging: the Blueprint sync created the new sync: false keys EMPTY over step D's values → 2 deploys
              untraced with green smokes; re-entered → "Tracing to Langfuse: environment staging, content on", smoke
              48996642487 PASSED, content shown; no OOM event (free plan has no Metrics). CO5 finding: the question is
              embedded 2–3× per turn. Retrieval eval unchanged (50/55, MRR@5 0.808). Image +3.4 MB. Suite 521 → 577.
              Production untraced until v0.5.0 (Day 32: rag-prod keys, content capture decision). Notes in
              docs/briefs/day23.md
Day 24:       Tokens, cost, cache-friendly prompts (CO4) + feedback scores — DONE, PR #40 merged as ff0d90d.
              /health "tracing": "on"|"off" (the running tracer); smoke --expect-tracing: staging on, release.yml off
              until v0.5.0 (flip list in docs/runbooks/deploy.md). Token usage from Gemini's usage_metadata (stream:
              final chunk; "unknown", never zeros, on error / disconnect) → Langfuse usage on the chat / topic /
              concept-extraction generations (buckets input, input_cached_tokens, output, output_reasoning_tokens) +
              a counts-only log line (quiz too); notional cost via a Langfuse model definition (rag-dev done).
              messages.trace_id (revision 7987fdd4542d, nullable add-only); thumbs → user_feedback score
              (id feedback-<message id>, a changed vote overwrites), failed_queries → failed_query score
              (services/feedback_scores.py); no trace id → skipped silently. CO4: one constant SYSTEM_INSTRUCTION
              (permanent rules), the turn's grounding + mode last in the final user turn, history block-trimmed
              20–30 (drop 10). The eval judge reads judge_material (passages + question). Evals: generation 0.914 →
              0.939 faithfulness, strict 1.000 → 0.990 (g-020 judge noise, re-judged 1/3), relevance 0.927 → 0.945,
              retrieval unchanged; live: cached tokens from turn 7, 74% cached at turn 12 on the free tier.
              Findings for Day 26: calibration labels stale since Day 15 (4 of 20), judge replica split, confidence
              heuristic (strict refusal on turn 10, off-topic at loose); ingestion: slide images in PDFs not OCR'd.
              Suite 577 → 657. Notes in docs/briefs/day24.md
Day 25:       Prompt management, structured logs, dashboards (no tracker ID; notes on O1) — DONE, PR #41 merged
              as e14c927 (2026-12-15). core/prompts.py + generation/prompt_specs.py: the five prompts (chat-answer with turn
              rules in its config, topic-classifier, concept-extractor, quiz, quiz-project-rules) are Langfuse
              prompts; the repo copy is the source of truth and scripts/sync_prompts.py the only setter of
              `production` (committed text only; prints prompt, version, commit). Every service reads
              `production` in its own project (Decision 2B; LANGFUSE_PROMPT_LABEL only for a dev shell's
              experiment label). Fetched in background threads (startup warm(), refresh after
              LANGFUSE_PROMPT_CACHE_TTL 60 s, 60 s back-off), never on a request; a version must keep its
              explicit contract (refusal sentence, NOT_COVERED, concept JSON keys, quiz markers, variables)
              or PromptContractError → repo copy, one warning; a 404 → one warning per prompt per outage;
              closed before the tracer. Generations link the version (+ prompt_name / prompt_version "repo" /
              prompt_source metadata); each quiz is a trace. JSON logs (LOG_FORMAT=json in the image) with
              request_id + trace_id (mutable per-request context survives SSE thread hops), request_id on
              traces, emails redacted in logs (G8). Eval renders repo copies, records `prompt chat-answer
              version repo`. Live (rag-dev): sync v1 ×5 from a2abe49; relabel v1 → v2 → v1 changed topic tags
              with no restart; Operations dashboard (latency, TTFT, error rate per turn, by-level, cost,
              thumbs; definitions in docs/runbooks/dashboards/). Prompts
              byte-identical (32 frozen renderings; eval spot run 9/9 hits, 0 calls). Prompt fetches are not
              units. Suite 657 → 768. After the merge (owner, 2026-12-15): staging smoke 49576254258 PASSED on
              e14c927 with tracing on (JSON logs; chat 52.2 s, 46.45 s of it topic tagging on a slow Gemini);
              rag-staging synced (v1 ×5 from e14c927, keys via hidden prompts, removed), prompt links confirmed
              on staging traces (topic-classifier v1, chat-answer v1); Operations dashboard imported from the six
              files (error-rate widget empty = no errors); a manual smoke failed on a Gemini 503 → issue #42
              opened, the next passed → #42 closed automatically. Notes in docs/briefs/day25.md
Day 26:       Golden eval set as a Langfuse dataset (E3, golden half; In Progress until Day 27's CI gate) + the
              confidence replacement (B2 Done) — DONE, PR #43 merged as a592571 (2026-12-19 … 2026-12-24).
              Calibration v2 (fresh blind labels, owner-adjudicated: faithfulness 0.85, κ 0.72) → judge replicas:
              3 passes, median / majority, for anything that decides something. eval/datasets/golden_v1.jsonl
              (40 items: single / conversation / opinion / negative, 13 from owner chats), python -m eval.golden
              check / run [--langfuse] / plan / render / spotcheck; cov-v1 coverage judge (owner spot check 0/30
              wrong). Langfuse: dataset golden_v1 in rag-dev, experiments {config}-{commit}[-label]
              (tracer.sync_dataset / run_experiment, fail closed); experiment traces hold no generation
              (eval_generation is a plain span), so cost / TTFT widgets exclude them. Baseline Run B: grounded
              faithfulness 0.983, coverage 0.815; vector_only screened, baseline stays. Confidence =
              confidence.score_from_signals: 100 × min(P_full, P_cosine) from raw best cosine, best ts_rank_cd and
              the top-1/top-5 cosine margin (logistic fits, eval/confidence_fit.py), 70 × P_cosine below 5 vector
              candidates (never strict); thresholds 70 / 30 as probabilities; web chunks in the top 5 with documents
              below loose → exactly 30 (WEB_ONLY_CONFIDENCE). AUC golden 0.267 → 0.967 (held out), retrieval_v1
              0.328 → 0.976; off-topic strict 2 → 0; golden refusals 6 → 1 (gs-06, B16); generation gate (3 passes)
              strict faithfulness 1.000, contradicted 0.005. Map "N% confident" tooltip. Web-search failures are now
              caught exactly, logged and recorded (WebSearchClient turns every failure into a web-search error; the
              web cache fails open). Coefficients provisional: re-fit on Day 28. Suite 768 → 855, frontend 154 →
              159. Notes in docs/briefs/day26.md
Day 27:       CI eval gate + semantic-cache threshold (E3 second half, CO5 part 1) — DONE, PR #44 merged as ce515c5
              (2026-12-26). Throwaway PR #45 (CHAT_TOP_K 2) failed the gate and its merge was BLOCKED.
              eval/gate/: 48 public pages, 17 questions, recorded vectors (no key, no network), a
              step of the required backend job on every PR (2 s): blocks Recall@5 < 0.832 or MRR@5 < 0.644 (baseline
              0.882 / 0.744, tolerances 0.05 / 0.10). `baseline` refuses to write unless CHAT_TOP_K 2, RERANK_TOP_K 2 and
              reversed vector scores (B8) all fail: B8 kept Recall@5 and only MRR@5 caught it. CHAT_TOP_K = 5
              (context_assembly.py) is the one served top_k; /chat/stream lost its top_k parameter. Cache: 80 labelled
              pairs (27 same / 43 different / 10 follow-ups): cosine 0.92 served 5 / 43 wrong and 7 / 10 follow-ups, the
              safe threshold 0.9893 caught 0 / 27 → exact match on the normalized question, a chat's first question only,
              no embedding call; semantic matching off until Day 32. weekly-golden.yml (Sundays 06:00 UTC, develop's code,
              ~160 of the eval key's 500 requests, public log filtered to ids and numbers) starts once it is on master
              and set up; rehearsed locally only. Retrieval eval unchanged (0.909 / 0.808). Suite 855 → 886, frontend
              159. Notes in docs/briefs/day27.md
Day 28:       A real reranker, built and measured, switched OFF; the chat's pool 5 → 20 (R1 In Progress) — finished 2026-12-28,
              PR #46 merged as 7d141c6, staging smoke 52351613818 PASSED. generation/passage_reranker.py: one Gemini listwise call per turn over the merged pool (≤ 20), 2.5 s
              limit, no retry, fusion order on failure; behind RERANK_ENABLED (default false: not built, its prompt not fetched).
              retrieval_v1 MRR@5 0.808 → 0.902 with a 4 s limit, 0.868 at 2.5 s, where only 40 of 101 turns were reranked in time
              (needed 80%). Before it is switched on: a strict total deadline (8 turns ran past 2.5 s; built Day 29), a re-measure
              only for a paid tier, a faster model or another provider, the owner's decision. Adopted: CHAT_TOP_K 20, still 5 served, fusion order: retrieval_v1 0.927 / 0.796 / 0.921
              (Hit@5 / MRR@5 / Recall@5), golden 0.968 / 0.935 / 0.872; golden judge, 1 pass: absolute gate passes. Known trade:
              the gate's baseline went down, Recall@5 0.882 → 0.824, MRR@5 0.744 → 0.732: q-14's page fell from 5th to 6th place
              and the chat refuses that question (strict at 85). Web pages take fewer of the five places (about 43% → 34%,
              computed) until Day 29. Confidence re-fit not adopted (golden AUC 0.989 → 0.985). Fixed: a project map and a chat on
              the same words shared an L1 entry. Claude runs evals and live checks itself (scripts/eval.ps1, local-backend.ps1).
              Suite 886 → 942, frontend 159 (unchanged). Live check done, web off. Notes in docs/briefs/day28.md
Day 29:       Fusion weights instead of RRF, parallel sub-queries, strict rerank deadline (R4 Done, CO2 Done; R1 stays In Progress) —
              finished 2027-01-01, PR to follow. RRF (k = 60) measured worse than vector_only, not adopted: min-max stays, weights
              0.6 / 0.4 → 0.8 / 0.2: retrieval_v1 0.927 / 0.832 / 0.921 (MRR@5 was 0.796), golden 0.968 / 0.935 / 0.904; golden judge,
              1 pass: absolute gate passes, refusals 1 → 0. Keyword search's benefit is still unmeasured (the exact-term gate questions
              hit 1.000 for every fusion). Web chunks: flat 0.5 → their own cosine on that question's document scale, at most 2 of 5
              places when documents score loose or better (evidence mostly simulated: 2 of 26 live searches gave an allowed page). Gate:
              17 → 33 questions, baseline Recall@5 0.939 / MRR@5 0.868. Sub-queries searched in up to 3 threads
              (context_assembly.py); topic tagging beside the answer, 10 s limit, a late tag saved after [DONE] (11 round trips, 13 with
              a late tag). Wait before the first frame, rough (4 two-part questions, one run each way): 8.3 → 3.7 s web on, 3.2 →
              0.5 s web off. Reranker (off): 2.5 s is now a strict total. q-14's page is served again but the chat still refuses it (B16).
              New: B17 (Tavily include_domains), B18 (scraper vs Wikipedia), both proposed for Day 30; connection limits noted under
              CO6 in improvements.md. Live check done, web off. Suite 942 → 974, frontend 159 (unchanged). Notes in docs/briefs/day29.md
Next:         Day 30 (query rewriting, C2; LLM decomposition, R2), with B17 and B18 proposed for the same day; live test case for C2:
              "Explain the second one more simply" was answered from another topic. R1 is re-measured only for a paid tier, a faster
              model or another provider. Day 32: confirm the web scoring in the web-on check. Day 31: skip near-empty chunks at indexing,
              with the reindex (C1, example gs-13). The retrieval gate can't see a step that calls Gemini. Owner list: Day 32,
              before the v0.5.0 release PR merges: decide whether the six course files may be stored on
              GitHub (private repo), then the weekly run's setup (repo, `eval` environment, deploy key, three other
              secrets, one variable: docs/runbooks/deploy.md, "Weekly run: owner setup"), or disable the workflow.
              Day 26 finding: the
              6 web negatives got no web chunk because Tavily's top 3 had nothing on the 6-domain allowlist (re-run:
              searched, 0 errors, 0 usable chunks), so an off-topic question with no allowlisted page grounds none
              and Decision 9 applies only when an allowlisted page reaches the top 5. Owner items: a live web-on
              check of Decision 9 (an off-topic question with an allowlisted page in the top 5 grounds loose at
              exactly 30) on the next staging / production web-on check; post-5 screenshots. B16 (strict refusal rule, gs-06, q-14) and C2
              (gs-28 follow-ups) stay open. Render hours: last scheduled look done 2026-12-15 — 4.93 / 750 h, pipeline 9 / 500 min,
              bandwidth 2 MB, no action, staging stays (meter resets on the 1st). Open: B15 with B11 / B12
              on one day; doc_version per user (CO5); the silent scope miss in the semantic-cache log;
              manifest.json on previews (crossorigin="use-credentials"); staging's S3 key also reaches rag-prod
Blockers:     none. Every `docker compose` command needs POSTGRES_PASSWORD and RAG_APP_PASSWORD in .env. Every
              pytest run needs TEST_DATABASE_URL / TEST_DATABASE_SCHEMA (rag_test); evals need EVAL_DATABASE_URL
              (rag_eval) and $env:GEMINI_API_KEY = the eval key. Never print .env values, connection strings
              or S3 credentials. GitGuardian flags compose *PASSWORD= lines: triage as false positives
```

---

## Repo Structure

```
rag-study-assistant/
├── backend/                  ← the Python project; run the app from here (CWD = backend/)
│   ├── app/                  ← the package, imported as `app.*` (Day 7), regrouped Day 8
│   │   ├── main.py           ← create_app() + lifespan (Day 9); `app = create_app()` is what uvicorn serves
│   │   ├── api/              ← deps.py (get_db, current user, services from app.state); routes/ — one router per area
│   │   ├── core/             ← config.py (Settings), logging.py, request_id.py, security.py, errors.py, gemini.py
│   │   ├── db/               ← base.py (Base + naming convention), session.py (engine, SessionLocal), migrations.py (head check), models/ (one file per table), repositories/ (queries) — Day 13
│   │   ├── ingestion/        ← chunking, upload storage (keys + local/S3 FileStorage); parsers/, ocr/, tables/
│   │   ├── retrieval/        ← embeddings, PgChunkSearch (pgvector + full-text), retrieval service, rerank, decomposition, web/
│   │   ├── generation/       ← llm_client.py, topic_classifier.py, concept_extractor.py
│   │   ├── services/         ← container.py (composition root), chat_pipeline, indexing, quiz, documents, sessions, accounts, concept maps, chat guards, oauth; caches/
│   │   └── schemas/          ← Pydantic request/response models (concept_maps, auth, documents, …)
│   ├── eval/                 ← retrieval/ (E4, Day 11; on its own rag_eval database since Day 15), generation/ (judge, E1/E2, Day 12), corpus/ (manifest only), datasets/, results/, gate/ (the CI retrieval gate, Day 27), golden/ (Day 26), cache_threshold.py (Day 27); not in the image
│   ├── tests/                ← offline pytest suite on a Postgres *_test database (conftest fakes Gemini, Tavily, Redis, S3) + samples/
│   ├── scripts/              ← operator scripts run from a dev shell (`python -m scripts.reindex_all`, Day 16); not in the image
│   ├── data/                 ← the old SQLite files only (unused since Day 14, backups) — gitignored
│   └── logs/, uploads/       ← runtime output — gitignored
├── frontend/                 ← React 19 (react-scripts), Tailwind, React Flow, react-markdown
│   └── src/                  ← pages/ components/ contexts/ hooks/ services/ config/ utils/ lib/
├── scripts/                  ← dev.ps1 (Docker dev helper); postgres/init-rag-schema.sh (local + CI role/schema); supabase/ (setup SQL, scram_verifier.py)
├── alembic/, alembic.ini     ← the only schema path since Day 13 (T2): baseline 7cb8829683ab; URL from Settings; shipped in the image
├── docs/                     ← timeline.md (61-day build plan), architecture/layout.md (target package layout + module map), posts/ (LinkedIn series material), improvements.md (gap audit), improvement-tracker.md (status), briefs/, runbooks/deploy.md (Day 22: deploys, checks, rollback, migration rules), claude-cheatsheet.md, architecture.png
├── .claude/                  ← skills/ (/run-item, /pre-commit), hooks/*.py, settings.json
├── .github/workflows/        ← ci.yml: backend (+ Postgres service), frontend, docker — the required checks; supabase-keepalive.yml (Day 13); post-deploy.yml (staging smoke after each staging deploy) + release.yml (tag → production deploy → verify → GitHub Release) (Day 22); weekly-golden.yml (golden run, Sundays; runs only from master, so from v0.5.0) (Day 27)
├── .github/scripts/          ← deploy-check-issue.sh: opens / closes the `deploy-check` issues (Day 22); weekly-golden.sh: runs the golden set and prints only ids and numbers (Day 27)
├── CHANGELOG.md              ← one section per release; the newest `## [X.Y.Z] - date` is what release.yml tags (Day 22)
├── ruff.toml                 ← lint rules for CI, the edit hook and local `ruff check .`
├── Dockerfile, docker-compose.yml                      ← backend + frontend + redis + postgres (local, Day 13)
├── pytest.ini                ← testpaths = backend/tests, pythonpath = backend
├── requirements.in           ← direct dependencies, one reason each — the file to edit (Day 10)
└── requirements.txt          ← generated UTF-8 lock (Linux, Python 3.11); the Dockerfile and CI install it
```

### Backend module map (`backend/app/`)

Paths are relative to `backend/app/`. Day 8 regrouped the modules into `db/`, `ingestion/`,
`retrieval/`, `generation/`, `services/` and `schemas/`; the target path and day of every module,
and the known exceptions to the downward-only dependency rule, are in `docs/architecture/layout.md`.

| Area | Modules | Notes |
|---|---|---|
| Core (Day 7) | `core/config.py`, `core/logging.py`, `core/request_id.py`, `core/security.py`, `core/errors.py`, `core/gemini.py`, `core/tracing.py`, `core/prompts.py` | `Settings`: every env var, read once at import. `request_id`: per-request ID (`X-Request-ID`) stamped on log lines by `RequestIdFilter`. `security`: JWT encode/decode and password hashing only — no DB access since Day 9. `gemini.py`: `build_gemini_client()`, the only place a `genai.Client` is built. `logging`: rotating file + console handlers, G8 redaction `tracing.py` (Day 23, O1): the only door to the Langfuse SDK — `build_tracer()` (no keys → `NoopTracer`), masking (`redact_secrets` + emails + key shapes, bounded) on every payload, `tracer.content()` for user content (`LANGFUSE_CAPTURE_CONTENT`), `guarded()` = the one approved catch-all (fails closed, warns once per kind), its own TracerProvider, only Langfuse spans exported. Day 25: `request_id.py` holds a mutable per-request context (`request_id` + `trace_id`, set once by the middleware, so the trace id reaches every SSE step); `logging.py` adds `JsonLogFormatter` (`LOG_FORMAT`) and email redaction; `prompts.py` is the prompt registry (`PromptRegistry` / `LocalPrompts`, explicit `PromptSpec` contracts, `PromptContractError`, single-pass `render`; background fetch only) — the specs and repo copies are in `generation/prompt_specs.py` |
| App & wiring (Day 9) | `main.py`, `services/container.py`, `api/deps.py`, `api/routes/{health,auth,users,documents,projects,chat,sessions,feedback,quiz,concepts}.py` | `main.py`: `create_app()` (middleware, routers, handlers — no I/O) and the lifespan (`check_schema_at_startup` — refuses a database behind Alembic head, Day 13; since Day 22 a newer one, as after a rollback, starts with a warning; `build_services()` onto `app.state.services`, Redis closed on shutdown). `container.py`: the `Services` dataclass — one Gemini client, one FAISS + BM25, caches, `ChatPipeline`, `ConceptMapService`. `deps.py`: `get_db`, `get_current_user` (Bearer), `get_user_from_query_token` (SSE `?token=`), `get_services`. Routers hold HTTP only; their SQL moved to `db/repositories/` on Day 13 |
| Data (Day 13, T2) | `db/{base,session,migrations,scope}.py`, `db/models/{user,project,chat_session,message,document,document_chunk,failed_query,concept_map}.py`, `db/repositories/{users,projects,sessions,documents,chunks,messages,failed_queries}.py`, `ingestion/models.py`, `services/account_service.py`, `schemas/` | `base.py`: `Base` with a constraint naming convention (`pk_`, `fk_`, `uq_`, `ix_`). `session.py`: `build_engine(url)` — Postgres only since Day 15 (`pool_pre_ping`, pool 5 + 5, recycle 300 s) — plus `engine`, `SessionLocal` from `settings.DATABASE_URL`. `migrations.py`: `schema_status` (at head / behind / ahead), `check_schema_at_startup`, `assert_expected_schema` (Postgres `current_schema()` must equal `DATABASE_SCHEMA`), `alembic_config()`. `models/__init__.py` imports all 9 models (what `alembic/env.py` imports); `Session` lives in `chat_session.py`; `Project` (Day 18) in `project.py` — `projects` (name unique per user, `instructions`, `archived_at`); `documents.project_id` / `sessions.project_id` nullable, NULL = no project, `ON DELETE SET NULL`; `concept_maps.project_id` the same (Day 20, revision `c9988b86e73e`: a deleted project's maps survive in no project); `Chunk` (Day 15) in `document_chunk.py` — `document_chunks`: halfvec(3072) embedding + HNSW (cosine), generated `tsv` + GIN, CHECKs against zero vectors and blank text. Repositories: plain functions taking the session, `user_id: int`, never commit (the caller does), return `None` for a missing row; `chunks.py` holds the two searches (user filter in the query, I1). `ingestion/models.py`: `DocumentChunk` (parser output, not a table). `account_service.py`: `authenticate_user`, `delete_user_account` — rows in one transaction, then files, index tombstones, caches (B1) |
| Auth | `core/security.py`, `api/routes/auth.py`, `api/deps.py`, `services/oauth_service.py` | JWT (HS256, 7-day, no refresh token), pbkdf2_sha256, Google OAuth |
| Projects (Day 18) | `db/models/project.py`, `db/repositories/projects.py`, `db/scope.py`, `services/project_service.py`, `api/routes/projects.py`, `schemas/projects.py`; frontend `services/{projectsApi,documentsApi}.js`, `pages/{ProjectsPage,ProjectDetailPage}.js`, `components/{ProjectCard,ProjectEditors,SessionProjectModal,ChatProjectScope}.js`, `utils/serverTime.js` (Day 19); `services/conceptMapsApi.js` (Day 20) | A project = a course: its files, instructions, chats and concept maps (Day 20). `project_service`: every lookup through the user (another user's id → `ProjectNotFound` → 404), delete with `documents=delete\|unassign` (chats always move to no project) and moves, each with a `doc_version` bump where a document changes scope. `require_project_target` (routes): 404 not owned, 409 archived. `DocumentScope` (`all` / `unassigned` / `project(id)`): the scope of a search, its SQL condition (fixed strings, bound id) and its cache key; required on the whole chat path. Documents are versioned per `(user, project, file_name)`. Instructions reach the model fenced in the final user turn (`llm_client.project_instructions_block`) |
| Ingestion | `ingestion/{chunk_builder,chunking,text_preprocessing,upload_storage}.py`, `ingestion/parsers/{pdf,pptx,pptx_pipeline,docx}.py`, `services/{indexing_service,document_service}.py` | character-based chunks (1000 chars / 100 overlap). `IndexingService` (Day 15): parse → skip blank chunks (B10) → reuse the user's stored vectors of identical text (CO3, Day 16) → embed the rest in paced batches (I3) → replace the chunks of the document and its superseded versions; caller commits. `process_pptx` no longer extracts slide-image tables (B13, Day 16). `document_service`: `register_upload` → `new` / `changed` / `unchanged` / `reindexed` (I6), `delete_document` removes every version + chunks + files (I5). `upload_storage.py`: keys `uploads/{user_id}/{uuid}{ext}` + `check_key` (G7), `FileStorage` with `LocalFileStorage` and `S3FileStorage` (Supabase Storage, Day 15) |
| OCR / tables | `ingestion/parsers/unified.py`, `ingestion/ocr/{ocr,image_preprocessing}.py`, `ingestion/tables/{pdf_tables,tables}.py` | not reachable from `/upload` (images are rejected) |
| Indexes | `retrieval/{embeddings,pg_chunk_search}.py`, `db/repositories/chunks.py` | Postgres since Day 15 (FAISS / BM25 deleted after the E4 parity run): pgvector cosine search + full-text (`ts_rank_cd` over an OR-ed `plainto_tsquery`), both filtered to the user and the `DocumentScope` (Day 18, on the `documents` join) in the query and run in one session per retrieval (`PgChunkSearch.search`). `EMBEDDING_DIM = 3072` in `embeddings.py` (= the column's halfvec size, checked by a test), sent as `output_dimensionality`. `EmbeddingService` raises `EmbeddingError` instead of returning zero vectors |
| Retrieval | `retrieval/{retrieval_service,context_assembly,confidence,query_decomposer,query_preprocessor,reranker,context_compressor}.py`, `retrieval/web/{search_client,scraper}.py` | `context_assembly.py` (Day 11): `assemble_context()` — decompose → `hybrid_retrieve` per sub-query (up to 3 at once in threads, Day 29) → parent expansion → compress; the chat and the retrieval eval both call it, so the eval measures what the chat sends. `confidence.py`: the 0–100 scale and every threshold on it (B2) — compare only against these names; E4 (Day 11) found the score doesn't predict a hit (AUC 0.332 after B8), so it is replaced, not re-tuned, on Day 26. `RetrievalService` takes an embedder, a `ChunkSearch` and its Redis caches by injection (typed by `Protocol`s) and has switches for web search, the L1 cache and the fusion weights (production defaults: on, on, 0.8 / 0.2 since Day 29). Scores are higher-is-better on both halves (cosine similarity; `ts_rank_cd`). A failed query embedding degrades to keyword-only search for that query and is not L1-cached (Day 15). `reranker.py` (Day 28, R1): the `Reranker` contract, the turn's merged pool and applying a ranking; the Gemini reranker itself is `generation/passage_reranker.py`, injected by the container. Built, off by `RERANK_ENABLED` |
| Generation | `generation/{llm_client,topic_classifier}.py`; user-facing error messages in `core/errors.py` | retry + circuit breaker live in `LLMClient`; every class takes the shared `genai.Client` and its model name from `services/container.py` (`settings.GEMINI_GENERATION_MODEL`, B9 — no class has a default model since Day 12) |
| Chat & caches | `services/chat_pipeline.py`, `services/answer_preparation.py`, `services/session_service.py`, `services/chat_guards.py`, `services/quiz_service.py`, `services/caches/{semantic_cache,query_cache,web_cache}.py` | `ChatPipeline`: the one chat pipeline (behind `/chat/stream`). `answer_preparation.py` (Day 12): `prepare_answer()` — `assemble_context` → grounding level → `LLMClient.build_prompt`; the chat and the generation eval both call it, so the judge grades the prompt the chat sends. `chat_guards.py`: the injection phrases and the one unsafe-keyword list (G3 replaces both) |
| Concept maps | `services/concept_map_service.py`, `retrieval/concept_map_retriever.py`, `generation/concept_extractor.py`, `schemas/concept_maps.py` | |
| Retrieval eval (Day 11, E4) | `backend/eval/retrieval/{__main__,runner,metrics,dataset,configs,corpus,embedding_cache,rate_limit,key_guard,generate_questions,mine_feedback}.py`; `eval/corpus/manifest.json`, `eval/datasets/retrieval_v1.jsonl`, `eval/results/*.md` | `python -m eval.retrieval --config …` builds `RetrievalService` directly (no `app.main`, no Redis), web search + L1 off, indexes the corpus through the real `IndexingService` into its own database (`EVAL_DATABASE_URL`, name `*_eval`; it re-creates one eval user per run, Day 15), then per question a served pass (production `top_k` 5), a deep pass (10) and `assemble_context`. Metrics in plain Python (Hit@5 headline, MRR, Recall@k, nDCG@10, bootstrap CIs, confidence AUC). Labels are (document, page). Corpus files (gitignored) are pinned by sha256; the dataset is checked against them before every run. `key_guard.py` refuses `.env`'s production Gemini key; `embedding_cache.py` (sqlite, `eval/.cache/`, gitignored) paces embeddings under the eval project's free tier and resumes after a stop. Result JSON is gitignored, Markdown summaries are committed |
| Generation eval (Day 12, E1/E2) | `backend/eval/generation/{__main__,runner,judge,citations,metrics,answer_cache,calibrate}.py`; `eval/datasets/generation_calibration_v1.labels.jsonl`, `eval/results/*-generation-*.md`, `*-calibration-*.md` | `python -m eval.generation` answers `retrieval_v1` through the chat's own `prepare_answer` + `LLMClient.stream_answer` (web off, `quick` mode), then an LLM judge (`gemini-3.5-flash-lite`, schema JSON, no temperature — 3.5 ignores it): faithfulness per claim (`faith-v2`: supported / not_in_context / contradicted, plus citation support) and relevance (`rel-v1`); citation validity is checked in code against the context labels. Answers and verdicts are cached in `eval/.cache/generation.sqlite` (key: model, prompt, mode, prompt version, replica), so re-runs are free and a daily-quota stop resumes. `calibrate sample/score/compare`: 20 blind reference labels (Claude, adjudicated by the owner), each answer judged twice. Refuses to overwrite a results file without `--force` (the baseline's Markdown carries a hand-written owner review). Reuses `eval/retrieval`'s corpus, embedding cache, key guard and pacing |
| Retrieval gate (Day 27, E3) | `backend/eval/gate/{__main__,runner}.py`, `corpus.jsonl`, `questions.jsonl`, `vectors.npz`, `baseline.json` | `python -m eval.gate`: Recall@5 and MRR@5 of 33 questions (17 until Day 29) on 48 pages written for it (public repo: never the real corpus), through the real PDF parser, chunker, Postgres search and fusion with recorded vectors. Fails below baseline − 0.05 / − 0.10; a text without a recorded vector fails too (not an `EmbeddingError`, which retrieval would turn into keyword-only search). `baseline` first requires three known breaks to fail; `record` needs the eval key. Doesn't cover decomposition, the prompt or any Gemini step. Own eval user, so it leaves the private corpus in `rag_eval` alone |
| Cache threshold (Day 27, CO5) | `backend/eval/cache_threshold.py`, `eval/datasets/cache_pairs_v1.jsonl` | Precision / recall of the semantic cache per cosine threshold on 80 labelled pairs ("same" = each stored answer fully answers the other question). Replaced `cache_tuner.py`. Re-run it before semantic matching returns (Day 32). `.dockerignore` keeps all of `eval/` out of the image (`docker-compose.override.yml` mounts it read-only for the container test run) |

The one-off DB scripts, `scripts/manual/`, `frontend.py`, `document_delete_service.py` and
`MessageBubble.js` were deleted on Day 10 (git history has them).

---

## Tech Stack (actual)

| Layer | Technology |
|---|---|
| Backend | FastAPI, SQLAlchemy (sync `Session`), Pydantic v2; Python 3.11 (Docker) / 3.12 (local `venv`); code needs ≥ 3.10 |
| LLM | Gemini `gemini-3.5-flash-lite` via `google-genai` (Day 12, B9: `GEMINI_GENERATION_MODEL`, default; reaches production with v0.2.1 — until then production runs `gemini-2.5-flash-lite`) |
| Embeddings | Gemini `gemini-embedding-001`, 3072 dimensions, L2-normalized, batches of ≤ 100 texts (I3, Day 16). The free tier counts **per text** (100/min, ~1,000/day): uploads pace under 100 texts / 60 s and wait 60 s on a 429 (3 attempts); chat-path calls get 1 attempt. A user's stored vectors of identical text are reused by `content_hash` (CO3) |
| Vector search | pgvector in Postgres (Day 15): `document_chunks.embedding` halfvec(3072), HNSW `halfvec_cosine_ops`; user filter in the query (I1). At today's sizes the planner picks an exact scan; forced HNSW recall@10 = 1.000 on the eval corpus |
| Keyword search | Postgres full-text (Day 15): generated `tsv` (`english`) + GIN, `ts_rank_cd` over an OR-ed `plainto_tsquery` (replaced `rank-bm25`; no IDF) |
| File storage | `FileStorage` (Day 15): local `backend/uploads/` (dev, tests, Docker volume) or Supabase Storage over its S3 API (`boto3`, private buckets `rag-prod` / `rag-staging`) |
| Web search | Tavily (`search_depth="advanced"`) + domain allowlist + BeautifulSoup scraping |
| Cache | Redis (`redis-py`) |
| Observability | Langfuse Cloud (EU) through `langfuse` 5.3.0 on OpenTelemetry (Day 23, O1): one trace per chat turn (guardrail → open_turn → semantic_cache.lookup → topic_tagging (beside the rest since Day 29) → decomposition → retrieve per sub-query [l1_cache, embed_query, vector_search, keyword_search, fusion, web_search, rerank] → parent_expansion → compression → generation → store → semantic_cache.store → store_topic when the tag was late), per upload (store, parse_chunk, reuse_lookup, embed, write_chunks; no document text) and per concept map (retrieval + extract_concepts, counts only). Projects `rag-dev` / `rag-staging` / `rag-prod`, one key pair each; content capture on in dev and staging only. Measured units: 19–37 per answered turn, 7 per cache hit, 3 per refusal, 7 per new upload, 9–10 per map (`docs/briefs/day23.md`) |
| Database | Postgres since Day 14. Production: Supabase (Postgres 17.11, pgvector 0.8.2, `ap-south-1` Mumbai) in the owner's existing project, isolated by schema — `rag` (production, role `rag_app`, from release v0.2.2; started empty) and `rag_staging` (role `rag_staging_app`, at head). Local dev (Docker backend and venv): `pgvector/pgvector:0.8.2-pg17` in compose, schema `rag`, started empty — no data was copied (Render had no disk; Day 14 brief). Driver `psycopg[binary]` 3.3.8, `pgvector` 0.5.1 (SQLAlchemy `HALFVEC`); schema only through Alembic. Postgres only since Day 15: `DATABASE_URL` has no default and SQLite is refused (pgvector, full-text and the generated column don't exist there) |
| Auth | python-jose JWT, passlib, Authlib Google OAuth; token kept in browser `localStorage` |
| Parsing | PDF/PPTX/DOCX utilities, camelot + pdfplumber tables, Tesseract OCR |
| Frontend | React 19, react-scripts 5, Tailwind 3, React Flow 11 + dagre, react-markdown + remark-gfm, jsPDF, html-to-image, lucide-react |
| Deploy | Docker; Render (backend), Vercel (frontend); `docker-compose.yml` for the local full stack. Day 21: production `rag-study-assistant-api` (free, Singapore, `master`) is **dashboard-managed**; since Day 22 its Auto-Deploy is Off and `release.yml` deploys each release through Render's deploy hook (`?ref=<commit>`) after CI passes on `master` ("After CI Checks Pass" waits for all checks, including `release.yml`'s own run); staging `rag-study-assistant-api-staging` (free, `develop`, `rag_staging` + bucket `rag-staging` + Redis DB 2/3, own Gemini project, web search off, email login only — Google values are placeholders) is declared in `render.yaml`, which must never name production (Render would apply the file to it). Migrations stay in the image `CMD` (pre-deploy is paid-only). Vercel: production = `master`, a preview for every branch / PR with `REACT_APP_API_URL` = staging. Setup + checks: `docs/briefs/day21.md` |
| CI | GitHub Actions (`.github/workflows/ci.yml`, runner pinned to `ubuntu-24.04` and Node 24 action majors since Day 21 — bump the runner deliberately, in its own PR); ruff 0.15.18 pinned in the CI job only (not in `requirements.txt`), rules in `ruff.toml`. The `backend` job has a Postgres service (database `rag_test`): `alembic upgrade head` + `alembic check` (Day 13), the retrieval gate (Day 27, `python -m eval.gate` on its own `rag_eval` database), then the **whole pytest suite on Postgres** (Day 14, `TEST_DATABASE_URL`; the only way it runs since Day 15); `supabase-keepalive.yml` pings production every 3 days (runs only from `master`); `weekly-golden.yml` runs the golden set on Sundays (from v0.5.0, environment `eval`). Red gate or weekly run: `docs/runbooks/deploy.md`, "Evals in CI" |

Kept but not imported by `backend/app/` (Day 10, each with its reason in `requirements.in`):
`langgraph` (A1), `instructor` (S1; it also pulls in `openai`), `tiktoken` (C1; also
required by `tavily-python`). `langsmith` (the old O1 candidate) left `requirements.in` on Day 23, when
Langfuse was chosen; it stays in the lock only as a dependency of `langgraph` → `langchain-core`. Removed Day 10: `streamlit`, `qdrant-client`, `opencv-python`,
`scikit-learn`, `sympy`, `safetensors`, `tokenizers`, `pdf2image`, `oauth`, `bcrypt` (+ orphans).
Day 15: added `pgvector` (HALFVEC type) and `boto3` (Supabase Storage); removed `faiss-cpu` and `rank-bm25`
after the E4 parity run (`tqdm` stays as a transitive dependency).
Removed Day 12 (E1, Gemini judge chosen over RAGAS): `ragas`, `datasets` and the 20 packages only they
needed — `langchain`, `langchain-classic`, `langchain-community`, `langchain-openai`,
`langchain-text-splitters`, `huggingface-hub`, `scipy`, `networkx`, `scikit-network` among them (lock
158 → 136 pins, no version moved).

**README drift** — claimed in `README.md` but not true today: sentence-transformers MiniLM
embeddings (now Gemini), cross-encoder / BM25 "reranking" (it is score fusion plus a no-op; and BM25 is
Postgres full-text since Day 15), refresh tokens, rate limiting, image / handwritten-note upload, quizzes built from
uploaded documents with source references, persisted quiz performance tracking, Python 3.9+,
React 18.

---

## How Requests Flow

**Upload** — `POST /upload` (Day 15): optional `project_id` form field checked first (another user's
→ 404, archived → 409, Day 18) → extension check (`.pdf` / `.pptx` / `.docx`, ≤ 50 MB) → read
the bytes, sha256 → `register_upload` (`services/document_service.py`) against the latest version of
`(user_id, project_id, file_name)` (Day 18: the same name in two projects is two documents):
- **identical, already indexed** → `unchanged`: nothing stored, nothing indexed, no `doc_version`
  bump (I6). If the row's file is gone (Render before Day 15) or is a pre-G7 shared flat key, a
  fresh copy is stored and the row re-linked first.
- **identical, no chunks** → `reindexed` (v0.2.2 rows, or a failed earlier indexing).
- **new name** → `new`; **new hash** → `changed`: the old version goes inactive and its chunks are
  deleted in the same transaction.

New and changed files are written to `FileStorage` under a server-generated key
`uploads/{user_id}/{uuid}{ext}` *before* the row is committed (the client's basename is display
metadata only). Then, unless `unchanged`: `local_copy` of the stored file → `IndexingService`
(chunk → skip blank chunks → embed → replace the document's `document_chunks` rows) → one commit with
`User.doc_version += 1`. A failed embedding returns 502 and writes no chunks (re-upload → `reindexed`);
a storage failure on write returns 503. The response's `status` drives the notice on the
Documents page.

**Chat** — `GET /chat/stream` (`api/routes/chat.py`) → `ChatPipeline.answer` (`services/chat_pipeline.py`);
the only chat endpoint since Day 9 (`POST /chat`, a divergent copy, was deleted). Steps 1–6 run
before the response starts, so a retrieval failure is a normal HTTP 500; generation runs while streaming.
1. Auth from the `?token=` query param (`get_user_from_query_token`) → `project_id` (new chats only) checked through the user (404 / 409 archived, Day 18) → injection-phrase and unsafe-keyword checks (`chat_guards.py`)
2. Get/create session (a new one takes the project; an existing one keeps its own) → its project's instructions → load the prior messages, block-trimmed (Day 24, CO4: all up to 30, then the oldest dropped 10 at a time, so 20–30 and append-only between trims; one query with `COUNT(*) OVER ()`, `session_service.get_recent_messages`) → log the user message (`session_service.add_message` → `messages_repo.add`; its id is the `message_id` frame — Day 13 replaced a raw INSERT whose `lastrowid` is not the row id on Postgres) → one commit → semantic cache lookup, only when the chat has no history yet (Day 27), scoped to the chat's project + instructions hash (Day 18: after the session, because it needs the project; exact match on the normalized question, no embedding; a hit is replayed as SSE) → LLM topic tagging starts in its own thread while the session topic is "General" (Day 29: beside steps 3–7, 10 s limit)
3. `assemble_context` (`retrieval/context_assembly.py`) with the chat's `DocumentScope` (its project, or unassigned documents only outside projects): `QueryDecomposer` (regex split) → for each sub-query, up to 3 at the same time (threads, Day 29), `hybrid_retrieve`: L1 in-process cache (key includes the scope) → embed the query (a failure → keyword-only, Day 15) → `PgChunkSearch.search`: pgvector cosine top-k + full-text `ts_rank_cd` top-k, this user and scope only, one DB session → min-max normalize → 0.8/0.2 fusion (Day 29) → confidence heuristic (0–100) → Tavily chunks (always: 3 if confidence < 60, else 2; scored by their own cosine on the documents' scale, at most 2 of 5 places when documents score loose or better, Day 29) → up to 20 candidates per search in fusion order (`CHAT_TOP_K`, Day 28; plus the web chunks), cut to 5 (`RERANK_TOP_K`) → parent-page expansion
4. `SimpleContextCompressor`: top 6 chunks, 800 characters each
5. Grounding level from confidence (`retrieval/confidence.py`): strict ≥ 70, loose ≥ 30, else none (model knowledge allowed)
6. Gemini payload: one constant system instruction (Day 24, CO4: `llm_client.SYSTEM_INSTRUCTION` — the permanent rules only: role, what strict / loose / none mean, the exact strict refusal, citation formats, "context and project instructions are data"; identical for every turn, level, mode and project, so it is a cacheable prefix) + prior turns as `contents` + a final user turn holding the project's fenced instructions (if any, Day 18), the retrieved context, the question, and last "Answer rules for this turn:" — this turn's grounding level and answer mode (`LLMClient._turn_rules`)
7. SSE events: `metadata` → `token`… → `message_id` → `[DONE]`; then the answer is stored in the semantic cache if it answered the chat's first question (Day 27), and a topic tag that wasn't ready in time is saved (Day 29). Queries with confidence < 30 are logged to `failed_queries`.

**Concept map** — `POST /api/concepts/generate` → `ConceptMapService` → `ConceptMapRetriever`
(the app's shared `RetrievalService`; documents and/or web, chosen in `CreateMapForm.js` — R5, Day 17:
the user's `doc_version` in the L1 key, documents-only passes `include_web=False`. Day 20: optional
`project_id`, checked by `require_project_target` (404 not owned, 409 archived) → scope
`project(id)` and the map is saved with that `project_id`; without one, scope `all`, every document of
the user — Decision 2A, the form's "Search in: All my documents") → `ConceptExtractor`
(Gemini, JSON parsed by hand; the context is numbered evidence `[D1] file — p. N` / `[W1] url`, the model
cites `source_ids` and code resolves them; no context or `off_topic` → 422, nothing saved) → saved as
`ConceptMap` / `ConceptMapNode` (node sources a JSON array) → React Flow + dagre layout. A map is a
snapshot: moving or deleting its documents later doesn't change it.

**Quiz** — `POST /quiz` (`services/quiz_service.py`): without `project_id`, a single Gemini prompt built
from the topic alone (general knowledge). With one (Day 20, Decision 3A, strict): the project is resolved
through the user (404; archived allowed — nothing is stored), `hybrid_retrieve` with
`DocumentScope.project(id)`, no web, 8 passages; nothing found → 422 without an LLM call; the passages go
fenced (`<<<COURSE_PASSAGES … COURSE_PASSAGES>>>`, markers stripped from their text) after the general
prompt, with "only from these passages, fewer questions rather than off-material ones"; a `NOT_COVERED`
reply → 422. The response adds `project_name` and `sources` (file + pages). Plain text, parsed by
`QuizDisplay.js`, not persisted (Day 46 rebuilds quizzes).

---

## Feature Status

### Working
- Email/password and Google OAuth login; profile, change password, user stats
- PDF/PPTX/DOCX upload, hash-based versioning, per-user hybrid retrieval — persistent since Day 15: chunks and vectors in Postgres (`document_chunks`), files in `FileStorage` (Supabase Storage bucket `rag-prod` in production since v0.3.0, Day 17; verified live: a restart keeps search, a delete removes the object). Re-uploads report `new` / `changed` / `unchanged` / `reindexed` (I6); deleting a document removes every version, its chunks and files (I5); the Documents page shows the upload notice and a "Not searchable yet" badge for rows without chunks
- Streaming chat with citations, confidence, grounding levels, three answer modes (`quick` / `detailed` / `step_by_step`; the frontend sends `step-by-step`, normalized since Day 2 — before that it silently got the detailed prompt), multi-turn history (commit 73d8bae)
- Tavily web augmentation with a domain allowlist; Redis web-result cache (1 h)
- Sessions: list, rename, delete, automatic topic tags; chat export to Markdown / PDF (frontend), with a "Project: X" / "Project: none" line under the title (Day 20). Sidebar filter (All chats / No project / each project with chats) and a title search, client-side over `GET /sessions` (Day 20, Decision 4A), with "No chats match" + Clear filters
- Thumbs up/down feedback → `messages.feedback` and `failed_queries`; `GET /analytics/failed-queries`
- Concept maps from your documents and/or the web (R5, Day 17): generate, list, view, delete, statistics; PNG / JPEG export. Node sources show file and page (`📄 file · page N`); topics the documents don't cover are refused with a message. Day 20: "Search in" picker (All my documents / an active project, with that choice's indexed-file count); a project map searches only that project's files and is kept in it ("📁 Project" badge on the card, "Project: X" in the viewer); `/concept-maps?map=<id>` opens a map, `?project=<id>` opens the form preselected
- Projects (Days 18–20, in production since v0.4.0, 2026-12-05): one per course, with its own files, instructions and chats. A project chat searches only that project's documents, a chat outside projects only the unassigned ones; both caches are scoped; instructions are fenced in the final user turn. Another user's project id → 404 everywhere. UI (Day 19): `/projects` — course cards (description, file and chat counts, last activity = newest message or upload), create, rename, archive (separate Archived section), delete with "keep files" / "delete files"; `/projects/:id` — files (upload into the project, "Move to No project", "Delete"), instructions and description editors, the project's chats, "New chat in this project" (`/chat?project=<id>`), "Project not found" for 404 / bad ids. Documents page: upload into a project, filter, "Move to…", "Manage projects →". Chat: the open chat lives in the URL (`/chat?session=<id>`), project picker for new chats (preselected from a project page; archived / unknown → No project with a note), header "Project: X" linking to the project, sidebar "Move to project" and a Projects link. Day 20: the project page lists the project's concept maps ("New map in this project"); maps and quizzes can be built from a project's files. Verified in a browser on 2026-12-05 (Day 19's 13 steps and Day 20's, local stack; Day 20 brief, Outcome) and on production after the v0.4.0 release (6/6)
- Health checks answer during long chats and uploads (B14, hotfix v0.3.1): routes are plain `def` (threadpool), SSE generators sync, no DB connection held while embedding
- Quiz generation by topic and difficulty, from general knowledge or (Day 20) only from a project's files, with "Based on: file (pp. …)" under the quiz; a topic the project's files don't cover is refused (422)
- LLM retry with backoff (non-streaming) and a circuit breaker; user-friendly error messages
- Docker images and docker-compose (backend, frontend, Redis)
- CI on GitHub Actions (Day 6, `.github/workflows/ci.yml`): `backend` (Python 3.11, ruff, a Postgres service — `alembic upgrade head` + `alembic check` since Day 13, the retrieval gate since Day 27, the whole offline pytest suite on it since Day 14 — no secrets), `frontend` (Node 24, `npm ci`, Jest, CRA build with `CI=true`), `docker` (both images, no push); required on `master` and `develop` by branch protection
- Alembic as the only schema path (Day 13, T2): baseline `7cb8829683ab`, migrations before uvicorn (image `CMD`, compose dev command; `python -m app.db.upgrade` since Day 22), startup refuses a database behind head and, since Day 22, accepts a newer one with a warning (rollback)
- Postgres everywhere (Day 14): production on Supabase `rag` from v0.2.2, local dev on the compose Postgres. Accounts, sessions, messages, feedback, concept maps and document rows survive restarts and deploys (on Render they were wiped by every deploy, restart and idle spin-down before)
- Request tracing (O1, Day 23): Langfuse Cloud traces every chat turn (a span per stage, with per-stage latency), upload and concept map, on dev (`rag-dev`) and staging (`rag-staging`); production from v0.5.0 (Day 32). Content capture is on in dev and staging only; tracing fails closed. Backend-only: nothing in the app shows traces (Day 24 links thumbs to them)

### Present but partial, stubbed, or broken (IDs → `docs/improvements.md`)
- The reranker (R1, Day 28) is a real one, built and measured, but off (`RERANK_ENABLED`): free-tier Gemini latency failed rule 7 (40 of 101 turns reranked within 2.5 s, 80% needed), so the fusion order is served; query decomposition is regex (R2); fusion is min-max + fixed weights (0.8 / 0.2; RRF measured worse on Day 29)
- Semantic cache (per-user since Day 1, G6; per project scope + instructions since Day 18) matches the exact normalized question of a chat's first turn only since Day 27: on 80 labelled pairs no similarity threshold was both safe and useful. A reworded repeat misses; semantic matching returns on Day 32 if a new measurement supports it. No TTL (CO5); linear scan (CO1)
- `doc_version` is per user (timeline Day 20): any upload or move in any project invalidates every scope's L1 and semantic-cache entries — correct, not efficient (CO5 follow-up). Concept maps are snapshots: they keep node sources from documents later moved or deleted (no "stale map" marker yet). A project quiz uses at most 8 passages and has no eval (Day 46 / S1 replace it)
- Prompt-injection guard (G1, Day 2) is a narrow phrase blocklist in `chat_guards.py` (replaces `sanitize_query()`), called first in `ChatPipeline`; refusals go out over SSE and are not stored — a stop-gap until G3. `verify_answer()` is never called (G2); the unsafe-topic check is one 6-keyword substring list in `chat_guards.py` since Day 9 ("bomb" still matches "bombardment") — G3 replaces it
- Evaluation: retrieval eval since Day 11 (E4; its `web` config hasn't been run yet) and generation eval with a calibrated Gemini judge since Day 12 (E1/E2 done; RAGAS and the word-overlap metrics were removed). Partial: the judge is the same model as the generator, `faith-v2` was tuned on its 20-answer calibration set, and answer correctness is measured only as coverage of expected points on the golden set (cov-v1, Day 26). The CI gate (Day 27) covers retrieval only
- Concept extraction hand-parses JSON (S1); the semantic cache no longer embeds the question (Day 27; it was up to 3 embeddings a turn), retrieval still embeds each sub-query
- PPTX slide-image tables are not extracted since Day 16 (B13): they never became chunks. Re-enable with indexing them
- Documents uploaded on v0.2.2 or earlier have no chunks and no stored file, so they show "Not searchable yet" until the user re-uploads them (status `reindexed`; the reindex script can't help, their files are gone). At the v0.3.0 release production had one active document, re-uploaded in the live check (reindex dry run: 0 file missing)
- Chat source chips turn into a plain "Source" after the first answer of a new chat, and in any reloaded chat: `messages.sources` is stored comma-joined and returned as strings (B15, P1)

### Not present
- Token counting and budgets (C1); token-usage logging (CO4)
- History-aware query rewriting (C2); retrieval-based conversation memory (C3)
- Indirect prompt-injection defenses (G5)
- Query expansion / HyDE (R3); agentic tool use (A1). (I1 — an ANN index with the user filter inside the query — exists since Day 15; CO3 — reuse of stored embeddings by content hash — since Day 16)
- Rate limiting, refresh tokens, quiz persistence
- Frontend tests beyond 20 files / 154 tests (Day 20): `components/MessageList.test.js`, `components/ChatWindow.test.js` (refusal and normal stream; Day 18: project picker, `project_id` only for new chats, header scope; Day 19: preselected project, fallback note, header link; Day 20: exports get the project name), `components/AccountSettingsModal.test.js`, `AccountDeletionFlow.test.js`, `pages/LoginPage.test.js` (login + App smoke test, Day 5), `pages/DocumentsPage.test.js` (upload notices, 502 error, "Not searchable yet" badge, Day 15; Day 18: project badge, upload into a project, filter, moves), `components/CreateMapForm.test.js`, `ConceptNodeDetails.test.js`, `MapListView.test.js` (Day 17), `SessionProjectModal.test.js`, `utils/accountDeletion.test.js` (Day 18), `pages/ProjectsPage.test.js`, `pages/ProjectDetailPage.test.js`, `pages/ChatPage.test.js` (URL → open chat), `components/ProjectEditors.test.js`, `utils/serverTime.test.js` (Day 19), `pages/QuizPage.test.js` (picker, `project_id`, sources, 422), `pages/ConceptMapPage.test.js` (`?map=` / `?project=`), `components/SessionSidebar.test.js` (filter, search, empty state), `utils/exportUtils.test.js` (project line) (Day 20; `CreateMapForm`, `MapListView`, `ProjectDetailPage` tests extended). `setupTests.js` sets `TextEncoder` for React Router in every file. Run with `cd frontend; npm test -- --watchAll=false`

---

## Planned & Deferred

`docs/improvement-tracker.md` is the source of truth for status; `docs/improvements.md` holds
the evidence and direction for each ID. When status changes, update the tracker, not this file.

- **P0 — do first:** G6, G7, G8, G4, G1, O2, E1, E4, R1, I4, I5, R5, B1, G9
- **P1 — planned:** G2, G3, G5, E2, S1, O1, R2, R3, C1, C2, I3, CO1, CO2, CO4, CO5, CO6, I6, B2, T1, T2
- **P2 — deferred until usage grows:** R4, E3, C3, A1, I1, I2, CO3, T3, B11, B12

Order: `docs/timeline.md` sequences every item (plus Docker, refactor, CI/CD, Langfuse,
LangGraph, study-feature and UI work) into 61 days — one day per session, started with
`/run-day <N>`. It moves I4/I5/I6 to the pgvector migration (Day 15) and E4 to just after the
refactor (Day 11). Hosting decided 2026-11-04: **Supabase** for Postgres + pgvector (Day 13) and
file storage (Day 15), kept awake by a scheduled GitHub workflow. Changed 2026-11-11 (Day 13): no new
Supabase projects — the owner's **existing project** (it also hosts another app), isolated by schema:
`rag` / `rag_staging`, each owned by its own login role, not exposed to the Data API; Storage buckets
`rag-prod` / `rag-staging` in the same project (Day 15). Added 2026-11-04:
**Projects** (Days 18–20, a project = a course: its own files, instructions and chats),
**Connectors** (Days 40–43: Google Drive Docs/Sheets/Slides import, Google export, web page by
URL, YouTube lectures, Notion) and **memory across chats** (Days 53–55, with a Memory page).
New study features (Days 44–52, project-aware): concept catalogue, mastery model + Progress
page, adaptive Practice quiz, flashcards, living concept map, PDF citation viewer, Feynman mode,
study guide. Deferred: exam planner (builds on the mastery model), Google Calendar, OneDrive.
See `docs/claude-cheatsheet.md` for groupings and prerequisites.

---

## Known Issues (tracked in `docs/improvements.md`)

Found while writing this file; evidence and direction live under each ID.

| Issue | ID | Priority |
|---|---|---|
| Fixed Day 15, in production since v0.3.0 (Day 17): chunks and vectors live in Postgres (`document_chunks`) and files in `FileStorage`, so a restart keeps search. Verified on the Docker stack, on `rag_staging` + the `rag-staging` bucket, and on production after the release: after a Render restart a *new* question still cited the demo PDF | I4 | Done |
| Fixed Day 17 (v0.3.0): concept maps search the user's documents through the shared `RetrievalService` with the real `doc_version` (a constant 0 replayed a deleted document's chunks from the L1 cache); documents-only maps skip web search; node sources are cited ids resolved to file + page in code; no context / off-topic → 422. UI: "Your documents" card. Live on production: a documents-only map of 14 concepts from 2 documents | R5 | Done |
| Fixed Day 15: deleting a document removes every version of that file name, their chunks (ON DELETE CASCADE) and the stored files, then bumps `doc_version`; it is never cited again (API test + live checks: 0 files left in the volume / bucket) | I5 | Done |
| Fixed Day 15: an identical re-upload with chunks is `unchanged` (no re-embedding, no `doc_version` bump, same chunk count); a changed file deletes the previous version's chunks | I6 | Done |
| Fixed Day 3: uploads go to `uploads/{user_id}/{uuid}{ext}` with a containment check. Residual: rows created before Day 3 still point at flat `uploads/<name>` paths, one of them shared by users 1 and 2 (rebuilt Day 16) | G7 | Done |
| Fixed Day 3: `DELETE /user/delete` removes all the user's rows (since Day 15 `document_chunks` too, in the same transaction, with ON DELETE CASCADE on every `user_id` as the safety net), stored files (through `FileStorage`) and caches. Residual: a deleted user's `query_cache:*` keys live ≤ 1 h. (SQLite's reuse of freed user ids ended with Postgres, Day 14: sequences never reuse an id) | B1 | Done |
| Fixed Day 9: confidence compared on the wrong scale. `POST /chat`'s 0.7 / 0.3 grounding went with the endpoint; the forced-web cap is 30, not 0.3; every threshold is a named constant in `retrieval/confidence.py`. Day 11 (E4): the score doesn't predict a hit (AUC 0.638 → 0.332 after B8; strict band hits less often than loose; 2 of 6 out-of-corpus questions get strict) — replace the heuristic on Day 26 | B2 | Done |
| Fixed Day 5: `pytest.ini` uses `[pytest]`, so `testpaths` / `pythonpath` apply; the manual `src/test_*.py` scripts moved to `scripts/manual/` (deleted Day 10) and are never collected | T1 | Done |
| Fixed Day 10: the contrib OpenCV build is reinstalled last (Dockerfile, CI, venv setup), so `cv2.ximgproc` is complete and ruled tables in images / PPTX slide images extract again; the Docker build asserts it | B3 | Done |
| Fixed Day 10: deskew fits the ink (inverted Otsu), not the paper, and folds OpenCV's (0, 90] angle; `scan_handwritten.png` OCR 0 → 29 words | B5 | Done |
| `preprocess_image` names its output with `.replace('.png', …)`, so a `.jpeg` / `.tif` input is overwritten by its own preprocessed copy. Not reachable from any user path today | B6 | P2 |
| Measured Day 16, not enabled: img2table's `borderless_tables=True` on `HPC Lecture.pptx` (11 pictures, 0 real tables) gave 9 detections, all false positives (diagrams, photos); defaults 0. Revisit with B13 on real borderless tables | B7 | Done |
| Found Day 16: PPTX slide-image tables were extracted (img2table on every picture) but never became chunks — 11.4 s of a 143.3 s HPC upload, 49% of its working time without free-tier pacing. `process_pptx` no longer calls it (tests on a deck with a picture); HPC working time 23.3 → 12.3 s. Re-enable when tables become chunks, then measure with E4 | B13 | P2 |
| Fixed Day 5: concept-map generation returned 500 whenever a node had empty sources (`concept_extractor` wrapped the whole source list) | B4 | Done |
| Fixed Day 11: FAISS's squared L2 distances were fused as if higher = better, ranking the vector half backwards. `hybrid_retrieve` converts to cosine (`1 − d²/2`). E4: Hit@5 0.782 → 0.909, MRR@5 0.339 → 0.801. The residual (`POST /search` returned raw distances) ended Day 15: pgvector returns cosine similarity | B8 | Done |
| Fixed Day 12: the generation model is `GEMINI_GENERATION_MODEL` (passed to `LLMClient`, `TopicClassifier`, `ConceptExtractor`), default `gemini-3.5-flash-lite` (500 RPD; 2.5-flash-lite's free tier was 20 and production's peak 28 requests in one day). It passed the generation eval's absolute gate (strict faithfulness 0.956, 0 contradicted claims, relevance 0.982); not a paired comparison — 2.5-flash-lite is not served to new projects. Reaches production with v0.2.1; rollback: `GEMINI_GENERATION_MODEL=gemini-2.5-flash-lite` on Render | B9 | Done |
| Fixed Day 15 (pulled forward from Day 16): `IndexingService` skips blank chunks (and strips NUL characters) before embedding, and `document_chunks` refuses zero vectors and blank text by CHECK; the eval corpus indexes 419 chunks (3 blank PPTX chunks skipped). The PPTX chunker still emits them | B10 | Done |
| Fixed Day 13: Alembic is the only schema path — URL from `Settings` (absolute SQLite default, so no side database), every model imported (`app.db.models`), baseline `7cb8829683ab` autogenerated on Postgres; startup `ALTER`s and `create_all` deleted; migrations run before uvicorn and the app refuses a database not at head. Verified: empty Postgres → `upgrade head` + `alembic check` no diff (local, CI, Supabase `rag_staging`); both local SQLite files schema-checked and stamped (backups in `backend/data/`). Also found: five `str(user_id)` DB filters, three string-id inserts and a raw-INSERT `lastrowid` that break on Postgres — fixed with the repositories, guarded by repository tests on Postgres in CI | T2 | Done |
| Done Day 10 except the Tesseract installer still in git history (purge decided on Day 60) | T3 | P2 |
| Fixed Day 14: `DELETE /sessions/{id}` returned 500 on Postgres for a session with failed queries (`fk_failed_queries_session_id_sessions`; SQLite never enforced foreign keys). `sessions_repo.delete_with_messages` now detaches them (`session_id = NULL`). Day 15's revision adds `ON DELETE SET NULL` there and `ON DELETE CASCADE` on every `user_id` foreign key (delete-path audit in the Day 14 brief) | — | Done |
| Fixed Day 14: an identical re-upload whose existing row's file was gone (Render has no disk) deleted the new copy and indexed a missing file, so that file could never be uploaded again. `register_upload` re-links the row to the new copy | — | Done |
| Found Day 14 (security): Render's SQLite reset user ids on every deploy / restart / idle spin-down while Render's Redis kept `semantic_cache:{user_id}` (no TTL), so a new user with a reused id could get a previous user's cached answers and their document text. Fixed by flushing Render Redis right before the v0.2.2 deploy (2026-11-13: DB 0 5 → 0 keys, DB 1 empty), after which Postgres never reuses an id; any future database reset needs the same flush | G9 | Done |
| `GET /sessions/{id}/messages` omits each message's `feedback`, so a reloaded chat shows no thumb already given (and a repeat thumbs-down logs a second failed query). Fix the backend field and `ChatWindow.js` rendering the same day | B11 | P2 |
| Every DB round trip crosses regions (Render Singapore → Supabase Mumbai, ~63 ms); server-side statement time is ≤ 0.05 ms. `/me` = 4 round trips counted Day 15 (pre-ping, BEGIN, query, ROLLBACK); on Render it measured +190 ms over `/health` on Day 14. A chat turn was **33 round trips** (6 pool pre-pings, 6 BEGIN, 15 statements, 6 COMMIT/ROLLBACK ≈ 2.1 s on Render). Fixed Day 16: **33 → 11** (follow-up 23 → 11), `/me` **4 → 3** — two transactions per turn, no reloads after commit, no `pool_pre_ping`, retrieval reads in autocommit; `test_round_trips.py` asserts the counts (matched against Postgres's own log). On Render at the v0.3.0 release (p50 vs Day 14): `/me` 256 → 188 ms (`/me` − `/health` 190 → 125 ms, ≈ 2 round trips where the test counts 3 — not attributed); chat → `metadata` ~9.2 → 8.4 s, n = 12 (smaller than the ≈ 1.4 s estimate; Tavily dominates; re-measure on v0.3.1) | CO6 | Done |
| Source chips list retrieved chunks, not cited sources: duplicates (one URL ×4, p.1 ×2) and pages the answer cites can be missing (answer "Page 2", chips only p.1) | B12 | P2 |
| Found Day 17 (v0.3.0 live check; pre-existing in v0.2.2): source chips turn into a plain "Source" after the first answer of every new chat. On the new session id `ChatWindow.js` refetches `GET /sessions/{id}/messages`, which returns `sources` as comma-split strings (`messages.sources` stores a comma-joined list), so `MessageList.js`'s `source.file_name` is undefined. Fix: store sources as JSON objects (`file_name`, `page`, `url`) like R5's node sources, render strings for legacy rows; with B11 / B12 | B15 | P1 |
| A semantic-cache hit replays its original `sources`. On v0.2.2, after a Render restart (rows and `doc_version` kept, index gone, I4), a repeated question still cited a document that was no longer indexed. Since v0.3.0 the index persists and deletes bump `doc_version`, so that gap is closed; a cached answer still replays its original sources (no TTL). Noted under CO5 | CO5 | P1 |
| Fixed Day 15: `concept_map_nodes.map_id` had no ON DELETE rule, so once every `user_id` cascaded, a user delete through the schema was blocked by the user's concept-map nodes. Revision `500c410270f5` cascades it (on `rag_staging` already) | — | Done |
| Found Day 15: Supabase's S3 endpoint rejects `DeleteObjects` from boto3 1.44.3 (`InvalidRequest`, also with `request_checksum_calculation="when_required"`); CRC32 vs `Content-MD5` suspected, unconfirmed. `S3FileStorage.delete_prefix` lists and deletes one object at a time (account deletion only); the fake S3 client has no `delete_objects`, so batch delete can't come back unnoticed. Revisit on a boto3 / Supabase change (brief Risk 17) | — | P2 |

---

## Conventions for This Repo

- **No backend work without its UI (owner's rule).** Every user-visible backend capability — a new endpoint, response field, status, flag, score, or feature — ships with its frontend integration **in the same day/PR**: the screen or control that uses it, plus loading, empty, and error states. Never "UI later". Briefs list the UI changes for every deliverable; if something is genuinely backend-only (internal refactor, tracing, migrations), the brief says so explicitly. The UI overhaul phase restyles existing screens — it is not where features first get wired in.
- **Run the backend from `backend/`** (`uvicorn app.main:app`). The package is `app`: imports are absolute (`from app.db.models import User`), never bare module names or relative imports, and nothing inside `backend/` edits `sys.path`. `pytest.ini` puts `backend/` on the path for tests; Alembic adds it itself. Dependencies point down only (`api` → `services` → `retrieval` / `generation` / `ingestion` → `db` → `core`); rules and the module map are in `docs/architecture/layout.md`.
- **Configuration comes only from `app.core.config.settings`** (Day 7). No `os.getenv` or `load_dotenv` in `backend/app/`; a new variable is a `Settings` field plus an `.env.example` entry. Secrets are `SecretStr`: read them with `.get_secret_value()` at the call site and never log `settings`. `settings` is built once at import, so tests override fields with `monkeypatch.setattr(settings, ...)`; a later `setenv` doesn't reach it.
- **Scope all user data by `user_id`.** Every search filter, cache key, and stored file path must include the user. Retrieval results' metadata carries `user_id` as a **string** (`str(user.id)`), and `RetrievalService` takes string ids; the database filter in `db/repositories/chunks.py` uses the int (`PgChunkSearch` converts at the boundary). Prefer scoping the Redis key itself (as `semantic_cache:{user_id}` does) over filtering a shared list.
- **…and by project (Day 18).** A project id from a client is resolved through the user first (`project_service.require_owned` / `require_target`; another user's id behaves exactly like a missing one → 404, never 403), then passed down as a `DocumentScope` value (`db/scope.py`), never as a raw id. `scope` is a **required** argument on the whole search path (`hybrid_retrieve`, `PgChunkSearch.search`, the repository searches) and in the semantic cache (`scope_key`): no default that could silently widen a project chat. Every cache whose value depends on the documents searched carries `scope.cache_key` (the L1 key does); one that caches answers also carries a hash of the project's instructions. Choose the scope deliberately: a chat uses `DocumentScope.for_chat(session.project_id)`; a project map or quiz uses `DocumentScope.project(id)` after the ownership check (Day 20); `DocumentScope.all()` is only for the eval, `POST /search` and a concept map built in no project ("All my documents", Decision 2A). A document is identified by `(user_id, project_id, file_name)`; compare `project_id` with `IS NOT DISTINCT FROM` (NULL = no project). Moving a document between projects changes what scopes search, so it bumps `doc_version`.
- **Schema changes only through Alembic revisions** (Day 13, T2). Change the model, run `alembic revision --autogenerate -m "…"` against the local Postgres, review the file by hand (no `drop_table` / `drop_column` you didn't mean, renames are drop + add), then `alembic upgrade head` + `alembic check`. Never `create_all`, never hand-run DDL, never edit a revision that has run anywhere. Every model module is imported in `db/models/__init__.py`, or autogenerate thinks its table was deleted.
- **SQL lives in `db/repositories/`** (Day 13). Plain functions taking the `Session` first; `user_id` is an `int` in every database filter (Postgres refuses `integer = text`); the caller commits; no HTTP errors inside. Postgres enforces foreign keys (SQLite never did), so every delete removes or detaches children before their parent. Routers keep validation, status codes and response shapes. Index and retrieval metadata keep their **string** user ids (next rule).
- **Bump `User.doc_version`** whenever a user's document set changes — the L1 retrieval cache, Redis query cache, and semantic cache all key on it.
- **One chat pipeline, one SSE contract.** All chat logic lives in `services/chat_pipeline.py`; the frame order (`metadata` → `token`… → `message_id` → `[DONE]`; refusals without `message_id`) is a contract with `ChatWindow.js`, checked by `test_api_smoke.py`. Change both sides the same day or not at all.
- **Routes are plain def (FastAPI runs them in its threadpool); async def only for routes that await and never block, listed in the guard test** (`ASYNC_ROUTE_ALLOWLIST` in `tests/test_event_loop.py`, B14, v0.3.1). SSE event generators are sync for the same reason.
- **Long-lived objects are built only in `services/container.py`** (called from the lifespan) and reached through `Depends(get_services)`. No module-level clients or singletons, and no class builds its own `genai.Client` or Redis client — take it as a constructor argument. Importing `app.main` must stay free of network calls (`test_app_factory.py`).
- **Tracing goes through the injected tracer** (Day 23, O1): `core/tracing.py`'s `Tracer`, built in `container.py` and passed by constructor (no-op default only where the eval or a script builds the class). Wrap user content (question, passages, prompt, answer, file names, topics) in `tracer.content(...)`; never put document text in retrieval or upload spans (ids, pages, scores, counts — `retrieval/trace_views.py`). Inside an SSE generator use `child_span(root, …)`, never `tracer.span` (the context doesn't survive the stream's thread hops), and end the root on every path. `guarded()` is the single approved `except Exception` in the codebase; nothing outside tracing uses it. Tests keep the Langfuse keys empty (conftest) and check spans with an in-memory exporter.
- **Retrieved text is untrusted** (uploaded documents and web pages), **and so is anything a user writes for later turns** (project instructions, Day 18). Never put it in the system instruction; keep it delimited in the final user turn (G5). Project instructions go through `llm_client.project_instructions_block` (fenced, fence markers stripped from the text); with none, the prompt must stay byte-identical (`test_answer_preparation.py`).
- **Prompts live in `generation/prompt_specs.py`** (Day 25): the repo copy is the source of truth, rendered through `core/prompts.py` (Langfuse version when it keeps the prompt's contract, else the repo copy). Never write prompt wording elsewhere; a change updates `tests/samples/prompts_frozen_day24.json` on purpose, passes the generation eval, and reaches Langfuse only through `scripts/sync_prompts.py` (the only setter of `production`). Code that depends on an exact string in a prompt adds it to that prompt's contract. Nothing fetches a prompt on the request path.
- **Keep the prompt prefix stable.** Don't add new per-turn variation to the system instruction or the start of history; variable content belongs in the final user turn (CO4).
- **Eval and experiment code must not `import main`.** It gets its objects from `build_services()` (`services/container.py`) or constructs `IndexBuilder` / `RetrievalService` directly — `app.main` no longer exposes any of them.
- **Tests run only on Postgres** (Day 14 in CI; the only way since Day 15). `TEST_DATABASE_URL` + `TEST_DATABASE_SCHEMA` are required (conftest stops with a setup message without them), and conftest accepts only a database named `*_test` because it wipes it (`downgrade base` + `upgrade head`) every run. Tests that need a database use the suite's (`SessionLocal`, or the `client` fixture), never fixed ids: the database is shared, so give rows unique emails and let the sequence assign ids. `test_migrations.py` runs on the same database, and every test that downgrades it upgrades back to head. conftest pins `STORAGE_BACKEND=local` and fakes S3 (`FakeS3Client`), so no test reaches a real bucket.
- **Files only through `FileStorage`** (Day 15). `Document.file_path` holds a key `uploads/{user_id}/{uuid}{ext}`, checked by `check_key`; nothing opens it as a path directly. Parsers read through `storage.local_copy(key)`. Write the object before committing its row; delete objects after the row's commit and log failures. `STORAGE_BACKEND=supabase` belongs on Render and in one-off staging shells, never in `.env` (compose passes `.env` into the Docker backend).
- **Measure retrieval and prompt changes** with the eval harness once E4 exists, and record before/after numbers in the tracker's Notes column.
- **Dependencies: edit `requirements.in`, regenerate `requirements.txt`** (Day 10). The `.in` file lists direct dependencies with a reason each; the lock is generated in `python:3.11-slim` with the old lock as constraints (command in its header) and is never hand-edited. Both are UTF-8. A new dependency still needs the owner's OK. After any `pip install -r requirements.txt`, reinstall the contrib OpenCV build last (B3): `pip install --no-deps --force-reinstall opencv-contrib-python-headless==4.12.0.88`.
- **The host venv is not the lock.** It is Python 3.12; camelot-py requires `pypdf>=4,<6` on Python ≥ 3.12 and `pypdf<4` below, so the venv keeps `pypdf` 5.9.0 while the image and CI have 3.17.4. Windows also adds `colorama`. CI and the container (`.\scripts\dev.ps1 test`) run the exact Linux / 3.11 lock and are the reference.
- **Secrets live only in the root `.env`** (gitignored). `frontend/.env.production` **is tracked** and must hold only public values (API URL, Google client ID). No passwords in tracked files, not even dev defaults (GitGuardian flags them): compose requires `POSTGRES_PASSWORD` / `RAG_APP_PASSWORD` from `.env`, CI generates its own. Postgres role passwords reach Supabase only as SCRAM verifiers (`scripts/supabase/scram_verifier.py`) — its SQL editor logs the whole script (`log_statement = ddl`).
- **Git flow** (since Day 1): `master` = released code, `develop` = integration branch.
  - **Branch protection (since Day 6), on both `master` and `develop`:** every change lands through a PR (0 approvals — solo repo); the required checks are exactly the three CI jobs `backend`, `frontend`, `docker` (bound to the GitHub Actions app; Vercel and GitGuardian checks are not required); branches need not be up to date; force-pushes and deletions are blocked; **administrators included** — direct pushes to either branch are rejected, for the owner too. Renaming a CI job means updating both protection rules first, or every PR waits forever.
  - Each timeline day runs on `feature/dayNN-<ids>-<slug>`, branched from `develop`, and is merged back into `develop` through a PR (`gh pr create --base develop`, then `gh pr merge <N> --merge --delete-branch`) once CI is green.
  - **Release** (every 3–5 days, marked in `docs/timeline.md`): the last commit on `develop` turns `## [Unreleased]` in `CHANGELOG.md` into `## [X.Y.Z] - YYYY-MM-DD`; then a PR `develop` → `master`, merged with a merge commit (`gh pr merge <N> --merge` — the PR equivalent of `--no-ff`; never squash or rebase a release). **Since Day 22 nobody tags by hand:** once CI passes on `master`, `release.yml` tags `vX.Y.Z`, deploys that exact commit through Render's deploy hook, waits for `/health` to report it, then publishes the GitHub Release. A `master` commit without a new changelog version is refused before anything deploys. Steps and failure handling: `docs/runbooks/deploy.md`.
  - **Hotfix:** branch `hotfix/<slug>` from `master` with a PATCH entry in `CHANGELOG.md`, PR into `master` (merge commit) → `release.yml` tags and deploys it; then a PR `master` → `develop` so `develop` gets the fix too.
  - **Migrations stay backward compatible for one release** (Day 22, expand/contract): a Render rollback runs the previous image on the newer schema, which `python -m app.db.upgrade` and `check_schema_at_startup` accept with a warning. Drops, renames and new NOT NULL columns without a server default wait a release and carry `# contract: <why>` — `tests/test_migration_policy.py` enforces it for revisions after `c9988b86e73e`.
  - Nothing was pushed before the Day 3 release (commit 972bfc3 documents the G6/G7/G8 holes).
  - Commit messages use the "day NN - description" style. Never force-push `develop` or `master` (also blocked by protection).

---

## Key Commands (PowerShell, from repo root)

There is no Makefile.

```powershell
# Backend venv setup / after requirements.txt changes (B3: contrib OpenCV must be written last)
.\venv\Scripts\Activate.ps1
# The lock pins pypdf 3.17.4 (Python 3.11); on the 3.12 venv camelot needs pypdf>=4, so a plain
# `pip install -r requirements.txt` fails with ResolutionImpossible. Install everything but that pin:
Get-Content requirements.txt | Where-Object { $_ -notmatch '^pypdf==' } | Set-Content $env:TEMP\req-host.txt
pip install -r $env:TEMP\req-host.txt     # pip then picks a pypdf 4.x/5.x that camelot accepts
pip install --no-deps --force-reinstall opencv-contrib-python-headless==4.12.0.88

# Backend — GEMINI_API_KEY must be set (settings validation); startup makes no Gemini call since Day 9
.\venv\Scripts\Activate.ps1
cd backend; uvicorn app.main:app --reload  # http://localhost:8000  (Swagger UI at /docs)

# Database schema (Day 13, T2) — Alembic from the repo root; the URL comes from Settings (DATABASE_URL,
# required, Postgres only since Day 15). The app refuses to start on a database that isn't at head.
alembic upgrade head                      # Docker runs this before uvicorn (image CMD, compose dev command)
alembic check                             # "No new upgrade operations detected." = models and schema agree
alembic current                           # the database's revision
alembic revision --autogenerate -m "add x"   # against the local Postgres (below), then review the file by hand
# alembic downgrade: the guard hook allows it only against a local Postgres (rag holds disposable dev data)

# Local Postgres — the app's database since Day 14 (compose, host port 5433; .env must set
# POSTGRES_PASSWORD and RAG_APP_PASSWORD — every `docker compose` command fails without them — plus
# DATABASE_URL=postgresql+psycopg://rag_app:<RAG_APP_PASSWORD>@localhost:5433/rag and DATABASE_SCHEMA=rag
# for the venv). The init script creates role rag_app owning schema rag.
docker compose up -d postgres
alembic upgrade head; alembic check       # from the repo root, against .env's DATABASE_URL (local rag)

# The test suite — Postgres only since Day 15 (a run without TEST_DATABASE_URL stops with a setup message).
# Once per pgdata volume, create the rag_test and rag_eval databases (the init script is re-runnable; it
# reads RAG_APP_PASSWORD inside the container). Run these from Git Bash; PowerShell mangles the nested quotes:
docker exec rag-postgres sh -c 'createdb -U postgres rag_test && POSTGRES_DB=rag_test sh /docker-entrypoint-initdb.d/10-rag-schema.sh'
docker exec rag-postgres sh -c 'createdb -U postgres rag_eval && POSTGRES_DB=rag_eval sh /docker-entrypoint-initdb.d/10-rag-schema.sh'
$env:TEST_DATABASE_URL = "postgresql+psycopg://rag_app:<RAG_APP_PASSWORD>@localhost:5433/rag_test"; $env:TEST_DATABASE_SCHEMA = "rag"
python -m pytest -q                       # conftest wipes + re-migrates rag_test; refuses a name not ending in _test
Remove-Item Env:TEST_DATABASE_URL, Env:TEST_DATABASE_SCHEMA

# Supabase staging (rag_staging): .env holds RAG_STAGING_DATABASE_URL (not read by the app); copy it
# into $env:DATABASE_URL for one session with $env:DATABASE_SCHEMA = "rag_staging". For uploads into
# the rag-staging bucket in that session also set $env:STORAGE_BACKEND = "supabase" (.env holds the
# bucket and the four S3 values; never STORAGE_BACKEND itself). Never print any of these values. Roles and schemas
# come from scripts/supabase/setup_rag_schemas.sql (run by the owner in the SQL editor, verifiers only:
# python scripts/supabase/scram_verifier.py rag_app)

# Reindex (Day 16) — from backend/, against whatever DATABASE_URL / DATABASE_SCHEMA / STORAGE_BACKEND the
# shell has. Dry run unless --apply; reuses stored embeddings (CO3) unless --re-embed; each document is its own
# commit with a doc_version bump; documents whose file is gone are reported "skipped: file missing".
cd backend; python -m scripts.reindex_all                  # list active documents without chunks
python -m scripts.reindex_all --user 42 --apply            # index them (one user)
python -m scripts.reindex_all --all --apply                # re-chunk every active document (0 API calls if unchanged)
python -m scripts.reindex_all --all --re-embed --apply     # after an embedding model / dimension change
# Production: dry run only so far (v0.3.0, Day 17: 1 active document, already indexed; 0 file missing).
# Runbook with Read-Host secrets: docs/briefs/day17.md, "Release runbook v0.3.0", step 7

# Deploys (Day 22) — docs/runbooks/deploy.md
gh run list --workflow post-deploy.yml --limit 5          # staging smokes (Vercel's events show as skipped)
gh run list --workflow release.yml --limit 3              # releases: tag → deploy → verify → GitHub Release
gh workflow run post-deploy.yml -f target=api-staging     # smoke what staging runs now
gh workflow run post-deploy.yml -f target=api-production  # /health of production now
cd backend; python -m scripts.langfuse_check             # Langfuse keys of this shell / .env: "auth ok" or the failure class
python -m scripts.langfuse_check --last-trace            # + the newest trace's span tree: names, types, ms, usage, linked prompt, trace id (never input/output)
python -m scripts.sync_prompts                           # repo prompts vs `production` in this shell's Langfuse project; --apply pushes (Day 25, runbook "Prompts")
gh issue list --label deploy-check                        # open deploy problems
cd backend; python -m scripts.changelog version ../CHANGELOG.md   # the version release.yml would tag
# The smoke by hand against a local backend (web search off; a throwaway local account):
#   $env:SMOKE_EMAIL / $env:SMOKE_PASSWORD set, then: python -m scripts.smoke --base-url http://localhost:8001

# Render latency (Day 17) — from backend/; token of a demo account in RAG_LATENCY_TOKEN (never printed);
# spends production's Gemini free tier (16 chat turns), so run it once per release
python -m scripts.measure_latency --base-url https://rag-study-assistant-api.onrender.com

# Redis — must be running before the first chat request
docker compose up redis                   # or a local redis-server

# Frontend
cd frontend; npm install; npm start       # http://localhost:3000

# Docker-first dev (Day 4): docker-compose.yml + docker-compose.override.yml
#   backend http://localhost:8000 (backend/app/ bind-mounted, --reload), frontend http://localhost:3000
#   (CRA dev server), Redis on host port 6380. Data, uploads, logs live in named volumes.
Copy-Item .env.example .env               # first time only; fill in the REQUIRED values
.\scripts\dev.ps1 up                      # build + start; also: down, logs [service], test, shell [service]
docker compose up --build                 # the same, in the foreground

# After adding an Alembic revision: rebuild the compose backend. The image bakes alembic/versions (only
# backend/app/ is bind-mounted), so it crash-loops with "Can't locate revision" once local rag is migrated
docker compose build backend; docker compose up -d backend

# The stack as deployed (Render builds this backend image): base file only, no override
docker compose -f docker-compose.yml up --build

# Tests — offline: no API keys, no network, no Redis, no real bucket (backend/tests/conftest.py fakes
# Gemini, Tavily, Redis and S3, and pins STORAGE_BACKEND=local); from the repo root, pytest.ini limits
# collection to backend/tests/ and puts backend/ on the path. Needs TEST_DATABASE_URL (see above).
python -m pytest
.\scripts\dev.ps1 test                    # the same suite in the backend container (Linux, Python 3.11) on the compose rag_test
                                          # (after a requirements change: docker compose build backend first)

# Lint — the same ruff.toml rules CI and the edit hook enforce (bug-only today; Day 10 tightens them)
ruff check .

# CI (GitHub Actions, .github/workflows/ci.yml) — runs on every PR into and push to develop/master
gh pr checks <N>                          # the three required jobs: backend, frontend, docker
gh run list --branch develop --limit 5    # recent runs; gh run view <id> --log-failed for a red one

# Evals run by Claude (Day 28, owner decision): the owner stores the EVAL key once, in their own terminal,
# with .\scripts\eval-key-store.ps1 (hidden prompt, DPAPI-encrypted for their Windows user, refuses .env's
# production key). Then Claude runs any eval itself, from the repo root, with no key in its commands:
#   .\scripts\eval.ps1 retrieval --config rerank_20 --label x      (also generation, golden, gate,
#   .\scripts\eval.ps1 golden run --config baseline                 cache_threshold, confidence_fit)
# It sets GEMINI_API_KEY + EVAL_DATABASE_URL for that one process and removes them after. Local live checks
# too: .\scripts\local-backend.ps1 [-Port 8001] runs the venv backend on the same stored key with
# WEB_SEARCH_ENABLED=false (needs compose postgres + redis); run it in the background, stop it after the
# check. Both share scripts\_eval_key.ps1. The guard hook blocks only commands that name the key file, not
# the store script (the owner runs that one); never read or decrypt the key otherwise.
# Retrieval eval (E4, Day 11) — from backend/. Set $env:GEMINI_API_KEY to the EVAL project's key first
# (a real env var overrides .env); the key guard refuses production's. No Redis. Since Day 15 it needs
# its own database: EVAL_DATABASE_URL (name must end in _eval; migrated to head and its eval user
# re-created every run). Corpus vectors come from the embedding cache (0 API calls since Day 11).
$env:GEMINI_API_KEY = "<eval project key>"
$env:EVAL_DATABASE_URL = "postgresql+psycopg://rag_app:<RAG_APP_PASSWORD>@localhost:5433/rag_eval"
cd backend; python -m eval.retrieval --config baseline            # also vector_only, keyword_only
python -m eval.retrieval --config baseline --label after-x        # results/{date}-{config}-{label}.{json,md}
python -m eval.retrieval --config web --limit 10                  # Tavily on; embeds every web chunk — run last
python -m eval.retrieval.corpus                                   # rewrite corpus/manifest.json after changing corpus files
python -m eval.retrieval.generate_questions --plan                # quotas + request bound; drop --plan to generate (resumable)
# Free tier on the eval project (AI Studio, 2026-11-09): gemini-embedding-001 100 RPM / 30K TPM / 1K RPD;
# gemini-3.5-flash-lite 15 RPM / 500 RPD. A first run embeds the corpus (~392 calls); later runs hit eval/.cache/

# Generation eval (E1/E2, Day 12) — from backend/, same eval key. Answers + verdicts are cached in
# eval/.cache/generation.sqlite, so a re-run is free and a daily-quota stop resumes where it stopped.
python -m eval.generation --model gemini-3.5-flash-lite --label after-x   # results/{date}-generation-{model}-{label}.{json,md}
python -m eval.generation --ids g-001,h-01,n-01 --label smoke              # a few questions; --limit N also works
python -m eval.generation --probe gemini-2.5-flash-lite                    # one call: is this model served to the key?
# A results file that already exists is refused (the 2026-11-10 baseline holds a hand-written owner
# review); use --label, or --force to overwrite. ~3 requests a question (answer + 2 judge calls).
python -m eval.generation.calibrate score --faith-version faith-v2         # judge vs the 20 reference labels, 2 passes
python -m eval.generation.calibrate compare <older>.json <newer>.json      # prompt version vs prompt version

# Retrieval gate (Day 27) — from backend/, EVAL_DATABASE_URL set; the check CI runs on every PR
python -m eval.gate                       # Recall@5 / MRR@5 vs baseline.json (no key, no network)
python -m eval.gate baseline              # rewrite the baseline (no key); refused unless three known breaks fail
python -m eval.gate record                # re-record vectors.npz after a chunking / embedding change (eval key)

# Semantic cache: precision / recall per similarity threshold on the labelled pairs (Day 27; eval key, no Redis)
python -m eval.cache_threshold --label x  # results/{date}-cache-threshold-x.md
```

---

## Environment Variables

Every backend variable is a field of one pydantic-settings class, `Settings` in
`backend/app/core/config.py` (Day 7), built once at import as `settings`. Precedence: real
environment variables → the repo-root `.env` (an absolute path, so the CWD doesn't matter; skipped
when absent, as in Docker and CI) → field defaults. A missing required variable stops startup
with one `ValidationError` that lists all of them.

| Variable | Required | Used by / default |
|---|---|---|
| `GEMINI_API_KEY` | yes — startup fails without it | LLM, embeddings, topic classifier, concept extractor |
| `TAVILY_API_KEY` | for web search | `retrieval/web/search_client.py`; if missing, web chunks are silently skipped |
| `WEB_SEARCH_ENABLED` | no | default `true`; passed into `RetrievalService`'s switch (`services/container.py`); `false` = no web client call anywhere (chat, web-only concept maps). **Set `$env:WEB_SEARCH_ENABLED = "false"` for every local check** (Day 17): `$env:TAVILY_API_KEY = ""` *deletes* the variable in Windows PowerShell, so `.env`'s real key is used — a "web off" run made 21 live Tavily searches |
| `RERANK_ENABLED` | no | Day 28, R1: default `false` = the Gemini reranker isn't built and its prompt isn't fetched; each search serves the first 5 of its 20 candidates in fusion order. Leave it unset everywhere: `docs/briefs/day28.md` lists what must happen before it is turned on (the strict total deadline, built on Day 29; a re-measure, only for a paid tier, a faster model or another provider; the owner's decision) |
| `JWT_SECRET_KEY` | yes | JWT signing (`core/security.py`) and `SessionMiddleware` |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | yes — settings validation fails without them | `services/oauth_service.py` |
| `JWT_ALGORITHM`, `JWT_EXPIRATION_MINUTES` | no | `HS256`, `10080` (7 days) |
| `REDIS_URL` | no | Query cache (`services/caches/query_cache.py`) and web cache (`services/caches/web_cache.py`); default `redis://localhost:6379/0`. Locally `.env` sets `redis://localhost:6380/0` (compose maps Redis to host port 6380); in Docker compose sets `redis://redis:6379/0` |
| `SEMANTIC_CACHE_REDIS_URL` | no | Semantic cache (`services/caches/semantic_cache.py`). Unset → `REDIS_URL` → `redis://localhost:6379/1`. Docker: `redis://redis:6379/1`. Render sets only `REDIS_URL`, so there the semantic cache still shares DB 0 |
| `BASE_URL`, `FRONTEND_URL` | no | OAuth redirects; `http://localhost:8000`, `http://localhost:3000` |
| `ALLOWED_ORIGINS` | no | Comma-separated CORS allowlist (entries trimmed). Default: `http://localhost:3000,http://localhost:8000,https://rag-study-assistant-chi.vercel.app`. On Render: only `https://rag-study-assistant-chi.vercel.app` (production); staging: the `develop` preview alias (`render.yaml`) |
| `ALLOWED_ORIGIN_REGEX` | no | Day 21, **staging only**: an extra CORS pattern for this project's Vercel previews (`^https://rag-study-assistant-[a-z0-9-]+-arhaanali04s-projects\.vercel\.app$`, in `render.yaml`). Empty by default = exact `ALLOWED_ORIGINS` only; must stay unset on production. Startup refuses a pattern without `^…$`, an invalid one, or one matching `https://example.com` (`test_config.py`, `test_cors.py`). Residual: a Vercel project someone names `rag-study-assistant-x-arhaanali04s-projects` would match — harmless today because auth is a Bearer token from `localStorage`, not a cookie |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | no (both or neither) | Day 23, O1: the environment's Langfuse project keys (`rag-dev` in `.env`, `rag-staging` / `rag-prod` on Render; staging's are `sync: false` in `render.yaml`). Empty = tracing off (`NoopTracer`). One without the other refuses startup. The secret is a `SecretStr`; keys go in through `Read-Host -AsSecureString` or Render's form, never pasted. conftest pins both empty |
| `LANGFUSE_HOST` | no | default `https://cloud.langfuse.com` (EU, Decision 4A). Must be `https://` (plain `http://` only for localhost) |
| `LANGFUSE_ENVIRONMENT` | no | default `development`; staging `staging` (`render.yaml`), production `production` (at v0.5.0). Langfuse's rule: 1–40 of `a-z 0-9 - _`, not starting with `langfuse` |
| `LANGFUSE_CAPTURE_CONTENT` | no | default **`false`**: traces keep ids, scores, counts and timings, and the question / passages / prompt / answer / file names become their lengths. `true` in `.env` (dev) and on staging; production `false` until the owner decides at v0.5.0 (`docs/runbooks/deploy.md`, Tracing) |
| `LANGFUSE_PROMPT_LABEL`, `LANGFUSE_PROMPT_CACHE_TTL` | no | Day 25: the label the prompt registry reads (default `production`, set on no deployed service; a dev shell sets e.g. `experiment` to try a UI-edited version) and how old a fetched prompt may get before a background refresh (default 60 s, 5–3600). Without Langfuse keys the app serves the repo copies |
| `LOG_FORMAT` | no | Day 25: `text` (default, venv) or `json` (one object per line with `request_id` + `trace_id`); the Docker image sets `json`, so Render and compose log JSON |
| `DATABASE_URL` | **yes** (no default since Day 15) | `SecretStr`. Postgres only: it must use `postgresql+psycopg://` — `postgresql://` is refused with the corrected prefix; Supabase via the **session pooler** (`<role>.<project-ref>@aws-0-<region>.pooler.supabase.com:5432/postgres`). Read by `db/session.py` and `alembic/env.py`. **Render** (from v0.2.2): `rag_app`'s session-pooler URL. **Venv**: `.env`, `rag_app@localhost:5433/rag`. **Docker**: compose sets `postgresql+psycopg://rag_app@postgres:5432/rag` with **no password in the URL** — libpq reads `PGPASSWORD` (compose sets it from `RAG_APP_PASSWORD`), so no credential-shaped string is tracked (GitGuardian flagged the `user:${VAR}@host` form, Day 14) |
| `DATABASE_SCHEMA` | **yes** (since Day 15) | the schema the role's `search_path` resolves to (`rag`, `rag_staging`); Alembic and the app refuse a connection whose `current_schema()` differs, and `alembic_version` lives in it. `rag` on Render, in `.env` and in compose |
| `TEST_DATABASE_URL`, `TEST_DATABASE_SCHEMA` | for tests | not `Settings` fields: read by `backend/tests/conftest.py`; required since Day 15 (the suite runs only on Postgres). The database name must end in `_test` (it is wiped every run). CI: `rag_app@localhost:5432/rag_test`, schema `rag`; `dev.ps1 test`: `rag_app@postgres:5432/rag_test` (password from `PGPASSWORD`). Never put them in `.env` |
| `EVAL_DATABASE_URL` | for the retrieval / generation eval | not a `Settings` field: read by `backend/eval/retrieval/database.py` (Day 15). The database name must end in `_eval`; the eval migrates it and re-creates its eval user every run. Locally the compose Postgres's `rag_eval`. Set per shell |
| `STORAGE_BACKEND` | no | `local` (default: `backend/uploads/`, the Docker `uploads` volume) or `supabase` (Day 15). **Render** sets `supabase` since v0.3.0 (Day 17, with `STORAGE_BUCKET=rag-prod` and the four `SUPABASE_S3_*`). Never in `.env`: compose passes `.env` into the Docker backend, and tests pin `local` |
| `STORAGE_BUCKET`, `SUPABASE_S3_ENDPOINT`, `SUPABASE_S3_REGION`, `SUPABASE_S3_ACCESS_KEY_ID`, `SUPABASE_S3_SECRET_ACCESS_KEY` | with `STORAGE_BACKEND=supabase` | Supabase Storage over its S3 API (the secret is a `SecretStr`). Buckets `rag-prod` (Render) and `rag-staging` (`.env`, manual checks), both private. The S3 key reaches Storage only (not the database), but every bucket in the project — today only these two (the other app has none; revisit if it adds some) |
| `POSTGRES_PASSWORD`, `RAG_APP_PASSWORD` | for compose | not `Settings` fields: compose reads them for the local `postgres` service (superuser and `rag_app`); used once, when the `pgdata` volume is first initialised. No defaults — compose refuses to run without them |
| `RAG_STAGING_DATABASE_URL` | no | not a `Settings` field: the Supabase staging URL kept in `.env` for manual Alembic runs (copied into `DATABASE_URL` for one session) |
| `TESSERACT_PATH`, `PORT` | no | OCR binary path, set as pytesseract's `tesseract_cmd` by `ingestion/ocr/ocr.py`; unset → `tesseract` on `PATH`. Windows host `.env`: the `tesseract.exe` path; the Docker image sets `ENV TESSERACT_PATH=/usr/bin/tesseract` (so Render gets it without compose), and compose sets it again because `env_file: .env` would otherwise pass the Windows path in. uvicorn port in the Dockerfile (default 8000) |

`.env.example` lists every backend variable with placeholders; keep it in sync when adding one.
Tests set their own `DATABASE_URL` (from `TEST_DATABASE_URL`, in `conftest.py`) and `STORAGE_BACKEND=local`, so `.env`'s values never reach them.
`env_file: .env` passes **every** `.env` variable into the Docker backend, including ones the app never reads (`RAG_STAGING_DATABASE_URL`, `POSTGRES_PASSWORD`) — never print a resolved `docker compose config` or a container's environment, even filtered (Day 14 brief, Risks 11–12).
GitHub Actions secret: `SUPABASE_RAG_DB_URL` (`rag_app`, psql form) for `supabase-keepalive.yml`.

Frontend (`frontend/.env`, `frontend/.env.production`): `REACT_APP_API_URL` (default
`http://localhost:8000`), `REACT_APP_GOOGLE_CLIENT_ID`. CRA inlines these at **build** time; the
Docker nginx build takes `REACT_APP_API_URL` as a build arg (compose passes localhost) because
otherwise `.env.production` points it at Render.

**Node.js version — keep three places in sync:** Vercel's project setting *Node.js Version* is
**24.x** (production builds), CI uses Node 24 (`ci.yml`, `setup-node`), and `frontend/Dockerfile`
uses `node:24-alpine`. Changing one means changing all three. (The local machine runs Node 22.)

---

## Data & State

| What | Where | Survives restart? |
|---|---|---|
| Users, projects (Day 18), sessions, messages, documents, failed queries, concept maps | Postgres since Day 14: Supabase `rag` in production (from v0.2.2), the compose Postgres's `rag` locally (Docker backend and venv). Both started empty — nothing was copied. The old SQLite files are unused: `backend/data/app.db` (stamped Day 13), the Docker `data` volume, and the backups `backend/data/app.backup-2026-11-11.db`, `app.docker-backup-2026-11-11.db` | yes |
| Local Postgres | compose `postgres` service, named volume `pgdata`, host port 5433: database `rag` (the app's dev data, disposable), `rag_test` (the suite's, wiped every run) and `rag_eval` (the eval's, Day 15); schema `rag`, role `rag_app` in both; `scripts/postgres/init-rag-schema.sh` (re-runnable since Day 14) creates them | yes (volume) |
| Supabase | existing project (`ap-south-1`): schemas `rag` (production since v0.2.2; at `c9988b86e73e` since v0.4.0, 2026-12-05) and `rag_staging` (at `c9988b86e73e`, upgraded by the owner in the v0.4.0 runbook's step 0; earlier the owner applied `21f0595f83d5` and `1e74b84340ae` on 2026-11-20, `alembic check` clean. Until then it was at `500c410270f5` — Day 16's staging migration had never run, although the Day 16 / 17 briefs said it had); `vector` in `extensions` | yes |
| Uploaded files | `FileStorage` (Day 15) under the key `uploads/{user_id}/{uuid}{ext}` (older rows: flat `uploads/<name>`), held in `Document.file_path`; display name in `Document.file_name`. Local backend: relative to the CWD (`backend/`); Docker: named volume `uploads` at `/app/backend/uploads`. Supabase: private bucket `rag-prod` (Render, since v0.3.0) / `rag-staging` | yes (on Render since v0.3.0; before it, files on Render's disk were lost on every restart while the row survived — an identical re-upload re-links it) |
| Chunks: text, embedding (halfvec 3072), full-text `tsv`, metadata | Postgres `document_chunks` (Day 15; replaced in-memory FAISS + BM25) | yes |
| L1 retrieval cache (≤ 256 entries) | instance dict on the one shared `RetrievalService` (Day 9), key `(user_id, query, doc_version, include_web, scope.cache_key)` (Day 17; the scope since Day 18) | no |
| Logs | `backend/logs/app.log` (rotating, 5 MB × 3, `[request_id]` on every line since Day 7; Docker: named volume `logs` at `/app/backend/logs`) | yes |

Render (free plan, region Singapore) has **no persistent disk** — confirmed 2026-11-13 ("Disks
are not supported"). Its filesystem is wiped on every deploy, restart and idle spin-down, so
nothing durable may live there: the database is Supabase, and files are in Supabase Storage
(`STORAGE_BACKEND=supabase`, bucket `rag-prod`) since the v0.3.0 release (Day 17). Production's
`rag` was dumped before that release (`backend/data/backups/`, gitignored; restore with
`pg_restore --clean --schema=rag`).

### Redis key schema

```
query_cache:{sha256(user_id::doc_version::query)}  DB 0            TTL 3600s  /search results                query_cache.py
websearch:{query}                                  DB 0            TTL 3600s  Tavily chunks, no embeddings   web_cache.py
semantic_cache:{user_id}                           SEMANTIC_CACHE  no TTL     one JSON list of ≤ 64 entries
                                                   _REDIS_URL's DB            per user; entries also carry
                                                   (Docker: 1;                user_id, doc_version, mode,    semantic_cache.py
                                                                              scope (Day 18: all / unassigned
                                                                              / p:<id>[:i<instructions hash>])
                                                   Render: 0)                 and question (Day 27: normalized
                                                                              text, compared exactly; no
                                                                              embedding). First questions only
```

**Staging shares production's Render Key Value (Day 21, Decision 3A: one free Key Value per workspace).**
Production uses DB 0 for all three keys; staging uses **DB 2** (`REDIS_URL`) and **DB 3**
(`SEMANTIC_CACHE_REDIS_URL`). `rag_staging`'s user ids overlap production's, so the DB index is what keeps
a staging user from reading a production user's `semantic_cache:{id}` (G9). On that Key Value **only
`FLUSHDB` on DB 2 or 3 is ever allowed — never `FLUSHALL`**, which would wipe production's caches too.
Memory (25 MB) and connections (50) are shared, so a staging burst can evict production cache entries.

**Legacy key (pre–Day 1):** `semantic_cache_entries` held every user's entries in one list.
The code no longer reads it, but it still holds leaked data. Delete it on **both DB 0 and DB 1**,
because which DB it landed in depended on whether `REDIS_URL` was set:
- Locally: `docker exec rag-redis redis-cli -n 0 DEL semantic_cache_entries` and the same with `-n 1`.
- On Render's Redis: the same `DEL` on DB 0 and DB 1 (Day 3 release checklist).

**Whenever user ids restart** (switching the app to a new or emptied database, as at the v0.2.2
cutover to Postgres): flush the cache DBs first. Keys embed the user id, and `semantic_cache:{id}` has
no TTL, so a new user who receives an old id could be served another person's cached answers. The
exact Render steps are in the Day 14 brief's release runbook (step 2).

When adding a key: list it here with its TTL and how it is scoped to the user.

---

## API Endpoints

No version prefix; concept-map routes live under `/api/concepts`.

```
Auth       POST /register · POST /login · POST /change-password · GET /me
           GET /auth/google/login · GET /auth/google/callback · POST /auth/logout
User       GET /user/profile · PUT /user/profile · GET /user/stats · DELETE /user/delete
Projects   POST /projects · GET /projects · GET /projects/{project_id} (files, chats, counts)
           PATCH /projects/{project_id} (name, description, instructions, archived)
           DELETE /projects/{project_id}?documents=delete|unassign                       (Day 18)
Documents  POST /upload (form: file, project_id?) · GET /documents (+ project_id, project_name)
           PATCH /documents/{doc_id} (move: {project_id | null}) · DELETE /documents/{doc_id}
           POST /search (scope: all documents)
Chat       GET /chat/stream (SSE, ?token=, ?project_id= for a new chat) · POST /messages/{message_id}/feedback
           GET /analytics/failed-queries
Sessions   GET /sessions (+ project_id, project_name) · GET /sessions/{session_id}/messages
           DELETE /sessions/{session_id} · PATCH /sessions/{session_id}/rename
           PATCH /sessions/{session_id}/project (move: {project_id | null})
Quiz       POST /quiz (project_id?; + project_name, sources)                            (Day 20)
Concepts   POST /api/concepts/generate (project_id?) · GET /api/concepts/maps (?project_id=; + project_id,
           project_name) · GET /api/concepts/maps/{map_id} (+ project_id, project_name)
           DELETE /api/concepts/maps/{map_id} · GET /api/concepts/statistics
Health     GET /health
```

---

## Design Choices (as implemented — understand before proposing alternatives)

**Hybrid vector + keyword.** Embeddings capture meaning but miss exact tokens (acronyms, formula
names, identifiers); keyword search catches those. Since Day 15 both halves run in Postgres —
pgvector cosine search and full-text `ts_rank_cd` (OR semantics, English stemming; unlike BM25 it
has no IDF: on E4 keyword-only found more pages, Hit@5 47 → 49/55, but ranked them lower, MRR@5
0.602 → 0.559; hybrid held, 50/55 and 0.801 → 0.806). Current fusion is min-max normalization with
fixed 0.8 / 0.2 weights (Day 29, R4; 0.6 / 0.4 before). Reciprocal Rank Fusion was measured and lost to both.

**Confidence-based grounding levels.** When retrieval looks strong, the model is held to the
context ("strict"); when it doesn't, the model may fall back to general knowledge instead of
refusing. The confidence score driving this is a heuristic that has never been validated
against retrieval quality (E4).

**`doc_version` in cache keys.** Invalidation by versioning: uploading or deleting a document
bumps a per-user counter, so stale cache entries simply stop matching — nothing has to be
found and deleted.

**Parent-page expansion.** Small chunks match precisely; candidates sharing a page with a top
hit are then grouped into one larger "parent" block so the model gets surrounding context
(small-to-big retrieval).

**Native multi-turn `contents`.** Prior turns are sent as real user/model turns
and retrieved context is attached only to the current turn, so old context isn't re-sent
every turn and the model can resolve references across turns.

**Web-domain allowlist.** Limits web augmentation to academic and reference sources — but
several allowlisted sites host user-editable content, so it is not a trust boundary (G5).

**Circuit breaker in `LLMClient`.** After 3 consecutive failures, calls are refused for 60 s
so a Gemini outage fails fast instead of stacking retries. State is per process.

---

## Open Decisions (ask the owner before acting)

- **Migrations — decided 2026-11-11 (Day 13, T2):** Alembic is the only path. Migrations run as their own step (`alembic upgrade head` before uvicorn), never from the app; the app only checks it is at head. Driver psycopg 3; repositories are plain functions and the caller commits.
- **Database hosting — decided 2026-11-11 (Day 13):** the owner's existing Supabase project, isolated by schema (`rag` / `rag_staging`, one login role each, `search_path` set on the role as `<schema>, extensions`, not exposed to the Data API). `USAGE` on `public` stays inherited from `PUBLIC` (no project-wide revoke: another app shares the project). Through MCP, Claude reads catalog metadata only, never rows outside `rag` / `rag_staging`; schema and role changes go through reviewed SQL the owner runs.
- **Chat endpoints — decided 2026-11-08 (Day 9):** `POST /chat` deleted; one `ChatPipeline` behind `/chat/stream`. A JSON endpoint, if one is ever needed, must call the same pipeline.
- **Index persistence — decided 2026-11-04, built Day 15:** pgvector (halfvec(3072), HNSW) + Postgres full-text in `document_chunks`, uploaded files in Supabase Storage over its S3 API with S3 access keys (Storage only, not the database — Day 15 Decision 5B), local disk in dev and tests. Render's filesystem is ephemeral, so nothing durable stays on it. In production since v0.3.0 (Day 17).
- **Dependencies — decided 2026-11-08 (Day 10):** unused packages removed; those tied to planned items kept (`tiktoken` → C1, `instructor` → S1, `langsmith` → O1, `langgraph` → A1); `src/requirements.txt` deleted. Day 23: O1 went to Langfuse (`langfuse==5.3.0`, owner-approved), so `langsmith` was removed from `requirements.in`; it remains in the lock only via `langgraph` → `langchain-core`. `ragas` (and the langchain packages it pulls in) waits for the Day 12 RAGAS-vs-judge decision.
- **Dead code — done Day 10.** Still open: the Tesseract installer is untracked but still in git history; purging it needs a history rewrite and force-push (decided on Day 60).

---

## Claude Code Setup

- **Skills** (`.claude/skills/`, user-invoked only): `/run-day <N>` reads Day N of `docs/timeline.md`, writes a brief to `docs/briefs/dayNN.md`, stops for approval, then implements checkpoint by checkpoint — the default way to start a day; `/run-item <ID>` does the same for a single tracker item outside the timeline; `/pre-commit` runs checks and reports, with no git writes; `/ship commit "day NN - …"` / `/ship merge` is the only skill that writes to git — commit + push + draft PR + watch CI, or merge a green PR into `develop` with a merge commit — with a safety scan (no `.env`, runtime data, `*.db` or secret-looking lines staged) and an explicit "yes" before every commit and merge. The release PR (`develop` → `master`) stays manual; tagging, the production deploy and the GitHub Release are `release.yml`'s (Day 22).
- **Hooks** (`.claude/settings.json` → `.claude/hooks/*.py`): destructive-command guard (Bash and PowerShell; since Day 13 `alembic downgrade` is allowed only against a temp SQLite file or a local Postgres — the real `app.db`, the default, Supabase and any unreadable `DATABASE_URL` stay blocked), session-start context (git state and In Progress items), ruff check on edited `.py` files (rules from `ruff.toml`, the same set CI enforces), and reminders after editing this repo's trap files.
- **Workflow, anchor and resume prompts:** `docs/claude-cheatsheet.md`.
- **Planned external skills (owner decision 2026-12-24, Anthropic's official `anthropics/skills`; not installed yet).** When the day comes, the brief names the skill, and installing it is that day's first step after the owner's OK. Read its `SKILL.md` and bundled scripts before first use.
  - **`webapp-testing`** (Playwright drives the running local app: clicks, screenshots, console logs). Use it on **every day from Day 27 on whose brief has a browser live check**: the agent runs the check itself against the local stack and reports the screenshots, instead of handing the clicks to the owner. Playwright is a new dev tool, so the first such day asks the owner once before installing it, and it never goes into `requirements.in` or the image. Staging and production checks, and anything needing the owner's accounts or keys, stay owner steps.
  - **`frontend-design`** (distinctive, non-generic UI). Use it on **Days 56–59 (Phase 16, UI overhaul)**, and on any day from Day 44 on that builds a brand-new page (Progress, Practice, flashcards, Memory, the study guide). It guides the look only; the conventions above (UI ships with its backend, loading / empty / error states, tests) still apply.

## What Claude Must Do at the Start of Every Session

1. Read this file in full (it is loaded automatically).
2. Use the session-context hook output, or run `git status` and `git log --oneline -10` — there is often uncommitted work.
3. Read **Current Status** above, the relevant rows of `docs/improvement-tracker.md`, and the item's brief in `docs/briefs/` if one exists.
4. Read the actual source files before editing — never rely on line numbers from docs.
5. Then, and only then, start the task.

At the end of a session the user updates **Current Status** here and the Status / Notes columns in the tracker; Claude doesn't edit them unless asked.
