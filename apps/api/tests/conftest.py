"""Test fixtures.

Per-test factory helpers rather than a shared seed file: shared fixtures couple
tests to each other and drift out of sync with the schema
(docs/testing-strategy.md). Each test states its own preconditions and its
transaction rolls back afterwards.
"""

import os
import subprocess
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from common.constants import Role

API_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = API_DIR.parents[1]

# The chapter seeded by migration 0001.
CHAPTER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

# Reserved domain that cannot resolve, so a fixture leaking into a real send
# fails loudly rather than reaching a person (docs/testing-strategy.md).
TEST_EMAIL_DOMAIN = "test.invalid"


def _database_url() -> str:
    return os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://postgres:postgres@localhost:54329/tinkerops_test",
    )


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    """Migrated database, as the owner. Tests that check RLS must not use this."""
    url = _database_url()
    created = sa.create_engine(url, poolclass=sa.pool.NullPool, future=True)
    try:
        with created.connect() as connection:
            connection.execute(sa.text("SELECT 1"))
    except Exception as exc:
        # Locally, skip: not everyone has Docker running. In CI, fail loudly.
        # A skipped RLS suite reports green while proving nothing, which is the
        # exact failure mode this suite exists to catch.
        message = f"no test database at {url}: {exc}"
        if os.environ.get("REQUIRE_TEST_DB"):
            pytest.fail(message)
        pytest.skip(message)

    _migrate(url)
    yield created
    created.dispose()


def _migrate(url: str) -> None:
    """Run Alembic to head. Alembic needs the sync driver name, not psycopg's."""
    env = {**os.environ, "DATABASE_URL": url.replace("+psycopg", "")}
    result = subprocess.run(
        ["alembic", "upgrade", "head"],
        cwd=API_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(f"alembic upgrade failed:\n{result.stdout}\n{result.stderr}")


@pytest.fixture
def db(engine: Engine) -> Iterator[Connection]:
    """A connection whose transaction is rolled back after each test."""
    connection = engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()


@contextmanager
def acting_as(connection: Connection, user_id: uuid.UUID) -> Iterator[Connection]:
    """Run statements as `authenticated` with this user's JWT subject claim.

    Mirrors how Supabase runs application queries. The role is NOBYPASSRLS and
    the tables are FORCE ROW LEVEL SECURITY, so policies genuinely apply here -
    which they would not if the test stayed connected as the owner.
    """
    connection.execute(sa.text("SAVEPOINT acting_as"))
    connection.execute(sa.text("SET LOCAL ROLE authenticated"))
    connection.execute(
        sa.text("SELECT set_config('request.jwt.claim.sub', :sub, true)"),
        {"sub": str(user_id)},
    )
    try:
        yield connection
    finally:
        connection.execute(sa.text("ROLLBACK TO SAVEPOINT acting_as"))
        connection.execute(sa.text("RESET ROLE"))


def make_profile(
    connection: Connection,
    role: Role,
    *,
    chapter_id: uuid.UUID = CHAPTER_ID,
    name: str | None = None,
) -> uuid.UUID:
    """Insert one profile as the owner and return its user id."""
    user_id = uuid.uuid4()
    connection.execute(
        sa.text("""
            INSERT INTO profiles (user_id, chapter_id, display_name, email, role)
            VALUES (:user_id, :chapter_id, :display_name, :email, :role)
            """),
        {
            "user_id": user_id,
            "chapter_id": chapter_id,
            "display_name": name or f"Test {role.value}",
            "email": f"{role.value}-{user_id.hex[:8]}@{TEST_EMAIL_DOMAIN}",
            "role": role.value,
        },
    )
    return user_id


def make_chapter(connection: Connection, name: str = "Second Chapter") -> uuid.UUID:
    """A second chapter, for proving cross-chapter isolation."""
    chapter_id = uuid.uuid4()
    connection.execute(
        sa.text("""
            INSERT INTO chapters (id, name, timezone, currency)
            VALUES (:id, :name, 'Asia/Kolkata', 'INR')
            """),
        {"id": chapter_id, "name": name},
    )
    return chapter_id
