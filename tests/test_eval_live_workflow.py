"""Acceptance tests for T8.2: the manual eval-live workflow with OIDC (docs/spec.md 10.4).

The workflow assumes an IAM role that César creates; the repository only names it through a
GitHub variable and never holds AWS keys.
"""

import json
import re
from typing import Any

import pytest

from tests.test_ci_workflow import REPO, ROOT, load_workflow, run_commands

EVAL_LIVE = ROOT / ".github" / "workflows" / "eval-live.yml"
RUNBOOK = ROOT / "docs" / "runbook.md"


@pytest.fixture(scope="module")
def workflow() -> dict[str, Any]:
    return load_workflow(EVAL_LIVE)


@pytest.fixture(scope="module")
def job(workflow: dict[str, Any]) -> dict[str, Any]:
    jobs = workflow["jobs"]
    assert len(jobs) == 1
    result: dict[str, Any] = next(iter(jobs.values()))
    return result


def test_it_only_runs_by_hand(workflow: dict[str, Any]) -> None:
    assert set(workflow["on"]) == {"workflow_dispatch"}


def test_the_token_can_only_read_and_request_an_oidc_token(workflow: dict[str, Any]) -> None:
    assert workflow["permissions"] == {"contents": "read", "id-token": "write"}


def test_runs_never_overlap(workflow: dict[str, Any]) -> None:
    assert workflow["concurrency"]["cancel-in-progress"] is False


def test_aws_access_is_an_assumed_role_from_a_variable(job: dict[str, Any]) -> None:
    step = next(s for s in job["steps"] if "configure-aws-credentials" in s.get("uses", ""))
    assert step["with"]["role-to-assume"] == "${{ vars.AWS_EVAL_ROLE_ARN }}"
    assert not {"aws-access-key-id", "aws-secret-access-key"} & set(step["with"])


def test_it_runs_the_live_evaluation_against_bedrock(job: dict[str, Any]) -> None:
    assert job["env"]["LLM_PROVIDER"] == "bedrock"
    assert job["env"]["EMBEDDING_PROVIDER"] == "bedrock"
    assert any(command.startswith("make eval ") for command in run_commands(job))


def test_inputs_reach_the_shell_through_env_only(job: dict[str, Any]) -> None:
    """``${{ inputs.x }}`` inside ``run`` would let a crafted input inject shell code."""
    for command in run_commands(job):
        assert "${{" not in command, command


def test_the_report_is_uploaded_even_when_the_run_fails(job: dict[str, Any]) -> None:
    step = next(s for s in job["steps"] if "upload-artifact" in s.get("uses", ""))
    assert step["if"] == "always()"
    assert "eval/results/*/report.md" in step["with"]["path"]


def test_a_time_limit_caps_the_cost(job: dict[str, Any]) -> None:
    assert job["timeout-minutes"] <= 30


def _json_blocks(section: str) -> list[dict[str, Any]]:
    return [json.loads(b) for b in re.findall(r"```json\n(.*?)```", section, flags=re.DOTALL)]


@pytest.fixture(scope="module")
def runbook_section() -> str:
    text = RUNBOOK.read_text(encoding="utf-8")
    match = re.search(r"^## Evaluación en GitHub Actions.*?(?=^## |\Z)", text, re.M | re.S)
    assert match, "docs/runbook.md must document the eval-live role"
    return match.group(0)


def test_the_runbook_trust_policy_only_admits_main_of_this_repository(
    runbook_section: str,
) -> None:
    trust = next(b for b in _json_blocks(runbook_section) if "sts:" in json.dumps(b))
    (statement,) = trust["Statement"]
    assert statement["Action"] == "sts:AssumeRoleWithWebIdentity"
    conditions = statement["Condition"]["StringEquals"]
    assert conditions["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    assert conditions["token.actions.githubusercontent.com:sub"] == (
        f"repo:{REPO}:ref:refs/heads/main"
    )


def test_the_runbook_role_can_only_invoke_the_models(runbook_section: str) -> None:
    policy = next(b for b in _json_blocks(runbook_section) if "bedrock:" in json.dumps(b))
    actions = {action for s in policy["Statement"] for action in s["Action"]}
    assert actions == {"bedrock:InvokeModel"}
    for statement in policy["Statement"]:
        assert "*" not in statement["Resource"]


def test_the_runbook_names_the_variable_the_workflow_reads(runbook_section: str) -> None:
    assert "AWS_EVAL_ROLE_ARN" in runbook_section
