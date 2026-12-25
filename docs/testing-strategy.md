# Testing strategy

Last updated: 2026-10-05 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)

Four things can realistically break this project: the AI inventing a wrong brief, the state machine silently corrupting an event mid-flight, row-level security leaking student data, and a rehearsal accidentally messaging real students. The test suite targets exactly those four and defers everything else. Unit tests cover agent logic and redaction; integration tests run the state machine against a throwaway Postgres container in CI; a dedicated RLS suite proves non-lead roles cannot read student data; and dry-run mode stubs every outbound call plus the AI itself, so the whole pipeline can be rehearsed the night before an event at zero cost and zero risk.

Scope discipline matters here. One person has four weeks and succeeds if one real event runs end to end. A testing apparatus with visual-regression baselines and a browser E2E suite would consume the month it is meant to protect, so those are deferred in writing, with reasons.

## Decisions inherited from other docs

This doc does not re-decide these. If a number here ever disagrees with its source, the source wins.

| Decision | Source | Value |
|---|---|---|
| Coverage targets | `conventions.md` | 70% overall, 80% on critical paths (state machine, agents, approval gates) |
| Test folder layout | `conventions.md` | `tests/unit/` and `tests/integration/` per app; integration runs against a real DB |
| Test file naming | `conventions.md` | `test_*.py` (Python), `*.test.ts` (TypeScript), mirroring the source path |
| Golden set size | `agents.md` | ~15 scenarios for the command box, growing as AI steps ship — planner in week 2, specialists in weeks 3-4 |
| Golden set gating | `agents.md` | Block merge on command box **or planner** failure; warn only on copy tone |
| Golden set trigger | `agents.md` | Runs only on commits that change a prompt or agent code |
| Provider bake-off | `agents.md` | Golden set across 2-3 free-tier candidates; provider chosen before month one ships |
| Approval rate metric | `agents.md` | Share of drafts approved unedited, per output type; target set after 3-5 real events |
| Dry-run scope | `data-model.md` | `events.is_dry_run` is a per-event column, so stubbing is call-level and flag-checked |
| Prompt safety | `agents.md`, `security-privacy.md` | No student emails in prompts, ever, including in test fixtures |

## The pyramid, applied to this project

```
        /   dry-run rehearsal   \     1 per event type, slow, highest confidence
       /    integration + RLS    \    ~30 tests, real Postgres, medium speed
      /         unit tests         \  ~80 tests, fast, no DB
```

The shape is deliberately bottom-heavy. The expensive layer is a rehearsal the lead runs by hand before a real event, not an automated browser suite.

## Layer 1: unit tests (fast, no database) [Decided]

Location: `apps/api/tests/unit/`, `apps/helper/tests/`. Run on every commit; must finish in seconds.

**Command box agent logic** — the one genuinely non-deterministic component, so its deterministic parts get the most coverage:
- Tool-call sequencing within the 6-step limit; assert the loop halts rather than looping.
- `resolve_date` against the chapter timezone: "next Friday 3pm", "tomorrow", end-of-month edge cases, and a date already in the past.
- `lookup_mentor` / `lookup_venue` alias matching ("Arjun" matches "Arjun K"), and the no-match path that asks rather than inventing.
- Brief validation: every required field missing in turn, asserting the agent asks for it and never guesses.
- Patch semantics: "move it to 4pm" changes `starts_at` and nothing else.

**Planner validation — the rail that makes an agent safe, so it is tested like a security boundary** [Decided 2026-10-05]:
- A plan naming a `task_type` outside the catalogue is rejected, not repaired.
- A plan whose `depends_on` names a task absent from the same plan is rejected.
- A cyclic plan is rejected (direct two-task cycle and a longer one).
- An offline event whose plan omits `draft_letter` is rejected.
- Planner call raises, times out, or returns unparseable output → the **default plan** is used, `source = rule`, and the event still progresses. Asserted per failure mode, because this is the path that must never block an event.
- The re-planning containment rule: given a brief diff, assert the planner's proposed rebuild set is a **subset** of the blunt staleness set, and that a proposal which is not a subset is discarded in favour of the blunt set.
- No task row can be created with a `task_type` outside the catalogue, by any code path, not just the planner.

**Specialist agent loops** [Decided 2026-10-05]:
- `check_constraints` returning "too long" causes a retry within the 4-step limit, and the loop halts at the limit rather than spinning.
- A caption that passes constraints on the first try makes no second call (no wasted free-tier quota).
- `get_prior_approved_copy` returns only **approved**, non-stale artifacts for the requested channel.

**Tracing** [Decided 2026-10-05]:
- The step executor opens exactly one span per task attempt; a retried task produces repeated spans under the same root, not a new root.
- A helper job's span nests under the event's `trace_id` rather than starting an orphan trace.
- An approval span contains the approver's `role` and no email or `user_id` — asserted in the redaction suite below, since this is where a leak would be silent.

**Output schema guardrails:**
- Pydantic validation accepts well-formed model output and rejects malformed output.
- The one-retry-then-visible-failure path from `agents.md`: assert exactly one retry, then a surfaced error rather than a silent fallback.
- Length limits per output type (Instagram caption cap, WhatsApp message length).

**Redaction helpers (security boundary):**
- Given a log line containing a student email, an OTP, an API token, or a phone number, assert the scrubbed output contains none of them.
- Given a Sentry error payload with student data in context, assert it is stripped before send.
- This suite is cheap and prevents the failure mode that is hardest to notice after the fact.

**Explicitly not unit tested:** Pydantic field types the framework already enforces, trivial getters, and prompt file loading.

## Layer 2: integration tests (real Postgres) [Decided]

Location: `apps/api/tests/integration/`. Slower; runs on every PR.

**Database: Docker Postgres + pgvector in CI** [Decided ROUND 8]. A throwaway container per CI run, migrations applied fresh, dropped afterwards.

Rationale: RLS is a Postgres feature and cannot be mocked — a mocked client would happily return rows that real RLS forbids, which is precisely the bug worth catching. Running against the live Supabase project was rejected because tests would race against real event data, consume the 500 MB free-tier cap, and interact badly with the 1-week inactivity pause.

**Planning and the plan gate** [Decided 2026-10-05]:
- An event with an unapproved plan has **no runnable tasks**; assert nothing becomes `ready` before plan approval.
- Approving the plan creates exactly the proposed tasks with the proposed `depends_on`, and the first become `ready`.
- Same brief text, `mode = offline` vs `mode = online` → plans differ on the Stage 0 letter tasks.
- The default plan for an offline event has Stage 1 waiting on the Stage 0 approval (the decision recorded in `workflow-engine.md`).
- A plan goes `stale` on a `brief_version` increment like any other artifact.

**State machine (the silent-corruption risk):**
- Every legal transition across all 11 stages, 0 through 10 (see the stage table in `workflow-engine.md`). Month-one stages are 0, 1, 2, 3 and 6; the rest are defined but inert, and their transitions are still tested.
- Every illegal transition is rejected and leaves the event unchanged — no half-applied state.
- Crash recovery: a task left `running` when the process died is reclaimed on the next tick rather than stranded.
- Retry and backoff: a failing task increments `attempts`, records `last_error`, and stops at the limit instead of looping.
- Multi-day waits: a task with a future `due_at` is not claimed early.

**Artifact versioning and approval:**
- Approving a version locks it; a later edit forks a new version requiring a fresh approval.
- A brief change bumps `brief_version` and sets `stale = true` on artifacts built from the older version.
- `prompt_version` is recorded on both the artifact and its approval, so a decision can be traced to an exact prompt.
- Rejecting with a note stores the note and writes an `audit_log` row containing it (per `security-privacy.md`).

**Helper job queue:**
- A queued job is claimed exactly once, even with two pollers running.
- A job that needs human input lands in `needs_human` rather than failing.
- `helper_status.last_seen` drives the offline-helper state the UI shows.

## Layer 3: RLS suite (security boundary, its own file) [Decided]

Location: `apps/api/tests/integration/test_rls.py`. Separate from other integration tests because it is the one suite worth over-covering — a mistake here leaks student personal data.

Per `roles-permissions.md` and `security-privacy.md`, student data is lead-only. For each role (lead, core, volunteer), assert reads against `students`, `registrations`, `attendance`, and `feedback_responses`:

| Table | lead | core | volunteer |
|---|---|---|---|
| `students` | rows returned | **zero rows** | **zero rows** |
| `registrations` | rows returned | **zero rows** | **zero rows** |
| `attendance` | rows returned | **zero rows** | **zero rows** |
| `feedback_responses` | rows returned | **zero rows** | **zero rows** |

Also asserted:
- `chapter_id` isolation: a second chapter's rows are invisible even to a lead of the first chapter.
- Core team reads only events they are assigned to; an unassigned event returns zero rows.
- Volunteers read only checklist items assigned to them, and cannot read the event brief or budget.
- Writes follow reads: a role that cannot read a row cannot update or delete it.
- `audit_log` is readable by lead only, and is append-only (an update attempt fails).

A zero-row assertion is the right shape here. An authorization test that checks for an error message can pass while RLS silently returns data through a different code path; asserting the row count is zero cannot.

## Layer 4: dry-run rehearsal [Decided]

Dry run is a safety mechanism, not a test type — but it is how the full pipeline gets exercised end to end, so it belongs here.

**Mechanism:** every outbound adapter checks `events.is_dry_run` on the event it is acting for, logs the payload it *would* have sent, and returns a synthetic success. Stubbing is call-level, not a module swap, because the flag lives per event — two events can be mid-flight with different settings, so a global switch would be wrong.

**Stubbed in a dry run:**
- WhatsApp Cloud API sends
- Instagram Graph API posts
- Google Calendar writes
- Email sends
- TinkerHub portal submission
- **AI provider calls** [Decided ROUND 8] — dry runs return canned fixtures for letters, captions, and poster briefs

AI stubbing was chosen so rehearsals burn zero free-tier quota, run instantly, and stay deterministic across repeats. The tradeoff is accepted and stated plainly: **a dry run does not prove the live model still writes good copy.** Draft quality is checked separately by the golden set in CI and by the approval-rate metric on real events.

**Not stubbed:** database writes. A dry run creates real rows (flagged `is_dry_run`) so stage progression, artifact versioning, and the approval inbox can be inspected afterwards.

**Rehearsal procedure before a real event:** create a dry-run event of the same type, drive it through all 8 stages, confirm every artifact renders and every approval gate appears, read the stubbed payload log to verify what would have gone out, then delete the dry-run event.

One rehearsal per event type (study jam, workshop, talk) is the acceptance bar before the first real event.

## Layer 5: golden test set [Decided — see `agents.md`]

Owned by `agents.md`; summarized here for completeness. ~15 scripted scenarios drawn from real past events, each recording input, expected tool calls in order, and expected brief fields. Runs in GitHub Actions via promptfoo on commits touching prompts or agent code. Blocks merge on command-box **or planner** failure; warns only on copy tone, since the approval gate already catches tone.

Grows with each AI step rather than at the end: planner scenarios land in week 2, specialist scenarios in weeks 3-4. The scenario lists are in `agents.md` so they live beside the prompts they test.

Scenarios containing real mentor names are stored outside the public repo. No student emails appear in any scenario.

## Test data [Decided]

**Per-test factory helper** [Decided ROUND 8]. A small helper in `apps/api/tests/factories.py` builds exactly the rows a test needs — chapter, profile, event, artifact, student — and the transaction rolls back afterwards.

Chosen over a shared `seed.sql` because shared fixtures couple tests to each other and drift out of sync with the schema. Each test states its own preconditions, which also makes it readable as documentation.

Test student records use a reserved email domain (`@test.invalid`, which cannot resolve) so a fixture leaking into a real send fails loudly rather than reaching a person.

## Coverage [Decided — see `conventions.md`]

70% overall, 80% on critical paths (state machine, agents, approval gates), measured in CI. No second target is defined here.

Coverage is a floor, not a goal. The RLS suite and the state machine deserve near-complete coverage regardless of what the percentage says; a CRUD route with 60% coverage and no logic in it is fine.

## CI pipeline [Decided]

On every PR:
1. Lint and format (Black, isort, Ruff, Prettier, ESLint) — blocks on failure per `conventions.md`.
2. Unit tests — blocks on failure.
3. Spin up Postgres + pgvector, apply migrations, run integration tests including the RLS suite — blocks on failure.
4. Coverage report against the 70/80 thresholds — blocks on failure.
5. Golden set via promptfoo, **only if** prompts or agent code changed — blocks on command-box or planner failure, warns on copy tone.

Detail of workflow files, caching, and secrets belongs to `deployment-ops.md`.

## Deferred, with reasons [Decided to defer]

- **Poster and letter pixel snapshots.** Font rendering differs between a laptop and a CI runner, so pixel diffs fail for reasons unrelated to the code and get muted, which is worse than not having them. Instead, assert the template received the correct values (right date, right venue, right mentor, right palette id) and leave the visual check to the human approval gate that already exists for every poster.
- **Frontend component tests.** The month-one UI views artifacts and records approvals; it holds little logic of its own. The dry-run rehearsal covers the path that matters. Revisit when the UI gains real client-side logic.
- **Automated portal tests.** There is no TinkerHub staging instance, the OTP arrives by SMS, and the design deliberately halts automation before submit so a human presses the button. A flow whose final step is intentionally manual cannot be meaningfully automated end to end. Form-fill logic is unit tested offline against fixture HTML; the supervised first session is the real verification. **[To verify]**: portal form fields, discovered in that session.
- **Ragas faithfulness checks.** The knowledge assistant is not a month-one feature.
- **Load and performance testing.** Single chapter, a couple of events per week, one approver. There is no load to test.
- **Chaos testing.** Out of proportion to a one-person project on free tiers.

## Acceptance bar before the first real event [Decided]

- [ ] Unit suite green; coverage at or above 70/80.
- [ ] Integration suite green against Docker Postgres, including every illegal state transition.
- [ ] RLS suite green: zero rows for core and volunteer on all four student tables.
- [ ] Golden set green on the chosen provider; provider decision recorded in `agents.md`.
- [ ] One full dry-run rehearsal completed per event type, stubbed payload log reviewed by the lead.
- [ ] Redaction verified by hand: trigger a real error containing a student email, confirm Sentry received it scrubbed.
- [ ] **One full dry-run trace read end to end in Langfuse**: a single root trace covering brief → plan → approval → letter → helper render → approval, with no orphan traces, and no email, `user_id`, OTP or session token anywhere in span metadata. [Decided 2026-10-05]
- [ ] Dry-run events deleted; no `is_dry_run` rows left in the database.

## Open items

- **[Open]** Whether the golden set grows to cover the letter generator in month one or waits until copy generation ships. Depends on how much of the letter remains a fixed template.
- **[To verify]** Portal form fields and whether the portal exposes student emails — found in the supervised first session, then reflected in the helper's offline fixture tests.
