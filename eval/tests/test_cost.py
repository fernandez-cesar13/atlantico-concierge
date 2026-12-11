"""T9.2: cost and latency report generated from eval/results (docs/spec.md 18)."""

import json
from pathlib import Path
from typing import Any

import pytest

from agent.settings import REPO_ROOT
from eval.cost import (
    COST_DOC,
    DEFAULT_SAMPLES,
    END,
    START,
    cost_figures,
    main,
    render_cost_doc,
    render_readme_block,
)
from eval.report import RESULTS_DIR, find_latest_run

# Tokens per turn of the synthetic run: in 1000, 2000, 3000, 2000 (mean 2000); out 100, 200,
# 300, 0 (mean 150). The fourth case failed at the provider: its turn has no tokens, is left
# out of the means and the case has no cost. Cost and latency come from its summary.json.
TURNS = [[(1000, 100), (2000, 200)], [(3000, 300)], [(2000, 0)], [(0, 0)]]
FAILED_CASE = 3


def _write_run(path: Path, **run: Any) -> Path:
    path.mkdir(parents=True)
    summary = {
        "overall": {
            "cases": 4,
            "latency_p50_ms": 1500.0,
            "latency_p95_ms": 3000.0,
            "cost_mean_usd": 0.01,
            "cost_p95_usd": 0.02,
            "cost_total_usd": 0.03,
        },
        "run": {
            "prompt_version": "v1",
            "mode": "live",
            "model_ids": ["model-x"],
            "cases": 4,
            "started_at": "2026-12-10T17:57:19+00:00",
            "judge": {"enabled": True, "verdicts": 6, "invalid": 0, "cost_usd": 0.005},
            **run,
        },
    }
    (path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    lines = []
    for i, turns in enumerate(TURNS):
        failed = i == FAILED_CASE
        record = {
            "case_id": f"case_{i}",
            "cost_usd": None if failed else 0.01,
            "turns": [
                {"tokens_in": tin, "tokens_out": tout, "error": "HTTP 403" if failed else None}
                for tin, tout in turns
            ],
        }
        lines.append(json.dumps(record))
    (path / "results.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def run(tmp_path: Path) -> Path:
    return _write_run(tmp_path / "20261210T175719Z_v1")


def test_figures_come_from_the_run(run: Path) -> None:
    figures = cost_figures(run)
    assert figures.turns == 5
    assert figures.failed_turns == 1
    assert figures.costed == 3
    assert figures.tokens_in_mean == 2000
    assert figures.tokens_out_mean == 150
    assert figures.cost_mean_usd == pytest.approx(0.01)
    assert figures.run_cost_usd == pytest.approx(0.035)
    assert figures.monthly_estimate_usd == pytest.approx(10.0)
    assert figures.date == "2026-12-10"
    assert figures.models == ["model-x"]


def test_doc_states_date_model_and_extrapolation(run: Path) -> None:
    doc = render_cost_doc(cost_figures(run), [])
    for text in ("2026-12-10", "`model-x`", "2000", "150", "0,0100 USD", "0,0200 USD",
                 "0,0350 USD", "1,5 s", "3,0 s", "10,00 USD", "extrapolación",
                 "3 de 4 conversaciones", "1 turno con error"):  # fmt: skip
        assert text in doc, text
    assert "—" not in doc


def test_doc_lists_the_samples(run: Path, tmp_path: Path) -> None:
    sample = _write_run(tmp_path / "sample_v2", prompt_version="v2", model_ids=["model-y"])
    doc = render_cost_doc(cost_figures(run), [cost_figures(sample)])
    assert "`model-y`" in doc
    assert "sample_v2" in doc


def test_readme_block_is_short_and_in_english(run: Path) -> None:
    block = render_readme_block(cost_figures(run))
    for text in ("0.0100 USD", "10.00 USD", "1.5 s", "3.0 s", "2000", "extrapolation"):
        assert text in block, text
    assert "docs/cost_and_latency.md" in block


def test_main_writes_the_doc_and_the_readme_block(run: Path, tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(f"# x\n\n{START}\nold\n{END}\n", encoding="utf-8")
    doc = tmp_path / "cost.md"
    assert main(["--run", str(run), "--doc", str(doc), "--readme", str(readme)]) == 0
    assert "0,0350 USD" in doc.read_text(encoding="utf-8")
    assert "0.0100 USD" in readme.read_text(encoding="utf-8")
    assert "old" not in readme.read_text(encoding="utf-8")


def test_committed_doc_and_readme_match_the_published_run() -> None:
    """No number is written by hand: make cost-report regenerates both files the same."""
    latest = find_latest_run(RESULTS_DIR)
    assert latest is not None
    figures = cost_figures(latest)
    samples = [cost_figures(RESULTS_DIR / name) for name in DEFAULT_SAMPLES]
    assert COST_DOC.read_text(encoding="utf-8") == render_cost_doc(figures, samples)
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    block = readme[readme.index(START) + len(START) : readme.index(END)].strip("\n")
    assert block == render_readme_block(figures).strip("\n")
