"""SQLite storage for the bookings service (standard library sqlite3, no ORM)."""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE room_types (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    inventory INTEGER NOT NULL CHECK (inventory >= 0)
);

CREATE TABLE bookings (
    booking_id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('requested', 'confirmed', 'cancelled')),
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT,
    language TEXT NOT NULL,
    check_in TEXT NOT NULL,
    check_out TEXT NOT NULL,
    adults INTEGER NOT NULL,
    children INTEGER NOT NULL,
    room_type TEXT NOT NULL REFERENCES room_types (code),
    rate_plan TEXT NOT NULL CHECK (rate_plan IN ('room_only', 'bed_and_breakfast')),
    notes TEXT,
    total_price TEXT NOT NULL,
    created_at TEXT NOT NULL,
    late_checkout_status TEXT CHECK (late_checkout_status IN ('approved', 'denied')),
    late_checkout_requested_time TEXT,
    late_checkout_approved_time TEXT,
    late_checkout_fee TEXT,
    late_checkout_reason TEXT,
    CHECK (check_out > check_in)
);

CREATE INDEX bookings_by_room_and_dates ON bookings (room_type, check_in, check_out);

CREATE TABLE idempotency_keys (
    key TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL REFERENCES bookings (booking_id),
    response_json TEXT NOT NULL
);
"""

TABLES = ("idempotency_keys", "bookings", "room_types")


def connect(path: Path) -> sqlite3.Connection:
    """Open a connection with named-column rows and foreign keys enforced."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def recreate_schema(conn: sqlite3.Connection) -> None:
    """Drop every table and create the schema again (used by the seed and the reset)."""
    for table in TABLES:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.executescript(SCHEMA)


def is_initialised(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'bookings'"
    ).fetchone()
    return bool(row[0])
