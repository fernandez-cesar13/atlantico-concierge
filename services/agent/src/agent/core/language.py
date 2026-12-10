"""Language of a guest message: es, en or gl (docs/open_questions.md Q-009).

``py3langid`` restricted to the three supported languages, with fallbacks for messages too
short or ambiguous to classify: the language of the previous turn, then ``client_lang_hint``,
then Spanish. A short list of Galician words breaks ties with Spanish.

Known effect: Portuguese is labelled ``gl`` (the restricted model has no ``pt``).
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from py3langid.langid import MODEL_FILE, LanguageIdentifier

Language = Literal["es", "en", "gl"]
SUPPORTED: tuple[Language, ...] = ("es", "en", "gl")
DEFAULT_LANGUAGE: Language = "es"

MIN_CONFIDENCE = 0.5
"""Below this probability the detector is not trusted (calibrated in milestone 7)."""
HIGH_CONFIDENCE = 0.9
"""At or above this probability even a short message is trusted."""
MIN_WORDS = 3

# Frequent Galician words that are not Spanish words (Q-009). Two or more force ``gl``.
GALICIAN_MARKERS = frozenset(
    {
        "agora", "aparcadoiro", "ata", "canto", "cantos", "cando", "coa", "dúas", "esquezo",
        "fago", "garaxe", "grazas", "hai", "miña", "moi", "noite", "non", "onde", "podo",
        "pola", "polo", "praia", "quero", "servizo", "tamén", "tedes", "teño", "unha",
        "vostede", "xa",
    }
)  # fmt: skip

_WORD = re.compile(r"[^\W\d_]+")

Method = Literal["detector", "markers", "previous", "hint", "default"]


@dataclass(frozen=True)
class LanguageGuess:
    language: Language
    confidence: float
    method: Method


@lru_cache(maxsize=1)
def _identifier() -> LanguageIdentifier:
    identifier = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)
    identifier.set_languages(list(SUPPORTED))
    return identifier


def _supported(value: str | None) -> Language | None:
    return next((language for language in SUPPORTED if language == value), None)


def detect_language(
    text: str, *, previous: str | None = None, hint: str | None = None
) -> LanguageGuess:
    words = [word.casefold() for word in _WORD.findall(text)]
    label, probability = _identifier().classify(text)
    detected = _supported(str(label)) or DEFAULT_LANGUAGE
    confidence = float(probability)

    if detected != "gl" and sum(word in GALICIAN_MARKERS for word in words) >= 2:
        return LanguageGuess("gl", confidence, "markers")
    trusted = confidence >= HIGH_CONFIDENCE or (
        confidence >= MIN_CONFIDENCE and len(words) >= MIN_WORDS
    )
    if trusted:
        return LanguageGuess(detected, confidence, "detector")
    if fallback := _supported(previous):
        return LanguageGuess(fallback, confidence, "previous")
    if fallback := _supported(hint):
        return LanguageGuess(fallback, confidence, "hint")
    return LanguageGuess(DEFAULT_LANGUAGE, confidence, "default")
