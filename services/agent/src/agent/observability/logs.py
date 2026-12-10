"""JSON logs with ``structlog`` (docs/spec.md 5.8).

The modules keep using ``logging.getLogger``; structlog processes every record:

- the context of the turn (``trace_id``, ``conversation_id``, ``turn``, ``lang``) comes from
  ``structlog.contextvars``, bound by the chat service;
- ``extra={...}`` fields become JSON keys (``latency_ms``, ``tokens_in``, ``cost_usd``...);
- every string value is redacted (agent.guardrails.pii): no personal data in the logs;
- ``ts`` (ISO 8601, UTC), ``level``, ``logger`` and ``event`` are added.
"""

import logging
import sys
from typing import Any, TextIO

import structlog
from structlog.types import EventDict, Processor, WrappedLogger

from agent.guardrails.pii import redact_tree


def redact_event(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """Processor: redact the personal data of every value."""
    return redact_tree(event_dict)


def configure_logging(level: str = "INFO", *, stream: TextIO | None = None) -> None:
    """Send every log record to ``stream`` (stdout by default) as one JSON line."""
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.ExtraAdder(),
        structlog.stdlib.add_logger_name,
        redact_event,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
        structlog.processors.format_exc_info,
    ]
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(ensure_ascii=False, default=_default),
        ],
    )
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    # Uvicorn's loggers go through the same handler.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True


def _default(value: Any) -> str:
    return str(value)
