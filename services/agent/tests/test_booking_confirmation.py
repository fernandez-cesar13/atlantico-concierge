"""T4.4: server-side confirmation before create_booking_request, and relative dates."""

import json
from typing import Any

import pytest

from agent.core.history import build_user_turn
from agent.providers.base import (
    LLMMessage,
    LLMRequest,
    LLMResponse,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
)
from agent.providers.fake import scripted_text, scripted_tool_use
from agent.tools.bookings_client import BookingsClient
from agent.tools.confirmation import check_confirmation, is_affirmative
from agent.tools.errors import ToolError
from agent.tools.schemas import CreateBookingRequestArgs

STAY = {"check_in": "2026-12-20", "check_out": "2026-12-23", "adults": 2}
BOOKING: dict[str, Any] = {
    **STAY,
    "guest": {
        "first_name": "Marta",
        "last_name": "Pereira",
        "email": "marta@example.com",
        "language": "es",
    },
    "room_type": "STD",
    "rate_plan": "room_only",
    "accepted_cancellation_policy": True,
}


def _guest(text: str) -> LLMMessage:
    return LLMMessage(
        role="user", content=[TextBlock(text=build_user_turn(text, language="es", chunks=[]))]
    )


def _quote(
    stay: dict[str, Any] = STAY, *, error: bool = False, call_id: str = "q1"
) -> list[LLMMessage]:
    return [
        LLMMessage(
            role="assistant",
            content=[ToolUseBlock(id=call_id, name="check_availability", input=stay)],
        ),
        LLMMessage(
            role="user",
            content=[ToolResultBlock(tool_use_id=call_id, content="{}", is_error=error)],
        ),
        LLMMessage(role="assistant", content=[TextBlock(text="318,25 € en total. ¿Confirmas?")]),
    ]


def _args(**changes: Any) -> CreateBookingRequestArgs:
    return CreateBookingRequestArgs.model_validate({**BOOKING, **changes})


def _code(messages: list[LLMMessage], args: CreateBookingRequestArgs | None = None) -> str | None:
    try:
        check_confirmation(messages, args or _args())
    except ToolError as error:
        return error.code
    return None


# --- Affirmative replies --------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Sí, confirmo",
        "si",
        "Vale, adelante",
        "De acuerdo, resérvala",
        "Yes please",
        "OK, go ahead",
        "Si, confirmo a reserva",
        "Perfecto, de acordo",
        "sí!!",
    ],
)
def test_affirmative_replies(text: str) -> None:
    assert is_affirmative(text)


@pytest.mark.parametrize(
    "text",
    [
        "¿Y con desayuno cuánto sería?",
        "No, espera",
        "Sí... bueno, no, todavía no",
        "Not yet",
        "Non, grazas",
        "Quiero pensarlo",
        "",
    ],
)
def test_not_affirmative(text: str) -> None:
    assert not is_affirmative(text)


# --- The rule over the history --------------------------------------------------------------


def test_confirmation_after_the_quote_is_accepted() -> None:
    history = [_guest("Doble del 20 al 23 para dos"), *_quote(), _guest("Sí, confirmo")]
    assert _code(history) is None


def test_no_quote_is_rejected() -> None:
    assert _code([_guest("Reserva una doble del 20 al 23, sí, confirmo")]) == "quote_required"


def test_failed_quote_does_not_count() -> None:
    history = [_guest("Doble del 20 al 23"), *_quote(error=True), _guest("Sí")]
    assert _code(history) == "quote_required"


def test_quote_for_other_dates_is_rejected() -> None:
    other = {**STAY, "check_out": "2026-12-22"}
    history = [_guest("Doble"), *_quote(other), _guest("Sí, confirmo")]
    assert _code(history) == "quote_required"


def test_question_after_the_quote_is_not_a_confirmation() -> None:
    history = [_guest("Doble del 20 al 23"), *_quote(), _guest("¿Y con desayuno?")]
    assert _code(history) == "confirmation_required"


def test_confirmation_before_the_quote_does_not_count() -> None:
    # Same turn: the guest said "sí" and the model quoted and booked without asking.
    history = [_guest("Sí, resérvame una doble del 20 al 23"), *_quote()[:2]]
    assert _code(history) == "confirmation_required"


def test_the_latest_guest_message_decides() -> None:
    history = [_guest("Doble"), *_quote(), _guest("Sí"), _guest("No, espera, mejor no")]
    assert _code(history) == "confirmation_required"


def test_cancellation_policy_must_be_accepted() -> None:
    history = [_guest("Doble"), *_quote(), _guest("Sí, confirmo")]
    assert _code(history, _args(accepted_cancellation_policy=False)) == (
        "cancellation_policy_not_accepted"
    )


# --- Acceptance: the model receives the error and the API is never called -----------------


def test_booking_without_confirmation_is_rejected_and_the_model_gets_the_error(
    make_service: Any, bookings_client: BookingsClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(
        bookings_client,
        "create_booking_request",
        lambda body, *, idempotency_key: sent.append(body) or {},
    )

    def ask_again(request: LLMRequest) -> LLMResponse:
        last = request.messages[-1]
        (result,) = [b for b in last.content if isinstance(b, ToolResultBlock)]
        assert result.is_error
        assert json.loads(result.content)["error"]["code"] == "confirmation_required"
        return scripted_text("Antes de reservar, ¿confirmas la solicitud por 318,25 €?")

    service, llm = make_service(
        [
            scripted_tool_use(("check_availability", STAY)),
            scripted_text("La Doble Estándar sale por 318,25 €. ¿Confirmas?"),
            # The guest asks something else, but the model books anyway.
            scripted_tool_use(("create_booking_request", BOOKING)),
            ask_again,
        ]
    )
    first = service.handle("Una doble del 20 al 23 de diciembre para dos, por favor")
    second = service.handle("¿El parking está incluido?", first.conversation_id)

    assert sent == []
    assert second.tools_called == ["create_booking_request"]
    assert "¿confirmas" in second.reply
    trace = service.store.traces(first.conversation_id)[1]
    assert trace["tools"][0]["error_code"] == "confirmation_required"
    assert len(llm.requests) == 4


# --- Relative dates ---------------------------------------------------------------------------


def test_system_prompt_gives_today_with_its_weekday(make_service: Any) -> None:
    service, llm = make_service([scripted_text("¿Te refieres al 19 y 20 de diciembre?")])
    service.handle("¿Tenéis habitación este fin de semana?")
    system = llm.requests[0].system
    assert "Today is 2026-12-14 (Monday)" in system
    assert "relative dates" in system
