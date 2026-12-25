# Plan: documentation set for the club operations agent (45 Markdown files, 3 batches)

## Context
`tinkagent` is the club operations agent described in `docs/strategy.md`. The user wants every feature and component
discussed in depth, then written up as Markdown specs that Claude Code can build from, with no assumptions and approval before
anything is written. Discussion is complete. This plan asks for approval to write the docs and run two housekeeping actions.
Nothing has been written yet except this plan file.

## Final file list (13 core, 25 features deferred)
**Phase 1 (NOW): 13 Essential Core files**, all local-only. Written to `/Users/trish/code/tinkagent/` (CLAUDE.md at root, everything else in `docs/`). Audience: Claude and the user (plain-language summary at the top of each file). Every decision tagged **Decided / Open / To verify**.

**Core (13):** CLAUDE.md, product, architecture (absorbs tech-stack + integrations overview + cost), data-model, workflow-engine, agents (absorbs evaluation.md), conventions, implementation-plan, security-privacy, deployment-ops, ui-ux, testing-strategy, roles-permissions.

**Files DELETED (content moved to core 13):** decisions.md, cost-and-limits.md, glossary.md, standalone tech-stack.md, standalone integrations.md (→ 1-page index in later feature specs), standalone risks-and-constraints.md (content → architecture.md + security-privacy.md).

**Phase 2 (LATER): 25 Feature specs**, 6-7 section template (deferred). Once the 13 core files are solid: event-brief-command-box, approval-inbox, institutional-letter, portal-registration, poster-design, copy-generation, distribution, registration-drive, pre-event-checklist, volunteer-mobilisation, event-day, wrap-up, reporting, analytics, planning-ideation-calendar, timetable-scheduling, knowledge-assistant, asset-library, template-library, contact-cohort-manager, mentor-directory, audit-log, dry-run-mode, failure-alerts, handover-pack.

Template (reduced): summary, status, goal and flow, inputs/outputs, edge cases, acceptance criteria, open questions. Cross-reference core docs instead of duplicating data tables, API endpoints, agent prompts.

**Declined by the user:** helper-protocol.md and setup-and-accounts.md. The cloud-to-laptop-helper handoff is covered inside architecture.md.

## STRATEGY CHANGE (2026-10-04)
User chose: **13 essential core files only, write them fully, defer 25 feature specs to later.** This eliminates 7 overlapping files (decisions.md, cost-and-limits.md, glossary.md, standalone risks-and-constraints.md, standalone tech-stack.md, standalone integrations.md) and consolidates their content into the 13 core files. Result: strong foundation, zero content loss, 20% fewer documents.

## How Claude should load them
CLAUDE.md stays under ~200 lines, holds the rules and an index. Imports: architecture.md, workflow-engine.md. Defers feature specs (TBD). The 13 core files are the complete spec for month one.

## Writing batches (review after each)
1. **Batch 1, core (20):** product, architecture, data-model, workflow-engine, agents, integrations, evaluation, security-privacy,
   tech-stack, implementation-plan, ui-ux, decisions, testing-strategy, deployment-ops, glossary, roles-permissions,
   risks-and-constraints, conventions, cost-and-limits, then CLAUDE.md last (it indexes the rest).
2. **Batch 2, month-one features (9):** event-brief-command-box, approval-inbox, institutional-letter, portal-registration,
   poster-design, copy-generation, pre-event-checklist, mentor-directory, dry-run-mode.
   Raise the deferred safe-testing discussion here (user asked for a reminder).
3. **Batch 3, later features (16):** distribution, registration-drive, volunteer-mobilisation, event-day, wrap-up, reporting, analytics,
   planning-ideation-calendar, timetable-scheduling, knowledge-assistant, asset-library, template-library, contact-cohort-manager,
   audit-log, failure-alerts, handover-pack. Raise the deferred WhatsApp bot comparison here.

## Confirmed decisions the docs must reflect
- **Scope and team:** solo builder, first real event within about 1 month, single chapter, English only, zero budget.
  Month one: command box + brief, Stage 0 letter + approval inbox, Stages 2-3 poster + captions, Stages 1 and 6 portal + checklist.
  Event types: study jam, workshop, talk. Hackathon dropped from month one. Single events only (no series).
- **Users:** club lead (only approver), core team, volunteers. Google sign-in. Fully responsive (laptop and phone equally).
- **Brief:** the strategy doc's fields, **all required**, incl. budget and target students. No extra fields. Mentor directory is
  name-only, entered by the user in the app.
- **Stack:** Python + FastAPI, Next.js, Supabase free tier (Postgres), GCP with new-user credits for hosting, monorepo,
  `chapter_id` on every table. AI = free-tier hosted model API with model-agnostic code (must include a vision-capable option).
  Sentry and Langfuse free tiers.
- **Laptop helper (core component):** portal automation (SMS OTP entered by the user in a visible browser, session lasts hours,
  automation stops before submit so the user presses the button) and Playwright rendering of posters and the letter PDF.
  Breaks the "all automation on the backend" rule, so architecture.md documents the exception and the offline behaviour.
- **Letter:** one simple base template, extra details only when the user states them. **Poster:** Instagram feed, Instagram story,
  WhatsApp share sizes; exported as editable files. **Copy:** Instagram caption + hashtags, WhatsApp forward, LinkedIn; generic
  friendly tone. **Checklist:** all 10 default items. **Revisions:** edit directly or write feedback for a redraft, with version history.
- **Analytics headline metrics:** retention (attends any later event, matched by email), registrations vs attendance, feedback scores.
  Student emails stored in plain text: never in repo, logs or AI prompts; row-level security; deletable on request.
- **Timetable:** photo input, always confirmed by the user. **Knowledge assistant:** cold start, no existing documents.
- **Public repo:** nothing private is committed. All docs are gitignored.

## Open / to verify (go into decisions.md)
- Scheduling: Inngest free tier vs database-backed jobs, compared in architecture.md, chosen by the user before any code.
- WhatsApp bot (official vs unofficial), reminders and distribution: deferred.
- Safe testing / dry-run approach: deferred, reminder owed.
- Build order after month one: user said "all", so a dependency-driven order is proposed in implementation-plan.md for approval.
- Whether the portal exposes student emails, and the portal form's fields: found in a supervised first session.
- Which country's data-protection law applies to student data.
- Online research (cited, dated, unverified if unconfirmed): free-tier limits and data-use terms for the AI API, Supabase, Cloud Run,
  Inngest, Sentry, Langfuse; GCP credit expiry; Meta and WhatsApp rules.
- Risk to state plainly: the month-one scope is large for one person in one month.

## Housekeeping before writing
1. **Add `docs/` to `.gitignore`** (currently only strategy.md and CLAUDE.md are ignored, so new docs would show as untracked and
   could be pushed to the public repo by `git add .`). Commit that one-line change.
2. **Remove CLAUDE.md and the strategy doc from the public git history** (user chose this). Back up first
   (`git clone --mirror` into the scratchpad), rewrite the 3 commits to drop CLAUDE.md, docs/strategy.md and
   docs/club-operations-agent-strategy.md, check with `git log --stat`, then `git push --force-with-lease`.
   Tell the user GitHub may keep old commits reachable by SHA for a while and a support request purges cached views.
   No attribution lines on any commit.

## PROGRESS LOG (updated 2026-10-04)
- DONE: `docs/` added to .gitignore and committed. History rewritten (CLAUDE.md and strategy doc removed) and force-pushed; remote and local now match at 08fb7b6. Backup in session scratchpad.
- DONE: Online research for cost/limits (2026-10-03); key findings: Gemini free tier used to improve Google products; Supabase free pauses after 1 week inactivity; Cloud Run free allowance 180k vCPU-s, 360k GiB-s, 2M requests/month; Inngest free 50k/month; Sentry free 5k errors, 1 user; Langfuse free 50k units/month; WhatsApp charged since 2025-07-01; Instagram 100 posts/24h JPEG only.
- DONE: Drafted 6 files before the question-round rule was adopted (product, architecture, data-model, workflow-engine, agents, evaluation).
- DONE: Question-round rule adopted (2026-10-03): describe → ask 5-10 Qs → record → write/revise, one file at a time.
- DONE: ROUND 1 (product.md): name TinkOps; audience other chapters later; non-goals all four; month-one "done" = everything works end-to-end; event frequency couple/week; success = run 1 real event; fallback = do by hand; add portfolio section.
- DONE: ROUND 2 (architecture.md): helper signs in lead's Google account [CONFIRMED]; web on Cloud Run [CONFIRMED]; only lead runs helper [CONFIRMED]; 15-min timeout warning [CONFIRMED]; scheduler database jobs + tick [CONFIRMED]; keep approved finals, delete drafts 30 days [CONFIRMED]; polling UI [CONFIRMED]; online only [CONFIRMED]. Re-confirmed after explaining helper (2026-10-04).
- DONE: ROUND 3 (evaluation.md): 15 scenarios month one, grows with AI steps [Decided]; block command box, warn copy [Decided]; run set on 2-3 candidates [Decided]; real past events [Decided]; real mentor names OK [Decided]; user judges by hand [Decided]; track approval rate, no target yet [Decided]. Evaluation.md written then merged into agents.md.
- DONE: ROUND 4 (data-model.md): all brief fields required, editable after [Decided]; add is_outdoor bool [Decided]; add phone optional [Decided]; can edit mentor/venue names [Decided]; prompt_version in approvals + artifacts [Decided]; defer artifact_format enum [Deferred].
- DONE: Consolidation (2026-10-04): Merged evaluation.md into agents.md; absorbed tech-stack into architecture.md; reduced 45 files to 13 core essential files. Deleted decisions.md, cost-and-limits.md, glossary.md, standalone tech-stack/integrations/risks-and-constraints.md (content consolidated). Feature specs deferred to later batch with reduced 6-7 section template.
- DONE: Revised 3 files with consolidation: agents.md (merged evaluation + expanded Cost section), architecture.md (added Tech Stack and Tools section), data-model.md (all 6 round 4 answers incorporated).
- ROUND 5 (conventions.md) answers: naming = **language defaults** (Python snake_case, TS camelCase) [Decided]; tests = **separate tests/ folder** [Decided]; code sharing = **shared packages/common/ folder** [Decided]; linting = **strict, block on CI** (Black, Prettier, ESLint) [Decided]; env vars = **.env.example template** (committed), .env.local (gitignored) [Decided]; logging = **Sentry production, stderr local** [Decided]; contributing guide = **yes, add CONTRIBUTING.md** [Decided].
- ROUND 6 (roles-permissions.md) answers: 4 roles = **lead, core, volunteer, student** [Decided]; event creation = **lead only (core can get permission later)** [Decided]; approvals = **lead only** [Decided]; student data access = **lead only** [Decided]; volunteer visibility = **checklist items only** [Decided]; sign-in = **Google + allowlist** [Decided]; onboarding = **manual sign-in (lead adds emails)** [Decided]; user deletion = **reassign items to lead** [Decided]; audit trail = **all edits logged** [Decided]; debug role = **out of scope month one** [Decided]; RLS = **API + RLS both** [Decided]; user continuity = **same record on sign-out/sign-in (Supabase Auth user_id consistent)** [Decided].
- ROUND 7 (security-privacy.md): data-protection law = **defer** [Open]; core team student data = **lead-only always** [Decided]; feedback indexing = **index month one** [Decided]; mentor names in prompts = **defer** [Open]; helper portal session = **until helper closes (~hours)** [Decided]; audit trail notes = **store in audit_log** [Decided]; student phone = **plain text** [Decided]; API secrets = **encrypted in Supabase** [Decided].

- ROUND 8 (testing-strategy.md): integration test DB = **Docker Postgres + pgvector in CI** [Decided] (RLS cannot be mocked; live Supabase rejected over 500 MB cap, 1-week pause and racing real data); dry-run stubs = **outbound integrations AND the AI provider, via fixtures** [Decided] (zero quota, deterministic; accepted tradeoff is that a rehearsal does not prove live copy quality); test fixtures = **per-test factory helper** [Decided] (over shared seed.sql, which couples tests and drifts from schema); test student emails = **@test.invalid reserved domain** [Decided]. Deferred with reasons recorded in the doc: pixel snapshots, frontend component tests, automated portal tests, Ragas, load/chaos testing.

- ROUND 9 (deployment-ops.md): environments = **production only, rehearse with dry-run events** [Decided] (a second Supabase project doubles inactivity clocks and secrets for zero users; Cloud Run previews rejected as they would hold write credentials to the production database); scheduler tick = **Cloud Scheduler calling POST /internal/tick every minute, shared-secret auth** [Decided] (over pg_cron, to keep tick logic in Python beside the state machine); Supabase 7-day pause = **the tick doubles as keep-alive** [Decided] (no separate uptime monitor); helper updates = **git pull plus a version handshake** [Decided] (API refuses jobs from an incompatible helper and the UI says "needs updating", so a stale helper fails loudly instead of corrupting a job); migrations = **forward-only, additive, manual approval gate, RLS changes read line by line** [Decided]. Also resolved two stale tags in architecture.md: the tick [To verify] and the dry-run-testing [Open].

- ROUND 10 (ui-ux.md): navigation = **event-centric, event list as home** [Decided] (dashboard rejected — not enough activity at two events/week; inbox-first rejected — reads oddly when empty); approval UX = **explicit mode choice, Edit myself and Request a redraft as separate screens** [Decided — user chose this over the single-screen recommendation, because the two paths produce versions with different authorship in `artifacts.created_by` and that provenance feeds the approval-rate metric]; mobile priority = **approvals, checklist and viewing must work well; brief creation and editing stay usable but laptop-shaped** [Decided]; stale-artifact warning = **confirm before saving, naming every approval voided, task reopened and published artifact that cannot be recalled** [Decided] (post-hoc banner rejected — it reports a cost already paid). Derived and recorded: no student-data screen exists at all month one, so the UI leak surface is zero; task status shown with literal state names rather than spinners; helper 'needs updating' is a distinct state from offline; accessibility baseline is keyboard operability plus WCAG AA contrast, with screen-reader testing and a formal audit explicitly out of month one; Recharts has no month-one use since analytics is deferred. Also resolved two stale tags in workflow-engine.md: the scheduler [Open] and the dry-run approach [Open].

- SESSION 5 (implementation-plan.md): written without a question round, since it synthesises decisions that already existed. Recorded: four weekly slices (foundation with RLS and its test suite in week 1, not retrofitted later; brief + command box + approval inbox in week 2, where the AI provider decision closes; helper + Stage 0 letter in week 3; posters + captions + portal in week 4). **Finding: month one is not a prefix of strategy §10** — it cherry-picks, skipping Instagram publishing and WhatsApp distribution while pulling portal registration forward from step 7. **Cut line decided in advance** (first to last: portal registration, then LinkedIn post, then voice input, then poster story/WhatsApp sizes) with four things named as never cuttable (brief + state machine, approval gates and the single outbound interface, RLS and its suite, Stage 0 letter — without which an offline event has no permission to happen). Post-month-one order proposed on dependency grounds: distribution first, then attendance capture, because analytics is genuinely blocked on attendance history and the knowledge assistant on having a corpus. Feature specs = **written one at a time immediately before building each feature, not all 25 up front** [Decided].
- SESSION 5b (CLAUDE.md final pass): rewritten as rules plus a 13-doc index, 126 lines against the ~200 budget. **Fixed a factual error**: it described tasks as having three kinds, omitting `human`, while `workflow-engine.md` and `data-model.md` both define four (`agent`, `integration`, `approval`, `human`). Also corrected eight stale claims: the 6-of-13 doc count, "Inngest revisited" where ROUND 9 chose Cloud Scheduler, dry-run described as outbound-only and global rather than per-event and AI-inclusive, "conventions.md (not yet written)" when it exists, "deploy to staging and production" after ROUND 9 removed staging, a golden set of "20-30 scenarios" against agents.md's ~15, and two Open items (dry-run approach, RLS visibility) that ROUNDs 7 and 8 had closed. Added a standing instruction to cite decisions rather than restate them, with the drift repaired this session as the reason.

## Stale-information audit (2026-10-05)

Full sweep of every doc for stale tags, self-contradictions, false existence claims and numeric disagreement. Clean: coverage targets (70/80), golden-set size (~15), and every free-tier figure agree across all docs; all cross-references resolve except the 11 deferred `features/*.md`.

**Errors found and fixed:**
- `testing-strategy.md` said state-machine tests cover "the 8 stages", listing the compressed chain Approval → Registration → Design → Promotion → Pre-event → Live → Wrap-up → Reporting. There are **11 stages, 0-10** (`workflow-engine.md`). That 8-name chain came from the old CLAUDE.md and silently merges stages 3-4 into "Promotion" and 5-7 into "Pre-event". Left unfixed it would have produced a suite covering the wrong number of transitions.
- `product.md` heading claimed "Out of month one (specs exist, build later)". No specs exist. Same class of error as the earlier CONTRIBUTING.md claim.
- `product.md` and `workflow-engine.md` both still carried "Last updated: 2026-10-03" despite two edits each on 10-04.
- `implementation-plan.md` said portal registration has "a documented manual fallback already exists" — the fallback is named in `workflow-engine.md` but points at an unwritten spec. Softened.

**Contradiction resolved** — the brief's field requiredness. `data-model.md` simultaneously claimed "all fields required" [Decided], typed `ends_at` and `expected_audience` nullable, asked **[Open]** whether `expected_audience` was required, and listed those two plus `is_outdoor` as *not* editable after creation. ROUND 4 had recorded only "all required, editable after". Settled 2026-10-05: **those three are optional, everything else required, and everything is editable** — the exception list belonged to requiredness, not editability. Replaced with an explicit requiredness table that also distinguishes the conditionally-required fields (`venue` if offline, `online_link` if online) and the system-managed ones (`stage`, `status`, `is_dry_run`, `brief_version`), neither of which the old blanket rule accounted for.

**Build order [Decided 2026-10-05]:** the dependency-driven post-month-one order in `implementation-plan.md` is approved. `product.md` and `implementation-plan.md` both updated from "proposed" to Decided.

**New [Open] raised by the audit:** `theme` and `description` requiredness. `data-model.md` marks `theme` required (itself flagged as an assumption, not from the user's original field list) and leaves `description` unmarked; the command box's required-field list in `agents.md` omits both. Until settled, the command box either demands a theme nobody asked to be mandatory or creates events without one.

**~~Still blocking week 1~~ — cleared 2026-10-05:** chapter `timezone` and `currency` were **[Open]** in `data-model.md` and blocking the chapters migration. Now `Asia/Kolkata` and `INR`; see "Week-1 blockers cleared" below.

## Added: features-overview.md (2026-10-04)

Plain-language catalogue of all 25 features, grouped by build order rather than alphabetically. Each entry gives what the feature does, why it exists, when it is built, and which core doc governs it.

**Why:** none of the 13 core docs explained what the features *are*. `product.md` listed month-one slugs with spec paths but no descriptions, so a reader meeting `volunteer-mobilisation` or `handover-pack` had to infer. This partly restores the `glossary.md` deleted in the consolidation and marked deferred. It also gives the three spec batches (weeks 2-4) a shared vocabulary to be written against.

**Not a 14th core doc** — it is a reference alongside `status.md` and `strategy.md`, and the 13-doc count is unchanged. Six entries (asset-library, template-library, contact-cohort-manager, failure-alerts, handover-pack, and an audit-log browsing screen) are labelled sketch-only, so a short description is not mistaken for a decided design.

## Refinement: feature-spec batching (2026-10-04)

`implementation-plan.md` originally said to write each feature spec "immediately before building that feature" — one at a time. Corrected to **batches, written at the start of the week that builds them, grouped by interaction**.

**Why:** the one-at-a-time wording treated every feature as independent. Stages 2 and 3 share a single approval item (`workflow-engine.md`), so `poster-design` and `copy-generation` specced a week apart would plausibly each grow their own approval flow, which would then have to be merged during integration. Same coupling risk between the command box and the approval inbox, which meet at the stale-artifact confirmation.

**Decided:** three batches for month one — week 2 (`event-brief-command-box`, `approval-inbox`, `pre-event-checklist`, `mentor-directory`), week 3 (`institutional-letter`, `dry-run-mode`), week 4 (`poster-design`, `copy-generation`, `portal-registration`). Nine specs. Week 1 needs none; it is foundation the core docs already specify. The other 16 follow the post-month-one order, batched the same way.

Just-in-time still holds as the principle — all 25 up front would produce specs that go stale before they are read. The change is only to the granularity.

## FOUNDATION COMPLETE: 13 of 13 core docs written (2026-10-04)

**All 13:** CLAUDE.md, product.md, architecture.md, data-model.md, workflow-engine.md, agents.md, conventions.md, roles-permissions.md, security-privacy.md, testing-strategy.md, deployment-ops.md, ui-ux.md, implementation-plan.md

**Verification run:** 13 of 13 present · CLAUDE.md 126 lines (budget ~200) · every cross-reference resolves except 11 `features/*.md` forward references, which are deferred by design · task-kind definition now consistent at four across all docs · `git status` shows no docs tracked.

**Next:** build. Week 1 of `implementation-plan.md` — monorepo, Supabase project and migrations, RLS plus its test suite, state machine skeleton, Cloud Scheduler tick, Sentry, Langfuse, GitHub Actions, promptfoo scaffolding, Google sign-in with allowlist. Ships a deployed app where an event can be created by form and its stages are visible.

**Decisions that must close during the build, in order of deadline:**
1. Retry counts for transient failures — week 1, with the task model.
2. Migration tooling (Alembic vs Supabase migrations) — week 1, with the first migration.
3. AI provider — week 2, via the golden-set bake-off across 2-3 candidates. Weeks 3 and 4 depend on the winner.
4. ~~Whether Stage 1 waits for Stage 0 approval on offline events.~~ **Closed 2026-10-05** — default plan makes it wait; see "Multi-agent gaps closed" below.
5. Portal form fields and whether the portal exposes student emails — week 4 supervised session.

**Carried open, no deadline pressure:** data-protection law (permissive assumed for month one), mentor names in prompts, core-team brief-edit access, WhatsApp bot official vs unofficial, repo rename from `tinkagent` to TinkOps, golden-set coverage of the letter generator, local copies of approved final artifacts.

**To verify against reality:** GCP credit expiry date and whether Cloud Run's always-free allowance covers ~43k monthly tick invocations afterwards; tick p95 duration against the vCPU-second allowance; browser speech recognition on the lead's actual device.

## Week-1 blockers cleared and the product renamed (2026-10-05)

**`timezone = 'Asia/Kolkata'`, `currency = 'INR'`** [Decided]. These had been deliberately not guessed and were the last thing blocking the `chapters` migration, and therefore week 1.

Recorded with the reasoning, because the two are not equally important and the docs had treated them as one item:
- **`timezone` is load-bearing.** Every `timestamptz` is stored in UTC, so "Friday 3pm" cannot become an instant without an offset, and dates are resolved in code rather than by the model (`agents.md`). It also defines what "3 days before" means for `due_at`. One wrong offset is wrong in the poster, letter, caption, portal form and calendar simultaneously, since all five derive from the same stored instant.
- **`currency` is presentation only** — the symbol and format for `budget_amount`, mattering most in the letter that asks a principal to approve spending. Applied at render time, never stored in the amount.

Both stay **columns on `chapters`** rather than constants, since they are per-chapter by design and a second chapter should be a data change (`architecture.md`).

**Product renamed TinkOps → TinkerOps** [Decided 2026-10-05], superseding the ROUND 1 name. The repo is renamed to match. **The GitHub-side rename is the lead's action** — `gh` is not installed on this machine, so it cannot be done from here; after it is done, the local remote URL needs updating. Until then the remote still points at `tinkagent`.

Renamed in `CLAUDE.md`, `conventions.md` (including the monorepo tree), `security-privacy.md`, `deployment-ops.md` and `implementation-plan.md`. The two repo-rename **[Open]** items in `CLAUDE.md` and `implementation-plan.md` are closed. **Dated log entries above are left as written** — ROUND 1 did decide "TinkOps", and rewriting that would falsify the record; this entry is the supersession.

**Remaining week-1 decisions, unchanged:** migration tooling (Alembic vs Supabase migrations) and retry counts for transient failures. Both close with the work that needs them.

## Multi-agent gaps closed (2026-10-05)

**Trigger:** the project is being described as multi-agent orchestration. Audited against the standard checklist — a coordinating agent, specialists with their own prompts and tools, shared state, error handling with human approval, a trace of one full run — and scored it honestly: **2 of 5 solid, 1 partial, 2 no.**

Already strong, unchanged by this pass: **shared state** (the brief as single source of truth, versioned artifacts, the `brief_version` staleness cascade, `audit_log`) and **error handling plus human approval** (the single outbound interface that refuses unapproved or stale versions, backoff retries, idempotency keys, dry-run). These are the two items most projects using the label actually fail.

**Three changes [Decided 2026-10-05]:**

1. **One Langfuse root trace per event run** — `events.trace_id`, one span per task whatever its kind (agent, integration, approval, helper wait), AI calls nested as generations, `trace_id` passed through `helper_jobs.payload` so laptop work nests under the same root instead of forming an orphan trace. Opened in the single step executor, which is already the sole writer of `stage` and task status, so nothing traces itself. **Week 1**, inside the Langfuse work already scheduled. Closes the "show me one full run" gap, and is the artifact to screen-share.

2. **Specialist agents replace the single-shot generators** — copy, poster brief and letter each get their own tool set on top of the prompt files they already had. Two reasons independent of terminology: `check_constraints` moves the per-channel length checks **into** the loop, so an over-long caption is trimmed before it reaches the approval inbox instead of surfacing there as a failure; `get_prior_approved_copy` gives voice consistency across events, which a single-shot call structurally cannot do. **Weeks 3-4**, where those steps are built anyway. The free-tier economy that motivated single-shot calls is preserved by a 4-step limit, the template-first letter and the enumerated poster options.

3. **A planner agent** — the coordinating agent. After the brief is confirmed it proposes the task graph `(task_type, stage, depends_on, due_offset)` instead of the code assuming one. Constrained to an **enumerated task catalogue** in code, validated for catalogue membership, resolvable dependencies, acyclicity and mode-required tasks before anyone sees it, then stored as a `plan` artifact passing an ordinary approval gate. **Week 2.** This is the only change that adds a feature, and it is now **first on the cut line** — ahead of portal registration — because cutting it is free: its default-plan fallback is exactly the fixed task set month one would otherwise have hardcoded.

**Two safety properties stated explicitly**, because they are what make an agent acceptable in a tool that publishes to students:
- The planner cannot invent work. Its vocabulary is an enumerated list; anything else is a validation failure, not a new capability.
- The planner cannot block an event. Every failure path — call error, exhausted quota, invalid plan — lands on the default plan. An AI outage degrades planning to a rule and changes nothing else. The same containment applies to re-planning: its proposed rebuild set must be a **subset** of what the blunt staleness rule would invalidate, so it can spare work but never hide it.

**Invariant amended in CLAUDE.md:** "the rest of the pipeline is deterministic" → **"execution is deterministic; planning is agentic and gated."** The stage order stays fixed in code; the task list within it became per-event and approved.

**An [Open] item closed as a side effect:** whether **Stage 1 waits for Stage 0 approval** on offline events, which had a week-4 deadline. The default plan makes it wait, following the strategy's position that nothing is registered or promoted before permission exists; the planner may propose otherwise for a given event and the lead approves that knowingly. The question stopped needing one permanent hardcoded answer once the task list became per-event and approved.

**Docs changed:** `agents.md` (planner as Agent 2, specialists as Agents 3-5, the two-level tracing model, planner and specialist golden scenarios, gating), `workflow-engine.md` (Planning section, re-planning containment, `task_type` and `depends_on`, Stage 1/Stage 0 decided, tracing point), `data-model.md` (`events.trace_id`, `plan` artifact kind, `artifacts.source`, `tasks.task_type`/`depends_on`/`plan_artifact_id`, `trace_id` in `helper_jobs.payload`), `security-privacy.md` (redaction extended to span metadata, with the specific rule per span kind), `testing-strategy.md` (planner validation tested as a security boundary, plan-gate integration tests, specialist loop tests, trace nesting tests, trace read added to the acceptance bar), `implementation-plan.md` (catalogue in week 1, planner in week 2, specialists in weeks 3-4, cut line reordered), `CLAUDE.md` (invariant amended, two new invariants, tracing line, open decision removed).

**Also corrected while in `security-privacy.md`:** its Langfuse section said "every **Claude** prompt and response", naming a provider the AI-provider decision has not made yet (`agents.md` carries it as **[Open]**, to be settled by the week-2 bake-off). Changed to provider-agnostic wording.

**Feature count: 25 → 26.** `event-planner` added to `features-overview.md` and to the week-2 spec batch, making ten month-one specs rather than nine. The dated log entries above are left as written — they were accurate when recorded; this entry is the delta.

**A stale claim fixed in CLAUDE.md while here:** it said feature specs are "written one at a time, immediately before each feature is built". The 2026-10-04 refinement recorded above replaced one-at-a-time with **batches grouped by interaction**, for the reason that stages 2 and 3 share an approval item and would otherwise grow two approval flows. CLAUDE.md had not been updated. Same class of drift the standing cite-don't-restate instruction exists to prevent.

**Still to verify at build time:** that the span count per event run stays immaterial against the Langfuse free tier (50k units/month). The estimate is ~40 spans per run at ~2 events a week, and units are driven by generations rather than spans, but it is an estimate rather than a measurement.

## Documentation hygiene pass (2026-10-04)
Ran a cross-reference audit over all docs. Fixed four dangling or stale references that later rounds had invalidated:
- `workflow-engine.md` pointed at `evaluation.md` for the approval-rate metric — that file was merged into `agents.md` during the consolidation. Repointed.
- `product.md` pointed at `risks-and-constraints.md`, deleted in the same consolidation. Repointed to `architecture.md` and `security-privacy.md`, where the content actually went.
- `architecture.md` carried the scheduler as [To verify] and the dry-run testing approach as [Open]; ROUNDs 9 and 8 had closed both. Resolved.
- `workflow-engine.md` carried the same two as [Open]. Resolved.

Also corrected `conventions.md`, which asserted in present tense that `CONTRIBUTING.md` "exists at the repo root" — it does not. Changed to a forward-looking statement, since documenting commands before the scaffolding exists would mean shipping unverified instructions. Its promised outline also still referenced "staging vs production", which ROUND 9 eliminated; that is now corrected to name production as the only environment.

Known remaining dangling references: 11 `features/*.md` paths pointing at the deferred Phase 2 specs. These are forward references by design, but a reader following one finds nothing.

**Open items still carried:**
- data-protection law — security-privacy
- mentor names in AI prompts — security-privacy
- AI provider — agents, resolved by the golden-set bake-off before month one ships
- golden-set coverage of the letter generator — testing-strategy
- migration tooling (Alembic vs Supabase migrations) — deployment-ops, decide when API scaffolding lands
- local copies of approved final artifacts — deployment-ops, since Supabase Storage has no separate backup

**To verify:**
- portal form fields and whether the portal exposes student emails — supervised first session
- GCP credit expiry date, and whether Cloud Run's always-free allowance covers ~43k monthly tick invocations afterwards
- tick p95 duration against the Cloud Run vCPU-second allowance, once the state machine exists

## Verification
- After each batch: list the files written, show the Decided / Open / To verify items, and wait for the user's review.
- After batch 1: CLAUDE.md is under ~200 lines and every import path resolves.
- Check that every feature spec has all 11 sections and a status.
- `git status` shows no docs tracked; after the history rewrite `git log --all --stat` contains no CLAUDE.md or strategy files.
