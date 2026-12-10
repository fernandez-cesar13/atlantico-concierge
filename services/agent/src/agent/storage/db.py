"""SQLite store of the agent (``agent.db``): conversations, model history, turns and traces.

- ``conversations``: the system prompt rendered once, with its prompt version (Q-021).
- ``messages``: the history sent to the model, append-only, exactly as exchanged (Q-012).
- ``turns``: what the guest wrote and what the API answered.
- ``traces``: one JSON trace per turn (spec 5.8).

Standard library ``sqlite3`` only, as the bookings API (docs/decisions.md D-007). One
connection per operation, so the store is safe to share between FastAPI threads.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.providers.base import LLMMessage

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    system_prompt TEXT NOT NULL,
    language TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    content_json TEXT NOT NULL,
    PRIMARY KEY (conversation_id, seq)
);
CREATE TABLE IF NOT EXISTS turns (
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    turn INTEGER NOT NULL,
    trace_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    language TEXT NOT NULL,
    user_message TEXT NOT NULL,
    reply TEXT NOT NULL,
    PRIMARY KEY (conversation_id, turn)
);
CREATE TABLE IF NOT EXISTS traces (
    trace_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    turn INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS traces_by_conversation ON traces (conversation_id, turn);
"""


@dataclass(frozen=True)
class Conversation:
    id: str
    created_at: str
    prompt_version: str
    system_prompt: str
    language: str


@dataclass(frozen=True)
class Turn:
    conversation_id: str
    turn: int
    trace_id: str
    created_at: str
    language: str
    user_message: str
    reply: str


class ConversationStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:  # one transaction: commit on success, roll back on error
                yield connection

    # --- Conversations -------------------------------------------------------------------

    def create_conversation(self, conversation: Conversation) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO conversations VALUES (?, ?, ?, ?, ?)",
                (
                    conversation.id,
                    conversation.created_at,
                    conversation.prompt_version,
                    conversation.system_prompt,
                    conversation.language,
                ),
            )

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
        return Conversation(**dict(row)) if row else None

    # --- History and turns -----------------------------------------------------------------

    def messages(self, conversation_id: str) -> list[LLMMessage]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT content_json FROM messages WHERE conversation_id = ? ORDER BY seq",
                (conversation_id,),
            ).fetchall()
        return [LLMMessage.model_validate_json(row["content_json"]) for row in rows]

    def turns(self, conversation_id: str) -> list[Turn]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM turns WHERE conversation_id = ? ORDER BY turn", (conversation_id,)
            ).fetchall()
        return [Turn(**dict(row)) for row in rows]

    def save_turn(
        self, turn: Turn, new_messages: list[LLMMessage], trace: dict[str, Any], prompt_version: str
    ) -> None:
        """Store the turn, the messages it appends to the history and its trace, atomically."""
        with self._connect() as connection:
            (next_seq,) = connection.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE conversation_id = ?",
                (turn.conversation_id,),
            ).fetchone()
            connection.executemany(
                "INSERT INTO messages VALUES (?, ?, ?, ?)",
                [
                    (
                        turn.conversation_id,
                        next_seq + offset,
                        message.role,
                        message.model_dump_json(),
                    )
                    for offset, message in enumerate(new_messages)
                ],
            )
            connection.execute(
                "INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    turn.conversation_id,
                    turn.turn,
                    turn.trace_id,
                    turn.created_at,
                    turn.language,
                    turn.user_message,
                    turn.reply,
                ),
            )
            connection.execute(
                "INSERT INTO traces VALUES (?, ?, ?, ?, ?, ?)",
                (
                    turn.trace_id,
                    turn.conversation_id,
                    turn.turn,
                    turn.created_at,
                    prompt_version,
                    json.dumps(trace, ensure_ascii=False),
                ),
            )

    # --- Traces --------------------------------------------------------------------------

    def traces(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM traces WHERE conversation_id = ? ORDER BY turn",
                (conversation_id,),
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]
