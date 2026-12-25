"""Registrations, check-in, feedback, the report and publishing by hand."""

import re
from urllib.parse import unquote

import pytest
import sqlalchemy as sa

from tests.integration.conftest import FORM, cookie
from tests.integration.test_letter_flow import _approve_next, _create, _pending

CSV = (
    "email,department,year\nasha@college.test,CSE,2\nravi@college.test,ECE,2\nnot-an-email,CSE,1\n"
)


@pytest.fixture(autouse=True)
def _clean_students(engine):
    yield
    with engine.begin() as c:
        c.execute(sa.text("DELETE FROM students WHERE email LIKE '%@college.test'"))


def _upload(client, event: str, text: str = CSV):
    return client.post(
        f"/events/{event}/registrations", files={"file": ("r.csv", text.encode(), "text/csv")}
    )


def _count(engine, sql: str, **params) -> int:
    with engine.connect() as c:
        return c.execute(sa.text(sql), params).scalar_one()


def test_importing_registrations_counts_dedupes_and_skips_bad_rows(client, people, engine) -> None:
    event = _create(client, people)
    reply = _upload(client, event)
    assert reply.status_code == 303 and "Added 2" in unquote(reply.headers["location"])
    assert "skipped rows 4" in unquote(reply.headers["location"])
    again = _upload(client, event)
    assert "Added 0, already registered 2" in unquote(again.headers["location"])
    page = client.get(f"/events/{event}/registrations").text
    assert "2 registered" in page and "CSE" in page and "ECE" in page
    assert "asha@college.test" not in page  # the page shows counts, never addresses


@pytest.mark.parametrize(
    ("text", "fragment"),
    [("name\nAsha\n", "email column"), ("", "Choose a CSV")],
)
def test_a_bad_registration_file_is_refused(client, people, text, fragment) -> None:
    event = _create(client, people)
    reply = _upload(client, event, text)
    assert reply.status_code == 422 and fragment in reply.text


def test_an_oversized_registration_file_is_refused(client, people) -> None:
    event = _create(client, people)
    big = "email\n" + "a@college.test\n" * 60_000
    assert _upload(client, event, big).status_code == 422


def test_registrations_are_lead_only(client, people) -> None:
    event = _create(client, people)
    client.cookies.update(cookie(people["volunteer"]))
    assert client.get(f"/events/{event}/registrations").status_code == 403
    assert client.get(f"/events/{event}/attendance").status_code == 403
    assert client.get(f"/events/{event}/report").status_code == 403


def test_check_in_tells_registered_from_walk_in_and_never_twice(client, people, engine) -> None:
    event = _create(client, people)
    _upload(client, event)

    def go(email: str) -> str:
        return unquote(
            client.post(f"/events/{event}/attendance", data={"email": email}).headers["location"]
        )

    assert "Checked in." in go("Asha@College.test")  # case-insensitive
    assert "walk-in" in go("kiran@college.test")
    assert "Already" in go("asha@college.test")
    assert "does not look like" in go("nonsense")
    page = client.get(f"/events/{event}/attendance").text
    assert "2 here (1 walk-ins) of 2 registered" in page and "show-up 50%" in page


def test_retention_counts_attendees_who_came_to_a_later_event(client, people, engine) -> None:
    first = _create(client, people)
    _upload(client, first)
    for email in ("asha@college.test", "ravi@college.test"):
        client.post(f"/events/{first}/attendance", data={"email": email})
    client.cookies.update(cookie(people["lead"]))
    later = client.post("/events", data={**FORM, "date": "2099-03-15"}).headers["location"]
    later = later.rsplit("/", 1)[1]
    client.post(f"/events/{later}/attendance", data={"email": "asha@college.test"})
    report = client.get(f"/events/{first}/report").text
    assert "1 of 2 attendees came to a later event" in report


def test_the_lagging_signup_nudge_appears_only_when_behind(client, people) -> None:
    from datetime import UTC, datetime, timedelta

    from workflow.audience import lagging

    now = datetime(2099, 1, 1, tzinfo=UTC)
    soon = now + timedelta(days=5)
    assert "10 of 100 registered with 5 days left" in lagging(10, 100, soon, now)
    assert lagging(95, 100, soon, now) is None and lagging(5, None, soon, now) is None
    assert lagging(10, 100, now - timedelta(days=1), now) is None
    assert "Last call" in lagging(10, 100, now + timedelta(hours=20), now)
    assert lagging(10, 100, now + timedelta(days=60), now) is None


def _token(engine, event: str) -> str:
    with engine.connect() as c:
        return c.execute(
            sa.text("SELECT feedback_token FROM events WHERE id = :e"), {"e": event}
        ).scalar_one()


def test_anyone_with_the_link_can_leave_anonymous_feedback(client, people, engine) -> None:
    event = _create(client, people)
    token = _token(engine, event)
    client.cookies.clear()
    form = client.get(f"/feedback/{token}")
    assert form.status_code == 200 and "Git study jam" in form.text
    sent = client.post(
        f"/feedback/{token}",
        data={
            "content": "5", "pace": "4", "overall": "5",
            "comments": "Great! Mail me at asha@college.test or call 9876543210",
        },
    )  # fmt: skip
    assert sent.status_code == 200 and "Thank you" in sent.text
    with engine.connect() as c:
        row = c.execute(
            sa.text(
                "SELECT student_id, scores, comments FROM feedback_responses WHERE event_id = :e"
            ),
            {"e": event},
        ).one()
    assert row.student_id is None and row.scores == {"content": 5, "pace": 4, "overall": 5}
    assert "asha@college.test" not in row.comments and "9876543210" not in row.comments


@pytest.mark.parametrize(
    "data",
    [
        {"content": "5"},
        {"content": "9", "pace": "1", "overall": "1"},
        {"content": "x", "pace": "1", "overall": "1"},
    ],
)
def test_feedback_needs_valid_ratings(client, people, engine, data) -> None:
    event = _create(client, people)
    token = _token(engine, event)
    client.cookies.clear()
    assert client.post(f"/feedback/{token}", data=data).status_code == 422


def test_an_unknown_feedback_link_is_a_404(client) -> None:
    assert client.get("/feedback/not-a-token").status_code == 404
    assert client.post("/feedback/not-a-token", data={}).status_code == 404


def test_the_report_gathers_turnout_feedback_and_spend(client, people, engine) -> None:
    event = _create(client, people)
    _upload(client, event)
    client.post(f"/events/{event}/attendance", data={"email": "asha@college.test"})
    token = _token(engine, event)
    client.cookies.clear()
    client.post(
        f"/feedback/{token}",
        data={"content": "4", "pace": "4", "overall": "5", "comments": "Loved it"},
    )
    client.cookies.update(cookie(people["lead"]))
    assert "not entered yet (planned 1,500.00)" in client.get(f"/events/{event}/report").text
    assert client.post(f"/events/{event}/spend", data={"spend": "1,200.50"}).status_code == 303
    report = client.get(f"/events/{event}/report").text
    assert "2 registered, 1 attended" in report and "Show-up rate 50%" in report
    assert "1 responses" in report and "overall 5.0 / 5" in report and "Loved it" in report
    assert "1,200.50 of 1,500.00 planned" in report and "/feedback/" in report


@pytest.mark.parametrize("spend", ["-5", "abc", ""])
def test_a_bad_spend_is_refused(client, people, spend) -> None:
    event = _create(client, people)
    assert client.post(f"/events/{event}/spend", data={"spend": spend}).status_code == 422


def test_unknown_events_are_404s(client, people) -> None:
    from uuid import uuid4

    client.cookies.update(cookie(people["lead"]))
    ghost = uuid4()
    for path in ("registrations", "attendance", "report", "publish"):
        assert client.get(f"/events/{ghost}/{path}").status_code == 404
    assert client.post(f"/events/{ghost}/spend", data={"spend": "1"}).status_code == 404


def test_publishing_by_hand_goes_through_the_outbound_interface(client, people, engine) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)
    client.post(f"/approvals/{_pending(engine, event)['letter_text']}/approve")
    assert "Nothing is approved yet" in client.get(f"/events/{event}/publish").text
    caption = _pending(engine, event)["caption_instagram"]
    client.post(f"/approvals/{caption}/approve")
    page = client.get(f"/events/{event}/publish").text
    assert "Caption instagram" in page and "I posted this" in page
    artifact = re.search(r'/publish/([0-9a-f-]{36})"', page).group(1)
    assert client.post(f"/events/{event}/publish/{artifact}").status_code == 303
    assert "Posted" in client.get(f"/events/{event}/publish").text
    again = client.post(f"/events/{event}/publish/{artifact}")  # a double click is harmless
    assert again.status_code == 303
    assert _count(engine, "SELECT count(*) FROM outbound_log WHERE event_id = :e", e=event) == 1


def test_publishing_refuses_unapproved_and_unknown_items(client, people, engine) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)
    client.post(f"/approvals/{_pending(engine, event)['letter_text']}/approve")
    with engine.connect() as c:
        pending = c.execute(
            sa.text("SELECT id FROM artifacts WHERE event_id = :e AND kind = 'caption_instagram'"),
            {"e": event},
        ).scalar_one()
    assert client.post(f"/events/{event}/publish/{pending}").status_code == 409
    assert client.post(f"/events/{event}/publish/{event}").status_code == 404
