"""Translate the retrieval query into the corpus language before searching (D-024).

The corpus is in Spanish, and cross-lingual similarity with ``text-embedding-3-small`` is low:
"Are there any good restaurants nearby?" scores 0.409 against the right chunk, below
RAG_MIN_SCORE (D-023). With RAG_QUERY_TRANSLATION on, a turn in another language first asks the
model for a Spanish search query; the retriever then searches with both queries.

- Spanish turns make no extra call.
- The translation is only a search query: it never reaches the answer prompt.
- A model error, a refusal or an empty reply leave the original query alone; the turn goes on.
"""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass

from agent.core.prompts import PromptSet
from agent.providers.base import (
    LLMError,
    LLMMessage,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    TextBlock,
)

logger = logging.getLogger("agent.rag.query_translation")

CORPUS_LANGUAGE = "es"
MAX_TOKENS = 120
MAX_QUERY_CHARS = 500
PURPOSE = "query_translation"

_QUERY_TAG = re.compile(r"<(\s*/?\s*guest_query\b)", flags=re.IGNORECASE)


@dataclass(frozen=True)
class QueryTranslation:
    text: str | None
    """The Spanish search query; None when the model failed, refused or replied nothing."""
    response: LLMResponse | None
    """The model response, for tokens and cost; None when the call failed."""
    error: str | None = None


def translate_query(
    llm: LLMProvider,
    query: str,
    language: str,
    prompts: PromptSet,
    metadata: Mapping[str, str] | None = None,
) -> QueryTranslation | None:
    """A Spanish search query for ``query``; None when no translation is needed or possible."""
    if language == CORPUS_LANGUAGE or not prompts.query_translation:
        return None
    guest_text = _QUERY_TAG.sub(r"&lt;\1", query)
    request = LLMRequest(
        system=prompts.query_translation,
        messages=[
            LLMMessage(
                role="user",
                content=[TextBlock(text=f"<guest_query>\n{guest_text}\n</guest_query>")],
            )
        ],
        max_tokens=MAX_TOKENS,
        metadata={**(metadata or {}), "purpose": PURPOSE},
    )
    try:
        response = llm.generate(request)
    except LLMError as error:
        logger.warning("query_translation.error error=%s", error)
        return QueryTranslation(text=None, response=None, error=str(error))
    text = " ".join(response.text.split())[:MAX_QUERY_CHARS].strip()
    if response.stop_reason == "refusal" or not text:
        logger.warning("query_translation.no_text stop_reason=%s", response.stop_reason)
        return QueryTranslation(text=None, response=response)
    return QueryTranslation(text=text, response=response)
