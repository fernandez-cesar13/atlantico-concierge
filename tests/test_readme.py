"""Acceptance tests for milestone 9 (T9.1): the final README."""

import re
from pathlib import Path
from urllib.parse import unquote

import pytest

from eval.report import END, START, find_latest_run

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
RESULTS = ROOT / "eval" / "results"

REQUIRED_SECTIONS = [
    "## Demo",
    "## Quick start",
    "## Architecture",
    "## Evaluation results",
    "## Cost and latency",
    "## Repository layout",
    "## Key decisions",
    "## Limitations",
    "## Next steps",
]

LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")


def _readme() -> str:
    return README.read_text(encoding="utf-8")


def _block(text: str, start: str, end: str) -> str:
    return text[text.index(start) + len(start) : text.index(end)].strip("\n")


@pytest.mark.parametrize("heading", REQUIRED_SECTIONS)
def test_readme_has_section(heading: str) -> None:
    assert re.search(rf"^{re.escape(heading)}$", _readme(), flags=re.MULTILINE)


def test_readme_has_pitch_and_english_summary() -> None:
    text = _readme()
    # Pitch of docs/spec.md 1.3, quoted in Spanish.
    assert "se mide con 50 casos de prueba" in text
    assert "A guest assistant for a fictional hotel" in text


def test_readme_has_mermaid_diagram() -> None:
    diagram = re.search(r"```mermaid\n(.+?)```", _readme(), flags=re.DOTALL)
    assert diagram is not None
    for node in ("Chroma", "n8n", "Mailpit", "Bookings"):
        assert node in diagram.group(1)


def test_readme_shows_a_demo_image() -> None:
    images = re.findall(r"!\[[^\]]*\]\(([^)]+\.(?:png|gif))\)", _readme())
    assert images, "the README needs a screenshot or GIF of the demo"
    assert all((ROOT / unquote(image)).is_file() for image in images)


def test_relative_links_resolve() -> None:
    broken = []
    for target in LINK.findall(_readme()):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        path = unquote(target.split("#", 1)[0])
        if not (ROOT / path).exists():
            broken.append(target)
    assert not broken, f"broken links: {broken}"


def test_results_block_is_the_newest_full_run() -> None:
    run = find_latest_run(RESULTS)
    assert run is not None, "the published full run must be in the repository"
    published = (run / "latest.md").read_text(encoding="utf-8").strip("\n")
    assert _block(_readme(), START, END) == published
    assert (RESULTS / "latest.md").read_text(encoding="utf-8").strip("\n") == published


def test_published_run_keeps_its_failures_and_traces() -> None:
    run = find_latest_run(RESULTS)
    assert run is not None
    for name in ("summary.json", "results.jsonl", "report.md"):
        assert (run / name).is_file()
    assert any((run / "traces").glob("*.json"))


def test_readme_has_no_em_dash() -> None:
    assert "—" not in _readme()
