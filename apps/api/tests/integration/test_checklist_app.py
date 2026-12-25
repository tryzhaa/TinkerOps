"""The checklist screens, through the real app."""

import uuid

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from tests.integration.conftest import FORM, cookie


def _create(client, people) -> str:
    client.cookies.update(cookie(people["lead"]))
    return client.post("/events", data=FORM).headers["location"].rsplit("/", 1)[1]


def _items(engine: Engine, event: str):
    with engine.connect() as c:
        return c.execute(
            sa.text(
                "SELECT id, label, owner_id, due_at, offset_days, done, note FROM checklist_items "
                "WHERE event_id = :e ORDER BY label"
            ),
            {"e": event},
        ).all()


def _volunteer_id(engine: Engine, people) -> str:
    # The volunteer's profile appears the first time they sign in.
    return str(uuid.UUID(people["volunteer"][0]))


def _sign_in_volunteer(client, people) -> None:
    client.cookies.clear()
    client.cookies.update(cookie(people["volunteer"]))
    client.get("/me")


def test_creating_an_event_seeds_ten_items_and_the_event_page_shows_progress(
    client, people, engine
) -> None:
    event = _create(client, people)
    assert len(_items(engine, event)) == 10
    page = client.get(f"/events/{event}")
    assert "Checklist</a>: 0 of 10 done" in page.text


def test_the_lead_sees_every_item_and_can_assign_one(client, people, engine) -> None:
    event = _create(client, people)
    _sign_in_volunteer(client, people)
    client.cookies.clear()
    client.cookies.update(cookie(people["lead"]))
    page = client.get(f"/events/{event}/checklist")
    assert page.status_code == 200 and "Mentor confirmed and briefed" in page.text
    item = next(i for i in _items(engine, event) if i.label == "Venue booked and set up")
    done = client.post(
        f"/events/{event}/checklist/{item.id}/assign",
        data={"owner": _volunteer_id(engine, people), "due": "2099-01-12"},
    )
    assert done.status_code == 303
    row = next(i for i in _items(engine, event) if i.id == item.id)
    assert str(row.owner_id) == _volunteer_id(engine, people)
    assert row.due_at.date().isoformat() == "2099-01-12" and row.offset_days is None


def test_an_owner_outside_the_team_is_refused(client, people, engine) -> None:
    event = _create(client, people)
    item = _items(engine, event)[0]
    bad = client.post(
        f"/events/{event}/checklist/{item.id}/assign", data={"owner": str(uuid.uuid4()), "due": ""}
    )
    assert bad.status_code == 422


def test_a_volunteer_sees_only_their_items_and_can_tick_and_annotate(
    client, people, engine
) -> None:
    event = _create(client, people)
    _sign_in_volunteer(client, people)
    assert "Nothing is assigned to you." in client.get("/me").text
    client.cookies.clear()
    client.cookies.update(cookie(people["lead"]))
    items = _items(engine, event)
    for item in items[:2]:
        client.post(
            f"/events/{event}/checklist/{item.id}/assign",
            data={"owner": _volunteer_id(engine, people), "due": ""},
        )
    _sign_in_volunteer(client, people)
    page = client.get("/me")
    assert items[0].label in page.text and items[2].label not in page.text
    assert "Git study jam" in page.text and "1500" not in page.text and "Arjun" not in page.text

    mine = items[0].id
    assert client.post(f"/checklist/{mine}/done", data={"done": "1"}).status_code == 303
    client.post(f"/checklist/{mine}/note", data={"note": "keys with the warden"})
    row = next(i for i in _items(engine, event) if i.id == mine)
    assert row.done is True and row.note == "keys with the warden"
    assert "done" in client.get("/me").text


def test_a_volunteer_cannot_touch_an_item_that_is_not_theirs(client, people, engine) -> None:
    event = _create(client, people)
    other = _items(engine, event)[5].id
    _sign_in_volunteer(client, people)
    assert client.post(f"/checklist/{other}/done", data={"done": "1"}).status_code == 404
    assert client.post(f"/checklist/{other}/note", data={"note": "x"}).status_code == 404
    assert next(i for i in _items(engine, event) if i.id == other).done is False


def test_a_volunteer_cannot_open_the_leads_checklist_or_assign(client, people, engine) -> None:
    event = _create(client, people)
    item = _items(engine, event)[0].id
    _sign_in_volunteer(client, people)
    assert client.get(f"/events/{event}/checklist").status_code == 403
    assert client.post(f"/events/{event}/checklist/{item}/assign", data={}).status_code == 403


def test_moving_the_event_moves_the_due_dates_but_not_hand_set_ones(client, people, engine) -> None:
    event = _create(client, people)
    items = _items(engine, event)
    manual, followed = items[0], items[1]
    client.post(
        f"/events/{event}/checklist/{manual.id}/assign", data={"owner": "", "due": "2099-01-05"}
    )
    before = {i.id: i.due_at for i in _items(engine, event)}
    client.post(
        f"/events/{event}/edit",
        data={**FORM, "date": "2099-02-15", "expected_version": "1"},
    )
    after = {i.id: i.due_at for i in _items(engine, event)}
    assert after[manual.id] == before[manual.id]
    assert after[followed.id] > before[followed.id]


def test_a_redirect_target_off_the_site_is_ignored(client, people, engine) -> None:
    event = _create(client, people)
    _sign_in_volunteer(client, people)
    client.cookies.clear()
    client.cookies.update(cookie(people["lead"]))
    item = _items(engine, event)[0].id
    done = client.post(
        f"/checklist/{item}/done", data={"done": "1", "next": "https://evil.test.invalid/"}
    )
    assert done.headers["location"] == "/me"
    done = client.post(f"/checklist/{item}/done", data={"done": "0", "next": "//evil.test.invalid"})
    assert done.headers["location"] == "/me"
