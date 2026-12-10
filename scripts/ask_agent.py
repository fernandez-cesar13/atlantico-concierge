"""Ask the agent questions through the real chat service and print what a guest would get.

Without arguments it asks the manual check of T3.4: 2 questions in Spanish, 1 in English,
2 in Galician and 1 outside the corpus. Each question is a new conversation.

    uv run --env-file .env python scripts/ask_agent.py
    uv run --env-file .env python scripts/ask_agent.py "¿Tenéis parking?" "And breakfast?"

With LLM_PROVIDER=bedrock every question is one model call (about 2,000 input tokens).
"""

import argparse
import io
import sys

from agent.core.chat import ChatService
from agent.main import build_service
from agent.settings import Settings

MANUAL_CHECK = [
    "¿Cuánto cuesta el garaje del hotel y cuántas plazas tiene?",
    "¿Puedo llevar a mi perro? ¿Tiene algún suplemento?",
    "What time is breakfast served and how much does it cost?",
    "Bos días, a que hora é o check-in e o check-out?",
    "Que fago se esquezo algo na habitación?",
    "¿Tenéis piscina exterior?",
]


def ask(service: ChatService, question: str) -> None:
    result = service.handle(question)
    print(f"Q: {question}")
    print(
        f"   language: {result.language}  context: {result.context_status}  flags: {result.flags}"
    )
    print("   reply: " + result.reply.replace("\n", "\n          "))
    for citation in result.citations:
        print(f"   cites: {citation.chunk_id} ({citation.title})")
    cost = "-" if result.cost_usd is None else f"{result.cost_usd:.6f}"
    print(
        f"   tokens in/out: {result.tokens_in}/{result.tokens_out}  cost_usd: {cost}  "
        f"latency_ms: {result.latency_ms}  trace: {result.trace_id}\n"
    )


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    parser = argparse.ArgumentParser(description="Ask the agent questions.")
    parser.add_argument("questions", nargs="*", help="default: the manual check of T3.4")
    args = parser.parse_args(argv)
    service, _ = build_service(Settings.from_env())  # no outbox worker for a one-off run
    for question in args.questions or MANUAL_CHECK:
        ask(service, question)
    return 0


if __name__ == "__main__":
    sys.exit(main())
