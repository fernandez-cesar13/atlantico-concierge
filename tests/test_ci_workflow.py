"""Acceptance tests for milestone 0 (T0.2): basic CI workflow.

The workflow is checked as text so no YAML parser is needed as a dependency.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def _workflow() -> str:
    return CI_WORKFLOW.read_text(encoding="utf-8")


def _run_commands() -> list[str]:
    return [m.strip() for m in re.findall(r"^\s*run:\s*(.+)$", _workflow(), flags=re.MULTILINE)]


def test_ci_workflow_exists() -> None:
    assert CI_WORKFLOW.is_file()


def test_ci_runs_on_pull_requests() -> None:
    assert re.search(r"^\s*pull_request:", _workflow(), flags=re.MULTILINE)


def test_ci_installs_from_the_lockfile() -> None:
    assert "make sync" in _run_commands()


def test_ci_runs_ruff_and_pytest_through_make() -> None:
    commands = _run_commands()
    assert "make lint" in commands
    assert "make test" in commands


def test_ci_uses_python_312() -> None:
    assert re.search(r"python-version:\s*[\"']?3\.12", _workflow())


def test_ci_has_no_inline_secrets() -> None:
    workflow = _workflow()
    assert "AWS_SECRET_ACCESS_KEY" not in workflow
    assert "OPENAI_API_KEY" not in workflow


def test_makefile_sync_uses_locked_install() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"^sync:.*\n\t\$\(UV\) sync --locked$", makefile, flags=re.MULTILINE)
