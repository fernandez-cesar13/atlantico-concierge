"""Replay recorded LLM responses (cassettes) so tests and CI never call a real model.

A cassette is ``<cassette_dir>/<hash>.json`` with the request and either the response or the
error it produced. The hash covers everything sent to the model (system, messages, tools,
limits) and leaves out ``metadata`` (trace ids change on every run).
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from agent.providers.base import LLMError, LLMRequest, LLMResponse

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
