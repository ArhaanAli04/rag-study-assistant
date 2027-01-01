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
- [ ] **Prompts in `rag-prod`** (Day 25, Prompts below): before the release PR merges, sync the release's
      repo copies with `rag-prod`'s keys (`python -m scripts.sync_prompts`, then `--apply`). Without it
      production serves the repo copies and logs one "not synced yet" warning per prompt: harmless, but
      no generation is linked to a version.
- [ ] **Weekly golden run** (Day 27): "Weekly run: owner setup" under Evals in CI below, before the release PR
      merges, including the decision about the course files.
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

## Prompts (Langfuse prompt management, Day 25)

Five managed prompts in use, plus `passage-reranker`, which the app neither uses nor fetches while
`RERANK_ENABLED` is false (a sync lists it as "to push"; pushing it does no harm): `chat-answer` (the system instruction, with the grounding directives, answer modes
and closing line in its config), `topic-classifier`, `concept-extractor`, `quiz`, `quiz-project-rules`.
Every service reads the version labelled `production` in its own project (`LANGFUSE_PROMPT_LABEL`, default
`production`; no deployed service sets it). Fetches run in the background, never on a request; a prompt is
refreshed once it is older than `LANGFUSE_PROMPT_CACHE_TTL` (60 s). Prompt fetches are not Langfuse units
and have no rate limit (docs/briefs/day25.md, Risks).

### Governance
- **The repo copy is the source of truth**: `backend/app/generation/prompt_specs.py`, reviewed in a PR
  like code. Langfuse holds copies of it.
- **Only `scripts/sync_prompts.py` sets `production`.** It pushes committed text only (it refuses
  uncommitted changes to the prompt module), creates one new version per changed prompt, and prints the
  prompt, the version and the git commit; each version's commit message names that commit.
- **The Langfuse UI is for experiments**: a version edited there gets another label (e.g. `experiment`),
  read only by a dev shell that sets `LANGFUSE_PROMPT_LABEL`. Never move `production` in the UI.
- **A prompt change that reaches production must have passed the generation eval**, as on Day 24: the
  `before-…` / `after-…` runs on the eval project, judged, with the numbers in the PR. The eval always
  renders the repo copies and records `prompt chat-answer version repo` in its results, so the result
  belongs to the commit.

### Changing a prompt
1. Edit `prompt_specs.py` on a feature branch. `tests/test_prompts.py` checks each prompt's contract
   (the strings code depends on: the strict refusal, `NOT_COVERED`, the concept-map JSON keys, the quiz
   line format, the variables) and pins the rendered text (`tests/samples/prompts_frozen_day24.json`:
   update it on purpose, in the same PR, when the wording changes).
2. Run the generation eval before and after; numbers in the PR.
3. Merge into `develop`. Then sync `rag-staging` (commands below) and check one staging chat's trace links
   the new version.
4. At the release, sync `rag-prod` (v0.5.0 checklist above; every release after it).

Sync the project whose keys the shell has. **`rag-dev`** (keys in `.env`), from the repo root:
```powershell
cd backend
python -m scripts.sync_prompts
python -m scripts.sync_prompts --apply
cd ..
```
**`rag-staging` / `rag-prod`**: their keys never go into `.env`. Type them into hidden prompts for this
shell only (real environment variables win over `.env`), then remove them:
```powershell
$pk = Read-Host "rag-staging PUBLIC key (pk-lf-...)"
$sk = Read-Host "rag-staging SECRET key (sk-lf-...)" -AsSecureString
$env:LANGFUSE_PUBLIC_KEY = $pk
$env:LANGFUSE_SECRET_KEY = [System.Net.NetworkCredential]::new("", $sk).Password
$env:LANGFUSE_ENVIRONMENT = "staging"
Remove-Variable pk, sk
cd backend
python -m scripts.sync_prompts
python -m scripts.sync_prompts --apply
cd ..
Remove-Item Env:LANGFUSE_PUBLIC_KEY, Env:LANGFUSE_SECRET_KEY, Env:LANGFUSE_ENVIRONMENT
```
The first line of the output names the project (`Langfuse project rag-staging …`): stop if it isn't the
one you meant.

### Rolling back a prompt
- Normal: revert the commit, merge, sync. The sync creates a new version equal to the old text.
- Emergency (a bad wording live, no time for a PR): in the Langfuse UI move `production` back to the
  previous version. Every instance serves it within the TTL (60 s) plus one refresh. Record it in the
  next brief, and bring the repo back in line (revert + sync) the same day: until then the app logs
  "differs from the repo copy" once per version.

### What the logs mean
- `Prompt X has no version labelled production in this Langfuse project (not synced yet …)`: once per
  prompt per outage; the repo copy is served. Run the sync for that project.
- `Prompt X has no version labelled <other label> … (add the label to a version in the Langfuse UI, or
  unset LANGFUSE_PROMPT_LABEL)`: a dev shell reads an experiment label that this prompt doesn't carry;
  expected for every prompt you aren't experimenting on (the sync only ever sets `production`).
- `Prompt X could not be fetched from Langfuse (error)`: network / auth / Langfuse down; the last good
  version (or the repo copy) is served; Langfuse is asked again after 60 s.
- `Prompt X version N … breaks its contract, serving the repo copy: <problems>`: someone edited a version
  that drops something code depends on; once per version. Fix the version or move the label back.
- `Prompt X version N … differs from the repo copy`: what is served isn't what the repo holds (synced
  from another commit, or edited in the UI). Expected for an `experiment` label; on `production` it means
  the governance rule was bypassed or a sync is missing.
- Each generation span records `prompt_name`, `prompt_version` (`repo` for a repo copy) and
  `prompt_source`; a Langfuse version is also linked (`langfuse_check --last-trace` prints
  `| prompt chat-answer v3`).

## Logs (JSON, Day 25)

The Docker image sets `LOG_FORMAT=json` (Render staging and production, compose): one object per line,
`{"ts", "level", "logger", "message", "request_id", "trace_id"}` plus `exc_type` for an exception (its
class only: never the traceback). The venv keeps text: `… - [request_id] [trace_id] - message`. G8
redaction runs first: JWTs, `*token=` parameters and emails are replaced in both formats.

- `request_id` is the response's `X-Request-ID` header (the client's, if it sent a safe one); `-` outside a
  request. `trace_id` is the Langfuse trace of that request, from the moment it opens (so a route's first
  line can show `-`); `-` when the request has no trace or tracing is off.
- **From a log line to its trace**: Langfuse → the environment's project → Traces → search the
  `trace_id`.
- **From a trace to its log lines**: the trace's metadata has `request_id`; search it in Render → the
  service → Logs.

## Dashboards (Langfuse, Day 25)

One dashboard named **Operations** per project (`rag-dev` built 2026-12-15; `rag-staging` after the Day 25
merge; `rag-prod` at v0.5.0). `rag-dev`'s was built with Langfuse's assistant (Halo), one sentence per
widget, plus the error-rate widget by hand. Langfuse Cloud's dashboards run on its v4 data model: widgets
query **observations** (a trace's latency is its root observation's; "count traces" is `uniq(trace_id)`),
and new widgets can no longer use the old Traces view. Costs are notional: Gemini's free tier costs $0, the
numbers are what the tokens would cost at paid-tier prices.

**The widget definitions are in the repo**, exported from `rag-dev` (`$langfuseWidget`, version 2; no project
ids, URLs or keys): `docs/runbooks/dashboards/`. To build the dashboard in another project: Langfuse → that
project → Dashboards → New dashboard `Operations`, then **drop each file onto the dashboard** (Langfuse:
"To import a widget or dashboard JSON file exported from Langfuse, drop it onto a dashboard."). The files
are also the exact spec if an import fails. A widget changed in the UI is exported again into the same
file, in the same PR as anything that depends on it.

| Widget (title) | File | Query (observations) | Measure, chart | How to read it |
|---|---|---|---|---|
| Chat trace latency (p50 / p95) | `chat-trace-latency.json` | trace name `chat`, root observation | latency p50, p95 per day; line | a turn's whole time, retrieval through the last token |
| Time to first token (p50 / p95) – generation | `ttft.json` | name `generation` | time to first token p50, p95 per day; line | what the student waits before text appears |
| Chat error rate (%) | `chat-error-rate.json` | A = name `chat`, root; B = A + level `ERROR` | `B.count / A.count * 100` per day; line | **the error rate per chat turn** (a failed turn ends its root `chat` span ERROR, Day 23; a refusal is WARNING, not counted). **Empty = no errors**: on a day without a failed turn query B returns no rows, so the formula has no value and the line is blank, not 0 |
| Chat observations by level per day | `chat-observations-by-level.json` | trace name `chat`, level not DEBUG | count by `level` per day; stacked bars | **span health, not an error rate**: a turn has 13–20 observations, and one failed turn adds ERROR on both its `generation` and its root. Use it to see *where* errors and warnings sit |
| Generation cost per day | `generation-cost-per-day.json` | type `GENERATION` (chat, topic tags, concept maps, quizzes) | total cost, sum per day; bars | notional; 2026-12-13 ≈ $0.030 in `rag-dev` |
| User feedback: average & count per day | `user-feedback.json` | scores (numeric view) named `user_feedback` | average (1 = up, 0 = down) and count per day; line | read the ratio with its count: on 2026-12-15 the average was 0 with n = 1 |
| (built in) per prompt version | — | Prompts → a prompt → Metrics | latency, tokens, cost, scores per version | `chat-answer` lists v1 since the first sync |

**Experiment traces stay out (Day 26).** `python -m eval.golden run --langfuse` records Langfuse experiments in
`rag-dev` only. Their spans have the environment `sdk-experiment` (the SDK sets it on the item's spans and
everything started inside them), but **a widget cannot filter on environment**: that filter exists only at
the dashboard level, for all widgets at once. So each widget keeps experiment traces out with a column it
does have:

- the three chat widgets: trace name `chat` (experiment traces are named `experiment-item-run`);
- user feedback: score name `user_feedback` (experiment scores are faithfulness, coverage, …);
- TTFT (name `generation`) and cost per day (type `GENERATION`): an experiment trace holds **no generation at
  all**. Its answer call is a plain span named **`eval_generation`** (`eval/generation/runner.py`,
  `EVAL_GENERATION_SPAN`) with the model, token counts and milliseconds to the first token in its metadata,
  for the drill-down; the judge calls are evaluator spans. Neither widget changes (the widget editor's
  "Where" box has no trace-name filter either), and `test_golden_experiment.py` fails if a generation-type
  observation ever appears in an experiment trace.

One exception: the first `vector_only` experiment (`vector_only-f807864-dirty`, 2026-12-22 18:13–18:31 UTC)
recorded its 37 answer calls as generations, so they are in rag-dev's cost chart for 2026-12-22 / 23 (notional,
accepted).

Experiment **scores** (faithfulness, coverage, hit_at_5, …) carry the client's environment (`development`),
not `sdk-experiment`: the SDK sets the experiment environment on spans only. No dashboard widget reads them
(feedback selects `user_feedback`).

Manual fallback: the dashboard's own environment filter, set to exclude `sdk-experiment`, covers every widget
at once; use it if a new widget would match eval spans. **rag-staging (and rag-prod) need nothing**:
experiments never run there, so the widget files import unchanged.

A multi-query widget (the error rate) can be authored only in the UI or through Langfuse's MCP server, not
its REST API (https://langfuse.com/docs/metrics/features/custom-dashboards); importing its exported file
works.

## Evals in CI (Day 27)

| | Retrieval gate | Weekly golden run |
|---|---|---|
| Where | `ci.yml`, a step of the required `backend` job, on every PR | `weekly-golden.yml`, Sundays 06:00 UTC and by hand |
| Measures | Recall@5 and MRR@5 of 33 questions on 48 pages written for it (`backend/eval/gate/`) | the 40 golden questions on the real course files: retrieval, answers, judge |
| Needs | nothing: vectors are recorded, no key, no network | the private corpus, the eval Gemini key, `rag-dev`'s Langfuse keys |
| When red | the merge is blocked | nothing is blocked: repeat it locally first |
| Can't see | the model, the prompt, query decomposition, web search | small changes: one judge pass is a screening |

### The retrieval gate is red

The run's summary page shows both metrics with the value each blocks below (Recall@5: baseline − 0.05, MRR@5:
baseline − 0.10) and the pages each question lost.

| Message | Meaning | What to do |
|---|---|---|
| `Recall@5 … -> …, MRR@5 … -> …` | the PR makes retrieval worse on the gate's questions | fix the PR. If the loss is a deliberate trade, update the baseline and give the reason in the PR |
| `no recorded vector for …` | chunking, query preprocessing or the embedding model changed, so the recorded vectors don't fit | record again, then update the baseline |
| warning `baseline stale, update it` | Recall@5 got better | update the baseline in the same PR, or a later PR can lose the gain unnoticed |

From `backend/`, with `EVAL_DATABASE_URL` set (CLAUDE.md, Key Commands):

```powershell
python -m eval.gate             # the check CI runs (no key)
python -m eval.gate record      # re-record vectors.npz: only this needs the eval Gemini key
python -m eval.gate baseline    # rewrite baseline.json (no key)
```

`baseline` first breaks retrieval in three known ways (`CHAT_TOP_K` 2, `RERANK_TOP_K` 2, vector scores reversed) and
refuses to write a baseline that wouldn't block all three.

### The weekly run is red

GitHub emails a failed scheduled run to whoever last changed its schedule. The log and the summary page hold ids and
numbers only, because this repo is public and the course files aren't. The questions, answers and judge verdicts are
in `rag-dev`: Datasets → `golden_v1` → the experiment `baseline-<commit>-weekly-<run>-<attempt>`.

| Message | What to do |
|---|---|
| `Below the gate at 1 judge pass` | repeat locally: `python -m eval.golden run --config baseline --replicas 3 --label weekly-check`. Only three passes decide anything. If it is still below, compare with the last green week's experiment |
| `Incomplete` | the daily quota ran out, or an item got no verdict after its retries. Not a quality result: run it again after the quota resets |
| `Not set in environment eval: …` | the setup below isn't finished |
| `CorpusError: …` | a file in the private repo isn't the one `backend/eval/corpus/manifest.json` pins |
| `Stopped with exit code …` | a crash. Only the exception's name is public: repeat it locally to see the rest |

**Budget:** about 160 requests of the eval key's 500 a day (40 answers + 120 judge calls, more with retries), so don't
plan another full eval for the same quota day. It resets at midnight Pacific, one to two hours after the run starts.
Langfuse: about 1,000 of the 50,000 units a month per run.

**Stop it:** `gh workflow disable weekly-golden.yml`. GitHub also disables schedules after 60 days without repository
activity.

### Weekly run: owner setup (once, at v0.5.0)

Do this before the release PR merges: the schedule goes live when the file reaches `master`. If the answer to step 1
is no, skip the rest and disable the workflow after the release.

1. **Decide whether the six course files may be stored on GitHub** in a private repo. Some are other people's lecture
   material.
2. Create the private repo and fill it. From the repo root, in PowerShell:
   ```powershell
   $src = (Get-Location).Path
   gh repo create rag-eval-corpus --private
   New-Item -ItemType Directory ..\rag-eval-corpus\corpus | Out-Null
   Set-Location ..\rag-eval-corpus
   git init -b main
   [IO.File]::WriteAllText("$PWD\.gitattributes", "* -text`n")   # git must not touch line endings: the files are pinned by hash
   Get-ChildItem "$src\backend\eval\corpus" -Exclude manifest.json | Copy-Item -Destination corpus
   Copy-Item "$src\backend\eval\.cache\embeddings.sqlite" .
   git add -A; git status --short          # .gitattributes, six files under corpus/, embeddings.sqlite
   git commit -m "eval corpus"
   git remote add origin https://github.com/ArhaanAli04/rag-eval-corpus.git
   git push -u origin main
   Set-Location $src
   ```
3. Create the environment. On `rag-study-assistant`: Settings → Environments → New environment → `eval` → Deployment
   branches and tags → Selected branches and tags → add `master` and `develop`.
4. Create a read-only deploy key, store its private half as a secret, then delete both files:
   ```powershell
   ssh-keygen -t ed25519 -C "weekly golden run" -f "$env:TEMP\eval_corpus_key" -N '""'
   gh repo deploy-key add "$env:TEMP\eval_corpus_key.pub" --repo ArhaanAli04/rag-eval-corpus --title "weekly golden run"
   cmd /c "gh secret set EVAL_CORPUS_DEPLOY_KEY --env eval < %TEMP%\eval_corpus_key"
   Remove-Item "$env:TEMP\eval_corpus_key", "$env:TEMP\eval_corpus_key.pub"
   ```
5. Add the other three secrets and the variable. Each `gh secret set` asks for its value, so nothing lands in the shell
   history. **`EVAL_GEMINI_API_KEY` must be the eval project's key, never production's:** CI has no `.env` to compare
   it with, so the key guard can't catch a mix-up there. The Langfuse keys are `rag-dev`'s.
   ```powershell
   gh secret set EVAL_GEMINI_API_KEY --env eval
   gh secret set LANGFUSE_PUBLIC_KEY --env eval
   gh secret set LANGFUSE_SECRET_KEY --env eval
   gh variable set EVAL_CORPUS_REPO --env eval --body "ArhaanAli04/rag-eval-corpus"
   gh secret list --env eval               # four names
   ```
6. After the release, on a day with no other eval: `gh workflow run weekly-golden.yml`, then `gh run watch`. Expect
   about 15 minutes, a green run, a summary with 40 items, and a new experiment on `golden_v1` in `rag-dev`.

When the chunking or the golden questions change, copy the new `embeddings.sqlite` (and any new course file) into the
private repo. Until then the run embeds the missing texts again every week, from the same key's 1,000 a day.

## Commands

```powershell
gh run list --workflow post-deploy.yml --limit 5      # staging smokes (and skipped Vercel events)
gh run list --workflow release.yml --limit 3          # releases
gh run view <run id> --log                            # one run's output
gh run rerun <run id> --failed                        # re-run failed jobs (a release re-run deploys the same commit again)
gh workflow run post-deploy.yml -f target=api-staging     # smoke what staging runs now
gh workflow run post-deploy.yml -f target=api-production  # /health of production now (any commit)
gh issue list --label deploy-check                    # open deploy problems
gh workflow run weekly-golden.yml                     # the golden run now (from v0.5.0; about 160 requests of the eval key)
gh run list --workflow weekly-golden.yml --limit 4    # the last weekly runs
gh release list --limit 5
cd backend; python -m scripts.langfuse_check --last-trace   # Langfuse keys + newest trace (names, types, ms, usage, linked prompt)
cd backend; python -m scripts.sync_prompts                  # repo prompts vs production in this shell's project (dry run; --apply pushes)
```
