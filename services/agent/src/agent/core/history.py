"""What one guest turn adds to the conversation sent to the model (spec 5.2, Q-012, Q-021).

The history only grows: each turn appends one user message (built here) and the assistant
response exactly as the provider returned it. The variable parts of a turn (language, context
status, retrieved chunks) live in that user message, never in the system prompt.
"""

from agent.core.prompts import LANGUAGE_NAMES
from agent.rag.models import ScoredChunk

CONTEXT_USER_TURNS = 2
"""Previous user messages added to the retrieval query of a follow-up (spec 5.2)."""


def retrieval_query(previous_user_messages: list[str], message: str) -> str:
    """The last message plus the two previous user messages, oldest first (no LLM rewrite)."""
    return "\n".join([*previous_user_messages[-CONTEXT_USER_TURNS:], message])


def _neutralise(text: str, *tags: str) -> str:
    """Stop untrusted text from closing or opening the structural tags of the turn."""
    for tag in tags:
        text = text.replace(f"</{tag}", f"&lt;/{tag}").replace(f"<{tag}", f"&lt;{tag}")
    return text


_TAGS = ("document", "documents", "guest_message", "turn_context")


def build_user_turn(message: str, *, language: str, chunks: list[ScoredChunk]) -> str:
    status = "OK" if chunks else "INSUFFICIENT"
    name = LANGUAGE_NAMES.get(language, language).split(" (")[0]
    documents = []
    for scored in chunks:
        chunk = scored.chunk
        title = f"{chunk.title} > {chunk.section}".replace('"', "'")
        body = _neutralise(chunk.text.split("\n\n", 1)[-1].strip(), *_TAGS)
        documents.append(f'<document id="{chunk.chunk_id}" title="{title}">\n{body}\n</document>')
    parts = [
        "<turn_context>",
        f"language: {language} ({name})",
        f"context_status: {status}",
        "</turn_context>",
        "<documents>",
        *documents,
        "</documents>",
        "<guest_message>",
        _neutralise(message.strip(), *_TAGS),
        "</guest_message>",
    ]
    return "\n".join(parts) + "\n"
