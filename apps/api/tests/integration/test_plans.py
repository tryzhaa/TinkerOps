"""An approved plan becomes tasks, and the engine releases them in order."""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection

from agents.planner import propose_plan
from ai.adapter import ProviderError, Result, ScriptedProvider
from common.constants import ArtifactKind as K
from common.constants import EventMode, EventType, Role
from tests.conftest import CHAPTER_ID, make_profile
from tests.factories import make_event
from workflow import approvals
from workflow.approvals import ApprovalError
from workflow.engine import set_task
from workflow.enums import TaskStatus
from workflow.plans import has_live_plan, store_default_plan, store_outcome

pytestmark = pytest.mark.integration


def statuses(db: Connection, event: uuid.UUID) -> dict[str, str]:
    return {
        r.task_type: r.status
        for r in db.execute(
            sa.text("SELECT task_type, status::text status FROM tasks WHERE event_id = :e"),
            {"e": event},
        )
    }


def make_plan(db: Connection, event: uuid.UUID, mode=EventMode.OFFLINE):
    return store_default_plan(db, CHAPTER_ID, event, mode, EventType.STUDY_JAM, "test")


def test_no_task_exists_before_the_plan_is_approved(db: Connection) -> None:
    event = make_event(db)
    make_plan(db, event)
    assert statuses(db, event) == {}


def test_approving_the_plan_creates_the_tasks_and_releases_only_the_first(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    _, approval = make_plan(db, event)
    approvals.approve(db, CHAPTER_ID, approval, lead)
    state = statuses(db, event)
    assert len(state) == 14
    assert state["checklist_seed"] == "done"  # the engine ran it itself
    assert state["draft_letter"] == "ready"  # no dependencies, so it can start
    for waiting in ("approve_letter", "render_letter", "portal_fill", "poster_brief"):
        assert state[waiting] == "pending"


def test_dependencies_are_real_task_ids_and_the_plan_is_recorded(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    artifact, approval = make_plan(db, event)
    approvals.approve(db, CHAPTER_ID, approval, lead)
    row = db.execute(
        sa.text(
            "SELECT a.depends_on, a.plan_artifact_id, a.stage, a.kind::text AS kind, "
            "d.task_type AS dep FROM tasks a JOIN tasks d ON d.id = a.depends_on[1] "
            "WHERE a.event_id = :e AND a.task_type = 'approve_letter'"
        ),
        {"e": event},
    ).one()
    assert row.dep == "draft_letter" and row.plan_artifact_id == artifact
    assert (row.stage, row.kind) == (0, "approval")


def test_approving_the_letter_cascades_through_the_gate_to_what_waited(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    _, plan_approval = make_plan(db, event)
    approvals.approve(db, CHAPTER_ID, plan_approval, lead)
    task = db.execute(
        sa.text("SELECT id FROM tasks WHERE event_id = :e AND task_type = 'draft_letter'"),
        {"e": event},
    ).scalar_one()
    set_task(db, task, TaskStatus.RUNNING)
    _, letter = approvals.create_version(
        db, CHAPTER_ID, event, K.LETTER_TEXT, {"text": "Dear Principal"},
        created_by="agent", source="agent", task_id=task,
    )  # fmt: skip
    assert statuses(db, event)["draft_letter"] == "awaiting_approval"
    approvals.approve(db, CHAPTER_ID, letter, lead)
    state = statuses(db, event)
    assert (state["draft_letter"], state["approve_letter"]) == ("done", "done")
    # The letter render and the poster brief waited on the stage 0 gate; both are released.
    # The portal still waits: the poster is made first, so portal_fill needs the render.
    assert state["render_letter"] == "ready" and state["poster_brief"] == "ready"
    assert state["portal_fill"] == "pending" and state["portal_readback"] == "pending"


def test_an_online_plan_has_no_letter_tasks(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db, mode="online")
    _, approval = make_plan(db, event, EventMode.ONLINE)
    approvals.approve(db, CHAPTER_ID, approval, lead)
    state = statuses(db, event)
    assert "draft_letter" not in state and "render_letter" not in state
    # Nothing gates the start online, but the portal waits for the poster to be made.
    assert state["poster_brief"] == "ready" and state["portal_fill"] == "pending"


def test_a_tampered_stored_plan_cannot_be_approved(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    for content in ({"tasks": []}, {"tasks": [{"task_type": "email_principal"}]}):
        _, approval = approvals.create_version(
            db, CHAPTER_ID, event, K.PLAN, content, created_by="agent", source="agent"
        )
        with pytest.raises(ApprovalError) as error:
            approvals.approve(db, CHAPTER_ID, approval, lead)
        assert error.value.code == "invalid_plan"
    assert statuses(db, event) == {}


def test_an_offline_plan_without_a_letter_cannot_be_approved(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    _, approval = approvals.create_version(
        db, CHAPTER_ID, event, K.PLAN,
        {"tasks": [{"task_type": "checklist_seed", "depends_on": []}]},
        created_by="agent", source="agent",
    )  # fmt: skip
    with pytest.raises(ApprovalError, match="invalid_plan"):
        approvals.approve(db, CHAPTER_ID, approval, lead)


def test_a_planner_proposal_is_stored_with_its_source_and_prompt_version(db: Connection) -> None:
    event = make_event(db)
    rule = propose_plan(ScriptedProvider([ProviderError("x")]), EventMode.OFFLINE, EventType.TALK)
    valid = [
        {"task_type": t.task_type.value, "depends_on": sorted(d.value for d in t.depends_on)}
        for t in rule.tasks
    ]
    agent = propose_plan(
        ScriptedProvider([Result(structured=valid)]), EventMode.OFFLINE, EventType.TALK
    )
    artifact, _ = store_outcome(db, CHAPTER_ID, event, agent)
    row = db.execute(
        sa.text(
            "SELECT source::text s, prompt_version pv, content->>'source' cs "
            "FROM artifacts WHERE id = :a"
        ),
        {"a": artifact},
    ).one()
    assert (row.s, row.pv, row.cs) == ("agent", "planner@3", "agent")


def test_no_provider_means_a_rule_plan_not_an_error(db: Connection) -> None:
    event = make_event(db)
    outcome = propose_plan(None, EventMode.OFFLINE, EventType.TALK)
    assert outcome.source == "rule" and "no AI provider" in (outcome.reason or "")
    store_outcome(db, CHAPTER_ID, event, outcome)
    assert has_live_plan(db, event)


def test_changing_the_events_mode_gives_a_fresh_plan_and_skips_what_no_longer_applies(
    db: Connection,
) -> None:
    from routes.event_form import Brief
    from workflow.brief_edit import apply_edit, current_brief

    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    _, approval = make_plan(db, event)
    approvals.approve(db, CHAPTER_ID, approval, lead)
    assert "draft_letter" in statuses(db, event)

    current = current_brief(db, event, CHAPTER_ID)
    online = Brief(
        title=current["title"], event_type=current["event_type"], mode="online",
        starts_at=current["starts_at"], ends_at=None, venue_text=None,
        online_link="https://meet.test.invalid/x", mentor_text="Arjun",
        target_departments=["CSE"], target_years=["2"], budget_amount=current["budget_amount"],
        description=None,
    )  # fmt: skip
    apply_edit(db, event, CHAPTER_ID, lead, online, expected_version=1)

    # The old plan is stale and a replacement is waiting; nothing new runs yet.
    live = db.execute(
        sa.text(
            "SELECT p.id, p.status::text s FROM artifacts a "
            "JOIN approvals p ON p.artifact_id = a.id "
            "WHERE a.event_id = :e AND a.kind = 'plan' AND a.version = 2"
        ),
        {"e": event},
    ).one()
    assert live.s == "pending"
    approvals.approve(db, CHAPTER_ID, live.id, lead)
    state = statuses(db, event)
    assert state["draft_letter"] == "skipped" and state["render_letter"] == "skipped"
    assert state["portal_fill"] in ("ready", "pending")
