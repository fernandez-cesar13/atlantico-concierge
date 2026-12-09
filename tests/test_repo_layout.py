"""Acceptance tests for milestone 0 (T0.1): repository skeleton."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    "README.md",
    "CLAUDE.md",
    "LICENSE",
    "Makefile",
    ".env.example",
    ".gitignore",
    ".python-version",
    "pyproject.toml",
    "uv.lock",
    "services/agent/pyproject.toml",
    "services/agent/src/agent/__init__.py",
    "services/bookings/pyproject.toml",
    "services/bookings/src/bookings/__init__.py",
    "eval/pyproject.toml",
    "docs/spec.md",
    "docs/open_questions.md",
]

REQUIRED_DIRS = [
    ".github/workflows",
    "config",
    "data/corpus",
    "data/corpus_adversarial",
    "prompts",
    "services/agent/src/agent",
    "services/agent/static",
    "services/agent/tests",
    "services/bookings/src/bookings",
    "services/bookings/tests",
    "n8n/workflows",
    "n8n/credentials",
    "eval/dataset",
    "eval/cassettes",
    "eval/results",
    "eval/tests",
    "docs/schemas",
    "docs/img",
    "scripts",
]

# Section 11 of docs/spec.md: mandatory Makefile commands.
REQUIRED_MAKE_TARGETS = [
    "up",
    "down",
    "ingest",
    "test",
    "lint",
    "eval-smoke",
    "eval",
    "eval-record",
    "eval-readme",
    "eval-compare",
    "n8n-export",
    "n8n-import",
    "seed-demo-conversations",
    "demo",
]

# Section 11 of docs/spec.md: variables documented in .env.example.
REQUIRED_ENV_VARS = [
    "ENV",
    "FIXED_TODAY",
    "LOG_LEVEL",
    "DEBUG_TRACE",
    "LLM_PROVIDER",
    "EMBEDDING_PROVIDER",
    "PROMPT_VERSION",
    "AWS_REGION",
    "AWS_PROFILE",
    "BEDROCK_MODEL_ID",
    "BEDROCK_JUDGE_MODEL_ID",
    "BEDROCK_EMBEDDING_MODEL_ID",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_DEPLOYMENT",
    "AZURE_OPENAI_API_VERSION",
    "CHROMA_PATH",
    "RAG_TOP_K",
    "RAG_MIN_SCORE",
    "BOOKINGS_BASE_URL",
    "BOOKINGS_API_KEY",
    "INTERNAL_API_KEY",
    "AGENT_BASE_URL",
    "N8N_BASE_URL",
    "HANDOFF_WEBHOOK_SECRET",
    "RECEPTION_EMAIL",
    "MANAGER_EMAIL",
    "SLACK_WEBHOOK_URL",
    "GENERIC_TIMEZONE",
]

# Variables that hold credentials: .env.example must never carry a real value.
SECRET_ENV_VARS = {
    "OPENAI_API_KEY": "",
    "AZURE_OPENAI_API_KEY": "",
    "BOOKINGS_API_KEY": "change-me",
    "INTERNAL_API_KEY": "change-me",
    "HANDOFF_WEBHOOK_SECRET": "change-me",
}


def _parse_env_example() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, value = stripped.partition("=")
        assert sep, f"malformed line in .env.example: {line!r}"
        values[key] = value
    return values


@pytest.mark.parametrize("relative_path", REQUIRED_FILES)
def test_required_file_exists(relative_path: str) -> None:
    assert (ROOT / relative_path).is_file(), f"missing file: {relative_path}"


@pytest.mark.parametrize("relative_path", REQUIRED_DIRS)
def test_required_dir_exists(relative_path: str) -> None:
    assert (ROOT / relative_path).is_dir(), f"missing directory: {relative_path}"


@pytest.mark.parametrize("relative_path", [".env", "services/agent/.env", ".venv/x"])
def test_secret_and_local_files_are_git_ignored(relative_path: str) -> None:
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "--quiet", relative_path],
        cwd=ROOT,
        check=False,
    )
    assert result.returncode == 0, f"{relative_path} is not ignored by git"


def test_env_example_is_not_git_ignored() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "--quiet", ".env.example"],
        cwd=ROOT,
        check=False,
    )
    assert result.returncode == 1, ".env.example must be versioned"


def test_makefile_declares_mandatory_targets() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    declared = set(re.findall(r"^([A-Za-z0-9_.-]+):", makefile, flags=re.MULTILINE))
    missing = [target for target in REQUIRED_MAKE_TARGETS if target not in declared]
    assert not missing, f"Makefile is missing targets: {missing}"


def test_env_example_documents_required_variables() -> None:
    values = _parse_env_example()
    missing = [name for name in REQUIRED_ENV_VARS if name not in values]
    assert not missing, f".env.example is missing variables: {missing}"


def test_env_example_has_no_real_secrets() -> None:
    values = _parse_env_example()
    for name, placeholder in SECRET_ENV_VARS.items():
        assert values[name] == placeholder, f"{name} must stay as {placeholder!r}"


def test_python_version_is_pinned_to_312() -> None:
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12"
