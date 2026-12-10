"""T4.5: create_handoff with storage, deduplication, outbox and the (mocked) n8n webhook."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from jsonschema import Draft202012Validator

from agent.core.prompts import PromptManager
from agent.guardrails.pii import redact_contact
from agent.providers.base import LLMRequest, LLMResponse, ToolResultBlock
from agent.providers.fake import scripted_text, scripted_tool_use
from agent.settings import DEFAULT_PROMPTS_DIR
from agent.storage.outbox import HandoffStore
from agent.tools.handoff import HandoffService, HandoffWebhook
from agent.tools.registry import ToolContext
from agent.tools.schemas import CreateHandoffArgs

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((ROOT / "docs" / "schemas" / "handoff_event.schema.json").read_text("utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)
N8N = "http://n8n.test"
WEBHOOK = f"{N8N}/webhook/handoff"
SECRET = "test-secret"
NOW = datetime(2026, 12, 14, 10, 41, 12, tzinfo=UTC)

TRANSCRIPT = [
    {"role": "user", "text": "Llevo tres noches sin dormir por las obras, habitación 312."},
    {"role": "assistant", "text": "Lamento lo ocurrido. ¿Quieres que lo pase a recepción?"},
    {"role": "user", "text": "Sí. Soy Marta Pereira, marta@example.com, tel. +34 600 000 000"},
]
COMPLAINT: dict[str, Any] = {
    "category": "complaint",
    "urgency": "high",
    "reason": "Huésped informa de ruido durante la noche y pide compensación",
    "summary": "El huésped de la hab. 312 refiere ruido de obras a las 07:00.",
    "guest_contact": {
        "name": "Marta Pereira",
        "email": "marta@example.com",
        "phone": "+34 600 000 000",
        "room_number": "312",
    },
}


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def service(tmp_path: Path, clock: Clock, sleeps: list[float]) -> HandoffService:
    return HandoffService(
        HandoffStore(tmp_path / "agent.db"),
        HandoffWebhook(N8N, SECRET, sleep=sleeps.append),
        agent_base_url="http://localhost:8000",
        now=clock,
    )


def _context(conversation_id: str = "c_9f1e", language: str = "es") -> ToolContext:
    return ToolContext(
        conversation_id=conversation_id,
        messages=[],
        language=language,
        transcript=TRANSCRIPT,
        prompts=PromptManager(DEFAULT_PROMPTS_DIR).load("v1"),
    )


def _ok(ticket: str = "HO-000001") -> httpx.Response:
    return httpx.Response(200, json={"received": True, "ticket_id": ticket, "notified": ["email"]})


def _run_tool(service: HandoffService, args: dict[str, Any], context: ToolContext) -> Any:
    return service.tool().run(CreateHandoffArgs.model_validate(args), context)


# --- The event and its schema ----------------------------------------------------------------


def test_schema_is_valid_and_accepts_the_spec_example() -> None:
    Draft202012Validator.check_schema(SCHEMA)
    example = {
        "event": "handoff.created",
        "schema_version": 1,
        "ticket_id": "HO-000123",
        "created_at": "2026-12-14T10:41:12Z",
        "conversation_id": "c_9f1e",
        "category": "complaint",
        "urgency": "high",
        "language": "es",
        "reason": "Ruido",
        "summary": "Ruido de obras.",
        "guest_contact": {
            "name": "Marta Pereira",
            "email": "marta@example.com",
            "phone": None,
            "room_number": "312",
        },
        "booking_id": "HAV-2026-0012",
        "last_messages": [{"role": "user", "text": "Llevo tres noches sin dormir..."}],
        "trace_url": "http://localhost:8000/internal/traces/c_9f1e",
    }
    VALIDATOR.validate(example)
    assert not VALIDATOR.is_valid({**example, "category": "refund"})
    assert not VALIDATOR.is_valid({**example, "ticket_id": "123"})


@respx.mock
def test_event_validates_and_is_sent_with_the_secret(service: HandoffService) -> None:
    route = respx.post(WEBHOOK).mock(return_value=_ok())
    output = _run_tool(service, COMPLAINT, _context())

    assert output == {
        "ticket_id": "HO-000001",
        "reception_notified": True,
        "duplicate": False,
        "guest_message": "He registrado tu caso (HO-000001); recepción lo verá en breve.",
    }
    request = route.calls.last.request
    assert request.headers["X-Webhook-Secret"] == SECRET
    event = json.loads(request.content)
    VALIDATOR.validate(event)
    assert event["ticket_id"] == "HO-000001"
    assert event["created_at"] == "2026-12-14T10:41:12Z"
    assert event["trace_url"] == "http://localhost:8000/internal/traces/c_9f1e"
    # guest_contact in clear, last_messages redacted.
    assert event["guest_contact"]["email"] == "marta@example.com"
    last = event["last_messages"][-1]["text"]
    assert "marta@example.com" not in last and "600 000 000" not in last
    assert "[EMAIL]" in last and "[PHONE]" in last
    assert service.store.get("HO-000001").n8n_status == "sent"  # type: ignore[union-attr]
    assert service.store.outbox_item("HO-000001").delivered_at is not None  # type: ignore[union-attr]


@respx.mock
def test_contact_the_guest_did_not_give_is_dropped(service: HandoffService) -> None:
    route = respx.post(WEBHOOK).mock(return_value=_ok())
    invented = {
        **COMPLAINT,
        "guest_contact": {
            "name": "Laura Gómez",
            "email": "laura@example.com",
            "room_number": "501",
        },
    }
    _run_tool(service, invented, _context())
    event = json.loads(route.calls.last.request.content)
    assert event["guest_contact"] == {
        "name": None,
        "email": None,
        "phone": None,
        "room_number": None,
    }


def test_redaction_keeps_dates_and_booking_codes() -> None:
    text = "Reserva HAV-2026-0007 del 2026-12-20 al 23; llamadme al 600123456 o a a@b.es"
    assert redact_contact(text) == (
        "Reserva HAV-2026-0007 del 2026-12-20 al 23; llamadme al [PHONE] o a [EMAIL]"
    )


# --- Retries, outbox and the guest message ---------------------------------------------------


@respx.mock
def test_webhook_down_retries_with_backoff_and_leaves_the_case_in_the_outbox(
    service: HandoffService, sleeps: list[float], clock: Clock
) -> None:
    route = respx.post(WEBHOOK).mock(side_effect=httpx.ConnectError("n8n is down"))
    output = _run_tool(service, COMPLAINT, _context())

    assert route.call_count == 3
    assert sleeps == [1.0, 3.0]
    assert output["reception_notified"] is False
    assert output["guest_message"] == (
        "He registrado tu caso (HO-000001): lo he guardado y recepción lo revisará."
    )
    assert service.store.get("HO-000001").n8n_status == "failed"  # type: ignore[union-attr]
    item = service.store.outbox_item("HO-000001")
    assert item is not None
    assert item.delivered_at is None
    assert item.attempts == 3
    assert "ConnectError" in (item.last_error or "")
    assert item.next_attempt_at == "2026-12-14T10:42:12Z"
    VALIDATOR.validate(item.payload)


@respx.mock
def test_outbox_retries_every_minute_until_the_webhook_answers(
    service: HandoffService, clock: Clock
) -> None:
    route = respx.post(WEBHOOK).mock(
        side_effect=[httpx.Response(503)] * 3 + [httpx.Response(500), _ok()]
    )
    _run_tool(service, COMPLAINT, _context())
    assert route.call_count == 3

    assert service.deliver_pending() == 0  # not due yet
    assert route.call_count == 3

    clock.now = NOW + timedelta(minutes=1)
    assert service.deliver_pending() == 0  # one attempt, fails again
    assert route.call_count == 4

    clock.now = NOW + timedelta(minutes=2)
    assert service.deliver_pending() == 1
    assert route.call_count == 5
    assert service.store.get("HO-000001").n8n_status == "sent"  # type: ignore[union-attr]
    assert service.store.outbox_item("HO-000001").attempts == 5  # type: ignore[union-attr]
    clock.now = NOW + timedelta(minutes=3)
    assert service.deliver_pending() == 0
    assert route.call_count == 5


@respx.mock
def test_english_guest_message_when_saved(service: HandoffService) -> None:
    respx.post(WEBHOOK).respond(500)
    output = _run_tool(service, COMPLAINT, _context(language="en"))
    assert output["guest_message"] == (
        "I have registered your case (HO-000001): I have saved it and reception will review it."
    )


# --- Deduplication -----------------------------------------------------------------------


@respx.mock
def test_one_handoff_per_conversation_and_category(service: HandoffService) -> None:
    route = respx.post(WEBHOOK).mock(return_value=_ok())
    first = _run_tool(service, COMPLAINT, _context())
    again = _run_tool(service, {**COMPLAINT, "urgency": "medium"}, _context())
    assert again["ticket_id"] == first["ticket_id"]
    assert again["duplicate"] is True
    assert route.call_count == 1

    other_category = _run_tool(
        service, {**COMPLAINT, "category": "unanswered_question"}, _context()
    )
    other_conversation = _run_tool(service, COMPLAINT, _context("c_other"))
    assert other_category["ticket_id"] == "HO-000002"
    assert other_conversation["ticket_id"] == "HO-000003"
    assert route.call_count == 3


# --- In the loop: a complaint is passed to reception and the API reports it ---------------


@respx.mock
def test_complaint_in_the_loop_creates_the_handoff(
    make_service: Any, service: HandoffService
) -> None:
    respx.post(WEBHOOK).mock(side_effect=httpx.ConnectError("down"))

    def answer(request: LLMRequest) -> LLMResponse:
        (result,) = [b for b in request.messages[-1].content if isinstance(b, ToolResultBlock)]
        output = json.loads(result.content)
        return scripted_text(f"Lamento las molestias. {output['guest_message']}")

    args = {**COMPLAINT, "guest_contact": {"room_number": "312"}}
    chat, _ = make_service(
        [scripted_tool_use(("create_handoff", args)), answer],
        handoffs=service,
        extra_tools=[service.tool()],
    )
    result = chat.handle("Llevo tres noches sin dormir por las obras, habitación 312.")

    assert result.handoff_ticket == "HO-000001"
    assert result.reply == (
        "Lamento las molestias. He registrado tu caso (HO-000001): lo he guardado y "
        "recepción lo revisará."
    )
    event = service.store.outbox_item("HO-000001").payload  # type: ignore[union-attr]
    VALIDATOR.validate(event)
    assert event["conversation_id"] == result.conversation_id
    assert event["guest_contact"]["room_number"] == "312"
    assert event["last_messages"] == [
        {"role": "user", "text": "Llevo tres noches sin dormir por las obras, habitación 312."}
    ]
