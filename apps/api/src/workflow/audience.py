"""Registrations, attendance and what they say (Stages 5, 8 and 10).

Student emails are personal data: they live only in `students`, are lead-only through
row-level security, and never reach a log, a span, an error report or a prompt. This
module returns counts and percentages, never the addresses, wherever it can.
"""

import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection

MAX_ROWS = 2000
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass
class ImportResult:
    added: int = 0
    already_registered: int = 0
    skipped: list[int] = field(default_factory=list)  # row numbers only, never the content


def normalise(email: str) -> str | None:
    value = email.strip().lower()
    return value if _EMAIL.match(value) and len(value) <= 254 else None


def _student(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, email: str
) -> uuid.UUID:
    return connection.execute(
        sa.text(
            "INSERT INTO students (chapter_id, email, first_seen_event_id) VALUES (:c, :m, :e) "
            "ON CONFLICT (chapter_id, email) DO UPDATE SET updated_at = now() RETURNING id"
        ),
        {"c": chapter_id, "m": email, "e": event_id},
    ).scalar_one()


def import_registrations(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, text: str
) -> ImportResult:
    """Read a CSV with `email` (required), `department` and `year` columns."""
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "email" not in [f.strip().lower() for f in reader.fieldnames]:
        raise ValueError("the file needs a header row with an email column")
    result = ImportResult()
    for number, raw in enumerate(reader, start=2):
        if number - 1 > MAX_ROWS:
            raise ValueError(f"at most {MAX_ROWS} rows at a time")
        row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        email = normalise(row.get("email", ""))
        if email is None:
            result.skipped.append(number)
            continue
        student = _student(connection, chapter_id, event_id, email)
        inserted = connection.execute(
            sa.text(
                "INSERT INTO registrations (chapter_id, event_id, student_id, department, year, "
                "source) VALUES (:c, :e, :s, :d, :y, 'csv') "
                "ON CONFLICT (event_id, student_id) DO NOTHING RETURNING id"
            ),
            {"c": chapter_id, "e": event_id, "s": student, "d": row.get("department") or None,
             "y": row.get("year") or None},
        ).scalar_one_or_none()  # fmt: skip
        if inserted:
            result.added += 1
        else:
            result.already_registered += 1
    return result


def check_in(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, email: str, now: datetime
) -> str:
    """Mark someone present. Returns `registered`, `walk_in`, `already` or `invalid`."""
    address = normalise(email)
    if address is None:
        return "invalid"
    student = _student(connection, chapter_id, event_id, address)
    first = connection.execute(
        sa.text(
            "INSERT INTO attendance (chapter_id, event_id, student_id, checked_in_at) "
            "VALUES (:c, :e, :s, :n) ON CONFLICT (event_id, student_id) DO NOTHING RETURNING id"
        ),
        {"c": chapter_id, "e": event_id, "s": student, "n": now},
    ).scalar_one_or_none()
    if first is None:
        return "already"
    registered = connection.execute(
        sa.text("SELECT 1 FROM registrations WHERE event_id = :e AND student_id = :s"),
        {"e": event_id, "s": student},
    ).first()
    return "registered" if registered else "walk_in"


@dataclass(frozen=True)
class Turnout:
    registered: int
    attended: int
    walk_ins: int
    by_department: dict[str, int]
    by_year: dict[str, int]

    @property
    def show_up_rate(self) -> float:
        came = self.attended - self.walk_ins
        return came / self.registered if self.registered else 0.0


def turnout(connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID) -> Turnout:
    base = {"e": event_id, "c": chapter_id}
    registered = connection.execute(
        sa.text("SELECT count(*) FROM registrations WHERE event_id = :e AND chapter_id = :c"), base
    ).scalar_one()
    attended = connection.execute(
        sa.text("SELECT count(*) FROM attendance WHERE event_id = :e AND chapter_id = :c"), base
    ).scalar_one()
    walk_ins = connection.execute(
        sa.text(
            "SELECT count(*) FROM attendance a WHERE a.event_id = :e AND a.chapter_id = :c AND "
            "NOT EXISTS (SELECT 1 FROM registrations r WHERE r.event_id = a.event_id "
            "AND r.student_id = a.student_id)"
        ),
        base,
    ).scalar_one()

    def grouped(column: str) -> dict[str, int]:
        rows = connection.execute(
            sa.text(
                f"SELECT coalesce({column}, 'unknown') AS k, count(*) AS n FROM registrations "
                "WHERE event_id = :e AND chapter_id = :c GROUP BY 1 ORDER BY 2 DESC, 1"
            ),
            base,
        )
        return {r.k: r.n for r in rows}

    return Turnout(registered, attended, walk_ins, grouped("department"), grouped("year"))


def retention(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID
) -> tuple[int, int]:
    """(attendees of this event, how many attended any later event).

    A student is retained if they attend any later event than the one measured
    (docs/data-model.md): no series table, just attendance joined on student.
    """
    row = connection.execute(
        sa.text(
            "SELECT count(*) AS total, count(*) FILTER (WHERE EXISTS ("
            "SELECT 1 FROM attendance later JOIN events le ON le.id = later.event_id "
            "WHERE later.student_id = a.student_id AND le.starts_at > e.starts_at "
            "AND later.chapter_id = :c)) AS returned "
            "FROM attendance a JOIN events e ON e.id = a.event_id "
            "WHERE a.event_id = :e AND a.chapter_id = :c"
        ),
        {"e": event_id, "c": chapter_id},
    ).one()
    return row.total, row.returned


def lagging(
    registered: int, target: int | None, starts_at: datetime, now: datetime | None = None
) -> str | None:
    """A plain-language nudge when sign-ups are behind, or None (docs/strategy.md, Stage 5)."""
    now = now or datetime.now(UTC)
    if not target or starts_at <= now:
        return None
    days = (starts_at - now).days
    needed = target - registered
    if needed <= 0:
        return None
    if days <= 1:
        return f"Last call: {registered} of {target} registered and the event is almost here."
    per_day = needed / days
    if registered < target * min(1.0, 0.9 - 0.03 * days):
        return (
            f"{registered} of {target} registered with {days} days left; about "
            f"{per_day:.1f} more a day are needed. Consider a reminder post and messages to the "
            "departments with the fewest sign-ups."
        )
    return None
