"""OpenAI Chat Completions adapter with tools (docs/spec.md 5.1).

Tested only against a simulated HTTP backend (contract tests), never live. The same mapping
serves Azure OpenAI (:mod:`agent.providers.azure_openai`) and xAI (:mod:`agent.providers.xai`);
only the client differs.

Mapping to the provider-neutral contract:
- ``system`` becomes the first ``system`` message.
- ``tool_use`` blocks become ``tool_calls``; ``tool_result`` blocks become ``tool`` messages.
- ``reasoning`` blocks belong to Bedrock and are left out; so is xAI's ``reasoning_content``.
- ``reasoning_effort`` goes only to OpenAI and only when configured (OPENAI_REASONING_EFFORT):
  gpt-6-luna accepts function tools in Chat Completions only with ``none``.
- A message with ``tool_calls`` is ``tool_use`` whatever its ``finish_reason``: xAI documents
  only ``stop``, ``length`` and ``end_turn`` and may finish a tool call with ``stop``.
"""

import json
import logging
import time
from typing import Any

import openai

from agent.providers.base import (
    ContentBlock,
    LLMError,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMThrottledError,
    StopReason,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    Usage,
)

logger = logging.getLogger("agent.providers.openai")

# The SDK retries 429 and 5xx itself: 2 retries keep the limit at 3 attempts, as Bedrock.
MAX_RETRIES = 2
_FINISH_REASONS: dict[str, StopReason] = {
    "stop": "end_turn",
    "end_turn": "end_turn",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "length": "max_tokens",
    "content_filter": "refusal",
}


class ChatCompletionsProvider:
    """Shared Chat Completions logic; subclasses only build the client."""

    name = "chat_completions"

    def __init__(self, model_id: str, client: openai.OpenAI) -> None:
        self.model_id = model_id
        self._client = client

    def generate(self, request: LLMRequest) -> LLMResponse:
        kwargs = self._chat_kwargs(request)
        started = time.perf_counter()
        try:
            completion = self._client.chat.completions.create(**kwargs)
        except openai.RateLimitError as error:
            raise LLMThrottledError(
                f"{self.name} rate limited: {error.message}", provider=self.name
            ) from error
        except openai.APIStatusError as error:
            refusal = self._refusal(error)
            if refusal is not None:
                return self._refusal_response(refusal, started, request)
            raise LLMError(
                f"{self.name} HTTP {error.status_code}: {error.message}",
                provider=self.name,
                retryable=error.status_code >= 500,
            ) from error
        except openai.APIError as error:
            raise LLMError(
                f"{self.name} call failed: {error}", provider=self.name, retryable=True
            ) from error
        latency_ms = round((time.perf_counter() - started) * 1000)
        response = self._parse(completion, latency_ms)
        logger.info(
            "llm.generate provider=%s model=%s stop_reason=%s tokens_in=%d tokens_out=%d "
            "latency_ms=%d trace_id=%s",
            self.name,
            self.model_id,
            response.stop_reason,
            response.usage.input_tokens,
            response.usage.output_tokens,
            response.latency_ms,
            request.metadata.get("trace_id", "-"),
        )
        return response

    def _refusal(self, error: openai.APIStatusError) -> str | None:
        """The refusal text when an HTTP error is really a safety refusal; None otherwise."""
        return None

    def _refusal_response(self, text: str, started: float, request: LLMRequest) -> LLMResponse:
        latency_ms = round((time.perf_counter() - started) * 1000)
        logger.info(
            "llm.generate provider=%s model=%s stop_reason=refusal latency_ms=%d trace_id=%s",
            self.name,
            self.model_id,
            latency_ms,
            request.metadata.get("trace_id", "-"),
        )
        return LLMResponse(
            content=[TextBlock(text=text)],
            stop_reason="refusal",
            usage=Usage(),
            latency_ms=latency_ms,
            model_id=self.model_id,
        )

    def _chat_kwargs(self, request: LLMRequest) -> dict[str, Any]:
        messages: list[dict[str, Any]] = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        for message in request.messages:
            messages.extend(_to_chat_messages(message))
        kwargs: dict[str, Any] = {
            "model": self.model_id,
            "messages": messages,
            "max_completion_tokens": request.max_tokens,
        }
        if request.temperature is not None:
            kwargs["temperature"] = request.temperature
        if request.tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.input_schema,
                    },
                }
                for tool in request.tools
            ]
            kwargs["tool_choice"] = "auto"
        return kwargs

    def _parse(self, completion: Any, latency_ms: int) -> LLMResponse:
        choice = completion.choices[0]
        message = choice.message
        content: list[ContentBlock] = []
        stop_reason = _FINISH_REASONS.get(str(choice.finish_reason), "other")
        if getattr(message, "refusal", None):
            content.append(TextBlock(text=message.refusal))
            stop_reason = "refusal"
        elif message.content:
            content.append(TextBlock(text=message.content))
        if message.tool_calls and stop_reason != "refusal":
            stop_reason = "tool_use"
        for call in message.tool_calls or []:
            content.append(
                ToolUseBlock(
                    id=call.id,
                    name=call.function.name,
                    input=json.loads(call.function.arguments or "{}"),
                )
            )
        usage = completion.usage
        return LLMResponse(
            content=content,
            stop_reason=stop_reason,
            usage=Usage(
                input_tokens=usage.prompt_tokens if usage else 0,
                output_tokens=usage.completion_tokens if usage else 0,
            ),
            latency_ms=latency_ms,
            model_id=self.model_id,
        )


def _to_chat_messages(message: LLMMessage) -> list[dict[str, Any]]:
    """One neutral message may become several chat messages (tool results go first)."""
    texts = [block.text for block in message.content if isinstance(block, TextBlock)]
    if message.role == "assistant":
        calls = [block for block in message.content if isinstance(block, ToolUseBlock)]
        assistant: dict[str, Any] = {"role": "assistant", "content": "".join(texts) or None}
        if calls:
            assistant["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.input)},
                }
                for call in calls
            ]
        return [assistant]
    chat: list[dict[str, Any]] = [
        {"role": "tool", "tool_call_id": block.tool_use_id, "content": block.content}
        for block in message.content
        if isinstance(block, ToolResultBlock)
    ]
    if texts:
        chat.append({"role": "user", "content": "\n\n".join(texts)})
    return chat


class OpenAIProvider(ChatCompletionsProvider):
    name = "openai"

    def __init__(
        self,
        model_id: str,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        client: openai.OpenAI | None = None,
        reasoning_effort: str | None = None,
    ) -> None:
        super().__init__(
            model_id,
            client or openai.OpenAI(api_key=api_key, base_url=base_url, max_retries=MAX_RETRIES),
        )
        self.reasoning_effort = reasoning_effort

    def _chat_kwargs(self, request: LLMRequest) -> dict[str, Any]:
        kwargs = super()._chat_kwargs(request)
        if self.reasoning_effort is not None:
            kwargs["reasoning_effort"] = self.reasoning_effort
        return kwargs
