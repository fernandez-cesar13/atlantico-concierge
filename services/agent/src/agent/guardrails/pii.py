"""Personal data detection and redaction (docs/spec.md 7.3 and 8.5).

Regular expressions, applied in this order so a longer number is never split by a shorter
pattern: emails, payment cards (Luhn), Spanish DNI and NIE (check letter), passports
(approximate) and phone numbers (9 digits or more). Each match becomes a marker: ``[EMAIL]``,
``[CARD]``, ``[ID]`` or ``[PHONE]``. Names have no pattern; ``redact_tree`` replaces them by
key (``first_name``, ``last_name`` and the ``name`` of a guest) with ``[NAME]``.

A digit run that looks like a card but fails Luhn is still redacted, as a phone number.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

PiiKind = Literal["email", "phone", "card", "id"]
ALL_KINDS: frozenset[PiiKind] = frozenset({"email", "phone", "card", "id"})

EMAIL_MARKER = "[EMAIL]"
PHONE_MARKER = "[PHONE]"
CARD_MARKER = "[CARD]"
ID_MARKER = "[ID]"
NAME_MARKER = "[NAME]"
MIN_PHONE_DIGITS = 9
"""Spanish numbers have 9 digits; dates (8 digits) and booking codes stay readable."""

_DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
_NIE_PREFIX = {"X": "0", "Y": "1", "Z": "2"}

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CARD = re.compile(r"(?<![\w-])\d(?:[ -]?\d){12,18}(?![\w-])")
_DNI = re.compile(r"(?<![\w.-])(\d{1,2}\.?\d{3}\.?\d{3})[\s-]?([A-Za-z])(?![\w-])")
_NIE = re.compile(r"(?<![\w-])([XYZxyz])[\s-]?(\d{7})[\s-]?([A-Za-z])(?![\w-])")
_PASSPORT_ES = re.compile(r"(?<![\w-])[A-Z]{3}\d{6}(?![\w-])")
_PASSPORT_CONTEXT = re.compile(
    r"(\b(?:pasaporte|passport)\b[^\w\n]{0,15}(?:(?:number|n[uú]mero|no|n[ºo°])\b[^\w\n]{0,5})?)"
    r"([A-Za-z0-9]{6,9})(?![\w-])",
    flags=re.IGNORECASE,
)
_DATE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4}")
_PHONE_CANDIDATE = re.compile(r"(?<![\w-])\(?\+?\d[\d\s().-]{6,}\d(?![\w-])")

_NAME_KEYS = frozenset({"first_name", "last_name"})
_GUEST_KEYS = frozenset({"guest", "guest_contact"})


@dataclass(frozen=True)
class PiiScan:
    redacted: str
    kinds: set[PiiKind] = field(default_factory=set)
    values: list[tuple[PiiKind, str]] = field(default_factory=list)
    """Each value redacted, in the order the patterns found them."""


def digits(text: str) -> str:
    return "".join(char for char in text if char.isdigit())


def luhn_valid(number: str) -> bool:
    values = [int(char) for char in digits(number)]
    if not values:
        return False
    total = 0
    for position, value in enumerate(reversed(values)):
        if position % 2 == 1:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _dni_valid(number: str, letter: str) -> bool:
    return _DNI_LETTERS[int(digits(number)) % 23] == letter.upper()


def _nie_valid(prefix: str, number: str, letter: str) -> bool:
    return _dni_valid(_NIE_PREFIX[prefix.upper()] + number, letter)


def _phone_like(match: re.Match[str]) -> bool:
    """Nine digits or more, and not dates written next to each other."""
    return len(digits(match[0])) >= MIN_PHONE_DIGITS and not _DATE.search(match[0])


def pii_key(kind: PiiKind, value: str) -> str:
    """Comparable form of a value: emails in lower case, phones by their last 9 digits."""
    if kind == "email":
        return f"email:{value.casefold()}"
    if kind == "phone":
        return f"phone:{digits(value)[-MIN_PHONE_DIGITS:]}"
    if kind == "card":
        return f"card:{digits(value)}"
    return "id:" + "".join(char for char in value.upper() if char.isalnum())


Allow = Callable[[PiiKind, str], bool]


def scan(text: str, only: frozenset[PiiKind] = ALL_KINDS, allow: Allow | None = None) -> PiiScan:
    """Redact the personal data in ``text`` and say which kinds and values were found.

    ``only`` limits the kinds redacted (the model needs the guest's email and phone);
    ``allow(kind, value)`` keeps a value in clear (output guardrail: the guest's own data).
    """
    kinds: set[PiiKind] = set()
    values: list[tuple[PiiKind, str]] = []

    def found(kind: PiiKind, value: str, marker: str, original: str) -> str:
        if allow is not None and allow(kind, value):
            return original
        kinds.add(kind)
        values.append((kind, value))
        return marker

    def replace(
        kind: PiiKind, marker: str, valid: Callable[[re.Match[str]], bool]
    ) -> Callable[[re.Match[str]], str]:
        def substitute(match: re.Match[str]) -> str:
            if not valid(match):
                return match[0]
            return found(kind, match[0], marker, match[0])

        return substitute

    def passport(match: re.Match[str]) -> str:
        if len(digits(match[2])) < 5:
            return match[0]
        return match[1] + found("id", match[2], ID_MARKER, match[2])

    if "email" in only:
        text = _EMAIL.sub(replace("email", EMAIL_MARKER, lambda m: True), text)
    if "card" in only:
        text = _CARD.sub(replace("card", CARD_MARKER, lambda m: luhn_valid(m[0])), text)
    if "id" in only:
        text = _DNI.sub(replace("id", ID_MARKER, lambda m: _dni_valid(m[1], m[2])), text)
        text = _NIE.sub(replace("id", ID_MARKER, lambda m: _nie_valid(m[1], m[2], m[3])), text)
        text = _PASSPORT_ES.sub(replace("id", ID_MARKER, lambda m: True), text)
        text = _PASSPORT_CONTEXT.sub(passport, text)
    if "phone" in only:
        text = _PHONE_CANDIDATE.sub(replace("phone", PHONE_MARKER, _phone_like), text)
    return PiiScan(text, kinds, values)


def redact(text: str) -> str:
    """``text`` with every email, card, ID document and phone number replaced by a marker."""
    return scan(text).redacted


def redact_tree[T](value: T, *, _key: str | None = None, _parent: str | None = None) -> T:
    """Copy of a JSON-like value with every string redacted and guest names replaced."""
    if isinstance(value, str):
        is_name = _key in _NAME_KEYS or (_key == "name" and _parent in _GUEST_KEYS)
        return NAME_MARKER if is_name and value else redact(value)  # type: ignore[return-value]
    if isinstance(value, dict):
        return {  # type: ignore[return-value]
            key: redact_tree(item, _key=str(key), _parent=_key) for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact_tree(item, _key=_key, _parent=_parent) for item in value]  # type: ignore[return-value]
    return value
