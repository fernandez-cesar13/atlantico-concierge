"""T4.2: tool registry, Pydantic schemas, validation, retry limit and the idempotency key."""

import json
from typing import Any

import pytest

from agent.core.prompts import PromptManager
from agent.providers.base import ToolUseBlock
from agent.settings import DEFAULT_PROMPTS_DIR
from agent.tools.bookings_client import BookingsApiError
from agent.tools.registry import (
    MAX_TOOL_RETRIES,
    ToolContext,
    build_registry,
    idempotency_key,
)
from agent.tools.schemas import CreateBookingRequestArgs

BOOKING_ARGS: dict[str, Any] = {
    "guest": {
        "first_name": "Marta",
        "last_name": "Pereira",
        "email": "marta@example.com",
        "language": "gl",
    },
    "check_in": "2026-12-20",
    "check_out": "2026-12-23",
    "adults": 2,
    "children": 0,
    "room_type": "STD",
    "rate_plan": "room_only",
    "accepted_cancellation_policy": True,
}


class FakeBookings:
    """Records calls; ``fail`` makes the next calls raise that API error."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail: BookingsApiError | None = None

    def _record(self, name: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append((name, kwargs))
        if self.fail:
            raise self.fail
        return {"ok": name}

    def availability(self, **kwargs: Any) -> dict[str, Any]:
        return self._record("availability", **kwargs)

    def create_booking_request(
        self, body: dict[str, Any], *, idempotency_key: str
    ) -> dict[str, Any]:
        return self._record("create", body=body, idempotency_key=idempotency_key)

    def get_booking(self, booking_id: str, last_name: str) -> dict[str, Any]:
        return self._record("get", booking_id=booking_id, last_name=last_name)

    def request_late_checkout(
        self, booking_id: str, last_name: str, requested_time: str
    ) -> dict[str, Any]:
        return self._record("late", booking_id=booking_id, requested_time=requested_time)


def _call(name: str, args: dict[str, Any], call_id: str = "tu_1") -> ToolUseBlock:
    return ToolUseBlock(id=call_id, name=name, input=args)


CTX = ToolContext(conversation_id="c_1", messages=[], language="es")


@pytest.fixture
def bookings() -> FakeBookings:
    return FakeBookings()


def test_specs_come_from_pydantic_and_tools_md(bookings: FakeBookings) -> None:
    registry = build_registry(bookings, confirmation_required=False)
    prompts = PromptManager(DEFAULT_PROMPTS_DIR).load("v1")
    specs = {spec.name: spec for spec in registry.specs(prompts.tools)}
    assert set(specs) == {
        "check_availability",
        "create_booking_request",
        "get_booking",
        "request_late_checkout",
    }
    schema = specs["create_booking_request"].input_schema
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text  # nested models are inlined
    assert schema["properties"]["guest"]["properties"]["email"]["type"] == "string"
    assert "accepted_cancellation_policy" in schema["required"]
    assert schema["additionalProperties"] is False
    for spec in specs.values():
        assert spec.description == prompts.tools[spec.name]


def test_valid_call_executes_and_returns_json(bookings: FakeBookings) -> None:
    session = build_registry(bookings, confirmation_required=False).session()
    record = session.execute(
        _call(
            "check_availability", {"check_in": "2026-12-20", "check_out": "2026-12-23", "adults": 2}
        ),
        CTX,
    )
    assert not record.result.is_error
    assert json.loads(record.result.content) == {"ok": "availability"}
    assert record.result.tool_use_id == "tu_1"
    assert bookings.calls == [
        (
            "availability",
            {
                "check_in": "2026-12-20",
                "check_out": "2026-12-23",
                "adults": 2,
                "children": 0,
                "room_type": None,
                "rate_plan": None,
            },
        )
    ]


def test_invalid_arguments_return_error_without_executing(bookings: FakeBookings) -> None:
    session = build_registry(bookings, confirmation_required=False).session()
    record = session.execute(
        _call("check_availability", {"check_in": "mañana", "check_out": "2026-12-23", "adults": 9}),
        CTX,
    )
    assert record.result.is_error
    error = json.loads(record.result.content)["error"]
    assert error["code"] == "invalid_arguments"
    fields = {problem["field"] for problem in error["details"]["errors"]}
    assert fields == {"check_in", "adults"}
    assert bookings.calls == []


def test_check_out_must_follow_check_in(bookings: FakeBookings) -> None:
    session = build_registry(bookings, confirmation_required=False).session()
    record = session.execute(
        _call(
            "check_availability", {"check_in": "2026-12-23", "check_out": "2026-12-20", "adults": 2}
        ),
        CTX,
    )
    assert json.loads(record.result.content)["error"]["code"] == "invalid_arguments"
    assert bookings.calls == []


def test_unknown_tool_is_an_error(bookings: FakeBookings) -> None:
    session = build_registry(bookings, confirmation_required=False).session()
    record = session.execute(_call("drop_tables", {}), CTX)
    assert record.result.is_error
    assert json.loads(record.result.content)["error"]["code"] == "unknown_tool"


def test_invalid_arguments_are_retried_at_most_twice(bookings: FakeBookings) -> None:
    session = build_registry(bookings, confirmation_required=False).session()
    bad = {"booking_id": "HAV-2026-0007"}  # last_name missing
    codes = [
        json.loads(session.execute(_call("get_booking", bad, f"tu_{i}"), CTX).result.content)[
            "error"
        ]["code"]
        for i in range(MAX_TOOL_RETRIES + 2)
    ]
    assert MAX_TOOL_RETRIES == 2
    # The first call and two retries are validated; any later call is refused unexecuted.
    assert codes == ["invalid_arguments"] * 3 + ["retry_limit_reached"]
    # Even a now valid call is refused for the rest of the turn.
    valid = {"booking_id": "HAV-2026-0007", "last_name": "Carballo"}
    refused = session.execute(_call("get_booking", valid, "tu_9"), CTX)
    assert json.loads(refused.result.content)["error"]["code"] == "retry_limit_reached"
    assert bookings.calls == []
    # Another tool keeps its own budget, and a new turn starts again.
    other = session.execute(
        _call("request_late_checkout", {**valid, "requested_time": "12:30"}), CTX
    )
    assert not other.result.is_error
    fresh = build_registry(bookings, confirmation_required=False).session()
    assert not fresh.execute(_call("get_booking", valid), CTX).result.is_error


def test_api_errors_become_tool_errors_and_count_as_failures(bookings: FakeBookings) -> None:
    bookings.fail = BookingsApiError("booking_not_found", "booking not found", status_code=404)
    session = build_registry(bookings, confirmation_required=False).session()
    record = session.execute(
        _call("get_booking", {"booking_id": "HAV-2026-0007", "last_name": "Wrong"}), CTX
    )
    assert record.result.is_error
    assert json.loads(record.result.content) == {
        "error": {"code": "booking_not_found", "message": "booking not found", "details": {}}
    }
    assert record.error_code == "booking_not_found"


def test_booking_id_format_is_validated(bookings: FakeBookings) -> None:
    session = build_registry(bookings, confirmation_required=False).session()
    record = session.execute(_call("get_booking", {"booking_id": "../x", "last_name": "A"}), CTX)
    assert json.loads(record.result.content)["error"]["code"] == "invalid_arguments"


def test_idempotency_key_is_deterministic() -> None:
    args = CreateBookingRequestArgs.model_validate(BOOKING_ARGS)
    same = CreateBookingRequestArgs.model_validate(json.loads(json.dumps(BOOKING_ARGS)))
    key = idempotency_key("c_1", args)
    assert key == idempotency_key("c_1", same)
    assert len(key) == 64 and all(c in "0123456789abcdef" for c in key)
    assert key != idempotency_key("c_2", args)
    changed = CreateBookingRequestArgs.model_validate({**BOOKING_ARGS, "adults": 1})
    assert key != idempotency_key("c_1", changed)


def test_create_booking_request_sends_the_idempotency_key(bookings: FakeBookings) -> None:
    session = build_registry(bookings, confirmation_required=False).session()
    record = session.execute(_call("create_booking_request", BOOKING_ARGS), CTX)
    assert not record.result.is_error
    name, sent = bookings.calls[0]
    assert name == "create"
    expected = CreateBookingRequestArgs.model_validate(BOOKING_ARGS)
    assert sent["idempotency_key"] == idempotency_key("c_1", expected)
    assert sent["body"]["guest"]["email"] == "marta@example.com"
    assert sent["body"]["check_in"] == "2026-12-20"
