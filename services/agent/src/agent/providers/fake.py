"""Fake LLM providers so tests and CI never call a real model.

``FakeProvider`` replays recorded responses (cassettes); ``ScriptedProvider`` follows a script
written in the test (T4.3).

A cassette is ``<cassette_dir>/<hash>.json`` with the request and either the response or the
error it produced. The hash covers everything sent to the model (system, messages, tools,
limits) and leaves out ``metadata`` (trace ids change on every run).
"""

import hashlib
import json
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agent.providers.base import (
    LLMError,
    LLMRequest,
    LLMResponse,
    StopReason,
    TextBlock,
    ToolUseBlock,
    Usage,
)

HASH_CHARS = 24


class CassetteNotFoundError(LLMError):
    """No recorded response for this request."""


def cassette_request(request: LLMRequest) -> dict[str, Any]:
    """The part of the request that identifies it (what the model sees)."""
    return request.model_dump(mode="json", exclude={"metadata"})


def request_hash(request: LLMRequest) -> str:
    canonical = json.dumps(cassette_request(request), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:HASH_CHARS]


def cassette_path(cassette_dir: Path, request: LLMRequest) -> Path:
    return cassette_dir / f"{request_hash(request)}.json"


class FakeProvider:
    name = "fake"

    def __init__(self, cassette_dir: Path, model_id: str = "fake-cassette") -> None:
        self.cassette_dir = cassette_dir
        self.model_id = model_id

    def generate(self, request: LLMRequest) -> LLMResponse:
        path = cassette_path(self.cassette_dir, request)
        if not path.is_file():
            raise CassetteNotFoundError(
                f"no cassette {path.name} in {self.cassette_dir}: record it with a live "
                "provider wrapped in RecordingProvider (LLM_RECORD=true)",
                provider=self.name,
            )
        cassette = json.loads(path.read_text(encoding="utf-8"))
        if "error" in cassette:
            error = cassette["error"]
            raise LLMError(
                error["message"], provider=self.name, retryable=error.get("retryable", False)
            )
        return LLMResponse.model_validate(cassette["response"])


# --- Scripted provider ---------------------------------------------------------------------

ScriptStep = LLMResponse | LLMError | Callable[[LLMRequest], LLMResponse]


def scripted_text(text: str, *, stop_reason: StopReason = "end_turn") -> LLMResponse:
    """A final answer for a script."""
    return LLMResponse(
        content=[TextBlock(text=text)],
        stop_reason=stop_reason,
        usage=Usage(input_tokens=1000, output_tokens=50),
        latency_ms=5,
        model_id=ScriptedProvider.model_id,
    )


def scripted_tool_use(*calls: tuple[str, dict[str, Any]], text: str = "") -> LLMResponse:
    """A response that asks for one or more tools, ``(name, input)``; ids are ``tu_<n>``."""
    content: list[TextBlock | ToolUseBlock] = [TextBlock(text=text)] if text else []
    content += [
        ToolUseBlock(id=f"tu_{secrets.token_hex(4)}", name=name, input=args) for name, args in calls
    ]
    return LLMResponse(
        content=list(content),
        stop_reason="tool_use",
        usage=Usage(input_tokens=1000, output_tokens=40),
        latency_ms=5,
        model_id=ScriptedProvider.model_id,
    )


class ScriptedProvider:
    """FakeProvider driven by a script instead of cassettes: one step per ``generate`` call.

    A step is a response, an ``LLMError`` to raise, or a function of the request. Every
    request is kept in ``requests`` so tests can check what the model received.
    """

    name = "fake"
    model_id = "fake-scripted"

    def __init__(self, script: list[ScriptStep]) -> None:
        self.script = list(script)
        self.requests: list[LLMRequest] = []

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if not self.script:
            raise AssertionError(f"script exhausted after {len(self.requests) - 1} calls")
        step = self.script.pop(0)
        if isinstance(step, LLMError):
            raise step
        if isinstance(step, LLMResponse):
            return step
        return step(request)
