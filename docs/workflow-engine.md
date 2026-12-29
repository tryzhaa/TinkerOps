# Workflow engine

Last updated: 2026-10-05 (planning step added) · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)
Each event moves through stages like a checklist with locks. A stage contains tasks. A task is one of four kinds: something the AI does, something an integration does, something a person approves, or something a person does by hand. **Which tasks an event needs is proposed by a planner agent and approved by the lead before any of them run** — the stage order is fixed, the task list is not. A stage only advances when its tasks are done and any required approval has been given. Changing the event's details marks everything built from the old details as out of date, so nothing stale gets published.

## Stages [Decided, from strategy §4]
| # | Stage | Month one? | Notes |
|---|---|---|---|
| 0 | Institutional approval | Yes | **Offline events only**; online events skip it |
| 1 | Portal registration | Yes | Helper job; stops before submit |
| 2 | Poster design | Yes | |
| 3 | Copy generation | Yes | Instagram, WhatsApp forward, LinkedIn |
| 4 | Distribution | No | Assisted/manual first; bot decision deferred |
| 5 | Registration drive | No | Needs portal session; cannot run unattended |
| 6 | Pre-event checklist | Yes | 10 default items |
| 7 | Volunteer mobilisation | No | |
| 8 | Event day | No | |
| 9 | Wrap-up | No | |
| 10 | Reporting | No | |
Stage order as run: 0 → 1 → 2 → 3 (2 and 3 share one approval item) → 4 → 5; stage 6 runs in parallel from event creation. **The stage order is fixed in code. The task list inside it is proposed per event** — see Planning below.

**Stage 1 waiting on Stage 0 — [Decided 2026-10-05]**, closing an item that had a week-4 deadline. The **default plan** makes stage 1 wait for the stage 0 approval on offline events, following the strategy's position that nothing should be registered or promoted before permission exists. The planner may propose otherwise for a specific event, and the lead approves that plan knowingly. This is why the question no longer needs one hardcoded answer for every event: the safe order is the default, and departing from it is a visible, approved decision rather than a code change.

## Task model [Decided]
`kind`: `agent` | `integration` | `approval` | `human`. `status`: `pending → ready → running → (awaiting_approval | blocked_on_helper | needs_human) → done`; side exits `failed`, `skipped`. Every task is exactly one kind.

`task_type` names *which* job it is, drawn from the **enumerated task catalogue** in code (`apps/api/workflow/task_catalogue.py`; the list is in `agents.md`). `depends_on` holds the task ids that must reach `done` first. Together these are what the planner proposes and what the lead approves — a task whose `task_type` is not in the catalogue cannot be created at all, by the planner or by anything else.

## Planning [Decided 2026-10-05]
The stage machine is fixed. The task list within it is proposed per event by the **planner agent** (`agents.md`, Agent 2) and approved before anything runs.

1. The brief is confirmed (command box or form).
2. The planner proposes a task graph: `(task_type, stage, depends_on, due_offset)` for each task, chosen only from the catalogue.
3. **Code validates it** — catalogue membership, resolvable dependencies, acyclicity, and presence of the non-cuttable tasks for the event's `mode`. An invalid plan is discarded without being shown to anyone.
4. The plan is stored as an artifact of kind `plan` and gets an `approval` row like any other artifact.
5. On approval the tasks are created and the first become `ready`. **Before approval, no task exists to run.**
6. **Fallback:** if the planner call fails, the free tier is exhausted, or validation fails, the engine uses the **default plan** — the fixed task set per `mode` and `event_type` that month one would otherwise have hardcoded. The plan artifact records `source = agent | rule` so the UI can say which happened, and the lead still approves it.

Two properties worth stating plainly, because they are what make an agent safe here:
- **The planner cannot invent work.** Its vocabulary is an enumerated list; anything else is a validation failure, not a new capability.
- **The planner cannot block the event.** Every failure path lands on the default plan. An AI outage degrades planning to a rule and changes nothing else.

Re-planning after a brief change is in Staleness below.

**Poster before portal [Decided 2026-12-29].** `portal_fill` waits on `render_poster_feed`, so the portal form is filled only once the poster has been made *and approved* (a render counts as done when its artifact is approved). Poster and portal used to run in parallel after the letter approval. Rule 5 of plan validation enforces it for any proposed plan, not only the default: a plan holding both tasks where the portal does not wait on the poster is discarded for the default plan. The stage numbers are labels; this order comes from dependencies. The portal job still stops before submit.

## Approval gates [Decided]
1. An artifact version is created (by an agent, or by a user edit).
2. An `approval` row is created `pending`. The lead is the only approver.
3. **Approve** → the version is locked and the dependent task becomes `ready`.
4. **Request changes** with feedback → an agent produces a redraft as a new version; or the lead **edits directly**, which creates a new version. Both need a fresh approval. Full history is kept.
5. **Reject** → the task fails with the reason; nothing proceeds.
6. No outbound integration call may run unless it references an `approved`, non-stale version. This is enforced in the single outbound interface, not left to each caller.
Gates start with everything gated and are relaxed only as a step proves reliable (approval rate in `agents.md`). [Decided, strategy §8]

## Staleness [Decided]
Every brief change increments `brief_version`. Artifacts record the version they were built from. When the brief changes, artifacts from older versions are marked `stale`, their approvals are voided, and affected tasks return to `pending`. Example: "move it to 4pm" changes only `starts_at`; the letter, poster, captions and portal values regenerate and need approval again. Already-**published** items cannot be recalled by the system; the UI warns before a change to an event with published artifacts.

**Re-planning [Decided 2026-10-05].** The rule above is deliberately blunt: it invalidates everything built from an older `brief_version`, which over-rebuilds. A venue typo does not need a new poster layout decision. So a `brief_version` increment also re-runs the planner over the **diff**, proposing the minimal set to rebuild.

The safety property is a containment rule: **the proposal may only ever be a subset of what the blunt rule would invalidate.** The planner can spare work; it can never spare an artifact the deterministic rule says is stale. Code enforces this by computing the blunt set first and intersecting. If the planner fails or its proposal is not a subset, the blunt set applies in full.

So "move it to 4pm" re-renders the poster and the letter at the new time, and does **not** re-run `poster_brief` to pick a layout again — while "change the theme" re-runs both, because the headline and layout were chosen from the theme.

## Helper-run tasks [Decided]
Tasks with `portal_*` or `render_*` create a `helper_jobs` row and sit in `blocked_on_helper` until claimed. OTP waits become `needs_human`. See `architecture.md`.

## Retries and failures
- Transient errors (AI rate limit, network): retry with exponential backoff, up to 3 attempts, then `failed` and visible in the UI. [Decided approach; counts **[Open]**]
- AI rate-limit exhaustion (free tier): task waits and retries later; the user can switch to manual editing at any time. [Decided]
- Portal layout change: job fails with a clear message; fallback is assisted copy-paste of approved values (`features/portal-registration.md`).
- Outbound actions carry an **idempotency key** (`event_id + artifact_id + channel`) so a retry never double-posts. [Decided]

## Waiting and scheduling
Reminders and "N days before" steps need a scheduler. The engine is **Cloud Scheduler calling `POST /internal/tick` every minute** [Decided 2026-10-04, ROUND 9; see `deployment-ops.md`]. Due times live in the database (`tasks.due_at`, `checklist_items.due_at`), so a missed tick is harmless — work is driven by `due_at`, not by tick arrival.

## Dry-run [Decided]
`events.is_dry_run = true` routes every outbound call to a stub that records what would have been sent. The AI provider is stubbed with fixtures too, so a rehearsal burns no free-tier quota and stays deterministic [Decided 2026-10-04, ROUND 8]. Stubbing is per-event and call-level, never a global switch, because two events can be in flight with different settings. Full approach in `testing-strategy.md`.

## Cancellation and edits
Cancelling an event marks open tasks `skipped`, voids pending approvals, and leaves history intact. Editing a brief after publish is allowed but triggers the staleness rule and a warning.

## Events and the audit log
Every state change, approval and helper job writes `audit_log`. The state machine is the only writer of `stage` and task status (single place to test).

**That single writer is also the single tracing point.** The same executor opens one Langfuse span per task regardless of kind — agent, integration, approval or helper wait — all nested under one root trace per event run (`events.trace_id`). No individual agent or adapter traces itself. Full span model in `agents.md`; redaction in `security-privacy.md`.
