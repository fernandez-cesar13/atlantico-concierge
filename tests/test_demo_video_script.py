"""Acceptance tests for milestone 9 (T9.4): the 2-minute demo video script (docs/spec.md 15)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "docs" / "demo_video_script.md"
SCENE = re.compile(r"^\| (\d):(\d\d) a (\d):(\d\d) \|", flags=re.MULTILINE)
MAX_SECONDS = 120


def _scenes() -> list[tuple[int, int]]:
    text = SCRIPT.read_text(encoding="utf-8")
    return [
        (int(m) * 60 + int(s), int(m2) * 60 + int(s2)) for m, s, m2, s2 in SCENE.findall(text)
    ]


def test_script_has_the_seven_scenes_of_section_15() -> None:
    assert len(_scenes()) == 7


def test_scenes_are_contiguous_and_fit_in_two_minutes() -> None:
    scenes = _scenes()
    assert scenes[0][0] == 0
    assert all(end > start for start, end in scenes)
    assert all(a[1] == b[0] for a, b in zip(scenes, scenes[1:], strict=False))
    assert scenes[-1][1] <= MAX_SECONDS


def test_numbers_on_screen_come_from_the_readme() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    assert "README" in text
    # The narration reads no metric: percentages and costs are only on screen.
    narration = re.findall(r"^\|[^|]+\|[^|]+\| \"(.+)\" \|$", text, flags=re.MULTILINE)
    assert narration
    assert not [line for line in narration if re.search(r"\d+ ?%|USD|€", line)]


def test_readme_links_the_script_until_the_video_is_published() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "docs/demo_video_script.md" in readme or "youtu" in readme


def test_script_has_no_em_dash() -> None:
    assert "—" not in SCRIPT.read_text(encoding="utf-8")
