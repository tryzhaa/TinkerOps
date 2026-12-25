# Features overview

Last updated: 2026-10-05

## How to read this

Plain-language description of all 26 features, grouped by when they get built rather than alphabetically, so reading top to bottom follows the build order. (26 since 2026-10-05, when `event-planner` was added.)

**This file is a map, not an authority.** Each entry names the core doc that governs the feature's actual behaviour. If this file and that doc disagree, the doc is right and this is stale.

Six features near the bottom have no committed design yet beyond a sketch in `strategy.md`. Their entries say so. Don't mistake a short description for a decided design.

---

## Month one, week 2 — the brief and the approval loop

### event-brief-command-box
You type one sentence — "Study jam on Git, next Friday 3pm, Lab 2, mentor Arjun" — and it becomes a complete, structured event brief. If something required is missing, it asks you once, listing everything it needs rather than interrogating you field by field. Follow-up corrections work the same way: "move it to 4pm" changes only the time.

**Why it exists:** every later artefact is generated from the brief, so getting the brief right once stops the same details being retyped into a letter, a poster, a caption and a portal form, drifting slightly each time.

**Governed by:** `agents.md` (the agent and its tools), `data-model.md` (the brief's fields)

### event-planner
Once your brief is confirmed, this proposes the to-do list for *this* event rather than running a fixed one — an offline event needs the principal's letter, an online one doesn't, and a talk may not warrant a LinkedIn post. You see it as a to-do list and approve it before anything starts.

**Why it exists:** the stage order is the same every time, but the jobs inside it are not, and hardcoding every combination means a code change each time an event type behaves slightly differently.

**Worth knowing:** it can only pick from a fixed menu of job types written in code — it cannot invent a job — and if it fails or the AI quota runs out, the system falls back to a standard list per event type, so it can never stall an event. It is also first on the cut list for month one, precisely because that fallback is already the old behaviour.

**Governed by:** `agents.md` (the agent), `workflow-engine.md` (Planning, and the gate the plan passes)

### approval-inbox
One queue holding everything waiting on your decision — letters, posters, captions, portal values. For each item you approve it, edit it yourself, ask for a redraft with feedback, or reject it. Every version is kept with who wrote it and what you decided.

**Why it exists:** this is the feature that makes the rest trustworthy. Nothing reaches a student or a principal without passing through here.

**Governed by:** `workflow-engine.md` (the gate), `ui-ux.md` (how the screen behaves)

### pre-event-checklist
Ten standard items per event — mentor confirmed, venue booked, projector tested, volunteers assigned, and so on — each with an owner and a due date. Runs in parallel with everything else from the moment the event is created. This is the one screen volunteers see.

**Why it exists:** the chores that sink an event are mundane and easy to forget under time pressure.

**Governed by:** `data-model.md` (the ten default items), `roles-permissions.md` (who sees what)

### mentor-directory
A list of mentor and venue names you maintain yourself. Names only — no phone numbers or emails. Old names are kept as aliases, so "Arjun" still matches after you've corrected it to "Arjun K", and past events stay consistent.

**Why it exists:** the command box matches what you type against this list instead of inventing a mentor or silently misspelling one.

**Governed by:** `data-model.md`

---

## Month one, week 3 — the letter, and rehearsing safely

### institutional-letter
Drafts the principal-request letter for an offline event from one base template filled from your brief, then renders it as a print-ready PDF you print and get signed. AI is used only to word any extra details you mention, like a resource request — the base letter needs no AI call at all.

**Why it exists:** for an offline event this is the blocker. No letter means no permission, which means no event. It's also the most self-contained useful thing the system does.

**Governed by:** `agents.md`, `workflow-engine.md` (Stage 0)

### dry-run-mode
A switch on an individual event that makes every outbound action pretend. WhatsApp messages, Instagram posts, calendar entries, emails, portal submissions — all logged as "this is what would have been sent" and none actually sent. AI calls are faked too, returning canned drafts, so a rehearsal costs nothing and gives the same result every time.

**Why it exists:** it lets you run a whole event through the system the night before, start to finish, without messaging a single real student.

**Worth knowing:** because the AI is faked during a rehearsal, a dry run proves the *pipeline* works — it does not prove the live model is writing good copy. That's checked separately.

**Governed by:** `testing-strategy.md`

---

## Month one, week 4 — promotion, and the portal

### poster-design
Fills a hand-designed template with your event's details and renders it at three sizes: Instagram feed, Instagram story, and a WhatsApp-shareable version. The AI picks only from a fixed menu — which layout, which accent colour from the club palette, how to word the headline. It never generates imagery.

**Why it exists:** template-first is what stops posters looking AI-made. Variety comes from layout and colour choices, not generated art.

**Worth knowing:** templates cover study jam, workshop and talk. Hackathons are out of month one.

**Governed by:** `agents.md`, `architecture.md` (rendering)

### copy-generation
Writes the text that goes with the poster: an Instagram caption with hashtags, a short forward-friendly WhatsApp message, and a LinkedIn post.

**Why it exists:** the poster is useless without the words around it, and writing three versions of the same announcement by hand is pure repetition.

**Worth knowing:** it checks its own work against each channel's length limit and trims before handing over, and it reads captions you've already approved so the voice stays consistent between events.

**Worth knowing:** posters and captions share **one** approval — you see them together and approve them as a set, rather than approving a poster and then separately approving its caption.

**Governed by:** `agents.md`, `workflow-engine.md`

### portal-registration
Fills in the TinkerHub portal event form from your brief, using a browser on your own laptop, then **stops before submitting** so you read it and press the button yourself. You type the login OTP straight into the portal page; it never passes through the system.

**Why it exists:** portal entry is fiddly, repetitive, and easy to file under the wrong category.

**Worth knowing:** this is the riskiest piece of month one and the first thing to cut if time runs short. The fallback is copy-pasting the approved values in by hand, which costs about fifteen minutes. Nobody has inspected the portal form yet, so some details here will change.

**Governed by:** `architecture.md` (the laptop helper), `workflow-engine.md` (Stage 1)

---

## After month one, in dependency order

These are ordered by what makes the next one possible, not by appeal.

### distribution
Publishes the approved poster and copy to Instagram, sends the WhatsApp message, posts to LinkedIn, emails faculty where appropriate, and logs what actually went where.

**Why it's next:** it unlocks the value of the posters and captions month one already built.

**Worth knowing:** WhatsApp's official API cannot post into groups. So groups work by preparing the message and poster for you to forward with one tap, while individuals get proper one-to-one sends. That's a deliberate design choice, not a gap to be fixed later.

**Governed by:** `architecture.md`

### registration-drive
Pulls registration counts from the portal on a schedule, shows the trend, and breaks numbers down by department and year. If sign-ups lag with the event approaching, it fires a nudge sequence — reminder posts, fresh copy, targeted messages to departments that haven't responded.

**Why it's here:** needs a live portal session, so it can't run unattended until portal access is solid.

### event-day
Captures attendance against the registration list, lets volunteers upload photos and clips from their phones into the event's folder, and runs the checklist live so you can see what's still outstanding mid-event.

**Why it's here:** **everything measurable depends on attendance data existing.** Nothing downstream can be built until this is.

### wrap-up
Sends the feedback survey to attendees and chases non-responders, picks the best photos and publishes a recap, shares slides and recordings, and sends thank-you messages to the mentor, volunteers and faculty.

**Why it's here:** produces the written record that reporting and the knowledge assistant later read.

### reporting
Assembles the formal event report — objectives, attendance, outcomes, photos, budget — as a clean PDF for the principal and faculty advisor, updates the portal's own report format, and rolls individual events up into monthly and annual club reports.

**Why it's here:** needs attendance from event-day and feedback from wrap-up.

### analytics
Registrations against actual attendance, retention (whether a student comes back to a later event), new versus returning faces, which channel actually drives sign-ups, feedback scores and themes, volunteer participation, budget planned against spent, and where the workflow keeps getting stuck.

**Why it's here, and not sooner:** retention means attending a *later* event, so it needs several events of history before it can say anything. Built early, it would be a dashboard of zeroes. This is the most-requested-too-early feature.

### volunteer-mobilisation
Assigns named roles per event — registration desk, photography, hosting support, crowd management — and messages each volunteer their role, time and place automatically. Includes an explicit photo shot list. Reminders the evening before and the morning of. Unaccepted roles escalate to you.

**Why it's here:** independent of the rest, so it slots in whenever the team is big enough to need it.

### knowledge-assistant
Ask questions about your own club's history — "what went wrong at our last hackathon?", "what's the policy on venue booking?" — and get answers that cite which document and event they came from. If the documents don't contain the answer, it says so rather than guessing.

**Why it's here:** needs documents to search, which means reports and feedback from wrap-up and reporting must exist first. Starts simple by reading everything at once, and only adds proper search once the collection outgrows that.

**Worth knowing:** student names are stripped from feedback before it's indexed.

### planning-ideation-calendar
Monthly themes with candidate events under each. Suggests event ideas informed by what actually worked — past attendance, retention, feedback — rather than generic ideas, each with a difficulty and resource estimate and the kind of mentor it needs. Approved ideas become briefs directly. Keeps monthly and yearly calendars current and pushes entries to teammates.

**Why it's here:** the suggestions are only as good as the history behind them.

### timetable-scheduling
You upload your college timetable, academic calendar and exam schedule — a PDF, spreadsheet or even a photo — and it extracts the structure. Then any proposed date gets checked against exams, lab hours and holidays, and it suggests slots when your target departments and years are actually free. Conflicts come with the reason: "S5 CSE has an internal exam that morning."

**Why it's last:** needs AI that can read images, and a confirmation step since extraction from a photo won't be perfect. Lowest pressure of anything here.

---

## Supporting features

Built alongside whatever needs them rather than as milestones of their own. **The six below have no committed design yet beyond a sketch** — treat these as intent, not decisions.

### audit-log
A permanent record of who did what and when: every brief edit field by field, every approval and rejection with its feedback, every task that changed state, every helper job. Append-only, visible to you alone.

**Status:** the table and its rules are already designed in `data-model.md` and `roles-permissions.md`; a screen to browse it is not.

### asset-library
Every poster, photo set, letter and report filed against its event and searchable, so last year's materials are findable.

**Status:** sketch only.

### template-library
Letter wordings, checklist sets, poster layouts and message formats, versioned and reusable, so each event type inherits the right starting point.

**Status:** sketch only.

### contact-cohort-manager
Students, volunteers, mentors and faculty, tagged by department and year, so outreach can be aimed at the people an event is actually for.

**Status:** sketch only. Note that student contact details are lead-only and never appear in prompts or logs, so this is more restricted than it sounds.

### failure-alerts
If a publish or a portal call fails, you're told immediately rather than finding out when something didn't happen.

**Status:** sketch only. For now failures surface in the app where you're already looking; push and email alerts come later.

### handover-pack
An export of templates, contacts, calendars and playbooks for whoever leads the club next, paired with the knowledge assistant so they can ask about the club's history as well as inherit its files.

**Status:** sketch only. Depends on the knowledge assistant existing.

---

## Where the binding detail lives

| Doc | What it governs |
|---|---|
| `product.md` | Scope — what's in month one and what isn't |
| `workflow-engine.md` | Stages, approval gates, what happens when the brief changes |
| `data-model.md` | Every field and table these features read and write |
| `agents.md` | Everything AI-related: prompts, the command box, the planner, the specialists, quality checks, tracing |
| `architecture.md` | Where each piece runs, including the laptop helper |
| `roles-permissions.md` | Who can see and do what |
| `security-privacy.md` | Student data, secrets, what never gets logged |
| `ui-ux.md` | How the screens behave |
| `testing-strategy.md` | Dry-run, and how any of this is verified |
| `deployment-ops.md` | How it ships and what breaks it |
| `implementation-plan.md` | The week-by-week order, and what gets cut first |
