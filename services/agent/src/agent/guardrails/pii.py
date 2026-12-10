"""Contact details redaction (docs/spec.md 7.3 and 8.5).

Milestone 4 only needs emails and phones, for the ``last_messages`` of the handoff event.
Milestone 6 extends this module to logs and traces (cards and ID numbers).
"""

import re

EMAIL_MARKER = "[EMAIL]"
PHONE_MARKER = "[PHONE]"
MIN_PHONE_DIGITS = 9
"""Spanish numbers have 9 digits; dates (8 digits) and booking codes stay readable."""

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE_CANDIDATE = re.compile(r"(?<![\w-])\+?\d[\d\s().-]{6,}\d(?![\w-])")


def _phone(match: re.Match[str]) -> str:
    digits = sum(char.isdigit() for char in match.group(0))
    return PHONE_MARKER if digits >= MIN_PHONE_DIGITS else match.group(0)


def redact_contact(text: str) -> str:
    """Replace emails and phone numbers with markers."""
    return _PHONE_CANDIDATE.sub(_phone, _EMAIL.sub(EMAIL_MARKER, text))


def digits(text: str) -> str:
    return "".join(char for char in text if char.isdigit())
