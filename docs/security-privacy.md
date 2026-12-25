# Security and privacy

Last updated: 2026-10-05 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)

TinkerOps stores personal data (student emails, phones, mentor names, feedback) and secrets (API keys, OTPs, portal sessions). This doc details what is personal, where it lives, how it's protected, and who can see it. Core principles: student emails never appear in logs, code, or AI prompts; row-level security (RLS) enforces lead-only access to student data; audit trail logs every edit with full notes; secrets are encrypted at rest in Supabase; the helper's portal session times out when the helper closes. Data-protection law compliance is open (DPDP 2023 in India, GDPR if EU students register—to be chosen per chapter).

## Data classification [Decided]

### Personal data (PII)
- **Student email:** Required at registration. Never appears in logs, code, error reports, or AI prompts. Deletable on request (lead deletes from `students` table, cascades soft-delete to registrations and feedback). Stored plain text for matching (same person across events). RLS: lead-only read.
- **Student phone:** Optional. Plain text for matching and re-contact. Stored in `students.phone`, lead-only read. Deletable on request. Does not appear in logs.
- **Mentor name:** Low-sensitivity. Stored in `mentors.name` and aliases. **[Open]:** may or may not appear in AI prompts (Q4 deferred; Q4 decision will constrain mentor-inclusion in letter/poster prompts).
- **Feedback comments:** Collected from students at post-event survey. Stored in `feedback_responses.comments`. Scrubbed before indexing for the knowledge assistant (remove student names, emails, phone numbers, other PII). Indexed text is searchable by lead only.

### Secrets (authentication and API keys)
- **API tokens:** Instagram Graph, WhatsApp Cloud, Google Calendar. Stored encrypted at rest in Supabase `secrets` table (one row per chapter, encrypted with a chapter-specific key derived from `chapter_id` + app-wide encryption key). Never logged or transmitted in plaintext. Helper reads from Supabase, not from .env.
- **Student emails:** Treated as secrets for logging purposes: never logged, even if an error occurs.
- **OTP and portal session:** Helper receives a one-time password (SMS via WhatsApp or email) to sign into the TinkerHub portal. Session lives in helper's memory (not persisted to disk). Session expires when the helper closes; lead must re-enter OTP for the next session. **[Decided]:** timeout is "until helper closes" (~hours, not overnight).
- **Google Sign-in tokens:** Managed by Supabase Auth. Refresh tokens stored securely by Supabase; the app never handles refresh tokens directly.

### Ephemeral data (logs, errors, traces)
- **Errors and exceptions:** Go to Sentry (production) or stderr (local dev). Redaction rules: strip all emails, OTPs, session tokens, API keys, student phone numbers, mentor names (if they appear in error context). Sentry free tier: 5k errors/month, 1 user (the lead).
- **AI call traces:** Go to Langfuse. Prompts and responses logged for auditing and evaluation. **Student emails must not appear in prompts.** Mentor names: **[Open]** (deferred to Q4 decision). Other student data (name, department, year) allowed in prompts only if needed for the artifact (e.g., letter salutation).
- **Audit log:** Every state change logged to `audit_log` (who, what, when, why, full notes). Stored in Postgres, not sent to external services. Lead-only read. Includes approval notes in full (Q6 decided: store in audit_log). Never contains student emails or OTPs.

## Row-level security (RLS) [Decided]

See `roles-permissions.md` for detailed RLS rules per table. For student data:

- **students, registrations, attendance, feedback_responses:** Lead-only read. **[Decided Q2]:** Core team members cannot see student data (no names, emails, phones, attendance). Volunteers see only their assigned checklist items (no student context).
- **Enforcement:** RLS on every table at the Postgres layer. API permission checks redundant but trusted; RLS is the safety net.

## Secrets management [Decided]

### API tokens (Instagram, WhatsApp, Google Calendar)
- Stored encrypted in Supabase `secrets` table: one row per chapter, one encrypted JSON blob containing all three tokens.
- Encryption: at-rest (Supabase full-database encryption) + application-layer encryption (AEAD cipher, key derived from `chapter_id`).
- Helper reads secrets via Supabase query (authenticated as helper service account). Secrets never written to disk.
- Rotation: lead updates secrets in the app admin panel; new version immediately available to all processes.

### OTP and helper session [Decided]
- OTP sent via WhatsApp or email (lead's choice). Never stored in database.
- Helper session: ephemeral, held in Python session object (in-memory). Expires when helper process closes.
- **Session timeout: until helper closes (~hours, not 24h).** [Decided Q5]
- If lead closes helper and wants to continue: re-enter OTP, new session begins.

### .env and local secrets
- `.env.local` (gitignored) holds database connection string and optional development-only API keys. Never committed.
- `.env.example` (committed) is a template with placeholder values. No real secrets.
- Production: secrets via environment variables on Cloud Run (set via GCP secret manager or Supabase vault).

## Logs and error handling [Decided]

### Redaction rules
Every log message, error, and trace must strip:
- Student emails
- Student phone numbers
- API tokens and keys
- OTP values
- Portal session tokens
- Mentor names in error context **[Open: deferred to Q4 decision on whether mentor names appear in prompts]**

### Sentry (production errors)
- Configured to redact custom fields by pattern (email regex, phone regex, token patterns).
- Before sending: strip `user_id`, `chapter_id` from error context (identify by email pattern only if necessary, e.g., for lead to debug).
- Sentry free tier: 5k errors/month, 1 user. After limit, errors still logged locally but not sent to Sentry.

### Langfuse (traces)
Two levels, per `agents.md`: **one root trace per event run** (`events.trace_id`), with a span per task and AI calls nested as generations.

- **Generations** log prompt text, response text, latency, approval outcome and `prompt_version` (which prompt version generated this artifact). Provider-agnostic — whichever model the adapter is configured with, since the provider is still **[Open]** in `agents.md`.
- **Spans** cover non-AI work too: integration calls, helper jobs, and approval decisions. **Redaction applies to span metadata exactly as it applies to prompts and errors** — the list above is not limited to prompt bodies. [Decided 2026-10-05]
- Specifically, on spans: an approval span records the approver's **`role`**, never their email or `user_id`; a helper span records job kind and duration, never portal cookies, session tokens or the OTP; an integration span records channel and idempotency key, never recipient addresses or phone numbers.
- Constraints on prompts, unchanged: **no student emails** [Decided]; mentor names **[Open: Q4 deferred]**; student metadata (name, dept, year) allowed if necessary for the artifact (e.g. letter greeting).
- **Langfuse free tier:** 50k units/month. A prompt+response counts as ~10 units. Month one: 15 scenarios × 2–3 iterations ≈ 450 units. Adding spans does not change this materially — roughly 40 spans per event run at ~2 events a week, and the units are driven by generations, whose number is unchanged.

### Audit log (database)
- Append-only table: `audit_log` (`id`, `chapter_id`, `actor_id`, `action`, `entity`, `entity_id`, `at`, `details jsonb`).
- Logged: event created, event edited (every field change), artifact created, artifact edited, artifact approved, changes requested, rejected, task status changed, checklist item completed, user added/removed, role changed, helper job created/completed/failed.
- **Includes full approval notes** [Decided Q6]: if lead leaves feedback "fix the date format", that note appears in `details.note` in audit_log.
- Never logged: student emails, OTPs, API keys, or other secrets.

## Student data retention and deletion [Decided]

### Retention
- Student records (`students`, `registrations`, `attendance`, `feedback_responses`) kept indefinitely (lead may need to look up past attendance or contact students for future events).
- Artifacts (letters, posters, captions, portal values) kept if approved (for versioning and audit); deleted after 30 days if draft.
- Helper jobs: deleted after 7 days.
- Audit log: kept indefinitely.

### Deletion on request
- Lead can delete a student from `students` table. Cascades soft-delete (`deleted_at` timestamp) to registrations, attendance, feedback_responses.
- Student emails remain deleted (not recoverable from backups for 30 days, then backups age out).
- Audit log entry records who deleted the student and when.

## Artifact versioning and stale artifacts [Decided]

See `data-model.md` for detailed versioning. Security implications:

- Every artifact version carries `brief_version` (which event brief version it was built from) and `prompt_version` (which prompt version generated it).
- If the event brief changes after an artifact is approved, the artifact is marked `stale = true`. Lead can choose to re-generate or keep the old version.
- Audit trail: if an artifact is re-generated after brief changes, both versions (old + new) exist with full history in `artifacts` table and approval records.

## Mentor data and prompt inclusion [Open: Q4 deferred]

**[Open decision Q4]:** Should mentor names appear in AI prompts (for personalization: "led by Arjun K") or only the role ("led by the mentor")?

If mentor names are included in prompts:
- They are sent to Langfuse for tracing and evaluation.
- Mentor names are not considered personally-identifiable in this context (known to lead, students, and core team; not secret).
- If the lead objects, they can request mentor names be scrubbed from future prompts.

If mentor names are excluded:
- Prompts use role only; less personalization in letters and posters.
- Simpler redaction rules for Langfuse.

This will be decided in a follow-up round and documented here.

## Data-protection law [Open: compliance scope]

**[Open decision Q1]:** Which data-protection law applies?

- **India (DPDP 2023):** If TinkerOps is used only by chapters in India, DPDP 2023 applies (individual consent, right to erasure, data processing agreements).
- **GDPR (EU):** If any EU residents register as students, GDPR applies (stricter: legitimate interest, DPA, 30-day deletion timeline, etc.).
- **Permissive:** Document all assumptions; each chapter's lead decides which law applies to their chapter based on their student body's geography.

For month one, we will assume permissive (document assumptions) and upgrade to GDPR or DPDP 2023 if needed later. This will be revisited with the user before the first real event.

## Security checklist for handoff and deployment [Decided]

Before shipping to production:
- [ ] Sentry error redaction patterns in place (strip emails, phones, tokens).
- [ ] Langfuse configured; no student emails in prompts, **and no emails, `user_id`s, OTPs or session tokens in span metadata** — verified by reading one full dry-run trace by hand (`testing-strategy.md` acceptance bar).
- [ ] Secrets (API tokens) encrypted in Supabase, never in .env.
- [ ] RLS enabled on all tables; lead-only access to `students`, `registrations`, `attendance`, `feedback_responses`.
- [ ] Audit log wired; all state changes logged with full details.
- [ ] Feedback scrubbing script runs before knowledge-assistant indexing (strip PII from comments).
- [ ] Helper session timeout: OTP expires when helper closes.
- [ ] Backups: Supabase free tier includes daily backups; 7-day retention.
- [ ] CONTRIBUTING.md includes security guidelines (no secrets in code, no student data in tests).

## Plan for later (not month one)

- Data retention policy: user-configurable (e.g., "delete feedback after 6 months", "archive old events after 1 year").
- Student consent records: store when/how each student opted in, audit trail of consent changes.
- Two-factor auth: if GDPR or DPDP 2023 applies, consider requiring 2FA for lead sign-in.
- Data export: allow lead to export student data (GDPR right to portability).
- Mentor contact details: later, if chapters need to store phone/email for mentors (separate from names).
- Encrypted backups: rotate backup encryption key annually.
