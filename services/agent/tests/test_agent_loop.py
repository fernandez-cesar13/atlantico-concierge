"""T4.3: the tool loop with the scripted FakeProvider and the real bookings API in memory.

Scenarios: availability, booking with confirmation, lookup with a wrong last name, late
check-out, invalid arguments with the retry limit, and too many tool steps.
"""

import json
from itertools import pairwise
from typing import Any

from fastapi.testclient import TestClient

from agent.core.agent_loop import MAX_TOOL_STEPS
from agent.main import create_app
from agent.providers.base import LLMRequest, LLMResponse, ToolResultBlock
from agent.providers.fake import scripted_text, scripted_tool_use
from agent.settings import Settings
from agent.tools.handoff import HandoffResult
from agent.tools.registry import ToolContext
from agent.tools.schemas import CreateHandoffArgs

STAY = {"check_in": "2026-12-20", "check_out": "2026-12-23", "adults": 2}


def _last_tool_results(request: LLMRequest) -> list[ToolResultBlock]:
    last = request.messages[-1]
    assert last.role == "user"
    return [block for block in last.content if isinstance(block, ToolResultBlock)]


def _tool_output(request: LLMRequest) -> dict[str, Any]:
    (result,) = _last_tool_results(request)
    payload: dict[str, Any] = json.loads(result.content)
    return payload


def _roles_alternate(service: Any, conversation_id: str) -> bool:
    roles = [message.role for message in service.store.messages(conversation_id)]
    return all(a != b for a, b in pairwise(roles)) and roles[0] == "user"


class FakeHandoffs:
    def __init__(self, notified: bool = True) -> None:
        self.notified = notified
        self.created: list[tuple[CreateHandoffArgs, ToolContext]] = []

    def create(self, args: CreateHandoffArgs, context: ToolContext) -> HandoffResult:
        self.created.append((args, context))
        return HandoffResult(ticket_id="HO-000001", notified=self.notified)


# --- Availability --------------------------------------------------------------------------


def test_availability_quotes_the_total_from_the_api(make_service: Any) -> None:
    def answer(request: LLMRequest) -> LLMResponse:
        output = _tool_output(request)
        std = next(o for o in output["options"] if o["room_type"] == "STD")
        return scripted_text(f"La Doble Estándar sale por {std['total_price']} € en total.")

    service, llm = make_service([scripted_tool_use(("check_availability", STAY)), answer])
    result = service.handle("¿Tenéis habitación doble del 20 al 23 de diciembre para dos?")

    assert result.tools_called == ["check_availability"]
    assert len(llm.requests) == 2
    output = _tool_output(llm.requests[1])
    assert output["nights"] == 3
    std = next(o for o in output["options"] if o["room_type"] == "STD")
    assert f"{std['total_price']} €" in result.reply
    # Every call offers the same tools, built from Pydantic and tools.md.
    names = [spec.name for spec in llm.requests[0].tools]
    assert names == [
        "check_availability",
        "create_booking_request",
        "get_booking",
        "request_late_checkout",
    ]
    assert llm.requests[0].tools == llm.requests[1].tools
    # Tokens of both calls are added up; history: user, tool_use, tool_result, answer.
    assert result.tokens_in == 2000
    messages = service.store.messages(result.conversation_id)
    assert [m.role for m in messages] == ["user", "assistant", "user", "assistant"]
    trace = service.store.traces(result.conversation_id)[0]
    assert trace["outcome"] == "answer"
    assert [call["name"] for call in trace["tools"]] == ["check_availability"]
    assert len(trace["llm_calls"]) == 2


# --- Booking with confirmation -------------------------------------------------------------


def test_booking_request_after_explicit_confirmation(
    make_service: Any, bookings_http: TestClient
) -> None:
    guest = {
        "first_name": "Marta",
        "last_name": "Pereira",
        "email": "marta@example.com",
        "language": "es",
    }
    booking = {
        **STAY,
        "guest": guest,
        "room_type": "STD",
        "rate_plan": "room_only",
        "accepted_cancellation_policy": True,
    }

    def quote(request: LLMRequest) -> LLMResponse:
        std = next(o for o in _tool_output(request)["options"] if o["room_type"] == "STD")
        return scripted_text(
            f"Doble Estándar del 20 al 23/12, 2 adultos, solo alojamiento: "
            f"{std['total_price']} € en total. Cancelación gratuita hasta 48 h antes. "
            "¿Confirmas la solicitud?"
        )

    def confirm(request: LLMRequest) -> LLMResponse:
        output = _tool_output(request)
        return scripted_text(f"Solicitud registrada con el código {output['booking_id']}.")

    service, llm = make_service(
        [
            scripted_tool_use(("check_availability", STAY)),
            quote,
            scripted_tool_use(("create_booking_request", booking)),
            confirm,
        ]
    )
    first = service.handle(
        "Quiero reservar una doble del 20 al 23 de diciembre para dos. Soy Marta Pereira, "
        "marta@example.com"
    )
    assert "¿Confirmas" in first.reply
    second = service.handle("Sí, confirmo la reserva", first.conversation_id)

    assert second.tools_called == ["create_booking_request"]
    created = _tool_output(llm.requests[3])
    assert created["status"] == "requested"
    assert created["booking_id"] in second.reply
    lookup = bookings_http.get(
        f"/v1/bookings/{created['booking_id']}",
        params={"last_name": "Pereira"},
        headers={"X-API-Key": "test-bookings-key"},
    )
    assert lookup.status_code == 200
    assert _roles_alternate(service, first.conversation_id)


# --- Lookup with a wrong last name ---------------------------------------------------------


def test_lookup_with_wrong_last_name_reaches_the_model_as_an_error(make_service: Any) -> None:
    lookup = {"booking_id": "HAV-2026-0007", "last_name": "Pérez"}

    def answer(request: LLMRequest) -> LLMResponse:
        (result,) = _last_tool_results(request)
        assert result.is_error
        assert json.loads(result.content)["error"]["code"] == "booking_not_found"
        return scripted_text("No encuentro ninguna reserva con esos datos. ¿Puedes revisarlos?")

    service, _ = make_service([scripted_tool_use(("get_booking", lookup)), answer])
    result = service.handle("Mi reserva es HAV-2026-0007, apellido Pérez")

    assert "No encuentro" in result.reply
    assert "Carballo" not in result.reply
    trace = service.store.traces(result.conversation_id)[0]
    assert trace["tools"][0]["error_code"] == "booking_not_found"
    assert trace["tools"][0]["is_error"] is True


# --- Late check-out ------------------------------------------------------------------------


def test_late_checkout_request(make_service: Any) -> None:
    request_args = {
        "booking_id": "HAV-2026-0007",
        "last_name": "Carballo",
        "requested_time": "14:00",
    }

    def answer(request: LLMRequest) -> LLMResponse:
        decision = _tool_output(request)["late_checkout"]
        assert decision["status"] == "approved"
        return scripted_text(
            f"Late check-out aprobado hasta las {decision['approved_time']}, "
            f"con un cargo de {decision['fee']} € en recepción."
        )

    service, _ = make_service([scripted_tool_use(("request_late_checkout", request_args)), answer])
    result = service.handle("Reserva HAV-2026-0007, Carballo. ¿Puedo salir a las 14:00?")
    assert result.tools_called == ["request_late_checkout"]
    assert "14:00" in result.reply
    assert "25.0 €" in result.reply


# --- Invalid arguments and the retry limit inside the loop ---------------------------------


def test_invalid_arguments_are_retried_at_most_twice_in_the_loop(make_service: Any) -> None:
    bad = {"booking_id": "HAV-2026-0007"}  # no last_name

    def answer(request: LLMRequest) -> LLMResponse:
        codes = [
            json.loads(block.content)["error"]["code"]
            for message in request.messages
            if message.role == "user"
            for block in message.content
            if isinstance(block, ToolResultBlock)
        ]
        assert codes == ["invalid_arguments"] * 3 + ["retry_limit_reached"]
        return scripted_text("Necesito tu apellido para consultar la reserva.")

    service, _ = make_service(
        [
            scripted_tool_use(("get_booking", bad), ("get_booking", bad)),
            scripted_tool_use(("get_booking", bad), ("get_booking", bad)),
            answer,
        ]
    )
    result = service.handle("Consulta la reserva HAV-2026-0007")
    assert result.reply == "Necesito tu apellido para consultar la reserva."
    assert result.tools_called == ["get_booking"] * 4


# --- Too many steps ------------------------------------------------------------------------


def test_step_limit_gives_the_emergency_reply_and_a_handoff(make_service: Any) -> None:
    handoffs = FakeHandoffs()
    script = [scripted_tool_use(("check_availability", STAY)) for _ in range(MAX_TOOL_STEPS)]
    service, llm = make_service([*script, scripted_text("Hola de nuevo.")], handoffs=handoffs)

    result = service.handle("¿Hay habitación del 20 al 23 de diciembre?")

    assert len(llm.requests) == MAX_TOOL_STEPS == 4
    assert "tool_step_limit" in result.flags
    assert result.reply == (
        "Lo siento, no he podido completar tu petición y la paso a recepción. "
        "He registrado tu caso (HO-000001); recepción lo verá en breve."
    )
    assert result.handoff_ticket == "HO-000001"
    ((args, context),) = handoffs.created
    assert args.category == "other"
    assert context.transcript[-1] == {
        "role": "user",
        "text": "¿Hay habitación del 20 al 23 de diciembre?",
    }
    # The tools of the last allowed call are not run.
    trace = service.store.traces(result.conversation_id)[0]
    assert [call["error_code"] for call in trace["tools"]] == [None] * 3 + ["step_limit_reached"]
    assert trace["outcome"] == "step_limit"
    # The history is closed with the emergency reply and the conversation can go on.
    messages = service.store.messages(result.conversation_id)
    assert messages[-1].role == "assistant"
    assert _roles_alternate(service, result.conversation_id)
    follow_up = service.handle("Gracias", result.conversation_id)
    assert follow_up.reply == "Hola de nuevo."


def test_step_limit_says_the_case_was_saved_when_the_webhook_failed(make_service: Any) -> None:
    script = [scripted_tool_use(("check_availability", STAY)) for _ in range(MAX_TOOL_STEPS)]
    service, _ = make_service(script, handoffs=FakeHandoffs(notified=False))
    result = service.handle("Do you have a room from 20 to 23 December?")
    assert result.language == "en"
    assert result.reply.endswith(
        "I have registered your case (HO-000001): I have saved it and reception will review it."
    )


def test_step_limit_through_the_api_reports_the_handoff(make_service: Any) -> None:
    script = [scripted_tool_use(("check_availability", STAY)) for _ in range(MAX_TOOL_STEPS)]
    service, _ = make_service(script, handoffs=FakeHandoffs())
    with TestClient(create_app(Settings(debug_trace=True), service)) as client:
        body = client.post("/chat", json={"message": "¿Hay habitación del 20 al 23?"}).json()
    assert body["handoff"] == {"created": True, "ticket_id": "HO-000001"}
    assert body["debug"]["tools_called"] == ["check_availability"] * 4
