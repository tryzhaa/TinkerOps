"""Planner scenarios: it proposes within the catalogue, and never blocks an event."""

from typing import Any

from agents.planner import propose_plan
from ai.adapter import ProviderError, Result, ScriptedProvider
from common.constants import EventMode, EventType
from workflow.task_catalogue import TaskType


def plan(items: Any, mode: EventMode = EventMode.OFFLINE):
    provider = ScriptedProvider(
        [Result(structured=items) if not isinstance(items, Exception) else items]
    )
    return propose_plan(provider, mode, EventType.STUDY_JAM)


def types(outcome: Any) -> set[TaskType]:
    return {t.task_type for t in outcome.tasks}


def test_a_valid_offline_plan_is_accepted_and_marked_as_proposed() -> None:
    rule = plan(ProviderError("x"))
    out = plan(
        [
            {"task_type": t.task_type.value, "depends_on": [d.value for d in t.depends_on]}
            for t in rule.tasks
        ]
    )
    assert out.source == "agent" and out.reason is None
    assert TaskType.DRAFT_LETTER in types(out)


def test_an_online_default_has_no_letter() -> None:
    out = plan(ProviderError("x"), EventMode.ONLINE)
    assert TaskType.DRAFT_LETTER not in types(out)
    assert out.source == "rule"


def test_a_task_outside_the_catalogue_is_discarded_for_the_default() -> None:
    out = plan([{"task_type": "email_principal"}])
    assert out.source == "rule" and out.reason == "unknown_task_type"
    assert TaskType.DRAFT_LETTER in types(out)


def test_a_cyclic_plan_is_discarded() -> None:
    out = plan(
        [
            {"task_type": "draft_letter", "depends_on": ["approve_letter"]},
            {"task_type": "approve_letter", "depends_on": ["draft_letter"]},
        ]
    )
    assert out.source == "rule"


def test_an_offline_plan_without_a_letter_is_rejected() -> None:
    out = plan([{"task_type": "checklist_seed"}])
    assert out.source == "rule"


def test_an_outage_or_quota_error_falls_back_without_raising() -> None:
    out = plan(ProviderError("quota"))
    assert out.source == "rule" and "quota" in (out.reason or "")


def test_garbage_output_falls_back() -> None:
    assert plan("not a list").source == "rule"
    assert plan(None).source == "rule"


def test_only_the_mode_and_type_reach_the_model() -> None:
    provider = ScriptedProvider([ProviderError("x")])
    propose_plan(provider, EventMode.OFFLINE, EventType.TALK)
    sent = " ".join(m.content for m in provider.calls[0])
    assert '"mode": "offline"' in sent and "title" not in sent
