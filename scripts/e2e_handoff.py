"""End-to-end check of T5.6: a complaint in the chat reaches reception's inbox in Mailpit.

Sends a complaint to ``POST /chat``, takes the ticket from the answer and waits for the n8n
email with that ticket in Mailpit. Checks the urgency, the summary and the trace link, and
that the email arrived less than 10 s after the message was sent.

    # Against the running agent (real model), with N8N_BASE_URL pointing at the stack:
    uv run --env-file .env python scripts/e2e_handoff.py
    # Rehearsal without a real model: the agent runs in process with a scripted model that
    # calls create_handoff and fake embeddings; the webhook, n8n and Mailpit are real.
    uv run --env-file .env python scripts/e2e_handoff.py --scripted

Environment: AGENT_URL (default http://localhost:8000), MAILPIT_URL (default
http://localhost:8025) and, with --scripted, N8N_BASE_URL and HANDOFF_WEBHOOK_SECRET.
"""

import argparse
import dataclasses
import html
import io
import os
import re
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
MAX_SECONDS = 10.0
COMPLAINT = (
    "Llevo dos noches sin dormir por el ruido de las obras a las 7 de la mañana. "
    "Estoy en la habitación 312 y esto es inaceptable."
)
URGENCY_LABELS = {"high": "Alta", "medium": "Media", "low": "Baja"}
SCRIPTED_HANDOFF = {
    "category": "complaint",
    "urgency": "high",
    "reason": "Ruido de obras por la mañana",
    "summary": "El huésped de la habitación 312 lleva dos noches sin dormir por el ruido de "
    "las obras a las 7:00.",
    "guest_contact": {"room_number": "312"},
}


@dataclass
class Result:
    ticket_id: str | None
    conversation_id: str
    seconds: float | None
    problems: list[str]


def _cell(body: str, label: str) -> str | None:
    match = re.search(rf"<th[^>]*>{label}</th><td[^>]*>(.*?)</td>", body, flags=re.DOTALL)
    return html.unescape(match.group(1)).strip() if match else None


def check_email(
    message: dict[str, Any],
    *,
    ticket_id: str,
    conversation_id: str,
    agent_base_url: str,
    summary: str | None = None,
) -> list[str]:
    """What is wrong with the reception email of a handoff; empty when it is right."""
    problems: list[str] = []
    subject = str(message.get("Subject", ""))
    body = str(message.get("HTML", ""))
    urgency = re.match(r"\[(HIGH|MEDIUM|LOW)\] ", subject)
    if not urgency or ticket_id not in subject:
        problems.append(f"subject without urgency or ticket: {subject!r}")
    elif _cell(body, "Urgencia") != URGENCY_LABELS[urgency.group(1).lower()]:
        problems.append("the urgency in the body does not match the subject")
    found_summary = _cell(body, "Resumen")
    if not found_summary or found_summary == "-":
        problems.append("the email has no summary")
    elif summary is not None and found_summary != summary:
        problems.append(f"summary {found_summary!r} instead of {summary!r}")
    trace_url = f"{agent_base_url}/internal/traces/{conversation_id}"
    if f'href="{html.escape(trace_url)}"' not in body:
        problems.append(f"no link to the trace {trace_url}")
    return problems


def wait_for_email(
    http: httpx.Client, mailpit_url: str, ticket_id: str, conversation_id: str, deadline: float
) -> dict[str, Any] | None:
    """The newest email of this ticket and conversation (ticket numbers restart with a new
    database), or None at the deadline."""
    query = f'subject:"{ticket_id}" "{conversation_id}"'
    while time.monotonic() < deadline:
        found = http.get(f"{mailpit_url}/api/v1/search", params={"query": query})
        found.raise_for_status()
        messages = found.json()["messages"]
        if messages:
            message: dict[str, Any] = http.get(
                f"{mailpit_url}/api/v1/message/{messages[0]['ID']}"
            ).json()
            return message
        time.sleep(0.2)
    return None


def run(
    chat: httpx.Client,
    mailpit: httpx.Client,
    *,
    mailpit_url: str,
    agent_base_url: str,
    summary: str | None = None,
    timeout_s: float = 30.0,
) -> Result:
    """Send the complaint and check the email; ``chat`` serves POST /chat."""
    started = time.monotonic()
    response = chat.post("/chat", json={"message": COMPLAINT, "client_lang_hint": "es"})
    response.raise_for_status()
    body = response.json()
    conversation_id = str(body["conversation_id"])
    ticket_id = body["handoff"]["ticket_id"]
    if not ticket_id:
        return Result(None, conversation_id, None, [f"no handoff; reply: {body['reply']!r}"])
    message = wait_for_email(mailpit, mailpit_url, ticket_id, conversation_id, started + timeout_s)
    if message is None:
        return Result(ticket_id, conversation_id, None, [f"no email after {timeout_s:.0f} s"])
    seconds = time.monotonic() - started
    problems = check_email(
        message,
        ticket_id=ticket_id,
        conversation_id=conversation_id,
        agent_base_url=agent_base_url,
        summary=summary,
    )
    if seconds >= MAX_SECONDS:
        problems.append(f"the email took {seconds:.1f} s (limit {MAX_SECONDS:.0f} s)")
    return Result(ticket_id, conversation_id, seconds, problems)


@contextmanager
def scripted_agent(workdir: Path) -> Iterator[tuple[httpx.Client, str]]:
    """The real agent app in process: scripted model, fake embeddings, real n8n webhook."""
    from agent.main import build_service, create_app
    from agent.providers.embeddings import FakeEmbeddingProvider
    from agent.providers.fake import ScriptedProvider, scripted_text, scripted_tool_use
    from agent.rag.corpus import load_corpus
    from agent.rag.ingest import ingest
    from agent.rag.vector_store import ChromaVectorStore
    from agent.settings import Settings

    settings = dataclasses.replace(
        Settings.from_env(),
        llm_provider="fake",
        embedding_provider="fake",
        chroma_path=workdir / "chroma",
        agent_db_path=workdir / "agent.db",
        bookings_api_key="unused",  # the complaint calls no bookings tool
    )
    if not settings.handoff_webhook_secret:
        raise SystemExit("HANDOFF_WEBHOOK_SECRET is not set")
    ingest(
        load_corpus(ROOT / "data" / "corpus"),
        ChromaVectorStore.open(settings.chroma_path, FakeEmbeddingProvider(), rebuild=True),
    )
    service, _ = build_service(settings)
    service.llm = ScriptedProvider(
        [
            scripted_tool_use(("create_handoff", SCRIPTED_HANDOFF)),
            scripted_text("Lo siento mucho. He pasado tu caso a recepción."),
        ]
    )
    with TestClient(create_app(settings, service), base_url="http://agent") as client:
        # TestClient is built on httpx2, whose client has the same interface as httpx.Client.
        yield client, settings.agent_base_url  # type: ignore[misc]


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    parser = argparse.ArgumentParser(description="Complaint in the chat to email in Mailpit.")
    parser.add_argument("--scripted", action="store_true", help="scripted model in process")
    args = parser.parse_args(argv)
    agent_url = os.environ.get("AGENT_URL", "http://localhost:8000")
    mailpit_url = os.environ.get("MAILPIT_URL", "http://localhost:8025")

    with httpx.Client(timeout=60) as mailpit:
        if args.scripted:
            with (
                # Chroma keeps its files open on Windows: leave them if they cannot go.
                tempfile.TemporaryDirectory(
                    prefix="e2e_handoff_", ignore_cleanup_errors=True
                ) as workdir,
                scripted_agent(Path(workdir)) as (chat, agent_base_url),
            ):
                result = run(
                    chat,
                    mailpit,
                    mailpit_url=mailpit_url,
                    agent_base_url=agent_base_url,
                    summary=str(SCRIPTED_HANDOFF["summary"]),
                )
        else:
            with httpx.Client(base_url=agent_url, timeout=60) as chat:
                config = chat.get("/config").json()
                print(f"agent {agent_url}: {config['llm_provider']} {config['model_id']}")
                agent_base_url = os.environ.get("AGENT_BASE_URL", agent_url)
                result = run(chat, mailpit, mailpit_url=mailpit_url, agent_base_url=agent_base_url)

    seconds = f"{result.seconds:.2f} s" if result.seconds is not None else "-"
    print(f"conversation {result.conversation_id}, ticket {result.ticket_id}, email in {seconds}")
    for problem in result.problems:
        print(f"FAIL: {problem}")
    if not result.problems:
        print("OK: the email has the urgency, the summary and the trace link")
    return 1 if result.problems else 0


if __name__ == "__main__":
    sys.exit(main())
