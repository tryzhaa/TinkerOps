# Deployment and operations

Last updated: 2026-10-05 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)

There is one environment: production. A single Cloud Run service runs the web app and API; a single Supabase project holds the database, auth and artifact storage; the helper runs on the lead's laptop and is updated with `git pull`. Rehearsal happens inside production using dry-run events rather than in a second environment, because a second environment would double the free-tier footprint and the secrets to manage while serving no users.

A Cloud Scheduler cron calls the API once a minute to drive the state machine tick. That same call touches the database, which doubles as the keep-alive that stops Supabase's free tier pausing the project after a week of inactivity — one mechanism solving two problems.

The deploy risks here are not the usual ones. There is no load to degrade and no on-call rotation to page. What can actually break a real event: the database pausing between events, GCP credits expiring, a stale helper on the laptop claiming jobs it cannot handle, and a migration that alters a row-level security policy and quietly exposes student data. The checklist at the bottom is built around those four.

## Environments [Decided]

**Production only.** [Decided ROUND 9]

| Piece | Where | Notes |
|---|---|---|
| Web + API | One Cloud Run service | Next.js and FastAPI on the same machine, per `architecture.md` |
| Database, auth, storage | One Supabase project (free plan) | 500 MB database, 1 GB storage |
| Tick | Cloud Scheduler → `POST /internal/tick` | Every minute; also the keep-alive |
| Helper | Lead's laptop | `git pull` to update; version-gated by the API |
| Errors | Sentry (free: 5k errors/month, 1 user) | |
| AI traces | Langfuse (free: 50k units/month) | |

**No staging environment.** Rejected because each extra Supabase project carries its own inactivity clock and its own secret set, and Cloud Run free allowance would be spent on an environment with no users. The substitute is dry-run events in production (`testing-strategy.md`), which exercise the real database, real state machine and real approval gates while stubbing every outbound call and the AI provider.

**Consequence, stated plainly:** a bad deploy reaches the only environment there is. This is tolerable because the app has one user, no outbound action happens without an approval gate, and Cloud Run revision rollback takes under a minute. It would not be tolerable with real users, and a staging environment is the first thing to add when other chapters adopt this.

**Preview revisions on PRs were also rejected**: Cloud Run can serve a preview at 0% traffic, but it would hold write credentials to the production database, which is a worse hazard than the build break it would catch.

## CI pipeline [Decided]

GitHub Actions. Test stages are specified in `testing-strategy.md`; this doc covers the deploy half.

**On every pull request:**
1. Lint and format — blocks (per `conventions.md`).
2. Unit tests — blocks.
3. Postgres + pgvector container, migrations applied fresh, integration and RLS suites — blocks.
4. Coverage against the 70/80 thresholds — blocks.
5. Golden set via promptfoo, only when prompts or agent code changed — blocks on command-box failure, warns on copy tone.
6. Docker build for web and API — blocks. Catches build breaks without deploying anything.

**On merge to `main`:**
7. Build and push images to Artifact Registry, tagged with the commit SHA.
8. **Migration step, gated on a manual approval** in the GitHub Actions environment. Forward-only; see below.
9. Deploy the new Cloud Run revision with traffic at 100%.
10. Smoke check: `GET /health` returns 200 and reports database connectivity; the deploy fails and holds the previous revision if it does not.

The manual gate on migrations exists because migrations are the only irreversible step in the pipeline. Everything else is a revision swap.

## Migrations [Decided]

**Forward-only, additive where possible.** No down-migrations.

Rules:
- A migration adds columns and tables; it does not drop or rename them in the same release as the code change that stops using them. Drop in a later release, once the previous revision is no longer a rollback target.
- Additive-only means an app rollback stays compatible: revision N-1 keeps working against schema N, because schema N only added things.
- Every migration is applied against the Docker Postgres container in CI before it can merge, so the migration itself is tested.
- **Any migration touching an RLS policy requires the RLS suite to pass in CI, and the policy change is read line by line before the manual gate is approved.** A migration that alters an RLS policy is the single highest-risk change in this system, because the failure is silent: the app keeps working and student data becomes readable by core team members with nothing in the logs to indicate it.

**[Open]** Migration tooling: Alembic (standard with SQLAlchemy) or Supabase's own migration files. Decide when the API scaffolding lands; Alembic is the likely choice if the backend uses SQLAlchemy.

## Scheduler tick and keep-alive [Decided]

**Cloud Scheduler calls `POST /internal/tick` every minute.** [Decided ROUND 9; resolves the `[To verify]` left in `architecture.md`]

- The endpoint is authenticated with a shared secret in a header, held as a Cloud Run environment variable. It is not reachable with a user session.
- The tick claims due tasks, applies retries and backoff, requeues helper jobs that have been `claimed` and silent for 10 minutes, and advances timed stage transitions.
- The tick is idempotent. Two overlapping ticks must not double-process a task; claiming uses an atomic conditional update, the same mechanism the helper uses.
- A tick that throws is reported to Sentry. Cloud Scheduler retries on its own schedule; a missed minute is harmless because work is driven by `due_at`, not by tick arrival.

Chosen over `pg_cron` so the tick logic lives in Python beside the state machine rather than split across SQL, and so it can be paused or triggered by hand from the GCP console while debugging.

**Keep-alive:** the tick reads and writes the database every minute, which registers as activity and prevents the Supabase free-tier pause after 7 days of inactivity. [Decided ROUND 9] No separate uptime monitor is needed.

**Watch item:** the tick costs roughly 43,200 invocations a month. Against the Cloud Run free allowance (2M requests, 180k vCPU-seconds), a tick that completes in well under a second is a rounding error — but a tick that becomes slow would consume vCPU-seconds disproportionately. Keep the tick's p95 duration visible in Cloud Run metrics. **[To verify]** at build time: actual tick duration once the state machine exists.

## Helper distribution and version compatibility [Decided]

The helper runs on the lead's laptop only (`architecture.md`), signed in with the lead's Google account.

**Install:** clone the repo, create a virtualenv, `pip install -r apps/helper/requirements.txt`, `playwright install chromium`, copy `.env.example` to `.env.local` and fill it, then run. Steps belong in `CONTRIBUTING.md`.

**Update:** `git pull` and restart. [Decided ROUND 9]

**Version handshake** [Decided ROUND 9]: the helper sends its version on every poll and writes it to `helper_status.version` (the column already exists in `data-model.md`). The API declares a minimum compatible helper version. If the helper is below it:
- The API refuses to hand it jobs.
- Jobs stay `queued` and dependent tasks show `blocked_on_helper`, which is existing behaviour.
- The UI shows "Helper needs updating" rather than the generic offline state, so the cause is unambiguous.

This exists because the alternative failure is bad: a stale helper would claim a `portal_fill` job whose payload shape it does not understand, and the failure would surface as a confusing job error in the middle of event preparation rather than as "your helper is old."

The minimum compatible version is bumped only when a job payload shape changes.

**Packaged installer with auto-update** was rejected for month one: PyInstaller plus Playwright bundling plus signing is real work for one user. It becomes worth building when other chapters adopt the tool.

## Secrets [Decided]

Three places, by purpose:

| Secret | Lives in | Read by |
|---|---|---|
| Database URL, Supabase keys, AI provider key, Sentry DSN, Langfuse keys, tick shared secret | Cloud Run environment variables | API |
| Same set, for CI | GitHub Actions secrets (per `conventions.md`) | CI jobs |
| Instagram, WhatsApp, Google Calendar API tokens | Encrypted in the Supabase `secrets` table (per `security-privacy.md`) | API and helper, at run time |

The third row is deliberately different: those tokens are rotated by the lead from inside the app, so they belong in the database rather than in a deploy-time variable that would require a redeploy to change.

Local development uses `.env.local`, gitignored, never committed. `.env.example` is the committed template with placeholders.

## Free-tier budget and quota watch [Decided]

Zero budget, so every ceiling is a real operational limit rather than a billing concern.

| Service | Free ceiling | What happens at the limit | Watch |
|---|---|---|---|
| Supabase database | 500 MB | Writes fail | Artifact drafts deleted at 30 days (`architecture.md`) keeps this down; check size monthly |
| Supabase storage | 1 GB | Uploads fail | Rendered posters and PDFs are the bulk; same 30-day cleanup applies |
| Supabase activity | Pauses after 7 days idle | App down until unpaused | Solved by the tick keep-alive |
| Cloud Run | 180k vCPU-s, 360k GiB-s, 2M requests/month | Charged against GCP credits | Tick duration is the variable to watch |
| GCP credits | New-user credits, **expiry date [To verify]** | Cloud Run starts billing | See below |
| Sentry | 5k errors/month, 1 user | Errors dropped | An error loop could burn the month's quota in hours |
| Langfuse | 50k units/month | Traces dropped | ~450 units for a month-one golden-set run; ample headroom |
| AI provider | **[Open]**, chosen by bake-off | Rate-limited; UI shows "AI limit reached, edit by hand" | Handled in `agents.md` |

**GCP credit expiry [To verify]:** the actual expiry date must be recorded here once confirmed in the GCP console. The fallback if credits lapse: Cloud Run's always-free allowance alone may cover this workload, but the tick's 43k monthly invocations need checking against it. Decide before credits expire, not after.

**Error-loop guard:** a deploy that introduces a tight failing loop can exhaust the 5k Sentry errors in an afternoon and blind the project for the rest of the month. After any deploy, watch Sentry volume for the first few minutes — this is in the checklist below.

## Backups and recovery [Decided]

- Supabase free plan takes daily backups with 7-day retention. That is the whole backup story, and it is thin: data older than 7 days is unrecoverable if lost.
- **Before any migration touching student data or RLS policies**, export the affected tables to a local file first. Manual, and in the checklist.
- The `audit_log` is append-only and is the reconstruction path for event and approval history if a restore loses recent rows.
- Artifacts in Supabase Storage are not separately backed up. Approved finals matter; drafts are deleted at 30 days anyway. **[Open]** whether approved finals are worth copying to local storage after each event.

**Recovery drill [Decided]:** before the first real event, restore the previous day's backup into a throwaway Supabase project once, to confirm the restore path works and to time it. A backup that has never been restored is not a backup.

## Monitoring [Decided]

- **Sentry:** API and web errors, with the redaction rules from `security-privacy.md` applied before send. Free plan covers one user, the lead.
- **Langfuse:** one root trace per event run (`events.trace_id`), with a span per task — including helper waits and approval decisions — and every AI call nested as a generation carrying prompt id, version, latency, tokens and approval outcome. Model in `agents.md`; redaction of span metadata in `security-privacy.md`.
- **Cloud Run metrics:** request count, latency, instance time, tick duration.
- **In-app:** helper online/offline from `helper_status.last_seen`; failed jobs surfaced in the UI; the 15-minute stalled-job warning (`architecture.md`).
- Push and email alerts are deferred (`features/failure-alerts.md`). For month one the lead is the monitor, and the app surfaces failures where the lead is already looking.

---

## Deploy checklist

**Service:** TinkerOps (web + API, one Cloud Run revision) · **Deployer:** the lead · **Date:** _____

Generic deploy checklists assume a team, a staging environment and a load baseline. None of those exist here, so the usual items — notify on-call, notify stakeholders, canary percentage, P50 latency threshold, close tickets — are omitted deliberately rather than left unticked. What replaces them is below.

### Pre-deploy
- [ ] CI green on `main`: lint, unit, integration, RLS suite, coverage at 70/80.
- [ ] Golden set green, if prompts or agent code changed.
- [ ] Reviewed the diff for migrations. If any exist:
  - [ ] Migration is additive-only, or the dropped column is already unused by the previous revision.
  - [ ] RLS suite passed, and every RLS policy change read line by line.
  - [ ] Affected tables exported locally if student data or RLS policies are touched.
- [ ] Checked whether the minimum compatible helper version changed. If it did, plan to `git pull` the helper straight after deploying.
- [ ] Noted the current Cloud Run revision id, so rollback is one command and not a search.
- [ ] Not deploying within 24 hours of a real event, unless the deploy fixes something blocking that event.

### Deploy
- [ ] Approve the manual migration gate; confirm the migration completed.
- [ ] New revision deployed; `GET /health` returns 200 with database connectivity reported.
- [ ] Sentry watched for 5 minutes: no new error class repeating. An error loop here burns the monthly quota.
- [ ] Cloud Scheduler tick firing and succeeding — check the next two ticks in logs, not just one.
- [ ] Helper restarted after `git pull` if its minimum version moved; `helper_status` shows the new version and online.

### Post-deploy verification (the flows that matter)
- [ ] Sign in with Google; the allowlist still admits you.
- [ ] Open an existing event; the brief loads with every field.
- [ ] Approval inbox loads and shows pending items.
- [ ] Create a dry-run event, drive one stage transition, confirm it advances and the stubbed payload is logged.
- [ ] Queue one `render_*` job; the helper claims it and returns an artifact.
- [ ] Delete the dry-run event.
- [ ] If the deploy touched RLS or auth: sign in as a core-team account and confirm the student tables return nothing.

### Rollback triggers
Absolute and qualitative, because there is no traffic baseline to express a percentage against. Roll back if any of these hold:
- `/health` fails, or the revision will not serve.
- A new error class appears in Sentry more than a handful of times in the first few minutes.
- The tick fails twice consecutively.
- The approval inbox will not load, or an approval cannot be recorded — this blocks everything downstream.
- A stage transition fails on a dry-run event.
- Any student-table read succeeds from a non-lead account. **Roll back immediately; this is a data exposure, not a bug.**

### Rollback procedure
1. Route Cloud Run traffic to the previously noted revision. Under a minute.
2. Because migrations are additive-only and forward-only, the old revision runs correctly against the new schema. Do not attempt to reverse a migration.
3. If the problem is a migration rather than the code, fix forward with a new migration. Restore from backup only if data was lost, and expect the 7-day retention limit.
4. Record what happened in `status.md`.

---

## Open items

- **[Open]** Migration tooling: Alembic or Supabase migrations. Decide when API scaffolding lands.
- **[Open]** Whether approved final artifacts are copied to local storage after each event, given Supabase Storage has no separate backup.
- **[To verify]** GCP credit expiry date, and whether Cloud Run's always-free allowance covers the tick's ~43k monthly invocations once credits lapse.
- **[To verify]** Tick p95 duration once the state machine exists, against the Cloud Run vCPU-second allowance.
- **[To verify]** Whether Cloud Scheduler's free tier (3 jobs) covers this; one job is needed, so this is expected to be fine.
