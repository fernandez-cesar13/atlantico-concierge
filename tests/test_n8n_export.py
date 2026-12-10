"""T5.5: ``make n8n-export`` turns n8n's export into the versioned files of n8n/workflows."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_script() -> ModuleType:
    path = ROOT / "scripts" / "n8n_export.py"
    spec = importlib.util.spec_from_file_location("n8n_export", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


n8n_export = _load_script()

NODE = {
    "id": "n1",
    "name": "Webhook",
    "type": "n8n-nodes-base.webhook",
    "typeVersion": 2.1,
    "position": [0, 0],
    "parameters": {"path": "handoff"},
}


def exported(**extra: Any) -> dict[str, Any]:
    """What ``n8n export:workflow --backup`` writes in n8n 3.5.4 (verified in milestone 5)."""
    return {
        "updatedAt": "2026-12-10T03:04:58.997Z",
        "createdAt": "2026-12-10T03:04:58.997Z",
        "id": "handoffNotify001",
        "name": "handoff_notify",
        "description": None,
        "active": True,
        "isArchived": False,
        "nodes": [NODE],
        "connections": {},
        "settings": {"executionOrder": "v1", "errorWorkflow": "errorAlert000001"},
        "staticData": None,
        "meta": None,
        "nodeGroups": [],
        "pinData": {},
        "versionId": "be6ce700-2261-4b63-9b89-d460ac6affec",
        "activeVersionId": "be6ce700-2261-4b63-9b89-d460ac6affec",
        "versionCounter": 1,
        "triggerCount": 1,
        "sourceWorkflowId": None,
        "shared": [{"role": "workflow:owner", "projectId": "XiPba3iruLSMgKPo"}],
        "tags": [],
        "versionMetadata": {"name": None, "description": None},
        **extra,
    }


def test_normalize_keeps_only_what_import_needs() -> None:
    assert n8n_export.normalize(exported()) == {
        "id": "handoffNotify001",
        "name": "handoff_notify",
        "active": False,
        "nodes": [NODE],
        "connections": {},
        "settings": {"executionOrder": "v1", "errorWorkflow": "errorAlert000001"},
        "pinData": {},
        "tags": [],
    }


def test_normalize_drops_pinned_data_and_keeps_tag_names() -> None:
    workflow = n8n_export.normalize(
        exported(
            pinData={"Webhook": [{"json": {"secret": "x"}}]},
            tags=[{"id": "t1", "name": "demo", "createdAt": "2026-12-10"}],
        )
    )
    assert workflow["pinData"] == {}
    assert workflow["tags"] == [{"name": "demo"}]


def test_export_writes_one_file_per_workflow_named_after_it(tmp_path: Path) -> None:
    source, target = tmp_path / "export", tmp_path / "workflows"
    source.mkdir()
    target.mkdir()
    (source / "handoffNotify001.json").write_text(json.dumps(exported()), encoding="utf-8")
    archived = exported(id="oldWorkflow00001", name="old", isArchived=True)
    (source / "oldWorkflow00001.json").write_text(json.dumps(archived), encoding="utf-8")

    assert n8n_export.main([str(source), str(target)]) == 0

    assert sorted(p.name for p in target.iterdir()) == ["handoff_notify.json"]
    text = (target / "handoff_notify.json").read_bytes().decode("utf-8")
    assert "\r\n" not in text
    assert text.endswith("}\n")
    assert json.loads(text)["id"] == "handoffNotify001"


def test_export_refuses_a_workflow_with_a_secret(tmp_path: Path) -> None:
    source, target = tmp_path / "export", tmp_path / "workflows"
    source.mkdir()
    target.mkdir()
    node = {**NODE, "parameters": {"url": "https://hooks.slack.com/services/T000/B000/XXXX"}}
    (source / "a.json").write_text(json.dumps(exported(nodes=[node])), encoding="utf-8")

    with pytest.raises(SystemExit, match="secret"):
        n8n_export.main([str(source), str(target)])
    assert list(target.iterdir()) == []


def test_versioned_workflows_are_already_normalized() -> None:
    for path in sorted((ROOT / "n8n" / "workflows").glob("*.json")):
        workflow = json.loads(path.read_text(encoding="utf-8"))
        assert n8n_export.normalize(workflow) == workflow, path.name
