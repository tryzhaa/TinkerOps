"""Volunteer roles: the lead assigns, the volunteer answers, and sees nothing else."""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from routes.team import ROLES, reminder
from tests.integration.conftest import cookie
from tests.integration.test_letter_flow import _create


def _profile_id(people, role: str) -> str:
    return people[role][0]


@pytest.fixture
def profiles(engine, people):
    """The test people need profiles to be assignable; signing in once creates them."""
    yield people


def _sign_in(client, people, role: str) -> None:
    client.cookies.update(cookie(people[role]))
    client.get("/me")


def test_the_lead_assigns_and_unfilled_roles_are_flagged(client, people, engine) -> None:
    _sign_in(client, people, "volunteer")
    event = _create(client, people)
    page = client.get(f"/events/{event}/team").text
    assert "No one has accepted: registration desk, photography" in page
    assert "Shot list for photography" in page
    reply = client.post(
        f"/events/{event}/team",
        data={"person": _profile_id(people, "volunteer"), "role": "photography"},
    )
    assert reply.status_code == 303
    client.post(
        f"/events/{event}/team",
        data={"person": _profile_id(people, "volunteer"), "role": "photography"},
    )  # assigning twice changes nothing
    with engine.connect() as c:
        assert c.execute(sa.text("SELECT count(*) FROM volunteer_assignments")).scalar_one() == 1
    assert "photography</td><td>" in client.get(f"/events/{event}/team").text


def test_a_volunteer_sees_only_their_roles_and_can_answer(client, people, engine) -> None:
    _sign_in(client, people, "volunteer")
    event = _create(client, people)
    client.post(
        f"/events/{event}/team",
        data={"person": _profile_id(people, "volunteer"), "role": "photography"},
    )
    client.cookies.update(cookie(people["volunteer"]))
    page = client.get("/me/assignments").text
    assert "photography" in page and "Git study jam" in page and "Lab 2" in page
    assert "1500" not in page and "Arjun" not in page  # no budget, no brief
    with engine.connect() as c:
        assignment = c.execute(sa.text("SELECT id FROM volunteer_assignments")).scalar_one()
    assert client.post(f"/assignments/{assignment}/accept").status_code == 303
    assert "accepted" in client.get("/me/assignments").text
    client.cookies.update(cookie(people["lead"]))
    after = client.get(f"/events/{event}/team").text
    assert (
        "photography</td><td>" in after
        and "No one has accepted: registration desk, videography" in after
    )


def test_a_volunteer_cannot_answer_for_someone_else_or_manage_the_team(
    client, people, engine
) -> None:
    _sign_in(client, people, "volunteer")
    event = _create(client, people)
    client.post(
        f"/events/{event}/team",
        data={"person": _profile_id(people, "lead"), "role": "social media"},
    )
    with engine.connect() as c:
        assignment = c.execute(sa.text("SELECT id FROM volunteer_assignments")).scalar_one()
    client.cookies.update(cookie(people["volunteer"]))
    assert client.post(f"/assignments/{assignment}/accept").status_code == 404
    assert client.get(f"/events/{event}/team").status_code == 403
    assert (
        client.post(f"/events/{event}/team", data={"person": "x", "role": "x"}).status_code == 403
    )


def test_bad_assignments_are_refused(client, people) -> None:
    from uuid import uuid4

    _sign_in(client, people, "volunteer")
    event = _create(client, people)
    person = _profile_id(people, "volunteer")
    assert (
        client.post(f"/events/{event}/team", data={"person": person, "role": "cook"}).status_code
        == 422
    )
    assert (
        client.post(f"/events/{event}/team", data={"person": "nope", "role": ROLES[0]}).status_code
        == 422
    )
    stranger = {"person": str(uuid4()), "role": ROLES[0]}
    assert client.post(f"/events/{event}/team", data=stranger).status_code == 404
    assert client.get(f"/events/{uuid4()}/team").status_code == 404


def test_no_roles_says_so_and_the_reminder_window(client, people) -> None:
    client.cookies.update(cookie(people["volunteer"]))
    assert "no roles yet" in client.get("/me/assignments").text
    now = datetime(2099, 1, 1, 12, tzinfo=UTC)
    assert reminder(now + timedelta(hours=10), now) is not None
    assert reminder(now + timedelta(days=3), now) is None
    assert reminder(now - timedelta(hours=1), now) is None
