"""Claude on Amazon Bedrock through the Converse API (docs/decisions.md D-003 and D-011).

Rules from docs/open_questions.md Q-010 and Q-012:
- The model is always called through an EU inference profile (``eu.``), never the bare id.
- Thinking and effort go in ``additionalModelRequestFields``; the agent runs with thinking
  ``disabled`` (valid only with effort low, medium or high).
- Claude 5 models reject ``temperature``, ``top_p`` and ``top_k``: they are never sent to them.
- Reasoning blocks are converted to an opaque :class:`ReasoningBlock` and sent back unchanged.
"""

import base64
import logging
import re
import time
from typing import TYPE_CHECKING, Any, Literal

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)
from tenacity.wait import wait_base

from agent.providers.base import (
    ContentBlock,
    LLMError,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMThrottledError,
    ReasoningBlock,
    StopReason,
    TextBlock,
    ToolResultBlock,
    ToolSpec,
    ToolUseBlock,
    Usage,
)

if TYPE_CHECKING:
    from mypy_boto3_bedrock_runtime import BedrockRuntimeClient

logger = logging.getLogger("agent.providers.bedrock")

EU_PROFILE_PREFIX = "eu."
MAX_ATTEMPTS = 3
ThinkingMode = Literal["disabled", "adaptive"]
Effort = Literal["low", "medium", "high"]

# Errors that mean "try again later". Anything else (validation, access) fails at once.
_RETRYABLE_CODES = frozenset(
    {
        "ThrottlingException",
        "TooManyRequestsException",
        "ServiceUnavailableException",
        "ModelNotReadyException",
    }
)
_STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "end_turn",
    "tool_use": "tool_use",
    "max_tokens": "max_tokens",
    "model_context_window_exceeded": "max_tokens",
    "content_filtered": "refusal",
    "guardrail_intervened": "refusal",
    "refusal": "refusal",
}
# Claude 5 family: non-default sampling parameters return 400 (Q-012).
_NO_SAMPLING = re.compile(r"anthropic\.claude-(haiku|sonnet|opus|fable|mythos)-5")


def accepts_sampling_params(model_id: str) -> bool:
    """Whether the model accepts ``temperature`` (Claude 5 models do not)."""
    return _NO_SAMPLING.search(model_id) is None


def _error_code(error: BaseException) -> str:
    if isinstance(error, ClientError):
        return str(error.response.get("Error", {}).get("Code", "unknown"))
    return type(error).__name__


def _is_retryable(error: BaseException) -> bool:
    return isinstance(error, ClientError) and _error_code(error) in _RETRYABLE_CODES


class BedrockProvider:
    name = "bedrock"

    def __init__(
        self,
        model_id: str,
        region: str | None = None,
        *,
        thinking: ThinkingMode = "disabled",
        effort: Effort = "medium",
        client: "BedrockRuntimeClient | Any | None" = None,
        profile: str | None = None,
        max_attempts: int = MAX_ATTEMPTS,
        wait: wait_base | None = None,
    ) -> None:
        if not model_id.startswith(EU_PROFILE_PREFIX):
            raise ValueError(
                f"Bedrock model must be an EU inference profile starting with "
                f"{EU_PROFILE_PREFIX!r}, not {model_id!r} (docs/open_questions.md Q-010)"
            )
        self.model_id = model_id
        self.thinking = thinking
        self.effort = effort
        self.max_attempts = max_attempts
        self._wait = wait or wait_exponential_jitter(initial=1, max=8)
        if client is None:
            session = boto3.Session(profile_name=profile, region_name=region)
            # botocore retries are off: tenacity owns the retry policy and its limit.
            client = session.client(
                "bedrock-runtime", config=Config(retries={"total_max_attempts": 1})
            )
        self._client = client

    def generate(self, request: LLMRequest) -> LLMResponse:
        kwargs = self._converse_kwargs(request)
        started = time.perf_counter()
        try:
            raw = self._call_with_retries(kwargs)
        except ClientError as error:
            code = _error_code(error)
            message = error.response.get("Error", {}).get("Message", "")
            if code in _RETRYABLE_CODES:
                raise LLMThrottledError(
                    f"Bedrock {code} after {self.max_attempts} attempts", provider=self.name
                ) from error
            raise LLMError(f"Bedrock {code}: {message}", provider=self.name) from error
        except BotoCoreError as error:
            raise LLMError(f"Bedrock call failed: {error}", provider=self.name) from error
        latency_ms = round((time.perf_counter() - started) * 1000)
        response = self._parse(raw, latency_ms)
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

    def _call_with_retries(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        retrying = Retrying(
            stop=stop_after_attempt(self.max_attempts),
            wait=self._wait,
            retry=retry_if_exception(_is_retryable),
            before_sleep=self._log_retry,
            reraise=True,
        )

        def call() -> dict[str, Any]:
            return dict(self._client.converse(**kwargs))

        return retrying(call)

    def _log_retry(self, state: RetryCallState) -> None:
        error = state.outcome.exception() if state.outcome else None
        logger.warning(
            "llm.retry provider=%s attempt=%d error=%s",
            self.name,
            state.attempt_number,
            _error_code(error) if error else "-",
        )

    # --- Request -------------------------------------------------------------------------

    def _converse_kwargs(self, request: LLMRequest) -> dict[str, Any]:
        inference: dict[str, Any] = {"maxTokens": request.max_tokens}
        if request.temperature is not None and accepts_sampling_params(self.model_id):
            inference["temperature"] = request.temperature
        kwargs: dict[str, Any] = {
            "modelId": self.model_id,
            "messages": [_message_to_converse(message) for message in request.messages],
            "inferenceConfig": inference,
            "additionalModelRequestFields": {
                "thinking": {"type": self.thinking},
                "output_config": {"effort": self.effort},
            },
        }
        if request.system:
            kwargs["system"] = [{"text": request.system}]
        if request.tools:
            kwargs["toolConfig"] = {
                "tools": [_tool_to_converse(tool) for tool in request.tools],
                "toolChoice": {"auto": {}},
            }
        return kwargs

    # --- Response ------------------------------------------------------------------------

    def _parse(self, raw: dict[str, Any], latency_ms: int) -> LLMResponse:
        blocks = raw.get("output", {}).get("message", {}).get("content", [])
        usage = raw.get("usage", {})
        return LLMResponse(
            content=[block for raw_block in blocks if (block := _block_from_converse(raw_block))],
            stop_reason=_STOP_REASONS.get(str(raw.get("stopReason")), "other"),
            usage=Usage(
                input_tokens=int(usage.get("inputTokens", 0)),
                output_tokens=int(usage.get("outputTokens", 0)),
            ),
            latency_ms=latency_ms,
            model_id=self.model_id,
        )


def _tool_to_converse(tool: ToolSpec) -> dict[str, Any]:
    return {
        "toolSpec": {
            "name": tool.name,
            "description": tool.description,
            "inputSchema": {"json": tool.input_schema},
        }
    }


def _message_to_converse(message: LLMMessage) -> dict[str, Any]:
    return {"role": message.role, "content": [_block_to_converse(b) for b in message.content]}


def _block_to_converse(block: ContentBlock) -> dict[str, Any]:
    if isinstance(block, TextBlock):
        return {"text": block.text}
    if isinstance(block, ToolUseBlock):
        return {"toolUse": {"toolUseId": block.id, "name": block.name, "input": block.input}}
    if isinstance(block, ToolResultBlock):
        return {
            "toolResult": {
                "toolUseId": block.tool_use_id,
                "content": [{"text": block.content}],
                "status": "error" if block.is_error else "success",
            }
        }
    if block.redacted is not None:
        return {"reasoningContent": {"redactedContent": base64.b64decode(block.redacted)}}
    reasoning_text: dict[str, Any] = {"text": block.text}
    if block.signature is not None:
        reasoning_text["signature"] = block.signature
    return {"reasoningContent": {"reasoningText": reasoning_text}}


def _block_from_converse(raw: dict[str, Any]) -> ContentBlock | None:
    if "text" in raw:
        return TextBlock(text=raw["text"])
    if "toolUse" in raw:
        use = raw["toolUse"]
        return ToolUseBlock(id=use["toolUseId"], name=use["name"], input=use.get("input") or {})
    if "reasoningContent" in raw:
        reasoning = raw["reasoningContent"]
        if "redactedContent" in reasoning:
            encoded = base64.b64encode(reasoning["redactedContent"]).decode("ascii")
            return ReasoningBlock(redacted=encoded)
        text = reasoning.get("reasoningText", {})
        return ReasoningBlock(text=text.get("text", ""), signature=text.get("signature"))
    logger.warning("llm.unknown_block provider=bedrock keys=%s", sorted(raw))
    return None
