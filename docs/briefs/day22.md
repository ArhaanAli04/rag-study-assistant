# Day 22 — Post-deploy checks, release automation and rollback
Date: 2026-12-09 · Phase 7 — Continuous delivery · Items: none (no tracker ID)
Branch: feature/day22-release-automation

## Owner step 0 — today, before anything else: Render free-hours check (due Dec 8–10)

From CLAUDE.md "Next". Render → **Billing** (workspace) → the **Free Instance Hours** section. Paste back
these lines only (numbers, no URLs):
1. The meter line: `<used> / 750 hours` (on Dec 6 it read `0 / 750`).
2. The itemised hours per service, if the page lists them: `rag-study-assistant-api: <h>` and
   `rag-study-assistant-api-staging: <h>` (on Dec 6 the itemised total was 126.67 h).
3. The date the page says the period resets.

Rules (Day 21, unchanged):
- If the meter grows by about 24 h a day (production awake around the clock), suspend staging at once.
- If it is above ~300 h by Dec 15, suspend staging too.
- Suspend means Render → staging service → Settings → **Suspend Web Service**. Never delete it.

Today adds a little load on staging: one smoke run per staging deploy, a few minutes awake each time. It
adds nothing on production: one `/health` per release.

## Already done today (owner's note 1)

Day 21's runbook step 7 is recorded:
- `docs/briefs/day21.md`: step 7 "Result", the Verify table, the Checks row and "Deferred".
- CLAUDE.md Current Status: Day 21 = DONE, step 7 dropped from Next.
- The memory note is deleted.

Result: PR #33's merge `a468697` turned CI green at 1:45:15 PM IST (2026-12-06). Staging showed "Deploy
live for a468697" at 1:46 PM. Production showed no new event.

Owner's note 2: the uncommitted post work goes into today's first commit, with this brief and the step 7
record. That work is 8 templates in `docs/posts/templates/`, plus edits to `docs/posts/README.md` and posts
01, 02 and 03.

## Scope

1. **`post-deploy.yml`.**
   - After a **staging** deploy, a scripted smoke runs: log in as a test user, upload a tiny PDF, run one
     streamed chat.
   - After a **production** deploy, it checks `/health` only.
   - Today it is triggered by Render's deploy events, and the staging smoke is a new script (the smoke and
     staging trigger section below).
2. **Release workflow.**
   - A merge into `master` creates the tag and a GitHub Release with generated notes (Decision 4).
   - `CHANGELOG.md` is kept, and it is new today: none exists yet.
3. **`docs/runbooks/deploy.md`.**
   - Render rollback to the previous deploy.
   - Migrations stay backward compatible for one release.
   - **As written, a rollback across a migration is impossible today**, because the old image refuses the
     newer schema (Current behavior 3). Decision 3 makes it possible from the next release on.
4. **GitHub environments** (deferred from Day 21): `api-staging` holds the smoke user's secrets and the
   staging URL; `api-production` holds the production URL. (Names per approval change 1: Vercel already
   owns `Production`, and environment names are case-insensitive.)
5. **Verify:** deliberately break staging → the post-deploy job fails and notifies. Also: fix it → the
   job passes and the notice closes; one release goes through the whole gate (Decision 5).

Nothing in the scope is made unnecessary by the code. The timeline says "keep CHANGELOG.md", but the
repo has none, so today creates it, with a short entry for each past tag (v0.1.0 to v0.4.0).

### The smoke and staging trigger

**Render already reports staging deploys to GitHub.** Checked from here with `gh api .../deployments`:
- Every staging deploy creates a GitHub Deployment in environment `develop - rag-study-assistant-api-staging`.
- Each one gets the statuses `in_progress` and then `success`. For `a468697`: in progress 08:15:19 UTC,
  success 08:16:25 UTC, with `environment_url` = the staging URL.
- These are created through the owner's Render↔GitHub link, not by `GITHUB_TOKEN`, so they **do** trigger
  workflows (`on: deployment_status`).
- The workflow runs from the deployed commit's copy of the file.

**Production does not report its deploys.** Every `Production` deployment in the list comes from
`vercel[bot]`; the dashboard-managed Render service has never created one. So the production job uses a
different trigger:
- `workflow_run`: CI completed on a `push` to `master` with conclusion `success`.
- It then polls production `/health` until it reports the merged commit, for up to 20 minutes.
- That needs a version field on `/health` (Plan, checkpoint 2). Render sets `RENDER_GIT_COMMIT` for every
  runtime, Docker included, at build and run time (Render docs, "All runtimes").

## Current behavior

1. **No post-deploy check.**
   - The only automatic check is Render's own health check (`healthCheckPath: /health`, `render.yaml`).
   - `/health` answers `{"status": "ok"}` and touches neither the database, Redis, Gemini nor storage
     (`backend/app/api/routes/health.py:8-10`).
   - Day 21's checks were manual: the owner pasted dashboard lines.
   - `backend/scripts/measure_latency.py` already streams `/chat/stream` correctly (it reads to the end,
     never prints the token: lines 98–137). The smoke reuses that pattern, not the module: that script
     measures latency, it doesn't check correctness.
2. **Releases are manual.**
   - The CLAUDE.md git flow says: PR `develop` → `master` (merge commit), then by hand
     `git tag -a vX.Y.Z origin/master` + `git push origin vX.Y.Z` (the Day 20 runbook, step 7).
   - Release notes are written outside the repo (`C:\Users\arhaa\release-notes-v0.4.0.md`).
   - No GitHub Releases exist (`gh release list` is empty). There are 8 tags, v0.1.0 to v0.4.0, and no
     `CHANGELOG.md`.
   - `ci.yml` runs on PRs into and pushes to `develop` / `master` (lines 13–20). No workflow writes to
     the repo.
3. **A Render rollback cannot cross a migration.**
   - The image's `CMD` runs `alembic upgrade head` before uvicorn (`Dockerfile:74`). On an older image
     with a database at a newer revision, Alembic stops with "Can't locate revision".
   - Even past that, `assert_schema_at_head` (`backend/app/db/migrations.py:62-72`, called from
     `main.py:34`) refuses any revision other than the code's head.
   - The Day 20 runbook said so ("redeploying it is not a rollback … the plan is a forward fix",
     `day20.md:526-531`).
   - Render keeps the current deploy live when a new one fails its health check. So a rollback attempt
     would fail quietly while the broken version stays up.
   - Render's docs add two things that shape Decision 3:
     - a rollback reuses the target deploy's image **and its environment variables**;
     - a dashboard rollback **turns off auto-deploy** for the service.
4. **GitHub environments.** Three exist, all created by integrations, none by us:
   - `Preview` and `Production` (Vercel);
   - `develop - rag-study-assistant-api-staging` (Render).

   None holds secrets.

## Why it matters

1. **Green deploy, broken app.**
   - Render calls a deploy "live" once `/health` answers. A deploy with a wrong `STORAGE_BUCKET`, an
     expired Gemini key or a broken parser still passes that check.
   - Every upload then returns 503 or 502, and every chat returns an error frame.
   - Today nobody finds out until a user tries. Day 21's staging exists to catch exactly this before
     `master`, but only if something exercises it.
2. **Manual tags drift.**
   - A release whose tag is forgotten (or placed on the wrong commit) breaks "what is running?" and every
     later rollback decision.
   - Notes kept outside the repo are lost.
   - The same steps by hand every 5–10 days are where mistakes come from.
3. **The rollback button is a trap.**
   - Say v0.5.0 (Day 32) adds a migration and breaks something.
   - The owner presses Rollback → the v0.4.x image crash-loops on "Can't locate revision" → Render keeps
     v0.5.0 live → the incident goes on.
   - Auto-deploy is now off, so the next fix merged into `master` does **not** deploy either, until
     someone notices.
4. **No place for deploy secrets.** The smoke needs a password, and repo-wide secrets would reach every
   workflow and job.

## The concept

### Health checks vs smoke tests vs synthetic monitoring
- **Liveness / readiness checks** answer one question: is the process up and able to accept traffic?
  They must be cheap and must not depend on third parties. If `/health` called Gemini, a Gemini outage
  would make Render restart healthy instances in a loop. That is why `/health` stays shallow.
- **A post-deploy smoke test** runs once per deploy and walks one real user path end to end, here login →
  upload → retrieval → generation. It catches broken configuration and integration, which unit tests
  can't see: they fake Gemini, S3 and Redis on purpose.
- **Synthetic monitoring** runs the same probe on a schedule against production. It is deliberately not
  done here: every run would wake the free instance and spend free hours and Gemini quota.
- **The pitfall** is a smoke that is flaky or slow. People learn to ignore red, and an ignored alert is
  worse than none. So:
  - assert only things that are deterministic (status codes, frame order, which file is cited) plus one
    near-deterministic thing (the answer repeats a codeword);
  - keep it to one chat turn.

### Idempotent test data
A smoke runs against a shared, long-lived environment, so it must leave nothing behind and must survive a
crashed earlier run:
- **clean up at the start** (delete any leftover `smoke-test.pdf`), not only at the end;
- **make each run unique**: a fresh codeword in the PDF and the question. This defeats both I6 (an
  identical re-upload is `unchanged` and never re-indexed) and the semantic cache (a repeated question is
  replayed, so generation would never run).

### Deployment events and how CI learns about a deploy
There are three ways for CI to learn that a deploy happened:
1. **Push events** come from the platform. GitHub's Deployments API is the standard one, and Render
   writes to it for staging.
2. **Polling** a version endpoint until it reports the expected commit (used for production).
3. **Webhooks** to a receiver you host.

The version endpoint is what makes polling honest. Without it, "health is 200" can't tell the new release
from the old one still serving.

### `deployment_status` / `workflow_run` and their security model
Both triggers run with secrets, unlike `pull_request`:
- `workflow_run` is the classic "pwn request" route: a PR's CI finishing can start a privileged workflow.
  The rule is to filter on `event == 'push'` and a protected branch, and never check out PR code in the
  privileged job.
- `deployment_status` can only be produced by someone with write access (here, Render acting for the
  owner).
- `workflow_run` only fires for workflow files on the **default branch** (`master`).

### Release automation, SemVer and changelogs
- **SemVer** (MAJOR.MINOR.PATCH): this project bumps MINOR for timeline releases and PATCH for hotfixes.
  It stays below 1.0.0 until Day 61.
- **Keep a Changelog:** human-written entries under `## [Unreleased]`, moved to `## [X.Y.Z] - date` in the
  release PR. Generated notes (GitHub's PR list) say *what merged*; the changelog says *what changed for a
  user*. One doesn't replace the other.
- **Pitfalls:**
  - tagging a commit CI hasn't passed;
  - a re-run creating a second tag;
  - a push to `master` without a version bump;
  - a workflow token allowed to push to protected branches.
- The workflow here only creates a tag and a release (`contents: write`). It never pushes a branch, and
  it fails on a missing version bump.

### Rollback vs roll forward, and expand/contract migrations
- **Rolling back code is easy; rolling back data isn't.** Code can roll back safely only if the
  **previous** release runs on the **current** schema.
- **Expand/contract** (also called parallel change) keeps that true:
  - **expand** = add a nullable column or a new table. Old code ignores it.
  - **migrate** = backfill.
  - **contract** = drop or rename, one release later, once no running code reads the old shape.
- **Two consequences:**
  1. A migration is roll-back-safe only if the old code tolerates a schema it has never seen. Today's
     strict head check is the opposite.
  2. A `NOT NULL` column without a server default breaks the old code's inserts, so it is a contract
     step, not an expand step.
- **Pitfalls:**
  - "down" migrations treated as the rollback plan. They destroy data written since: the projects
    downgrade drops every `project_id`.
  - Forgetting that a dashboard rollback disables auto-deploy.

### GitHub environments
- Named targets with their own secrets, variables and optional protection rules (reviewers, branch
  policies).
- A job sees an environment's secrets only if it says `environment: <name>`, so the staging password never
  reaches CI's PR jobs.

## Decisions

### 1. The smoke's test user
- **A — Fixed staging account, credentials in the `api-staging` environment:**
  - The owner registers `smoke` once on staging. The smoke logs in, then cleans up its own document and
    chat.
  - It matches the timeline ("log in as a test user") and gives the environments real content.
  - It needs one secret to manage, and the account persists.
- **B — A new account every run:**
  - Register, run, then `DELETE /user/delete`. No secret is needed, and it also exercises register and
    account deletion.
  - A crash before the delete leaves an orphan account each time, and every run creates a user row
    (Postgres ids never come back).
- **Recommendation: A.**
  - Cleanup-at-start makes it crash-safe.
  - It is what the timeline asks for.
  - Account deletion has its own tests (B1).

### 2. How "notifies" works
- **A — GitHub's failed-run notification only:**
  - Zero code: a failed run emails the actor, who is the owner for Render's deployment events.
  - It depends on the owner's notification settings, and it disappears in an inbox.
- **B — Also an issue:**
  - On failure, open an issue labelled `deploy-check` for that environment (or comment on the open one),
    and close it with a comment when a later run passes.
  - Needs `issues: write` in that job only. Visible on the repo, durable, and it gives Verify something
    concrete to paste.
- **Recommendation: B.**

### 3. Rollback across a migration
- **A — The code tolerates a newer schema, plus a policy test:**
  - Startup no longer insists on *exactly* head. A revision this code doesn't know (newer: the release
    we rolled back from) → WARNING log and start. A known older revision → migrate it (`CMD`) or refuse
    it (app), as today.
  - The `CMD` calls a small `python -m app.db.upgrade` that skips `alembic upgrade` in that case.
  - A test fails on any **new** revision whose `upgrade()` drops or renames a table or column without an
    explicit `# contract:` comment.
  - Rollback works from the first release that ships this code onward. Not to v0.4.0: its image is
    already strict.
  - Cost: startup no longer refuses a database from an unknown future, so the WARNING and the schema-name
    guard carry that.
- **B — Runbook only:**
  - Write down that Render rollback is for releases without migrations, and roll forward otherwise.
  - No code change, but the dashboard's Rollback button stays a trap for every release with a migration.
- (An opt-in env var to allow it does not work: a rollback reuses the old deploy's env vars.)
- **Recommendation: A.** It makes "migrations backward compatible for one release" a property the code
  relies on, and a test enforces it.

### 4. Where the version number comes from, and when the tag is made
- **A — `CHANGELOG.md` drives it, tag after CI on `master`:**
  - `release.yml` runs on `workflow_run` of CI (push to `master`, success). It reads the top
    `## [X.Y.Z] - date` heading and creates annotated tag `vX.Y.Z` on that commit, plus a GitHub
    Release: the changelog section + generated notes.
  - A re-run on the same commit does nothing; a new commit with an already-tagged version fails ("bump
    CHANGELOG.md").
  - Hotfixes work the same way.
- **B — The owner still tags by hand; a workflow on tag push creates the Release:**
  - Less to build, but the tag step stays manual. That is the step the timeline wants automated.
- **Recommendation: A.**

### 5. Exercise it on production today (patch release v0.4.1) or wait for v0.5.0 (Day 32)
- **A — Release v0.4.1 at the end of today:**
  - It contains only today's work: `/health` commit, rollback-tolerant startup, workflows, changelog.
    No migration and no user-visible change.
  - First real run of the release workflow and of production's "After CI Checks Pass" gate (open since
    Day 21), plus the production `/health` check.
  - It also puts the tolerant startup into production now, so v0.5.0 can be rolled back to v0.4.1.
  - Costs the owner one release session (~20 min).
- **B — Wait for v0.5.0:** no extra release, but the first run of three new automations would coincide
  with Day 32's real feature release, and v0.5.0 could only roll back to the strict v0.4.0.
- **Recommendation: A.**

## Approval (2026-12-09)

Approved: 1A, 2B, 3A, 4A, 5A, with three owner changes:
1. **Environment names `api-staging` and `api-production`** everywhere: workflow, `gh` commands, runbook,
   CLAUDE.md. GitHub environment names are case-insensitive, and Vercel already owns `Production`.
2. **`post-deploy.yml` filters events strictly.**
   - Every `deployment_status` that isn't Render staging with state `success`, `failure` or `error` is
     skipped quietly, at the job's `if:`, so the run shows as skipped, not red. That covers Vercel's
     `Preview` / `Production` events and `in_progress`.
   - `notify` closes the `deploy-check` issue **only after a smoke that actually ran and passed**. A
     skipped run never closes it: `notify` keys on the smoke job's `result == 'success'`, not on "nothing
     failed".
3. **`test_migration_policy.py` also flags two more changes inside `upgrade()`** without `# contract:`:
   - `op.add_column(...)` with a column that is `nullable=False` and has no `server_default`;
   - `op.alter_column(..., nullable=False)`.

   Both break the previous release's inserts.

Owner step 0 (Render hours, read 2026-12-09):
- **Meter: 2.15 / 750 hours** (Dec 6: 0 / 750). That is about 0.7 h a day across both services, nowhere
  near the 24 h/day that would mean production never sleeps. **No suspension.**
- The page shows no per-service breakdown and no reset date. It is labelled "Monthly Included Usage", so
  it resets on the 1st.
- **Pipeline minutes: 5 / 500.**
- One last look on **Dec 15**. Suspend staging if the meter is above ~300 h then.
- Still unexplained: the Dec 6 itemised 126.67 h against this meter (Day 21 Risks). The meter is the
  number Render enforces, so it is the one tracked.

## Plan

New dependencies: **none.** The smoke uses `httpx` (already locked) and the standard library. The PDF is
written by hand: a one-page PDF is ~40 lines of bytes.

### Checkpoint 1: first commit (owner)
Already on disk:
- this brief;
- the step 7 record (`docs/briefs/day21.md`, CLAUDE.md);
- the post work (8 templates, README, posts 01/02/03).

Owner: `/pre-commit`, then `/ship commit "day 22 - brief, day 21 step 7 recorded, post card templates"`.

### Checkpoint 2: version on /health + rollback-tolerant startup (≈ 9 file operations)
- `backend/app/core/config.py`: `RENDER_GIT_COMMIT: str = ""`, set by Render and empty elsewhere. It is
  public information, so not a `SecretStr`.
- `.env.example`: the entry, marked "set by Render, leave empty".
- `backend/app/api/routes/health.py`: `{"status": "ok", "commit": <sha or "unknown">}`.
- `backend/app/db/migrations.py`: classify the database's revision as at head / older (known) / unknown.
  `assert_schema_at_head` accepts unknown with a WARNING and refuses older, as before.
- `backend/app/db/upgrade.py` (new): `python -m app.db.upgrade`. It runs `alembic upgrade head` unless
  the revision is unknown, in which case it logs and exits 0.
- `Dockerfile` `CMD` and `docker-compose.override.yml`'s command call it (parity between dev and the
  image).
- `backend/tests/test_migrations.py`: stamp an unknown revision → app starts with a warning; upgrade
  tool skips; older revision still refused; back to head afterwards.
- `backend/tests/test_migration_policy.py` (new): parses every revision after `c9988b86e73e` (ast) and
  fails on `op.drop_table` / `op.drop_column` / renames inside `upgrade()` without `# contract:`.
- A `/health` test (where the health route is already tested, else `test_app_factory.py`).

### Checkpoint 3: smoke script + post-deploy workflow (≈ 4)
- `backend/scripts/smoke.py` (new; stdlib + httpx, no `app` import, never prints the token or a
  token-bearing URL). Two modes:
  - `--health-only --expect-commit <sha> --wait <s>`: poll `/health` until `commit` matches (production).
  - full (staging): `/health` commit check → `POST /login` → delete any leftover `smoke-test.pdf` →
    upload a generated PDF holding a random codeword → expect `chunks_indexed ≥ 1` → one
    `/chat/stream` (quick mode, new chat) asking for the codeword.
    - Expect frames `metadata` → ≥ 1 `token` → `message_id` → `[DONE]`.
    - Expect `smoke-test.pdf` among the sources and the codeword in the answer.
    - Then delete the session and the document, in a `finally`.
  - Each step prints one line: step, ok/FAIL, ms. Exit code 1 on the first failure, with the step's name.
- `backend/tests/test_smoke.py` (new):
  - `httpx.MockTransport`: happy path, upload 503, error frame, stream without `[DONE]`, codeword
    missing, cleanup still runs after a failure;
  - the generated PDF is read back by the app's own PDF parser and holds the codeword.
- `.github/workflows/post-deploy.yml` (new):
  - **job `staging`**: `on: deployment_status`, only for environment
    `develop - rag-study-assistant-api-staging`. `success` → full smoke with `environment: api-staging`;
    `failure` / `error` → fail at once (a Render deploy that failed also notifies).
  - **job `production`**: `on: workflow_run` (CI, `push` to `master`, success) → `--health-only` against
    the `api-production` environment's URL, waiting up to 20 min for the merged commit.
  - **job `notify`**: if either failed, open or comment on the `deploy-check` issue for that environment;
    on success, close it (Decision 2B).
  - **Permissions:** `contents: read` by default; `issues: write` only in `notify`. Python 3.11 + the
    locked `httpx` pin only, no full install. `workflow_dispatch` (input: `staging` / `production`) for
    re-running by hand.

### Checkpoint 4: release workflow + changelog + runbook + docs (≈ 5)
- `.github/workflows/release.yml` (new), as Decision 4A:
  - `workflow_run` on CI; `if: event == 'push' && head_branch == 'master' && conclusion == 'success'`;
  - checkout `head_sha` with tags; parse `CHANGELOG.md`; tag exists on this sha → skip; exists elsewhere
    → fail;
  - `git tag -a` as `github-actions[bot]`, push the tag, `gh release create --notes-file <section>
    --generate-notes` (flags checked against `gh release create --help` before use);
  - `contents: write`, nothing else.
- `CHANGELOG.md` (new):
  - `## [Unreleased]` for today;
  - one short entry per past tag (v0.1.0 to v0.4.0), taken from the tag messages and the briefs' Outcomes,
    with the date of each tag.
- `docs/runbooks/deploy.md` (new):
  - how a change reaches staging and production;
  - what the post-deploy checks do and what to do when the issue opens;
  - **Render rollback** step by step (dashboard → Events → the previous live deploy → Rollback;
    **re-enable Auto-Deploy afterwards**; which releases are roll-back-safe: v0.4.1 onward);
  - the expand/contract rules (nullable or server default; drops and renames one release later, marked
    `# contract:`);
  - when to roll forward instead (data-changing migration; a broken previous release);
  - the release checklist (changelog bump in the release PR; the workflow tags);
  - the dump/restore last resort, pointing to the Day 20 runbook.
- CLAUDE.md, **Conventions** (git flow: the release tag is now made by `release.yml` from `CHANGELOG.md`;
  hotfix needs a patch entry) and **Key Commands** (`gh run list --workflow post-deploy.yml`, the smoke
  run by hand). Not Current Status.

### Checkpoint 5: owner runbook (below, "Owner runbook"), then close-out

Close-out: brief Outcome, post 9 line, learning notes. The tracker isn't touched: no tracker ID today.

## Design change at checkpoint 4 (2026-12-10): production deploys through `release.yml`

The owner asked, before `release.yml` was written, which checks Render's "After CI Checks Pass" waits for.

**Render's docs** (render.com/docs/deploys, "Integrating with CI"):
- "Render waits for a new commit's CI checks to complete before triggering a deploy. If *all* checks pass,
  Render proceeds with the deploy."
- It does not deploy if "zero checks are detected" or "at least one CI check fails".
- Sources: GitHub Actions and checks-API apps. `success`, `neutral` and `skipped` count as passed.
- **Not documented:** a timeout for a pending check, and whether checks that attach after CI finishes count.

**The problem.** Every Actions run on `master`'s commit (including `workflow_run` runs) is a check on that
commit:
- a job that waits for the deploy could deadlock it;
- a failing tag step would block it.

**Chosen: A** (over B, "keep checksPass, make every post-merge check short and unable to fail", with
production verified by hand).
- Production's Auto-Deploy → **Off**.
- `release.yml` deploys through Render's deploy hook once CI has succeeded on `master`.

**Owner refinements:**
1. **Deploy the exact commit.** Render documents `ref`: "You can specify a commit SHA to deploy by
   appending the `ref` query parameter to your deploy hook URL" (render.com/docs/deploy-hooks). **Used:**
   `?ref=${{ github.event.workflow_run.head_sha }}`, or `&ref=` if the hook URL already has a query.
2. **Order:**
   1. version check + tag (a failure stops before deploying);
   2. deploy hook;
   3. wait for the `/health` commit;
   4. GitHub Release (only after the deploy is verified);
   5. issue open / close.
3. **The hook URL is never printed:** `curl -fsS`, no `-v`, no echo of the variable. Render: "Your deploy
   hook URL is a secret!"
4. **`concurrency: release`**, `cancel-in-progress: false`.
5. **Runbook order:** the Deploy Hook is confirmed in the dashboard **before** Auto-Deploy → Off. Then the
   secret is added, then Auto-Deploy → Off.
   - After a dashboard rollback nothing needs re-enabling, because auto-deploy is already off.
   - CLAUDE.md's Deploys line is updated.
   - The staging restore uses a manual "Deploy latest commit": a failed smoke is a failed check on
     `develop`'s commit, and whether Render then refuses a settings redeploy isn't documented.

**Consequences:**
- Post-deploy's production job becomes manual-only: it lost its `workflow_run` trigger.
- Both workflows call `.github/scripts/deploy-check-issue.sh`.
- Hook answers that matter: `200` → the deploy started (its id is printed); `202` → another deploy is in
  progress (a warning, then the `/health` wait decides); `404` → unknown commit or a regenerated hook.

## Owner runbook

PowerShell from the repo root, **one command per line**.
- Never paste a URL, a key, a password or a token back. Paste only what each step names.
- Steps 1–3 come **before** the merge (step 4): the first staging smoke needs its secrets.

### Step 1: the smoke account on staging
1. Open the `develop` preview (Vercel → the latest `develop` deployment), click **Register**, choose an
   email and a strong password just for this.
2. Log in once to confirm. Keep both values for step 2; they are typed only into hidden prompts.

**Paste back:** `registered` (no email).

### Step 2: GitHub environments, secrets and variables
```powershell
gh api -X PUT repos/ArhaanAli04/rag-study-assistant/environments/api-staging --silent
gh api -X PUT repos/ArhaanAli04/rag-study-assistant/environments/api-production --silent
gh secret set SMOKE_EMAIL --env api-staging
gh secret set SMOKE_PASSWORD --env api-staging
gh variable set API_URL --env api-staging --body https://rag-study-assistant-api-staging.onrender.com
gh variable set API_URL --env api-production --body https://rag-study-assistant-api.onrender.com
gh secret list --env api-staging
gh variable list --env api-staging
gh variable list --env api-production
```
(`gh secret set` asks for the value with a hidden prompt.)

**Paste back:** the three lists' output. The secret list shows names and dates only; the variable lists
show the two public API URLs.

### Step 3: production's deploy hook (before anything changes in Render)
1. Render → `rag-study-assistant-api` → **Settings** → **Deploy Hook**. Confirm a hook URL is shown.
   - If the section is missing on the free plan, **stop here**. Tell me, and nothing else changes:
     production stays on "After CI Checks Pass", and we rethink.
2. Copy the hook URL (don't paste it anywhere but the next prompt), then:
```powershell
gh secret set RENDER_DEPLOY_HOOK --env api-production
gh secret list --env api-production
```
3. Only now: Render → `rag-study-assistant-api` → **Settings** → **Auto-Deploy** → **Off** → Save.

**Paste back:**
- `Deploy Hook: present`;
- the `gh secret list` line for `RENDER_DEPLOY_HOOK` (name and date);
- `Auto-Deploy: Off`.

### Step 4: merge Day 22 (= the first staging smoke)
`/pre-commit`, `/ship commit` for the close-out, then `/ship merge`. CI on `develop` → Render deploys
staging → Render's Deployment `success` → Post-deploy's `staging smoke`. I read the run from here
(`gh run list --workflow post-deploy.yml --limit 3`).

**Paste back:** staging **Events**' newest line, short SHA and time (e.g.
`Deploy live for 1a2b3c4: Merge pull request #35 … 4:12 PM`).

### Step 5: break staging (the timeline's Verify)
1. Render → `rag-study-assistant-api-staging` → **Environment** → `STORAGE_BUCKET` →
   `rag-staging-broken` → **Save, rebuild, and deploy**. It's a public value; no secret is retyped.
2. Expect one of two outcomes; either is a pass:
   - the smoke fails at **`upload`** (HTTP 503, storage refused);
   - or the deploy itself fails, if the app checks the bucket at startup → "Render reported a failed
     deploy".
3. Either way an issue **"Post-deploy check failed: api-staging"** opens, and GitHub emails you about the
   failed run.

**Paste back:**
- staging Events' newest line (SHA and time);
- the subject line of GitHub's email or notification (e.g. `[ArhaanAli04/rag-study-assistant] Run failed:
  Post-deploy - develop (…)`), no link.

I check the run and the issue from here.

### Step 6: restore staging
1. **Environment** → `STORAGE_BUCKET` → `rag-staging` → **Save only** (not "Save, rebuild, and deploy").
2. **Manual Deploy** → **Deploy latest commit**. A manual deploy isn't gated by checks; the failed smoke
   is a failed check on `develop`'s commit.
3. Expect the smoke to pass and the issue to close with "Passed for commit …".

**Paste back:** staging Events' newest line. I check the run and that the issue is closed.

### Step 7: release v0.4.1 (Decision 5A)
No migration since v0.4.0, so no backup and no `rag_staging` step. Production's rollback target is
v0.4.0 (safe: same schema).
1. **Changelog** (a short branch from `develop`; I make the edit when you say so):
```powershell
git checkout develop
git pull
git checkout -b chore/release-v0.4.1
```
   - I change `## [Unreleased]` to `## [0.4.1] - <today>` and add an empty `## [Unreleased]` above it.
   - Then `/ship commit "chore - changelog: release v0.4.1"` and `/ship merge`. That merge deploys
     staging again and runs one more smoke.
   - Check what will be tagged: `cd backend; python -m scripts.changelog version ../CHANGELOG.md; cd ..`
     → `0.4.1`.
2. **Release PR** (merge commit, never `--delete-branch`):
```powershell
gh pr create --base master --head develop --title "release v0.4.1" --body "Release v0.4.1: post-deploy checks, release automation, rollback-safe startup. Notes: CHANGELOG.md."
gh pr checks <N> --watch
gh pr merge <N> --merge
```
3. **Watch the release** (it starts when CI on `master` finishes, ~3 min):
```powershell
gh run list --workflow release.yml --limit 1
gh run watch <run id>
```
   - Expect four green jobs: **version and tag** → **deploy to production** (`Render deploy dep-… started
     for <sha>`, then `health ok … commit <sha>`) → **GitHub Release** → **notify**.
   - Vercel deploys the frontend from `master` on its own.

**Paste back:**
- `gh run watch`'s final line;
- production **Events**' newest line (short SHA and time; it must be the release merge commit).

I check from here: tag `v0.4.1` on the merge commit, `gh release view v0.4.1`, production `/health`
`commit`, no open `deploy-check` issue.

**If `release.yml` doesn't start within ~5 minutes after CI passes on `master`:**
- Check first: `gh run list --workflow release.yml --limit 1` shows nothing new for the merge commit.
- The likely cause: GitHub didn't fire `workflow_run`. It fires only for a workflow file on the default
  branch, so this is the first release that has it there.

Then do the release by hand, in this order:
1. Render → `rag-study-assistant-api` → **Manual Deploy** → **Deploy a specific commit** → the release
   merge commit (the short SHA from `gh pr view <N> --json mergeCommit --jq .mergeCommit.oid`). Wait for
   Events to show **Deploy live** for it.
2. Tag it (annotated, on the fetched `origin/master` = the merge commit; no checkout):
```powershell
git fetch origin
git tag -a v0.4.1 origin/master -m "v0.4.1"
git push origin v0.4.1
```
3. Check production by hand:
```powershell
gh workflow run post-deploy.yml -f target=api-production
gh run list --workflow post-deploy.yml --limit 1
gh run watch <run id>
```
   The `health` line must show the merge commit's short SHA.

**Paste back:**
- production Events' newest line (short SHA and time; it must be the release merge commit);
- the `git push origin v0.4.1` result line (`* [new tag] v0.4.1 -> v0.4.1`);
- `gh run watch`'s final line.

The GitHub Release then doesn't exist; I'll find out why `release.yml` didn't start before the next
release. Don't re-run `release.yml` for v0.4.1 afterwards: it would find the tag on the same commit and
deploy that commit again. That is harmless, but it is a second production deploy.

**If step 7 fails:**
- **version and tag** failed: nothing deployed. Fix the changelog heading on `develop`, release again.
- **deploy to production** failed: production still runs v0.4.0 unless Events shows a new live deploy.
  If it's live and broken, roll back to v0.4.0 (`docs/runbooks/deploy.md`, Rollback; same schema).
  Otherwise fix the cause and `gh run rerun <run id> --failed`.
- **GitHub Release** failed: production is fine. `gh run rerun <run id> --failed`.

### Results so far

**Steps 1–3: done 2026-12-10** (owner; GitHub side checked from here on 2026-12-11).
- **Step 1:** smoke account registered on staging and logged in once (owner).
- **Step 2:** verified with `gh`.
  - Environments: `api-staging` and `api-production`, next to the integration-owned `develop -
    rag-study-assistant-api-staging`, `Preview` and `Production`.
  - `api-staging`: secrets `SMOKE_EMAIL` (18:32:38Z) and `SMOKE_PASSWORD` (18:32:59Z); variable `API_URL`
    = the staging URL (18:33:22Z).
  - `api-production`: variable `API_URL` = the production URL (18:33:56Z).
- **Step 3:**
  - Deploy Hook present on the free service (owner, dashboard).
  - Secret `RENDER_DEPLOY_HOOK` in `api-production` (18:36:55Z, verified with `gh`).
  - Then production **Auto-Deploy: Off** (owner, dashboard).
  - So production now deploys only through `release.yml`, or a manual deploy in the dashboard.

**Steps 4–7: done 2026-12-10 UTC (2026-12-11 IST), recorded at the start of Day 23** (a check can't be
recorded inside the commit it tests). Verified on GitHub with `gh` unless marked owner.
- **Step 4 — first staging smoke: PASSED.**
  - PR #35 merged into `develop` as `7c151ae`. CI green → Render staging deploy `in_progress` 18:56:22Z →
    `success` 18:57:38Z.
  - `post-deploy.yml` run 48622418025 (`deployment_status`): success. `health ok commit 7c151ae`, so
    `RENDER_GIT_COMMIT` does reach the Docker runtime (no build-arg fallback needed). Then login, cleanup,
    `upload ok 3061 ms status new, 1 chunk(s)`, `chat ok 10989 ms 194 chars, 2 source(s), codeword found`,
    delete, `SMOKE PASSED`.
  - Vercel's and the `in_progress` events produced skipped runs, as designed.
  - Owner: staging Events "Deploy live for 7c151ae", 12:33 AM IST.
- **Step 5 — break staging (the timeline's Verify): PASSED.**
  - `STORAGE_BUCKET=rag-staging-broken` → run at 19:03:48Z failed at `upload` with HTTP 503 (owner).
  - Issue #36 "Post-deploy check failed: api-staging" opened; the owner got the email "Run failed:
    Post-deploy - develop (7c151ae)".
- **Step 6 — restore: PASSED.**
  - Save only + Manual Deploy → run at 19:13:21Z success; #36 closed with "Passed for commit 7c151ae".
  - Owner: staging Events "Deploy live for 7c151ae", 12:43 AM IST.
- **Step 7 — release v0.4.1: PASSED, the first release through `release.yml`.**
  - PR #37 (changelog `[0.4.1] - 2026-12-11`) merged into `develop` as `067d83d`; its staging smoke was
    green (owner).
  - Release PR #38 `develop` → `master`, merge commit `f4bab39`. CI on `master` green → `release.yml` run
    48633118635, all 4 jobs success: "Tagged f4bab39 as v0.4.1"; "Render deploy dep-dcdg5m7b9u1s73bblf80
    started for f4bab39"; production `/health` reported `f4bab39` (re-checked live: full sha
    `f4bab39a1c4a…`); GitHub Release v0.4.1 published 19:53:41Z, not a draft.
  - 0 open `deploy-check` issues afterwards. The runbook fallback was not needed: `workflow_run` fired on
    `release.yml`'s first run on `master`.
- So production = **v0.4.1**, deployed by the deploy hook (Auto-Deploy Off since 2026-12-10).

## UI integration

All deliverables are **backend-only / ops — no user-visible change**:
- `/health`'s new `commit` field is read by the post-deploy workflow and by Render. The frontend never
  calls `/health` (`grep /health frontend/src` → no match).
- Workflows, the changelog and the runbook are repository / CI artifacts.
- Rollback-tolerant startup changes only what happens on a deploy.

No endpoint, status or user-facing field is added. A GitHub Release is the user-facing record of a
version, and it lives on GitHub, not in the app.

## Verification

- **Checkpoint 2:**
  - `python -m py_compile` on each changed file;
  - `python -m pytest backend/tests/test_migrations.py backend/tests/test_migration_policy.py -q` plus the
    `/health` test, then the whole suite (expected 475 → ~485);
  - `ruff check .`;
  - `docker compose build backend` + `up -d backend`: the dev container starts through `app.db.upgrade`
    (log line "at head").
- **Checkpoint 3:**
  - `test_smoke.py`;
  - the smoke script by hand against the **local** stack, with a local account and
    `WEB_SEARCH_ENABLED=false`: every step `ok`, nothing left in Documents or the sidebar;
  - `post-deploy.yml` is validated by its first real run (step 3). GitHub rejects a syntactically bad
    workflow on push, visible in `gh run list`.
- **Checkpoint 4:** the changelog parser is a function in the workflow's shell. I test it locally with
  Git Bash against the new `CHANGELOG.md`, and against a copy with a duplicated version (expect failure).
- **Timeline Verify** (checkpoint 5):
  - staging broken → `staging` job red at `upload`, issue opened;
  - restored → green, issue closed;
  - release → tag + Release + production `/health` commit match.
- No retrieval, prompt or cache change today, so no eval run.

## Risks & open questions

- **Render's deployment events might not cover every kind of deploy.** Day 21's list shows 4 deployments
  for `aa70f13`, so redeploys and env changes appear to create them. If step 4's env-change deploy
  creates none, the break test instead uses a commit to `develop` that passes CI but breaks at runtime.
  I'd propose it then.
- **`RENDER_GIT_COMMIT` on Docker at runtime:** documented, not yet observed. If staging reports
  `unknown` after step 3, the production job can't match a commit. Fallback: Render's build arg →
  `ENV` in the Dockerfile. Checked at step 3, before the release.
- **The environment job creates deployments of its own** (GitHub records one per job run in
  `api-staging` / `api-production`). They use `GITHUB_TOKEN`, so they can't re-trigger `deployment_status`.
  Harmless, just extra rows in the Deployments list.
- **No branch policy on the environments today.** For `deployment_status`, the job's ref is whatever
  Render sent (`develop`), and I haven't seen how a branch policy evaluates it. Only the owner and Render
  can create deployments, so the risk is low. Revisit if collaborators join.
- **Flakiness budget.**
  - The codeword assertion relies on the model repeating a token from the context. If it ever flakes, it
    drops to "sources include the file" + a non-empty answer, and the change is recorded.
  - Staging's free instance may still be warming when `success` arrives: `/health` gets 3 attempts with
    backoff before the smoke starts.
- **Gemini quota on staging's own project:** about 6 calls per smoke run (1–2 embeddings for the PDF, up
  to 3 for the query, topic tag, answer). Only on staging deploys.
- **The tolerant startup accepts any unknown revision**, including a feature branch's migration applied
  to `rag_staging` by hand. Mitigation: the WARNING names both revisions, and staging only ever runs
  `develop`.
- **v0.4.0 stays strict.** Rolling back from v0.4.1 to v0.4.0 works (no migration between them).
  Rolling back past a migration works only to v0.4.1 or later.
- **`release.yml` needs `master` to hold it** (`workflow_run` fires from the default branch only), so its
  first run is the release that introduces it. Its bugs show up on `master`; the fix is a hotfix PR.
  Mitigation: the local parser test (checkpoint 4) and the skip/fail rules make a bad run fail without
  tagging.
- **Day 21 open items unchanged**: B15 with B11 / B12; `doc_version` per user (CO5); the semantic-cache
  scope miss in the log; `manifest.json` on previews; staging's S3 key also reaches `rag-prod`.

## Outcome

Written 2026-12-11, before the merge. Checkpoints 1–4 are committed on `feature/day22-release-automation`
(draft PR #35, CI green on every commit), and owner runbook steps 1–3 are done. Steps 4–7 (the first
real staging smoke, the break / restore Verify and release v0.4.1) run after this close-out is committed.
Their results are recorded at the start of Day 23, like Day 21's step 7.

Decisions as approved: 1A, 2B, 3A, 4A, 5A, with the owner's three approval changes (names `api-staging`
/ `api-production`, strict event filtering, a wider migration policy). Plus design A at checkpoint 4,
with five refinements.

### Timeline bullets, as delivered
| Bullet | Result |
|---|---|
| `post-deploy.yml`: staging smoke after a staging deploy | **Done.** Triggered by Render's own deploy events. Locally against a real backend (web search off): `SMOKE PASSED` twice (login → upload → chat with the codeword → cleanup). First real run at step 4 (recorded Day 23): `SMOKE PASSED` on staging for `7c151ae` (upload 3.1 s, chat 11.0 s) |
| `post-deploy.yml`: production `/health` only | **Moved into `release.yml`**: after the deploy hook it waits for `/health` to report the released commit. `post-deploy.yml` keeps a manual production check |
| Release workflow: tag + GitHub Release with generated notes; `CHANGELOG.md` | **Built.** Order: tag → deploy → verify → Release. First run at step 7 (v0.4.1); `CHANGELOG.md` created with entries back to v0.1.0 |
| `docs/runbooks/deploy.md`: rollback, backward-compatible migrations | **Written, and rollback made possible.** The previous image now starts on a newer schema with a warning; a test enforces expand/contract. Before Day 22, Rollback across a migration crash-looped and left the broken release live |
| Verify: break staging → the job fails and notifies | **Done (steps 5–6, recorded Day 23):** broken bucket → smoke failed at `upload` (503), issue #36 opened + email; restored → green, #36 closed |
| GitHub environments (from Day 21) | **Done**: `api-staging` (smoke secrets, URL), `api-production` (deploy hook, URL) |

### Changes from the plan
- **Production deploys through `release.yml`**, with Render Auto-Deploy Off.
  - The owner asked which checks "After CI Checks Pass" waits for. Render's docs: *all* checks on the
    commit, and any failure blocks the deploy (render.com/docs/deploys).
  - Every Actions run on `master`'s commit is such a check, so the planned `workflow_run` production
    job could have waited for a deploy that was waiting for it.
  - The deploy hook is called with `?ref=<exact commit>` (render.com/docs/deploy-hooks).
  - Details in "Design change at checkpoint 4".
- **The GitHub Release is published after the deploy is verified**, not before it, so a notes failure
  never blocks a deploy (owner refinement 2).
- **The changelog parser is a tested Python script** (`backend/scripts/changelog.py`), not shell inside
  the workflow. It refuses a malformed release heading rather than tagging an older version.
- **One shared issue script** (`.github/scripts/deploy-check-issue.sh`) for both workflows. It matches the
  exact title, so the staging, production and release issues never close each other.
- **The smoke waits by polling, not retrying.** `/health` is polled every 10 s, up to `--wait` seconds
  (180 on staging, 1200 after a release), instead of the brief's "3 attempts with backoff".
  - It waits for the expected commit, not just a 200, so the old release still answering can't pass.
- **The startup check was renamed** from `assert_schema_at_head` to `check_schema_at_startup`: it no
  longer insists on head.
- **A runbook fallback**, added at the owner's request: if `release.yml` doesn't start within ~5 min,
  deploy that commit by hand in Render, tag it by hand, then run the manual production check.

### Files changed
| File | Change |
|---|---|
| `backend/app/db/migrations.py` | `SchemaState` (at head / behind / ahead), `schema_status`, `is_known_revision` (exact id; a prefix doesn't count), `check_schema_at_startup` (behind → refuse; ahead → WARNING and start) |
| `backend/app/db/upgrade.py` (new) | `python -m app.db.upgrade`: `alembic upgrade head`, except on a newer schema (log, exit 0) |
| `backend/app/main.py` | the lifespan calls `check_schema_at_startup` and logs the state |
| `backend/app/core/config.py`, `.env.example` | `RENDER_GIT_COMMIT` (set by Render, empty elsewhere) |
| `backend/app/api/routes/health.py` | `{"status": "ok", "commit": <sha or "unknown">}` |
| `Dockerfile`, `docker-compose.override.yml` | CMD / dev command: `python -m app.db.upgrade && exec uvicorn …` |
| `backend/scripts/smoke.py` (new) | the post-deploy smoke: full (staging) or `--health-only` (production) |
| `backend/scripts/changelog.py` (new) | version / previous / notes from `CHANGELOG.md`, strict |
| `.github/workflows/post-deploy.yml` (new) | staging smoke on Render's `deployment_status`; manual checks; `notify` |
| `.github/workflows/release.yml` (new) | tag → deploy hook (exact commit) → `/health` → GitHub Release → `notify`; `concurrency: release` |
| `.github/scripts/deploy-check-issue.sh` (new) | open / comment / close the `deploy-check` issues |
| `CHANGELOG.md` (new) | `[Unreleased]` (Day 22) + v0.1.0 … v0.4.0 from the tags and briefs |
| `docs/runbooks/deploy.md` (new) | environments, staging and production paths, why `release.yml`, failing checks, rollback, expand/contract, commands |
| `backend/tests/test_migrations.py` | + 5 tests (ahead starts with a warning, older refused, prefix not known, upgrade tool skips ahead, empty → head) |
| `backend/tests/test_migration_policy.py` (new) | 15 tests: revisions after `c9988b86e73e` may only expand unless marked `# contract:` |
| `backend/tests/test_smoke.py` (new) | 15 tests on a fake API (`httpx.MockTransport`) + the app's own PDF parser |
| `backend/tests/test_changelog.py` (new) | 10 tests, including the repo's own changelog |
| `backend/tests/test_api_smoke.py` | `/health` with and without a commit |
| `CLAUDE.md` | Current Status (step 7 of Day 21, Render hours, Deploys, close-out), structure, Tech Stack Deploy row, git flow (release, hotfix, migrations), Key Commands, skills line, the renamed function |
| `docs/architecture/layout.md` | the renamed function |
| `docs/briefs/day21.md` | step 7 result (owner's note 1) |
| `docs/briefs/day22.md` | this brief |
| `docs/posts/09-launch-recap.md` | the Day 22 line |
| `docs/posts/README.md`, posts 01–03, 8 templates | the owner's post-card work, carried in the first commit (owner's note 2) |

### Checks
| Check | Result |
|---|---|
| Backend suite (venv, `rag_test`) | **475 → 521**, all passing (+1 `/health`, +5 migrations, +15 policy, +15 smoke, +10 changelog) |
| `ruff check .` | clean at every checkpoint |
| CI on PR #35 | green on `6ab6e82`, `8fc0eaf`, `e223ea1`, `77ad83d` (backend 2m01s–2m25s, frontend 1m14s–1m26s, docker 30s–2m57s) |
| Image as deployed | base compose file only: the CMD was the image's own; `app.db.upgrade: Schema at head (c9988b86e73e): nothing to migrate` → `Uvicorn running`; `/health` 200 |
| Local smoke (venv backend, web search off) | `SMOKE PASSED` twice; chat step 70.6 s on the first run, 4.2 s on the second (below) |
| `pip install httpx -c requirements.txt` | resolves exactly the lock's versions (httpx 0.28.1, httpcore 1.0.9, …) |
| Tag logic, locally | the changelog still at 0.4.0 → refused ("already tagged on b3fe40e, not on e223ea1; nothing deployed"); the real v0.4.0 commit → re-run path |
| Post-deploy on GitHub | 2 runs from Vercel preview events: all jobs `skipped`, run `skipped` (owner change 2) |
| Owner steps 1–3 | environments, secret names and variables verified with `gh`; Deploy Hook and Auto-Deploy Off from the owner |

### UI integration
| Backend change | Frontend file | What the user sees |
|---|---|---|
| `/health` → `commit` | none (`/health` has no frontend caller) | nothing: read by `post-deploy.yml`, `release.yml` and Render. Backend-only by design (brief, UI integration) |
| Rollback-tolerant startup | none | nothing; it changes only what happens on a deploy |
| Workflows, changelog, runbook | none | the GitHub Release page per version, on GitHub |

### Deferred, dropped, open
- **Recorded on Day 23 (were pending):**
  - owner steps 4–7 all passed: first staging smoke, break / restore staging (the timeline's Verify),
    release v0.4.1 through `release.yml` (details in "Results so far");
  - `RENDER_GIT_COMMIT` reaches the Docker runtime (step 4's `health ok commit 7c151ae`), so the build-arg
    fallback isn't needed.
- **The 70 s chat.** The first local smoke's chat step spent 66 s with nothing logged before the
  topic-tag line, so inside the turn's first Gemini call (semantic-cache embedding or topic tagging).
  The second run took 4.2 s. Not investigated further. The smoke allows 120 s per request, so one such
  stall doesn't fail staging.
- **No branch policy on the environments** (Risks). Revisit if collaborators join.
- **Open from Day 21, unchanged:** B15 with B11 / B12; `doc_version` per user (CO5); the semantic-cache
  scope miss in the log; `manifest.json` on previews; staging's S3 key also reaches `rag-prod`.
- **Next Render hours look:** Dec 15 (2.15 / 750 h on Dec 9).

### Numbers for the tracker
No tracker ID today. For the record:
- backend suite 475 → 521;
- Render free hours 2.15 / 750 h, pipeline minutes 5 / 500 (Dec 9);
- local smoke chat step 70.6 s / 4.2 s (n = 2).

### Lessons
- **"After CI Checks Pass" means all checks, and your own post-merge workflows are checks.** A
  verification job that waits for a deploy can't also be something the deploy waits for. So the
  workflow that verifies a deploy should also be the one that triggers it.
- **A rollback button is only as good as the old code's tolerance of the new schema.** Strict "exactly
  head" checks are right for a forward deploy and wrong for a rollback, and Render keeps the broken
  release live when the rollback fails to start. Expand/contract plus a test is what makes "migrations
  stay backward compatible" true rather than hoped.
- **A smoke must be unique per run and clean up at the start, not only at the end.** Without the codeword,
  an identical re-upload is `unchanged` (never re-indexed) and the repeated question is a cache hit, so
  the smoke would test nothing.
