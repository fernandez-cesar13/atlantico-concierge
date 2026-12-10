"""Handoff to reception: the ``create_handoff`` tool (docs/spec.md 7.3, 8.3, 8.4 and T4.5).

1. Deduplicate: one case per conversation and category; a repeat returns the same ticket.
2. Store the case and its ``handoff.created`` event in one transaction (``handoffs`` and
   ``outbox`` in agent.db).
3. Post the event to ``{N8N_BASE_URL}/webhook/handoff`` with ``X-Webhook-Secret``: 3 attempts,
   waiting 1 s and 3 s between them (Q-025).
4. If every attempt fails, the case stays in the outbox (``n8n_status = failed``) and the
   outbox worker retries it every minute. The guest is told the truth: the reply changes
   from "reception will see it shortly" to "I have saved it and reception will review it".

``guest_contact`` keeps only details that appear in the guest's own messages, and
``last_messages`` goes with emails and phones redacted.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx

from agent.guardrails.pii import digits, redact_contact
from agent.storage.outbox import DuplicateHandoffError, HandoffStore, NewHandoff
from agent.tools.registry import Tool, ToolContext
from agent.tools.schemas import CreateHandoffArgs, GuestContact

logger = logging.getLogger("agent.handoff")

WEBHOOK_PATH = "/webhook/handoff"
WEBHOOK_ATTEMPTS = 3
WEBHOOK_BACKOFF_S = (1.0, 3.0, 9.0)
"""Wait after each failed attempt (spec 7.3); with 3 attempts only 1 s and 3 s are used."""
WEBHOOK_TIMEOUT_S = 5.0
OUTBOX_RETRY_S = 60.0
LAST_MESSAGES = 6
MESSAGE_CHARS = 1000


@dataclass(frozen=True)
class HandoffResult:
    ticket_id: str
    notified: bool
    """True when the webhook accepted the event; False when it waits in the outbox."""
    duplicate: bool = False
    """True when the conversation already had a handoff of this category (no new case)."""


class Handoffs(Protocol):
    def create(self, args: CreateHandoffArgs, context: ToolContext) -> HandoffResult: ...


# --- Webhook -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Delivery:
    ok: bool
    attempts: int
    error: str | None = None


class HandoffWebhook:
    def __init__(
        self,
        base_url: str,
        secret: str,
        *,
        timeout: float = WEBHOOK_TIMEOUT_S,
        backoff: tuple[float, ...] = WEBHOOK_BACKOFF_S,
        sleep: Callable[[float], None] = time.sleep,
        http: httpx.Client | None = None,
    ) -> None:
        self.url = base_url.rstrip("/") + WEBHOOK_PATH
        self._secret = secret
        self.backoff = backoff
        self._sleep = sleep
        self._http = http or httpx.Client(timeout=timeout)

    def deliver(self, event: dict[str, Any], *, attempts: int = WEBHOOK_ATTEMPTS) -> Delivery:
        error = "not attempted"
        for attempt in range(1, attempts + 1):
            error = self._post(event)
            if not error:
                return Delivery(ok=True, attempts=attempt)
            logger.warning(
                "handoff.webhook_failed ticket_id=%s attempt=%d error=%s",
                event.get("ticket_id"),
                attempt,
                error,
            )
            if attempt < attempts:
                self._sleep(self.backoff[min(attempt - 1, len(self.backoff) - 1)])
        return Delivery(ok=False, attempts=attempts, error=error)

    def _post(self, event: dict[str, Any]) -> str:
        """An empty string on success, otherwise what went wrong."""
        try:
            response = self._http.post(
                self.url, json=event, headers={"X-Webhook-Secret": self._secret}
            )
        except httpx.HTTPError as error:
            return f"{type(error).__name__}: {error}"
        if response.is_success:
            return ""
        return f"HTTP {response.status_code}"


# --- Event ---------------------------------------------------------------------------------


def _guest_texts(transcript: list[dict[str, str]]) -> str:
    return "\n".join(entry["text"] for entry in transcript if entry["role"] == "user")


def voluntary_contact(
    contact: GuestContact | None, transcript: list[dict[str, str]]
) -> dict[str, str | None]:
    """Keep only the contact details the guest wrote in the conversation (spec 7.3)."""
    said = _guest_texts(transcript)
    said_lower, said_digits = said.lower(), digits(said)
    given = contact or GuestContact()
    name = given.name
    if name and not all(word.lower() in said_lower for word in name.split()):
        name = None
    email = given.email if given.email and given.email.lower() in said_lower else None
    phone = given.phone if given.phone and digits(given.phone) in said_digits else None
    if phone is not None and not digits(phone):
        phone = None
    room = given.room_number
    if room and room.lower() not in said_lower:
        room = None
    return {"name": name, "email": email, "phone": phone, "room_number": room}


def last_messages(transcript: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {"role": entry["role"], "text": redact_contact(entry["text"])[:MESSAGE_CHARS]}
        for entry in transcript[-LAST_MESSAGES:]
    ]


def _iso(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


# --- Service -------------------------------------------------------------------------------


class HandoffService:
    def __init__(
        self,
        store: HandoffStore,
        webhook: HandoffWebhook,
        *,
        agent_base_url: str,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        outbox_retry_s: float = OUTBOX_RETRY_S,
    ) -> None:
        self.store = store
        self.webhook = webhook
        self.agent_base_url = agent_base_url.rstrip("/")
        self.now = now
        self.outbox_retry = timedelta(seconds=outbox_retry_s)

    def create(self, args: CreateHandoffArgs, context: ToolContext) -> HandoffResult:
        existing = self.store.find(context.conversation_id, args.category)
        if existing is not None:
            logger.info(
                "handoff.duplicate ticket_id=%s conversation_id=%s category=%s",
                existing.ticket_id,
                context.conversation_id,
                args.category,
            )
            return HandoffResult(
                existing.ticket_id, notified=existing.n8n_status == "sent", duplicate=True
            )
        created_at = self.now()
        contact = voluntary_contact(args.guest_contact, context.transcript)

        def event(ticket_id: str) -> dict[str, Any]:
            return {
                "event": "handoff.created",
                "schema_version": 1,
                "ticket_id": ticket_id,
                "created_at": _iso(created_at),
                "conversation_id": context.conversation_id,
                "category": args.category,
                "urgency": args.urgency,
                "language": context.language,
                "reason": args.reason,
                "summary": args.summary,
                "guest_contact": contact,
                "booking_id": args.booking_id,
                "last_messages": last_messages(context.transcript),
                "trace_url": f"{self.agent_base_url}/internal/traces/{context.conversation_id}",
            }

        record = NewHandoff(
            conversation_id=context.conversation_id,
            category=args.category,
            urgency=args.urgency,
            language=context.language,
            reason=args.reason,
            summary=args.summary,
            guest_contact=contact,
            booking_id=args.booking_id,
            created_at=created_at,
        )
        try:
            ticket_id, payload = self.store.create(record, event)
        except DuplicateHandoffError:  # a concurrent turn created it first
            return self.create(args, context)
        delivered = self._deliver(ticket_id, payload)
        logger.info(
            "handoff.created ticket_id=%s conversation_id=%s category=%s urgency=%s notified=%s",
            ticket_id,
            context.conversation_id,
            args.category,
            args.urgency,
            delivered,
        )
        return HandoffResult(ticket_id, notified=delivered)

    def deliver_pending(self) -> int:
        """One outbox pass: a single attempt per due event. Returns how many were delivered."""
        delivered = 0
        for item in self.store.due(self.now()):
            delivered += self._deliver(item.ticket_id, item.payload, attempts=1)
        return delivered

    def _deliver(
        self, ticket_id: str, payload: dict[str, Any], attempts: int = WEBHOOK_ATTEMPTS
    ) -> bool:
        result = self.webhook.deliver(payload, attempts=attempts)
        if result.ok:
            self.store.mark_sent(ticket_id, result.attempts, self.now())
        else:
            self.store.mark_failed(
                ticket_id,
                result.attempts,
                result.error or "unknown error",
                self.now() + self.outbox_retry,
            )
        return result.ok

    # --- The tool --------------------------------------------------------------------------

    def tool(self) -> Tool:
        def create_handoff(args: CreateHandoffArgs, context: ToolContext) -> dict[str, Any]:
            result = self.create(args, context)
            output: dict[str, Any] = {
                "ticket_id": result.ticket_id,
                "reception_notified": result.notified,
                "duplicate": result.duplicate,
            }
            if context.prompts is not None:
                key = "handoff_notified" if result.notified else "handoff_saved"
                output["guest_message"] = context.prompts.template(
                    key, context.language, ticket_id=result.ticket_id
                )
            return output

        return Tool("create_handoff", CreateHandoffArgs, create_handoff)


class OutboxWorker:
    """Background thread that retries undelivered handoff events every ``interval`` s."""

    def __init__(self, service: HandoffService, interval: float = OUTBOX_RETRY_S) -> None:
        self.service = service
        self.interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="handoff-outbox", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.service.deliver_pending()
            except Exception:  # keep the worker alive; the next pass tries again
                logger.exception("handoff.outbox_error")
