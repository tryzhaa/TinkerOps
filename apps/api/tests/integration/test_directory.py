"""Mentor and venue matching: exact apart from case, never a silent near-match."""

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection

from tests.conftest import CHAPTER_ID, make_chapter
from workflow.directory import DbDirectory

pytestmark = pytest.mark.integration


def add(db: Connection, table: str, name: str, aliases: str = "{}", chapter=CHAPTER_ID) -> None:
    db.execute(
        sa.text(f"INSERT INTO {table} (chapter_id, name, aliases) VALUES (:c, :n, :a)"),
        {"c": chapter, "n": name, "a": aliases},
    )


def test_a_name_or_alias_matches_regardless_of_case_and_spacing(db: Connection) -> None:
    add(db, "mentors", "Arjun Nair", "{AJ,Arjun}")
    directory = DbDirectory(db, CHAPTER_ID)
    assert directory.find_mentor("  arjun nair ") == "Arjun Nair"
    assert directory.find_mentor("aj") == "Arjun Nair"


def test_a_near_miss_is_not_a_match(db: Connection) -> None:
    add(db, "mentors", "Arjun Nair")
    assert DbDirectory(db, CHAPTER_ID).find_mentor("Arjun") is None
    assert DbDirectory(db, CHAPTER_ID).find_mentor("Zxqv") is None


def test_venues_and_mentors_are_separate_lists(db: Connection) -> None:
    add(db, "venues", "Lab 2", "{L2}")
    directory = DbDirectory(db, CHAPTER_ID)
    assert directory.find_venue("l2") == "Lab 2" and directory.find_mentor("Lab 2") is None


def test_another_chapters_directory_is_invisible(db: Connection) -> None:
    other = make_chapter(db)
    add(db, "mentors", "Meera", chapter=other)
    assert DbDirectory(db, CHAPTER_ID).find_mentor("Meera") is None


def test_a_deleted_entry_no_longer_matches(db: Connection) -> None:
    add(db, "venues", "Old Hall")
    db.execute(sa.text("UPDATE venues SET deleted_at = now() WHERE name = 'Old Hall'"))
    assert DbDirectory(db, CHAPTER_ID).find_venue("Old Hall") is None
