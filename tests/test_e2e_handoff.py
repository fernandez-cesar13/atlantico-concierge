"""T5.6: checks of the reception email used by scripts/e2e_handoff.py.

The run itself needs the Docker stack: tests/test_n8n_stack.py (``pytest -m n8n``).
"""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _load_script() -> ModuleType:
    path = ROOT / "scripts" / "e2e_handoff.py"
    spec = importlib.util.spec_from_file_location("e2e_handoff", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


e2e = _load_script()
BASE = "http://localhost:8000"


def email(
    subject: str = "[HIGH] Queja en el chat, HO-000007",
    urgency: str = "Alta",
    summary: str = "Ruido de obras en la 312.",
    link: str = f"{BASE}/internal/traces/c_1",
) -> dict[str, Any]:
    """The shape of the n8n email (handoff_notify, Set subject and body)."""
    cell = 'style="padding:4px 0"'
    head = 'align="left" style="padding:4px 12px 4px 0"'
    rows = "".join(
        f"<tr><th {head}>{label}</th><td {cell}>{value}</td></tr>"
        for label, value in (("Ticket", "HO-000007"), ("Urgencia", urgency), ("Resumen", summary))
    )
    return {
        "Subject": subject,
        "HTML": f'<table>{rows}</table><p><a href="{link}">Ver la traza</a></p>',
    }


def problems(message: dict[str, Any], summary: str | None = None) -> list[str]:
    result: list[str] = e2e.check_email(
        message,
        ticket_id="HO-000007",
        conversation_id="c_1",
        agent_base_url=BASE,
        summary=summary,
    )
    return result


def test_a_correct_email_has_no_problems() -> None:
    assert problems(email(), summary="Ruido de obras en la 312.") == []


def test_the_subject_needs_urgency_and_ticket() -> None:
    assert problems(email(subject="Queja en el chat, HO-000007"))
    assert problems(email(subject="[HIGH] Queja en el chat, HO-000008"))


def test_the_body_urgency_must_match_the_subject() -> None:
    assert problems(email(urgency="Baja"))


def test_the_summary_must_be_there() -> None:
    assert problems(email(summary="-"))
    assert problems(email(), summary="Otro resumen")


def test_html_entities_in_the_summary_are_decoded() -> None:
    message = email(summary="Ruido &quot;horrible&quot; &amp; obras")
    assert problems(message, summary='Ruido "horrible" & obras') == []


def test_the_trace_link_must_point_at_the_conversation() -> None:
    assert problems(email(link=f"{BASE}/internal/traces/c_2"))
