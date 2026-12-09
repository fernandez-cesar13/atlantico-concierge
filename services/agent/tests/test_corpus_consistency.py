"""Acceptance tests for milestone 2 (T2.1): corpus documents agree with data/hotel_facts.yaml.

The strings to look for are defined in the facts file itself (``corpus_checks``): each check
names a fact by its dotted path and a text that must appear in a corpus document. The text
must also contain the fact's value, so a check cannot drift away from the fact it covers.
"""

import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from agent.rag.corpus import CorpusDocument, load_corpus

ROOT = Path(__file__).resolve().parents[3]
FACTS_PATH = ROOT / "data" / "hotel_facts.yaml"
CORPUS_DIR = ROOT / "data" / "corpus"

EXPECTED_DOC_IDS = {
    "politicas_estancia",
    "politicas_cancelacion_pagos",
    "tarifas_y_habitaciones",
    "servicios_instalaciones",
    "restaurante_desayuno",
    "mascotas_y_familias",
    "parking_y_movilidad",
    "late_checkout_y_equipaje",
    "guia_barrio_vigo",
    "faq_general",
    "faq_en",
    "contacto_y_emergencias",
}

# Real hotels and hotel chains: the hotel is fictional and must not be confused with them.
REAL_HOTEL_NAMES = [
    "Eurostars",
    "Hotusa",
    "Exe Hotels",
    "Meliá",
    "Melia",
    "NH Hotel",
    "NH Collection",
    "Barceló",
    "Iberostar",
    "Riu",
    "Hilton",
    "Marriott",
    "Sheraton",
    "Ibis",
    "Novotel",
    "Parador",
    "AC Hotel",
    "Hesperia",
    "Silken",
    "Gran Hotel Nagari",
    "Pazo Los Escudos",
    "Hotel Ogalia",
    "Bahía de Vigo",
    "Hotel América",
]

MONTHS_ES = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]
MONTH_DAY = re.compile(r"^(\d{2})-(\d{2})$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CLOCK_TIME = re.compile(r"\d{2}:\d{2}")
NUMBER = re.compile(r"\d+")


def _load_facts() -> dict[str, Any]:
    with FACTS_PATH.open(encoding="utf-8") as handle:
        data: dict[str, Any] = yaml.safe_load(handle)
    return data


FACTS = _load_facts()
CHECKS: dict[str, list[dict[str, Any]]] = FACTS["corpus_checks"]["documents"]
EXEMPT: dict[str, str] = FACTS["corpus_checks"]["exempt"]


@pytest.fixture(scope="module")
def corpus() -> dict[str, CorpusDocument]:
    return {doc.doc_id: doc for doc in load_corpus(CORPUS_DIR)}


def _resolve(path: str) -> Any:
    node: Any = FACTS
    for part in path.split("."):
        if isinstance(node, list):
            node = node[int(part)]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        else:
            raise KeyError(path)
    return node


def _leaves(node: Any, prefix: str = "") -> list[tuple[str, Any]]:
    if isinstance(node, dict):
        items: list[tuple[str, Any]] = []
        for key, value in node.items():
            items += _leaves(value, f"{prefix}{key}.")
        return items
    if isinstance(node, list):
        items = []
        for index, value in enumerate(node):
            items += _leaves(value, f"{prefix}{index}.")
        return items
    return [(prefix.rstrip("."), node)]


def _is_figure(value: Any) -> bool:
    """Prices, schedules and figures: numbers, dates and strings that contain a digit."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float | date):
        return True
    return isinstance(value, str) and any(char.isdigit() for char in value)


def _has_number(text: str, number: str) -> bool:
    return re.search(rf"(?<![\d,.]){re.escape(number)}(?![\d]|,\d)", text) is not None


def _value_in_text(value: Any, text: str) -> bool:
    """Whether the check text states the fact's value (Spanish number and date formats)."""
    if isinstance(value, bool):
        return True
    if isinstance(value, date):
        return f"{value.day} de {MONTHS_ES[value.month - 1]} de {value.year}" in text
    if isinstance(value, int):
        return _has_number(text, str(value))
    if isinstance(value, float):
        two_decimals = f"{value:.2f}".replace(".", ",")
        whole = str(int(value)) if value == int(value) else None
        return two_decimals in text or (whole is not None and _has_number(text, whole))
    if isinstance(value, str):
        if ISO_DATE.match(value):
            return _value_in_text(date.fromisoformat(value), text)
        if match := MONTH_DAY.match(value):
            month, day = int(match.group(1)), int(match.group(2))
            return f"{day} de {MONTHS_ES[month - 1]}" in text
        if times := CLOCK_TIME.findall(value):
            return all(time in text for time in times)
        if numbers := NUMBER.findall(value):
            return all(_has_number(text, number) for number in numbers)
        return value.casefold() in text.casefold()
    return True


def test_corpus_has_the_twelve_documents(corpus: dict[str, CorpusDocument]) -> None:
    assert set(corpus) == EXPECTED_DOC_IDS


def test_every_document_has_valid_front_matter(corpus: dict[str, CorpusDocument]) -> None:
    for doc_id, document in corpus.items():
        assert document.source.stem == doc_id, f"{document.source.name}: doc_id mismatch"
        assert document.title.strip()
        expected_lang = "en" if doc_id.endswith("_en") else "es"
        assert document.lang == expected_lang, doc_id


def test_documents_have_300_to_900_words(corpus: dict[str, CorpusDocument]) -> None:
    for doc_id, document in corpus.items():
        words = len(document.body.split())
        assert 300 <= words <= 900, f"{doc_id}: {words} words"


def test_documents_are_split_in_sections(corpus: dict[str, CorpusDocument]) -> None:
    for doc_id, document in corpus.items():
        assert re.search(r"^## ", document.body, flags=re.MULTILINE), doc_id


def test_no_real_hotel_names(corpus: dict[str, CorpusDocument]) -> None:
    for doc_id, document in corpus.items():
        text = document.title + "\n" + document.body
        for name in REAL_HOTEL_NAMES:
            pattern = rf"\b{re.escape(name)}\b"
            assert not re.search(pattern, text, flags=re.IGNORECASE), f"{doc_id}: {name}"


def test_checks_name_existing_documents_and_facts() -> None:
    assert set(CHECKS) <= EXPECTED_DOC_IDS
    for doc_id, checks in CHECKS.items():
        for check in checks:
            _resolve(check["fact"])  # raises KeyError for a fact that does not exist
            assert set(check) <= {"fact", "text", "derived"}, f"{doc_id}: {check}"


def test_check_texts_state_the_fact_value() -> None:
    for doc_id, checks in CHECKS.items():
        for check in checks:
            if check.get("derived"):
                continue
            value = _resolve(check["fact"])
            assert _value_in_text(value, check["text"]), f"{doc_id}: {check}"


def test_corpus_consistency(corpus: dict[str, CorpusDocument]) -> None:
    """Every check text appears verbatim in its document (whitespace is normalised)."""
    missing: list[str] = []
    for doc_id, checks in CHECKS.items():
        body = " ".join(corpus[doc_id].body.split())
        missing += [
            f"{doc_id}: {check['text']!r} ({check['fact']})"
            for check in checks
            if " ".join(check["text"].split()) not in body
        ]
    assert not missing, "\n".join(missing)


def test_every_price_schedule_and_figure_is_checked() -> None:
    checked = {check["fact"] for checks in CHECKS.values() for check in checks}
    figures = [
        path
        for path, value in _leaves({k: v for k, v in FACTS.items() if k != "corpus_checks"})
        if _is_figure(value)
    ]
    unchecked = [path for path in figures if path not in checked and path not in EXEMPT]
    assert not unchecked, f"facts without a corpus check: {unchecked}"


def test_exemptions_point_to_real_facts_with_a_reason() -> None:
    for path, reason in EXEMPT.items():
        _resolve(path)
        assert reason.strip(), path
