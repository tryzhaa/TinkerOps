"""Month-one tables, their row-level security, and the database-side invariants.

Revision ID: 0002_month_one_tables
Revises: 0001_foundation
Create Date: 2026-12-22

Everything in docs/data-model.md that month one needs, plus the four student
tables (empty, lead-only) so the RLS suite can assert zero rows for core and
volunteer against them from week 1 (docs/implementation-plan.md).

Decisions made while writing this, each also noted at the line that implements it:
- The API connects as a role with BYPASSRLS (Supabase `service_role`); RLS here is
  the safety net for any path that carries a user JWT, as roles-permissions.md says.
- `stage`, task `status`, `brief_version` and `trace_id` are not writable by
  `authenticated` at all (column grants). The state machine is their sole writer.
- Core can read events chapter-wide, per data-model.md. roles-permissions.md says
  "assigned events only" but defines no assignment table (TBD), so the narrower
  rule cannot be written yet. Revisit when `event_assignments` exists.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_month_one_tables"
down_revision: str | None = "0001_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy of workflow.task_catalogue.TaskType. Adding a task type is a
# deliberate code change with a test AND a migration; tests/unit/workflow/
# test_migration_matches_catalogue.py fails if the two drift apart.
TASK_TYPES: tuple[str, ...] = (
    "draft_letter",
    "approve_letter",
    "render_letter",
    "portal_fill",
    "portal_readback",
    "poster_brief",
    "render_poster_feed",
    "render_poster_story",
    "render_poster_whatsapp",
    "caption_instagram",
    "message_whatsapp",
    "post_linkedin",
    "approve_promotion",
    "checklist_seed",
)

# Tables that carry updated_at and want the shared trigger.
_UPDATED_AT_TABLES = (
    "mentors",
    "venues",
    "events",
    "artifacts",
    "approvals",
    "tasks",
    "helper_jobs",
    "checklist_templates",
    "checklist_items",
    "students",
)

_STUDENT_TABLES = ("students", "registrations", "attendance", "feedback_responses")

# Default checklist, strategy section 4 stage 6. The day offsets are PROVISIONAL
# ([Open] in data-model.md): chosen so nothing is due on the day itself except
# the two things that can only be checked then.
_DEFAULT_CHECKLIST: tuple[tuple[str, int], ...] = (
    ("Mentor confirmed and briefed", 7),
    ("Session material ready", 3),
    ("Venue booked and set up", 5),
    ("Projector, audio and internet tested", 1),
    ("Classroom outreach done", 3),
    ("Promotion posts published", 4),
    ("RSVP form shared", 6),
    ("Volunteers assigned", 5),
    ("Refreshments and budget arranged", 3),
    ("Attendance method ready", 1),
)


def _sql_list(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    _create_types()
    _create_directory_and_events()
    _create_artifacts_and_approvals()
    _create_tasks_and_helper()
    _create_checklists()
    _create_audit_log()
    _create_student_tables()
    _create_triggers()
    _create_job_functions()
    _enable_rls_and_grants()
    _seed_default_checklist()


def _create_types() -> None:
    for statement in (
        "CREATE TYPE event_type AS ENUM ('study_jam', 'workshop', 'talk');",
        "CREATE TYPE event_mode AS ENUM ('offline', 'online');",
        "CREATE TYPE event_status AS ENUM ('draft', 'active', 'cancelled', 'completed');",
        """CREATE TYPE artifact_kind AS ENUM (
            'plan', 'letter_pdf', 'letter_text', 'poster_feed', 'poster_story',
            'poster_whatsapp', 'caption_instagram', 'message_whatsapp',
            'post_linkedin', 'portal_values');""",
        "CREATE TYPE artifact_source AS ENUM ('agent', 'rule', 'user');",
        """CREATE TYPE approval_status AS ENUM
            ('pending', 'approved', 'changes_requested', 'rejected');""",
        "CREATE TYPE task_kind AS ENUM ('agent', 'integration', 'approval', 'human');",
        """CREATE TYPE task_status AS ENUM (
            'pending', 'ready', 'running', 'awaiting_approval', 'blocked_on_helper',
            'needs_human', 'done', 'failed', 'skipped');""",
        """CREATE TYPE helper_job_kind AS ENUM
            ('render_letter', 'render_poster', 'portal_fill', 'portal_readback');""",
        """CREATE TYPE helper_job_status AS ENUM
            ('queued', 'claimed', 'running', 'needs_human', 'done', 'failed');""",
    ):
        op.execute(statement)


def _create_directory_and_events() -> None:
    # Mentors and venues: name only, editable, aliases keep history consistent.
    for table in ("mentors", "venues"):
        op.execute(f"""
            CREATE TABLE {table} (
                id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
                name text NOT NULL CHECK (length(btrim(name)) > 0),
                aliases text[] NOT NULL DEFAULT '{{}}',
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now(),
                deleted_at timestamptz
            );""")
        op.execute(f"CREATE INDEX {table}_chapter_id_idx ON {table} (chapter_id);")
        op.execute(
            f"CREATE UNIQUE INDEX {table}_chapter_name_key ON {table} "
            f"(chapter_id, lower(name)) WHERE deleted_at IS NULL;"
        )

    op.execute("""
        CREATE TABLE events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            title text NOT NULL CHECK (length(btrim(title)) > 0),
            event_type event_type NOT NULL,
            -- [Open] in data-model.md: theme and description are nullable until settled.
            theme text,
            description text,
            starts_at timestamptz NOT NULL,
            ends_at timestamptz CHECK (ends_at IS NULL OR ends_at > starts_at),
            mode event_mode NOT NULL,
            venue_id uuid REFERENCES venues(id) ON DELETE RESTRICT,
            venue_text text,
            online_link text,
            is_outdoor boolean,
            mentor_id uuid REFERENCES mentors(id) ON DELETE RESTRICT,
            mentor_text text,
            expected_audience integer CHECK (expected_audience IS NULL OR expected_audience >= 0),
            target_departments text[] NOT NULL CHECK (cardinality(target_departments) > 0),
            target_years text[] NOT NULL CHECK (cardinality(target_years) > 0),
            budget_amount numeric(12, 2) NOT NULL CHECK (budget_amount >= 0),
            stage smallint NOT NULL DEFAULT 0 CHECK (stage BETWEEN 0 AND 10),
            status event_status NOT NULL DEFAULT 'draft',
            is_dry_run boolean NOT NULL DEFAULT false,
            brief_version integer NOT NULL DEFAULT 1 CHECK (brief_version >= 1),
            -- Langfuse root trace for the event's whole run. Set at creation, never changed.
            trace_id text NOT NULL CHECK (length(trace_id) > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            -- Exactly one branch of the conditional requirement applies.
            CONSTRAINT events_offline_has_venue CHECK (
                mode <> 'offline' OR (
                    (venue_id IS NOT NULL OR venue_text IS NOT NULL) AND online_link IS NULL)),
            CONSTRAINT events_online_has_link CHECK (
                mode <> 'online' OR (
                    online_link IS NOT NULL AND venue_id IS NULL AND venue_text IS NULL)),
            CONSTRAINT events_has_mentor CHECK (mentor_id IS NOT NULL OR mentor_text IS NOT NULL)
        );""")
    op.execute("CREATE INDEX events_chapter_id_idx ON events (chapter_id);")
    op.execute("CREATE INDEX events_starts_at_idx ON events (chapter_id, starts_at);")

    op.execute("""
        CREATE TABLE event_brief_history (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            version integer NOT NULL,
            changes jsonb NOT NULL,
            source text NOT NULL CHECK (source IN ('command_box', 'form', 'edit')),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (event_id, version)
        );""")
    op.execute(
        "CREATE INDEX event_brief_history_chapter_id_idx ON event_brief_history (chapter_id);"
    )


def _create_artifacts_and_approvals() -> None:
    op.execute("""
        CREATE TABLE artifacts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            kind artifact_kind NOT NULL,
            version integer NOT NULL CHECK (version >= 1),
            parent_artifact_id uuid REFERENCES artifacts(id) ON DELETE RESTRICT,
            content jsonb NOT NULL DEFAULT '{}'::jsonb,
            storage_path text,
            brief_version integer NOT NULL,
            stale boolean NOT NULL DEFAULT false,
            -- 'agent' or the id of the user who made the version.
            created_by text NOT NULL,
            prompt_version text,
            source artifact_source NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (event_id, kind, version)
        );""")
    op.execute("CREATE INDEX artifacts_chapter_id_idx ON artifacts (chapter_id);")
    op.execute("CREATE INDEX artifacts_event_id_idx ON artifacts (event_id);")

    op.execute("""
        CREATE TABLE approvals (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            artifact_id uuid NOT NULL REFERENCES artifacts(id) ON DELETE CASCADE,
            status approval_status NOT NULL DEFAULT 'pending',
            decided_by uuid REFERENCES profiles(user_id) ON DELETE RESTRICT,
            decided_at timestamptz,
            note text,
            prompt_version text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            -- A decision is recorded with who and when, or it is not a decision.
            CONSTRAINT approvals_decision_is_recorded CHECK (
                status = 'pending' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL))
        );""")
    op.execute("CREATE INDEX approvals_chapter_id_idx ON approvals (chapter_id);")
    op.execute("CREATE INDEX approvals_artifact_id_idx ON approvals (artifact_id);")


def _create_tasks_and_helper() -> None:
    op.execute(f"""
        CREATE TABLE tasks (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            stage smallint NOT NULL CHECK (stage BETWEEN 0 AND 10),
            kind task_kind NOT NULL,
            -- The enumerated catalogue, enforced here as well as in code, so no row
            -- can name a job that does not exist (docs/data-model.md).
            task_type text NOT NULL CHECK (task_type IN ({_sql_list(TASK_TYPES)})),
            name text NOT NULL,
            status task_status NOT NULL DEFAULT 'pending',
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            last_error text,
            -- When a failed attempt may be retried (backoff). Not in data-model.md.
            next_run_at timestamptz,
            artifact_id uuid REFERENCES artifacts(id) ON DELETE SET NULL,
            due_at timestamptz,
            depends_on uuid[] NOT NULL DEFAULT '{{}}',
            plan_artifact_id uuid REFERENCES artifacts(id) ON DELETE RESTRICT,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            -- One task per type per event, so a plan cannot name the same job twice.
            UNIQUE (event_id, task_type)
        );""")
    op.execute("CREATE INDEX tasks_chapter_id_idx ON tasks (chapter_id);")
    op.execute("CREATE INDEX tasks_event_status_idx ON tasks (event_id, status);")
    op.execute("CREATE INDEX tasks_due_at_idx ON tasks (due_at) WHERE status = 'ready';")

    op.execute("""
        CREATE TABLE helper_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            kind helper_job_kind NOT NULL,
            -- Carries the event's trace_id so helper spans nest under the same root.
            payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            status helper_job_status NOT NULL DEFAULT 'queued',
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            claimed_at timestamptz,
            -- Silence detection: a claimed job with no heartbeat for 10 minutes is requeued.
            heartbeat_at timestamptz,
            finished_at timestamptz,
            result jsonb,
            error text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );""")
    op.execute("CREATE INDEX helper_jobs_chapter_id_idx ON helper_jobs (chapter_id);")
    op.execute(
        "CREATE INDEX helper_jobs_queue_idx ON helper_jobs (created_at) WHERE status = 'queued';"
    )

    # No secrets, no OTP, no portal cookies are ever stored here.
    op.execute("""
        CREATE TABLE helper_status (
            chapter_id uuid PRIMARY KEY REFERENCES chapters(id) ON DELETE CASCADE,
            last_seen timestamptz NOT NULL,
            version text NOT NULL
        );""")


def _create_checklists() -> None:
    op.execute("""
        CREATE TABLE checklist_templates (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            name text NOT NULL,
            -- NULL means the default template.
            event_type event_type,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );""")
    op.execute(
        "CREATE INDEX checklist_templates_chapter_id_idx ON checklist_templates (chapter_id);"
    )
    op.execute("""
        CREATE TABLE checklist_template_items (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            template_id uuid NOT NULL REFERENCES checklist_templates(id) ON DELETE CASCADE,
            label text NOT NULL,
            default_offset_days integer NOT NULL CHECK (default_offset_days >= 0),
            position integer NOT NULL,
            UNIQUE (template_id, position)
        );""")
    op.execute(
        "CREATE INDEX checklist_template_items_chapter_id_idx "
        "ON checklist_template_items (chapter_id);"
    )
    op.execute("""
        CREATE TABLE checklist_items (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            label text NOT NULL,
            owner_id uuid REFERENCES profiles(user_id) ON DELETE RESTRICT,
            due_at timestamptz,
            done boolean NOT NULL DEFAULT false,
            done_at timestamptz,
            note text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT checklist_items_done_has_time CHECK (NOT done OR done_at IS NOT NULL)
        );""")
    op.execute("CREATE INDEX checklist_items_chapter_id_idx ON checklist_items (chapter_id);")
    op.execute("CREATE INDEX checklist_items_owner_idx ON checklist_items (owner_id);")


def _create_audit_log() -> None:
    op.execute("""
        CREATE TABLE audit_log (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            -- NULL for system and agent actors.
            actor_id uuid,
            action text NOT NULL,
            entity text NOT NULL,
            entity_id uuid,
            at timestamptz NOT NULL DEFAULT now(),
            -- Never student emails, OTPs or tokens (docs/security-privacy.md).
            details jsonb NOT NULL DEFAULT '{}'::jsonb
        );""")
    op.execute("CREATE INDEX audit_log_chapter_at_idx ON audit_log (chapter_id, at DESC);")
    op.execute("CREATE INDEX audit_log_entity_idx ON audit_log (entity, entity_id);")


def _create_student_tables() -> None:
    """Empty in month one; the RLS suite asserts core and volunteer see nothing."""
    op.execute("""
        CREATE TABLE students (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            email text NOT NULL,
            phone text,
            first_seen_event_id uuid REFERENCES events(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (chapter_id, email)
        );""")
    op.execute("""
        CREATE TABLE registrations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            student_id uuid NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            department text,
            year text,
            source text,
            UNIQUE (event_id, student_id)
        );""")
    op.execute("""
        CREATE TABLE attendance (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            student_id uuid NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            checked_in_at timestamptz NOT NULL,
            UNIQUE (event_id, student_id)
        );""")
    op.execute("""
        CREATE TABLE feedback_responses (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            student_id uuid REFERENCES students(id) ON DELETE SET NULL,
            scores jsonb NOT NULL DEFAULT '{}'::jsonb,
            comments text
        );""")
    for table in _STUDENT_TABLES:
        op.execute(f"CREATE INDEX {table}_chapter_id_idx ON {table} (chapter_id);")


def _create_triggers() -> None:
    for table in _UPDATED_AT_TABLES:
        op.execute(f"""
            CREATE TRIGGER {table}_set_updated_at
            BEFORE UPDATE ON {table}
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();""")

    # brief_version has exactly one writer: this trigger. It bumps on any change to a
    # brief column, so "every brief change increments brief_version" cannot be
    # forgotten by a caller. trace_id is write-once.
    op.execute("""
        CREATE FUNCTION events_guard() RETURNS trigger
        LANGUAGE plpgsql SET search_path = public, pg_temp
        AS $$
        BEGIN
            IF NEW.trace_id IS DISTINCT FROM OLD.trace_id THEN
                RAISE EXCEPTION 'events.trace_id is set at creation and never changed';
            END IF;
            IF NEW.chapter_id IS DISTINCT FROM OLD.chapter_id THEN
                RAISE EXCEPTION 'events.chapter_id cannot change';
            END IF;
            IF (NEW.title, NEW.event_type, NEW.theme, NEW.description, NEW.starts_at,
                NEW.ends_at, NEW.mode, NEW.venue_id, NEW.venue_text, NEW.online_link,
                NEW.is_outdoor, NEW.mentor_id, NEW.mentor_text, NEW.expected_audience,
                NEW.target_departments, NEW.target_years, NEW.budget_amount)
               IS DISTINCT FROM
               (OLD.title, OLD.event_type, OLD.theme, OLD.description, OLD.starts_at,
                OLD.ends_at, OLD.mode, OLD.venue_id, OLD.venue_text, OLD.online_link,
                OLD.is_outdoor, OLD.mentor_id, OLD.mentor_text, OLD.expected_audience,
                OLD.target_departments, OLD.target_years, OLD.budget_amount)
            THEN
                NEW.brief_version = OLD.brief_version + 1;
            ELSE
                NEW.brief_version = OLD.brief_version;
            END IF;
            RETURN NEW;
        END $$;""")
    op.execute("""
        CREATE TRIGGER events_guard BEFORE UPDATE ON events
        FOR EACH ROW EXECUTE FUNCTION events_guard();""")

    # Approving locks that version: its content can no longer change. A change is a
    # new version needing a new approval (docs/workflow-engine.md, Approval gates).
    op.execute("""
        CREATE FUNCTION artifacts_lock_when_approved() RETURNS trigger
        LANGUAGE plpgsql SET search_path = public, pg_temp
        AS $$
        BEGIN
            IF (NEW.content IS DISTINCT FROM OLD.content
                OR NEW.storage_path IS DISTINCT FROM OLD.storage_path
                OR NEW.version IS DISTINCT FROM OLD.version
                OR NEW.kind IS DISTINCT FROM OLD.kind)
               AND EXISTS (
                   SELECT 1 FROM approvals
                   WHERE artifact_id = OLD.id AND status = 'approved') THEN
                RAISE EXCEPTION 'artifact % is approved and locked; create a new version', OLD.id;
            END IF;
            RETURN NEW;
        END $$;""")
    op.execute("""
        CREATE TRIGGER artifacts_lock_when_approved BEFORE UPDATE ON artifacts
        FOR EACH ROW EXECUTE FUNCTION artifacts_lock_when_approved();""")

    # audit_log is append-only for everyone, the owner included.
    op.execute("""
        CREATE FUNCTION audit_log_append_only() RETURNS trigger
        LANGUAGE plpgsql SET search_path = public, pg_temp
        AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only';
        END $$;""")
    op.execute("""
        CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
        FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();""")

    # A non-lead owner may only tick off and annotate their own checklist items.
    op.execute("""
        CREATE FUNCTION checklist_items_non_lead_columns() RETURNS trigger
        LANGUAGE plpgsql SET search_path = public, pg_temp
        AS $$
        BEGIN
            IF NOT is_lead() AND (
                NEW.label IS DISTINCT FROM OLD.label
                OR NEW.owner_id IS DISTINCT FROM OLD.owner_id
                OR NEW.due_at IS DISTINCT FROM OLD.due_at
                OR NEW.event_id IS DISTINCT FROM OLD.event_id
                OR NEW.chapter_id IS DISTINCT FROM OLD.chapter_id) THEN
                RAISE EXCEPTION 'only the lead can reassign or reschedule a checklist item';
            END IF;
            RETURN NEW;
        END $$;""")
    op.execute("""
        CREATE TRIGGER checklist_items_non_lead_columns BEFORE UPDATE ON checklist_items
        FOR EACH ROW EXECUTE FUNCTION checklist_items_non_lead_columns();""")


def _create_job_functions() -> None:
    """Atomic claiming and silent-claim requeue, as the plan's week 1 requires.

    `FOR UPDATE SKIP LOCKED` makes two helpers racing for one job impossible: the
    loser simply sees the next row or none.
    """
    op.execute("""
        CREATE FUNCTION claim_next_helper_job(p_chapter_id uuid, p_now timestamptz)
        RETURNS helper_jobs
        LANGUAGE plpgsql SET search_path = public, pg_temp
        AS $$
        DECLARE
            claimed helper_jobs;
        BEGIN
            UPDATE helper_jobs SET
                status = 'claimed',
                claimed_at = p_now,
                heartbeat_at = p_now,
                attempts = attempts + 1
            WHERE id = (
                SELECT id FROM helper_jobs
                WHERE chapter_id = p_chapter_id AND status = 'queued'
                ORDER BY created_at
                FOR UPDATE SKIP LOCKED
                LIMIT 1)
            RETURNING * INTO claimed;
            RETURN claimed;
        END $$;""")
    op.execute("""
        CREATE FUNCTION requeue_silent_helper_jobs(
            p_now timestamptz, p_silent_for interval, p_max_attempts integer)
        RETURNS integer
        LANGUAGE plpgsql SET search_path = public, pg_temp
        AS $$
        DECLARE
            affected integer;
        BEGIN
            -- A job that has used its attempts fails instead of looping forever.
            UPDATE helper_jobs SET
                status = CASE WHEN attempts >= p_max_attempts
                              THEN 'failed'::helper_job_status
                              ELSE 'queued'::helper_job_status END,
                error = CASE WHEN attempts >= p_max_attempts
                             THEN 'helper went silent and attempts are exhausted'
                             ELSE error END,
                finished_at = CASE WHEN attempts >= p_max_attempts THEN p_now ELSE NULL END,
                claimed_at = NULL,
                heartbeat_at = NULL
            WHERE status IN ('claimed', 'running')
              AND coalesce(heartbeat_at, claimed_at) < p_now - p_silent_for;
            GET DIAGNOSTICS affected = ROW_COUNT;
            RETURN affected;
        END $$;""")


def _enable_rls_and_grants() -> None:
    tables = [
        "mentors",
        "venues",
        "events",
        "event_brief_history",
        "artifacts",
        "approvals",
        "tasks",
        "helper_jobs",
        "helper_status",
        "checklist_templates",
        "checklist_template_items",
        "checklist_items",
        "audit_log",
        "students",
        "registrations",
        "attendance",
        "feedback_responses",
    ]
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")

    chapter = "chapter_id = current_chapter_id()"
    lead = f"{chapter} AND is_lead()"
    lead_or_core = f"{chapter} AND current_user_role() IN ('lead', 'core')"

    def policy(name: str, table: str, action: str, using: str | None, check: str | None) -> None:
        clauses = []
        if using:
            clauses.append(f"USING ({using})")
        if check:
            clauses.append(f"WITH CHECK ({check})")
        op.execute(
            f"CREATE POLICY {name} ON {table} FOR {action} TO authenticated {' '.join(clauses)};"
        )

    # Directory: everyone on the team can read names; only the lead edits them.
    for table in ("mentors", "venues"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO authenticated;")
        policy(f"{table}_select", table, "SELECT", f"{chapter} AND deleted_at IS NULL", None)
        policy(f"{table}_insert", table, "INSERT", None, lead)
        policy(f"{table}_update", table, "UPDATE", lead, lead)

    # events: lead reads and writes; core reads. Volunteers see no events at all and
    # reach their work only through checklist_items. Column grants keep stage,
    # status, is_dry_run, brief_version and trace_id out of reach of every user
    # path: the state machine, running with BYPASSRLS, is their sole writer.
    op.execute("GRANT SELECT, INSERT ON events TO authenticated;")
    op.execute(
        "GRANT UPDATE (title, event_type, theme, description, starts_at, ends_at, mode, "
        "venue_id, venue_text, online_link, is_outdoor, mentor_id, mentor_text, "
        "expected_audience, target_departments, target_years, budget_amount) "
        "ON events TO authenticated;"
    )
    policy("events_select", "events", "SELECT", lead_or_core, None)
    policy("events_insert", "events", "INSERT", None, lead)
    policy("events_update", "events", "UPDATE", lead, lead)

    op.execute("GRANT SELECT ON event_brief_history TO authenticated;")
    policy("event_brief_history_select", "event_brief_history", "SELECT", lead_or_core, None)

    # artifacts: lead and core read; both may add a version (core edits a draft);
    # only the lead may touch an existing row. Approving is the lead's alone.
    op.execute("GRANT SELECT, INSERT, UPDATE ON artifacts TO authenticated;")
    policy("artifacts_select", "artifacts", "SELECT", lead_or_core, None)
    policy("artifacts_insert", "artifacts", "INSERT", None, lead_or_core)
    policy("artifacts_update", "artifacts", "UPDATE", lead, lead)

    op.execute("GRANT SELECT ON approvals TO authenticated;")
    op.execute("GRANT UPDATE (status, decided_by, decided_at, note) ON approvals TO authenticated;")
    policy("approvals_select", "approvals", "SELECT", lead_or_core, None)
    policy("approvals_update", "approvals", "UPDATE", lead, lead)

    # tasks: read-only to users. Status changes only through the state machine.
    op.execute("GRANT SELECT ON tasks TO authenticated;")
    policy("tasks_select", "tasks", "SELECT", lead_or_core, None)

    # helper_jobs and helper_status: the lead runs the helper, so only the lead reads them.
    op.execute("GRANT SELECT ON helper_jobs, helper_status TO authenticated;")
    policy("helper_jobs_select", "helper_jobs", "SELECT", lead, None)
    policy("helper_status_select", "helper_status", "SELECT", lead, None)

    for table in ("checklist_templates", "checklist_template_items"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO authenticated;")
        policy(f"{table}_select", table, "SELECT", lead_or_core, None)
        policy(f"{table}_insert", table, "INSERT", None, lead)
        policy(f"{table}_update", table, "UPDATE", lead, lead)

    # checklist_items: lead sees all; core and volunteers see and tick only their own.
    own = f"{chapter} AND owner_id = auth.uid()"
    op.execute("GRANT SELECT, INSERT, UPDATE ON checklist_items TO authenticated;")
    policy("checklist_items_select_lead", "checklist_items", "SELECT", lead, None)
    policy("checklist_items_select_own", "checklist_items", "SELECT", own, None)
    policy("checklist_items_insert_lead", "checklist_items", "INSERT", None, lead)
    policy("checklist_items_update_lead", "checklist_items", "UPDATE", lead, lead)
    policy("checklist_items_update_own", "checklist_items", "UPDATE", own, own)

    # audit_log: the lead reads it. Nobody writes through a user path.
    op.execute("GRANT SELECT ON audit_log TO authenticated;")
    policy("audit_log_select", "audit_log", "SELECT", lead, None)

    # Student data: lead, read only, always (ROUND 7). Writes come from the backend.
    for table in _STUDENT_TABLES:
        op.execute(f"GRANT SELECT ON {table} TO authenticated;")
        policy(f"{table}_select", table, "SELECT", lead, None)


def _seed_default_checklist() -> None:
    op.execute("""
        INSERT INTO checklist_templates (id, chapter_id, name, event_type)
        VALUES ('00000000-0000-0000-0000-0000000000c1',
                '00000000-0000-0000-0000-000000000001', 'Default', NULL)
        ON CONFLICT (id) DO NOTHING;""")
    for position, (label, offset) in enumerate(_DEFAULT_CHECKLIST, start=1):
        safe_label = label.replace("'", "''")
        op.execute(f"""
            INSERT INTO checklist_template_items
                (chapter_id, template_id, label, default_offset_days, position)
            VALUES ('00000000-0000-0000-0000-000000000001',
                    '00000000-0000-0000-0000-0000000000c1',
                    '{safe_label}', {offset}, {position})
            ON CONFLICT (template_id, position) DO NOTHING;""")


def downgrade() -> None:
    # Forward-only in production (docs/deployment-ops.md); local development only.
    for fn in (
        "claim_next_helper_job(uuid, timestamptz)",
        "requeue_silent_helper_jobs(timestamptz, interval, integer)",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {fn};")
    for table in [
        "feedback_responses",
        "attendance",
        "registrations",
        "students",
        "audit_log",
        "checklist_items",
        "checklist_template_items",
        "checklist_templates",
        "helper_status",
        "helper_jobs",
        "tasks",
        "approvals",
        "artifacts",
        "event_brief_history",
        "events",
        "venues",
        "mentors",
    ]:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE;")
    for fn in (
        "events_guard()",
        "artifacts_lock_when_approved()",
        "audit_log_append_only()",
        "checklist_items_non_lead_columns()",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {fn};")
    for type_name in [
        "helper_job_status",
        "helper_job_kind",
        "task_status",
        "task_kind",
        "approval_status",
        "artifact_source",
        "artifact_kind",
        "event_status",
        "event_mode",
        "event_type",
    ]:
        op.execute(f"DROP TYPE IF EXISTS {type_name};")
