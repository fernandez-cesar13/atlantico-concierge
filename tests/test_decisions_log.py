"""Acceptance tests for milestone 0 (T0.4): initial decision log."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DECISIONS = ROOT / "docs" / "decisions.md"

# T0.4 order, numbered D-001 to D-006 (docs/open_questions.md Q-005).
EXPECTED_TOPICS = {
    "D-001": "chroma",
    "D-002": "bucle",
    "D-003": "converse",
    "D-004": "fastapi",
    "D-005": "uv",
    "D-006": "rag",
}

# Template from docs/spec.md section 17.
REQUIRED_FIELDS = [
    "Fecha:",
    "Contexto:",
    "Opciones consideradas:",
    "Decisión:",
    "Consecuencias",
    "Cómo se revisaría:",
]

HEADING = re.compile(r"^## (D-\d{3}) (.+)$", flags=re.MULTILINE)


def _entries() -> dict[str, tuple[str, list[str]]]:
    text = DECISIONS.read_text(encoding="utf-8")
    matches = list(HEADING.finditer(text))
    entries: dict[str, tuple[str, list[str]]] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end() : end]
        lines = [line for line in body.splitlines() if line.strip() and line.strip() != "---"]
        entries[match.group(1)] = (match.group(2), lines)
    return entries


def test_decision_log_exists() -> None:
    assert DECISIONS.is_file()


def test_initial_decisions_are_present_in_order() -> None:
    ids = list(_entries())
    assert ids[: len(EXPECTED_TOPICS)] == list(EXPECTED_TOPICS)


@pytest.mark.parametrize(("decision_id", "topic"), EXPECTED_TOPICS.items())
def test_decision_title_matches_topic(decision_id: str, topic: str) -> None:
    title, _ = _entries()[decision_id]
    assert topic in title.lower()


@pytest.mark.parametrize("decision_id", EXPECTED_TOPICS)
def test_decision_uses_template_fields(decision_id: str) -> None:
    _, lines = _entries()[decision_id]
    body = "\n".join(lines)
    missing = [field for field in REQUIRED_FIELDS if field not in body]
    assert not missing, f"{decision_id} is missing fields: {missing}"


@pytest.mark.parametrize("decision_id", EXPECTED_TOPICS)
def test_decision_is_four_to_eight_lines(decision_id: str) -> None:
    _, lines = _entries()[decision_id]
    assert 4 <= len(lines) <= 8, f"{decision_id} has {len(lines)} lines"


def test_decision_log_has_no_em_dash() -> None:
    assert "—" not in DECISIONS.read_text(encoding="utf-8")


# Milestone 9 (T9.3): complete log, every decision with context, options, choice and consequences.


def test_decision_log_has_at_least_ten_decisions() -> None:
    assert len(_entries()) >= 10


def test_every_decision_uses_template_fields() -> None:
    incomplete = {
        decision_id: [field for field in REQUIRED_FIELDS if field not in "\n".join(lines)]
        for decision_id, (_, lines) in _entries().items()
    }
    assert not {k: v for k, v in incomplete.items() if v}


def test_decision_ids_are_consecutive() -> None:
    ids = list(_entries())
    assert ids == [f"D-{n:03d}" for n in range(1, len(ids) + 1)]


@pytest.mark.parametrize("topic", ["calibración del juez", "fallos conocidos"])
def test_log_covers_judge_calibration_and_known_failures(topic: str) -> None:
    titles = [title.lower() for title, _ in _entries().values()]
    assert any(topic in title for title in titles), topic


def test_known_failures_link_their_traces() -> None:
    title, lines = next(e for e in _entries().values() if "fallos conocidos" in e[0].lower())
    links = re.findall(r"\]\(([^)]+)\)", "\n".join(lines))
    traces = [link for link in links if "/traces/" in link]
    assert traces, f"{title} needs links to the traces of the failures"
    assert all((DECISIONS.parent / link).resolve().is_file() for link in traces)
