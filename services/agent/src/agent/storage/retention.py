"""Retention of conversation data (docs/spec.md 8.5 and docs/privacy.md).

``make purge`` (``python -m agent.storage.retention``) deletes, from ``agent.db``:

- conversations whose last activity is older than ``RETENTION_DAYS`` (30 by default), with
  their model history, turns and traces, and their exported ``traces/<id>.jsonl`` files;
- handoffs created before that date, with their outbox entry: the only place with guest
  contact data in clear.
"""

import argparse
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from agent.settings import Settings
from agent.storage.db import ConversationStore
from agent.storage.outbox import HandoffStore

_STAMP_CHARS = 19
"""``YYYY-MM-DDTHH:MM:SS``: conversations end in ``+00:00`` and handoffs in ``Z``."""


@dataclass(frozen=True)
class PurgeReport:
    cutoff: str
    conversations: int
    handoffs: int
    trace_files: int


def purge(
    db_path: Path,
    *,
    retention_days: int,
    now: datetime | None = None,
    traces_dir: Path | None = None,
    dry_run: bool = False,
) -> PurgeReport:
    if retention_days < 1:
        raise ValueError("retention_days must be at least 1")
    cutoff = ((now or datetime.now(UTC)) - timedelta(days=retention_days)).astimezone(UTC)
    stamp = cutoff.replace(tzinfo=None).isoformat(timespec="seconds")
    ConversationStore(db_path)  # make sure both schemas exist
    HandoffStore(db_path)
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        old = [
            row[0]
            for row in connection.execute(
                """
                SELECT c.id FROM conversations c
                LEFT JOIN turns t ON t.conversation_id = c.id
                GROUP BY c.id
                HAVING substr(COALESCE(MAX(t.created_at), c.created_at), 1, ?) < ?
                """,
                (_STAMP_CHARS, stamp),
            )
        ]
        handoffs = [
            row[0]
            for row in connection.execute(
                "SELECT ticket_id FROM handoffs WHERE substr(created_at, 1, ?) < ?",
                (_STAMP_CHARS, stamp),
            )
        ]
        files = [
            path
            for conversation_id in old
            if traces_dir and (path := traces_dir / f"{conversation_id}.jsonl").is_file()
        ]
        if not dry_run:
            for table, column in (
                ("traces", "conversation_id"),
                ("turns", "conversation_id"),
                ("messages", "conversation_id"),
                ("conversations", "id"),
            ):
                connection.executemany(
                    f"DELETE FROM {table} WHERE {column} = ?",  # noqa: S608 - fixed names
                    [(conversation_id,) for conversation_id in old],
                )
            connection.executemany(
                "DELETE FROM outbox WHERE ticket_id = ?", [(ticket,) for ticket in handoffs]
            )
            connection.executemany(
                "DELETE FROM handoffs WHERE ticket_id = ?", [(ticket,) for ticket in handoffs]
            )
            for path in files:
                path.unlink()
    return PurgeReport(stamp, len(old), len(handoffs), len(files))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, help="retention in days (RETENTION_DAYS, 30)")
    parser.add_argument("--dry-run", action="store_true", help="count, do not delete")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    report = purge(
        settings.agent_db_path,
        retention_days=args.days or settings.retention_days,
        traces_dir=settings.traces_dir,
        dry_run=args.dry_run,
    )
    verb = "would purge" if args.dry_run else "purged"
    print(
        f"{verb}: {report.conversations} conversations, {report.handoffs} handoffs and "
        f"{report.trace_files} trace files older than {report.cutoff} UTC "
        f"({settings.agent_db_path})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
