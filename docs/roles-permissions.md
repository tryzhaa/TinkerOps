# Roles and permissions

Last updated: 2026-10-04 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)

Four roles exist: **lead** (approver and admin), **core team** (helpers), **volunteers** (assigned tasks), and **students** (no login). The lead is the only person who creates events, approves artifacts, and sees student data. Core team members can edit and view events they're working on but cannot create or approve. Volunteers see only their assigned checklist items. All access is enforced by both API permission checks and Supabase row-level security (RLS). Every edit is attributed in the audit log.

## Roles [Decided]

| Role | Count | What they do | Can see |
|------|-------|-------------|---------|
| **Lead** | 1 (the user) | Creates events, approves all artifacts (letter, poster, captions, portal), owns checklist, runs the helper, manages team and student data. | Everything: all events, all artifacts, all approvals, all students, all team members. |
| **Core team** | Many | Edit event details, edit drafts (letter, poster, captions), own checklist items, edit items, view events they're working on, run dry-run mode. | Events they're assigned to, their own drafts and approvals (waiting on lead), their own checklist items. Cannot create events or see student data. |
| **Volunteers** | Many | Own and complete checklist items (mark done, add notes), see their assigned tasks. | Only their assigned checklist items (not the full event brief or budget). |
| **Students** | Many (from registrations) | View (TBD) past events they attended, provide feedback. No login required initially; students identified by email at registration. | (TBD in supervised portal session; see data-model.md) |

## Permissions by action [Decided]

| Action | Lead | Core | Volunteer | Student |
|--------|------|------|-----------|---------|
| **Create event** | ✓ | ✗ | ✗ | ✗ |
| **Edit event brief** | ✓ | ✗ (later, if permission granted) | ✗ | ✗ |
| **View event** | ✓ | ✓ (own events only) | ✓ (checklist items only) | ✗ |
| **Approve artifact** | ✓ (all) | ✗ | ✗ | ✗ |
| **Edit artifact (letter, poster, captions)** | ✓ (direct edit) | ✓ (request redraft or edit draft) | ✗ | ✗ |
| **Request changes on artifact** | ✓ | ✓ | ✗ | ✗ |
| **Own checklist item** | ✓ | ✓ | ✓ | ✗ |
| **Complete checklist item** | ✓ | ✓ (own only) | ✓ (assigned only) | ✗ |
| **View students table** | ✓ (read, no edit) | ✗ | ✗ | ✗ (see feedback, TBD) |
| **Manage team (add/remove)** | ✓ | ✗ | ✗ | ✗ |
| **Run helper** | ✓ only | ✗ | ✗ | ✗ |
| **View audit log** | ✓ | ✗ | ✗ | ✗ |

**Month one only:** Lead can grant additional event-creation permission to core team members later (marked "✗ (later, if permission granted)"). This is not built in month one.

## Sign-in and access control [Decided]

### Google Sign-in + Allowlist
- Users sign in with their Google account (via Supabase Auth).
- Lead maintains an allowlist of email addresses. Only allowlisted users can access the app.
- New team members: lead adds their email to the allowlist, they sign in with Google, and they get their role automatically.
- No invite links in month one. Users manually sign in after being added to the allowlist.

### Team member sign-up flow (month one)
1. Lead adds user email (e.g., alice@example.com) to the allowlist in the app.
2. User visits the app, clicks "Sign in with Google".
3. User authenticates with their Google account.
4. Supabase Auth creates a user record with their Google user_id and email.
5. App checks the allowlist; if matched, grants them their role (core or volunteer).
6. User sees the dashboard in their role's view.

### User continuity [Decided]
A user's Supabase Auth `user_id` is permanent (based on their Google account). Sign-out and sign-in use the same `user_id`, so the system treats them as the same person. Their record in the `profiles` table is never duplicated.

## Row-level security (RLS) [Decided]

Every table has RLS enabled. Rules are enforced at the database layer (defense in depth) AND the API layer.

### RLS principles
- Every row has `chapter_id`. RLS rule: `chapter_id = current_chapter()` (single chapter, so all rows belong to the same chapter).
- Additional rules per role (below).

### RLS by table

**events**
- Lead: read/write all.
- Core: read/write only events they're assigned to (via `event_assignments` join, TBD).
- Volunteer: read only (filtered to assigned checklist).
- Student: none (read TBD via a separate `student_events` view if implemented).

**artifacts, approvals, tasks, helper_jobs**
- Lead: read/write all.
- Core: read/write only for events they're assigned to.
- Volunteer: none (read only via the UI, enforced in API).
- Student: none.

**checklist_items**
- Lead: read/write all.
- Core: read/write only items assigned to them.
- Volunteer: read/write only items assigned to them.
- Student: none.

**profiles (team members)**
- Lead: read/write all.
- Core: read only own profile.
- Volunteer: read only own profile.
- Student: none.

**students, registrations, attendance, feedback_responses**
- Lead: read only (no edit in month one; RLS allows only read).
- All others: none.

**audit_log**
- Lead: read all.
- All others: none.

### Database functions
- `current_chapter()`: Returns the chapter_id for the current user (hard-coded to one chapter in month one).
- `current_user_id()`: Returns Supabase Auth user_id.
- `current_user_role()`: Returns the role from `profiles.role`.

## Audit trail [Decided]

Every state change is logged to `audit_log`:
- **Who:** `actor_id` (the user who made the change, from Supabase Auth user_id).
- **What:** `action` (create, edit, approve, reject, reassign).
- **Where:** `entity` (event, artifact, approval, task, checklist_item), `entity_id` (the ID of that row).
- **When:** `at` (timestamp, UTC).
- **Why:** `details` (JSON with the change: what fields changed, from what to what).

**What gets logged:**
- Event created, event brief edited (every field change recorded).
- Artifact created, artifact edited, artifact approved, changes requested, rejected.
- Task status changed (pending → running → done, failed, skipped).
- Checklist item completed, note added.
- User added to allowlist, role changed, user removed.
- Helper job created, claimed, completed, failed.

**What is NOT logged:** AI call details (those go to Langfuse, not here). Personal data (OTPs, session tokens, student emails in logs) is never logged.

## Permission escalation and limits [Decided]

- No self-approval: core team cannot approve their own edits. An edit by core triggers an approval task assigned to the lead.
- No bulk actions in month one: lead approves artifacts one at a time; no "approve all" button.
- No delegation: only the lead can approve and create events. Permissions are not delegated.
- RLS is the source of truth: if RLS blocks a query, the user gets no data, even if the API says they should have access. API checks are redundant but trusted; RLS is the safety net.

## Plan for later (not month one)

- Bulk-invite via email links (send invites in batch).
- Event-creation permission for core team (with lead sign-off).
- Role editor: lead can change a team member's role without removing/re-adding them.
- Permission audit: report showing who accessed what and when.
- Two-factor auth (if required by data-protection law).
