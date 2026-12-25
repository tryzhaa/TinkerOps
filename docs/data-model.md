# Data model

Last updated: 2026-10-05 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)
The database is Supabase Postgres. Every table carries `chapter_id` so a second chapter can be added later. The central table is `events`, which holds the **brief**. Everything generated from a brief (letter, poster, captions) is stored as a versioned **artifact** with an **approval** record. Month-one tables are fully specified below. Later tables are sketched so the design is not painted into a corner.

## Conventions [Decided]
snake_case; `id uuid` primary keys; `chapter_id uuid not null` on every table; `created_at`, `updated_at` (`timestamptz`, UTC); soft delete via `deleted_at` where users can remove things; row-level security on every table; money as `numeric(12,2)`. Display timezone comes from the chapter: **`Asia/Kolkata`**, currency **`INR`** [Decided 2026-10-05].

## Month-one tables

### chapters
`id`, `name`, `timezone`, `currency`. One row.

**[Decided 2026-10-05]** `timezone = 'Asia/Kolkata'`, `currency = 'INR'`.

Both are columns rather than constants because they are per-chapter by design, and a second chapter is a data change rather than a redesign (`architecture.md`). Neither is read from the server's locale.

- **`timezone` is load-bearing.** Every `timestamptz` is stored UTC, so a wall-clock time like "Friday 3pm" cannot be converted to an instant without it, and the command box resolves all dates in code rather than in the model (`agents.md`). It also defines what "3 days before the event" means for `checklist_items.due_at` and `tasks.due_at` — local days, not UTC arithmetic. A wrong offset is wrong in the poster, the letter, the caption, the portal form and the calendar at once, since all five derive from the same stored instant.
- **`currency` is presentation.** `budget_amount` is `numeric(12,2)` with no unit attached; `currency` supplies the symbol and format, and the place it actually matters is the institutional letter asking the principal to approve spending. Formatting is applied at render time, never stored in the amount.

### profiles
`user_id` (Supabase auth id), `chapter_id`, `display_name`, `role` (`lead` | `core` | `volunteer`), `email` (from Google sign-in). Role is set by the lead; sign-in is limited to an allowlist. See `roles-permissions.md`.

### mentors / venues [Decided: name only, editable]
`id`, `chapter_id`, `name`, `aliases text[]` (so "Arjun" and "Arjun K" match). Entered by the user in the app. **Can be edited after creation** [Decided 2026-10-04]; old names are kept as aliases so history is consistent.

### events (the brief) [Decided: all fields required, editable after creation]
| Column | Type | Notes |
|---|---|---|
| `title` | text | required |
| `event_type` | enum `study_jam` \| `workshop` \| `talk` | hackathon excluded in month one |
| `theme` | text | strategy §3; required [Assumed; not in user's original list] |
| `starts_at` | timestamptz | required (date and time) |
| `ends_at` | timestamptz null | **optional** [Decided 2026-10-05]. Strategy specifies no duration; if the letter or poster turns out to need an end time, it is requested per event rather than made required |
| `mode` | enum `offline` \| `online` | offline triggers Stage 0 |
| `venue_id` / `venue_text` | uuid / text | required if offline |
| `online_link` | text | required if online |
| `is_outdoor` | bool null | **[Decided 2026-10-04]** Track whether venue is indoor or outdoor. Indoor events require principal permission; outdoor events may need weather checks. |
| `mentor_id` / `mentor_text` | uuid / text | required; free text stored if no directory match |
| `expected_audience` | int null | strategy §3; **optional** [Decided 2026-10-05] |
| `target_departments` | text[] | required ("students it is for") |
| `target_years` | text[] | required |
| `budget_amount` | numeric | required |
| `description` | text | one line |
| `stage` | enum | see `workflow-engine.md` |
| `status` | enum `draft` \| `active` \| `cancelled` \| `completed` | |
| `is_dry_run` | bool | outbound calls stubbed |
| `brief_version` | int | incremented on every brief change |
| `trace_id` | text | **[Decided 2026-10-05]** Langfuse root trace for this event's whole run. Set at creation, never changed. Every task span nests under it, including helper jobs and approvals (`agents.md`). System-managed |
**Requiredness** [Decided 2026-10-05, clarifying ROUND 4]:

| Class | Fields | Rule |
|---|---|---|
| Always required | `title`, `event_type`, `starts_at`, `mode`, `mentor_id`/`mentor_text`, `target_departments`, `target_years`, `budget_amount` | Must be supplied before the event can be created |
| Conditionally required | `venue_id`/`venue_text` (if `mode = offline`), `online_link` (if `mode = online`) | Exactly one branch applies; the other stays empty |
| Optional | `ends_at`, `expected_audience`, `is_outdoor` | Nullable, as typed above |
| System-managed | `stage`, `status`, `is_dry_run`, `brief_version`, `trace_id` | Set by the state machine, never entered by a user |
| **[Open]** | `theme`, `description` | See below |

**Every field is editable after creation, including the optional ones.** Edits increment `brief_version`.

This replaces an earlier wording that claimed "all fields required" while typing three of them nullable, and that listed those same three as *not* editable. ROUND 4 recorded "all required, editable after"; the exception list belonged to requiredness, not editability.

**[Open]: `theme` and `description`.** This table and `agents.md` disagree. The table above marks `theme` required (flagged there as an assumption, not from the user's original field list) and gives `description` no requiredness marker. The command box's required-field list in `agents.md` omits both. Until this is settled, the command box will either demand a theme the user never asked to be required, or silently create events without one.

Every brief change writes a row to `event_brief_history` (`event_id`, `version`, `changes jsonb`, `source` = command_box | form | edit).

### artifacts and approvals [Decided: versioned, edit or redraft]
- `artifacts`: `id`, `event_id`, `kind` (`plan`, `letter_pdf`, `letter_text`, `poster_feed`, `poster_story`, `poster_whatsapp`, `caption_instagram`, `message_whatsapp`, `post_linkedin`, `portal_values`), `version int`, `parent_artifact_id` (previous version), `content jsonb` (text, template id, palette), `storage_path` (rendered files, if any), `brief_version` (the brief it was built from), `stale bool`, `created_by` (`agent` | user id), `prompt_version text null` **[Decided 2026-10-04]** (which prompt version generated this, for auditing), `source` (`agent` | `rule` | `user`) **[Decided 2026-10-05]** (for a `plan` artifact, whether the planner proposed it or the default-plan fallback derived it — the UI shows which; `workflow-engine.md`).

**The `plan` kind** [Decided 2026-10-05]: the proposed task graph, stored as `content jsonb` — a list of `(task_type, stage, depends_on, due_offset)`. It is an artifact rather than its own table so it inherits everything artifacts already have: versioning, `brief_version`, an `approval` row, `stale` on a brief change, and full history of what was proposed and approved. A plan goes stale exactly like a poster does.
- `approvals`: `id`, `artifact_id`, `status` (`pending` | `approved` | `changes_requested` | `rejected`), `decided_by`, `decided_at`, `note` (feedback for redraft), `prompt_version text null` **[Decided 2026-10-04]** (which prompt version was used when this artifact was generated; allows linking approval decisions to exact prompts).
Rules: approving locks that version; any edit or redraft creates a new version needing a new approval; a brief change sets `stale = true` on artifacts built from older `brief_version`. Artifact format (text, template id, palette, etc.) is stored as untyped `jsonb` and validated per artifact kind in code. **[Deferred: format enum; decide later]**

### tasks
`id`, `event_id`, `stage`, `kind` (`agent` | `integration` | `approval` | `human`), `task_type`, `name`, `status` (`pending`, `ready`, `running`, `awaiting_approval`, `blocked_on_helper`, `needs_human`, `done`, `failed`, `skipped`), `attempts`, `last_error`, `artifact_id null`, `due_at null`, `depends_on uuid[]`, `plan_artifact_id null`.

**[Decided 2026-10-05]** `task_type` is checked against the enumerated task catalogue in code (`agents.md`), so no row can name a job that does not exist — the constraint that makes the planner safe. `depends_on` holds task ids that must be `done` first; the state machine validates it is acyclic before creating the rows. `plan_artifact_id` records which approved plan created this task, so a task traces back to the decision that asked for it.

### helper_jobs and helper_status
- `helper_jobs`: `id`, `task_id`, `kind` (`render_letter`, `render_poster`, `portal_fill`, `portal_readback`), `payload jsonb` (carries the event's `trace_id` **[Decided 2026-10-05]**, so the helper's spans nest under the same root trace instead of forming an orphan trace on the laptop), `status` (`queued`, `claimed`, `running`, `needs_human`, `done`, `failed`), `claimed_at`, `finished_at`, `result jsonb`, `error`.
- `helper_status`: `chapter_id`, `last_seen`, `version`. No secrets, no OTP, no portal cookies are ever stored here. [Decided]

### checklist_templates and checklist_items [Decided: 10 default items]
- `checklist_templates`: `id`, `name`, `event_type null` (null = default).
- `checklist_template_items`: `template_id`, `label`, `default_offset_days` (before the event), `position`.
- `checklist_items`: `id`, `event_id`, `label`, `owner_id` (profile), `due_at`, `done bool`, `done_at`, `note`.
Default items (strategy §4 Stage 6): mentor confirmed and briefed; session material ready; venue booked and set up; projector, audio, internet tested; classroom outreach done; promotion posts published; RSVP form shared; volunteers assigned; refreshments and budget arranged; attendance method ready. Default offsets **[Open]**.

### audit_log
`id`, `chapter_id`, `actor_id`, `action`, `entity`, `entity_id`, `at`, `details jsonb`. Append-only. Never contains student emails or OTPs.

## Later tables (sketch, not built in month one)
- `students` (`email` stored **plain text** [Decided], `phone` **optional, plain text** [Decided 2026-10-04], `chapter_id`, `first_seen_event_id`): lead-only access via RLS. Identity key for retention. Email and phone are personal data (never in logs, AI prompts, or error reports). Whether the portal exposes emails is **[To verify]** in the supervised portal session.
- `registrations` (`event_id`, `student_id`, `department`, `year`, `source`), `attendance` (`event_id`, `student_id`, `checked_in_at`).
- `feedback_responses` (`event_id`, `student_id null`, `scores jsonb`, `comments text`); comments are scrubbed before any indexing.
- `volunteer_assignments`, `budget_lines` (planned vs actual), `reports`, `calendar_entries`, `timetable_entries` (confirmed by the user before use), `documents` + `document_chunks` (knowledge assistant, pgvector).
- `contacts` is **not** created for mentors (names only). Contact details exist only for students via `students`.

## Retention definition [Decided]
A student is retained if they attend any later event than the one measured. Computed from `attendance` joined on `students.id`. No series table.

## Row-level security [Decided approach]
Every table: `chapter_id = current chapter`. Then by role: lead reads and writes all; core reads events and edits their own checklist items; volunteers read only items assigned to them; `students`, `registrations`, `attendance`, `feedback_responses` readable by the lead only **[Decided]** (ROUND 7: lead-only always).

## Personal data rules
Student emails are personal data: never in the repo, logs, error reports or AI prompts. Mentor names are low-sensitivity but treated as personal data in prompts **[Open]**. Details: `security-privacy.md`.
