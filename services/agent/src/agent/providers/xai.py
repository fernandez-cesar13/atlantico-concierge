"""xAI (Grok) adapter: the OpenAI Chat Completions mapping against ``api.x.ai`` (docs/spec.md 5.1).

xAI documents its REST API as OpenAI compatible, so only the base URL changes. Tested only
against a simulated HTTP backend (contract tests), never live.
"""

import openai

from agent.providers.openai_provider import MAX_RETRIES, ChatCompletionsProvider

XAI_BASE_URL = "https://api.x.ai/v1"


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
