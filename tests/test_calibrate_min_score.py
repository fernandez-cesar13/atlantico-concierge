"""T3.4: the RAG_MIN_SCORE calibration script (question set and threshold suggestion)."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "calibrate_min_score", ROOT / "scripts" / "calibrate_min_score.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["calibrate_min_score"] = module
    spec.loader.exec_module(module)
    return module


calibrate = _load()


def test_question_set_is_19_answerable_and_10_unanswerable() -> None:
    # 15 of milestone 2 plus 4 of the neighbourhood guide from the manual test of 2026-12-10.
    assert len(calibrate.ANSWERABLE) == 19
    assert len(calibrate.UNANSWERABLE) == 10
    for group in (calibrate.ANSWERABLE, calibrate.UNANSWERABLE):
        assert {question.lang for question in group} == {"es", "en", "gl"}


def test_separable_scores_give_the_midpoint() -> None:
    suggestion = calibrate.suggest_threshold([0.6, 0.7, 0.8], [0.2, 0.3, 0.4])
    assert suggestion.separable
    assert suggestion.threshold == pytest.approx(0.5)
    assert suggestion.correct == suggestion.total == 6


def test_overlapping_scores_maximise_correct_and_prefer_lower() -> None:
    suggestion = calibrate.suggest_threshold([0.35, 0.6, 0.7], [0.2, 0.4, 0.5])
    assert not suggestion.separable
    # 0.6 classifies 5 of 6 right (only 0.35 lost); so does nothing lower.
    assert suggestion.threshold == pytest.approx(0.6)
    assert suggestion.correct == 5


def test_main_reports_an_empty_index(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("CHROMA_PATH", str(tmp_path))
    assert calibrate.main([]) == 2
    assert "make ingest" in capsys.readouterr().err


def test_a_candidate_never_rounds_above_the_score_it_comes_from() -> None:
    # Rounded to 0.503, a score of 0.5026 would fall below its own threshold and be lost.
    suggestion = calibrate.suggest_threshold([0.5026, 0.7], [0.3, 0.6])
    assert suggestion.threshold <= 0.5026
    assert suggestion.correct == 3
