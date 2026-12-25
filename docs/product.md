# Product: Club Operations Agent

Last updated: 2026-10-05 · Tags used in every doc: **[Decided]** (user confirmed), **[Open]** (needs a decision), **[To verify]** (depends on a fact not yet confirmed).

## Summary (plain language)
A web app that helps a student tech club run an event from idea to report. You describe the event in one sentence, the system turns it into a structured brief, drafts the letter, poster and captions, fills in the TinkerHub portal, and keeps a checklist. A person approves everything before it goes anywhere. The first real event is about one month away, so month one covers only the first half of that journey.

Source material: `docs/strategy.md` (original idea, kept local). This file and its siblings supersede it where they differ.

## Who it is for
- **Club lead** (the builder): creates events, is the **only approver**. [Decided]
- **Core team members**: use the app, own checklist items. [Decided]
- **Volunteers**: see their assigned role and tasks. [Decided]
- Not users: faculty advisor, mentors, students (no logins). [Decided]
Details: `roles-permissions.md`.

## What problem it solves
Running an event repeats the same chores: approval letter, portal entry, poster, captions, reminders, checklists, report. Details get retyped and drift between channels. The product keeps one **event brief** as the single source of truth and generates everything else from it.

## Principles
1. **Nothing leaves the system without an approved version.** [Decided]
2. **The brief is the single source of truth.** Changing it marks dependent drafts stale. [Decided]
3. **Agents only where judgement is needed** (command box, later brainstorming and knowledge assistant). The rest is a predictable state machine. [Decided, from strategy §1]
4. **A human is in the loop for anything fragile or personal**, such as the portal's OTP login. [Decided]
5. **Zero spend.** Free tiers only. [Decided]

## Month-one scope (first real event, ~1 month) [Decided]
| In | Feature spec |
|---|---|
| Command box and event brief (typed + browser voice input) | `features/event-brief-command-box.md` |
| Approval inbox (edit directly or request a redraft) | `features/approval-inbox.md` |
| Stage 0 principal-request letter (one simple template) | `features/institutional-letter.md` |
| Stage 1 TinkerHub portal registration (browser automation, stops before submit) | `features/portal-registration.md` |
| Stage 2 poster (feed, story, WhatsApp sizes, editable export) | `features/poster-design.md` |
| Stage 3 copy: Instagram caption, WhatsApp forward, LinkedIn post | `features/copy-generation.md` |
| Stage 6 pre-event checklist (10 default items) | `features/pre-event-checklist.md` |
| Mentor directory (names only), dry-run mode | `features/mentor-directory.md`, `features/dry-run-mode.md` |

Plain-language descriptions of every feature above, and of the deferred ones below, are in `features-overview.md`.

**Event types:** study jam, workshop, talk/seminar. Hackathon is out of month one. Single events only, no series. [Decided]

## Out of month one (build later; specs not yet written)
Distribution, registration drive, volunteer mobilisation, event day, wrap-up, reporting, analytics, planning and calendar, timetable scheduling, knowledge assistant, asset and template libraries, contacts, audit log, failure alerts, handover pack. Build order: `implementation-plan.md` [Decided 2026-10-05].

## Constraints
Solo builder · ~1 month to first event · zero budget · single chapter · English only · public GitHub repo · rendering and portal automation run on the lead's laptop. Constraints and their consequences are in `architecture.md` (month-one constraints, free-tier ceilings) and `security-privacy.md` (student data limits).

## Success measures (from strategy §11) [Open: targets not set]
Events run, students reached, hours saved, retention (student attends any later event), registrations vs attendance, feedback scores, golden-set pass rate, share of AI drafts approved without edits.
