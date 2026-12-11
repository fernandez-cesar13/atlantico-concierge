"""Acceptance tests for T8.4: light security review (docs/spec.md 12, Hito 8).

No secret in the Git history (gitleaks in CI), .env never committed, and a list of the
dependencies with their exact versions that cannot drift from uv.lock.
"""

import importlib.util
import re
import subprocess
import tomllib
from types import ModuleType
from typing import Any

import pytest

from tests.test_ci_workflow import ROOT, load_workflow

DEPENDENCIES_DOC = ROOT / "docs" / "dependencies.md"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "list_dependencies", ROOT / "scripts" / "list_dependencies.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


list_dependencies = _load_script()


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


# .env out of the repository ------------------------------------------------------------------


@pytest.mark.parametrize("name", [".env", ".env.local", "services/agent/.env"])
def test_env_files_are_ignored(name: str) -> None:
    assert _git("check-ignore", "--quiet", "--no-index", name).returncode == 0


def test_the_example_env_file_is_versioned() -> None:
    assert _git("check-ignore", "--quiet", "--no-index", ".env.example").returncode == 1
    assert ".env.example" in _git("ls-files").stdout.splitlines()


def test_no_env_file_was_ever_committed() -> None:
    log = _git("log", "--all", "--format=", "--name-only")
    assert log.returncode == 0
    committed = {
        path
        for path in log.stdout.splitlines()
        if re.search(r"(^|/)\.env(\.|$)", path) and not path.endswith(".env.example")
    }
    assert not committed


# Secret scan in CI ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def secrets_job() -> dict[str, Any]:
    job: dict[str, Any] = load_workflow(ROOT / ".github" / "workflows" / "ci.yml")["jobs"][
        "secrets"
    ]
    return job


def test_ci_scans_the_whole_history(secrets_job: dict[str, Any]) -> None:
    checkout = next(s for s in secrets_job["steps"] if "checkout" in s.get("uses", ""))
    assert checkout["with"]["fetch-depth"] == 0


def test_ci_runs_a_verified_gitleaks_on_git_history_with_redaction(
    secrets_job: dict[str, Any],
) -> None:
    script = "\n".join(str(s["run"]) for s in secrets_job["steps"] if "run" in s)
    assert re.search(r"gitleaks_\d+\.\d+\.\d+_linux_x64\.tar\.gz", script), "pin a release"
    assert re.search(r"[0-9a-f]{64} .*\| sha256sum (-c|--check)", script), "verify the download"
    assert re.search(r"gitleaks git .*--redact", script)


def test_make_secrets_scan_uses_a_pinned_gitleaks_image() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert re.search(
        r"^GITLEAKS_IMAGE := ghcr\.io/gitleaks/gitleaks:v\d+\.\d+\.\d+@sha256:", makefile, re.M
    )
    recipe = re.search(r"^secrets-scan:.*\n((?:\t.*\n)+)", makefile, flags=re.MULTILINE)
    assert recipe and "git /repo" in recipe.group(1) and "--redact" in recipe.group(1)


# Dependencies with versions ------------------------------------------------------------------


def _locked_versions() -> dict[str, str]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    return {package["name"]: package["version"] for package in lock["package"]}


def _direct_dependencies() -> set[str]:
    names = set()
    for path in [
        ROOT / "pyproject.toml",
        *ROOT.glob("*/pyproject.toml"),
        *ROOT.glob("services/*/pyproject.toml"),
    ]:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        specs = data.get("project", {}).get("dependencies", [])
        specs += [s for group in data.get("dependency-groups", {}).values() for s in group]
        names |= {re.split(r"[\[<>=~!; ]", spec, maxsplit=1)[0].lower() for spec in specs}
    return names - {"agent", "bookings", "eval"}


def test_the_dependency_list_is_up_to_date() -> None:
    assert DEPENDENCIES_DOC.is_file(), "missing docs/dependencies.md: run make deps"
    assert DEPENDENCIES_DOC.read_text(encoding="utf-8") == list_dependencies.render(), (
        "docs/dependencies.md is out of date: run make deps and commit the result"
    )


def test_every_direct_dependency_is_listed_with_its_locked_version() -> None:
    text = DEPENDENCIES_DOC.read_text(encoding="utf-8")
    locked = _locked_versions()
    for name in _direct_dependencies():
        assert f"| `{name}` | {locked[name]} |" in text, name


def test_the_list_names_the_pinned_images_and_actions() -> None:
    text = DEPENDENCIES_DOC.read_text(encoding="utf-8")
    for image in ("n8nio/n8n:3.5.4", "axllent/mailpit:v1.34.1", "python:3.12.16-slim-trixie"):
        assert image in text
    assert re.search(r"`actions/checkout` \| v\d+\.\d+\.\d+ \| `[0-9a-f]{40}`", text)
