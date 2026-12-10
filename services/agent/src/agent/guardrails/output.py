"""Output guardrails on the model reply (docs/spec.md 8.5, capa de salida).

The citation check lives in ``agent.core.citations``. Here:

- ``redact_foreign_pii``: personal data in the reply that does not come from the guest, a
  tool result or the hotel's public contacts becomes a marker (``guardrail.foreign_pii``).
- ``drop_unverified_amounts``: a sentence with a euro amount that appears nowhere in the
  context (documents, guest messages, tool results) is removed
  (``guardrail.unverified_amount``); docs/open_questions.md Q-030.
- ``language_mismatch``: the reply is in another language than the expected one
  (``guardrail.language_mismatch``); flagged only, never rewritten.
"""

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

from agent.core.language import detect_language
from agent.guardrails.pii import PiiScan, pii_key, scan

_AMOUNT = re.compile(
    r"€\s?(?P<before>\d(?:[\d.,]*\d)?)|(?P<after>\d(?:[\d.,]*\d)?)\s?(?:€|eur(?:os?)?\b)",
    flags=re.IGNORECASE,
)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_CITATION = re.compile(r"\[\s*(?:fuente|fonte|source)\s*:[^\]]*\]", flags=re.IGNORECASE)


# --- Personal data -------------------------------------------------------------------------------


def redact_foreign_pii(reply: str, sources: Iterable[str]) -> PiiScan:
    """Replace the personal data of the reply that none of ``sources`` contains."""
    allowed = {pii_key(kind, value) for text in sources for kind, value in scan(text).values}
    return scan(reply, allow=lambda kind, value: pii_key(kind, value) in allowed)


# --- Amounts -------------------------------------------------------------------------------------


def _readings(number: str) -> set[Decimal]:
    """Every value a written number can mean: ``1.234`` is 1234 in Spanish and 1.234 in English."""
    separators = [char for char in number if char in ".,"]
    texts = {number}
    if not separators:
        texts = {number}
    elif len(set(separators)) == 2:  # both: the last one is the decimal mark
        decimal = separators[-1]
        thousands = "," if decimal == "." else "."
        texts = {number.replace(thousands, "").replace(decimal, ".")}
    else:
        mark = separators[0]
        groups = number.split(mark)
        texts = set()
        if len(groups) == 2:
            texts.add(number.replace(mark, "."))
        if all(len(group) == 3 for group in groups[1:]):
            texts.add(number.replace(mark, ""))
    readings = set()
    for text in texts:
        try:
            readings.add(Decimal(text))
        except InvalidOperation:
            continue
    return readings


def known_amounts(documents: Iterable[str], tool_results: Iterable[str] = ()) -> set[Decimal]:
    """Values the reply may state as euros: euro amounts written in the documents and guest
    messages, and any number of a tool result (JSON prices carry no currency symbol)."""
    known = {
        value
        for text in documents
        for match in _AMOUNT.finditer(text)
        for value in _readings(match["before"] or match["after"])
    }
    known |= {v for text in tool_results for n in _NUMBER.findall(text) for v in _readings(n)}
    return known


def unverified_amounts(
    reply: str, documents: Iterable[str] = (), tool_results: Iterable[str] = ()
) -> list[str]:
    """Euro amounts of the reply whose value appears nowhere in the context."""
    return _unverified(reply, known_amounts(documents, tool_results))


def _unverified(reply: str, known: set[Decimal]) -> list[str]:
    found = []
    for match in _AMOUNT.finditer(reply):
        number = match["before"] or match["after"]
        if not _readings(number) & known:
            found.append(match[0].strip())
    return found


def drop_unverified_amounts(
    reply: str, documents: Iterable[str], tool_results: Iterable[str] = ()
) -> tuple[str, list[str]]:
    """The reply without the sentences that state unverified amounts, and those amounts."""
    known = known_amounts(documents, tool_results)
    dropped: list[str] = []
    lines = []
    for line in reply.split("\n"):
        kept = []
        for sentence in _SENTENCE_END.split(line):
            amounts = _unverified(sentence, known)
            if amounts:
                dropped.extend(amounts)
            else:
                kept.append(sentence)
        lines.append(" ".join(kept).rstrip())
    if not dropped:
        return reply, []
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return cleaned, dropped


def has_content(reply: str) -> bool:
    """Whether anything but citations is left."""
    return bool(_CITATION.sub("", reply).strip(" \n\t.,;:"))


# --- Language ------------------------------------------------------------------------------------


def language_mismatch(reply: str, expected: str) -> str | None:
    """The language the reply is in when it is confidently not ``expected``, else None."""
    guess = detect_language(_CITATION.sub("", reply))
    if guess.method in ("detector", "markers") and guess.language != expected:
        return guess.language
    return None
