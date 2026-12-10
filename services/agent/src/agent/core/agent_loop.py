"""The tool loop of one turn (docs/spec.md 8.4, T4.3).

The model is called at most ``MAX_TOOL_STEPS`` times per turn. After each ``tool_use`` answer
the requested tools run and their results go back as the next user message, so the history
only grows and keeps alternating user and assistant (Q-012).

When the last allowed call still asks for tools, those tools are **not** run: each call gets
an error result (``step_limit_reached``) so every ``tool_use`` keeps its ``tool_result``, and
the caller answers with the emergency reply and a handoff (docs/open_questions.md Q-023).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from agent.providers.base import (
    LLMError,
    LLMMessage,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ToolResultBlock,
    ToolSpec,
    ToolUseBlock,
)
from agent.tools.registry import ToolCallRecord, ToolContext, ToolSession

MAX_TOOL_STEPS = 4

LoopOutcome = Literal["answer", "refusal", "llm_error", "step_limit"]
ContextFactory = Callable[[list[LLMMessage]], ToolContext]
"""Builds the tool context from the history so far (previous turns plus this turn)."""


@dataclass
class LoopResult:
    outcome: LoopOutcome
    final: LLMResponse | None
    """The answer that ended the loop (``answer`` and ``refusal`` only)."""
    messages: list[LLMMessage]
    """What this turn adds to the history: the user turn, then tool calls and results, and
    the final assistant answer when the outcome is ``answer``."""
    responses: list[LLMResponse] = field(default_factory=list)
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    error: str | None = None

    @property
    def used_tools(self) -> bool:
        return bool(self.tool_calls)


def _not_run(call: ToolUseBlock) -> ToolCallRecord:
    body = {
        "error": {
            "code": "step_limit_reached",
            "message": "too many tool calls in this turn; the tool was not run",
            "details": {},
        }
    }
    return ToolCallRecord(
        name=call.name,
        input=call.input,
        result=ToolResultBlock(tool_use_id=call.id, content=json.dumps(body), is_error=True),
        error_code="step_limit_reached",
        latency_ms=0,
    )


def run_agent_loop(
    *,
    llm: LLMProvider,
    system: str,
    history: list[LLMMessage],
    user_turn: LLMMessage,
    tools: list[ToolSpec],
    session: ToolSession | None,
    context: ContextFactory,
    max_tokens: int,
    metadata: dict[str, Any],
    max_steps: int = MAX_TOOL_STEPS,
) -> LoopResult:
    result = LoopResult(outcome="step_limit", final=None, messages=[user_turn])
    for step in range(1, max_steps + 1):
        request = LLMRequest(
            system=system,
            messages=[*history, *result.messages],
            tools=tools,
            max_tokens=max_tokens,
            metadata={**metadata, "step": step},
        )
        try:
            response = llm.generate(request)
        except LLMError as error:
            result.outcome, result.error = "llm_error", str(error)
            return result
        result.responses.append(response)
        if response.stop_reason == "refusal":
            result.outcome, result.final = "refusal", response
            return result
        # Stored exactly as returned (reasoning blocks included), never cleaned (Q-012).
        result.messages.append(LLMMessage(role="assistant", content=response.content))
        calls = response.tool_calls
        if response.stop_reason != "tool_use" or not calls or session is None:
            result.outcome, result.final = "answer", response
            return result
        records = [
            _not_run(call)
            if step == max_steps
            else session.execute(call, context([*history, *result.messages]))
            for call in calls
        ]
        result.tool_calls.extend(records)
        result.messages.append(
            LLMMessage(role="user", content=[record.result for record in records])
        )
    return result
