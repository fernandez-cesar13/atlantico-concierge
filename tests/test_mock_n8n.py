"""The n8n webhook mock used for manual checks until milestone 5."""

import importlib.util
from pathlib import Path
from types import ModuleType

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]

EVENT = {
    "event": "handoff.created",
    "schema_version": 1,
    "ticket_id": "HO-000001",
    "created_at": "2026-12-14T10:41:12Z",
    "conversation_id": "c_1",
    "category": "complaint",
    "urgency": "high",
    "language": "es",
    "reason": "Ruido",
    "summary": "Ruido de obras.",
    "guest_contact": {"name": None, "email": None, "phone": None, "room_number": "312"},
    "booking_id": None,
    "last_messages": [],
    "trace_url": "http://localhost:8000/internal/traces/c_1",
}


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mock_n8n", ROOT / "scripts" / "mock_n8n.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mock_checks_secret_and_schema() -> None:
    client = TestClient(_module().create_app("s3cret"))
    url = "/webhook/handoff"
    assert client.post(url, json=EVENT).status_code == 401
    assert client.post(url, json=EVENT, headers={"X-Webhook-Secret": "bad"}).status_code == 401
    ok = client.post(url, json=EVENT, headers={"X-Webhook-Secret": "s3cret"})
    assert ok.json() == {"received": True, "ticket_id": "HO-000001", "notified": ["mock"]}
    bad = client.post(
        url, json={**EVENT, "urgency": "urgent"}, headers={"X-Webhook-Secret": "s3cret"}
    )
    assert bad.status_code == 422


def test_mock_can_simulate_a_webhook_outage() -> None:
    client = TestClient(_module().create_app("s3cret", fail=True))
    response = client.post("/webhook/handoff", json=EVENT, headers={"X-Webhook-Secret": "s3cret"})
    assert response.status_code == 503
