# Deploy runbook

How a change reaches staging and production, what checks it, and what to do when something breaks.
Written on Day 22 (`docs/briefs/day22.md`); the setup of staging is in `docs/briefs/day21.md`.
PowerShell from the repo root. Never print a URL that carries a key, a token or a password.

## The environments

| | Staging | Production |
|---|---|---|
| Render service | `rag-study-assistant-api-staging` (`render.yaml`) | `rag-study-assistant-api` (dashboard-managed) |
| Deploys | `develop`, automatically, after CI ("After CI Checks Pass") | `master`, only through `release.yml` (Render's deploy hook). Render's Auto-Deploy is **Off** |
| Data | `rag_staging`, bucket `rag-staging`, Redis DB 2/3 | `rag`, bucket `rag-prod`, Redis DB 0 |
| Checked by | `post-deploy.yml`, job `staging smoke`: login, upload, one chat, clean up | `release.yml`, job `deploy`: `/health` reports the released commit |
| GitHub environment | `api-staging`: secrets `SMOKE_EMAIL`, `SMOKE_PASSWORD`; variable `API_URL` | `api-production`: secret `RENDER_DEPLOY_HOOK`; variable `API_URL` |

GitHub environment names are case-insensitive. Vercel owns `Preview` and `Production`, and Render owns
`develop - rag-study-assistant-api-staging`, so ours are `api-staging` and `api-production`.

## A change to staging

1. A day's PR is merged into `develop`.
2. CI runs on `develop`'s new commit. Render deploys staging once **every** check on that commit has passed.
3. Render reports the deploy to GitHub as a Deployment. On `success`, `post-deploy.yml` runs the smoke
   (`backend/scripts/smoke.py`):
   - `/health` must report the deployed commit and `"tracing": "on"` (Day 24, `--expect-tracing on`);
   - log in as the smoke account;
   - remove leftovers of an earlier run;
   - upload a one-page PDF holding a random codeword;
   - ask for the codeword in a new streamed chat;
   - check the frames, the sources and the answer;
   - delete the chat and the document.
4. On a failed deploy (`failure` / `error`) or a failed smoke, an issue **"Post-deploy check failed:
   api-staging"** opens (label `deploy-check`). The next passing smoke closes it.

Look at it: `gh run list --workflow post-deploy.yml --limit 5`, and `gh run view <id> --log` for a run.
Every step prints one line (`upload ok 830 ms status new, 1 chunk(s)` or `SMOKE FAILED at upload: HTTP 503`).

## A release to production

1. **Release PR** (`develop` → `master`, merge commit, never squash): its last commit on `develop` turns
   `## [Unreleased]` in `CHANGELOG.md` into `## [X.Y.Z] - YYYY-MM-DD`. MINOR for a timeline release,
   PATCH for a hotfix.
2. Merge it. CI runs on `master`'s merge commit.
3. When CI succeeds, `release.yml` runs, in this order:
   1. **version and tag**: tags the commit `vX.Y.Z` from `CHANGELOG.md`. If that version is already
      tagged on another commit, it stops here and **nothing deploys** (fix: bump the changelog, merge
      again). A re-run on the same commit continues.
   2. **deploy to production**: calls Render's deploy hook with `?ref=<that commit>` (Render deploys that
      exact commit, not "the latest on master"), then waits up to 20 minutes for `/health` to report it,
      with `"tracing": "off"` until v0.5.0 (Day 24, `--expect-tracing off`; see Tracing below).
   3. **GitHub Release**: the changelog section plus GitHub's list of merged PRs since the previous tag.
      Published only after the deploy is verified, so a notes problem never blocks a deploy.
   4. **notify**: issues "Post-deploy check failed: api-production" (deploy) and "Release failed:
      master" (tag, notes). A later passing run closes them.
4. Vercel deploys the frontend from `master` on its own, as before.

Look at it: `gh run list --workflow release.yml --limit 3`, `gh release view vX.Y.Z`,
`gh workflow run post-deploy.yml -f target=api-production` (what is live now).

### Why production deploys through `release.yml`, not "After CI Checks Pass"

Render's "After CI Checks Pass" waits for **all** checks on a commit:
> "Render waits for a new commit's CI checks to complete before triggering a deploy. If *all* checks
> pass, Render proceeds with the deploy." … Render does not deploy if "at least one CI check fails".
> (render.com/docs/deploys, "Integrating with CI")

Checks come from GitHub Actions and other apps on the checks API, with no exception for checks that
branch protection doesn't require. A pending check has no documented timeout, and it isn't documented
whether checks that attach to the commit after CI finishes count.

Every GitHub Actions run on `master`'s commit is a check on that commit. That includes a `workflow_run`
run started by CI. A job that **waits for the deploy** would then be a check that the deploy **waits
for**. The job times out, its check fails, and production never deploys. A failing tagging step would
also block the deploy.

So production's Auto-Deploy is **Off**, and `release.yml` triggers the deploy itself, after CI succeeded:
- "Production deploys only after CI passes" still holds;
- nothing Render waits for can depend on the deploy.

Render's deploy hook accepts the commit:
> "You can specify a commit SHA to deploy by appending the `ref` query parameter to your deploy hook URL."
> (render.com/docs/deploy-hooks)

The hook URL is a secret ("Your deploy hook URL is a secret!"). It lives only in `api-production`; the
workflow never echoes it and runs `curl -fsS` without `-v`. If it leaks: Render → production → Settings
→ Deploy Hook → **Regenerate hook**, then replace the secret.

Staging keeps "After CI Checks Pass": its checker is triggered by Render's own deploy event, after the
deploy, so nothing it waits for depends on it.

## When a check fails

**"Post-deploy check failed: api-staging"**
1. Open the run linked in the issue. The failing step is named: `health`, `login`, `cleanup`, `upload`,
   `chat` or `delete`.
2. Typical causes:
   - `health`: the deploy didn't finish, or the old commit is still answering;
   - `health` "tracing is off, expected on": staging runs without its Langfuse keys (blank after a
     Blueprint sync, or the client failed to build: search the log for `Tracing`). Re-enter the keys,
     Save and deploy (Tracing, below);
   - `login`: the smoke account or its secrets changed;
   - `upload` 503: storage; `upload` 502: Gemini embeddings;
   - `chat`: an error frame, the PDF not cited, or the codeword missing (retrieval or generation).
3. Fix it on a branch → PR → `develop`. The next deploy's smoke closes the issue.
4. To re-check what is live without a deploy: `gh workflow run post-deploy.yml -f target=api-staging`.
   A manual run that passes also closes the issue.

**"Post-deploy check failed: api-production"**
- The deploy never reported the commit. Check Render → production → Events and the deploy log.
- If the previous release is still live and fine, you have time: fix forward.
- If production is broken, roll back (below).

**"Release failed: master"**
- The tag step refused (no version bump; nothing deployed) or the notes step failed (the deploy is done).
- Bump the changelog and merge again, or re-run the failed job: `gh run rerun <run id> --failed`.

**A failed smoke leaves a failed check on `develop`'s commit.** If you then redeploy staging after a
settings change, Render may refuse it because of that check (not documented either way). Use **Manual
Deploy → Deploy latest commit**: a manual deploy isn't gated by checks.

## Rollback (production)

When: production is broken by a release, and a fix will take longer than a rollback.

1. Render → `rag-study-assistant-api` → **Events** → the previous **Deploy live** for the last good
   commit → **Rollback**.
   - A rollback reuses that deploy's image **and its environment variables** (render.com/docs/rollbacks),
     so variables changed since then are rolled back too.
   - Render then turns Auto-Deploy off. It is **already off**, so there is nothing to re-enable. The
     next release still deploys through `release.yml`.
2. Check it: `gh workflow run post-deploy.yml -f target=api-production`, then look at the run's
   `commit` line; it must be the good commit.
3. Fix forward:
   - `hotfix/<slug>` from `master`;
   - a PATCH entry in `CHANGELOG.md`;
   - PR into `master` → `release.yml` tags, deploys and verifies it;
   - then a PR `master` → `develop`.

**Across a migration.** The rolled-back image starts on the newer schema because:
- `python -m app.db.upgrade` leaves a schema newer than the code alone (a warning, exit 0);
- the app's startup check (`check_schema_at_startup`) accepts it with a warning.

That works only when:
1. **The image you roll back to is v0.4.1 or later.** v0.4.0 and older refuse any newer schema
   ("Can't locate revision"), and Render keeps the broken release live. Before v0.4.1, a rollback across
   a migration is not possible: fix forward.
2. **The newer migration is backward compatible** (next section). Otherwise the old code fails on the new
   schema, in requests instead of at startup.

**Last resort, data:**
- `alembic downgrade` destroys what was written since: the projects downgrade drops every `project_id`.
  It is not the rollback plan.
- To recover data, restore the dump taken before the release (`pg_restore --clean --schema=rag`; the
  backup step and its working PowerShell form are in `docs/briefs/day20.md`, "Release runbook v0.4.0",
  step 1).
- Take that dump before every release that has a migration.

## Migrations stay backward compatible for one release (expand/contract)

After a rollback, the previous release runs on the newer schema. So a revision's `upgrade()` may only
**expand**:
- new tables, new indexes;
- new columns that are nullable or have a `server_default`;
- relaxing a constraint (`nullable=True`).

These **contract** and break the previous release. They wait one release, until no running release uses
the old shape:
- `drop_table`, `drop_column`;
- renames (`rename_table`, `alter_column(new_column_name=…)`);
- `add_column` with `nullable=False` and no `server_default` (the old code's INSERTs omit the column);
- `alter_column(…, nullable=False)`.

`backend/tests/test_migration_policy.py` fails on any of these in a revision newer than `c9988b86e73e`
(head at v0.4.0), unless the call carries `# contract: <why it is safe now>` on its line or the line
above. A typical change takes two releases:
1. Release N adds the new column (nullable), writes both shapes, backfills.
2. Release N+1 reads only the new shape, then drops the old column with `# contract:`.

`op.execute()` with raw SQL isn't inspected: review it by hand against the same rules.

## Owner setup (once)

Done in `docs/briefs/day22.md`, "Owner runbook".
- Staging smoke account, environments, secrets and variables.
- Production's deploy hook secret.
- Production Auto-Deploy → Off, set **after** the hook secret exists.

## Tracing (Langfuse, Day 23)

One Langfuse Cloud project per environment (EU region), each with its own key pair: `rag-dev` (the
repo-root `.env`), `rag-staging` and `rag-prod` (Render). Without keys the app doesn't trace at all.
What a trace contains, and how secrets and user data are kept out: `docs/briefs/day23.md`, "What goes
to Langfuse".

**Staging** (since Day 23): `render.yaml` sets `LANGFUSE_HOST`, `LANGFUSE_ENVIRONMENT=staging` and
`LANGFUSE_CAPTURE_CONTENT=true`. The two keys are `sync: false`, typed into the dashboard.

**A new `sync: false` variable arrives EMPTY on an existing service** (seen on Day 23). When a merge adds
one to `render.yaml`, the Blueprint sync creates it on the running service with an empty value, and that
overwrites a value typed in beforehand. Day 23's keys, entered before the merge, were blank after the
sync deploy. Staging started with "Tracing off (no Langfuse keys)", and the smoke still passed, because
both keys empty is a valid "off". So, for any new `sync: false` variable:
1. Merge, and let the sync deploy finish.
2. Dashboard → the service → Environment: the variable is listed but empty. Type its value, then **Save
   and deploy**.
3. Check the startup log line that proves the value arrived. For Langfuse:
   `Tracing to Langfuse: environment staging, content on`.

Never set the value before the sync and assume it survived.

**Production: add these at the v0.5.0 release (Day 32)**, before the release PR is merged.
Dashboard → `rag-study-assistant-api` → Environment, then **Save only**: no deploy, because Auto-Deploy
is Off and `release.yml` deploys the release.

| Variable | Value |
|---|---|
| `LANGFUSE_PUBLIC_KEY` | `rag-prod`'s public key, typed into the form |
| `LANGFUSE_SECRET_KEY` | `rag-prod`'s secret key, typed into the form |
| `LANGFUSE_HOST` | `https://cloud.langfuse.com` |
| `LANGFUSE_ENVIRONMENT` | `production` |
| `LANGFUSE_CAPTURE_CONTENT` | `false`, written explicitly (also the code's default) until the owner decides otherwise |

v0.5.0 checklist:
- [ ] `rag-prod`'s API keys created (Langfuse → `rag-prod` → Settings → API Keys).
- [ ] The five variables above set on production, Save only.
- [ ] **Decide content capture for production.** `false` sends ids, scores, counts and timings only.
      `true` adds the question, the passages, the prompt and the answer (masked, bounded). Record the
      decision in the v0.5.0 brief.
- [ ] After the release: production's startup log shows `Tracing to Langfuse: environment production,
      content off`. Production isn't in `render.yaml`, so no Blueprint sync can blank its variables (see
      Staging above), but a value that didn't save fails just as silently: both keys empty means
      tracing off, and startup succeeds.
- [ ] **In the release PR, flip the tracing check** (Day 24). The expected value lives only in the two
      workflow files; `backend/scripts/smoke.py` has no rule of its own (it compares `/health` with whatever
      `--expect-tracing` it is given, and without the flag it checks nothing). Every place to change:
      1. `.github/workflows/release.yml`, step "Wait for the release on /health": `--expect-tracing off` → `on`;
      2. `.github/workflows/post-deploy.yml`, job `production health`: add `--expect-tracing on`;
      3. both files' comments that say "until v0.5.0".
      Otherwise the release fails its own `/health` check the moment production is traced.
      (`grep -rn "expect-tracing" .github backend/scripts` lists them; the tests in `test_smoke.py` pass
      either value explicitly and need no change.)
- [ ] Langfuse → `rag-prod` → Settings → Models: confirm Langfuse's built-in `gemini-3.5-flash-lite`
      definition (maintained by Langfuse, pattern `(?i)^(google(ai)?/)?(gemini-3.5-flash-lite)$`) covers the
      four usage keys `input`, `input_cached_tokens`, `output`, `output_reasoning_tokens` (on 2026-12-14:
      $0.30 / $0.03 / $2.50 per 1M, reasoning at the output price). No custom entry is needed while it does;
      without a matching definition production traces show usage but no cost.
- [ ] Then `gh workflow run post-deploy.yml -f target=api-production`, one chat on production, and its
      trace in `rag-prod`.

**Token usage** (Day 24): every generation span (the chat answer, topic tagging, concept extraction)
carries Gemini's token counts as Langfuse usage, in exclusive buckets: `input` (prompt minus cached),
`input_cached_tokens`, `output`, `output_reasoning_tokens` (thinking). Langfuse sums them into `total`. A
call whose usage never arrived (a stream that failed or was closed by a disconnect, a response without
counts) has no usage and metadata `usage: unknown`, never zeros. Quizzes aren't traced: their counts are
only in the log (`Gemini usage quiz (…)`, logger `rag_assistant.usage`, counts only). Cost needs a model
definition in each Langfuse project that prices exactly these four keys (Decision 3A, docs/briefs/day24.md;
Langfuse's built-in `gemini-3.5-flash-lite` definition does, checked 2026-12-14);
costs are notional (the free tier costs $0).

**`/health` reports the tracer** (Day 24): `{"status", "commit", "tracing": "on"|"off"}`. `on` means the
process runs a working Langfuse client, not just that the keys are set: keys whose client failed to build
report `off`. Checked by the smoke's `--expect-tracing`: staging `on` (`post-deploy.yml`), production
`off` until v0.5.0 (`release.yml`). Production's manual check (`post-deploy.yml`, `production health`)
passes no expectation until then, because v0.4.1's `/health` has no `tracing` field.

Check the keys of the environment you're in, without printing them:
`cd backend; python -m scripts.langfuse_check` (add `--last-trace` for the newest trace's span tree).

## Commands

```powershell
gh run list --workflow post-deploy.yml --limit 5      # staging smokes (and skipped Vercel events)
gh run list --workflow release.yml --limit 3          # releases
gh run view <run id> --log                            # one run's output
gh run rerun <run id> --failed                        # re-run failed jobs (a release re-run deploys the same commit again)
gh workflow run post-deploy.yml -f target=api-staging     # smoke what staging runs now
gh workflow run post-deploy.yml -f target=api-production  # /health of production now (any commit)
gh issue list --label deploy-check                    # open deploy problems
gh release list --limit 5
cd backend; python -m scripts.langfuse_check --last-trace   # Langfuse keys + newest trace (names, types, ms only)
```
