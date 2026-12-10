"""Acceptance tests against the running Docker stack (T5.2 to T5.4): ``pytest -m n8n``.

Needs ``make up`` and, in the environment, the same ``HANDOFF_WEBHOOK_SECRET`` as the stack.
``N8N_URL`` (default http://localhost:5678) and ``MAILPIT_URL`` (default
http://localhost:8025) point at the published ports. Excluded by default and in CI.
"""

import os
import time
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.n8n

N8N_URL = os.environ.get("N8N_URL", "http://localhost:5678")
MAILPIT_URL = os.environ.get("MAILPIT_URL", "http://localhost:8025")


def sample_event(ticket_id: str, urgency: str = "high") -> dict[str, Any]:
    """The example event of docs/spec.md 7.3."""
    return {
        "event": "handoff.created",
        "schema_version": 1,
        "ticket_id": ticket_id,
        "created_at": "2026-12-14T10:41:12Z",
        "conversation_id": "c_9f1e0000",
        "category": "complaint",
        "urgency": urgency,
        "language": "es",
        "reason": "Huésped informa de ruido durante la noche y pide compensación",
        "summary": "El huésped de la hab. 312 refiere ruido de obras a las 07:00. "
        "Solicita descuento. Se disculpó el asistente.",
        "guest_contact": {
            "name": "Marta Pereira",
            "email": "marta@example.com",
            "phone": None,
            "room_number": "312",
        },
        "booking_id": "HAV-2026-0012",
        "last_messages": [
            {"role": "user", "text": "Llevo tres noches sin dormir por las obras..."},
            {"role": "assistant", "text": "Lamento lo ocurrido..."},
        ],
        "trace_url": "http://localhost:8000/internal/traces/c_9f1e0000",
    }


def new_ticket() -> str:
    return f"HO-9{uuid.uuid4().int % 100000:05d}"


@pytest.fixture(scope="module")
def secret() -> str:
    value = os.environ.get("HANDOFF_WEBHOOK_SECRET")
    if not value:
        pytest.skip("HANDOFF_WEBHOOK_SECRET is not set")
    return value


@pytest.fixture(scope="module")
def http() -> Iterator[httpx.Client]:
    with httpx.Client(timeout=15) as client:
        try:
            client.get(f"{N8N_URL}/healthz").raise_for_status()
            client.get(f"{MAILPIT_URL}/api/v1/info").raise_for_status()
        except httpx.HTTPError as error:
            pytest.skip(f"the Docker stack is not running (make up): {error}")
        yield client


def find_email(http: httpx.Client, text: str, timeout_s: float = 10) -> dict[str, Any]:
    """The full Mailpit message whose subject contains ``text``, waiting for it to arrive."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        found = http.get(f"{MAILPIT_URL}/api/v1/search", params={"query": f'subject:"{text}"'})
        messages = found.json()["messages"]
        if messages:
            message: dict[str, Any] = http.get(
                f"{MAILPIT_URL}/api/v1/message/{messages[0]['ID']}"
            ).json()
            return message
        time.sleep(0.3)
    raise AssertionError(f"no email with {text!r} in its subject after {timeout_s} s")


def post_handoff(http: httpx.Client, event: dict[str, Any], secret: str | None) -> httpx.Response:
    headers = {"X-Webhook-Secret": secret} if secret is not None else {}
    return http.post(f"{N8N_URL}/webhook/handoff", json=event, headers=headers)


def test_handoff_without_secret_is_401(http: httpx.Client) -> None:
    response = post_handoff(http, sample_event(new_ticket()), None)
    assert response.status_code == 401


def test_handoff_with_wrong_secret_is_401(http: httpx.Client) -> None:
    response = post_handoff(http, sample_event(new_ticket()), "wrong-secret")
    assert response.status_code == 401


@pytest.mark.parametrize("missing", ["ticket_id", "category", "urgency", "summary"])
def test_incomplete_handoff_is_400(http: httpx.Client, secret: str, missing: str) -> None:
    event = sample_event(new_ticket())
    del event[missing]
    assert post_handoff(http, event, secret).status_code == 400


def test_unknown_urgency_is_400(http: httpx.Client, secret: str) -> None:
    event = sample_event(new_ticket(), urgency="urgent")
    assert post_handoff(http, event, secret).status_code == 400


def test_handoff_sends_the_reception_email(http: httpx.Client, secret: str) -> None:
    ticket = new_ticket()
    response = post_handoff(http, sample_event(ticket), secret)
    assert response.status_code == 200
    assert response.json() == {"received": True, "ticket_id": ticket, "notified": ["email"]}

    message = find_email(http, ticket)
    assert message["Subject"] == f"[HIGH] Queja en el chat, {ticket}"
    assert message["To"][0]["Address"] == os.environ.get(
        "RECEPTION_EMAIL", "recepcion@atlantico-vigo.example"
    )
    html = message["HTML"]
    for expected in (
        "Queja",
        "Alta",
        "Huésped informa de ruido",
        "El huésped de la hab. 312 refiere ruido",
        "Marta Pereira",
        "marta@example.com",
        "312",
        "HAV-2026-0012",
        "Llevo tres noches sin dormir",
        'href="http://localhost:8000/internal/traces/c_9f1e0000"',
    ):
        assert expected in html, f"{expected!r} missing from the email body"
    assert "sent automatically with n8n" not in html


def test_handoff_escapes_html_from_the_guest(http: httpx.Client, secret: str) -> None:
    ticket = new_ticket()
    event = sample_event(ticket, urgency="low")
    event["last_messages"] = [{"role": "user", "text": "<script>alert(1)</script>"}]
    assert post_handoff(http, event, secret).status_code == 200
    message = find_email(http, ticket)
    assert message["Subject"].startswith("[LOW] ")
    assert "<script>" not in message["HTML"]
    assert "&lt;script&gt;" in message["HTML"]
