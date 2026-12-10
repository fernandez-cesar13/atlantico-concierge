"""Stand-in for the n8n handoff webhook until milestone 5 (docs/spec.md 7.3).

Checks ``X-Webhook-Secret`` and the event schema, prints each event and answers like n8n.

    uv run --env-file .env python scripts/mock_n8n.py            # http://localhost:5678
    uv run --env-file .env python scripts/mock_n8n.py --fail     # answers 503 (webhook down)

Point the agent at it with N8N_BASE_URL=http://localhost:5678.
"""

import argparse
import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request
from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "docs" / "schemas" / "handoff_event.schema.json"


def create_app(secret: str, *, fail: bool = False) -> FastAPI:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    app = FastAPI(title="mock n8n")

    @app.post("/webhook/handoff")
    async def handoff(
        request: Request, x_webhook_secret: str | None = Header(default=None)
    ) -> dict[str, Any]:
        if fail:
            raise HTTPException(503, "mock n8n is down (--fail)")
        if not x_webhook_secret or not secrets.compare_digest(x_webhook_secret, secret):
            raise HTTPException(401, "wrong X-Webhook-Secret")
        event = await request.json()
        problems = [error.message for error in validator.iter_errors(event)]
        if problems:
            raise HTTPException(422, {"schema_errors": problems})
        print(json.dumps(event, ensure_ascii=False, indent=2), flush=True)
        return {"received": True, "ticket_id": event["ticket_id"], "notified": ["mock"]}

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mock of the n8n handoff webhook.")
    parser.add_argument("--port", type=int, default=5678)
    parser.add_argument("--fail", action="store_true", help="answer 503 to every event")
    args = parser.parse_args(argv)
    secret = os.environ.get("HANDOFF_WEBHOOK_SECRET")
    if not secret:
        print("HANDOFF_WEBHOOK_SECRET is not set", file=sys.stderr)
        return 1
    uvicorn.run(create_app(secret, fail=args.fail), host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
