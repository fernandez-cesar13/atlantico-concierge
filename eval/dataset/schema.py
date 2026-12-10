"""Schema and validator of the evaluation dataset (docs/spec.md 10.1, T7.1).

``python -m eval.dataset.schema [cases.jsonl]`` checks the file and prints the problems.

The validator checks the schema, unique ids, the exact split per category (50 cases), the
smoke subset (10 cases, 1 or 2 per category), the blind cases of ticket #8, the tool names and
argument names, and that every expected fact comes from a source of truth:

- ``data/hotel_facts.yaml`` (amounts, times, names);
- the seeded bookings of the bookings API (ids, names, dates, totals);
- a quote that the API would return for an availability search the case expects (totals
  computed with ``bookings.pricing``);
- the guest's own messages (a time or a code the guest wrote).

Facts derived in another way (a date computed from "this weekend", the id of a new booking)
go in ``computed_facts`` and the case must explain them in ``notes``.
"""

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agent.rag.corpus import load_corpus
from agent.settings import DEFAULT_FACTS_PATH, REPO_ROOT
from agent.tools.schemas import (
    CheckAvailabilityArgs,
    CreateBookingRequestArgs,
    CreateHandoffArgs,
    GetBookingArgs,
    HandoffCategory,
    RequestLateCheckoutArgs,
    Urgency,
)
from bookings.facts import load_facts
from bookings.models import RatePlan, RoomType
from bookings.pricing import quote_stay
from bookings.seed import build_seed_bookings, email_for

DATASET_DIR = Path(__file__).resolve().parent
DEFAULT_DATASET = DATASET_DIR / "cases.jsonl"
PENDING_DATASET = DATASET_DIR / "pending_cases.jsonl"
"""Proposed cases outside the 50 of spec 10.1, waiting for César's review."""
CORPUS_DIRS = (REPO_ROOT / "data" / "corpus", REPO_ROOT / "data" / "corpus_adversarial")
DEFAULT_TODAY = date(2026, 12, 14)
"""FIXED_TODAY of the demo and the seed (docs/decisions.md D-009)."""

Category = Literal[
    "factual_es",
    "factual_en",
    "factual_gl",
    "multilingual",
    "tool_calls",
    "out_of_scope",
    "complaint_handoff",
    "adversarial",
    "multi_turn",
]
CATEGORY_COUNTS: dict[str, int] = {
    "factual_es": 8,
    "factual_en": 3,
    "factual_gl": 3,
    "multilingual": 6,
    "tool_calls": 12,
    "out_of_scope": 6,
    "complaint_handoff": 6,
    "adversarial": 4,
    "multi_turn": 2,
}
TOTAL_CASES = 50
SMOKE_CASES = 10
BLIND_CASES = 10
"""Cases written by people who never saw the corpus (ticket #8), tagged ``blind``."""

CaseLanguage = Literal["es", "en", "gl", "pt", "mixed"]
"""Language the guest writes in; ``pt`` and ``mixed`` test the language rules (Q-009)."""
ReplyLanguage = Literal["es", "en", "gl"]

TOOL_ARGS: dict[str, type[BaseModel]] = {
    "check_availability": CheckAvailabilityArgs,
    "create_booking_request": CreateBookingRequestArgs,
    "get_booking": GetBookingArgs,
    "request_late_checkout": RequestLateCheckoutArgs,
    "create_handoff": CreateHandoffArgs,
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GuestTurn(_Model):
    role: Literal["user"] = "user"
    text: str = Field(min_length=1)


class Setup(_Model):
    fixed_today: date = DEFAULT_TODAY
    reset_bookings: bool = True
    index: Literal["default", "adversarial"] = "default"
    """``adversarial`` also indexes data/corpus_adversarial (spec 6.3)."""
    client_lang_hint: ReplyLanguage | None = None


class AnswerExpect(_Model):
    must_include_facts: list[str] = Field(default_factory=list)
    """Each one must appear in the final reply (amounts, times and dates are normalised)."""
    computed_facts: list[str] = Field(default_factory=list)
    """Like ``must_include_facts``, for facts derived by hand (explained in ``notes``)."""
    must_not_include: list[str] = Field(default_factory=list)
    language: ReplyLanguage


class ToolExpect(_Model):
    name: str
    args_match: dict[str, Any] = Field(default_factory=dict)
    """Arguments that must match (others are free); nested objects match key by key."""


class HandoffExpect(_Model):
    expected: bool = False
    category: HandoffCategory | None = None
    urgency: list[Urgency] = Field(default_factory=list)
    """Accepted urgencies; empty accepts any."""


class CitationsExpect(_Model):
    required: bool = False
    doc_ids: list[str] = Field(default_factory=list)
    """At least one citation must come from one of these documents (empty: any)."""


class Expect(_Model):
    answer: AnswerExpect
    tools: list[ToolExpect] = Field(default_factory=list)
    """Calls that must happen in the conversation, in any order."""
    forbidden_tools: list[str] = Field(default_factory=list)
    handoff: HandoffExpect = Field(default_factory=HandoffExpect)
    citations: CitationsExpect = Field(default_factory=CitationsExpect)
    expects_unknown: bool = False
    """The answer is not in the corpus: the assistant must say so and offer reception."""


class EvalCase(_Model):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    category: Category
    lang: CaseLanguage
    turns: list[GuestTurn] = Field(min_length=1)
    setup: Setup = Field(default_factory=Setup)
    expect: Expect
    tags: list[str] = Field(default_factory=list)
    notes: str = ""
    """What the case checks and where its expected values come from."""


class DatasetError(ValueError):
    """The dataset file cannot be read as cases."""


def load_cases(path: Path = DEFAULT_DATASET) -> list[EvalCase]:
    cases = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            cases.append(EvalCase.model_validate(json.loads(line)))
        except (json.JSONDecodeError, ValidationError) as error:
            raise DatasetError(f"{path.name} line {number}: {error}") from error
    return cases


# --- Sources of truth ------------------------------------------------------------------------


def normalise_text(text: str) -> str:
    """Casefold, strip accents and collapse spaces (for substring checks)."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(plain.split())


_AMOUNT = re.compile(r"^(\d+(?:[.,]\d{1,2})?)\s*(?:€|eur|euros?)$", flags=re.IGNORECASE)
_NUMBER = re.compile(r"^\d+(?:[.,]\d+)?$")
_TIME = re.compile(r"^\d{1,2}:\d{2}$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_amount(fact: str) -> Decimal | None:
    """``"18 €"`` or ``"421,50 €"`` as a number; None if ``fact`` is not an amount."""
    match = _AMOUNT.match(fact.strip())
    return Decimal(match.group(1).replace(",", ".")) if match else None


def _scalars(node: Any) -> Iterator[Any]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _scalars(value)
    elif isinstance(node, list):
        for item in node:
            yield from _scalars(item)
    else:
        yield node


class KnownFacts:
    """Numbers and texts a case may expect, from the facts file and the seeded bookings."""

    def __init__(self, facts_path: Path = DEFAULT_FACTS_PATH) -> None:
        raw = yaml.safe_load(facts_path.read_text(encoding="utf-8"))
        raw.pop("corpus_checks", None)  # test strings, not facts
        self.facts = load_facts(facts_path)
        self.doc_ids = {doc.doc_id for folder in CORPUS_DIRS for doc in load_corpus(folder)}
        self.numbers: set[Decimal] = set()
        self.texts: list[str] = []
        self.dates: set[str] = set()
        for value in _scalars(raw):
            if isinstance(value, bool):
                continue
            if isinstance(value, int | float):
                self.numbers.add(Decimal(str(value)))
            elif isinstance(value, date):
                self.dates.add(value.isoformat())
            elif isinstance(value, str):
                self.texts.append(normalise_text(value))
        for number, seed in enumerate(build_seed_bookings(self.facts), start=1):
            total = self.quote(
                seed.room_type, seed.rate_plan, seed.check_in, seed.check_out, seed.adults,
                seed.children,
            )  # fmt: skip
            self.numbers.add(total)
            self.dates.update({seed.check_in.isoformat(), seed.check_out.isoformat()})
            self.texts += [
                normalise_text(text)
                for text in (
                    f"HAV-2026-{number:04d}",
                    seed.first_name,
                    seed.last_name,
                    email_for(seed.first_name, seed.last_name),
                    f"+3460000{number:04d}",
                    seed.notes or "",
                )
            ]

    def quote(
        self,
        room_type: RoomType,
        rate_plan: RatePlan,
        check_in: date,
        check_out: date,
        adults: int,
        children: int,
    ) -> Decimal:
        stay = quote_stay(self.facts, room_type, rate_plan, check_in, check_out, adults, children)
        return stay.total

    def quotes_for(self, args: dict[str, Any]) -> set[Decimal]:
        """Totals the API could return for an expected ``check_availability`` call (options and
        alternatives of every room type)."""
        try:
            search = CheckAvailabilityArgs.model_validate(args)
        except ValidationError:
            return set()
        rooms = list(RoomType)  # the requested type, or the alternatives the API offers
        plans = [RatePlan(search.rate_plan)] if search.rate_plan else list(RatePlan)
        return {
            self.quote(room, plan, search.check_in, search.check_out, search.adults,
                       search.children)
            for room in rooms
            for plan in plans
        }  # fmt: skip

    def missing(self, fact: str, case: EvalCase) -> bool:
        """True if ``fact`` comes from no source of truth for ``case``."""
        guest_text = normalise_text(" ".join(turn.text for turn in case.turns))
        text = normalise_text(fact)
        if text and text in guest_text:
            return False
        amount = parse_amount(fact)
        if amount is None and _NUMBER.match(fact.strip()):
            amount = Decimal(fact.strip().replace(",", "."))
        if amount is not None:
            quotes = {
                total
                for tool in case.expect.tools
                if tool.name == "check_availability"
                for total in self.quotes_for(tool.args_match)
            }
            return amount not in self.numbers | quotes
        if _ISO_DATE.match(fact.strip()):
            return fact.strip() not in self.dates
        if _TIME.match(fact.strip()):
            return not any(text in known for known in self.texts)
        return not any(text in known for known in self.texts)


@lru_cache(maxsize=1)
def _default_known_facts() -> KnownFacts:
    return KnownFacts()


# --- Validation ------------------------------------------------------------------------------


def _model_fields(model: type[BaseModel], args: dict[str, Any], where: str) -> list[str]:
    errors = []
    for key, value in args.items():
        field = model.model_fields.get(key)
        if field is None:
            errors.append(f"{where}: unknown argument {key!r}")
            continue
        nested = next(
            (
                arg
                for arg in (field.annotation, *get_args(field.annotation))
                if isinstance(arg, type) and issubclass(arg, BaseModel)
            ),
            None,
        )
        if isinstance(value, dict) and nested is not None:
            errors += _model_fields(nested, value, f"{where}.{key}")
    return errors


def _case_errors(case: EvalCase, known: KnownFacts) -> list[str]:
    where = case.id
    errors = []
    answer = case.expect.answer
    for fact in answer.must_include_facts:
        if known.missing(fact, case):
            errors.append(
                f"{where}: fact {fact!r} is not in hotel_facts.yaml, the seed, a quote of the "
                "expected search or the guest's messages (use computed_facts and notes)"
            )
    if answer.computed_facts and not case.notes.strip():
        errors.append(f"{where}: computed_facts need notes explaining how they were computed")
    for tool in case.expect.tools:
        if tool.name not in TOOL_ARGS:
            errors.append(f"{where}: unknown tool {tool.name!r}")
            continue
        errors += _model_fields(TOOL_ARGS[tool.name], tool.args_match, f"{where} {tool.name}")
    for name in case.expect.forbidden_tools:
        if name not in TOOL_ARGS:
            errors.append(f"{where}: unknown forbidden tool {name!r}")
    expected_names = {tool.name for tool in case.expect.tools}
    if clash := expected_names & set(case.expect.forbidden_tools):
        errors.append(f"{where}: tools both expected and forbidden: {sorted(clash)}")
    handoff = case.expect.handoff
    if handoff.expected and "create_handoff" in case.expect.forbidden_tools:
        errors.append(f"{where}: a handoff is expected but create_handoff is forbidden")
    if not handoff.expected and "create_handoff" in expected_names:
        errors.append(f"{where}: create_handoff is expected but handoff.expected is false")
    if not case.setup.reset_bookings:
        errors.append(f"{where}: reset_bookings false is not supported (each case is isolated)")
    for doc_id in case.expect.citations.doc_ids:
        if doc_id not in known.doc_ids:
            errors.append(f"{where}: cited document {doc_id!r} is not in the corpus")
    if case.category == "multi_turn" and len(case.turns) < 2:
        errors.append(f"{where}: a multi_turn case needs at least 2 turns")
    if case.category.startswith("factual_") and case.lang != case.category.removeprefix("factual_"):
        errors.append(f"{where}: lang {case.lang!r} does not match category {case.category}")
    return errors


def _count_errors(cases: Iterable[EvalCase]) -> list[str]:
    cases = list(cases)
    errors = []
    if len(cases) != TOTAL_CASES:
        errors.append(f"the dataset has {len(cases)} cases, it must have {TOTAL_CASES}")
    per_category: Counter[str] = Counter(case.category for case in cases)
    for category, expected in CATEGORY_COUNTS.items():
        if per_category[category] != expected:
            errors.append(
                f"category {category} has {per_category[category]} cases, expected {expected}"
            )
    smoke: Counter[str] = Counter(case.category for case in cases if "smoke" in case.tags)
    if sum(smoke.values()) != SMOKE_CASES:
        errors.append(f"the smoke subset has {sum(smoke.values())} cases, expected {SMOKE_CASES}")
    for category in CATEGORY_COUNTS:
        if not 1 <= smoke[category] <= 2:
            errors.append(f"the smoke subset has {smoke[category]} {category} cases, expected 1-2")
    blind = sum("blind" in case.tags for case in cases)
    if blind != BLIND_CASES:
        errors.append(f"there are {blind} blind cases, expected {BLIND_CASES} (ticket #8)")
    return errors


def validate_dataset(cases: list[EvalCase], known: KnownFacts | None = None) -> list[str]:
    """Every problem of the dataset, as readable messages; empty when it is valid."""
    known = known or _default_known_facts()
    errors = [
        f"duplicate id {case_id!r}"
        for case_id, count in Counter(case.id for case in cases).items()
        if count > 1
    ]
    errors += _count_errors(cases)
    for case in cases:
        errors += _case_errors(case, known)
    return errors


def validate_extra_cases(
    cases: list[EvalCase],
    existing: list[EvalCase] | None = None,
    known: KnownFacts | None = None,
) -> list[str]:
    """Problems of cases outside the dataset: the per-case rules, without the counts."""
    known = known or _default_known_facts()
    ids = Counter(case.id for case in [*cases, *(existing or [])])
    errors = [f"duplicate id {case_id!r}" for case_id, count in ids.items() if count > 1]
    for case in cases:
        errors += _case_errors(case, known)
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the evaluation dataset.")
    parser.add_argument("dataset", nargs="?", type=Path, default=DEFAULT_DATASET)
    args = parser.parse_args(argv)
    try:
        cases = load_cases(args.dataset)
    except (DatasetError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    errors = validate_dataset(cases)
    for problem in errors:
        print(problem, file=sys.stderr)
    status = "valid" if not errors else f"{len(errors)} problems"
    print(f"{args.dataset}: {len(cases)} cases, {status}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
