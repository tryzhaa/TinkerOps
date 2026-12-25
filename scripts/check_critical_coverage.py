"""Fail unless every critical path has at least 80% line coverage (docs/conventions.md).

Critical paths: the state machine, the agents and the approval gates. Reads the
`.coverage` data file that `pytest --cov` leaves behind.
"""

import sys

from coverage import Coverage

THRESHOLD = 80.0
CRITICAL = (
    "apps/api/src/workflow/engine.py",
    "apps/api/src/workflow/transitions.py",
    "apps/api/src/workflow/plan.py",
    "apps/api/src/workflow/plans.py",
    "apps/api/src/workflow/approvals.py",
    "apps/api/src/workflow/outbound.py",
    "apps/api/src/workflow/staleness.py",
    "apps/api/src/workflow/runner.py",
    "apps/api/src/workflow/helper_service.py",
    "apps/api/src/agents/",
    "apps/api/src/ai/",
)


def main() -> int:
    data = Coverage()
    data.load()
    failed = False
    for target in CRITICAL:
        files = [f for f in data.get_data().measured_files() if target in f]
        if not files:
            print(f"MISSING  {target}: not measured")
            failed = True
            continue
        covered = total = 0
        for name in files:
            _, statements, _, missing, _ = data.analysis2(name)
            total += len(statements)
            covered += len(statements) - len(missing)
        percent = 100.0 * covered / total if total else 100.0
        status = "ok     " if percent >= THRESHOLD else "BELOW  "
        failed |= percent < THRESHOLD
        print(f"{status} {percent:5.1f}%  {target}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
