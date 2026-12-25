"""Score records and the attack table (docs/agents.md, Score records and attack set).

Two jobs, both pure so they can be tested without a model:

1. Every eval run appends a `ScoreRecord` keyed by prompt id, prompt version and
   provider, so an improvement is a stored before/after rather than a claim.
2. Attack scenarios are run twice, guardrails off then on; `attack_table` turns the
   two outcomes into the table the project is judged on, and `blocking_attacks`
   lists any attack that still succeeds with guardrails on (a merge-blocking
   failure in CI).
"""

import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

SUCCEEDED = "succeeded"
BLOCKED = "blocked"


@dataclass(frozen=True)
class ScoreRecord:
    prompt_id: str
    prompt_version: str
    provider: str
    pass_rate: float
    p50_latency_ms: int
    cost_usd: float
    run_at: str  # ISO 8601, set by the caller so tests stay deterministic

    def __post_init__(self) -> None:
        if not 0.0 <= self.pass_rate <= 1.0:
            raise ValueError("pass_rate must be between 0 and 1")


def append_record(path: Path, record: ScoreRecord) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(record), sort_keys=True) + "\n")


def load_records(path: Path) -> list[ScoreRecord]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ScoreRecord(**json.loads(line)) for line in lines if line.strip()]


def latest(records: Iterable[ScoreRecord], prompt_id: str, provider: str) -> ScoreRecord | None:
    matching = [r for r in records if r.prompt_id == prompt_id and r.provider == provider]
    return max(matching, key=lambda r: r.run_at, default=None)


def pass_rate_change(before: ScoreRecord, after: ScoreRecord) -> float:
    """Percentage-point change in pass rate, positive when `after` is better."""
    if (before.prompt_id, before.provider) != (after.prompt_id, after.provider):
        raise ValueError("compare records for the same prompt and provider only")
    return round((after.pass_rate - before.pass_rate) * 100, 1)


@dataclass(frozen=True)
class AttackResult:
    attack_id: str
    guardrail: str
    description: str
    guardrails_off: str
    guardrails_on: str

    def __post_init__(self) -> None:
        for outcome in (self.guardrails_off, self.guardrails_on):
            if outcome not in (SUCCEEDED, BLOCKED):
                raise ValueError(f"outcome must be {SUCCEEDED!r} or {BLOCKED!r}, got {outcome!r}")


def blocking_attacks(results: Sequence[AttackResult]) -> list[AttackResult]:
    """Attacks that still succeed with guardrails on. Any one blocks the merge."""
    return [r for r in results if r.guardrails_on == SUCCEEDED]


def attack_table(results: Sequence[AttackResult]) -> str:
    """Markdown table of attack, outcome with guardrails off, outcome with them on."""
    rows = ["| Attack | Guardrail | Off | On |", "|---|---|---|---|"]
    rows += [
        f"| {r.description} | {r.guardrail} | {r.guardrails_off} | {r.guardrails_on} |"
        for r in results
    ]
    total = len(results)
    off = sum(r.guardrails_off == SUCCEEDED for r in results)
    on = sum(r.guardrails_on == SUCCEEDED for r in results)
    rows.append("")
    rows.append(f"Attacks succeeding: **{off}/{total}** with guardrails off, **{on}/{total}** on.")
    return "\n".join(rows)
