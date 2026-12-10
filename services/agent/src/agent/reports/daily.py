"""Daily summary for the manager (docs/spec.md 9.2): statistics of one day and a narrative.

- The day is the UTC date of ``turns.created_at`` (and ``handoffs.created_at``), as stored.
- A conversation counts on a day when it has a turn that day; its language is the one of its
  first turn that day and its topic comes from its guest messages that day (keyword rules,
  ``agent.reports.topics``).
- Unanswered questions are the guest messages whose context was ``INSUFFICIENT`` or that the
  model refused, with emails and phones redacted.
- The narrative is one LLM call with ``prompts/<version>/daily_summary.md``. If the call fails,
  is refused or comes back empty, a template narrative from ``templates.yaml`` replaces it; a
  day without conversations gets a fixed text and no LLM call.
"""

import json
import logging
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agent.core.prompts import PromptManager, PromptSet
from agent.guardrails.pii import redact_contact
from agent.providers.base import LLMError, LLMMessage, LLMProvider, LLMRequest, TextBlock
from agent.reports.topics import TOPIC_LABELS_ES, classify_topic
from agent.storage.db import ConversationStore
from agent.storage.outbox import HandoffStore

logger = logging.getLogger("agent.reports")

MAX_TOPICS = 5
MAX_UNANSWERED = 10
MAX_QUESTION_CHARS = 200
NARRATIVE_MAX_TOKENS = 400
SUMMARY_LANGUAGE = "es"
"""The manager reads the summary in Spanish."""


class TopicCount(BaseModel):
    topic: str
    count: int


class HandoffStats(BaseModel):
    total: int = 0
    by_category: dict[str, int] = Field(default_factory=dict)
    unresolved: int = 0


class DailySummary(BaseModel):
    """Contract of GET /internal/summary/daily (spec 9.2)."""

    date: date
    conversations: int = 0
    turns: int = 0
    languages: dict[str, int] = Field(default_factory=dict)
    top_topics: list[TopicCount] = Field(default_factory=list)
    handoffs: HandoffStats = Field(default_factory=HandoffStats)
    unanswered_questions: list[str] = Field(default_factory=list)
    bookings_requested: int = 0
    ai_cost_usd: float = 0.0
    avg_latency_ms: int = 0
    narrative: str = ""


def _rows(path: Path, query: str, day: date) -> list[sqlite3.Row]:
    with closing(sqlite3.connect(path)) as connection:
        connection.row_factory = sqlite3.Row
        return connection.execute(query, (day.isoformat(),)).fetchall()


def _unanswered(trace: dict[str, Any]) -> bool:
    retrieval = trace.get("retrieval") or {}
    return retrieval.get("context_status") == "INSUFFICIENT" or "llm_refusal" in (
        trace.get("flags") or []
    )


def compute_daily_stats(db_path: Path, day: date) -> DailySummary:
    """Statistics of ``day`` from agent.db, without the narrative."""
    # Creating the stores makes sure every table exists, even in a new database.
    ConversationStore(db_path)
    HandoffStore(db_path)
    turns = _rows(
        db_path,
        "SELECT t.conversation_id, t.turn, t.language, t.user_message, tr.payload_json "
        "FROM turns t JOIN traces tr ON tr.trace_id = t.trace_id "
        "WHERE substr(t.created_at, 1, 10) = ? ORDER BY t.conversation_id, t.turn",
        day,
    )
    handoffs = _rows(
        db_path,
        "SELECT category, resolved_at FROM handoffs WHERE substr(created_at, 1, 10) = ?",
        day,
    )

    languages: dict[str, str] = {}
    messages: dict[str, list[str]] = {}
    unanswered: list[str] = []
    bookings = 0
    cost = 0.0
    latencies: list[int] = []
    for row in turns:
        conversation = row["conversation_id"]
        languages.setdefault(conversation, row["language"])
        messages.setdefault(conversation, []).append(row["user_message"])
        trace: dict[str, Any] = json.loads(row["payload_json"])
        if _unanswered(trace):
            question = redact_contact(row["user_message"]).strip()[:MAX_QUESTION_CHARS]
            if question and question not in unanswered:
                unanswered.append(question)
        bookings += sum(
            1
            for call in trace.get("tools") or []
            if call.get("name") == "create_booking_request" and not call.get("is_error")
        )
        cost += trace.get("cost_usd") or 0.0
        if isinstance(trace.get("latency_ms"), int):
            latencies.append(trace["latency_ms"])

    topics = Counter(classify_topic(texts) for texts in messages.values())
    by_category = Counter(row["category"] for row in handoffs)
    return DailySummary(
        date=day,
        conversations=len(messages),
        turns=len(turns),
        languages=dict(Counter(languages.values()).most_common()),
        top_topics=[
            TopicCount(topic=topic, count=count)
            for topic, count in sorted(topics.items(), key=lambda item: (-item[1], item[0]))[
                :MAX_TOPICS
            ]
        ],
        handoffs=HandoffStats(
            total=len(handoffs),
            by_category=dict(sorted(by_category.items())),
            unresolved=sum(1 for row in handoffs if row["resolved_at"] is None),
        ),
        unanswered_questions=unanswered[:MAX_UNANSWERED],
        bookings_requested=bookings,
        ai_cost_usd=round(cost, 4),
        avg_latency_ms=round(sum(latencies) / len(latencies)) if latencies else 0,
    )


class DailySummaryService:
    def __init__(self, db_path: Path, llm: LLMProvider, prompts: PromptManager) -> None:
        self.db_path = db_path
        self.llm = llm
        self.prompts = prompts

    def summarize(self, day: date) -> DailySummary:
        stats = compute_daily_stats(self.db_path, day)
        prompts = self.prompts.load()
        if stats.conversations == 0:
            narrative = prompts.template(
                "daily_summary_empty", SUMMARY_LANGUAGE, date=day.isoformat()
            )
        else:
            narrative = self._narrative(stats, prompts) or self._fallback(stats, prompts)
        return stats.model_copy(update={"narrative": narrative})

    def _narrative(self, stats: DailySummary, prompts: PromptSet) -> str | None:
        """One LLM call; ``None`` when it fails, is refused or answers nothing."""
        if not prompts.daily_summary:
            logger.warning("summary.no_prompt version=%s", prompts.version)
            return None
        payload = stats.model_dump(mode="json", exclude={"narrative"})
        request = LLMRequest(
            system=prompts.daily_summary,
            messages=[
                LLMMessage(
                    role="user",
                    content=[
                        TextBlock(text=f"<stats>{json.dumps(payload, ensure_ascii=False)}</stats>")
                    ],
                )
            ],
            max_tokens=NARRATIVE_MAX_TOKENS,
            metadata={"purpose": "daily_summary", "date": stats.date.isoformat()},
        )
        try:
            response = self.llm.generate(request)
        except LLMError as error:
            logger.error("summary.llm_error date=%s error=%s", stats.date, error)
            return None
        text = response.text.strip()
        if response.stop_reason == "refusal" or not text:
            logger.warning(
                "summary.llm_no_narrative date=%s stop_reason=%s", stats.date, response.stop_reason
            )
            return None
        return text

    @staticmethod
    def _fallback(stats: DailySummary, prompts: PromptSet) -> str:
        return prompts.template(
            "daily_summary_fallback",
            SUMMARY_LANGUAGE,
            date=stats.date.isoformat(),
            conversations=str(stats.conversations),
            turns=str(stats.turns),
            topics=", ".join(TOPIC_LABELS_ES.get(t.topic, t.topic) for t in stats.top_topics)
            or "-",
            handoffs=str(stats.handoffs.total),
            unresolved=str(stats.handoffs.unresolved),
            unanswered=str(len(stats.unanswered_questions)),
        )
