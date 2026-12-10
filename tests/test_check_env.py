"""Acceptance tests for T0.3: scripts/check_env.py (variables and a minimal Bedrock call)."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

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
