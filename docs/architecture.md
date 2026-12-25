# Architecture

Last updated: 2026-10-05 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)
There are four moving parts: a **web app** people use, an **API** that holds the rules and talks to the database and the AI, a **database** (Supabase), and a **helper program on the lead's laptop** that does the two jobs that cannot run in the cloud: logging in to the TinkerHub portal (needs the lead's SMS OTP) and rendering posters and PDFs. The cloud and the helper never call each other directly. They pass jobs through a table in the database, so the helper can be off without anything breaking: jobs simply wait.

## Components
```
 Phone / laptop browser (Next.js PWA)           Lead's laptop
        │  Google sign-in (Supabase Auth)        ┌──────────────────────┐
        ▼                                        │ Helper (Python)      │
 ┌───────────────┐   reads/writes   ┌─────────┐  │  - portal automation │
 │ API (FastAPI) │ ───────────────▶ │Supabase │◀─┤  - Playwright render │
 │ on Cloud Run  │                  │Postgres │  │  - OTP prompt        │
 │ - state machine│                 │ Storage │  └──────────────────────┘
 │ - agents      │                  └─────────┘     polls helper_jobs,
 └──────┬────────┘                                  uploads artifacts
        │ model-agnostic adapter
        ▼
 Free-tier hosted AI API          Sentry (errors)   Langfuse (AI traces)
```

| Component | Role | Hosting | Status |
|---|---|---|---|
| Web app | UI, PWA, voice input | Next.js on Cloud Run, same machine as the API | Decided |
| API | Auth check, state machine, agents, job creation | FastAPI on GCP Cloud Run (free allowance, new-user credits) | Decided |
| Database and storage | Postgres, row-level security, file storage for artifacts | Supabase free plan | Decided |
| Helper | Portal automation, Playwright rendering, OTP prompt | Lead's laptop | Decided |
| AI | Command box, drafting | Free-tier hosted API behind an adapter | Decided (provider **[Open]**) |
| Scheduler | Timed and waiting steps | Database jobs plus a scheduled tick (Inngest revisited when multi-day reminder sequences arrive) | Decided |
| Monitoring | Errors, AI calls | Sentry and Langfuse free plans | Decided |

## Invariant exception [Decided]
The old rule "all automation runs on the backend" (strategy §1) no longer holds. **Two task kinds run on the helper**: `portal_*` and `render_*`. Everything else, including every AI call and every state transition, runs in the API. The helper never decides anything; it executes a job and reports the result.

## Cloud-to-helper handoff
- Table `helper_jobs` (see `data-model.md`): `kind`, `payload`, `status` (queued, claimed, running, needs_human, done, failed), `claimed_at`, `result`, `artifact_ids`. The `payload` carries the event's `trace_id`, so the helper's spans nest under the same root trace as the cloud's rather than forming an orphan trace on the laptop [Decided 2026-10-05].
- Helper **polls outbound** (no inbound ports, no webhooks, works behind home or campus networks). It claims a job with an atomic update, runs it, uploads results to Supabase Storage, and marks it done. [Decided]
- **Heartbeat:** helper writes `helper_status.last_seen` every ~30 s. The UI shows "Helper online/offline". [Decided]
- **Offline behaviour:** jobs stay `queued`; the dependent task shows `blocked_on_helper`; approvals and brief edits still work; nothing is lost. A job that has been `claimed` but silent for 10 minutes is requeued. [Decided]
- **OTP step:** the helper opens a **visible browser**, shows a desktop notification "Enter the TinkerHub OTP", and waits. The user types the OTP into the portal page itself. The OTP never reaches the API, logs or database. Session lasts a few hours, so each portal job may need a fresh OTP. [Decided]
- **Helper authentication to the API/database:** **Lead's Google account via device-style flow**. [Confirmed 2026-10-04]

## Month-one data flow
1. User types or dictates an instruction in the command box → API agent returns a brief or a clarifying question.
2. User confirms → `events` row created, state machine starts.
3. Offline event: API drafts the letter text → creates a `render_letter` job → helper renders the PDF and uploads it → approval created in the inbox.
4. Lead approves (or edits, or asks for a redraft). Approval unlocks the next stage.
5. Poster: API picks template and palette from allowed options → `render_poster` jobs (feed, story, WhatsApp sizes) → artifacts uploaded → approval. Captions are drafted by the API and approved in the same inbox item.
6. Portal: `portal_fill` job → helper opens the form, asks for OTP, fills from the approved brief, **stops before submit** → user presses submit → helper reads the entry back and reports.
7. Checklist items are created from the template with owners and due offsets.

## Month-one constraints [Decided, 2026-10-04]
- **Web app is online only.** No offline mode, no caching of event data. Every view reads the live state from the API. [Decided]
- **UI updates via polling.** Every few seconds, the browser polls the API for job status and approval decisions. No WebSocket or Server-Sent Events (no new infrastructure). [Decided]
- **Artifact lifetime:** keep only approved finals. Delete draft artifacts 30 days after the event, regardless of approval status. [Decided]
- **Helper only:** only the lead runs the helper. No other users can start it. [Confirmed 2026-10-04]
- **Timeout warning:** if a job waits 15 minutes without progress, the UI warns the lead that the helper may be offline. [Confirmed 2026-10-04]

## Scheduler [Decided]
**Database jobs plus a scheduled tick.** [Decided 2026-10-04; Inngest revisited when multi-day reminder sequences arrive]

The tick runs as **Cloud Scheduler calling `POST /internal/tick` every minute** [Decided 2026-10-04, ROUND 9; see `deployment-ops.md`], chosen over `pg_cron` so tick logic stays in Python beside the state machine. The same call touches the database and so doubles as the keep-alive against Supabase's 7-day inactivity pause. All waits, retries and crash recovery are hand-built but small for month one. One mechanism for everything: helper polls, state machine ticks.

## Multi-tenancy [Decided]
Single chapter now. Every table has `chapter_id`; row-level security is written but keys off a single chapter. Adding chapters later is a data change, not a redesign.

## Cross-cutting
- **Approval gate:** nothing outbound without an approved artifact version (`workflow-engine.md`).
- **Dry-run:** every outbound call goes through one injectable interface with a stub, gated per event on `events.is_dry_run`. The AI provider is stubbed with fixtures too [Decided 2026-10-04, ROUND 8; see `testing-strategy.md`], so a rehearsal burns no free-tier quota and stays deterministic.
- **Observability:** Sentry (errors); Langfuse as **one root trace per event run** with a span per task — agent, integration, approval and helper wait alike — and AI calls nested as generations (`agents.md`). No personal data in either, span metadata included (`security-privacy.md`).
- **Failure alerts:** failed jobs show in the UI and the helper status; push/email alerts are later (`features/failure-alerts.md`).

## Tech stack and tools [Decided]
**Language and frameworks:**
- **Frontend:** Next.js (TypeScript) + Tailwind CSS + shadcn/ui + Recharts. Hosted on Cloud Run (same machine as API).
- **Backend:** Python + FastAPI (on Cloud Run; free tier with new-user credits). Supabase Postgres (free plan; 500 MB DB, 1 GB storage, pauses after 1 week inactivity). pgvector for embeddings (knowledge assistant, later). Full-text search built in.
- **Helper:** Python script on the lead's laptop. Polls the database for jobs (no inbound ports, no webhooks).
- **Rendering:** Playwright (posters and PDFs). Uses the helper, not the cloud.

**AI:**
- Free-tier hosted API (provider: Gemini or open-model host, chosen by golden-set bake-off before month one ships).
- Model-agnostic adapter in `apps/api/ai/`. Capability flags per provider (tools, json_schema, vision).
- Prompts in `apps/api/prompts/` with id and version front-matter.

**Evaluation and testing:**
- promptfoo: golden test set in GitHub Actions (15 scenarios, ~month one).
- Ragas: knowledge-assistant faithfulness checks (month 3+).

**Monitoring and observability:**
- **Sentry** (free plan, 5k errors, 1 user): error tracking.
- **Langfuse** (free plan, 50k units/month, 2 users): AI call tracing (prompt, response, latency, cost, approval outcome).

**Integrations (month one and later):**
- Instagram Graph API (professional account, 100 posts/24h, JPEG only).
- WhatsApp Cloud API (official API; templates charged since 2025-07-01).
- Google Calendar (read-only for conflict checks, later).
- Email (transactional, via SendGrid or similar free tier).
- TinkerHub portal (browser automation with Playwright, via helper).

**Deployment and CI:**
- GitHub Actions: tests, golden-set checks, preview deploys, production deploy.
- Cloud Run: backend (FastAPI) + frontend (Next.js). Auto-scales. Free allowance: 180k vCPU-s/month, 360k GiB-s/month, 2M requests/month.
- Supabase: Postgres + Auth + Storage.
- Environment variables: API key, database URL, AI provider key, feature flags.

**Monorepo layout:**
`apps/web` (Next.js), `apps/api` (FastAPI), `apps/helper` (Python), `evals/` (promptfoo). Details in `conventions.md`.

## Where things live (monorepo)
`apps/web`, `apps/api`, `apps/helper`, `evals/`. Details in `conventions.md`.
