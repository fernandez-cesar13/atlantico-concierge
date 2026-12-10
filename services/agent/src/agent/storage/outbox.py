"""Handoff cases and the outbox of webhook deliveries, in ``agent.db`` (docs/spec.md 7.3).

- ``handoffs``: one row per case, ``HO-000001``... At most one per conversation and category
  (deduplication, spec 8.4). ``n8n_status`` is ``pending``, ``sent`` or ``failed``.
  ``resolved_at`` is set when reception closes the case; the daily summary counts the
  others as unresolved. It is the only place, with the webhook body, that keeps guest
  contact details in clear (spec 8.5).
- ``outbox``: the event of each case, stored in the same transaction as the case, until the
  webhook accepts it. A failed delivery waits for ``next_attempt_at``; the outbox worker
  retries it every minute.
"""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

N8nStatus = Literal["pending", "sent", "failed"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS handoffs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id TEXT UNIQUE,
    conversation_id TEXT NOT NULL,
    category TEXT NOT NULL,
    urgency TEXT NOT NULL,
    language TEXT NOT NULL,
    reason TEXT NOT NULL,
    summary TEXT NOT NULL,
    guest_contact_json TEXT NOT NULL,
    booking_id TEXT,
    created_at TEXT NOT NULL,
    n8n_status TEXT NOT NULL,
    resolved_at TEXT,
    UNIQUE (conversation_id, category)
);
CREATE TABLE IF NOT EXISTS outbox (
    ticket_id TEXT PRIMARY KEY REFERENCES handoffs(ticket_id),
    payload_json TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    next_attempt_at TEXT NOT NULL,
    delivered_at TEXT
);
"""


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class HandoffRow:
    ticket_id: str
    conversation_id: str
    category: str
    urgency: str
    n8n_status: N8nStatus
    created_at: str


@dataclass(frozen=True)
class OutboxItem:
    ticket_id: str
    payload: dict[str, Any]
    attempts: int
    last_error: str | None
    next_attempt_at: str
    delivered_at: str | None


@dataclass(frozen=True)
class NewHandoff:
    conversation_id: str
    category: str
    urgency: str
    language: str
    reason: str
    summary: str
    guest_contact: dict[str, str | None]
    booking_id: str | None
    created_at: datetime


class DuplicateHandoffError(Exception):
    """The conversation already has a handoff of this category."""


class HandoffStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(handoffs)")}
            if "resolved_at" not in columns:  # databases created before milestone 5
                connection.execute("ALTER TABLE handoffs ADD COLUMN resolved_at TEXT")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection

    def create(
        self, handoff: NewHandoff, event: Callable[[str], dict[str, Any]]
    ) -> tuple[str, dict[str, Any]]:
        """Store the case and its outbox event atomically; ``event`` gets the new ticket id."""
        with self._connect() as connection:
            try:
                cursor = connection.execute(
                    "INSERT INTO handoffs (conversation_id, category, urgency, language, reason, "
                    "summary, guest_contact_json, booking_id, created_at, n8n_status) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')",
                    (
                        handoff.conversation_id,
                        handoff.category,
                        handoff.urgency,
                        handoff.language,
                        handoff.reason,
                        handoff.summary,
                        json.dumps(handoff.guest_contact, ensure_ascii=False),
                        handoff.booking_id,
                        _iso(handoff.created_at),
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise DuplicateHandoffError(handoff.conversation_id, handoff.category) from error
            ticket_id = f"HO-{cursor.lastrowid:06d}"
            connection.execute(
                "UPDATE handoffs SET ticket_id = ? WHERE seq = ?", (ticket_id, cursor.lastrowid)
            )
            payload = event(ticket_id)
            connection.execute(
                "INSERT INTO outbox (ticket_id, payload_json, next_attempt_at) VALUES (?, ?, ?)",
                (ticket_id, json.dumps(payload, ensure_ascii=False), _iso(handoff.created_at)),
            )
        return ticket_id, payload

    def find(self, conversation_id: str, category: str) -> HandoffRow | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT ticket_id, conversation_id, category, urgency, n8n_status, created_at "
                "FROM handoffs WHERE conversation_id = ? AND category = ?",
                (conversation_id, category),
            ).fetchone()
        return HandoffRow(**dict(row)) if row else None

    def get(self, ticket_id: str) -> HandoffRow | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT ticket_id, conversation_id, category, urgency, n8n_status, created_at "
                "FROM handoffs WHERE ticket_id = ?",
                (ticket_id,),
            ).fetchone()
        return HandoffRow(**dict(row)) if row else None

    def guest_contact(self, ticket_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT guest_contact_json FROM handoffs WHERE ticket_id = ?", (ticket_id,)
            ).fetchone()
        contact: dict[str, Any] = json.loads(row["guest_contact_json"]) if row else {}
        return contact

    def resolve(self, ticket_id: str, now: datetime) -> bool:
        """Close the case; ``False`` when it does not exist or was already closed."""
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE handoffs SET resolved_at = ? WHERE ticket_id = ? AND resolved_at IS NULL",
                (_iso(now), ticket_id),
            )
        return cursor.rowcount == 1

    # --- Outbox ----------------------------------------------------------------------------

    def outbox_item(self, ticket_id: str) -> OutboxItem | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM outbox WHERE ticket_id = ?", (ticket_id,)
            ).fetchone()
        return self._item(row) if row else None

    def due(self, now: datetime, limit: int = 20) -> list[OutboxItem]:
        """Undelivered events whose next attempt time has come, oldest first."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM outbox WHERE delivered_at IS NULL AND next_attempt_at <= ? "
                "ORDER BY next_attempt_at LIMIT ?",
                (_iso(now), limit),
            ).fetchall()
        return [self._item(row) for row in rows]

    def mark_sent(self, ticket_id: str, attempts: int, now: datetime) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE outbox SET attempts = attempts + ?, delivered_at = ?, last_error = NULL "
                "WHERE ticket_id = ?",
                (attempts, _iso(now), ticket_id),
            )
            connection.execute(
                "UPDATE handoffs SET n8n_status = 'sent' WHERE ticket_id = ?", (ticket_id,)
            )

    def mark_failed(
        self, ticket_id: str, attempts: int, error: str, next_attempt_at: datetime
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE outbox SET attempts = attempts + ?, last_error = ?, next_attempt_at = ? "
                "WHERE ticket_id = ?",
                (attempts, error[:500], _iso(next_attempt_at), ticket_id),
            )
            connection.execute(
                "UPDATE handoffs SET n8n_status = 'failed' WHERE ticket_id = ?", (ticket_id,)
            )

    @staticmethod
    def _item(row: sqlite3.Row) -> OutboxItem:
        return OutboxItem(
            ticket_id=row["ticket_id"],
            payload=json.loads(row["payload_json"]),
            attempts=row["attempts"],
            last_error=row["last_error"],
            next_attempt_at=row["next_attempt_at"],
            delivered_at=row["delivered_at"],
        )
