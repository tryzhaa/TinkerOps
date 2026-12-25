# Club Operations Agent — Strategy Document

An agentic workflow orchestrator for running a student tech club end to end. Each event is a case that moves through defined stages; AI agents perform the creative and administrative work, integrations push the output into the real apps, and the club lead approves at gates.

---

## 1. Form Factor and Architecture

**Recommendation: a web application built as a Progressive Web App (PWA) first; native Flutter apps later, only if users ask for them.**

The automation cannot live on a phone whatever the client looks like: Android and iOS kill background apps, phones go offline, phones cannot receive webhooks, and API keys shipped inside an app can be extracted. So the real architecture is a **backend server that runs all automation** and a **client that is only the interface** for viewing, approving and editing.

For the client, web wins for this project because a new campus lead opens a link and starts with no install or store review; fixes reach every college instantly; most of the work (analytics, calendars, checklists, reports, templates) is desktop-shaped; and a PWA still installs to the home screen, receives push notifications and opens the camera for event-day photo uploads. WhatsApp carries most alerts anyway. Flutter's web build is avoided for the main site because its canvas rendering makes text-heavy dashboards and forms slower and less accessible.

**What this class of software is called:** an agentic workflow orchestration platform, or an AI-powered operations platform with human-in-the-loop approvals.

**Core engine:** a per-event state machine. Every event advances through stages — Approval, Registration, Design, Promotion, Pre-event, Live, Wrap-up, Reporting. Each stage holds tasks; each task is either an agent action, an integration call, or a human approval. Nothing auto-publishes without passing an approval gate.

**Layers:**

- **Orchestration** — per-event state machine run on a durable workflow engine (Inngest or Trigger.dev), handling multi-day waits, schedules, retries and resuming after crashes.
- **Agents** — tool-calling LLM agents for poster briefs, captions, letters, reports, brainstorming and answering questions about club documents.
- **Integrations** — poster rendering (Playwright), Instagram Graph API, WhatsApp, TinkerHub portal, Google Calendar, email, PDF generation.
- **Data** — events, tasks, checklists, contacts, volunteers, attendance, assets, budgets, analytics, plus an index of club documents (past reports, guidelines, FAQs, feedback).
- **Evaluation** — a golden test set run in CI on every prompt or agent change, plus production tracing of cost, latency and approval rate (see Section 7).
- **Interface** — dashboard, approval inbox, checklist views, analytics views, knowledge search.

---

## 2. Tech Stack

| Tool | Why this one | Alternative |
|---|---|---|
| **Next.js (React)** | Handles pages, routing and server logic in one framework, and is the most in-demand React skill on fresher resumes. | **SvelteKit** — lighter and simpler, but a smaller ecosystem and fewer jobs. |
| **TypeScript** | Types catch bugs before they reach users, which matters when many colleges depend on the app. | **JavaScript** — faster to start, but errors surface later, at runtime. |
| **Tailwind CSS** | Styling directly in components makes building a consistent dashboard fast. | **CSS Modules** — plain scoped CSS, familiar but slower to build with. |
| **shadcn/ui** | Ready-made, good-looking components that you own and can customise freely. | **Material UI** — complete library, but looks generic and is harder to restyle. |
| **Recharts** | Clean analytics charts in React with very little code. | **Chart.js** — more chart types, but less natural in React. |
| **Python** | Richest tooling for AI, PDFs, scraping and data analysis, and it matches the ML projects on the resume. | **Node.js (TypeScript)** — one language everywhere, slightly weaker for PDFs and scraping. |
| **FastAPI** | Fast, modern Python framework that generates API docs automatically from the code. | **Django** — more built in (e.g. admin panel), but heavier and slower to change. |
| **Inngest / Trigger.dev** | Durable workflow engine built for multi-day steps like "wait until 24 hours before the event, then remind," with retries and crash recovery built in, replacing most custom queue code. | **Temporal** — the most powerful option, but heavier to run; or **Redis + ARQ** — simpler, but retries and long waits must be hand-built. |
| **pgvector + Postgres full-text search (in Supabase)** | Stores past events, reports and feedback as embeddings for meaning-based search, while full-text search catches the exact names, dates and event titles that vector search tends to miss. Both live in the same database. | **Pinecone** — a dedicated vector database, but an extra service and cost at this scale, and keyword search would still need to be added separately. |
| **Supabase (Postgres)** | Database, login, roles and file storage in one service, with row-level security keeping each college's data separate. | **Firebase** — great real-time features, but its document database makes relational queries like retention painful. |
| **Claude API** | Strong writing quality and reliable tool calling for captions, letters and reports. | **OpenAI API** — comparable capability and pricing; a matter of preference. |
| **Playwright** | Renders HTML/SVG templates into posters and PDFs with full design control, one engine for both. | **Canva API** — nicer design tooling, but autofill needs Canva Enterprise. |
| **WhatsApp Cloud API** | Meta's official, free-to-host route for WhatsApp Business messaging. | **Twilio** — easier setup and better docs, but adds a fee on top of Meta's pricing. |
| **Instagram Graph API** | The only official way to publish to Instagram business accounts. | None officially; scraping-based tools risk account bans. |
| **Vercel** | Deploys Next.js with zero configuration, since the same company makes both. | **Netlify** — similar experience, slightly weaker Next.js support. |
| **Sentry** | Reports errors from both the website and the backend as they happen, with the stack trace and the user affected. | **Self-hosted logging** (e.g. Grafana + Loki) — free and flexible, but much more to set up and maintain. |
| **Langfuse** | Records every AI call — prompt, response, latency, cost and whether the output was approved — giving a measurable AI quality metric and the cost/latency dashboard with no custom build. | **LangSmith** — similar tracing and evaluation, but tied more closely to the LangChain ecosystem. |
| **promptfoo** | Runs the golden test set of scripted scenarios in CI and fails the build when a prompt change breaks expected behaviour. | **Hand-written pytest assertions** — no new tool, but no side-by-side comparison between prompt versions. |
| **Ragas** | Scores knowledge-assistant answers for faithfulness to the retrieved documents, so the agent does not invent past events or policies. | **LLM-as-judge prompts in promptfoo** — one tool fewer, but the metrics are home-made and less standard. |
| **GitHub Actions** | Runs automated tests on every change and blocks broken code from reaching the colleges that depend on it. | **GitLab CI** — equally capable, but only natural if the code lives on GitLab. |
| **Vercel preview deployments** | Every pull request gets its own live preview link, so changes are checked before release. | **Netlify deploy previews** — the same idea on Netlify. |
| **Railway / Render** | Simple hosting for the FastAPI server and background worker, free or cheap to start. | **AWS / GCP** — far more control and scale, but much more complex for a solo developer. |

---

## 3. The Event Brief: One Input, Everything Downstream

Before any stage runs, the lead fills a single structured brief: event title, theme, type, date and time, venue, online or offline, mentor or host, expected audience, target departments and years, budget, and a one-line description.

Every later artefact — the letter, the portal entry, the poster, the captions, the report — is generated from this brief, so details are never retyped and never drift between channels.

### Command Box: Setting Up Events in Plain Language

Instead of filling the brief field by field, the lead can type or dictate a single instruction, such as *"Study jam on Git, next Friday 3pm, Lab 2, mentor Arjun."*

- The agent parses the instruction into the structured brief, resolving relative dates ("next Friday") and matching names against the mentor directory and venue list.
- It asks only for what is missing or ambiguous (for example, budget or target years) rather than presenting the full form.
- It checks the proposed date against the college timetable and exam calendar (see Section 6) and flags conflicts before saving.
- The completed brief is shown for confirmation, then starts the workflow as usual.
- The same box accepts follow-up edits in plain language, such as *"move it to 4pm"* or *"add a second session the week after."*

This is where the project is genuinely agentic: the model interprets intent, calls tools to look up data, and asks clarifying questions, while the rest of the pipeline stays predictable.

---

## 4. Stage-by-Stage Workflow

### Stage 0 — Institutional Approval (offline events only)

Runs before everything else, because nothing should be designed or promoted before permission exists.

- The agent drafts the principal request letter from a stored reference template, customised to the event brief.
- Output is a print-ready PDF on club letterhead, correctly formatted and dated.
- The lead reviews and approves it in the inbox, prints it, and obtains the signature.
- Approval status is recorded; the workflow stays blocked until it is marked granted.
- Each event type keeps its own letter variant, so future events inherit the right wording automatically.

### Stage 1 — Portal Registration

- The event is created on codetum.tinkerhub.org with all fields populated from the brief.
- Category, track and type selections are validated against the portal's allowed values before submission, so nothing is filed under the wrong option.
- The portal event link and registration link are captured and stored for every later stage.
- A verification step re-reads the created entry and confirms it matches the brief.

### Stage 2 — Poster Design

**Recommendation: HTML/SVG templates rendered to images with Playwright.** This gives full design control, uses the same engine as the PDF letters, and avoids depending on Canva, whose autofill API is limited to its Enterprise plan. Figma's API is strong for reading files but weak for programmatic creation.

- The club maintains a set of hand-designed poster templates — different layouts for workshops, study jams, talks and hackathons.
- The agent writes a creative brief: headline treatment, tone, imagery direction, and a cohesive palette drawn from the club's brand colours plus a per-theme accent.
- The renderer fills the chosen template with title, date, time, venue, mentor name, and a QR code to the registration link.
- Avoiding the AI-generated look comes from this template-first approach: human-designed layouts, real typography, brand-consistent colour, and no generative imagery in the composition. Variety comes from layout and palette selection, not generated art.
- Two or three variants are produced; the lead picks one in the approval inbox.

### Stage 3 — Copy Generation

- **Instagram caption:** hook line, event details, call to action, and a curated hashtag set matched to the theme.
- **WhatsApp forward message:** shorter, plain-text, forward-friendly, with the registration link and a clear ask.
- **Teacher-facing message:** formal, concise and respectful.
- All copy sits behind the same approval gate as the poster, so the lead sees poster and captions together before anything leaves the system.

### Stage 4 — Distribution

- **Instagram:** published through the Graph API on the business account (create media container, then publish), with a story version alongside the feed post.
- **WhatsApp:** poster and message pushed to team groups, community groups, and individual teacher contacts.
- **Other channels:** LinkedIn for the club page, and email to faculty where appropriate.
- Every send is logged per channel and recipient group, so the checklist reflects what actually went out.

> **Known constraint:** the official WhatsApp Business API is built for one-to-one messaging and does not support posting into groups. Practical routes are broadcast-style one-to-one sends to a maintained contact list (officially supported), or an assisted step where the system prepares the message and poster and the lead forwards into groups with one tap. Treat this as a deliberate design choice, not a late discovery.

### Stage 5 — Registration Drive

- Registration counts are pulled from the portal on a schedule and shown live on the dashboard, with the attendee list where the portal exposes it.
- The lead is notified of the current count and the trend.
- If sign-ups lag behind target for the days remaining, a nudge sequence fires: reminder posts, a fresh short caption, targeted messages to classrooms and departments that haven't responded, and a final last-call push.
- Registrations are broken down by department and year, so outreach can be aimed where numbers are thin.

### Stage 6 — Pre-Event Checklist

A hybrid checklist: a reusable template per event type, plus items added for the specific event.

Standard items:

- Mentor or host confirmed and briefed
- Session material ready
- Venue booked and set up
- Projector, audio and internet tested
- Classroom-by-classroom outreach completed and confirmed
- Promotion posts published on schedule
- RSVP form shared (where the event requires it)
- Volunteers assigned to roles
- Refreshments and budget items arranged
- Attendance-capture method ready

Each item has an owner, a due offset before the event, and an automatic WhatsApp reminder to that owner. The lead sees one view of what is done and what is outstanding — nothing silently stays unchecked.

### Stage 7 — Volunteer and Team Mobilisation

- Volunteers and core team are assigned named roles per event: registration desk, photography, videography, hosting support, crowd management, social media.
- Assignment messages go out over WhatsApp automatically with role, time and place, so the team shows up prepared without being chased individually.
- Photography rules are issued as an explicit shot list: group photo with the full audience, the host mid-session, candid audience shots, and short vertical clips for reels.
- Reminders fire the evening before and the morning of the event.
- Acceptance is tracked; unfilled roles escalate to the lead.

### Stage 8 — Event Day

- Attendance is captured and compared against the registration list.
- Volunteers upload photos and clips into the event's asset folder from their phones.
- The checklist runs live, so the lead sees in real time what still needs doing.

### Stage 9 — Wrap-Up

- Post-event feedback survey sent to all attendees, with reminders to non-responders.
- Best photos selected; recap post and story published across social channels.
- Project links, recordings, slides and resources shared with attendees.
- Follow-up message flagging the next session in the series (e.g. the next study jam session).
- Thank-you messages to the mentor, volunteers and supporting faculty.
- Portal updated with the completed-event record.
- Budget reconciled: planned versus actual spend.

### Stage 10 — Reporting

- A formal event report for the principal and faculty advisor — objectives, conduct, attendance, outcomes, photographs and budget — exported as a clean PDF.
- The TinkerHub portal report updated in the format it expects.
- Event reports roll up into monthly and annual club reports assembled from stored records, so the year-end submission is not a scramble.

---

## 5. Analytics

Per event and across the club:

- **Registrations vs attendance**, and the show-up rate between them.
- **Retention** — the share of students who return for the next session in a series, tracked per learning series and trended over time. This is the club's headline success metric.
- **New vs returning attendees**, and a growing roster of active members.
- **Channel performance** — reach and engagement per channel, and which channel actually drives registrations.
- **Feedback** — survey scores and recurring comment themes.
- **Volunteer participation** per person, so effort is visible and recognised.
- **Budget** — planned vs actual, per event and cumulative.
- **Process efficiency** — how long each stage took, which checklist items were repeatedly late, and where the workflow bottlenecks.

---

## 6. Planning and Ideation

- **Monthly themes** drive the calendar; each theme holds a set of candidate events beneath it.
- The brainstorming agent proposes event ideas for a theme, informed by what has actually worked — past attendance, retention and feedback — rather than generic suggestions.
- Each idea comes with a difficulty estimate, a resource estimate, and the mentor profile it needs.
- Approved ideas convert directly into event briefs, which start the workflow.
- The monthly and full-year calendars are generated and kept current, including recurring core-team and volunteer meetings.
- Calendar entries and responsibilities are pushed to teammates automatically, keeping the whole team up to date without manual relaying.

### Timetable-Aware Scheduling

- Each chapter uploads its college timetable, academic calendar and exam schedule (as a PDF, spreadsheet or image), which the agent extracts into structured data.
- When a date is proposed, whether from the command box, the brainstorming agent or the calendar, the planner checks it against exams, lab hours, holidays and other college events.
- It suggests the best free slots for the target departments and years, favouring times when most of the intended audience is actually available.
- Conflicts are flagged with the reason (for example, "S5 CSE has an internal exam that morning") rather than silently blocked.
- Calendars can be re-uploaded each semester, and past attendance by time slot feeds back into future suggestions.

### Club Knowledge Assistant

The club's own documents are indexed so the lead, core team and future leads can ask questions such as *"What went wrong at our last hackathon?"* or *"What's the policy on venue booking?"*

- **Sources:** past event reports, TinkerHub guidelines, club FAQs and member feedback.
- **Indexed automatically:** Stage 10 reports and Stage 9 feedback are added to the index as they are produced. Guidelines and FAQs are uploaded by hand and re-uploaded when they change.
- **Answers cite their source**, naming the document and event, so the reader can check them. If the documents do not contain the answer, the assistant says so rather than guessing.
- **Grows with the corpus:** a single chapter has only a few dozen documents, which fit directly in the model's context. Retrieval starts simply, and hybrid search is added once the corpus outgrows the context window, typically when several chapters are using the platform:
  - **Hybrid search** combines Postgres full-text search with pgvector similarity, so exact names, dates and event titles are found as well as matching meaning.
  - **Re-ranking** reorders the combined results before they reach the model, so the most relevant passages come first.
- **Shares the brainstorming agent's index:** the same data grounds brainstorming suggestions in past events.
- **Data boundaries:** each chapter searches only its own documents (enforced by row-level security), and student names are removed from feedback before it is indexed.
- **Handover:** this becomes the searchable half of the handover pack, so a new lead can ask about the club's history as well as receive its files.

---

## 7. AI Quality and Evaluation

Most of the pipeline is a deterministic state machine and is covered by ordinary tests. Evaluation targets the steps where the model makes decisions: the command box, the brainstorming agent, the knowledge assistant, and generated copy and letters.

- **Golden test set:** 20–30 scripted scenarios, drawn from real past events wherever possible. Each scenario records the input, the tools that should be called and in what order, and the expected output fields. Examples:
  - *"Study jam on Git, next Friday 3pm, Lab 2, mentor Arjun"* → correct date, venue and mentor match in the brief.
  - *"Workshop next week"* → asks for the missing day, time and venue instead of guessing.
  - *"Plan a 50-person workshop on Friday"*, where Friday is an exam day → timetable check is called and the conflict is flagged with its reason.
  - *"Move it to 4pm"* → only the time changes, and the rest of the brief is untouched.
  - *"What went wrong at our last hackathon?"* → answer cites the correct report.
  - A question the documents cannot answer → the assistant says it does not know.
- **CI regression checks:** promptfoo runs the golden set in GitHub Actions whenever prompts or agent code change. A drop below the agreed pass rate blocks the merge. Running only on those changes keeps API costs predictable.
- **Knowledge-assistant faithfulness:** Ragas scores answers for faithfulness (claims are supported by the retrieved documents) and context recall (the right documents were retrieved), so the assistant does not invent past events or policies.
- **Production metrics:** Langfuse records latency and cost per run, per agent and per event, and serves as the monitoring dashboard with no custom page to build.
- **Approval rate:** the share of AI drafts approved without edits in the approval inbox is tracked per output type. It is the real-world quality score, measured on the lead's actual decisions.
- **Feedback loop:** drafts the lead rejects or heavily edits are reviewed and, where useful, added to the golden set, so the test set grows from real failures.

---

## 8. Choices to Make

| Decision | Option A | Option B | Recommendation |
|---|---|---|---|
| Poster tool | Own HTML/SVG templates rendered with Playwright | Canva — nicer design tooling, autofill needs Enterprise | **Own templates**; Canva only if Enterprise access is available |
| Client | Web app (PWA) | Native Flutter apps | **PWA first**; Flutter later if users ask |
| Backend language | Python (FastAPI) | All-TypeScript (Node + BullMQ) | **Python** — best AI/PDF tooling, matches ML projects |
| WhatsApp | Official Business API — reliable, no groups | Assisted forward — covers groups, human tap | **Both**: API for individuals, assisted forward for groups |
| Agent framework | Managed agent framework | State machine calling agents as steps | **State machine** — predictable and debuggable |
| Workflow runtime | Durable workflow engine (Inngest / Trigger.dev) | Hand-built Redis job queue | **Workflow engine** — built-in waits, retries and crash recovery |
| Hosting | Single server + background worker | Serverless functions | **Single server** — simpler for long jobs and polling |
| Approval depth | Approve everything | Approve outbound content only | **Approve everything first**, relax gates as steps prove reliable |
| Document retrieval | Put all documents directly in the model's context | Hybrid search (full-text + pgvector) with re-ranking | **Full context while the corpus is small**; move to hybrid search once it outgrows the context window |
| Eval gating | Failing evals block the merge | Failing evals only warn | **Block** for the command box and knowledge assistant; **warn** for copy tone, which the approval gate already covers |

---

## 9. Nice-to-Have Additions

- **Approval inbox** — one queue where posters, captions, letters and reports wait for a yes or a revision request. The feature that makes the whole system trustworthy.
- **Asset library** — every poster, photo set, letter and report filed against its event and searchable.
- **Template library** — letters, checklists, poster layouts and message formats, versioned and reusable.
- **Contact and cohort manager** — students, volunteers, mentors and faculty, tagged by department and year for targeted outreach.
- **Mentor directory** — who taught what, availability, and how their sessions were rated.
- **Audit log** — who approved what and when, and what was sent where.
- **Dry-run mode** — run a full event workflow with all outbound calls stubbed, to test safely.
- **Failure alerts** — if a publish or portal call fails, the lead is told immediately.
- **Handover pack** — an export of templates, contacts, calendars and playbooks for the next club lead, paired with the knowledge assistant for searching the club's history.

---

## 10. Suggested Build Order

1. Event brief, data model and state-machine skeleton on the workflow engine, with Sentry, Langfuse and GitHub Actions (tests + preview deploys) set up from day one. Start the golden test set with the command box scenarios and run it through promptfoo in CI.
2. Checklist engine with owners, reminders and status tracking.
3. Letter generation and PDF export — self-contained and immediately useful.
4. Template-based poster rendering and caption generation, behind the approval inbox.
5. Instagram publishing.
6. WhatsApp distribution.
7. Portal registration and attendance sync.
8. Analytics and retention tracking.
9. Reporting and calendar generation.
10. Brainstorming and planning agent, grounded in past events via pgvector, plus the club knowledge assistant over the same index, with Ragas faithfulness checks added to the golden set.

Each step ships something usable on its own, so the club benefits before the platform is complete. The golden set grows with each AI step: add scenarios when a step ships, not at the end.

---

## 11. Resume Value (CS Fresher)

**Rating: strong — well above a typical fresher project.**

- It solves a real problem you personally have, with real users.
- It integrates live third-party APIs with authentication, webhooks and scheduling.
- It forces genuine design decisions (state machine, approval gates, the WhatsApp group constraint) that hold up under interview questioning.
- It measures its own AI quality with a golden test set in CI, faithfulness scores and a production approval rate, which most student projects skip.

**To maximise it:** ship stages 0–4 solidly before expanding, run real events through it, and put numbers on the resume — events run, students reached, hours saved, retention improvement, and AI quality figures such as golden-set pass rate and the share of drafts approved without edits. A shipped, used system beats an ambitious half-built one.
