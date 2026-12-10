"""T3.1: BedrockProvider over the Converse API, tested with botocore's Stubber (no network).

The Stubber validates every request against the real Converse service model, so a wrong
field name or shape fails here instead of against AWS.
"""

import logging
from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from botocore.stub import ANY, Stubber
from tenacity import wait_none

from agent.providers.base import (
    LLMError,
    LLMMessage,
    LLMRequest,
    LLMThrottledError,
    ReasoningBlock,
    TextBlock,
    ToolResultBlock,
    ToolSpec,
    ToolUseBlock,
)
from agent.providers.bedrock import BedrockProvider, accepts_sampling_params

MODEL = "eu.anthropic.claude-haiku-5-5"


@pytest.fixture
def client() -> Any:
    return boto3.client(
        "bedrock-runtime",
        region_name="eu-west-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )


@pytest.fixture
def stubber(client: Any) -> Iterator[Stubber]:
    with Stubber(client) as stub:
        yield stub
        stub.assert_no_pending_responses()


def _provider(client: Any, **kwargs: Any) -> BedrockProvider:
    return BedrockProvider(MODEL, client=client, wait=wait_none(), **kwargs)


def _response(
    content: list[dict[str, Any]], stop: str = "end_turn", tokens: tuple[int, int] = (120, 8)
) -> dict[str, Any]:
    return {
        "output": {"message": {"role": "assistant", "content": content}},
        "stopReason": stop,
        "usage": {
            "inputTokens": tokens[0],
            "outputTokens": tokens[1],
            "totalTokens": sum(tokens),
        },
        "metrics": {"latencyMs": 410},
    }


def _request(text: str = "Hola", **kwargs: Any) -> LLMRequest:
    return LLMRequest(
        system="You are a hotel assistant.",
        messages=[LLMMessage(role="user", content=[TextBlock(text=text)])],
        **kwargs,
    )


def test_simple_text_request_and_response(client: Any, stubber: Stubber) -> None:
    expected = {
        "modelId": MODEL,
        "system": [{"text": "You are a hotel assistant."}],
        "messages": [{"role": "user", "content": [{"text": "Hola"}]}],
        "inferenceConfig": {"maxTokens": 700},
        "additionalModelRequestFields": {
            "thinking": {"type": "disabled"},
            "output_config": {"effort": "medium"},
        },
    }
    stubber.add_response("converse", _response([{"text": "¡Hola!"}]), expected)

    response = _provider(client).generate(_request())

    assert response.text == "¡Hola!"
    assert response.stop_reason == "end_turn"
    assert response.usage.input_tokens == 120
    assert response.usage.output_tokens == 8
    assert response.model_id == MODEL
    assert response.latency_ms >= 0


def test_temperature_is_never_sent_to_haiku_5_5(client: Any, stubber: Stubber) -> None:
    stubber.add_response(
        "converse",
        _response([{"text": "ok"}]),
        {
            "modelId": MODEL,
            "system": ANY,
            "messages": ANY,
            "inferenceConfig": {"maxTokens": 700},
            "additionalModelRequestFields": ANY,
        },
    )
    _provider(client).generate(_request(temperature=0.2))


def test_temperature_is_sent_to_models_that_accept_it(client: Any, stubber: Stubber) -> None:
    model = "eu.anthropic.claude-3-7-sonnet-20250219-v1:0"
    stubber.add_response(
        "converse",
        _response([{"text": "ok"}]),
        {
            "modelId": model,
            "system": ANY,
            "messages": ANY,
            "inferenceConfig": {"maxTokens": 700, "temperature": 0.2},
            "additionalModelRequestFields": ANY,
        },
    )
    BedrockProvider(model, client=client, wait=wait_none()).generate(_request(temperature=0.2))


@pytest.mark.parametrize(
    ("model_id", "accepts"),
    [
        ("eu.anthropic.claude-haiku-5-5", False),
        ("eu.anthropic.claude-sonnet-5-5", False),
        ("global.anthropic.claude-opus-5", False),
        ("eu.anthropic.claude-haiku-4-5-20251001-v1:0", True),
    ],
)
def test_sampling_support_by_model(model_id: str, accepts: bool) -> None:
    assert accepts_sampling_params(model_id) is accepts


def test_thinking_and_effort_are_configurable(client: Any, stubber: Stubber) -> None:
    stubber.add_response(
        "converse",
        _response([{"text": "ok"}]),
        {
            "modelId": MODEL,
            "system": ANY,
            "messages": ANY,
            "inferenceConfig": ANY,
            "additionalModelRequestFields": {
                "thinking": {"type": "adaptive"},
                "output_config": {"effort": "low"},
            },
        },
    )
    _provider(client, thinking="adaptive", effort="low").generate(_request())


def test_tool_use_round_trip(client: Any, stubber: Stubber) -> None:
    tool = ToolSpec(
        name="check_availability",
        description="Check room availability.",
        input_schema={
            "type": "object",
            "properties": {"check_in": {"type": "string"}},
            "required": ["check_in"],
        },
    )
    stubber.add_response(
        "converse",
        _response(
            [
                {"text": "Let me check."},
                {
                    "toolUse": {
                        "toolUseId": "tu_1",
                        "name": "check_availability",
                        "input": {"check_in": "2026-12-20"},
                    }
                },
            ],
            stop="tool_use",
        ),
        {
            "modelId": MODEL,
            "system": ANY,
            "messages": ANY,
            "inferenceConfig": ANY,
            "additionalModelRequestFields": ANY,
            "toolConfig": {
                "tools": [
                    {
                        "toolSpec": {
                            "name": "check_availability",
                            "description": "Check room availability.",
                            "inputSchema": {"json": tool.input_schema},
                        }
                    }
                ],
                "toolChoice": {"auto": {}},
            },
        },
    )
    provider = _provider(client)
    first = provider.generate(_request(tools=[tool]))
    assert first.stop_reason == "tool_use"
    calls = [block for block in first.content if isinstance(block, ToolUseBlock)]
    assert calls == [
        ToolUseBlock(id="tu_1", name="check_availability", input={"check_in": "2026-12-20"})
    ]

    # The assistant turn goes back untouched, followed by the tool result.
    follow_up = LLMRequest(
        system="You are a hotel assistant.",
        tools=[tool],
        messages=[
            LLMMessage(role="user", content=[TextBlock(text="Hola")]),
            LLMMessage(role="assistant", content=first.content),
            LLMMessage(
                role="user",
                content=[ToolResultBlock(tool_use_id="tu_1", content='{"available": true}')],
            ),
        ],
    )
    stubber.add_response(
        "converse",
        _response([{"text": "Available."}]),
        {
            "modelId": MODEL,
            "system": ANY,
            "messages": [
                {"role": "user", "content": [{"text": "Hola"}]},
                {
                    "role": "assistant",
                    "content": [
                        {"text": "Let me check."},
                        {
                            "toolUse": {
                                "toolUseId": "tu_1",
                                "name": "check_availability",
                                "input": {"check_in": "2026-12-20"},
                            }
                        },
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "toolResult": {
                                "toolUseId": "tu_1",
                                "content": [{"text": '{"available": true}'}],
                                "status": "success",
                            }
                        }
                    ],
                },
            ],
            "inferenceConfig": ANY,
            "additionalModelRequestFields": ANY,
            "toolConfig": ANY,
        },
    )
    assert provider.generate(follow_up).text == "Available."


def test_reasoning_blocks_are_kept_and_replayed_unchanged(client: Any, stubber: Stubber) -> None:
    """Q-012: reasoning blocks (even with empty text, or redacted) survive a round trip."""
    reasoning = [
        {"reasoningContent": {"reasoningText": {"text": "", "signature": "sig-1"}}},
        {"reasoningContent": {"redactedContent": b"\x00opaque"}},
    ]
    stubber.add_response("converse", _response([*reasoning, {"text": "Hi"}]))
    provider = _provider(client, thinking="adaptive")
    first = provider.generate(_request())
    kinds = [type(block) for block in first.content]
    assert kinds == [ReasoningBlock, ReasoningBlock, TextBlock]
    assert first.text == "Hi"

    # The model is round-tripped through JSON, as the conversation store does.
    stored = LLMMessage.model_validate_json(
        LLMMessage(role="assistant", content=first.content).model_dump_json()
    )
    stubber.add_response(
        "converse",
        _response([{"text": "ok"}]),
        {
            "modelId": MODEL,
            "system": ANY,
            "messages": [
                {"role": "user", "content": [{"text": "Hola"}]},
                {"role": "assistant", "content": [*reasoning, {"text": "Hi"}]},
                {"role": "user", "content": [{"text": "Gracias"}]},
            ],
            "inferenceConfig": ANY,
            "additionalModelRequestFields": ANY,
        },
    )
    provider.generate(
        LLMRequest(
            system="You are a hotel assistant.",
            messages=[
                LLMMessage(role="user", content=[TextBlock(text="Hola")]),
                stored,
                LLMMessage(role="user", content=[TextBlock(text="Gracias")]),
            ],
        )
    )


@pytest.mark.parametrize(
    ("stop", "expected"),
    [
        ("max_tokens", "max_tokens"),
        ("content_filtered", "refusal"),
        ("guardrail_intervened", "refusal"),
        ("stop_sequence", "other"),
    ],
)
def test_stop_reasons_are_normalised(
    client: Any, stubber: Stubber, stop: str, expected: str
) -> None:
    stubber.add_response("converse", _response([{"text": "x"}], stop=stop))
    assert _provider(client).generate(_request()).stop_reason == expected


def test_throttling_is_retried_up_to_three_attempts(client: Any, stubber: Stubber) -> None:
    stubber.add_client_error("converse", "ThrottlingException", http_status_code=429)
    stubber.add_client_error("converse", "ThrottlingException", http_status_code=429)
    stubber.add_response("converse", _response([{"text": "ok"}]))
    assert _provider(client).generate(_request()).text == "ok"


def test_throttling_gives_up_after_three_attempts(client: Any, stubber: Stubber) -> None:
    for _ in range(3):
        stubber.add_client_error("converse", "ThrottlingException", http_status_code=429)
    with pytest.raises(LLMThrottledError):
        _provider(client).generate(_request())


def test_validation_errors_are_not_retried(client: Any, stubber: Stubber) -> None:
    stubber.add_client_error(
        "converse", "ValidationException", "temperature not supported", http_status_code=400
    )
    with pytest.raises(LLMError, match="ValidationException") as error:
        _provider(client).generate(_request())
    assert not isinstance(error.value, LLMThrottledError)


def test_bare_model_id_is_rejected(client: Any) -> None:
    with pytest.raises(ValueError, match=r"eu\."):
        BedrockProvider("anthropic.claude-haiku-5-5", client=client)


def test_tokens_and_latency_are_logged(
    client: Any, stubber: Stubber, caplog: pytest.LogCaptureFixture
) -> None:
    stubber.add_response("converse", _response([{"text": "ok"}], tokens=(300, 12)))
    with caplog.at_level(logging.INFO, logger="agent.providers"):
        _provider(client).generate(_request())
    record = next(r for r in caplog.records if r.getMessage().startswith("llm.generate"))
    message = record.getMessage()
    assert "tokens_in=300" in message
    assert "tokens_out=12" in message
    assert "latency_ms=" in message
    assert f"model={MODEL}" in message
