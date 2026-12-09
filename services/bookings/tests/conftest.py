"""Shared fixtures for the bookings service tests."""

import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from bookings.db import connect
from bookings.facts import HotelFacts, load_facts
from bookings.seed import seed_database

FIXED_TODAY = date(2026, 12, 14)


@pytest.fixture(scope="session")
def facts() -> HotelFacts:
    return load_facts()


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "bookings.sqlite3"


@pytest.fixture
def seeded_conn(db_path: Path, facts: HotelFacts) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    seed_database(conn, facts)
    try:
        yield conn
    finally:
        conn.close()
