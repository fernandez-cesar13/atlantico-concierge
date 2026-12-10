"""xAI (Grok) adapter: the OpenAI Chat Completions mapping against ``api.x.ai`` (docs/spec.md 5.1).

xAI documents its REST API as OpenAI compatible, so only the base URL changes, with one
exception: its safety filter answers HTTP 403 ``{"code": "permission-denied"}`` instead of a
refusal message (seen live on 2026-12-10), so that response becomes ``stop_reason="refusal"``.
"""

from typing import Any

import openai

from agent.providers.openai_provider import MAX_RETRIES, ChatCompletionsProvider

XAI_BASE_URL = "https://api.x.ai/v1"
REFUSAL_CODE = "permission-denied"


class XAIProvider(ChatCompletionsProvider):
    name = "xai"

    def __init__(
        self,
        model_id: str,
        api_key: str | None = None,
        *,
        base_url: str = XAI_BASE_URL,
        client: openai.OpenAI | None = None,
    ) -> None:
        super().__init__(
            model_id,
            client or openai.OpenAI(api_key=api_key, base_url=base_url, max_retries=MAX_RETRIES),
        )

    def _refusal(self, error: openai.APIStatusError) -> str | None:
        if error.status_code != 403:
            return None
        try:
            # error.body holds only the "error" field; the code is in the raw JSON.
            body: Any = error.response.json()
        except ValueError:
            return None
        if not isinstance(body, dict):
            return None
        if body.get("code") != REFUSAL_CODE:
            return None
        return str(body.get("error") or "refused")
