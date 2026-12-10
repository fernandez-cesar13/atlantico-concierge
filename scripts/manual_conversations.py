"""The 4 manual end-to-end conversations of T4.6 (query, booking, late check-out, complaint).

The agent runs with the settings in the environment (provider, index, FIXED_TODAY). The
bookings API (seeded, temporary database) and the n8n webhook mock are served in process, so
the Docker URLs of .env are not needed and nothing outside this run is changed.

    uv run --env-file .env python scripts/manual_conversations.py
    uv run --env-file .env python scripts/manual_conversations.py --only 2 --n8n-down
    uv run --env-file .env python scripts/manual_conversations.py --output run.md

With LLM_PROVIDER=bedrock every turn makes 1 to 4 model calls: the total cost is printed.
"""

import argparse
import dataclasses
import importlib.util
import io
import json
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

import httpx
from fastapi.testclient import TestClient

from agent.core.chat import ChatService
from agent.main import build_service
from agent.settings import Settings
from bookings.main import create_app as create_bookings_app
from bookings.settings import Clock
from bookings.settings import Settings as BookingsSettings

SCRIPTS = Path(__file__).resolve().parent

CONVERSATIONS: list[tuple[str, list[str]]] = [
    (
        "Consulta (es): información del hotel y disponibilidad",
        [
            "Hola, ¿a qué hora se sirve el desayuno y cuánto cuesta?",
            "¿Y tenéis una habitación doble para dos adultos del 20 al 23 de diciembre? "
            "¿Cuánto sería en total?",
        ],
    ),
    (
        "Reserva (es): cotización, confirmación explícita y solicitud",
        [
            "Quiero reservar una Doble Estándar para 2 adultos del 20 al 23 de diciembre, solo "
            "alojamiento. Me llamo Marta Pereira y mi email es marta@example.com.",
            "Sí, confirmo la reserva y acepto la política de cancelación.",
        ],
    ),
    (
        "Late check-out (en): booking lookup and request",
        [
            "Hi! My booking is HAV-2026-0007, last name Carballo. Could I check out at 2 pm on "
            "my last day?",
        ],
    ),
    (
        "Queixa (gl): derivación automática a recepción",
        [
            "Levo dúas noites sen durmir polo ruído das obras ás 7 da mañá. Estou na habitación "
            "312 e isto é inaceptable.",
        ],
    ),
]


def _mock_n8n(secret: str, fail: bool) -> Any:
    spec = importlib.util.spec_from_file_location("mock_n8n", SCRIPTS / "mock_n8n.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load scripts/mock_n8n.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.create_app(secret, fail=fail)


def _turn_markdown(service: ChatService, conversation_id: str, turn: int) -> list[str]:
    trace = service.store.traces(conversation_id)[turn - 1]
    lines = [f"**Huésped:** {trace['message']}", "", "Herramientas:"]
    lines += [
        f"- `{call['name']}` {json.dumps(call['input'], ensure_ascii=False)} -> "
        + (f"error `{call['error_code']}`" if call["is_error"] else "ok")
        for call in trace["tools"]
    ] or ["- ninguna"]
    calls = ", ".join(c["stop_reason"] for c in trace["llm_calls"]) or "-"
    cost = "-" if trace["cost_usd"] is None else f"{trace['cost_usd']:.6f}"
    lines += [
        "",
        f"**Asistente:** {trace['reply']}",
        "",
        f"Traza `{trace['trace_id']}`: idioma `{trace['language']['value']}`, contexto "
        f"`{trace['retrieval']['context_status']}`, llamadas al modelo ({calls}), "
        f"tokens {trace['tokens_in']}/{trace['tokens_out']}, coste {cost} USD, "
        f"{trace['latency_ms']} ms, banderas {trace['flags'] or '-'}, "
        f"derivación {trace['handoff']['ticket_id'] if trace['handoff'] else '-'}.",
        "",
    ]
    return lines


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    parser = argparse.ArgumentParser(description="Run the manual conversations of T4.6.")
    parser.add_argument("--only", type=int, choices=range(1, 5), help="run one conversation")
    parser.add_argument("--n8n-down", action="store_true", help="the webhook answers 503")
    parser.add_argument("--output", type=Path, help="also write the run as Markdown")
    args = parser.parse_args(argv)

    workdir = Path(tempfile.mkdtemp(prefix="manual_conversations_"))
    api_key, webhook_secret = secrets.token_hex(16), secrets.token_hex(16)
    settings = dataclasses.replace(
        Settings.from_env(),
        agent_db_path=workdir / "agent.db",
        bookings_api_key=api_key,
        handoff_webhook_secret=webhook_secret,
    )
    bookings_app = create_bookings_app(
        BookingsSettings(
            api_key=api_key,
            db_path=workdir / "bookings.sqlite3",
            env="dev",
            clock=Clock(settings.fixed_today),
        )
    )
    with (
        TestClient(bookings_app) as bookings_http,
        TestClient(_mock_n8n(webhook_secret, args.n8n_down), base_url="http://n8n") as n8n_http,
    ):
        settings = dataclasses.replace(settings, n8n_base_url="http://n8n")
        # TestClient is built on httpx2, whose client has the same interface as httpx.Client.
        service, _ = build_service(
            settings,
            bookings_http=cast(httpx.Client, bookings_http),
            webhook_http=cast(httpx.Client, n8n_http),
        )
        markdown: list[str] = []
        total_cost, total_in, total_out = 0.0, 0, 0
        for number, (title, messages) in enumerate(CONVERSATIONS, start=1):
            if args.only and number != args.only:
                continue
            markdown += [f"### {number}. {title}", ""]
            conversation_id: str | None = None
            for message in messages:
                result = service.handle(message, conversation_id)
                conversation_id = result.conversation_id
                markdown += _turn_markdown(service, conversation_id, result.turn)
                total_cost += result.cost_usd or 0.0
                total_in += result.tokens_in
                total_out += result.tokens_out
        markdown += [
            f"Total: tokens {total_in}/{total_out}, coste {total_cost:.6f} USD "
            f"(modelo `{service.llm.model_id}`, prompt `{service.prompts.active_version()}`).",
            "",
        ]
    text = "\n".join(markdown)
    print(text)
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
