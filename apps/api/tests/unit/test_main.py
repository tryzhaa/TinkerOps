"""The skeleton every later route, Sentry hook and Langfuse span sits on."""

from fastapi.testclient import TestClient
from main import app


def test_health_returns_ok() -> None:
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_reports_an_unreachable_database_as_503(monkeypatch) -> None:
    from routes import db

    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:x@127.0.0.1:1/none")
    db.engine.cache_clear()
    try:
        response = TestClient(app).get("/health")
    finally:
        db.engine.cache_clear()
    assert response.status_code == 503 and response.json()["database"] == "unreachable"
