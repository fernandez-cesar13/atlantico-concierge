"""T5.3: ``make seed-demo-conversations`` fills the day before with data for every section."""

import importlib.util
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType

import pytest

from agent.reports.daily import compute_daily_stats

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 13)


def _load_script() -> ModuleType:
    path = ROOT / "scripts" / "seed_demo_conversations.py"
    spec = importlib.util.spec_from_file_location("seed_demo_conversations", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


seed_script = _load_script()


def test_seed_fills_every_section_of_the_summary(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    assert seed_script.main(["--db", str(db), "--date", DAY.isoformat()]) == 0

    stats = compute_daily_stats(db, DAY)
    assert stats.conversations == len(seed_script.DEMO)
    assert stats.turns > stats.conversations
    assert set(stats.languages) == {"es", "en", "gl"}
    assert stats.top_topics[0].topic == "parking"
    assert stats.handoffs.total == 2
    assert stats.handoffs.unresolved == 1
    assert "¿Hay cajero automático en el hotel?" in stats.unanswered_questions
    assert stats.bookings_requested == 1
    assert stats.ai_cost_usd > 0
    assert stats.avg_latency_ms > 0


def test_seed_is_idempotent_and_keeps_other_data(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    seed_script.main(["--db", str(db), "--date", DAY.isoformat()])
    seed_script.main(["--db", str(db), "--date", (DAY - timedelta(days=1)).isoformat()])
    seed_script.main(["--db", str(db), "--date", DAY.isoformat()])

    assert compute_daily_stats(db, DAY).conversations == len(seed_script.DEMO)
    assert compute_daily_stats(db, DAY - timedelta(days=1)).conversations == len(seed_script.DEMO)


def test_seeded_handoffs_are_never_sent_to_n8n(tmp_path: Path) -> None:
    db = tmp_path / "agent.db"
    seed_script.main(["--db", str(db), "--date", DAY.isoformat()])
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM outbox").fetchone() == (0,)
        statuses = connection.execute("SELECT DISTINCT n8n_status FROM handoffs").fetchall()
    assert statuses == [("sent",)]


def test_default_day_is_yesterday(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    seed_script.main([])
    yesterday = date.today() - timedelta(days=1)
    assert compute_daily_stats(tmp_path / "agent.db", yesterday).conversations > 0
