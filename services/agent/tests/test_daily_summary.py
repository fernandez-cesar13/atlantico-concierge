"""T5.3: daily summary for the manager (docs/spec.md 9.2) and GET /internal/summary/daily.

Statistics come from agent.db; the narrative is one scripted LLM call, with the template
narrative when the call fails and a fixed text when the day had no conversations.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.core.prompts import PromptManager
from agent.main import create_app
from agent.providers.base import LLMError, LLMRequest
from agent.providers.fake import ScriptedProvider, scripted_text
from agent.reports.daily import DailySummaryService, compute_daily_stats
from agent.reports.topics import classify_topic
from agent.settings import DEFAULT_PROMPTS_DIR, Settings
from agent.storage.db import Conversation, ConversationStore, Turn
from agent.storage.outbox import HandoffStore, NewHandoff

DAY = date(2026, 12, 13)
OTHER_DAY = date(2026, 12, 12)
INTERNAL_KEY = "test-internal-key"


def _at(day: date, hour: int) -> str:
    return datetime(day.year, day.month, day.day, hour, 0, tzinfo=UTC).isoformat()


class Seeder:
    """Writes conversations, turns, traces and handoffs straight into a test agent.db."""

    def __init__(self, path: Path) -> None:
        self.conversations = ConversationStore(path)
        self.handoffs = HandoffStore(path)
        self.turn_numbers: dict[str, int] = {}

    def conversation(self, conversation_id: str, day: date, language: str) -> None:
        self.conversations.create_conversation(
            Conversation(conversation_id, _at(day, 9), "v1", "system", language)
        )

    def turn(
        self,
        conversation_id: str,
        day: date,
        message: str,
        *,
        language: str = "es",
        context: str = "OK",
        cost: float | None = 0.001,
        latency: int = 1000,
        tools: list[dict[str, Any]] | None = None,
        flags: list[str] | None = None,
    ) -> None:
        number = self.turn_numbers.get(conversation_id, 0) + 1
        self.turn_numbers[conversation_id] = number
        trace_id = f"t_{conversation_id}_{number}"
        created = _at(day, 10 + number)
        trace = {
            "trace_id": trace_id,
            "created_at": created,
            "retrieval": {"context_status": context},
            "flags": flags or [],
            "tools": tools or [],
            "cost_usd": cost,
            "latency_ms": latency,
        }
        self.conversations.save_turn(
            Turn(conversation_id, number, trace_id, created, language, message, "respuesta"),
            [],
            trace,
            "v1",
        )

    def handoff(self, conversation_id: str, category: str, day: date) -> str:
        ticket, _ = self.handoffs.create(
            NewHandoff(
                conversation_id=conversation_id,
                category=category,
                urgency="high",
                language="es",
                reason="motivo",
                summary="resumen",
                guest_contact={},
                booking_id=None,
                created_at=datetime(day.year, day.month, day.day, 12, tzinfo=UTC),
            ),
            lambda ticket_id: {"ticket_id": ticket_id},
        )
        return ticket


BOOKING_OK = {"name": "create_booking_request", "is_error": False}
BOOKING_FAILED = {"name": "create_booking_request", "is_error": True}


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """A day with three conversations, plus activity of the previous day that must not count."""
    path = tmp_path / "agent.db"
    seed = Seeder(path)
    seed.conversation("c_a", DAY, "es")
    seed.turn("c_a", DAY, "¿Tenéis aparcamiento? ¿Cuánto cuesta el parking?", latency=1000)
    seed.turn("c_a", DAY, "Quiero reservar, ¿hay disponibilidad?", tools=[BOOKING_OK])
    seed.conversation("c_b", DAY, "en")
    seed.turn("c_b", DAY, "Can I get a late check-out on Sunday?", language="en", latency=3000)
    seed.conversation("c_c", DAY, "gl")
    seed.turn(
        "c_c",
        DAY,
        "Hai caixeiro automático? Escribide a ana@example.com ou ao 612 345 678",
        language="gl",
        context="INSUFFICIENT",
        cost=None,
        latency=2000,
        tools=[BOOKING_FAILED],
    )
    seed.turn("c_c", DAY, "O ruído pola noite foi horrible, queixa formal", language="gl")
    seed.handoff("c_c", "complaint", DAY)
    resolved = seed.handoff("c_c", "unanswered_question", DAY)
    seed.handoffs.resolve(resolved, datetime(2026, 12, 13, 18, tzinfo=UTC))
    # Previous day: not part of DAY.
    seed.conversation("c_old", OTHER_DAY, "es")
    seed.turn("c_old", OTHER_DAY, "¿A qué hora es el desayuno?", context="INSUFFICIENT")
    seed.handoff("c_old", "complaint", OTHER_DAY)
    return path


# --- Topics ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("messages", "topic"),
    [
        (["¿Tenéis aparcamiento para el coche?"], "parking"),
        (["Where can I park? Is there a car park?"], "parking"),
        (["Podo deixar o coche no aparcadoiro?"], "parking"),
        (["¿Puedo hacer late check-out?"], "late_checkout"),
        (["¿A qué hora es el desayuno?"], "breakfast"),
        (["¿Admitís perros?"], "pets"),
        (["Hola", "Gracias"], "other"),
        (["Cancelación de la reserva", "quiero cancelar", "la reserva"], "booking"),
    ],
)
def test_classify_topic(messages: list[str], topic: str) -> None:
    assert classify_topic(messages) == topic


def test_classify_topic_ignores_accents_and_case() -> None:
    assert classify_topic(["CANCELACIÓN", "cancelacion", "Cancelar"]) == "cancellation"


# --- Statistics ------------------------------------------------------------------------------


def test_daily_stats(db_path: Path) -> None:
    stats = compute_daily_stats(db_path, DAY)

    assert stats.date == DAY
    assert stats.conversations == 3
    assert stats.turns == 5
    assert stats.languages == {"es": 1, "en": 1, "gl": 1}
    assert {t.topic: t.count for t in stats.top_topics} == {
        "parking": 1,
        "late_checkout": 1,
        "complaint": 1,
    }
    assert stats.handoffs.total == 2
    assert stats.handoffs.by_category == {"complaint": 1, "unanswered_question": 1}
    assert stats.handoffs.unresolved == 1
    assert stats.bookings_requested == 1
    assert stats.ai_cost_usd == pytest.approx(0.004)
    assert stats.avg_latency_ms == 1600
    assert stats.narrative == ""


def test_unanswered_questions_are_redacted(db_path: Path) -> None:
    stats = compute_daily_stats(db_path, DAY)
    assert stats.unanswered_questions == [
        "Hai caixeiro automático? Escribide a [EMAIL] ou ao [PHONE]"
    ]


def test_topics_are_sorted_by_count(tmp_path: Path) -> None:
    seed = Seeder(tmp_path / "agent.db")
    for index, message in enumerate(["parking", "aparcamiento", "desayuno"]):
        seed.conversation(f"c_{index}", DAY, "es")
        seed.turn(f"c_{index}", DAY, message)
    stats = compute_daily_stats(tmp_path / "agent.db", DAY)
    assert [(t.topic, t.count) for t in stats.top_topics] == [("parking", 2), ("breakfast", 1)]


def test_empty_day(tmp_path: Path) -> None:
    stats = compute_daily_stats(tmp_path / "agent.db", DAY)
    assert stats.conversations == 0
    assert stats.turns == 0
    assert stats.languages == {}
    assert stats.top_topics == []
    assert stats.handoffs.total == 0
    assert stats.unanswered_questions == []
    assert stats.ai_cost_usd == 0
    assert stats.avg_latency_ms == 0


# --- Narrative -------------------------------------------------------------------------------


def _service(db_path: Path, llm: ScriptedProvider) -> DailySummaryService:
    return DailySummaryService(db_path, llm, PromptManager(DEFAULT_PROMPTS_DIR))


def test_narrative_comes_from_one_llm_call(db_path: Path) -> None:
    llm = ScriptedProvider([scripted_text("Ayer predominó el aparcamiento.")])
    summary = _service(db_path, llm).summarize(DAY)

    assert summary.narrative == "Ayer predominó el aparcamiento."
    assert len(llm.requests) == 1
    request: LLMRequest = llm.requests[0]
    assert request.system == PromptManager(DEFAULT_PROMPTS_DIR).load().daily_summary
    sent = request.messages[0].content[0].text  # type: ignore[union-attr]
    stats = json.loads(sent.removeprefix("<stats>").removesuffix("</stats>"))
    assert stats["conversations"] == 3
    assert "narrative" not in stats
    assert "@" not in sent


@pytest.mark.parametrize(
    "step",
    [
        LLMError("throttled", provider="fake", retryable=True),
        scripted_text("", stop_reason="end_turn"),
        scripted_text("No puedo ayudar con eso.", stop_reason="refusal"),
    ],
    ids=["error", "empty", "refusal"],
)
def test_template_narrative_when_the_llm_fails(db_path: Path, step: Any) -> None:
    summary = _service(db_path, ScriptedProvider([step])).summarize(DAY)
    assert summary.narrative.startswith("El 2026-12-13 el asistente atendió 3 conversaciones")
    assert "Casos derivados a recepción: 2, de ellos 1 sin resolver" in summary.narrative
    assert "Temas principales: quejas, salida tardía, aparcamiento." in summary.narrative
    assert "sin IA" in summary.narrative
    assert summary.conversations == 3


def test_empty_day_does_not_call_the_llm(tmp_path: Path) -> None:
    llm = ScriptedProvider([])
    summary = _service(tmp_path / "agent.db", llm).summarize(DAY)
    assert summary.narrative == "El 2026-12-13 no hubo conversaciones con el asistente."
    assert llm.requests == []


# --- Endpoint --------------------------------------------------------------------------------


class _StubChat:
    """Only what the summary endpoint uses from the chat service."""

    def __init__(self, db_path: Path, llm: ScriptedProvider) -> None:
        self.store = ConversationStore(db_path)
        self.llm = llm
        self.prompts = PromptManager(DEFAULT_PROMPTS_DIR)


def _client(db_path: Path, llm: ScriptedProvider, key: str | None = INTERNAL_KEY) -> TestClient:
    settings = Settings(llm_provider="fake", agent_db_path=db_path, internal_api_key=key)
    app = create_app(settings, service=_StubChat(db_path, llm))  # type: ignore[arg-type]
    return TestClient(app)


def test_summary_endpoint_contract(db_path: Path) -> None:
    llm = ScriptedProvider([scripted_text("Narrativa del día.")])
    with _client(db_path, llm) as client:
        response = client.get(
            "/internal/summary/daily",
            params={"date": "2026-12-13"},
            headers={"X-Internal-Key": INTERNAL_KEY},
        )
    assert response.status_code == 200
    body = response.json()
    assert list(body) == [
        "date",
        "conversations",
        "turns",
        "languages",
        "top_topics",
        "handoffs",
        "unanswered_questions",
        "bookings_requested",
        "ai_cost_usd",
        "avg_latency_ms",
        "narrative",
    ]
    assert body["date"] == "2026-12-13"
    assert body["top_topics"][0].keys() == {"topic", "count"}
    assert body["handoffs"].keys() == {"total", "by_category", "unresolved"}
    assert body["narrative"] == "Narrativa del día."


@pytest.mark.parametrize("headers", [{}, {"X-Internal-Key": "wrong"}], ids=["none", "wrong"])
def test_summary_endpoint_needs_the_internal_key(db_path: Path, headers: dict[str, str]) -> None:
    with _client(db_path, ScriptedProvider([])) as client:
        response = client.get(
            "/internal/summary/daily", params={"date": "2026-12-13"}, headers=headers
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_summary_endpoint_disabled_without_a_configured_key(db_path: Path) -> None:
    with _client(db_path, ScriptedProvider([]), key=None) as client:
        response = client.get(
            "/internal/summary/daily",
            params={"date": "2026-12-13"},
            headers={"X-Internal-Key": ""},
        )
    assert response.status_code == 503


@pytest.mark.parametrize("params", [{}, {"date": "13/12/2026"}], ids=["missing", "bad"])
def test_summary_endpoint_validates_the_date(db_path: Path, params: dict[str, str]) -> None:
    with _client(db_path, ScriptedProvider([])) as client:
        response = client.get(
            "/internal/summary/daily", params=params, headers={"X-Internal-Key": INTERNAL_KEY}
        )
    assert response.status_code == 422
