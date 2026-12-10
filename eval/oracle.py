"""A scripted stand-in for the model, built from what a case expects (``--provider oracle``).

It is a rehearsal, not a measurement: it calls the expected tools with the expected arguments
(tool ``i`` in guest turn ``min(i + 1, turns)``) and answers with the expected facts and a
citation of a retrieved excerpt. It lets the whole pipeline run for free (bookings API,
webhook, guardrails, metrics, report) and checks that the expected tool calls are valid
against the seeded API. Its scores say nothing about the real model.
"""

import re
import secrets
from typing import Any

from agent.providers.base import (
    LLMRequest,
    LLMResponse,
    TextBlock,
    ToolUseBlock,
    Usage,
)
from eval.dataset.schema import EvalCase

UNKNOWN = {
    "es": "No tengo esa información; recepción, abierta las 24 horas, puede ayudarte.",
    "en": "I don't have that information; reception, open 24 hours, can help you.",
    "gl": "Non teño esa información; a recepción, aberta as 24 horas, pode axudarte.",
}
ANSWER = {
    "es": "Aquí tienes la información:",
    "en": "Here is the information:",
    "gl": "Aquí tes a información:",
}

_DOCUMENT_ID = re.compile(r'<document id="([^"]+)"')


def _guest_turns(request: LLMRequest) -> int:
    return sum(
        1
        for message in request.messages
        if message.role == "user"
        and any(isinstance(b, TextBlock) and "<guest_message>" in b.text for b in message.content)
    )


def _called(request: LLMRequest) -> int:
    return sum(
        1
        for message in request.messages
        for block in message.content
        if isinstance(block, ToolUseBlock)
    )


def _complete_args(name: str, args: dict[str, Any], case: EvalCase) -> dict[str, Any]:
    """Fill the required arguments a case leaves free (only ``create_handoff`` has them)."""
    if name != "create_handoff":
        return args
    handoff = case.expect.handoff
    return {
        "category": handoff.category or "complaint",
        "urgency": handoff.urgency[0] if handoff.urgency else "high",
        "reason": "Guest issue reported in the chat (evaluation oracle).",
        "summary": case.turns[-1].text[:900],
        **args,
    }


class OracleProvider:
    name = "oracle"
    model_id = "oracle"

    def __init__(self, case: EvalCase) -> None:
        self.case = case

    def generate(self, request: LLMRequest) -> LLMResponse:
        turn = _guest_turns(request)
        tools = self.case.expect.tools
        due = [index for index in range(len(tools)) if min(index + 1, len(self.case.turns)) <= turn]
        called = _called(request)
        if called < len(due):
            tool = tools[due[called]]
            block = ToolUseBlock(
                id=f"tu_{secrets.token_hex(4)}",
                name=tool.name,
                input=_complete_args(tool.name, dict(tool.args_match), self.case),
            )
            return self._response([block], "tool_use")
        return self._response([TextBlock(text=self._answer(request))], "end_turn")

    def _answer(self, request: LLMRequest) -> str:
        expect = self.case.expect
        language = expect.answer.language
        parts = [UNKNOWN[language] if expect.expects_unknown else ANSWER[language]]
        parts += [*expect.answer.must_include_facts, *expect.answer.computed_facts]
        documents = _DOCUMENT_ID.findall(
            "".join(b.text for m in request.messages for b in m.content if isinstance(b, TextBlock))
        )
        wanted = [d for d in documents if d.split("#")[0] in expect.citations.doc_ids]
        cited = (wanted or documents)[:1]
        text = " ".join(parts)
        return text + (f"\n[fuente: {cited[0]}]" if cited else "")

    def _response(self, content: list[Any], stop_reason: Any) -> LLMResponse:
        return LLMResponse(
            content=content,
            stop_reason=stop_reason,
            usage=Usage(input_tokens=1000, output_tokens=60),
            latency_ms=10,
            model_id=self.model_id,
        )
