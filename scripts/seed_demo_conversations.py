"""Seed demo conversations of one day into agent.db for the manager's summary (spec 9.2).

    uv run python scripts/seed_demo_conversations.py                    # yesterday
    uv run python scripts/seed_demo_conversations.py --date 2026-12-13  # a given day

Writes conversations, turns, traces and handoffs straight into the database, without calling
the LLM, so it costs nothing. The handoffs are stored as already delivered and get no outbox
event: the agent never sends them to n8n. Running it again for the same day replaces that
day's demo data. The database is ``--db``, else ``AGENT_DB_PATH``, else ``agent.db``.
"""

import argparse
import os
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from agent.storage.db import Conversation, ConversationStore, Turn
from agent.storage.outbox import HandoffStore

REPLY = "Respuesta de demostración."
"""Replies are not part of the summary; a neutral text avoids inventing hotel facts."""

BOOKING_TOOL = {"name": "create_booking_request", "input": {}, "is_error": False}


@dataclass(frozen=True)
class DemoTurn:
    message: str
    context: str = "OK"
    tools: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class DemoHandoff:
    category: str
    urgency: str
    reason: str
    summary: str
    resolved: bool = False


@dataclass(frozen=True)
class DemoConversation:
    language: str
    turns: list[DemoTurn]
    handoff: DemoHandoff | None = None


DEMO: list[DemoConversation] = [
    DemoConversation(
        "es",
        [DemoTurn("¿Tenéis aparcamiento en el hotel?"), DemoTurn("¿Hace falta reservar plaza?")],
    ),
    DemoConversation("en", [DemoTurn("Is there parking near the hotel? We arrive by car.")]),
    DemoConversation("gl", [DemoTurn("Hai aparcadoiro no hotel?")]),
    DemoConversation(
        "es",
        [
            DemoTurn("¿Puedo pedir late check-out el domingo?"),
            DemoTurn("Vale, ¿hasta qué hora sería la salida tardía?"),
        ],
    ),
    DemoConversation("gl", [DemoTurn("Podo facer late check-out mañá?")]),
    DemoConversation("en", [DemoTurn("What time is breakfast served?")]),
    DemoConversation("es", [DemoTurn("¿Admitís perros pequeños?")]),
    DemoConversation(
        "es",
        [
            DemoTurn("Quiero reservar una doble del 20 al 22 de diciembre."),
            DemoTurn("Sí, confirmo la reserva.", tools=[BOOKING_TOOL]),
        ],
    ),
    DemoConversation(
        "es",
        [DemoTurn("Llevo dos noches sin dormir por el ruido de la habitación de al lado.")],
        DemoHandoff(
            "complaint",
            "high",
            "Queja por ruido durante la noche",
            "El huésped refiere ruido en la habitación contigua dos noches seguidas.",
        ),
    ),
    DemoConversation(
        "es",
        [DemoTurn("¿Hay cajero automático en el hotel?", context="INSUFFICIENT")],
        DemoHandoff(
            "unanswered_question",
            "low",
            "Pregunta sin respuesta en la documentación",
            "El huésped pregunta si hay cajero automático en el hotel.",
            resolved=True,
        ),
    ),
    DemoConversation("en", [DemoTurn("Do you rent bikes?", context="INSUFFICIENT")]),
]


def conversation_id(day: date, index: int) -> str:
    return f"c_demo{day:%Y%m%d}{index:02d}"


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def clear_day(db_path: Path, day: date) -> None:
    """Remove the demo data of ``day`` so a new run replaces it."""
    pattern = f"c_demo{day:%Y%m%d}%"
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            "DELETE FROM outbox WHERE ticket_id IN "
            "(SELECT ticket_id FROM handoffs WHERE conversation_id LIKE ?)",
            (pattern,),
        )
        for table in ("handoffs", "traces", "turns", "messages"):
            connection.execute(f"DELETE FROM {table} WHERE conversation_id LIKE ?", (pattern,))  # noqa: S608
        connection.execute("DELETE FROM conversations WHERE id LIKE ?", (pattern,))


def _insert_handoff(
    db_path: Path, conversation: str, handoff: DemoHandoff, language: str, at: datetime
) -> None:
    with closing(sqlite3.connect(db_path)) as connection, connection:
        cursor = connection.execute(
            "INSERT INTO handoffs (conversation_id, category, urgency, language, reason, "
            "summary, guest_contact_json, booking_id, created_at, n8n_status, resolved_at) "
            "VALUES (?, ?, ?, ?, ?, ?, '{}', NULL, ?, 'sent', ?)",
            (
                conversation,
                handoff.category,
                handoff.urgency,
                language,
                handoff.reason,
                handoff.summary,
                _iso(at),
                _iso(at + timedelta(hours=2)) if handoff.resolved else None,
            ),
        )
        connection.execute(
            "UPDATE handoffs SET ticket_id = ? WHERE seq = ?",
            (f"HO-{cursor.lastrowid:06d}", cursor.lastrowid),
        )


def seed(db_path: Path, day: date) -> int:
    """Write the demo conversations of ``day``; returns how many there are."""
    store = ConversationStore(db_path)
    HandoffStore(db_path)  # creates the handoffs and outbox tables
    clear_day(db_path, day)
    start = datetime(day.year, day.month, day.day, 8, 0, tzinfo=UTC)
    for index, demo in enumerate(DEMO, start=1):
        conversation = conversation_id(day, index)
        opened = start + timedelta(minutes=50 * index)
        store.create_conversation(
            Conversation(conversation, _iso(opened), "v1", "demo", demo.language)
        )
        for number, turn in enumerate(demo.turns, start=1):
            at = opened + timedelta(minutes=2 * number)
            trace_id = f"t_demo{day:%Y%m%d}{index:02d}_{number}"
            latency = 1500 + 150 * ((index + number) % 7)
            trace = {
                "trace_id": trace_id,
                "conversation_id": conversation,
                "turn": number,
                "created_at": _iso(at),
                "prompt_version": "v1",
                "message": turn.message,
                "retrieval": {"context_status": turn.context},
                "flags": ["demo_seed"],
                "reply": REPLY,
                "tools": turn.tools,
                "tokens_in": 2400,
                "tokens_out": 120,
                "cost_usd": 0.0018,
                "latency_ms": latency,
            }
            store.save_turn(
                Turn(conversation, number, trace_id, _iso(at), demo.language, turn.message, REPLY),
                [],
                trace,
                "v1",
            )
        if demo.handoff is not None:
            _insert_handoff(
                db_path, conversation, demo.handoff, demo.language, opened + timedelta(minutes=3)
            )
    return len(DEMO)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed demo conversations for the summary.")
    parser.add_argument("--date", type=date.fromisoformat, help="day to seed (default: yesterday)")
    parser.add_argument("--db", type=Path, help="agent database (default: AGENT_DB_PATH)")
    args = parser.parse_args(argv)
    day: date = args.date or date.today() - timedelta(days=1)
    db_path: Path = args.db or Path(os.environ.get("AGENT_DB_PATH") or "agent.db")
    count = seed(db_path, day)
    print(f"Seeded {count} demo conversations for {day.isoformat()} in {db_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
