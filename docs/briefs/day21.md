# Day 21 — CI-gated deploys and preview environments
Date: 2026-12-05 · Phase 7 — Continuous delivery · Items: none (no tracker ID)
Branch: feature/day21-cd

## Scope

Owner's notes for today:
- **N1.** Release v0.4.0 is done. Record it in day20.md's Outcome and CLAUDE.md's Current Status in the first checkpoint.
- **N2.** Skip the staging Langfuse project, because Langfuse isn't set up yet.
- **N3.** Check Render's free-plan hours before planning a second service.

Deliverables:
1. **Record release v0.4.0 (N1).** On 2026-12-05:
   - `rag_staging` upgraded to `c9988b86e73e`;
   - production backed up (`rag-prod-v0.3.1.dump`, 9 tables);
   - release PR #31 merged; both migrations ran on Render;
   - production check 6/6; tag `v0.4.0` on `b3fe40e`;
   - CO6 latency re-measure skipped.
2. **Production deploys from `master` only after CI passes.** In the dashboard this is Settings → Auto-Deploy → "After CI Checks Pass". In a blueprint it is `autoDeployTrigger: checksPass`. Render documents this setting without a plan restriction, but the owner confirms it on the free service.
3. **Migrations on deploy.** Render's pre-deploy command is **paid-only** (web services on paid plans, private services, workers), so the free service can't use it.
   - The image's `CMD` (`alembic upgrade head && exec uvicorn …`, Day 13) stays. This is the timeline's own fallback ("if not available on the instance type, run it from a start script").
   - Decision 1 records it.
4. **CI maintenance** (noted Day 13):
   - `actions/checkout@v4` → v5, `setup-python@v5` → v6, `setup-node@v4` → v5. These are the lowest majors that run on Node 24.
   - Pin the runner image (Decision 2).
   - The Docker actions are checked for Node 20 warnings in the CI log and bumped only if they warn.
5. **`render.yaml` blueprint** for production and staging. No secret values in the file: every secret is `sync: false`, so it is entered in the dashboard.
6. **Staging service** deploying `develop`, on the `rag_staging` schema and the `rag-staging` bucket.
   - Conditions: the hours check (below), the Redis limit (Decision 3) and its own keys (Decision 4).
   - **The staging Langfuse project is dropped (N2).**
7. **Vercel:**
   - Production = `master` (already the case).
   - Preview deployments for `develop` and every PR (on by default for Git-connected projects; confirm).
   - `REACT_APP_API_URL` set per environment: Production → the Render production API, Preview → the staging API.
   - Preview origins need a CORS change on the backend (Decision 5).
8. **GitHub environments: deferred to Day 22.** Render and Vercel deploy through their own Git integrations, so no workflow needs a deploy-time secret today. The first such secret is Day 22's post-deploy smoke (test user, staging URL), so the environments are created there with something in them, not empty.
9. **Verify:**
   - a merge into `develop` updates staging;
   - a red CI run never deploys.

### Render free-plan hours (N3), checked before planning

Render's rules (docs.render.com/free, 2026):
- **One pool of 750 free instance hours per workspace per calendar month**, shared by every free web service. Unused hours don't carry over.
- **A service uses hours only while it runs.** A free service spins down after 15 minutes without inbound traffic and wakes on the next request (about 1 minute).
- **If the pool runs out, Render suspends *all* free web services until the 1st, production included.** Running out of bandwidth (without a payment method) also suspends all free services.
- **Build pipeline minutes** are a monthly allowance too, and staging adds a Docker build on every merge into `develop`.

The arithmetic:
- One service awake all month uses 720–744 h, the whole pool.
- Two services awake all month need about 1,490 h: production would be suspended around day 15.
- **Two services fit only because both sleep most of the time.**

Rules that follow:
- No uptime pinger on either service (the Supabase keep-alive pings the database, not Render).
- Staging sleeps between checks.
- The owner reads the workspace's current usage before creating staging (Checkpoint 4, step 0): Dashboard → Billing (or Workspace → Usage) → free instance hours used this month, and build minutes.
- **Go / no-go:** go if production's hours used so far, projected to the month's end, plus a generous 100 h for staging, stays under ~600 h. Otherwise the staging service waits, and the rest of today still ships: CI gating, the blueprint, CI maintenance, Vercel env split, CORS.

I can't see the dashboard, so this number has to come from the owner.

## Current behavior

- **Render (production).** One free Docker web service in Singapore.
  - It auto-deploys `master` on every push, CI or not: CLAUDE.md "Not present" says "Render and Vercel still auto-deploy `master` on push".
  - No `render.yaml`. Settings and env vars exist only in the dashboard.
- **Migrations.** `Dockerfile:79` CMD: `alembic -c /app/alembic.ini upgrade head && exec uvicorn …`. A failed migration means the new version never starts. The app refuses a database not at head (`app/db/migrations.py`, `assert_schema_at_head`).
- **CI.** `.github/workflows/ci.yml`:
  - `actions/checkout@v4` (lines 47, 126, 142), `setup-python@v5` (49), `setup-node@v4` (128), `docker/setup-buildx-action@v3`, `docker/build-push-action@v6`;
  - all three jobs run on `runs-on: ubuntu-latest` (26, 121, 140);
  - `supabase-keepalive.yml` uses `ubuntu-latest` too.
- **Required checks.** Branch protection on `master` and `develop` requires `backend`, `frontend`, `docker`. Job names stay as they are today.
- **Staging.**
  - The `rag_staging` schema (role `rag_staging_app`, at `c9988b86e73e`) and the `rag-staging` bucket exist.
  - No service runs against them. Staging migrations are owner-run by hand (Day 20 runbook step 0).
- **Redis.** Production uses Render's free Key Value. Render allows **one free Key Value instance per workspace** (25 MB, 50 connections, no persistence).
- **CORS.**
  - `main.py:71–77`: `CORSMiddleware(allow_origins=settings.allowed_origins, allow_credentials=True, …)`.
  - `config.py:24,61,133`: an exact comma-separated list, with no pattern support.
  - Vercel preview URLs are per-deployment / per-branch (`<project>-git-<branch>-<scope>.vercel.app`), so none of them can be listed in advance.
- **Frontend API URL.**
  - `frontend/src/config/api.js:2` reads `REACT_APP_API_URL`, inlined at build time.
  - `frontend/.env.production` (tracked) sets the Render production URL, and CRA loads it for every `npm run build`, so Vercel *previews* call production today. In CRA, real environment variables win over `.env*` files, so a Vercel env var per environment overrides it.
- **OAuth.** The callback redirects to the single `settings.FRONTEND_URL` (`api/routes/auth.py:165`). Google requires exact redirect URIs (`GOOGLE_REDIRECT_URI` on the backend).

## Why it matters

- **CI-gated deploy.** Example: a hotfix merged into `master` while the `backend` job is still running → Render builds and ships it anyway → if the tests then fail, production already runs the broken code. Branch protection stops a red *PR* from merging, but checks re-run on the merge commit, and Render doesn't wait for them.
- **Migrations.**
  - A pre-deploy step can't be used on free, and a per-container `CMD` migration is safe only with one instance. That holds today, since free services have one.
  - If the service ever scales to 2+ instances, two containers would race `alembic upgrade`. That is the trigger to move to a pre-deploy command (paid).
- **CI maintenance.**
  - Node 20 actions are already forced onto Node 24, and the runner will drop the override.
  - `ubuntu-latest` is moving to 26, where apt package names or versions (tesseract, poppler, postgresql-client) can change under us with no code change. The first sign would be a red required check on an unrelated PR.
- **Staging.** Today the first real Render + Supabase run of a revision is production's release; on Day 20 `rag_staging` was migrated by hand.
  - A staging service runs every `develop` merge's migration automatically, on the same image, provider and network path (Singapore → Mumbai).
  - Example: a migration that only fails on Supabase (an extension or role grant) is caught a release early.
- **Previews.**
  - A PR preview today talks to the **production** API: a reviewer's clicks create production rows and spend production's Gemini quota.
  - Pointed at staging, previews are safe.
  - Without a CORS change, every preview's requests fail the browser's CORS check.

## The concept

### Continuous delivery vs continuous deployment
- **Continuous integration** answers "does this commit build and pass the tests".
- **Continuous delivery** makes every green commit *deployable*.
- **Continuous deployment** actually deploys it, automatically.
- The key property is **gating**: a deploy is a function of a *verified* commit, not of a push. The platform (Render) must learn the CI result, either:
  - from the Git host's check runs ("after checks pass"), or
  - from the CI job triggering the deploy (a deploy hook / API key in a GitHub environment).
- The first keeps secrets out of CI. The second gives finer control (deploy only after extra jobs, Day 22's smoke).
- **Pitfall: "zero checks detected" counts as *not* passing on Render.** A commit with no CI runs never deploys, so CI must run on push to `master` / `develop` (it does: `on.push`).

### Environments and parity
- Dev → staging → production. Staging is useful to the degree it matches production: same image, same platform, same database engine, same migration path, *separate* data and credentials.
- The classic leak is a **shared stateful dependency.** Here it is Redis: one free Key Value per workspace. Staging user ids from `rag_staging` overlap production's (both sequences start at 1). On a shared Redis database, a staging user 7 would read production user 7's `semantic_cache:7`. That is G9 again, across environments.
- Isolation must hold at the data level (separate Redis logical DBs or key prefixes), not just by convention.

### Migrations on deploy: where, and how many times
- **Options:**
  - in the app at startup (rejected Day 13);
  - in the container entrypoint before the server (this repo);
  - in a dedicated pre-deploy / release phase (Heroku release phase, Render pre-deploy, a Kubernetes Job).
- The entrypoint form is correct for one instance. With N instances it runs N times concurrently. Alembic has no lock of its own (Postgres advisory locks are a common add-on).
- A release phase runs once, and its failure stops the rollout before any traffic shifts.
- Either way, **expand-only migrations** (Day 20) make the old version compatible with the new schema during the overlap. Day 22's runbook writes this down.

### Infrastructure as code with a blueprint
- `render.yaml` describes services, plans, branches, health checks and env-var *names*, so a lost dashboard setting can be recreated from git, and changes are reviewed in a PR.
- **Secrets stay out** (`sync: false` → the dashboard prompts for them once).
- **Pitfall: applying a blueprint to an existing service.** Render matches by name and shows a plan before applying. Review that diff: a wrong `plan`, `region` or `branch` would change production.

### Preview environments and CORS
- Per-PR frontends are cheap (static builds). Per-PR backends aren't (on free, one more service = more hours).
- The common compromise: **every preview frontend → one shared staging backend.**
- That backend must accept a *family* of origins, which an exact allowlist can't express.
- `allow_origin_regex` can, but the regex is a security boundary, because `*.vercel.app` subdomains are claimable by **anyone**. A loose `https://.*\.vercel\.app` with `allow_credentials=True` lets any Vercel user's page call staging with a victim's cookies.
- The pattern must be anchored (`^…$`) and include the owner's project and scope slug.

### Shared quota pools
- Free tiers are often **workspace-level pools** (Render hours, build minutes; Gemini RPD per Google project; Tavily credits per key). Adding an environment silently halves the headroom of production.
- The fix is either separate pools (a separate Gemini project for staging) or an explicit budget rule and a monthly check.

## Decisions

### 1. Migrations on deploy
- **A — Keep the image `CMD` (`alembic upgrade head && exec uvicorn`):**
  - Works on the free plan, already proven by three releases.
  - A failed migration stops the new container from starting.
  - Trade-off: it runs once per container start, safe only while there is one instance.
- **B — Render pre-deploy command:**
  - Runs migrations once, before traffic shifts, and lets the `CMD` start only uvicorn.
  - Not available on the free plan, so it would mean paying for the instance.
- **Recommendation: A.** Add a comment in the `Dockerfile` and `render.yaml` naming the trigger to switch (a paid plan or more than one instance).

### 2. CI runner image
- **A — Pin `ubuntu-24.04`** on all jobs (CI and the keep-alive):
  - Today's green image, so no surprise apt changes.
  - Trade-off: a deliberate bump later (written down in the file).
- **B — Stay on `ubuntu-latest` (moving to 26):**
  - Always current.
  - Trade-off: an image change can turn a required check red on an unrelated PR, and tesseract / poppler / postgresql-client versions move with it.
- **Recommendation: A.** Required checks gate every merge and, after today, every deploy, so they should change only when we change them.

### 3. Staging Redis (one free Key Value per workspace)
- **A — Share production's Key Value, separate logical DBs:**
  - Staging uses `REDIS_URL=…/2` and `SEMANTIC_CACHE_REDIS_URL=…/3` (production uses DB 0 for both). Overlapping user ids can't collide across DBs.
  - Trade-off: a shared 25 MB / 50-connection budget, so a staging burst could evict production cache entries (only caches, nothing durable).
- **B — A separate free Redis outside Render** (e.g. Upstash, no new Python dependency, `redis-py` speaks to it):
  - Full isolation.
  - Trade-off: one more account and provider, and cross-region latency from Singapore.
- **Recommendation: A.** It needs zero new providers, and the isolation that matters for privacy (G9) is the DB index.
  - Before it's chosen, the owner confirms that the Key Value's eviction policy and DB count allow `SELECT 2`.
  - If Render's Key Value rejects DB indexes > 0, fall back to B.
  - Production currently uses DB 0 for both caches (Render sets only `REDIS_URL`).

### 4. Staging's Gemini and Tavily keys
- **A — A new Google AI Studio project for staging** (its own key and free-tier pool); web search on, sharing production's Tavily key:
  - Staging can't eat production's or the eval's daily Gemini quota.
  - Trade-off: Tavily credits are shared, though staging's use is a handful of searches.
- **B — Reuse the eval project's key:**
  - No new project.
  - Trade-off: a staging check and an eval run compete for 500 RPD / 1K embedding RPD, and the eval's `key_guard` model (eval ≠ production) gets muddier.
- **Recommendation: A.** One more free project is cheap, and every environment gets its own quota pool (concept: shared quota pools).
- *Changed before the checkpoint 3 commit (owner):* staging runs with **web search off** (`WEB_SEARCH_ENABLED=false` inline, no `TAVILY_API_KEY`), so it never spends production's Tavily quota. Staging answers therefore come from documents (and model knowledge) only. A web-path regression shows up in production, not staging, until staging gets its own Tavily key.

### 5. CORS for preview deployments
- **A — `ALLOWED_ORIGIN_REGEX` setting → `allow_origin_regex`:**
  - Empty by default (production unchanged). Staging sets an anchored pattern limited to this project's preview hosts, e.g. `^https://rag-study-assistant-[a-z0-9-]+-<scope>\.vercel\.app$`.
  - Every PR preview works.
  - Trade-off: a regex is a security boundary and needs tests (including a hostile `evil-rag-study-assistant…` / `…vercel.app.evil.com` case).
- **B — Exact origins only:**
  - Staging lists the stable `develop` branch alias (`rag-study-assistant-git-develop-<scope>.vercel.app`).
  - No code change.
  - Trade-off: PR previews other than `develop`'s can't reach any API, so only `develop`'s preview is usable.
- **Recommendation: A.** The timeline asks for previews for every PR, and the change is one setting, one middleware argument and a few tests.

Neither option fixes Google login on previews: it always returns to staging's one `FRONTEND_URL`, the `develop` alias. Email/password login works on every preview. This is noted, not fixed.

## Approval (2026-12-05)

Decisions approved as recommended: 1A, 2A, 3A, 4A, 5A.
- Render production service: `rag-study-assistant-api`.
- Vercel scope: `arhaanali04s-projects`.

The owner's additions, and how each is applied:
- **O1. Staging Redis: only `FLUSHDB` on DB 2 or 3, ever.** `FLUSHALL` is forbidden on that Key Value, because it would also wipe production's DB 0 (both caches). The runbook says so wherever Redis is touched.
- **O2. Preview CORS is for the staging backend only.**
  - Production's `ALLOWED_ORIGINS` stays exactly `https://rag-study-assistant-chi.vercel.app`, and its `ALLOWED_ORIGIN_REGEX` stays unset.
  - Vercel Preview's `REACT_APP_API_URL` = the staging backend, never production.
- **O3. `render.yaml` must never change production. It can't be guaranteed, so production is out of the blueprint.** What Render's docs say:
  - On an existing service, `sync: false` keys are ignored, and stored values the file omits are kept.
  - Inline values in the file *do* overwrite stored ones.
  - The docs don't clearly describe how a first blueprint sync adopts an existing service by name. Fields such as `plan`, `region`, `dockerfilePath` and inline env values would be applied to it, and a mismatch could change production or create a duplicate.

  So `render.yaml` declares **only** `rag-study-assistant-api-staging`. Production stays dashboard-managed: its one change today, Auto-Deploy → "After CI Checks Pass", is made by hand on its Settings page. The runbook records production's settings as text, not as a synced blueprint.
- **O4. Staging gets its own `JWT_SECRET_KEY`** (generated fresh, never production's), so a production token is invalid on staging and vice versa.
  - **Google login: staging uses email/password login only.**
  - Google sign-in on staging would need staging's callback URI added to the production OAuth client in Google Cloud. That is a change to a production credential, which we don't make for a solo staging check.
  - Staging still needs `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` / `GOOGLE_REDIRECT_URI` to *start* (they are required `Settings` fields).
  - *Changed before the checkpoint 3 commit (owner):* all three are the placeholder `staging-not-used`, inline in `render.yaml`, not production's real values.
  - Clicking "Sign in with Google" on staging then fails at Google, because no OAuth client by that id exists. That is expected and documented.
  - To enable it later: add the staging callback URI to the OAuth client.
- **O5. No Render MCP.** Every checkpoint-4 check that needs Render's deploy status or logs names the dashboard page, what to look at, and the exact lines to paste back, with no URLs or secret values.

## Plan

No new dependencies.

### Checkpoint 1: record release v0.4.0 (N1) (2 files)
- `docs/briefs/day20.md`:
  - replace "Release v0.4.0 is not done" with a **Release v0.4.0 (2026-12-05)** subsection: steps 0–7 with the results given, CO6 skipped;
  - update the "Deferred" bullet to match.
- `CLAUDE.md`:
  - Current Status (Last commit / Pushed / Day 20 / Next);
  - the lines the release made stale, with no other edits:
    - Feature Status "Projects (…; not in production until v0.4.0)";
    - Data & State "Supabase … `rag` at `21f0595f83d5`" and "`rag_staging` one behind".

### Checkpoint 2: CI maintenance + CORS pattern (≈ 7 file operations)
- `.github/workflows/ci.yml`: checkout v5, setup-python v6, setup-node v5, `runs-on: ubuntu-24.04` ×3 (with a comment on when to bump).
- `.github/workflows/supabase-keepalive.yml`: `runs-on: ubuntu-24.04`.
- `backend/app/core/config.py`: `ALLOWED_ORIGIN_REGEX: str = ""`, plus an `allowed_origin_regex` property (`None` when empty). It is validated at startup: compiled, and it must start with `^` and end with `$`, or `Settings` refuses it.
- `backend/app/main.py`: `allow_origin_regex=settings.allowed_origin_regex`.
- `backend/tests/test_config.py` (+ a CORS preflight test through the app factory):
  - empty → only the exact list;
  - a matching preview origin is allowed;
  - `https://evil.vercel.app`, `https://rag-study-assistant-x-<scope>.vercel.app.evil.com` and an unanchored pattern are refused.
- `.env.example`: the new variable, commented, with the staging example.

### Checkpoint 3: blueprint + docs (≈ 4)
- `render.yaml` (new), **staging only** (O3): `rag-study-assistant-api-staging`.
  - Settings: `runtime: docker`, `plan: free`, `region: singapore`, `branch: develop`, `autoDeployTrigger: checksPass`, `healthCheckPath: /health`.
  - Env vars: every secret `sync: false`. Non-secret values inline (`DATABASE_SCHEMA=rag_staging`, `STORAGE_BACKEND=supabase`, `STORAGE_BUCKET=rag-staging`, `WEB_SEARCH_ENABLED=false`, the three Google placeholders).
  - A header comment says production (`rag-study-assistant-api`) is deliberately not in this file, and why.
- `Dockerfile`: comment on the `CMD` (Decision 1's switch trigger). No behaviour change.
- `CLAUDE.md`:
  - Tech Stack "Deploy" and "CI" rows;
  - Environment Variables (`ALLOWED_ORIGIN_REGEX`, staging values);
  - Redis key schema (staging DBs 2/3);
  - "Not present": remove "CD — deploys gated on CI, staging", keep post-deploy checks for Day 22.
- `docs/briefs/day21.md`: the setup runbook (below), filled in with the real names.

### Checkpoint 4: owner-run setup (dashboards), me checking from here
The full steps, with the lines to paste back, are in "Setup runbook (owner-run)" below (written in checkpoint 3).

**Sequencing change found while writing it.** A Blueprint is created from a branch that already holds `render.yaml`, so PR #32 must be merged into `develop` *before* the Blueprint exists. That merge therefore can't be the "merging into develop updates staging" test.
- The test is the merge of a second, small PR: `feature/day21-cd-closeout`, branched from `develop` after the red-CI check (runbook step 7), carrying checkpoint 5's close-out.
- This is the one deviation from "one branch per day". The day's code lands in PR #32; the close-out PR doubles as the deploy test.
- The old step 4 (Google redirect URI) is dropped by O4.

### Checkpoint 5: close-out
- Outcome in this brief, the post 9 line, learning-notes check.

## UI integration

- **`ALLOWED_ORIGIN_REGEX` / CORS:** backend-only, no new control. Its effect is that preview frontends can reach the staging API, checked in step 8.
- **`render.yaml`, CI changes, Render / Vercel settings:** deployment infrastructure, no user-visible change.
- **Vercel `REACT_APP_API_URL` per environment:** a build-time value in `frontend/src/config/api.js`. No component changes. Production users see no difference; previews talk to staging.
- No new endpoints, response fields, statuses or flags today.

## Verification

- **Checkpoint 2:**
  - `python -m pytest backend/tests/test_config.py` and the full suite on `rag_test` (456 + new tests), with ruff clean;
  - CI on this branch's draft PR: all three jobs green on `ubuntu-24.04` with the new action majors, and no "Node 20" deprecation annotations in the run summary.
- **Checkpoint 3:**
  - `render.yaml` parses as YAML (`python -c "import yaml…"` if PyYAML is in the venv, else a careful read);
  - Render validates it when the blueprint is created (step 2 shows the plan).
- **Checkpoint 4 (timeline Verify):**
  - **"Merging into develop updates staging":** step 6, Render's deploy event timestamp after the last required check's completion time (`gh run view`), deployed commit = the merge commit.
  - **"A red CI run never deploys":** step 7, no deploy event for the red SHA.
  - **Production gating:** confirmed by setting plus the next release (Day 22). No `master` push today.
  - **Isolation:**
    - a staging account's id has no `semantic_cache:<id>` in Redis DB 0/1 after a staging chat;
    - its keys appear in DB 3 (owner runs `redis-cli` against the Key Value, counts only);
    - the `rag` schema gains no rows from staging (count `users` before / after, MCP catalog-level count only on `rag_staging`).

## Setup runbook (owner-run)

Rules for the whole runbook:
- Paste back **only** the lines each step names. Never URLs with credentials, keys, passwords or `.env` values.
- Public hostnames (`*.onrender.com`, `*.vercel.app`) are fine.
- No Render MCP (O5): every Render check below names the dashboard page and the exact lines to paste.

### Production settings (recorded, not synced)
`rag-study-assistant-api` stays dashboard-managed (O3). What is known of it:
- Docker web service, free plan, region Singapore, branch `master`, built from the repo root's `Dockerfile`.
- Its `CMD` migrates, then starts uvicorn.
- Env vars (names only): `GEMINI_API_KEY`, `TAVILY_API_KEY`, `JWT_SECRET_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `BASE_URL`, `FRONTEND_URL`, `ALLOWED_ORIGINS` (= `https://rag-study-assistant-chi.vercel.app` only), `REDIS_URL` (DB 0), `DATABASE_URL` (`rag_app`, session pooler), `DATABASE_SCHEMA=rag`, `STORAGE_BACKEND=supabase`, `STORAGE_BUCKET=rag-prod`, the four `SUPABASE_S3_*`.
- **No `ALLOWED_ORIGIN_REGEX`, ever (O2).**

Step 1 adds "Auto-Deploy: After CI Checks Pass" and confirms the rest.

**Confirmed by the owner in step 1 (2026-12-06):**
- Auto-Deploy = After CI Checks Pass, Branch = `master`;
- Region = Singapore (Southeast Asia), Instance Type = Free;
- Health Check Path = `/health`;
- Docker Command empty (the image `CMD` runs), Pre-Deploy Command empty;
- Render PR Previews = **Off** (kept off: Vercel previews use staging instead).
- Production's Key Value is `rag-study-redis`, Singapore, Valkey 8. Staging can use its *internal* URL because both are in Singapore.

### Step 0: Render free-plan usage (go / no-go for staging)
1. Render Dashboard → your workspace → **Billing**. The page may be titled "Usage" or "Monthly included usage".
2. Paste back three lines, numbers only:
   - `Free instance hours: <used> / 750` (and today's date);
   - `Build pipeline minutes: <used> / <included>`;
   - `Outbound bandwidth: <used> / <included>`.
3. **Go** if `<used> × (31 / day of month) + 100` < 600 hours.
4. **No-go:** stop after step 1. Staging waits, and the rest of the day still counts.

**Result (owner, 2026-12-06):**

| Meter | Value |
|---|---|
| Free Instance Hours (meter) | **0 / 750** |
| Itemised usage | **126.67 h** for `rag-study-assistant-api` **and** 126.67 h for the Key Value. That is every hour since Dec 1, 00:00 |
| Build pipeline minutes | 2 / 500 |
| Outbound bandwidth | 0 MB / 5 GB |
| Services | 2 / 25 |

**Decision: GO (owner), with a check.**
- Re-read the Free Instance Hours meter around **Dec 10** and again mid-month.
- If it is **above ~300 h by Dec 15**, suspend staging.
- See Risks, "Hours: the two readings disagree".

### Step 1: production deploys only after CI (by hand)
1. Dashboard → `rag-study-assistant-api` → **Settings** → "Build & Deploy" → **Auto-Deploy** → choose **After CI Checks Pass** → Save.
2. Change nothing else on that page.
3. Paste back:
   - the Auto-Deploy line as shown after saving;
   - `Branch: <value>`, `Region: <value>`, `Instance type: <value>`, `Health Check Path: <value or empty>`.

### Step 2: merge PR #32, then create the Blueprint
1. In this repo: `/ship merge` (PR #32 → `develop`; CI must be green).
2. Dashboard → **New** → **Blueprint** → connect `ArhaanAli04/rag-study-assistant`, branch **`develop`**, Blueprint name `rag-study-assistant-staging`.
3. **Read the plan screen before applying.** It must list **exactly one** resource, a *new* web service `rag-study-assistant-api-staging`.
   - Anything else listed (above all `rag-study-assistant-api`, or a Key Value or database) means **cancel and stop**.
   - Paste back: the resource lines of the plan screen.
4. The screen then asks for each `sync: false` value. **These 9 are every value you type in**; everything else is in `render.yaml` or generated. No value is shown here or ever pasted back.

| # | Key | Where you get it |
|---|---|---|
| 1 | `BASE_URL` | Not a secret: type `https://rag-study-assistant-api-staging.onrender.com`, the expected hostname, checked in item 7 below |
| 2 | `DATABASE_URL` | Root `.env`, the line **`RAG_STAGING_DATABASE_URL=`** (`rag_staging_app`, session pooler). Copy the part after `=`; it must start `postgresql+psycopg://`. **Not** `.env`'s `DATABASE_URL=`, which is the local compose database |
| 3 | `REDIS_URL` | Render Dashboard → **production's Key Value** (the Redis that `rag-study-assistant-api` uses) → **Info** → **Internal Key Value URL**. Set its DB index to **`/2`**: replace a trailing `/0` (or any `/N`), or append `/2`. **Not** `.env`'s `REDIS_URL=`, which is local Redis |
| 4 | `SEMANTIC_CACHE_REDIS_URL` | The same Internal Key Value URL as #3, with **`/3`** |
| 5 | `GEMINI_API_KEY` | **Google AI Studio** (aistudio.google.com) → **Get API key** → **Create API key** → "Create API key in new project". Name the project e.g. `rag-staging` (Decision 4A). **Not** `.env`'s `GEMINI_API_KEY=` (production's), and not the eval project's key |
| 6 | `SUPABASE_S3_ENDPOINT` | Root `.env`, the line **`SUPABASE_S3_ENDPOINT=`** |
| 7 | `SUPABASE_S3_REGION` | Root `.env`, the line **`SUPABASE_S3_REGION=`** |
| 8 | `SUPABASE_S3_ACCESS_KEY_ID` | Root `.env`, the line **`SUPABASE_S3_ACCESS_KEY_ID=`** |
| 9 | `SUPABASE_S3_SECRET_ACCESS_KEY` | Root `.env`, the line **`SUPABASE_S3_SECRET_ACCESS_KEY=`** |

Notes on the table:
- #6–#9 are the same four values the local `rag-staging` checks use. That S3 key reaches Storage in this Supabase project, so it covers both buckets. Staging is confined to `rag-staging` by `STORAGE_BUCKET`, not by the key: a known, documented limit (CLAUDE.md, Environment Variables).
- **Not typed in (owner's tweaks, checkpoint 3):**
  - `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` / `GOOGLE_REDIRECT_URI` are the inline placeholder `staging-not-used`. Settings validation and the OAuth registration accept them without any network call (checked: `Settings(...)` and `OAuth.register(...)` with the placeholders, no `.env`).
  - `TAVILY_API_KEY` is absent, and `WEB_SEARCH_ENABLED=false` is inline, so staging never calls Tavily.
- Inline in `render.yaml`: `DATABASE_SCHEMA`, `STORAGE_BACKEND`, `STORAGE_BUCKET`, `WEB_SEARCH_ENABLED`, the three Google placeholders, `FRONTEND_URL`, `ALLOWED_ORIGINS`, `ALLOWED_ORIGIN_REGEX`.
- Generated: `JWT_SECRET_KEY`.

5. `JWT_SECRET_KEY` is generated by Render (`generateValue`). It is staging's own; nobody types or sees it (O4).
6. Apply.
7. Then, on the new service's page:
   - the hostname under the service name must be `rag-study-assistant-api-staging.onrender.com`. If Render added a suffix, change `BASE_URL` on the **Environment** tab to the real hostname, then Save and deploy.
   - Paste back the hostname.

**Redis rule (O1):** on this Key Value, only `FLUSHDB` on DB **2** or **3** is ever allowed, never `FLUSHALL`. `FLUSHALL` wipes production's DB 0, and with it every production user's semantic cache.

**Result (owner, 2026-12-06):**
- PR #32 merged into `develop` (merge commit `aa70f13`).
- The Blueprint plan listed exactly one resource: "Create web service rag-study-assistant-api-staging". Nothing touched production.
- All 9 `sync: false` values were filled in:
  - `DATABASE_URL` from `.env`'s `RAG_STAGING_DATABASE_URL`;
  - staging's own Gemini project key;
  - `rag-study-redis`'s internal URL with `/2` and `/3`;
  - the four S3 values; `BASE_URL`.
- Hostname: **`rag-study-assistant-api-staging.onrender.com`**, as expected, so `BASE_URL` needed no change.

### Step 3: staging's first deploy
1. Staging service → **Events**: paste the top event lines (title, short commit, time).
2. Staging service → **Logs**: paste only the lines that contain `alembic`, `Uvicorn running` or `Application startup complete`. Expected:
   - `Context impl PostgresqlImpl`, then `Will assume transactional DDL`;
   - **no** `Running upgrade` (`rag_staging` is already at `c9988b86e73e`);
   - then uvicorn up.
3. I then run `Invoke-RestMethod https://<staging host>/health` from here, against a public endpoint with no credentials.
4. **If the logs show** `ValidationError` (a missing or misspelled variable), `DB index is out of range` (Key Value refuses DB 2 / 3, so Decision 3 falls back to 3B), or `current_schema` (wrong role or schema): paste that one line only, and we stop there.

**Result (2026-12-06):**
- The first deploy succeeded (owner: logs show `Application startup complete`).
- Alembic lines (owner): `Context impl PostgresqlImpl.` and `Will assume transactional DDL.`, with **no** `Running upgrade` line, so `rag_staging` was already at head.
- Events (owner): **"Deploy live for aa70f13: Merge pull request #32 …"**, Dec 6, 2026, 12:41 PM.
- CI on `develop` for `aa70f13` (`gh run list`): push run, success, 06:57:46 → 07:00:22 UTC (12:27 → 12:30 IST).
  - The deploy went live after CI finished, but this deploy came from creating the Blueprint, not from a merge, so it doesn't prove gating.
  - Steps 6 and 7 test that.
- Checked from here (public endpoints, no credentials):

| Request | Result |
|---|---|
| `GET` staging `/health` | `200 {"status":"ok"}` |
| Preflight to staging from the `develop` preview alias | `200`, `access-control-allow-origin` = that alias (the pattern and `ALLOWED_ORIGINS` work) |
| Preflight to staging from `https://evil.vercel.app` | `400` (refused) |
| Preflight to **production** from the `develop` preview alias | `400` (refused: production has no pattern, O2) |
| Preflight to production from `https://rag-study-assistant-chi.vercel.app` | `200` (unchanged) |

Startup alone confirms most of the configuration:
- Settings validated, including the anchored `ALLOWED_ORIGIN_REGEX` and the Google placeholders.
- `assert_expected_schema` accepted `rag_staging`.
- The schema is at head.

Redis DB 2 / 3 is confirmed only by the first chat (step 5): the app opens its Redis connections lazily.

### Step 4: Vercel
1. Project **rag-study-assistant** → **Settings** → **Git**: Production Branch = `master`. Paste the line.
2. **Settings** → **Environment Variables**:
   - add `REACT_APP_API_URL` = `https://<staging host>`, environment **Preview only**;
   - add `REACT_APP_API_URL` = `https://rag-study-assistant-api.onrender.com`, environment **Production only**. That is the same value as `frontend/.env.production`, made explicit.
   - Leave Development alone.
   - Paste back: the two rows (name, environments, value; both are public URLs).
3. **Deployments** → the latest `develop` deployment → **Redeploy**. CRA inlines `REACT_APP_*` at build time, so only a new build picks the variable up.
4. Paste: `Preview: rag-study-assistant-git-develop-arhaanali04s-projects.vercel.app → Ready`.
5. Deployment Protection stays on (previews need your Vercel login). That's fine for a solo repo.

**Result (owner, 2026-12-06):**
- Production Branch = `master` (domain `rag-study-assistant-chi.vercel.app`).
- **`REACT_APP_API_URL` already existed** in Vercel, set to the production URL for *all* environments. So until today every PR preview built against production, which confirms the "Why it matters" scenario. The owner:
  - edited it to **Production + Development** only (production URL);
  - added `REACT_APP_API_URL` = `https://rag-study-assistant-api-staging.onrender.com` for **Preview** only (all branches, plain config value). Vercel's note that `REACT_APP_*` values are public is fine for a URL.
- The `develop` preview was redeployed: **Ready**.
- Left as is: the Development value points at production. It only affects `vercel dev` / `vercel env pull`, which this repo doesn't use (no Vercel CLI in `package.json`; local `npm start` reads `frontend/.env`'s own `REACT_APP_API_URL`).

### Step 5: preview → staging, end to end
On `https://rag-study-assistant-git-develop-arhaanali04s-projects.vercel.app`, with DevTools → Network open:
1. Register a throwaway account (email/password) and log in. Google sign-in is expected to fail at Google (placeholder client, O4); don't use it.
2. Create a project, upload one demo PDF into it → "Indexed N passages".
3. One chat question in the project → it cites only that file.
4. Ask the same question again → it should be a fast cache hit.

Paste back:
- the request URL host of `/me` and `/chat/stream` from the Network tab. It must be the staging host, never `rag-study-assistant-api.onrender.com`;
- any line from the Console containing `CORS`, or "no CORS errors";
- from staging **Logs**: the `CACHE HIT` line of step 4 (it proves the semantic cache works on DB 3).

**Result (owner, 2026-12-06, on the `develop` preview):**
- Every API request (`/me`, `/chat/stream`) went to **`rag-study-assistant-api-staging.onrender.com`**. None went to production.
- The upload indexed. The project chat cited **only** the uploaded file, with no web sources (`WEB_SEARCH_ENABLED=false`).
- Console: **no CORS errors from the API.** The only CORS lines are `manifest.json` being redirected to `vercel.com/sso-api`: Vercel's preview protection intercepts the manifest request, which the browser sends without credentials.
  - Harmless.
  - The possible one-attribute fix is `crossorigin="use-credentials"` on the manifest `<link>` in `frontend/public/index.html`. Not today.
- Staging log for the second chat: `CACHE HIT: user_id=2 query='What happens in the light reactions?.', score=1.000, mode=quick`.
  - The semantic cache read and wrote Redis **DB 3**, so `SELECT 3` works on `rag-study-redis` (Valkey 8), and Decision 3A stands.
  - This staging user is id 2 in `rag_staging`. Production certainly has a user 2 too; the DB index is what kept the two `semantic_cache:2` keys apart.
- Isolation check with `redis-cli`: not run (optional).

**Isolation check (optional, if production's Key Value allows external connections):**
1. Key Value → **Info** → External URL. If Access Control allows your IP:
   ```powershell
   $secure = Read-Host "Key Value EXTERNAL URL (rediss://...)" -AsSecureString
   $env:KV_URL = [System.Net.NetworkCredential]::new('', $secure).Password
   Remove-Variable secure
   $cmd = 'redis-cli -u $KV_URL --no-auth-warning INFO keyspace'
   docker run --rm -e KV_URL redis:7 sh -c $cmd
   Remove-Item Env:KV_URL
   ```
2. Paste the `db0:` / `db2:` / `db3:` lines (key counts only). Expect `db3` to exist after step 5, and `db0`'s count not to include staging's user.
3. If external access is off, skip this: the `CACHE HIT` log line already shows DB 3 works, and the DB index is what isolates.

### Step 6: "a red CI run never deploys"
0. *Order changed on 2026-12-06:* the results of steps 2–5 were written on `develop`, uncommitted. So first:
   - `git switch -c feature/day21-cd-closeout` (it keeps them);
   - `/ship commit` them there.

   The red check then starts from a clean tree, and the scratch commit can't pick up anything else.
1. You run, from the repo root (a scratch branch; nothing reaches `develop`):
   ```powershell
   git fetch origin
   git switch -c cd-red-check origin/develop
   git push -u origin cd-red-check
   ```
2. Staging service → **Settings** → **Branch** → `cd-red-check` → Save.
   - Render may deploy the branch's current commit. That commit is `develop`'s, already green, so this is fine.
   - Paste the Events line.
3. The failing commit (ruff F401, an unused import):
   ```powershell
   Set-Content -Encoding utf8 backend\app\cd_red_check.py "import os"
   git add backend/app/cd_red_check.py
   git commit -m "chore - deliberately failing commit to prove a red CI run never deploys staging (do not merge)"
   git push
   gh pr create --base develop --head cd-red-check --draft --title "chore - red CI check, do not merge" --body "Day 21: ruff fails on purpose; staging must not deploy this commit."
   gh pr checks <N> --watch
   ```
   (CI runs on PRs into `develop`, not on pushes to other branches, so the draft PR is what produces the red check on this commit.)
4. Paste:
   - `backend fail` from the checks;
   - staging **Events**: whatever Render shows for the red commit (a "skipped" or "checks failed" event), or "no event for <short SHA>". Either way: **not** "Deploy live".
5. Clean up:
   - staging **Settings** → **Branch** → `develop` → Save;
   - then:
   ```powershell
   gh pr close <N> --delete-branch
   git switch feature/day21-cd-closeout
   git branch -D cd-red-check
   ```
   (`-D` because the scratch branch is unmerged by design. It exists only on your machine after the remote branch is deleted.)
6. Paste: staging Branch = `develop`.

**Result (owner, 2026-12-06): passed.**
- Red commit **`a6b7ee2`** on `cd-red-check`, draft PR **#34**.
- `backend` = **fail**. Checked from here: `ruff` → `backend/app/cd_red_check.py:1:8: F401 'os' imported but unused`, the planted error and nothing else. `frontend` and `docker` passed, as did GitGuardian and Vercel.
- **Staging Events: no event for `a6b7ee2`.** The newest event stayed "Deploy live for aa70f13" at 1:24 PM. Switching the branch redeployed `develop`'s green commit, exactly as item 2 expected.
- Cleanup:
  - staging's Branch was set back to `develop`;
  - PR #34 was closed with `--delete-branch`, which removed the remote branch and also the local one, so `git branch -D` wasn't needed;
  - checked from here: no `cd-red-check` locally or on `origin`, and PR #34 `CLOSED`.
- So a commit whose required check failed produced no deploy event at all. Render's `checksPass` held it back, and one failing check out of six was enough.

### Step 7: "merging into develop updates staging"
1. The close-out branch already exists (step 6, item 0).
2. I write checkpoint 5 there, recording step 6.
3. You `/ship commit`, then `/ship merge` it. **That merge is the test.**
4. Then paste:
   - staging **Events**: the deploy line for the new merge commit (short SHA) and its start time;
   - production **Events**: confirm there is **no** new event (`master` didn't change).
5. I compare the start time with the completion time of the CI run on that commit (`gh run list --branch develop`). The deploy must start after `backend`, `frontend` and `docker` finished green.
6. Its result can't be inside the commit it tests, so it is recorded at the start of Day 22: Current Status, plus a line in Day 22's brief.

**Result (2026-12-06, recorded at the start of Day 22, times IST): passed.**
- PR #33 merged into `develop` at 1:42 PM (08:12:53 UTC) → merge commit `a468697`. The first `gh pr merge` died on a dropped network connection (nothing merged, PR still open); one retry succeeded.
- CI push run on `develop` for `a468697`: started 08:12:55 UTC, all required checks green at 08:15:15 UTC (1:45:15 PM).
- Staging Events (owner): "Deploy live for a468697: Merge pull request #33 …" at 1:46 PM, after CI finished, not at merge time.
- Production Events (owner): newest still "Deploy live for b3fe40e … release v0.4.0", Dec 5, 2:30 PM. Nothing new (`master` unchanged).
- So a merge into `develop` deploys staging, and only once CI is green.

## Risks & open questions

- **Hours pool.**
  - If production is busier than expected, staging can push the workspace over 750 h and suspend production.
  - Mitigation: the step-0 check, no pingers, and a monthly usage line in each release close-out.
  - If it ever trips, the fix is deleting / suspending staging, not production.
- **Build minutes.** Each `develop` merge now builds a Docker image on Render too. I have no measured build duration, so it is measured at step 6 and compared with the allowance shown in the dashboard.
- **Blueprint on the existing service:** avoided (O3), since production is not in `render.yaml`. The remaining guard is step 2's plan screen, which must show exactly one new service.
- **Production stays dashboard-managed.** Its settings are not in git. If the Render service were lost, it would be recreated from the settings recorded in the runbook (checkpoint 3), not from a blueprint.
- **Shared Redis (3A).**
  - If Render's Key Value refuses `SELECT 2`, staging fails on its first chat. Fallback: 3B.
  - A `FLUSHDB` on staging must name DB 2/3, never 0/1.
- **Staging is ahead of production by design.** `develop`'s revisions run on `rag_staging` at merge time, so the release runbook's manual step 0 goes away, and staging can no longer be "one behind" for a rehearsal. A release rehearsal against `rag_staging` at production's revision would need a manual downgrade. Not planned.
- **Preview OAuth.** Google login on a PR preview returns to the `develop` alias (one `FRONTEND_URL`). Email/password works everywhere. Revisit only if previews need Google login.
- **Vercel Deployment Protection** (on by default for previews): visitors need a Vercel login. Fine for a solo repo; keep it.
- **`.env.production` still names the production API.** Vercel's Preview env var must override it, which step 8 checks. If a build ever lacks the env var, the preview silently calls production. Day 22 could make the preview build fail without it.
- **Dropped:** staging Langfuse project (N2; Langfuse arrives Day 23 and adds a staging project then). GitHub environments → Day 22 (no secret needs one today).
- **Answered (approval):** production service `rag-study-assistant-api`, Vercel scope `arhaanali04s-projects`.

**Found in checkpoint 4:**
- **Hours: the two readings disagree (step 0, 2026-12-06).** The Free Instance Hours meter says **0 h**. The itemised list says **126.67 h** for the API, exactly every hour since Dec 1.
  - Neither reading is obviously right:
    - 0 h is implausible: production served the v0.4.0 release and its checks on Dec 5.
    - 126.67 h equals the Key Value's figure, and a Key Value never sleeps. So the itemised figure may count the time a service has *existed*, not the time it *ran*. Or production really was awake the whole time; no pinger of ours hits Render, but an outside one might.
  - **If the itemised figure is real running time,** production alone uses about 744 h a month: 126.67 h in 5.28 days ≈ 24 h/day. That is 6 h under the 750-hour pool. Then *any* staging hours push the workspace over 750 near the end of the month, and Render suspends **all** free services, production included, until Jan 1.
  - **The Dec 15 rule doesn't undo that.** Suspending staging on Dec 15 stops new staging hours, but the hours staging used from Dec 6 to 15 are already counted.
  - The owner's rule stands: GO, re-read around Dec 10 and mid-month, suspend staging if above ~300 h by Dec 15.
  - **Added safeguards:**
    - **Dec 8–10 reading:** if the meter has caught up and grows ~24 h/day (production always awake), suspend staging at once, not on Dec 15.
    - **Staging's own itemised hours:** if they also grow every hour while nobody uses staging, the itemised list counts existence, not running time, and the meter is the number to trust.
    - **Suspend, don't delete.** Staging service → Settings → Suspend stops its hours. Resuming is one click, and its env vars are kept.
- Production settings confirmed (step 1): see "Production settings (recorded, not synced)".

**Found in checkpoints 2–3:**
- **CORS pattern residual.** Anyone can create a Vercel project, and the address `<project-name>.vercel.app` is first-come. A project someone names `rag-study-assistant-x-arhaanali04s-projects` would match the staging pattern.
  - Harmless today: the API authenticates with a Bearer token the frontend keeps in `localStorage`, which another origin can't read. CORS approval gives that site nothing a non-browser client couldn't already do.
  - Staging's only cookie (the OAuth session) is unused (O4).
  - Revisit if auth ever moves to cookies (Day 38, auth hardening): then the pattern must shrink to exact aliases.
- **The Blueprint auto-syncs.** Once linked, a change to `render.yaml` merged into `develop` is applied to the staging service by Render. Review `render.yaml` diffs like code. The header comment forbids ever naming production there.
- **`plan` defaults to a paid instance** (`0.5c-512mb`) for a Blueprint web service. `render.yaml` sets `plan: free` explicitly. Step 2's plan screen should show "Free".
- **Vercel's commit status.** Every commit also gets a `Vercel` status (and GitGuardian's). If Render's "After CI Checks Pass" counts them, a failed Vercel preview build blocks a staging deploy even with green CI. Watch for this in step 7: a staging deploy that waits on Vercel.
- **Docker actions bumped** in checkpoint 3 (`setup-buildx-action` v3 → v4, `build-push-action` v6 → v7), because checkpoint 2's CI run warned. v7 drops two deprecated env vars and v4 drops the `install` input; this workflow uses none of them. The `cache-from` / `cache-to: type=gha` inputs are unchanged.
- **Two PRs for one day** (sequencing note in checkpoint 4): the merge test needs the Blueprint to exist first.

## Outcome

Done 2026-12-05 / 2026-12-06. The code landed in PR #32 (`feature/day21-cd`, 4 commits, merged into `develop` as
`aa70f13`, CI green on every commit). The runbook results and this close-out are in PR #33
(`feature/day21-cd-closeout`). PR #33's merge is runbook step 7, so its result is recorded at the start of Day 22.

Decisions as approved: 1A, 2A, 3A, 4A, 5A, plus the owner's O1–O5. Two of the owner's changes before the
checkpoint 3 commit: the Google values are placeholders, and staging runs with web search off.

### Timeline Verify, as measured
| Bullet | Result |
|---|---|
| "A red CI run never deploys" | **Passed** (step 6): red commit `a6b7ee2`, `backend` failed on the planted F401, and staging recorded **no** event for it |
| "Merging into develop updates staging" | **Passed** (step 7, recorded Day 22): PR #33's merge `a468697`, CI green 1:45:15 PM, staging "Deploy live for a468697" 1:46 PM; production no new event |
| Production deploys only after CI | **Configured and confirmed** (step 1: Auto-Deploy = After CI Checks Pass). Not yet observed on a `master` push: no release today. The next release (Day 22) is the first one through the gate |
| Staging on its own data | `rag_staging` (alembic: no upgrade needed), bucket `rag-staging`, Redis DB 2/3 (cache hit on DB 3), its own Gemini project, its own generated JWT secret |
| Previews call staging | `/me` and `/chat/stream` went to `rag-study-assistant-api-staging.onrender.com` only, with no API CORS errors (step 5) |

### Changes from the plan
- **Production is out of `render.yaml` (O3).** Render's spec says it "attempts to apply the Blueprint's configuration to that existing service" for any name the file lists, so the guarantee the owner asked for couldn't hold otherwise. Production stays dashboard-managed, and its settings are recorded in this brief.
- **Two PRs for the day.** The Blueprint reads `render.yaml` from `develop`, so PR #32 had to merge before staging existed. The merge test therefore moved to PR #33, and the red-CI check ran before it.
- **The Docker actions were bumped too** (checkpoint 3), because checkpoint 2's CI run warned about them. The final run has no annotations.
- **Staging: Google placeholders and web search off** (owner, before the checkpoint 3 commit). Settings validation and the OAuth registration accept the placeholders (checked offline).
- **Step order on 2026-12-06:** the close-out branch was created before the red check, so the scratch commit started from a clean tree.
- **Found in Vercel (step 4):** `REACT_APP_API_URL` already existed, set to production for every environment. Until today every PR preview called the **production** API, which is the brief's "Why it matters" scenario, confirmed. It is now Preview → staging, Production + Development → production.

### Files changed
**PR #32** (`188e125`, `320e4e8`, `52d005f`, `1f544ce`; merge `aa70f13`)
- `docs/briefs/day21.md` (new): brief, approval, setup runbook, steps 0–1.
- `docs/briefs/day20.md`: release v0.4.0 recorded (owner's N1).
- `CLAUDE.md`:
  - Current Status at the start;
  - the stale Projects / Supabase lines;
  - the Deploy and CI rows, the `ALLOWED_ORIGIN_REGEX` row and the staging Redis note;
  - the "Not present" line.
- `.github/workflows/ci.yml`:
  - checkout v5, setup-python v6, setup-node v5, setup-buildx v4, build-push v7;
  - `ubuntu-24.04` on all three jobs, with a header comment on why.
- `.github/workflows/supabase-keepalive.yml`: `ubuntu-24.04`.
- `backend/app/core/config.py`: `ALLOWED_ORIGIN_REGEX`, a validator (anchors, compiles, not matching `https://example.com`) and `allowed_origin_regex`.
- `backend/app/main.py`: `allow_origin_regex=`.
- `backend/tests/test_config.py` (+9) and `backend/tests/test_cors.py` (new, 10): real preflights through `create_app()`.
- `.env.example`: the new variable, commented out.
- `Dockerfile`: a comment on the `CMD` (Decision 1A and when to switch).
- `render.yaml` (new): staging only.

**PR #33** (`b20830a` + this close-out)
- `docs/briefs/day21.md`: steps 2–6 results and this Outcome.
- `docs/posts/09-launch-recap.md`: the Day 21 line.
- Not in git: `docs/learning/ai-concepts.md`, the §14 Day 21 update.

**Outside the repo (owner, dashboards):**
- Render: production Auto-Deploy → After CI Checks Pass; Blueprint `rag-study-assistant-staging` → service `rag-study-assistant-api-staging`.
- Vercel: `REACT_APP_API_URL` split by environment.
- A new Google AI Studio project for staging's key.

### Checks
| Check | Result |
|---|---|
| Backend suite (`rag_test`) | **456 → 475 passed** (+9 config, +10 CORS) |
| ruff 0.15.18 | clean |
| Workflow + `render.yaml` YAML | parse; `render.yaml`: 1 service, 9 `sync: false`, 9 inline, 1 generated, no Tavily key |
| `docker build` (Dockerfile comment) | ok; image `CMD` unchanged |
| CI on PR #32 | green on all 4 commits. Node 20 annotations: 1 after checkpoint 2 (Docker actions), **0** after checkpoint 3 |
| CI on PR #33 | green (`b20830a`) |
| Staging, live (from here) | `/health` 200; preflight from the `develop` preview 200 (origin echoed); from `evil.vercel.app` 400 |
| Production, live (from here) | preflight from the `develop` preview **400** (O2); from the main site 200 |
| Runbook steps 0–6 (owner) | all done; step 7 passed on PR #33's merge (recorded Day 22, step 7 "Result") |

### UI integration
| Backend change | Frontend file | What the user sees |
|---|---|---|
| `ALLOWED_ORIGIN_REGEX` (staging only) | none; `frontend/src/config/api.js` reads `REACT_APP_API_URL`, now set per Vercel environment | Backend-only config. A preview of any branch or PR now works against staging; production users see no change |
| `render.yaml`, CI, Render / Vercel settings | none | Backend-only: deployment infrastructure, no user-visible change |

No new endpoints, response fields, statuses or flags.

### Deferred, dropped, open
- **Dropped:**
  - staging Langfuse project (owner's N2; Langfuse arrives on Day 23);
  - Render pre-deploy command (paid-only, Decision 1A);
  - Google login on staging (O4).
- **Deferred to Day 22:**
  - GitHub environments (the first deploy-time secret is Day 22's smoke);
  - recording step 7 (done at the start of Day 22: passed).
- **Open:**
  - **The Render hours check**, owner's rule plus the added safeguards in Risks: re-read the meter on Dec 8–10 and mid-month, and suspend staging if it's above ~300 h by Dec 15, or at once if production turns out to run 24 h/day.
  - The two hour readings (meter 0 h vs itemised 126.67 h) are unexplained.
  - Whether Render's `checksPass` waits on the Vercel and GitGuardian statuses (no case so far: they passed everywhere).
  - The CORS-pattern residual (Risks; revisit if auth moves to cookies, Day 38).
  - `manifest.json` on previews (`crossorigin="use-credentials"`, `frontend/public/index.html`).
  - Staging's S3 key reaches `rag-prod` too (the bucket setting confines it, not the key).
  - The Development env var in Vercel points at production (unused).

### Numbers for the tracker
No tracker ID today, so there are no rows to change.
- Tests: backend 456 → 475; frontend unchanged at 154.
- Render usage on 2026-12-06 (step 0): meter 0 / 750 h, itemised 126.67 h (API) and 126.67 h (Key Value), build minutes 2 / 500, bandwidth 0 MB / 5 GB, services 2 / 25.
- Staging's first deploy: CI for `aa70f13` finished 07:00:22 UTC; live at 12:41 PM IST (07:11 UTC).
- Red check: 1 failing required check out of 3 (6 statuses in all) → 0 deploys.

### Lessons
- **Infrastructure-as-code can reach further than the file looks.** A Blueprint that merely *names* an existing service takes it over. The safe file was the one that left production out. That costs having production's settings only in a dashboard, so they are written down here instead.
- **The bug the day was meant to prevent was already live.** Vercel had `REACT_APP_API_URL` = production for every environment, so every PR preview, including today's own, called the production API. Nobody saw it, because a preview looks exactly like production.
- **Two numbers for one quantity.** Render's hour meter said 0 and its itemised list said 126.67. A free-tier limit that can suspend production needs the conservative reading, and a check with a date on it, not the reassuring one.
- **A test of "merging deploys" can't record its own result.** The commit that is merged is the experiment, so its evidence lands in the next day's record.
