"""The tick endpoint runs privileged work, so its auth is tested without a database."""

import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_tick_is_unavailable_when_no_secret_is_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TICK_SECRET", raising=False)
    assert client.post("/internal/tick", headers={"X-Tick-Secret": "x"}).status_code == 503


def test_tick_rejects_a_missing_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TICK_SECRET", "right")
    assert client.post("/internal/tick").status_code == 401


def test_tick_rejects_a_wrong_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TICK_SECRET", "right")
    assert client.post("/internal/tick", headers={"X-Tick-Secret": "wrong"}).status_code == 401


def test_a_correct_secret_without_a_database_is_a_503_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TICK_SECRET", "right")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    response = client.post("/internal/tick", headers={"X-Tick-Secret": "right"})
    assert response.status_code == 503
