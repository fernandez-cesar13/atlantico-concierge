"""Wrap a live provider and save each request and its outcome as a cassette for FakeProvider."""

import json
from pathlib import Path
from typing import Any

from agent.providers.base import LLMError, LLMProvider, LLMRequest, LLMResponse
from agent.providers.fake import cassette_path, cassette_request


class RecordingProvider:
    name = "recording"

    def __init__(self, inner: LLMProvider, cassette_dir: Path) -> None:
        self.inner = inner
        self.cassette_dir = cassette_dir
        self.model_id = inner.model_id

    def generate(self, request: LLMRequest) -> LLMResponse:
        cassette: dict[str, Any] = {
            "provider": self.inner.name,
            "request": cassette_request(request),
        }
        try:
            response = self.inner.generate(request)
        except LLMError as error:
            cassette["error"] = {"message": str(error), "retryable": error.retryable}
            self._save(request, cassette)
            raise
        cassette["response"] = response.model_dump(mode="json")
        self._save(request, cassette)
        return response

    def _save(self, request: LLMRequest, cassette: dict[str, Any]) -> None:
        self.cassette_dir.mkdir(parents=True, exist_ok=True)
        path = cassette_path(self.cassette_dir, request)
        path.write_text(json.dumps(cassette, ensure_ascii=False, indent=2) + "\n", "utf-8")
