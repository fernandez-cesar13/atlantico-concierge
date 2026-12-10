"""Acceptance tests for T0.3: scripts/check_env.py (variables and a minimal Bedrock call)."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx2
import openai
import pytest
from botocore.exceptions import ClientError, NoCredentialsError, ProfileNotFound

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_env.py"

BASE_ENV = {
    "LLM_PROVIDER": "bedrock",
    "EMBEDDING_PROVIDER": "bedrock",
    "AWS_REGION": "eu-west-1",
    "AWS_PROFILE": "hotel-demo",
    "BEDROCK_MODEL_ID": "eu.anthropic.claude-haiku-5-5",
    "BEDROCK_EMBEDDING_MODEL_ID": "amazon.titan-embed-text-v2:0",
}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_env", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_env"] = module
    spec.loader.exec_module(module)
    return module


check_env = _load()


class StubClient:
    """Stands in for the bedrock-runtime client: returns a reply or raises an error."""

    def __init__(self, reply: str = "ok", error: Exception | None = None) -> None:
        self.reply = reply
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return {
            "output": {"message": {"role": "assistant", "content": [{"text": self.reply}]}},
            "stopReason": "end_turn",
            "usage": {"inputTokens": 14, "outputTokens": 2, "totalTokens": 16},
            "metrics": {"latencyMs": 321},
        }


def _client_error(code: str, message: str = "boom") -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message}}, "Converse")


def _run(
    capsys: pytest.CaptureFixture[str],
    env: dict[str, str],
    args: list[str],
    client: StubClient | None = None,
) -> tuple[int, str]:
    code = check_env.main(args, env=env, client_factory=lambda region, profile: client)
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def test_complete_environment_passes(capsys: pytest.CaptureFixture[str]) -> None:
    code, output = _run(capsys, BASE_ENV, [])
    assert code == 0
    assert "eu.anthropic.claude-haiku-5-5" in output


def test_missing_variables_are_listed(capsys: pytest.CaptureFixture[str]) -> None:
    env = {key: value for key, value in BASE_ENV.items() if key != "AWS_REGION"}
    code, output = _run(capsys, env, [])
    assert code == 1
    assert "AWS_REGION" in output
    assert ".env.example" in output


def test_model_id_without_eu_profile_is_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    env = BASE_ENV | {"BEDROCK_MODEL_ID": "anthropic.claude-haiku-5-5"}
    code, output = _run(capsys, env, [])
    assert code == 1
    assert "eu." in output


def test_openai_provider_needs_its_own_variables(capsys: pytest.CaptureFixture[str]) -> None:
    env = BASE_ENV | {"LLM_PROVIDER": "openai"}
    code, output = _run(capsys, env, [])
    assert code == 1
    assert "OPENAI_API_KEY" in output
    assert "OPENAI_MODEL" in output


def test_unknown_provider_is_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    code, output = _run(capsys, BASE_ENV | {"LLM_PROVIDER": "watson"}, [])
    assert code == 1
    assert "LLM_PROVIDER" in output


def test_check_bedrock_prints_model_region_and_reply(capsys: pytest.CaptureFixture[str]) -> None:
    client = StubClient(reply="ok")
    code, output = _run(capsys, BASE_ENV, ["--check-bedrock"], client)
    assert code == 0
    assert "eu.anthropic.claude-haiku-5-5" in output
    assert "eu-west-1" in output
    assert "reply: ok" in output
    request = client.calls[0]
    assert request["modelId"] == "eu.anthropic.claude-haiku-5-5"
    # Q-012: thinking disabled and no sampling parameters for Haiku 5.5.
    assert request["additionalModelRequestFields"]["thinking"] == {"type": "disabled"}
    assert "temperature" not in request["inferenceConfig"]


@pytest.mark.parametrize(
    ("error", "hint"),
    [
        (NoCredentialsError(), "aws sso login"),
        (ProfileNotFound(profile="hotel-demo"), "AWS_PROFILE"),
        (_client_error("AccessDeniedException"), "bedrock:InvokeModel"),
        (_client_error("UnrecognizedClientException"), "credentials"),
        (_client_error("ExpiredTokenException"), "aws sso login"),
        (_client_error("ValidationException", "invalid model identifier"), "BEDROCK_MODEL_ID"),
        (_client_error("ResourceNotFoundException"), "AWS_REGION"),
    ],
)
def test_check_bedrock_errors_are_actionable(
    capsys: pytest.CaptureFixture[str], error: Exception, hint: str
) -> None:
    code, output = _run(capsys, BASE_ENV, ["--check-bedrock"], StubClient(error=error))
    assert code == 2
    assert "Bedrock check failed" in output
    assert hint in output
    assert "Traceback" not in output


def test_check_bedrock_does_not_call_aws_when_variables_are_missing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = StubClient()
    env = {key: value for key, value in BASE_ENV.items() if key != "BEDROCK_MODEL_ID"}
    code, _ = _run(capsys, env, ["--check-bedrock"], client)
    assert code == 1
    assert client.calls == []


# --- xAI (Grok) without AWS -----------------------------------------------------------------

XAI_ENV = {
    "LLM_PROVIDER": "xai",
    "EMBEDDING_PROVIDER": "xai",
    "XAI_API_KEY": "xai-test",
    "XAI_EMBEDDING_MODEL": "grok-embed-test",
    "EMBEDDING_DIMENSION": "4",
}


def _xai_client(calls: list[str], *, fail: bool = False) -> Any:
    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(f"{request.method} {request.url.path}")
        if fail:
            return httpx2.Response(401, json={"error": {"message": "invalid api key"}})
        if request.url.path.endswith("/embedding-models"):
            return httpx2.Response(
                200, json={"models": [{"id": "grok-embed-test", "object": "model"}]}
            )
        if request.url.path.endswith("/embeddings"):
            return httpx2.Response(
                200,
                json={
                    "object": "list",
                    "model": "grok-embed-test",
                    "data": [{"object": "embedding", "index": 0, "embedding": [0.5] * 4}],
                    "usage": {"prompt_tokens": 1, "total_tokens": 1},
                },
            )
        return httpx2.Response(
            200,
            json={
                "id": "c1",
                "object": "chat.completion",
                "created": 0,
                "model": "grok-4.7",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "ok"},
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 1, "total_tokens": 13},
            },
        )

    return openai.OpenAI(
        api_key="xai-test",
        base_url="https://api.x.ai/v1",
        max_retries=0,
        http_client=openai.DefaultHttpx2Client(transport=httpx2.MockTransport(handler)),
    )


def test_xai_environment_needs_no_aws(capsys: pytest.CaptureFixture[str]) -> None:
    code, output = _run(capsys, XAI_ENV, [])
    assert code == 0
    assert "LLM_PROVIDER=xai" in output


def test_xai_providers_need_the_key_and_the_embedding_model(
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = {"LLM_PROVIDER": "xai", "EMBEDDING_PROVIDER": "xai"}
    code, output = _run(capsys, env, [])
    assert code == 1
    assert "XAI_API_KEY" in output
    assert "XAI_EMBEDDING_MODEL" in output
    assert "AWS_REGION" not in output


def test_check_xai_lists_embedding_models_and_makes_two_minimal_calls(
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[str] = []
    code = check_env.main(["--check-xai"], env=XAI_ENV, xai_client=_xai_client(calls))
    output = capsys.readouterr().out
    assert code == 0
    assert calls == [
        "GET /v1/embedding-models",
        "POST /v1/chat/completions",
        "POST /v1/embeddings",
    ]
    assert "grok-embed-test" in output
    assert "model: grok-4.7" in output
    assert "reply: ok" in output
    assert "embedding dimension: 4" in output


def test_check_xai_failure_is_exit_code_2(capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[str] = []
    code = check_env.main(["--check-xai"], env=XAI_ENV, xai_client=_xai_client(calls, fail=True))
    output = capsys.readouterr().err
    assert code == 2
    assert "401" in output
    assert "XAI_API_KEY" in output


def test_check_xai_needs_the_key_even_with_bedrock_providers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, output = _run(capsys, BASE_ENV | {"XAI_API_KEY": ""}, ["--check-xai"])
    assert code == 1
    assert "XAI_API_KEY is not set" in output


def test_openai_embeddings_need_only_the_openai_key(capsys: pytest.CaptureFixture[str]) -> None:
    env = {"LLM_PROVIDER": "xai", "EMBEDDING_PROVIDER": "openai", "XAI_API_KEY": "x"}
    code, output = _run(capsys, env, [])
    assert code == 1
    assert "OPENAI_API_KEY is not set" in output
    assert "OPENAI_MODEL" not in output
    code, _ = _run(capsys, env | {"OPENAI_API_KEY": "sk-test"}, [])
    assert code == 0
