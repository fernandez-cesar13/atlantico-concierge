"""T7.5: report.md, README update between markers and version comparison (docs/spec.md 10.3)."""

import json
from pathlib import Path
from typing import Any

import pytest

from eval.dataset.schema import DEFAULT_DATASET, load_cases
from eval.metrics import score_case, summarize
from eval.report import (
    MarkersNotFoundError,
    compare,
    find_latest_run,
    main,
    render_latest,
    render_report,
    update_readme,
)

TABLE_HEADER = (
    "| Categoría | Casos | Corrección | Fundamentación | Inventadas | Herramienta+args "
    "| Derivación P/R | Latencia p50 | Coste medio |"
)


def _scored(reply_for_failures: str = "No sé.") -> list[dict[str, Any]]:
    """The 50 cases: tool and factual cases pass on their expected facts, others do not."""
    scored = []
    for case in load_cases(DEFAULT_DATASET):
        facts = [*case.expect.answer.must_include_facts, *case.expect.answer.computed_facts]
        reply = " ".join(facts) if facts else reply_for_failures
        calls = [
            {"name": tool.name, "input": tool.args_match, "is_error": False}
            for tool in case.expect.tools
        ]
        result = {
            "case_id": case.id,
            "mode": "live",
            "turns": [{"reply": reply, "latency_ms": 2000, "flags": [], "citations": []}],
            "final_reply": reply,
            "tool_calls": calls,
            "handoff": {"created": case.expect.handoff.expected, "ticket_ids": []},
            "cost_usd": 0.002,
            "error": None,
        }
        scored.append(score_case(case, result))
    return scored


def _summary(scored: list[dict[str, Any]], **run: Any) -> dict[str, Any]:
    summary = summarize(scored)
    summary["run"] = {
        "prompt_version": "v1",
        "mode": "live",
        "provider": "bedrock",
        "model_ids": ["eu.anthropic.claude-haiku-5-5"],
        "cases": len(scored),
        "started_at": "2026-12-11T10:00:00+00:00",
        "judge": {"enabled": False, "verdicts": 0, "invalid": 0, "cost_usd": None},
        **run,
    }
    return summary


@pytest.fixture(scope="module")
def scored() -> list[dict[str, Any]]:
    return _scored()


def test_report_has_the_global_and_per_category_table(scored: list[dict[str, Any]]) -> None:
    report = render_report(_summary(scored), scored)
    assert TABLE_HEADER in report
    for category in ("factual_es", "tool_calls", "multi_turn"):
        assert f"| {category} |" in report
    assert "| **Total** | 50 |" in report
    assert "| Ciegos | 10 |" in report


def test_report_lists_the_failures_with_a_link_to_their_trace(
    scored: list[dict[str, Any]],
) -> None:
    report = render_report(_summary(scored), scored)
    failed = [r for r in scored if not r["passed"]]
    assert failed
    for record in failed:
        assert f"[traza](traces/{record['case_id']}.json)" in report


def test_report_compares_the_metrics_with_the_targets_of_10_2(
    scored: list[dict[str, Any]],
) -> None:
    report = render_report(_summary(scored), scored)
    for name in ("Herramienta y argumentos", "Recall de derivación", "Resistencia a inyección"):
        assert name in report
    assert "Limitaciones" in report


def test_metrics_without_data_are_shown_as_a_dash(scored: list[dict[str, Any]]) -> None:
    """Without judge there is no groundedness: a dash, never 0 %."""
    latest = render_latest(_summary(scored))
    total = next(line for line in latest.splitlines() if line.startswith("| **Total**"))
    assert total.split("|")[4].strip() == "-"


def test_latest_says_when_and_with_which_model(scored: list[dict[str, Any]]) -> None:
    latest = render_latest(_summary(scored))
    assert "2026-12-11" in latest and "eu.anthropic.claude-haiku-5-5" in latest
    assert "v1" in latest


def test_update_readme_replaces_only_between_markers() -> None:
    readme = "# Title\n\nintro\n<!-- EVAL:START -->\nold table\n<!-- EVAL:END -->\n\nfooter\n"
    updated = update_readme(readme, "| new | table |\n")
    assert "old table" not in updated
    assert updated.startswith("# Title\n\nintro\n<!-- EVAL:START -->\n| new | table |\n")
    assert updated.endswith("<!-- EVAL:END -->\n\nfooter\n")
    assert update_readme(updated, "| new | table |\n") == updated


def test_update_readme_without_markers_fails() -> None:
    with pytest.raises(MarkersNotFoundError):
        update_readme("# Title\n", "x")


def test_the_repository_readme_has_the_markers() -> None:
    readme = (DEFAULT_DATASET.parents[2] / "README.md").read_text(encoding="utf-8")
    assert "<!-- EVAL:START -->" in readme and "<!-- EVAL:END -->" in readme


def _write_run(root: Path, name: str, summary: dict[str, Any]) -> Path:
    run = root / name
    run.mkdir(parents=True)
    (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    (run / "latest.md").write_text(render_latest(summary), encoding="utf-8")
    return run


def test_find_latest_run_takes_the_newest_full_live_run(
    tmp_path: Path, scored: list[dict[str, Any]]
) -> None:
    _write_run(tmp_path, "20261211T100000Z_v1", _summary(scored))
    newest = _write_run(tmp_path, "20261211T120000Z_v1", _summary(scored))
    _write_run(tmp_path, "20261211T130000Z_v1", _summary(scored[:10], mode="replay"))
    _write_run(tmp_path, "20261211T140000Z_v2", _summary(scored, prompt_version="v2"))
    assert find_latest_run(tmp_path, "v1") == newest
    assert find_latest_run(tmp_path, "v3") is None


def test_compare_shows_the_differences_between_versions(scored: list[dict[str, Any]]) -> None:
    better = _scored(reply_for_failures="No tengo esa información; recepción puede ayudarte.")
    table = compare(_summary(scored), _summary(better, prompt_version="v2"))
    assert "| Métrica | v1 | v2 | Diferencia |" in table
    assert "pp" in table  # differences of rates in percentage points
    assert "| out_of_scope |" in table


def test_cli_readme_updates_the_readme_from_a_run(
    tmp_path: Path, scored: list[dict[str, Any]]
) -> None:
    run = _write_run(tmp_path / "results", "20261211T120000Z_v1", _summary(scored))
    readme = tmp_path / "README.md"
    readme.write_text("# T\n<!-- EVAL:START -->\n<!-- EVAL:END -->\n", encoding="utf-8")
    latest = tmp_path / "results" / "latest.md"
    code = main(["readme", "--run", str(run), "--readme", str(readme), "--latest", str(latest)])
    assert code == 0
    assert TABLE_HEADER in readme.read_text(encoding="utf-8")
    assert latest.read_text(encoding="utf-8") == (run / "latest.md").read_text(encoding="utf-8")


def test_cli_compare_writes_the_table(tmp_path: Path, scored: list[dict[str, Any]]) -> None:
    _write_run(tmp_path, "20261211T120000Z_v1", _summary(scored))
    _write_run(tmp_path, "20261211T130000Z_v2", _summary(scored, prompt_version="v2"))
    code = main(["compare", "v1", "v2", "--results", str(tmp_path)])
    assert code == 0
    assert "| Métrica | v1 | v2 |" in (tmp_path / "compare_v1_v2.md").read_text(encoding="utf-8")


def test_cli_compare_without_a_run_fails(tmp_path: Path) -> None:
    assert main(["compare", "v1", "v2", "--results", str(tmp_path)]) == 1
