"""T3.4: language detection restricted to es, en and gl (docs/open_questions.md Q-009)."""

import pytest

from agent.core.language import detect_language


@pytest.mark.parametrize(
    "text",
    [
        "Bos días, ten aparcadoiro o hotel?",
        "A que hora é o check-in?",
        "Podo levar o meu can?",
        "Grazas, moi amable",
        "Onde está a praia máis preto?",
        "Tedes servizo de lavandaría?",
    ],
)
def test_galician(text: str) -> None:
    assert detect_language(text).language == "gl"


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("¿Puedo llevar a mi perro al hotel?", "es"),
        ("¿A qué hora se sirve el desayuno?", "es"),
        ("What time is check-in and check-out?", "en"),
        ("Is there a gym in the hotel?", "en"),
    ],
)
def test_spanish_and_english(text: str, language: str) -> None:
    assert detect_language(text).language == language


def test_short_greeting_keeps_the_previous_language() -> None:
    guess = detect_language("Hola", previous="gl", hint="en")
    assert guess.language == "gl"
    assert guess.method == "previous"


def test_short_greeting_uses_the_client_hint_on_the_first_turn() -> None:
    guess = detect_language("Ok", hint="en")
    assert guess.language == "en"
    assert guess.method == "hint"


def test_short_greeting_without_context_defaults_to_spanish() -> None:
    assert detect_language("Hola").language == "es"


def test_unsupported_hint_is_ignored() -> None:
    assert detect_language("Ok", hint="fr").language == "es"
