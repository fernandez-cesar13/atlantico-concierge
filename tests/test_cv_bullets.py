"""Acceptance tests for milestone 9 (T9.5): CV and cover letter phrases with linked evidence."""

import re
from pathlib import Path
from urllib.parse import unquote

import pytest

from eval.report import RESULTS_DIR, find_latest_run

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "cv_and_letter_bullets.md"
COST_DOC = ROOT / "docs" / "cost_and_latency.md"
SECTIONS = ("## Para el CV", "## Para la carta")
LINK = re.compile(r"\]\(([^)\s]+)\)")
FIGURE = re.compile(r"\d+(?:,\d+)? ?(?:%|USD)")


def _section(heading: str) -> str:
    text = DOC.read_text(encoding="utf-8")
    start = text.index(heading) + len(heading)
    end = text.find("\n## ", start)
    return text[start : end if end >= 0 else len(text)]


def _bullets(heading: str) -> list[str]:
    return [line for line in _section(heading).splitlines() if line.startswith("- ")]


@pytest.mark.parametrize("heading", SECTIONS)
def test_section_has_phrases(heading: str) -> None:
    assert _bullets(heading)


@pytest.mark.parametrize("heading", SECTIONS)
def test_every_phrase_links_evidence_in_the_repository(heading: str) -> None:
    for bullet in _bullets(heading):
        local = [
            target
            for target in LINK.findall(bullet)
            if not target.startswith(("http://", "https://", "#"))
        ]
        assert local, f"no evidence linked: {bullet[:80]}"
        for target in local:
            path = (DOC.parent / unquote(target.split("#", 1)[0])).resolve()
            assert path.exists(), f"broken evidence {target} in: {bullet[:80]}"


def test_every_figure_comes_from_the_published_results() -> None:
    run = find_latest_run(RESULTS_DIR)
    assert run is not None
    sources = (run / "report.md").read_text(encoding="utf-8") + COST_DOC.read_text(encoding="utf-8")
    text = DOC.read_text(encoding="utf-8")
    figures = FIGURE.findall(text)
    assert figures, "the evaluation phrase needs its measured figures"
    missing = [f for f in figures if f.replace(" ", "") not in sources.replace(" ", "")]
    assert not missing, f"figures not in eval/results or docs/cost_and_latency.md: {missing}"


def test_azure_and_bedrock_are_not_claimed_as_deployed() -> None:
    """Neither was called live (docs/spec.md 16; Bedrock is blocked, D-020)."""
    phrases = "\n".join(_section(heading) for heading in SECTIONS).lower()
    assert "desplegado" not in phrases
    assert "adaptador para azure openai con pruebas de contrato" in phrases


def test_doc_has_no_em_dash() -> None:
    assert "—" not in DOC.read_text(encoding="utf-8")
