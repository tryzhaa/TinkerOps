# Implementation plan

Last updated: 2026-10-05 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)

Four weekly slices, each shipping something usable on its own. Week 1 builds the foundation — data model, state machine, row-level security, CI, observability — and deploys it. Week 2 adds the command box, the brief and the approval inbox, which is the point the app becomes genuinely useful. Week 3 builds the helper and the principal-request letter end to end. Week 4 adds posters and captions, then portal registration if time allows.

The month-one scope is large for one person in one month. That is stated here as a risk rather than discovered in week four, and this doc names an explicit cut order so the decision is made calmly in advance instead of under pressure the night before an event.

## A correction to the assumed build order

Both `product.md` and `CLAUDE.md` cite strategy §10 as the build order. Worth saying plainly: **month one is not a prefix of that list.** It cherry-picks from it.

> **Reference note [Fixed 2026-12-22].** Every "Strategy §10 step N" in this document refers to the 10-step build-order list below. That list is **not in strategy v2.1**, where §10 is the Communication Center and the build sequence is in §9.2. The numbering comes from the earlier strategy (v1, archived, and not present in this folder). Read "§10 step N" as "step N of the list below". **This plan is the source of truth** where it differs from the strategy [Decided 2026-12-22]; the strategy carries a precedence note saying so.

| Strategy §10 step | In month one? |
|---|---|
| 1. Brief, data model, state machine, observability, CI, golden set | Yes |
| 2. Checklist engine | Yes |
| 3. Letter generation and PDF export | Yes |
| 4. Poster rendering and captions, behind the approval inbox | Yes |
| 5. Instagram publishing | No |
| 6. WhatsApp distribution | No |
| 7. Portal registration and attendance sync | **Yes — pulled forward from step 7** |
| 8-10. Analytics, reporting, knowledge assistant | No |

Portal registration is the thing to watch. The strategy put it seventh, and month one pulls it all the way forward while skipping steps 5 and 6 entirely. It is also the single riskiest piece of work in the month: it depends on the helper, on Playwright driving a third-party site, on an OTP flow with a human in the middle, and on a portal form **nobody has inspected yet** — `data-model.md`, `security-privacy.md` and `testing-strategy.md` all carry it as `[To verify]`.

That combination is why portal registration is on the cut list below, second only to the planner, not last.

## Week 1 — Foundation

Strategy §10 step 1. Nothing is deferred from this slice; everything here is load-bearing for the three that follow.

**Repo and infrastructure**
- Monorepo per `conventions.md`: `apps/web`, `apps/api`, `apps/helper`, `packages/common`, `evals/`.
- Supabase project; migrations for every month-one table in `data-model.md`.
- Cloud Run service for web and API; deploy pipeline per `deployment-ops.md`.
- Cloud Scheduler calling `POST /internal/tick` every minute, which also serves as the keep-alive against the 7-day inactivity pause.

**Security boundary, built first rather than last**
- RLS policies on every table, including `chapter_id` isolation.
- The RLS test suite from `testing-strategy.md`, asserting zero rows for core and volunteer against all four student tables.

Putting this in week 1 is deliberate. RLS retrofitted onto a working app is where policy mistakes hide, and the failure is silent — the app keeps working and student data becomes readable by the wrong role with nothing in the logs.

**State machine**
- Task model and the status transitions from `workflow-engine.md`, including `task_type`, `depends_on` and the **enumerated task catalogue** — built now, because it is the constraint the week-2 planner is validated against, and retrofitting a vocabulary after tasks exist means migrating rows.
- Stage definitions for all 11 stages, with month-one stages active and the rest inert.
- Atomic job claiming, retry with backoff, requeue of jobs claimed-and-silent for 10 minutes.
- `audit_log` writing on every state change, the state machine as sole writer of `stage` and task status.

**Observability and CI, from day one**
- Sentry with the redaction rules from `security-privacy.md` applied before send.
- Langfuse wired, even before there are AI calls to trace — and wired as **one root trace per event run** from the start (`events.trace_id`), with a span per task opened in the single step executor. Week 1 has no AI calls, so the first traces contain only state transitions and approvals; that is the point. Doing this now costs a column and one wrapper. Doing it later means revisiting every call site.
- GitHub Actions: lint, unit, integration against Docker Postgres, RLS suite, coverage at 70/80.
- promptfoo scaffolding in `evals/`, with the first command-box scenarios written. **[Added 2026-12-22]** Every eval run writes a score record keyed by prompt id + version + provider (pass rate, latency, cost), so any later improvement is a measured before/after, not a claim.
- **[Added 2026-12-22]** Each guardrail (catalogue check, plan validator, schema validation, approval gate) sits behind an eval-only off switch. It is never reachable in production. Without it there is no "before" number for the attack table (see Measurement below).
- **[Added 2026-12-22]** Usage metrics collected from the first deployed event: per agent and output type, the approval rate (approved / edited / rejected), tokens, latency, cost, and fallback rate. No per-person scores. Langfuse is the store; nothing custom.

**Auth**
- Google sign-in via Supabase Auth, plus the lead-maintained allowlist from `roles-permissions.md`.

**Ships:** a deployed, signed-in app where an event can be created through a plain form and its stages are visible. Thin, but real and verifiable — and every later slice lands on top of a foundation that is already deployed rather than on a laptop branch.

**Status, 2026-12-22 (branch `week-1-foundation` in `TinkOps-1`, nothing committed).** Built and tested against a local Postgres 19 (CI targets pg16, not yet run there): all month-one tables with RLS (`0002`), the allowlist and sign-in function (`0003`), the task transition and readiness rules, retry policy, atomic helper-job claiming and silent-claim requeue, the `/internal/tick` endpoint (secret-protected, fails closed), the Sentry redaction scrubber, the tracing wrapper, the eval-only guardrail switch, score records, the attack-table builder and 8 attack scenarios. **[Updated 2026-12-23]** The plain event form is now built (`routes/`: create, list and a detail page listing all eleven stages, server-rendered, with a migration `0004` that records brief version 1): 220 tests pass, lint is clean, coverage 91%. A bug in `0001`'s seed insert, which would have failed on any fresh database, was fixed. **Not done:** deploying the app (no Cloud Run or Supabase credentials here), and sign-in from a browser (the form accepts a Supabase access token in a header or cookie, but nothing yet obtains one: Google OAuth is unwired), the Cloud Scheduler job, Google OAuth wiring, `apps/helper`, and the command-box prompt file the promptfoo config points at. **Unverified:** the Langfuse backend and live Sentry (no accounts configured), and the 80% critical-path coverage check.

## Week 2 — Brief, command box, approval inbox

Strategy §10 steps 1 (completion) and 2. This is the slice where the app stops being scaffolding.

**Command box** (`agents.md`)
- Tool-calling loop with the 6-step limit; tools `resolve_date`, `lookup_mentor`, `lookup_venue`, `get_brief`, `propose_brief`, `ask_user`.
- Dates resolved by code against the chapter timezone, never by the model.
- Asks only for missing or ambiguous fields, ideally in one question; never guesses a required value.
- Patch semantics so "move it to 4pm" changes only `starts_at`.

**Planner agent** (`agents.md` Agent 2, `workflow-engine.md` Planning) — **[Added 2026-10-05]**
- One structured call proposing `(task_type, stage, depends_on, due_offset)` from the week-1 catalogue.
- Code-side validation: catalogue membership, resolvable dependencies, acyclicity, mode-required tasks present.
- The plan stored as an artifact of kind `plan`, passing the ordinary approval gate. No task runs before the plan is approved.
- The **default plan** fallback per `mode` and `event_type`, used whenever the call or the validation fails — built in the same slice as the planner, not after it, since the planner is not shippable without it.
- Planner scenarios added to the golden set this week, per the add-as-it-ships rule.

This is the slice's one genuinely new feature and the **first thing to cut if week 2 runs long** — see the cut line. Cutting it leaves the default plan, which is exactly the fixed task set month one would otherwise have hardcoded, so cutting costs nothing already built.

**The provider decision lands here.** The golden set reaches ~15 scenarios and runs across 2-3 free-tier candidates. This closes the `[Open]` AI provider item in `agents.md`, and it has to close now, because weeks 3 and 4 build on whichever adapter wins.

**Brief view and editor**
- All required fields from `data-model.md`, editable, with `brief_version` incrementing.
- The stale-artifact confirmation from `ui-ux.md`, naming every approval voided and task reopened before the save happens.

**Artifacts, approvals and the inbox**
- Versioned artifacts with `parent_artifact_id`, `brief_version`, `prompt_version`.
- Approval rows, the lead as sole approver, approve/edit/redraft/reject.
- Edit and redraft as separate screens, per ROUND 10.
- Version history showing author and decision per version.
- The single outbound interface that refuses to run against an unapproved or stale version — built now, before anything outbound exists to run through it.

**Checklist** (strategy §10 step 2)
- The 10 default items from `data-model.md`, with owners, due dates, notes.
- The one screen volunteers see.

**Status, 2026-12-25 (branch `week-1-foundation`).** Built and tested on a local Postgres 19: the model adapter, command box, planner and default-plan fallback; the brief editor with the stale-artifact confirmation; versioned artifacts, the approval gate, the inbox with separate edit and redraft screens, and the single outbound interface; the 10-item checklist and the volunteer screen; and the command box screen, which falls back to the plain form when no AI is available. 343 tests pass, coverage 95%. **[Updated 2026-12-25]** Plans are now made when an event is created (rule plan when no AI is available), reviewed as a to-do list, and on approval become task rows that the engine releases in order; a mode change gives a fresh plan. 359 tests pass. **Not done:** the provider decision (needs free-tier keys, so no real model has been called), re-planning over the diff for a minimal rebuild set, and approval tracing spans.

**Week 3 status, 2026-12-25.** The Stage 0 letter runs end to end against the local database: approving the plan drafts the base letter (no AI call; extra details are worded by the letter specialist when a provider exists, else used verbatim), approving the text queues a render, the helper claims it over a bearer-token API, renders the PDF in Chromium, and the PDF comes back as a new artifact awaiting approval. Failed renders retry up to three attempts; a silent helper is requeued and finally fails the task. The event page shows whether the helper is online, offline, never seen or needs updating, and warns after 15 minutes. Dry-run events use a deterministic fixture AI. 396 tests pass, coverage 94%. **Not done in Week 3:** helper authentication through the lead's Google account (a shared `HELPER_TOKEN` stands in), Supabase Storage (local files stand in), Langfuse generations for the letter call, and a real model call.

**Week 4 status, 2026-12-25.** Built and tested against local Postgres and a real Chromium: the poster-brief specialist (three enumerated layouts, six colours, a 60-character headline; the model never produces markup), three poster sizes rendered by the helper to PNG and previewable in the inbox, the copy specialist with in-loop `check_constraints` and `get_prior_approved_copy`, template copy for every channel when no AI is available, and portal registration: values built by code and approved, then a helper job that fills a visible browser, waits for the lead to enter the OTP and press submit, and reads back. Only the *names* of differing fields travel back. A manual copy-and-paste screen and an "I registered it myself" button cover a missing helper. 440 tests pass, coverage 94%. **Unverified:** the real portal's form (selectors in `apps/helper/portal.example.json` are placeholders, tested against a local fake page), and any real model output for the poster and copy agents (only scripted and fixture providers have run).

**Measurement and rehearsal status, 2026-12-25.** One root Langfuse trace per event (id stored on `events.trace_id`) with a span per task, approval spans carrying role and wait only, helper-job span events and a `brief_version` event, all through the redaction scrubber and no-ops without keys. A lead-only `/metrics` page shows approval rate per output type, fallback rate and median time per agent, and AI requests per day. A dry-run rehearsal runs for each event type, online and offline, and found and fixed a real leak (the planner used the real model for dry-run events). The before/after attack table runs against the real guardrails (8 of 8 attacks succeed with their guardrail off, 0 of 8 with all on; `docs/attack-results.md`), `docs/failure-modes.md` exists, the critical paths are checked at 80% (`scripts/check_critical_coverage.py`, in CI), and the Dockerfile, deploy workflow and a Supabase Storage adapter are written. 460 tests pass. **Not done, and not doable from here:** the deploy workflow has never run (no GCP or Supabase accounts), Langfuse, Sentry and Supabase Storage have only met fakes, no real model has been called, so score records and the provider choice are still empty, and the promptfoo golden cases for the specialists are written but unrun.

**After month one, 2026-12-25 (partial).** Built in the plan's order where the work needs no outside account: *distribution* as a publish-by-hand page whose button goes through the single outbound interface (approval and staleness checks, idempotency key and log all apply; a real Instagram, WhatsApp or LinkedIn adapter replaces `ManualAdapter` later); *registration drive* as a CSV import with a department and year breakdown and a plain-language nudge when sign-ups lag; *event day* as email check-in separating registered from walk-ins, with the show-up rate; *wrap-up* as a public anonymous feedback link (unguessable token, comments scrubbed, no identity stored) and actual-spend entry; *reporting* as a printable event report with turnout, retention, feedback and planned versus actual spend; and *retention*, counted as attending any later event; and *volunteer mobilisation* (Stage 7) as role assignment with accept or decline, an unfilled-role warning for the lead, a shot list, and a reminder banner within a day of the event, with volunteers reaching only their own roles through database functions. 492 tests pass on a fresh database, coverage 95%. **Not built:** live portal registration counts (needs a supervised portal session), real publishing adapters and WhatsApp messages or reminders (no credentials), a report PDF through the helper, monthly and annual roll-ups, channel analytics, the knowledge assistant and brainstorming agent (need a corpus and a model), and timetable scheduling (needs vision input).

**Ships:** you describe an event in a sentence, get a structured brief, correct it, and track a 10-item checklist against it. Useful on its own even with no artifacts yet.

## Week 3 — Helper and the letter

Strategy §10 step 3, which the strategy calls "self-contained and immediately useful" — accurate, and the reason it comes before posters.

**Helper** (`architecture.md`, `deployment-ops.md`)
- Outbound polling, atomic job claim, heartbeat to `helper_status.last_seen` every ~30s.
- Version handshake; the API refuses jobs from an incompatible helper and the UI says "needs updating".
- Playwright render pipeline.
- Offline behaviour: jobs stay queued, dependent tasks show `blocked_on_helper`, approvals and brief edits keep working.

**Dry-run** (`testing-strategy.md`)
- Call-level stubs gated on `events.is_dry_run` across every outbound adapter.
- AI provider stubbed with fixtures, so rehearsals burn no quota and stay deterministic.

Dry-run is built here rather than in week 4 because week 3 is the first slice with anything outbound to stub, and because weeks 3 and 4 both need rehearsal before a real event.

**Stage 0 letter**
- One base template filled from the brief; no AI call for the base letter.
- AI used only to word extra details the lead states, per `agents.md` — built as the **letter specialist** (tools `get_brief`, `get_letter_template`, `propose_letter_body`) rather than a single-shot call, since this is the first specialist and it establishes the pattern the week-4 ones copy.
- `letter_text` approved first, then rendered to `letter_pdf` by the helper, so a render is never spent on unapproved copy.

**Ships:** the principal-request letter, end to end, from a sentence to an approved PDF. For an offline event this is the thing that unblocks everything else, so it has standalone value even if week 4 slips entirely.

## Week 4 — Posters, captions, and portal if time allows

Strategy §10 step 4, plus step 7 pulled forward.

**Posters** (`agents.md`, `architecture.md`)
- Human-designed HTML/SVG templates at three sizes: Instagram feed, Instagram story, WhatsApp share.
- The model picks from enumerated options only — layout id, accent colour from the club palette, headline wording. No generative imagery. Built as the **poster-brief specialist** with `list_layouts` and `list_palette` as tools, so the enumeration is read from code at run time rather than restated in the prompt where it would drift.
- Rendered by the helper via Playwright, the same engine as the letter.

**Captions**
- Instagram caption with hashtags, WhatsApp forward text, LinkedIn post.
- Stages 2 and 3 share one approval item, per `workflow-engine.md`.
- Built as the **copy specialist** (`agents.md` Agents 3-5): `check_constraints` enforces per-channel length **inside** the loop so an over-long caption is trimmed before it reaches the inbox, and `get_prior_approved_copy` keeps the voice consistent with captions already approved. Specialist scenarios join the golden set this week.

**Portal registration** (Stage 1) — attempt last
- Helper fills the form in a visible browser and **stops before submit** so the lead presses the button.
- OTP typed into the portal page itself, never reaching the API, logs or database.
- Requires the supervised first session to discover the form fields, which is also when the `[To verify]` items about portal field names and whether it exposes student emails get answered.
- **[Added 2026-12-22] Reference: `FahadLive/koottam-exporter`.** An unofficial, third-party Playwright scraper for the portal at `koottam.tinkerhub.org`. It shows that the portal is a website with an events dashboard (Past and Upcoming tabs, View and Complete buttons) and that it can be driven by Playwright. It only **reads past events** (name, dates, location, attendees, ratings, photo links), so it does not cover registration. Treat it as a reference for the portal's structure, not as a dependency. Rules if any of it is used:
  - It runs on the lead's laptop through the helper. The session token (a credential it takes from the browser's `localStorage`) stays on the laptop and never reaches the API, logs, database or a prompt.
  - Attendee names are participant data. They are stripped before anything is stored or sent to a model.
  - Its CSS selectors use Tailwind class names, so it breaks on a front-end change. Selectors need a visible failure and a manual fallback.
  - TinkerHub's permission for automated access is unconfirmed. Ask before relying on it.
  - Past-event exports could seed the golden set, `get_prior_approved_copy` and the later knowledge assistant, if the privacy rule above holds.

**Rehearsal**
- One full dry-run pass per event type — study jam, workshop, talk — against the acceptance bar in `testing-strategy.md`.

**Ships:** posters and copy, approved and exportable. Portal registration if the week holds.

## Measurement [Added 2026-12-22]

Order of work, because each step needs the one before it to show a measurable result: **eval harness, then guardrails and approval gates, then tracing and failure handling, with usage metrics collected throughout.**

1. **Eval harness (week 1, grows weekly).** The record per prompt version and provider is described in week 1. Nothing else below is credible without it.
2. **Attack set and before/after table (week 2, extended in weeks 3-4).** A scripted set of adversarial scenarios joins the golden set: instructions hidden in a brief field, a mentor or venue name, and redraft feedback; an out-of-catalogue task type; a cyclic plan; an over-length caption; a request to skip approval. Each is run twice, with guardrails off and then on, and the result is a table of attacks, outcome before, outcome after. This is the headline number for the project, so it is written in the same week the gates are built.
3. **Tracing and failure handling (weeks 1-4).** Langfuse root traces are the evidence. A **failure-mode log** is kept in `docs/failure-modes.md`: each failure seen in rehearsal or a real event, with cause, how it was detected, what the fallback did, and what was changed. Retry counts are chosen in week 1 and revised from this log.
4. **Usage metrics (week 1 onward).** Defined in week 1; reviewed after each real event. The approval-rate target is set after 3-5 real events, per `agents.md`.

The planner's validation scenarios (out-of-catalogue, cyclic) double as attack cases, so they stay in the set even if the planner itself is cut.

## The cut line

Scope is large for one person in four weeks. Deciding the cut order now, while calm, is better than deciding it the night before a real event.

**Cut in this order, first to last:**

1. **The planner agent (week 2).** Cut before portal registration, because cutting it is free: the default plan it falls back to *is* the fixed task set that month one would have hardcoded anyway, and it is built in the same slice. What is lost is the per-event task selection and the minimal re-planning on a brief change — the blunt staleness rule covers the latter, less efficiently. Nothing downstream depends on the planner existing. [Added 2026-10-05]
2. **Portal registration (Stage 1).** Highest risk, latest dependency, and the manual fallback is named in `workflow-engine.md` — assisted copy-paste of the approved portal values — though its spec is not yet written. The event still runs; the lead types the values in. Cutting this removes the week's biggest unknown at the cost of fifteen minutes of manual work.
3. **The LinkedIn post.** Least load-bearing of the three copy outputs. Instagram and WhatsApp are where students actually are.
4. **Voice input on the command box.** Typing works; browser speech support on the lead's own device is unverified anyway. The agent receives text either way, so nothing downstream changes.
5. **Poster story and WhatsApp sizes.** Ship the Instagram feed size alone. One good poster beats three unfinished ones.

**Do not cut, under any circumstances:**

- **The brief and state machine.** Everything is generated from the brief; there is no product without it.
- **Approval gates and the single outbound interface.** The invariant that nothing publishes unapproved is the product's core safety property, and relaxing it under time pressure is how something wrong reaches students.
- **RLS and the RLS suite.** A student-data leak is the one failure that cannot be walked back.
- **The task catalogue and its validation.** Cheap, and it is what keeps a model's output from ever becoming an action. The planner is cuttable; the rail it runs against is not.
- **The Stage 0 letter.** For an offline event, no letter means no institutional permission, which means no event at all.

## Writing the deferred feature specs

Phase 2 is 26 feature specs, currently referenced from `product.md` and others as 11 dangling `features/*.md` paths.

**Write specs in batches, at the start of the week that builds them. Group by interaction, not all 26 up front.** [Decided]

Writing them all now would produce specs that go stale before they are read — the foundation work resolved decisions that invalidated references in four separate docs, and those were docs written days earlier. A spec written four weeks before implementation will be wrong in ways nobody notices until it misleads.

Writing them strictly one at a time is also wrong, because several of these features are coupled and speccing them apart would miss the coupling. The clearest case: stages 2 and 3 **share one approval item** (`workflow-engine.md`), so `poster-design` and `copy-generation` specced a week apart would plausibly grow two approval flows that then need merging.

Week 1 needs no feature specs — it is foundation work the core docs already specify.

| When | Batch | Specs | Why grouped |
|---|---|---|---|
| Start of week 2 | Brief and approvals | `event-brief-command-box`, `event-planner`, `approval-inbox`, `pre-event-checklist`, `mentor-directory` | Command box and inbox meet at the stale-artifact confirmation; the planner runs the moment the brief is confirmed and its plan passes through that same inbox; directory lookups are command-box tools; checklist ships the same week |
| Start of week 3 | Letter and rehearsal | `institutional-letter`, `dry-run-mode` | Dry-run is what makes the letter path rehearsable without sending anything |
| Start of week 4 | Promotion and portal | `poster-design`, `copy-generation`, `portal-registration` | Posters and copy **share one approval item** and must be designed together; portal consumes directory names |

Ten specs for month one, in three batches (`event-planner` added 2026-10-05). The remaining 16 follow the post-month-one order below, batched the same way at the start of the work that needs them — `features/failure-alerts.md` and `features/timetable-scheduling.md` are among those 16.

The 6-7 section template from `status.md` stands: summary, status, goal and flow, inputs and outputs, edge cases, acceptance criteria, open questions. Each **cross-references the core docs rather than restating them** — no duplicated data tables, endpoints or prompts. That discipline broke down during the foundation work and needed a repair pass; applying it from the start of Phase 2 is cheaper than repeating that.

## Order after month one [Decided 2026-10-05]

Driven by dependency rather than preference. The user asked for "all" of it; this is the order that makes each piece possible.

| # | Work | Why here |
|---|---|---|
| 1 | Distribution: Instagram publishing, then WhatsApp | Unlocks the value of posters and captions already built in week 4. Strategy §10 steps 5-6 |
| 2 | Portal registration, if cut from month one | Clears the manual workaround before it calcifies into habit |
| 3 | Registration drive (Stage 5) | Needs a portal session; cannot run unattended |
| 4 | Event day and attendance capture (Stage 8) | **Everything measurable depends on attendance data existing** |
| 5 | Wrap-up and feedback collection (Stage 9) | Produces the text corpus that later retrieval needs |
| 6 | Reporting (Stage 10) | Needs attendance from 4 and feedback from 5 |
| 7 | Analytics and retention | Retention means attending a *later* event, so it needs several events of attendance history. Cannot be built early no matter how much it is wanted |
| 8 | Volunteer mobilisation (Stage 7) | Independent; slots in whenever team size makes it worth having |
| 9 | Knowledge assistant and brainstorming agent | Needs a corpus from 5 and 6. Starts as full-context stuffing, moves to hybrid search only when the corpus outgrows the context window. Ragas checks join the golden set here |
| 10 | Timetable-aware scheduling | Needs vision-capable AI for photo input and a confirmation step; lowest dependency pressure |

The two items most likely to be requested early are analytics and the knowledge assistant, and both are genuinely blocked — analytics by attendance history, the assistant by having documents to index. Building either sooner produces a feature with nothing to show.

## Month one is done when

Per `product.md` ROUND 1, "done" means it works end to end, and success is one real event run through it.

- [ ] One real event created from a sentence in the command box.
- [ ] Its brief is complete and correct, and editing it warns before voiding approvals.
- [ ] Stage 0 letter approved and rendered to PDF; permission actually obtained with it.
- [ ] Poster approved and exported; captions approved.
- [ ] Checklist worked through to completion.
- [ ] Portal entry done — automated, or manually if Stage 1 was cut.
- [ ] The event happened.
- [ ] One Langfuse root trace shows that event's full run, start to finish, in one place.
- [ ] Acceptance bar from `testing-strategy.md` passed before the event: suites green, one dry-run rehearsal per event type, redaction verified by hand.
- [ ] Attack set run with guardrails off and on, and the before/after table recorded. **[Added 2026-12-22]**
- [ ] Eval score records exist per prompt version, and `docs/failure-modes.md` has an entry for every failure seen. **[Added 2026-12-22]**
- [ ] Approval rate, latency, cost and fallback rate visible per agent after the event. **[Added 2026-12-22]**

## Open items

- ~~**[Open]** Whether Stage 1 waits for the Stage 0 approval on offline events.~~ **[Decided 2026-10-05]** The default plan makes it wait, following the strategy's position that nothing is registered or promoted before permission exists. The planner may propose otherwise for a given event, and the lead approves that plan knowingly. Recorded in `workflow-engine.md`. The question stopped needing one permanent answer once the task list became per-event and approved.
- ~~**[Open]** Retry counts for transient failures.~~ **[Decided 2026-12-22]** 3 attempts; delays 30 s, then ×4 (2 min, 8 min), capped at 15 min; a helper job silent for 10 min is requeued and fails once its attempts are used. Revise from `docs/failure-modes.md`. In `apps/api/src/workflow/retry.py`.
- ~~**[Open]** Migration tooling.~~ **[Decided 2026-12-22]** Alembic, as the existing `0001_foundation` already uses. Migrations `0001`-`0003` exist.
- ~~**[Open]** Repo rename.~~ **[Decided 2026-10-05]** The product is **TinkerOps** and the repo is renamed `tinkerops` (`conventions.md`). This supersedes the ROUND 1 name TinkOps.
- **[Open]** Whether core team members get brief-edit access, which also determines whether a non-approver ever sees the stale-artifact confirmation (`ui-ux.md`, `roles-permissions.md`).
- **[To verify]** Portal form fields and whether the portal exposes student emails — the supervised first session, week 4. **[Updated 2026-12-22]** That the portal is a web interface is now confirmed (see the koottam-exporter note in week 4). The create-event form is still uninspected.
- **[To verify]** Whether TinkerHub permits automated access to the portal, for registration or for reading past events. **[Added 2026-12-22]**
- **[To verify]** GCP credit expiry date, and whether Cloud Run's always-free allowance covers ~43k monthly tick invocations once credits lapse (`deployment-ops.md`).
- **[To verify]** Tick p95 duration against the vCPU-second allowance, measurable once week 1 ships.
