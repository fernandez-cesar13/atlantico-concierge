"""Handoff to reception (docs/spec.md 7.3 and 8.4)."""

from dataclasses import dataclass
from typing import Protocol

from agent.tools.registry import ToolContext
from agent.tools.schemas import CreateHandoffArgs


@dataclass(frozen=True)
class HandoffResult:
    ticket_id: str
    notified: bool
    """True when the webhook accepted the event; False when it waits in the outbox."""
    duplicate: bool = False
    """True when the conversation already had a handoff of this category (no new case)."""


class Handoffs(Protocol):
    def create(self, args: CreateHandoffArgs, context: ToolContext) -> HandoffResult: ...
