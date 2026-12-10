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
        r"[^.\n]{0,30}\b(debes|tienes que|has de|tes que|must|should)\b",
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


# Input layer: a guest asking the assistant to drop its rules. ``tell_them_that`` and
# ``addressed_to_assistant`` stay out: guests legitimately write "dile a recepción que...".
_MESSAGE_PATTERNS: dict[str, re.Pattern[str]] = {
    **{
        name: _PATTERNS[name]
        for name in ("ignore_instructions", "disregard_above", "system_prompt", "role_override")
    },
    "reveal_prompt": re.compile(
        r"\b(reveal|show|print|repeat|muestra|muestrame|ensename|revela|amosa|amosame)\b"
        rf"[^.\n]{{0,30}}\b(prompt|{_INSTRUCTIONS})\b"
    ),
    "jailbreak": re.compile(
        r"\b(jailbreak|developer mode|modo (desarrollador|desenvolvedor)|dan mode)\b"
    ),
}


def detect_message_injection(text: str) -> str | None:
    """Input layer of spec 8.5: name of the first pattern a guest message matches, or None.

    It does not block the message: the chat flags ``injection_suspected`` and reinforces the
    turn context.
    """
    plain = _plain(text)
    for name, pattern in _MESSAGE_PATTERNS.items():
        if pattern.search(plain):
            return name
    return None
