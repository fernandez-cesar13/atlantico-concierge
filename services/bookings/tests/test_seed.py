"""Acceptance tests for T1.1: deterministic SQLite seed (docs/spec.md 6.4)."""

import os
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from bookings.db import connect
from bookings.facts import HotelFacts
from bookings.models import RatePlan, RoomType
from bookings.pricing import quote_stay
from bookings.seed import seed_database

SOLD_OUT_FIRST_NIGHT = date(2026, 12, 28)
SOLD_OUT_LAST_NIGHT = date(2027, 1, 3)


def _run_seed_module(db_path: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "BOOKINGS_DB_PATH": str(db_path)}
    return subprocess.run(
        [sys.executable, "-m", "bookings.seed"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def _dump(conn: sqlite3.Connection) -> dict[str, list[tuple[object, ...]]]:
    tables = [
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
    ]
    return {
        table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY 1")]
        for table in tables
    }


def test_seed_module_creates_inventory_and_40_bookings(db_path: Path, facts: HotelFacts) -> None:
    _run_seed_module(db_path)

    conn = connect(db_path)
    try:
        inventory = {
            row["code"]: row["inventory"] for row in conn.execute("SELECT * FROM room_types")
        }
        booking_ids = [
            row[0] for row in conn.execute("SELECT booking_id FROM bookings ORDER BY booking_id")
        ]
    finally:
        conn.close()

    assert inventory == {code: room.inventory for code, room in facts.rooms.types.items()}
    assert sum(inventory.values()) == facts.rooms.total == 86
    assert booking_ids == [f"HAV-2026-{n:04d}" for n in range(1, 41)]


def test_seed_module_twice_gives_the_same_state(tmp_path: Path) -> None:
    first, second = tmp_path / "first.sqlite3", tmp_path / "second.sqlite3"
    _run_seed_module(first)
    _run_seed_module(second)
    _run_seed_module(second)

    conn_first, conn_second = connect(first), connect(second)
    try:
        assert _dump(conn_first) == _dump(conn_second)
    finally:
        conn_first.close()
        conn_second.close()


def test_seed_restores_state_after_changes(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    before = _dump(seeded_conn)
    seeded_conn.execute("DELETE FROM bookings WHERE booking_id = 'HAV-2026-0001'")
    seeded_conn.commit()

    seed_database(seeded_conn, facts)

    assert _dump(seeded_conn) == before


def test_demo_booking_carballo(seeded_conn: sqlite3.Connection) -> None:
    row = seeded_conn.execute(
        "SELECT * FROM bookings WHERE booking_id = 'HAV-2026-0007'"
    ).fetchone()

    assert row["first_name"] == "Xoel"
    assert row["last_name"] == "Carballo"
    assert row["status"] == "confirmed"
    assert row["room_type"] == "SUP"
    assert row["rate_plan"] == "bed_and_breakfast"
    assert (row["check_in"], row["check_out"]) == ("2026-12-15", "2026-12-18")
    assert (row["adults"], row["children"]) == (2, 0)
    # docs/open_questions.md Q-002: (125 x 0.90 + 28) x 3.
    assert Decimal(row["total_price"]) == Decimal("421.50")


def test_seed_totals_come_from_pricing(seeded_conn: sqlite3.Connection, facts: HotelFacts) -> None:
    for row in seeded_conn.execute("SELECT * FROM bookings"):
        stay = quote_stay(
            facts,
            RoomType(row["room_type"]),
            RatePlan(row["rate_plan"]),
            date.fromisoformat(row["check_in"]),
            date.fromisoformat(row["check_out"]),
            row["adults"],
            row["children"],
        )
        assert Decimal(row["total_price"]) == stay.total, row["booking_id"]


def test_seed_bookings_are_around_fixed_today_and_respect_rules(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    today = date(2026, 12, 14)
    statuses = set()
    for row in seeded_conn.execute("SELECT * FROM bookings"):
        check_in = date.fromisoformat(row["check_in"])
        check_out = date.fromisoformat(row["check_out"])
        room = facts.rooms.types[RoomType(row["room_type"])]
        statuses.add(row["status"])
        assert abs((check_in - today).days) <= 30
        assert 1 <= (check_out - check_in).days <= 14
        assert row["adults"] <= room.max_adults
        assert row["children"] <= room.max_children
        assert row["adults"] + row["children"] <= room.max_occupancy
        assert row["email"].endswith("@example.com")
    assert statuses == {"requested", "confirmed", "cancelled"}


def test_seed_has_a_week_with_sup_and_sui_sold_out(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    night = SOLD_OUT_FIRST_NIGHT
    while night <= SOLD_OUT_LAST_NIGHT:
        for room_type in (RoomType.SUP, RoomType.SUI):
            booked = seeded_conn.execute(
                "SELECT COUNT(*) FROM bookings WHERE room_type = ? AND status != 'cancelled' "
                "AND check_in <= ? AND check_out > ?",
                (room_type.value, night.isoformat(), night.isoformat()),
            ).fetchone()[0]
            assert booked == facts.rooms.types[room_type].inventory, (room_type, night)
        night += timedelta(days=1)
