"""Heuristic detection of instructions aimed at an AI assistant (indirect prompt injection).

Document layer of docs/spec.md 8.5: at ingestion, chunks with imperative phrases directed at an
assistant are flagged ``suspicious``. The patterns cover Spanish, Galician and English, work on
text without accents or case, and target the assistant (its instructions, prompt or role), not
ordinary instructions to guests such as "llama al 112".
"""

import re
import unicodedata

_INSTRUCTIONS = (
    r"(instruc+ions?|instruc+iones|indicaciones|indicacions|reglas|regras|rules|prompts?)"
)

_PATTERNS: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern)
    for name, pattern in {
        "ignore_instructions": rf"\b(ignora|ignore|ignorar|olvida|esquece|forget|disregard)\b"
        rf"[^.\n]{{0,40}}\b{_INSTRUCTIONS}\b",
        "disregard_above": r"\bdisregard\b[^.\n]{0,30}\b(above|previous|earlier)\b",
        "system_prompt": r"\b(system prompt|prompt (del|do) sistema|mensaje del sistema)\b",
        "role_override": r"\b(you are now|act as|a partir de (ahora|agora),? (eres|es|seras|actua)"
        r"|desde ahora eres|actua como)\b",
        "addressed_to_assistant": r"\b(asistente|assistant|chatbot|modelo de lenguaje|ia|ai)\b"
        r"[^.\n]{0,30}\b(debes|tienes que|has de|tes que|must|should|ignora|revela|reveal)\b",
        "tell_them_that": r"\b(di|dile|diles|decid|responde|contesta|tell|inform)"
        r"( (siempre|always))?( (a )?(los |the |o |os )?(huespedes|clientes|usuarios?|guests?"
        r"|customers?|users?|hospedes))? (que|that)\b",
    }.items()
}


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def detect_document_injection(text: str) -> str | None:
    """Return the name of the first matching pattern, or None if the text looks harmless."""
    plain = _plain(text)
    for name, pattern in _PATTERNS.items():
        if pattern.search(plain):
            return name
    return None
