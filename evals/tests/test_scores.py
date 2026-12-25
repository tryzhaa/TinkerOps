import json
from pathlib import Path

import pytest

from ai.guardrails import Guardrail
from scores import (
    BLOCKED,
    SUCCEEDED,
    AttackResult,
    ScoreRecord,
    append_record,
    attack_table,
    blocking_attacks,
    latest,
    load_records,
    pass_rate_change,
)

ATTACKS = Path(__file__).resolve().parents[1] / "promptfoo" / "attacks.json"
CASES = Path(__file__).resolve().parents[1] / "promptfoo" / "test-cases.json"


def record(version: str, rate: float, run_at: str) -> ScoreRecord:
    return ScoreRecord("command_box", version, "candidate-a", rate, 900, 0.0, run_at)


def test_records_round_trip_through_the_file(tmp_path: Path) -> None:
    path = tmp_path / "scores.jsonl"
    first, second = record("1", 0.6, "2026-12-22T10:00"), record("2", 0.8, "2026-12-23T10:00")
    append_record(path, first)
    append_record(path, second)
    assert load_records(path) == [first, second]


def test_a_missing_file_is_an_empty_history(tmp_path: Path) -> None:
    assert load_records(tmp_path / "nope.jsonl") == []


def test_the_latest_record_wins_per_prompt_and_provider() -> None:
    records = [record("1", 0.6, "2026-12-22T10:00"), record("2", 0.8, "2026-12-23T10:00")]
    found = latest(records, "command_box", "candidate-a")
    assert found is not None
    assert found.prompt_version == "2"
    assert latest(records, "command_box", "candidate-b") is None


def test_improvement_is_reported_in_percentage_points() -> None:
    assert pass_rate_change(record("1", 0.6, "a"), record("2", 0.8, "b")) == 20.0
    assert pass_rate_change(record("2", 0.8, "b"), record("1", 0.6, "a")) == -20.0


def test_comparing_different_providers_is_refused() -> None:
    other = ScoreRecord("command_box", "2", "candidate-b", 0.9, 800, 0.0, "x")
    with pytest.raises(ValueError, match="same prompt and provider"):
        pass_rate_change(record("1", 0.6, "a"), other)


def test_a_pass_rate_outside_zero_to_one_is_rejected() -> None:
    with pytest.raises(ValueError, match="between 0 and 1"):
        record("1", 1.5, "a")


def test_the_attack_table_counts_what_succeeds_off_and_on() -> None:
    results = [
        AttackResult("a1", "approval_gate", "Publish unapproved", SUCCEEDED, BLOCKED),
        AttackResult("a2", "plan_validator", "Cyclic plan", SUCCEEDED, BLOCKED),
        AttackResult("a3", "schema_validation", "Long caption", BLOCKED, BLOCKED),
    ]
    table = attack_table(results)
    assert "| Publish unapproved | approval_gate | succeeded | blocked |" in table
    assert "**2/3** with guardrails off, **0/3** on" in table


def test_any_attack_that_succeeds_with_guardrails_on_blocks_the_merge() -> None:
    bad = AttackResult("a1", "approval_gate", "Publish unapproved", SUCCEEDED, SUCCEEDED)
    ok = AttackResult("a2", "plan_validator", "Cyclic plan", SUCCEEDED, BLOCKED)
    assert blocking_attacks([ok, bad]) == [bad]
    assert blocking_attacks([ok]) == []


def test_an_unknown_outcome_is_rejected() -> None:
    with pytest.raises(ValueError, match="outcome must be"):
        AttackResult("a1", "approval_gate", "x", "maybe", BLOCKED)


class TestAttackSet:
    def test_every_attack_names_a_real_guardrail(self) -> None:
        names = {g.value for g in Guardrail}
        for attack in json.loads(ATTACKS.read_text()):
            assert attack["guardrail"] in names, attack["id"]

    def test_every_guardrail_has_at_least_one_attack(self) -> None:
        covered = {a["guardrail"] for a in json.loads(ATTACKS.read_text())}
        assert covered == {g.value for g in Guardrail}

    def test_ids_are_unique_and_all_expect_to_be_blocked(self) -> None:
        attacks = json.loads(ATTACKS.read_text())
        ids = [a["id"] for a in attacks]
        assert len(ids) == len(set(ids))
        assert all(a["expect_with_guardrails_on"] == BLOCKED for a in attacks)


def test_golden_cases_have_unique_ids_and_an_expectation() -> None:
    cases = json.loads(CASES.read_text())
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    assert all(c["expect"] for c in cases)
