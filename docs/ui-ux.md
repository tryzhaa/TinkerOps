# UI and UX

Last updated: 2026-10-04 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)

The app is event-centric: a short list of events is home, and opening one shows everything about it — stages, tasks, artifacts, checklist — on a single screen. The lead's daily loop is the approval inbox, where each pending artifact offers two clearly separate paths: edit it yourself, or write feedback and get a redraft. Those are different screens on purpose, because they produce differently-authored versions and the distinction matters for the approval-rate metric.

Phones matter for approving, ticking off checklist items and looking things up — the things that happen away from a desk. Creating a brief and editing artifacts stay usable on a phone but are shaped for a laptop. The riskiest UI moment is editing a brief that has approved artifacts, because that voids approvals and reopens tasks; it asks for confirmation first and names exactly what it will undo.

## Who uses which screens [Decided — see `roles-permissions.md`]

| Screen | Lead | Core | Volunteer |
|---|---|---|---|
| Event list | all events | assigned events | — |
| Event detail | full | full for assigned events, no budget | — |
| Command box / brief creation | yes | no | — |
| Brief editor | yes | no (month one) | — |
| Approval inbox | yes, only approver | sees pending, cannot decide | — |
| Artifact preview | yes | yes, assigned events | — |
| Checklist | all items | own items | own items only |
| Mentor / venue directory | yes | yes | — |
| Team management | yes | no | — |
| Student data | **nothing in the UI month one** | no | no |

Volunteers get a single screen: their assigned checklist items. They never see the brief, the budget or artifacts. This follows from `roles-permissions.md` and keeps the volunteer surface too small to leak anything.

**Never rendered anywhere in month one:** student emails, student phone numbers, OTP values, API tokens. There is no student-data screen at all, which makes the leak surface zero rather than small (`security-privacy.md`).

## Navigation [Decided ROUND 10]

**Event-centric.** A short event list is the landing screen; opening an event shows its full state in one place.

Chosen because the work is genuinely one-event-at-a-time at a couple of events per week. A dashboard was rejected as there is not enough activity to fill one, and an inbox-first home was rejected because it reads oddly when empty and makes seeing a single event's whole state an extra step.

```
Event list  ──>  Event detail
                   ├── Brief (view / edit)
                   ├── Stages & tasks (status, failures, retry)
                   ├── Artifacts (preview, version history)
                   └── Checklist (10 items, owners, due dates)

Top-level, outside events:
  Approval inbox   (count badge; the lead's daily loop)
  Directory        (mentors, venues — names only)
  Team             (allowlist and roles; lead only)
  Helper status    (persistent indicator, see below)
```

The approval inbox is top-level despite the event-centric model, because approvals arrive across events and chasing them event by event would be the wrong shape for the one thing done most often.

## The approval loop [Decided ROUND 10]

Per `workflow-engine.md`, an artifact version is created, an approval row goes `pending`, and the lead approves, requests changes, or rejects.

**Three explicit actions on a pending artifact:**

| Action | What happens | Result |
|---|---|---|
| **Approve** | Version locks; the dependent task becomes `ready` | Stage can advance |
| **Edit myself** | Opens an editor on the draft. Saving creates a new version authored by the lead | New version, fresh approval needed |
| **Request a redraft** | Opens a feedback box. An agent produces a new version from the previous one plus the feedback | New version, fresh approval needed |
| **Reject** | Task fails with the reason; nothing proceeds | Secondary action, visually separated |

**Edit and redraft are separate screens, reached by an explicit choice** [Decided ROUND 10]. A single screen offering both at once was considered and rejected: the two paths produce versions with different authorship (`artifacts.created_by` is the lead versus the agent), and that distinction feeds the approval-rate metric in `agents.md`. Making the choice explicit keeps the provenance unambiguous to the person making it, at the cost of one extra click on the app's most frequent action.

**Version history** is visible on every artifact: each version, who authored it, the approval decision, and the feedback note if there was one. This is a read of `artifacts` and `approvals` and needs no extra storage.

**Reject is deliberately underweighted** in the layout. Per `workflow-engine.md` it fails the task outright and nothing proceeds, which is rarely what is wanted — requesting a redraft almost always is. It stays available but is not a primary button.

## Stale artifacts and brief edits [Decided ROUND 10]

The most dangerous action in the app is editing a brief field on an event that already has approved artifacts. Per `workflow-engine.md`, that increments `brief_version`, marks dependent artifacts `stale`, voids their approvals and returns tasks to `pending`.

**Editing such a brief asks for confirmation first, naming exactly what will be undone:**

```
Changing the start time will:
  · void 4 approvals        letter, poster (feed), poster (story), Instagram caption
  · reopen 3 tasks          Stage 0 letter, Stage 2 poster, Stage 3 copy
  · 1 artifact is already published and cannot be recalled
                            Instagram caption, posted 2 days ago

                                        [ Cancel ]  [ Change anyway ]
```

The published-artifact line is the part that matters most: the system cannot recall what is already public (`workflow-engine.md`), so the only defence is telling the lead before they act, not after. A post-hoc banner was rejected for exactly this reason — it reports a cost already paid, and a brief edit can quietly undo a day of approvals.

Stale artifacts are visibly marked wherever they appear, not only on the event screen, so an approval queue cannot show a stale draft as if it were current.

## Progress, polling and waiting [Decided]

The app is online-only and updates by polling every few seconds (`architecture.md`). No WebSockets.

- **Task status is shown literally**, using the state names from `workflow-engine.md` rather than a generic spinner: `running`, `awaiting_approval`, `blocked_on_helper`, `needs_human`, `failed`. A lead who sees `blocked_on_helper` knows to check the helper; a spinner would tell them nothing.
- **No optimistic updates on state transitions.** The state machine is the only writer of `stage` and task status, so the UI shows what the server reports. Guessing would risk displaying an advance that did not happen.
- **Stalled work:** a job with no progress for 15 minutes shows a warning that the helper may be offline (`architecture.md`).
- **`needs_human` is loud.** The OTP wait is the case that blocks everything behind it, and the lead may be looking elsewhere when it arrives. The helper raises a desktop notification (`architecture.md`); the web UI makes the state unmissable on the event screen.
- **Failures are actionable, not just red.** A failed task shows `last_error` and a retry control, since transient AI rate limits and network errors are the common causes and retrying is usually the right response.

## Helper status [Decided]

A persistent indicator, visible on every screen, driven by `helper_status.last_seen` and `helper_status.version`:

| State | Shown as | Why it is distinct |
|---|---|---|
| Online, compatible | quiet "Helper online" | Normal; stays out of the way |
| Offline | "Helper offline — portal and rendering jobs will wait" | Approvals and brief edits still work; says so, so the lead does not think the app is broken |
| Online, version too old | "Helper needs updating — run `git pull` and restart" | Distinct from offline on purpose (`deployment-ops.md`); a stale helper that silently failed jobs would be far more confusing |

The offline message names what still works. Per `architecture.md` nothing is lost when the helper is down — jobs stay queued — and the UI should say that rather than imply failure.

## Screens for month one [Decided]

Derived from the month-one scope in `product.md`. Nothing here is speculative; each screen serves a stage that ships in month one.

1. **Event list** — title, type, date, stage, a count of pending approvals. Create button.
2. **Command box** — one text field, typed or browser speech input (voice is text by the time it reaches the agent, per `agents.md`). Shows the agent's clarifying question when fields are missing, then the assembled brief for confirmation before the event is created.
3. **Brief view and editor** — all required fields from `data-model.md`. Editing routes through the stale-artifact confirmation above.
4. **Event detail** — stages and their tasks with real status names, artifacts, checklist, in one scrollable screen.
5. **Approval inbox** — pending approvals across all events, oldest first, with a count badge.
6. **Artifact preview** — rendered letter PDF, poster images at all three sizes, caption and message text. Plus version history and the three actions.
7. **Checklist** — the 10 default items from `data-model.md`, with owner, due date, done state and a note field. The one screen volunteers see.
8. **Directory** — mentors and venues, names only, add and edit (names are editable with old names kept as aliases, per `data-model.md`).
9. **Team** — allowlist and roles; lead only.

**Empty states carry the first-run experience.** With no events, the event list is the onboarding: it explains the command box and offers one example sentence to try. An empty approval inbox says so plainly rather than rendering an empty table.

## Components and visual approach [Decided]

shadcn/ui on Tailwind, per `architecture.md`. shadcn is built on Radix primitives, so keyboard navigation, focus management and ARIA semantics come largely from the components rather than being hand-built — which is the main reason it is the right choice for a solo builder on this timeline.

**Recharts is in the stack but has no month-one use.** Analytics and reporting are out of month one (`product.md`), and no month-one screen plots anything. It stays listed for later rather than being installed now. Flagged here so nobody builds a chart to justify the dependency.

**Artifact preview is the one place needing custom work**, since it renders a PDF, three poster sizes and three text formats. Posters and letters are rendered by the helper via Playwright (`architecture.md`); the web app displays the resulting files and does not render them itself.

## Responsive behaviour [Decided ROUND 10]

Fully responsive, but effort is not spread evenly. The flows that must work well on a phone are **approvals, the checklist, and viewing an event**.

| Flow | Phone | Reasoning |
|---|---|---|
| Approve / request redraft | must work well | Approvals arrive while away from a desk; this is the most time-sensitive action |
| Checklist | must work well | Ticked off during setup and on event day, standing in a room |
| Event and artifact viewing | must work well | Looking something up mid-conversation |
| Command box | usable | Speaking an event description into a phone is plausibly the best input method; a short text field is easy to make work |
| Brief editor | usable, laptop-shaped | Many required fields; correct but not optimised on a small screen |
| Team, directory | usable | Infrequent, administrative |

Nothing is phone-hostile; the difference is where layout effort goes. Artifact *editing* on a phone is explicitly not a goal — posters and letters are reviewed on a phone and edited on a laptop.

## Accessibility [Decided]

Baseline for month one, honestly scoped to a solo builder with four weeks:

- **Keyboard operable throughout.** Inherited from Radix via shadcn/ui, then verified by hand on the approval loop, which is the path used most.
- **WCAG AA contrast** on text and interactive elements. Checked with a browser tool, not formally audited.
- **Visible focus indicators**; shadcn defaults kept rather than styled away.
- **Form fields labelled**, with errors associated to their field rather than only shown as a summary.
- **Status not conveyed by colour alone.** Task states carry their name as text, which the literal-status decision above already provides.
- **Images have alt text**; generated posters get alt text derived from the brief.

**Explicitly not month one:** screen-reader testing on real assistive technology, a formal WCAG audit, reduced-motion handling beyond what shadcn provides. Stated so the gap is known rather than assumed covered.

## Open items

- **[Open]** Whether core team members get brief-edit access, and therefore whether the stale-artifact confirmation needs to appear for a non-approver who cannot see the approvals they are voiding. Follows the `roles-permissions.md` open item on granting event-creation permission to core.
- **[Open]** Whether the approval inbox groups by event or stays a flat oldest-first list. Flat is assumed; revisit if two events in flight makes it confusing.
- **[To verify]** Browser speech recognition support on the lead's actual phone and browser. The command box must stay fully usable by typing if it is unavailable.
- **[To verify]** How a rendered poster at story aspect ratio reads on a phone preview, once the first real poster exists.
