"""T3.1: FakeProvider (cassettes by request hash), RecordingProvider and the LLM factory."""

import json
from pathlib import Path

import pytest

from agent.providers.azure_openai import AzureOpenAIProvider
from agent.providers.base import (
    LLMError,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    TextBlock,
    Usage,
)
from agent.providers.bedrock import BedrockProvider
from agent.providers.factory import get_llm_provider
from agent.providers.fake import CassetteNotFoundError, FakeProvider, request_hash
from agent.providers.openai_provider import OpenAIProvider
from agent.providers.recording import RecordingProvider
from agent.providers.xai import XAIProvider
from agent.settings import ConfigurationError, Settings


def _request(text: str = "Hola", **metadata: str) -> LLMRequest:
    return LLMRequest(
        system="You are a hotel assistant.",
        messages=[LLMMessage(role="user", content=[TextBlock(text=text)])],
        metadata=dict(metadata),
    )


class EchoProvider:
    """A live provider stand-in that answers with the last user text."""

    name = "echo"
    model_id = "echo-1"

    def __init__(self) -> None:
        self.calls = 0

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        last = request.messages[-1].content[-1]
        assert isinstance(last, TextBlock)
        return LLMResponse(
            content=[TextBlock(text=f"echo: {last.text}")],
            stop_reason="end_turn",
            usage=Usage(input_tokens=10, output_tokens=3),
            latency_ms=5,
            model_id=self.model_id,
        )


def test_hash_ignores_metadata_but_not_content() -> None:
    assert request_hash(_request(trace_id="a")) == request_hash(_request(trace_id="b"))
    assert request_hash(_request("Hola")) != request_hash(_request("Adiós"))


def test_recording_then_replaying_gives_the_same_response(tmp_path: Path) -> None:
    live = EchoProvider()
    recorder = RecordingProvider(live, tmp_path)
    recorded = recorder.generate(_request("¿Hay parking?", trace_id="t1"))
    assert live.calls == 1
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    cassette = json.loads(files[0].read_text(encoding="utf-8"))
    assert cassette["request"]["messages"][0]["content"][0]["text"] == "¿Hay parking?"
    assert "metadata" not in cassette["request"]

    replayed = FakeProvider(tmp_path).generate(_request("¿Hay parking?", trace_id="t2"))
    assert replayed.text == recorded.text == "echo: ¿Hay parking?"
    assert replayed.usage == recorded.usage
    assert replayed.model_id == "echo-1"


def test_missing_cassette_fails_with_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(CassetteNotFoundError, match="LLM_RECORD"):
        FakeProvider(tmp_path).generate(_request("never recorded"))


def test_recorded_errors_are_replayed(tmp_path: Path) -> None:
    class FailingProvider(EchoProvider):
        def generate(self, request: LLMRequest) -> LLMResponse:
            raise LLMError("Bedrock ValidationException: bad", provider="bedrock")

    with pytest.raises(LLMError):
        RecordingProvider(FailingProvider(), tmp_path).generate(_request())
    with pytest.raises(LLMError, match="ValidationException") as error:
        FakeProvider(tmp_path).generate(_request())
    assert not isinstance(error.value, CassetteNotFoundError)


def test_factory_builds_each_provider(tmp_path: Path) -> None:
    fake = get_llm_provider(Settings(llm_provider="fake", cassette_dir=tmp_path))
    assert isinstance(fake, FakeProvider)

    bedrock = get_llm_provider(Settings(llm_provider="bedrock", aws_region="eu-west-1"))
    assert isinstance(bedrock, BedrockProvider)
    assert bedrock.model_id == "eu.anthropic.claude-haiku-5-5"
    assert bedrock.thinking == "disabled"
    assert bedrock.effort == "medium"

    recording = get_llm_provider(
        Settings(llm_provider="bedrock", aws_region="eu-west-1", llm_record=True)
    )
    assert isinstance(recording, RecordingProvider)


def test_factory_builds_openai_and_azure() -> None:
    openai_provider = get_llm_provider(
        Settings(llm_provider="openai", openai_model="gpt-test", openai_api_key="k")
    )
    assert isinstance(openai_provider, OpenAIProvider)
    assert openai_provider.model_id == "gpt-test"
    azure = get_llm_provider(
        Settings(
            llm_provider="azure_openai",
            azure_openai_endpoint="https://hotel.openai.azure.example",
            azure_openai_deployment="hotel-deployment",
            azure_openai_api_version="2026-10-01",
            azure_openai_api_key="k",
        )
    )
    assert isinstance(azure, AzureOpenAIProvider)
    assert azure.model_id == "hotel-deployment"


def test_factory_passes_the_openai_reasoning_effort() -> None:
    provider = get_llm_provider(
        Settings(
            llm_provider="openai",
            openai_model="gpt-6-luna",
            openai_api_key="k",
            openai_reasoning_effort="none",
        )
    )
    assert isinstance(provider, OpenAIProvider)
    assert provider.reasoning_effort == "none"


def test_settings_read_openai_reasoning_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_REASONING_EFFORT", "none")
    assert Settings.from_env().openai_reasoning_effort == "none"
    monkeypatch.delenv("OPENAI_REASONING_EFFORT")
    assert Settings.from_env().openai_reasoning_effort is None


def test_factory_builds_xai_with_grok_4_7_by_default() -> None:
    xai = get_llm_provider(Settings(llm_provider="xai", xai_api_key="k"))
    assert isinstance(xai, XAIProvider)
    assert xai.model_id == "grok-4.7"
    assert (
        get_llm_provider(
            Settings(llm_provider="xai", xai_api_key="k", xai_model="grok-4.6")
        ).model_id
        == "grok-4.6"
    )


def test_settings_read_xai_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "xai")
    monkeypatch.setenv("XAI_API_KEY", "xai-secret")
    monkeypatch.setenv("XAI_MODEL", "grok-4.6")
    settings = Settings.from_env()
    assert settings.llm_provider == "xai"
    assert settings.xai_model == "grok-4.6"
    assert settings.xai_api_key == "xai-secret"
    assert "secret" not in repr(settings)


@pytest.mark.parametrize(
    ("settings", "missing"),
    [
        (Settings(llm_provider="openai", openai_api_key="k"), "OPENAI_MODEL"),
        (Settings(llm_provider="azure_openai"), "AZURE_OPENAI_ENDPOINT"),
        (Settings(llm_provider="xai"), "XAI_API_KEY"),
    ],
)
def test_factory_names_missing_variables(settings: Settings, missing: str) -> None:
    with pytest.raises(ConfigurationError, match=missing):
        get_llm_provider(settings)


def test_api_keys_are_not_in_the_settings_repr() -> None:
    settings = Settings(openai_api_key="sk-secret", azure_openai_api_key="az-secret")
    assert "secret" not in repr(settings)


def test_settings_read_llm_variables(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "eu.anthropic.claude-haiku-5-5")
    monkeypatch.setenv("BEDROCK_THINKING", "adaptive")
    monkeypatch.setenv("BEDROCK_EFFORT", "low")
    monkeypatch.setenv("LLM_CASSETTE_DIR", str(tmp_path))
    settings = Settings.from_env()
    assert settings.llm_provider == "fake"
    assert settings.bedrock_thinking == "adaptive"
    assert settings.bedrock_effort == "low"
    assert settings.cassette_dir == tmp_path


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LLM_PROVIDER", "watson"),
        ("BEDROCK_MODEL_ID", "anthropic.claude-haiku-5-5"),
        ("BEDROCK_THINKING", "enabled"),
        ("BEDROCK_EFFORT", "max"),
    ],
)
def test_invalid_llm_settings_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError, match=name):
        Settings.from_env()


def test_bare_model_id_is_only_checked_for_bedrock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "anthropic.claude-haiku-5-5")
    assert Settings.from_env().llm_provider == "openai"
