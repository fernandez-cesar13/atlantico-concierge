"""Server-side confirmation before ``create_booking_request`` (docs/spec.md 8.3, T4.4).

Defence in depth, not a replacement for the prompt. A booking request runs only if:

1. ``accepted_cancellation_policy`` is true;
2. the history has a successful ``check_availability`` (a quote) for the same dates and guests;
3. the latest guest message after that quote is an explicit "yes" in es, en or gl, with no
   negation in it. A "yes" written before the quote does not count.

Otherwise the tool fails with an error the model receives, and the API is not called.
"""

import re
import unicodedata
from typing import Any

from agent.providers.base import LLMMessage, TextBlock, ToolResultBlock, ToolUseBlock
from agent.tools.errors import ToolError
from agent.tools.schemas import CreateBookingRequestArgs

QUOTE_TOOL = "check_availability"
STAY_FIELDS = ("check_in", "check_out", "adults", "children")

_AFFIRMATIVE_WORDS = {
    "si", "yes", "yeah", "yep", "ok", "okay", "vale", "confirmo", "confirmado", "confirm",
    "confirmed", "adelante", "adiante", "perfecto", "perfect", "claro", "dale", "sure",
    "correcto", "correct",
}  # fmt: skip
_AFFIRMATIVE_PHRASES = ("de acuerdo", "de acordo", "go ahead", "please do")
_NEGATIVE_WORDS = {
    "no", "non", "not", "nope", "dont", "cancel", "cancela", "cancelar", "espera", "wait",
    "agarda", "todavia", "aun",
}  # fmt: skip
_GUEST_MESSAGE = re.compile(r"<guest_message>\s*(.*?)\s*</guest_message>", flags=re.DOTALL)


def _normalise(text: str) -> str:
    """Lower case without accents, apostrophes removed (don't -> dont)."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).replace("'", "")


def is_affirmative(text: str) -> bool:
    normalised = _normalise(text)
    words = set(re.findall(r"[a-z]+", normalised))
    if words & _NEGATIVE_WORDS:
        return False
    padded = f" {' '.join(re.findall(r'[a-z]+', normalised))} "
    return bool(words & _AFFIRMATIVE_WORDS) or any(f" {p} " in padded for p in _AFFIRMATIVE_PHRASES)


def _guest_text(message: LLMMessage) -> str | None:
    """What the guest wrote, for user messages that are guest turns (not tool results)."""
    texts = [block.text for block in message.content if isinstance(block, TextBlock)]
    if message.role != "user" or not texts:
        return None
    text = "\n".join(texts)
    match = _GUEST_MESSAGE.search(text)
    return match.group(1) if match else text


def _stay(values: dict[str, Any]) -> tuple[str, ...]:
    return tuple(str(values.get(name, 0 if name == "children" else "")) for name in STAY_FIELDS)


def _last_matching_quote(messages: list[LLMMessage], stay: tuple[str, ...]) -> int | None:
    """Index of the message with the last successful quote for ``stay``."""
    quotes: dict[str, dict[str, Any]] = {}
    found: int | None = None
    for index, message in enumerate(messages):
        for block in message.content:
            if isinstance(block, ToolUseBlock) and block.name == QUOTE_TOOL:
                quotes[block.id] = block.input
            elif (
                isinstance(block, ToolResultBlock)
                and not block.is_error
                and block.tool_use_id in quotes
                and _stay(quotes[block.tool_use_id]) == stay
            ):
                found = index
    return found


def check_confirmation(messages: list[LLMMessage], args: CreateBookingRequestArgs) -> None:
    """Raise ``ToolError`` unless the booking request may run (see the module docstring)."""
    if not args.accepted_cancellation_policy:
        raise ToolError(
            "cancellation_policy_not_accepted",
            "the guest must accept the cancellation policy before the booking request",
        )
    stay = _stay(args.model_dump(mode="json", include=set(STAY_FIELDS)))
    quote_index = _last_matching_quote(messages, stay)
    if quote_index is None:
        raise ToolError(
            "quote_required",
            "check availability for these exact dates and guests, give the guest the total "
            "price and cancellation policy, and ask for confirmation before booking",
        )
    replies = [text for m in messages[quote_index + 1 :] if (text := _guest_text(m)) is not None]
    if not replies or not is_affirmative(replies[-1]):
        raise ToolError(
            "confirmation_required",
            "the guest has not explicitly confirmed this booking after the quote: summarise "
            "dates, room, guests, total price and cancellation policy and ask for a clear yes",
        )
