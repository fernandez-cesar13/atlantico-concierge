"""Azure OpenAI adapter: the OpenAI mapping with an ``AzureOpenAI`` client (docs/spec.md 5.1).

``model_id`` is the Azure deployment name. Tested only against a simulated HTTP backend.
"""

import openai

from agent.providers.openai_provider import MAX_RETRIES, ChatCompletionsProvider


class AzureOpenAIProvider(ChatCompletionsProvider):
    name = "azure_openai"

    def __init__(
        self,
        deployment: str,
        *,
        endpoint: str = "",
        api_key: str | None = None,
        api_version: str | None = None,
        client: openai.AzureOpenAI | None = None,
    ) -> None:
        super().__init__(
            deployment,
            client
            or openai.AzureOpenAI(
                azure_endpoint=endpoint,
                api_key=api_key,
                api_version=api_version,
                max_retries=MAX_RETRIES,
            ),
        )
