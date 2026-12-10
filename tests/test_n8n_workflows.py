"""Checks of the n8n workflow and credential JSON files (docs/spec.md 9.3, T5.2 to T5.5).

Each workflow is valid JSON, carries no secret and has the nodes the spec names. Running them
needs the Docker stack: see tests/test_n8n_stack.py (``pytest -m n8n``).
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS_DIR = ROOT / "n8n" / "workflows"
CREDENTIALS_DIR = ROOT / "n8n" / "credentials"

EXPECTED_NODES = {
    "handoff_notify": {
        "Webhook",
        "Validate secret",
        "Validate payload",
        "Set subject and body",
        "Switch urgency",
        "Send email",
        "Slack?",
        "Send Slack",
        "Respond to Webhook",
        "Respond 401",
        "Respond 400",
    },
    "daily_manager_summary": {
        "Schedule Trigger",
        "Manual Trigger",
        "Compute date",
        "HTTP Request",
        "IF has activity",
        "Format email",
        "Send email",
        "Send no activity email",
    },
    "error_alert": {"Error Trigger", "Format alert", "Send email"},
}
ERROR_WORKFLOW = "error_alert"

# Patterns of real credentials that must never reach a versioned JSON.
SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),  # AWS access key id
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),  # OpenAI style key
    re.compile(r"xox[abprs]-[A-Za-z0-9-]+"),  # Slack token
    re.compile(r"hooks\.slack\.com/services/"),  # Slack webhook URL
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"change-me"),  # placeholder of .env.example copied by mistake
]
SECRET_HEADERS = {"x-webhook-secret", "x-internal-key", "x-api-key", "authorization"}


def _workflow_files() -> list[Path]:
    return sorted(WORKFLOWS_DIR.glob("*.json"))


def _load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _nodes(workflow: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {node["name"]: node for node in workflow["nodes"]}


def _strings(value: Any) -> list[str]:
    """Every string inside a JSON value, keys included."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for key, item in value.items() for s in [key, *_strings(item)]]
    if isinstance(value, list):
        return [s for item in value for s in _strings(item)]
    return []


@pytest.fixture(scope="module")
def workflows() -> dict[str, dict[str, Any]]:
    return {path.stem: _load(path) for path in _workflow_files()}


def test_expected_workflows_exist(workflows: dict[str, dict[str, Any]]) -> None:
    assert EXPECTED_NODES.keys() <= workflows.keys()


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_workflow_file_is_named_after_the_workflow(path: Path) -> None:
    workflow = _load(path)
    assert workflow["name"] == path.stem
    assert re.fullmatch(r"[A-Za-z0-9]{16}", workflow["id"]), "fixed 16 character id (9.3)"


def test_workflow_ids_are_unique(workflows: dict[str, dict[str, Any]]) -> None:
    ids = [workflow["id"] for workflow in workflows.values()]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_workflow_has_no_secrets(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert "password" not in text.lower()
    for pattern in SECRET_PATTERNS:
        assert not pattern.search(text), f"{path.name} matches {pattern.pattern}"
    for node in _load(path)["nodes"]:
        assert "pinData" not in node
        for header in _header_parameters(node):
            if header["name"].lower() in SECRET_HEADERS:
                assert str(header["value"]).startswith("={{ $env."), (
                    f"{node['name']}: header {header['name']} must read the value from $env"
                )


def _header_parameters(node: dict[str, Any]) -> list[dict[str, Any]]:
    headers = node.get("parameters", {}).get("headerParameters", {}).get("parameters", [])
    return list(headers)


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_workflow_has_no_pinned_or_static_data(path: Path) -> None:
    workflow = _load(path)
    assert not workflow.get("pinData"), "pinned data would export test payloads"
    assert not workflow.get("staticData")


@pytest.mark.parametrize("name", sorted(EXPECTED_NODES))
def test_workflow_has_expected_nodes(workflows: dict[str, dict[str, Any]], name: str) -> None:
    missing = EXPECTED_NODES[name] - _nodes(workflows[name]).keys()
    assert not missing, f"{name} is missing nodes: {sorted(missing)}"


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_connections_point_to_existing_nodes(path: Path) -> None:
    workflow = _load(path)
    names = _nodes(workflow).keys()
    for source, outputs in workflow["connections"].items():
        assert source in names, f"connection from unknown node {source}"
        for branch in outputs["main"]:
            for link in branch or []:
                assert link["node"] in names, f"connection to unknown node {link['node']}"


def _send_email_nodes(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    return [n for n in workflow["nodes"] if n["type"] == "n8n-nodes-base.emailSend"]


@pytest.mark.parametrize("path", _workflow_files(), ids=lambda p: p.name)
def test_emails_use_the_smtp_template_without_attribution(path: Path) -> None:
    template = _load(CREDENTIALS_DIR / "smtp.template.json")
    for node in _send_email_nodes(_load(path)):
        assert node["credentials"]["smtp"]["id"] == template["id"]
        assert node["parameters"]["options"]["appendAttribution"] is False
        assert node["parameters"]["toEmail"].startswith("={{ $env.")


# --- handoff_notify (9.1) ------------------------------------------------------------------


def test_handoff_webhook_contract(workflows: dict[str, dict[str, Any]]) -> None:
    webhook = _nodes(workflows["handoff_notify"])["Webhook"]
    assert webhook["type"] == "n8n-nodes-base.webhook"
    assert webhook["parameters"]["path"] == "handoff"
    assert webhook["parameters"]["httpMethod"] == "POST"
    assert webhook["parameters"]["responseMode"] == "responseNode"


def test_handoff_secret_is_compared_with_the_environment(
    workflows: dict[str, dict[str, Any]],
) -> None:
    check = json.dumps(_nodes(workflows["handoff_notify"])["Validate secret"]["parameters"])
    assert "x-webhook-secret" in check
    assert "$env.HANDOFF_WEBHOOK_SECRET" in check


def test_handoff_error_responses(workflows: dict[str, dict[str, Any]]) -> None:
    nodes = _nodes(workflows["handoff_notify"])
    assert nodes["Respond 401"]["parameters"]["options"]["responseCode"] == 401
    assert nodes["Respond 400"]["parameters"]["options"]["responseCode"] == 400
    connections = workflows["handoff_notify"]["connections"]
    true_branch, false_branch = connections["Validate secret"]["main"]
    assert [link["node"] for link in false_branch] == ["Respond 401"]
    assert [link["node"] for link in true_branch] == ["Validate payload"]
    true_branch, false_branch = connections["Validate payload"]["main"]
    assert [link["node"] for link in false_branch] == ["Respond 400"]


def test_handoff_payload_check_covers_required_fields(
    workflows: dict[str, dict[str, Any]],
) -> None:
    check = json.dumps(_nodes(workflows["handoff_notify"])["Validate payload"]["parameters"])
    for field in ("ticket_id", "category", "urgency", "summary"):
        assert field in check


def test_handoff_slack_only_when_configured(workflows: dict[str, dict[str, Any]]) -> None:
    nodes = _nodes(workflows["handoff_notify"])
    assert "$env.SLACK_WEBHOOK_URL" in json.dumps(nodes["Slack?"]["parameters"])
    assert nodes["Send Slack"]["parameters"]["url"] == "={{ $env.SLACK_WEBHOOK_URL }}"


def test_slack_failure_does_not_fail_the_handoff(workflows: dict[str, dict[str, Any]]) -> None:
    """The email already went out: a 500 would make the agent resend it (Q-028)."""
    nodes = _nodes(workflows["handoff_notify"])
    assert nodes["Send Slack"]["onError"] == "continueRegularOutput"
    assert (
        "$('Send Slack').first().json.error"
        in nodes["Respond to Webhook"]["parameters"]["responseBody"]
    )


# --- daily_manager_summary (9.2) -----------------------------------------------------------


def test_daily_summary_runs_at_eight_in_madrid(workflows: dict[str, dict[str, Any]]) -> None:
    workflow = workflows["daily_manager_summary"]
    rule = _nodes(workflow)["Schedule Trigger"]["parameters"]["rule"]["interval"]
    assert rule == [{"field": "days", "triggerAtHour": 8}]
    assert workflow["settings"]["timezone"] == "Europe/Madrid"


def test_daily_summary_asks_the_agent_for_yesterday(workflows: dict[str, dict[str, Any]]) -> None:
    nodes = _nodes(workflows["daily_manager_summary"])
    assert "minus({ days: 1 })" in json.dumps(nodes["Compute date"]["parameters"])
    request = nodes["HTTP Request"]
    assert request["parameters"]["url"] == "={{ $env.AGENT_BASE_URL }}/internal/summary/daily"
    assert _header_parameters(request) == [
        {"name": "X-Internal-Key", "value": "={{ $env.INTERNAL_API_KEY }}"}
    ]
    assert request["retryOnFail"] is True
    assert request["maxTries"] == 3


def test_daily_summary_goes_to_the_manager(workflows: dict[str, dict[str, Any]]) -> None:
    nodes = _nodes(workflows["daily_manager_summary"])
    for name in ("Send email", "Send no activity email"):
        assert nodes[name]["parameters"]["toEmail"] == "={{ $env.MANAGER_EMAIL }}"
    connections = workflows["daily_manager_summary"]["connections"]
    active, inactive = connections["IF has activity"]["main"]
    assert [link["node"] for link in active] == ["Format email"]
    assert [link["node"] for link in inactive] == ["Send no activity email"]


def test_daily_summary_email_has_every_section(workflows: dict[str, dict[str, Any]]) -> None:
    code = _nodes(workflows["daily_manager_summary"])["Format email"]["parameters"]["jsCode"]
    for field in (
        "narrative",
        "conversations",
        "turns",
        "languages",
        "top_topics",
        "handoffs",
        "unanswered_questions",
        "bookings_requested",
        "ai_cost_usd",
        "avg_latency_ms",
    ):
        assert field in code, f"the email leaves out {field}"


# --- error_alert (9.4) -----------------------------------------------------------------------


def test_error_alert_is_the_error_workflow_of_the_others(
    workflows: dict[str, dict[str, Any]],
) -> None:
    error_id = workflows[ERROR_WORKFLOW]["id"]
    for name, workflow in workflows.items():
        if name != ERROR_WORKFLOW:
            assert workflow["settings"].get("errorWorkflow") == error_id, name


def test_error_alert_tells_the_maintainer_what_failed(
    workflows: dict[str, dict[str, Any]],
) -> None:
    nodes = _nodes(workflows[ERROR_WORKFLOW])
    assert nodes["Error Trigger"]["type"] == "n8n-nodes-base.errorTrigger"
    assert nodes["Send email"]["parameters"]["toEmail"] == "={{ $env.MAINTAINER_EMAIL }}"
    code = nodes["Format alert"]["parameters"]["jsCode"]
    for field in ("n8n workflow failed", "workflow.name", "lastNodeExecuted", "error"):
        assert field in code


# --- Credential templates --------------------------------------------------------------------


def test_smtp_template_points_at_mailpit_without_secrets() -> None:
    template = _load(CREDENTIALS_DIR / "smtp.template.json")
    assert template["type"] == "smtp"
    assert re.fullmatch(r"[A-Za-z0-9]{16}", template["id"])
    data = template["data"]
    assert data["host"] == "mailpit"
    assert data["port"] == 1025
    assert data["user"] == ""
    assert data["password"] == ""


@pytest.mark.parametrize("path", sorted(CREDENTIALS_DIR.glob("*.json")), ids=lambda p: p.name)
def test_credential_templates_have_empty_secrets(path: Path) -> None:
    data = _load(path)["data"]
    for key, value in data.items():
        if re.search(r"password|secret|token|key", key, flags=re.IGNORECASE):
            assert value == "", f"{path.name}: {key} must be empty in a template"
    for text in _strings(data):
        for pattern in SECRET_PATTERNS:
            assert not pattern.search(text)
