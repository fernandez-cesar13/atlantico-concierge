"""Acceptance tests for the CI workflow: T0.2 (basic CI) and T8.1 (final CI).

The workflow runs on GitHub; these checks read .github/workflows/ci.yml so a broken or
unpinned workflow is caught before it is pushed.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
CI_WORKFLOW = WORKFLOWS / "ci.yml"
REPO = "fernandez-cesar13/atlantico-concierge"
# Each job must finish well inside the 8 minute budget of T8.1; they run in parallel.
MAX_JOB_MINUTES = 8


def load_workflow(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    # YAML 1.1 reads the key "on" as the boolean True.
    if True in data:
        data["on"] = data.pop(True)
    return data


@pytest.fixture(scope="module")
def workflow() -> dict[str, Any]:
    return load_workflow(CI_WORKFLOW)


@pytest.fixture(scope="module")
def jobs(workflow: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = workflow["jobs"]
    return result


def run_commands(job: dict[str, Any]) -> list[str]:
    return [str(step["run"]).strip() for step in job["steps"] if "run" in step]


def all_steps(path: Path) -> list[dict[str, Any]]:
    data = load_workflow(path)
    return [step for job in data["jobs"].values() for step in job.get("steps", [])]


def test_ci_runs_on_pull_requests_and_main(workflow: dict[str, Any]) -> None:
    assert "pull_request" in workflow["on"]
    assert workflow["on"]["push"]["branches"] == ["main"]


def test_ci_token_is_read_only(workflow: dict[str, Any]) -> None:
    assert workflow["permissions"] == {"contents": "read"}


def test_every_python_job_installs_from_the_lockfile(jobs: dict[str, Any]) -> None:
    for name, job in jobs.items():
        if any(command.startswith("make") for command in run_commands(job)):
            assert "make sync" in run_commands(job), f"{name} does not run make sync"


def test_every_python_job_uses_python_312(jobs: dict[str, Any]) -> None:
    for name, job in jobs.items():
        for step in job["steps"]:
            if "setup-uv" in step.get("uses", ""):
                assert str(step["with"]["python-version"]) == "3.12", name


@pytest.mark.parametrize(
    ("job", "command"),
    [
        ("lint", "make lint"),
        ("test", "make coverage"),
        ("eval-smoke", "make eval-smoke"),
        ("contracts", "make check-openapi"),
        ("contracts", "make check-n8n"),
    ],
)
def test_ci_runs_each_check_through_make(jobs: dict[str, Any], job: str, command: str) -> None:
    assert command in run_commands(jobs[job])


def test_ci_builds_the_service_images(jobs: dict[str, Any]) -> None:
    docker = jobs["docker"]
    services = docker["strategy"]["matrix"]["service"]
    assert set(services) == {"agent", "bookings"}
    build = next(step for step in docker["steps"] if "build-push-action" in step.get("uses", ""))
    assert build["with"]["context"] == "."  # Q-007: the workspace uv.lock lives at the root
    assert build["with"]["file"] == "services/${{ matrix.service }}/Dockerfile"
    assert build["with"]["push"] is False
    for service in services:
        assert (ROOT / "services" / service / "Dockerfile").is_file()


def test_ci_validates_the_compose_file(jobs: dict[str, Any]) -> None:
    assert any("docker compose" in c and "config" in c for c in run_commands(jobs["docker"]))


def test_every_job_has_a_short_timeout(jobs: dict[str, Any]) -> None:
    for name, job in jobs.items():
        assert job["timeout-minutes"] <= MAX_JOB_MINUTES, name


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_actions_are_pinned_to_a_commit(path: Path) -> None:
    """A tag can be moved to other code; a full commit SHA cannot (T8.4)."""
    for step in all_steps(path):
        if "uses" in step:
            assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", step["uses"]), step["uses"]


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_workflows_have_no_inline_credentials(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for name in ("AWS_SECRET_ACCESS_KEY", "AWS_ACCESS_KEY_ID", "aws-access-key-id", "API_KEY:"):
        assert name not in text, f"{path.name} mentions {name}"
    assert not re.search(r"AKIA[0-9A-Z]{16}", text)


def test_makefile_sync_uses_locked_install() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"^sync:.*\n\t\$\(UV\) sync --locked$", makefile, flags=re.MULTILINE)


def test_coverage_target_requires_80_percent_on_business_logic() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    recipe = re.search(r"^coverage:.*\n\t(.+)$", makefile, flags=re.MULTILINE)
    assert recipe, "missing make coverage"
    command = recipe.group(1)
    assert "--cov=bookings" in command
    assert "--cov=agent.core" in command
    assert "--cov-fail-under=80" in command


def test_readme_shows_the_ci_badge() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    badge = f"https://github.com/{REPO}/actions/workflows/ci.yml/badge.svg"
    assert badge in readme.split("\n## ")[0], "the badge belongs at the top of the README"
