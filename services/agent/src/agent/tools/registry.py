"""Tool registry: schemas for the model, validation before execution and errors as results.

docs/spec.md 8.3:
- The JSON Schema sent to the model is generated from the Pydantic models in ``schemas.py``;
  the descriptions come from ``prompts/<version>/tools.md``.
- Every call is validated before it runs. Invalid arguments, API errors and refusals go back to
  the model as a ``tool_result`` with ``is_error=true`` so it can correct itself.
- Each tool may fail at most ``MAX_TOOL_RETRIES`` more times after its first failure in one
  turn; later calls to it in that turn are refused without running.
- ``create_booking_request`` sends a deterministic ``Idempotency-Key``.
"""

import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from agent.core.prompts import PromptSet
from agent.providers.base import LLMMessage, ToolResultBlock, ToolSpec, ToolUseBlock
from agent.tools.bookings_client import BookingsApiError
from agent.tools.confirmation import check_confirmation
from agent.tools.errors import ToolError
from agent.tools.schemas import (
    CheckAvailabilityArgs,
    CreateBookingRequestArgs,
    GetBookingArgs,
    RequestLateCheckoutArgs,
)

MAX_TOOL_RETRIES = 2


class BookingsApi(Protocol):
    """What the tools need from the bookings API (``BookingsClient`` or a test double)."""

    def availability(
        self,
        *,
        check_in: str,
        check_out: str,
        adults: int,
        children: int = 0,
        room_type: str | None = None,
        rate_plan: str | None = None,
    ) -> dict[str, Any]: ...

    def create_booking_request(
        self, body: dict[str, Any], *, idempotency_key: str
    ) -> dict[str, Any]: ...

    def get_booking(self, booking_id: str, last_name: str) -> dict[str, Any]: ...

    def request_late_checkout(
        self, booking_id: str, last_name: str, requested_time: str
    ) -> dict[str, Any]: ...


@dataclass(frozen=True)
class ToolContext:
    conversation_id: str
    messages: list[LLMMessage]
    """The model history so far, including the current turn (for server-side checks)."""
    language: str
    transcript: list[dict[str, str]] = field(default_factory=list)
    """Plain guest and assistant texts of the conversation, oldest first, ending with the
    current guest message (``{"role": ..., "text": ...}``): the handoff's ``last_messages``."""
    prompts: PromptSet | None = None
    """The prompts of the conversation, for replies the system writes itself."""


Handler = Callable[[Any, ToolContext], dict[str, Any]]


@dataclass(frozen=True)
class Tool:
    name: str
    args_model: type[BaseModel]
    run: Handler


@dataclass(frozen=True)
class ToolCallRecord:
    """One executed (or refused) call, for the loop, the trace and the API."""

    name: str
    input: dict[str, Any]
    result: ToolResultBlock
    error_code: str | None
    latency_ms: int
    output: dict[str, Any] | None = None

    def trace(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "input": self.input,
            "is_error": self.result.is_error,
            "error_code": self.error_code,
            "error": self._error() if self.result.is_error else None,
            "latency_ms": self.latency_ms,
            "output": self.output,
        }

    def _error(self) -> Any:
        """The error body the model saw (code, message, details), for traces and the judge."""
        try:
            body = json.loads(self.result.content)
        except ValueError:
            return {"message": self.result.content}
        return body.get("error", body) if isinstance(body, dict) else body


def idempotency_key(conversation_id: str, args: BaseModel) -> str:
    """SHA-256 of the conversation id and the canonical arguments: same request, same key."""
    canonical = json.dumps(args.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{conversation_id}\n{canonical}".encode()).hexdigest()


def _inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Replace ``$ref`` with the referenced ``$defs`` entry and drop ``title`` keys."""
    definitions = schema.get("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                target = definitions[node["$ref"].rsplit("/", 1)[-1]]
                merged = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
                return resolve(merged)
            return {
                key: resolve(value) for key, value in node.items() if key not in {"$defs", "title"}
            }
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    resolved: dict[str, Any] = resolve(schema)
    return resolved


def input_schema(args_model: type[BaseModel]) -> dict[str, Any]:
    return _inline_refs(args_model.model_json_schema())


def _error_result(call: ToolUseBlock, error: ToolError) -> ToolResultBlock:
    body = {"error": {"code": error.code, "message": error.message, "details": error.details}}
    return ToolResultBlock(
        tool_use_id=call.id, content=json.dumps(body, ensure_ascii=False), is_error=True
    )


def _validation_error(error: ValidationError) -> ToolError:
    problems = [
        {"field": ".".join(str(part) for part in item["loc"]), "message": item["msg"]}
        for item in error.errors(include_url=False, include_input=False)
    ]
    return ToolError(
        "invalid_arguments",
        "the arguments do not match the tool schema; fix them and call the tool again",
        {"errors": problems},
    )


class ToolRegistry:
    def __init__(self, tools: list[Tool], *, max_retries: int = MAX_TOOL_RETRIES) -> None:
        self.tools = {tool.name: tool for tool in tools}
        self.max_retries = max_retries

    def specs(self, descriptions: Mapping[str, str]) -> list[ToolSpec]:
        missing = sorted(set(self.tools) - descriptions.keys())
        if missing:
            raise KeyError(f"no description in tools.md for: {', '.join(missing)}")
        return [
            ToolSpec(
                name=name,
                description=descriptions[name],
                input_schema=input_schema(tool.args_model),
            )
            for name, tool in self.tools.items()
        ]

    def session(self) -> "ToolSession":
        """A per-turn executor: failure counts start at zero on each turn."""
        return ToolSession(self)


@dataclass
class ToolSession:
    registry: ToolRegistry
    failures: dict[str, int] = field(default_factory=dict)

    def execute(self, call: ToolUseBlock, context: ToolContext) -> ToolCallRecord:
        started = time.perf_counter()
        output: dict[str, Any] | None = None
        try:
            output = self._run(call, context)
            result = ToolResultBlock(
                tool_use_id=call.id, content=json.dumps(output, ensure_ascii=False)
            )
            error_code = None
        except ToolError as error:
            if error.code != "retry_limit_reached":
                self.failures[call.name] = self.failures.get(call.name, 0) + 1
            result, error_code = _error_result(call, error), error.code
        return ToolCallRecord(
            name=call.name,
            input=call.input,
            result=result,
            error_code=error_code,
            latency_ms=round((time.perf_counter() - started) * 1000),
            output=output,
        )

    def _run(self, call: ToolUseBlock, context: ToolContext) -> dict[str, Any]:
        tool = self.registry.tools.get(call.name)
        if tool is None:
            raise ToolError("unknown_tool", f"there is no tool named {call.name!r}")
        if self.failures.get(call.name, 0) > self.registry.max_retries:
            raise ToolError(
                "retry_limit_reached",
                f"{call.name} already failed {self.failures[call.name]} times in this turn; "
                "do not call it again: tell the guest and offer to pass the request to reception",
            )
        try:
            args = tool.args_model.model_validate(call.input)
        except ValidationError as error:
            raise _validation_error(error) from error
        try:
            return tool.run(args, context)
        except BookingsApiError as error:
            raise ToolError(error.code, error.message, error.details) from error


# --- The tools of spec 8.3 ------------------------------------------------------------------


def build_registry(
    bookings: BookingsApi,
    *,
    confirmation_required: bool = True,
    extra_tools: list[Tool] | None = None,
) -> ToolRegistry:
    """The bookings tools, plus ``extra_tools`` (``create_handoff``)."""

    def check_availability(args: CheckAvailabilityArgs, context: ToolContext) -> dict[str, Any]:
        return bookings.availability(
            check_in=args.check_in.isoformat(),
            check_out=args.check_out.isoformat(),
            adults=args.adults,
            children=args.children,
            room_type=args.room_type,
            rate_plan=args.rate_plan,
        )

    def create_booking_request(
        args: CreateBookingRequestArgs, context: ToolContext
    ) -> dict[str, Any]:
        if confirmation_required:
            check_confirmation(context.messages, args)
        return bookings.create_booking_request(
            args.model_dump(mode="json", exclude_none=True),
            idempotency_key=idempotency_key(context.conversation_id, args),
        )

    def get_booking(args: GetBookingArgs, context: ToolContext) -> dict[str, Any]:
        return bookings.get_booking(args.booking_id, args.last_name)

    def request_late_checkout(
        args: RequestLateCheckoutArgs, context: ToolContext
    ) -> dict[str, Any]:
        return bookings.request_late_checkout(args.booking_id, args.last_name, args.requested_time)

    tools = [
        Tool("check_availability", CheckAvailabilityArgs, check_availability),
        Tool("create_booking_request", CreateBookingRequestArgs, create_booking_request),
        Tool("get_booking", GetBookingArgs, get_booking),
        Tool("request_late_checkout", RequestLateCheckoutArgs, request_late_checkout),
        *(extra_tools or []),
    ]
    return ToolRegistry(tools)
