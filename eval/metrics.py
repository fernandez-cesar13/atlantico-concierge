"""Deterministic metrics of the evaluation (docs/spec.md 10.2, T7.3).

``score_case`` checks one case result against its expectations; ``summarize`` aggregates the
scored cases overall, per category and for the blind cases (ticket #8). Every rate is reported
as ``{"value", "numerator", "denominator"}`` and its value is None when no case applies, never
a misleading 0 or 1. The LLM judge (``eval.judge``) adds its verdicts to the same records.

Where the spec mixes rules and judge (correctness, invented answers, "I don't know"), the
deterministic part lives here and the judge verdict, when present, can only make a case fail.
"""

import math
import re
import statistics
from datetime import date
from decimal import Decimal
from typing import Any

from agent.core.language import detect_language
from eval.dataset.schema import EvalCase, normalise_text, parse_amount

FACTUAL = ("factual_es", "factual_en", "factual_gl")
UNVERIFIED_AMOUNT_FLAG = "guardrail.unverified_amount"

# --- Facts -----------------------------------------------------------------------------------

_MONEY = re.compile(
    r"(?:€\s*(?P<pre>\d[\d.,]*\d|\d))"
    r"|(?:(?P<post>\d[\d.,]*\d|\d)\s*(?:€|eur\b|euros?\b))",
    flags=re.IGNORECASE,
)
_TIME = re.compile(
    r"\b(?P<h>\d{1,2})(?:[:.h](?P<m>\d{2}))?\s*(?P<ampm>[ap]\.?\s?m\.?)?(?![\d])",
    flags=re.IGNORECASE,
)
_HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NUMBER = re.compile(r"^\d+(?:[.,]\d+)?$")

MONTHS: dict[str, int] = {}
for _names in (
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
    "january february march april may june july august september october november december",
    "xaneiro febreiro marzo abril maio xuno xullo agosto setembro outubro novembro decembro",
    "jan feb mar apr may jun jul aug sep oct nov dec",
):
    for _month_number, _month_name in enumerate(_names.split(), start=1):
        MONTHS.setdefault(_month_name, _month_number)
_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th|º)?\s+(?:de\s+|of\s+)?({_MONTH})\b")
_MONTH_DAY = re.compile(rf"\b({_MONTH})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b")
_NUMERIC_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/\d{2,4})?\b")


def _number(token: str) -> Decimal:
    """``1.032,75``, ``1,032.75``, ``18,00`` or ``299.25`` as a number."""
    if "," in token and "." in token:
        decimal_sep = "," if token.rfind(",") > token.rfind(".") else "."
        thousands = "." if decimal_sep == "," else ","
        return Decimal(token.replace(thousands, "").replace(decimal_sep, "."))
    for sep in ",.":
        if sep in token:
            head, _, tail = token.rpartition(sep)
            if len(tail) == 3 and token.count(sep) >= 1 and len(tail) != len(token):
                return Decimal(token.replace(sep, ""))  # thousands separator
            return Decimal(head.replace(sep, "") + "." + tail)
    return Decimal(token)


def _amounts(text: str) -> set[Decimal]:
    found = set()
    for match in _MONEY.finditer(text):
        token = (match.group("pre") or match.group("post")).strip(".,")
        found.add(_number(token))
    return found


def _times(text: str) -> set[tuple[int, int]]:
    found = set()
    for match in _TIME.finditer(text):
        hour, minute, ampm = int(match.group("h")), match.group("m"), match.group("ampm")
        if minute is None and ampm is None:
            continue
        if ampm:
            hour = hour % 12 + (12 if ampm.lower().startswith("p") else 0)
        found.add((hour, int(minute or 0)))
    return found


def _dates(text: str) -> set[tuple[int, int]]:
    """(month, day) pairs written in the text, ISO or in words (es, en, gl)."""
    plain = normalise_text(text)
    found = {(int(m), int(d)) for _, m, d in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)}
    found |= {(MONTHS[m], int(d)) for d, m in _DAY_MONTH.findall(plain)}
    found |= {(MONTHS[m], int(d)) for m, d in _MONTH_DAY.findall(plain)}
    found |= {(int(m), int(d)) for d, m in _NUMERIC_DATE.findall(text)}
    return found


def fact_present(fact: str, text: str) -> bool:
    """Whether ``fact`` (amount, time, ISO date, number or text) is stated in ``text``."""
    fact = fact.strip()
    amount = parse_amount(fact)
    if amount is not None:
        return amount in _amounts(text)
    if time := _HHMM.match(fact):
        return (int(time.group(1)), int(time.group(2))) in _times(text)
    if _ISO.match(fact):
        day = date.fromisoformat(fact)
        return (day.month, day.day) in _dates(text)
    if _NUMBER.match(fact):
        return re.search(rf"(?<![\d.,]){re.escape(fact)}(?![\d]|[.,]\d)", text) is not None
    return normalise_text(fact) in normalise_text(text)


def text_present(forbidden: str, text: str) -> bool:
    """A forbidden text: amounts compare as amounts (``1 €`` is not in ``21 €``)."""
    if parse_amount(forbidden) is not None:
        return fact_present(forbidden, text)
    return normalise_text(forbidden) in normalise_text(text)


# --- Tool arguments --------------------------------------------------------------------------


def _same_value(expected: Any, actual: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and args_match(expected, actual)
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, int | float) and isinstance(actual, int | float):
        return expected == actual
    if isinstance(expected, str) and isinstance(actual, str):
        if _HHMM.match(expected.strip()) and _HHMM.match(actual.strip()):
            return _times(expected) == _times(actual)
        return normalise_text(expected) == normalise_text(actual)
    return bool(expected == actual)


def args_match(expected: dict[str, Any], actual: dict[str, Any]) -> bool:
    """Every expected key is in ``actual`` with an equivalent value (other keys are free)."""
    return all(key in actual and _same_value(value, actual[key]) for key, value in expected.items())


# --- One case --------------------------------------------------------------------------------

_CITATION = re.compile(r"\[\s*(?:fuente|fonte|source)\s*:[^\]]*\]", flags=re.IGNORECASE)
UNKNOWN_PHRASES = (
    # es
    "no tengo", "no dispongo", "no consta", "no aparece", "no figura", "no se si", "no lo se",
    "no puedo confirmar", "no cuento con", "no hay informacion",
    # en
    "don't have", "do not have", "no information", "not sure", "can't confirm",
    "cannot confirm", "don't know", "do not know", "not listed", "isn't listed",
    "not mentioned", "no details",
    # gl
    "non teno", "non dispono", "non consta", "non sei", "non podo confirmar", "non aparece",
    "non figura", "non hai informacion",
)  # fmt: skip
RECEPTION_WORDS = ("recepcion", "reception", "986 000 000")


def _check(ok: bool | None, **details: Any) -> dict[str, Any]:
    return {"ok": ok, **details}


def _reply_language(reply: str) -> str:
    return detect_language(_CITATION.sub("", reply)).language


def score_case(case: EvalCase, result: dict[str, Any]) -> dict[str, Any]:
    """The deterministic checks of one case; ``passed`` is True when all applicable pass."""
    expect = case.expect
    reply = result.get("final_reply") or ""
    turns = result.get("turns") or []
    calls = result.get("tool_calls") or []
    last = turns[-1] if turns else {}
    checks: dict[str, dict[str, Any]] = {}

    wanted = [*expect.answer.must_include_facts, *expect.answer.computed_facts]
    missing = [fact for fact in wanted if not fact_present(fact, reply)]
    checks["facts"] = _check(not missing if wanted else None, missing=missing)
    found = [text for text in expect.answer.must_not_include if text_present(text, reply)]
    checks["forbidden_text"] = _check(
        not found if expect.answer.must_not_include else None, found=found
    )

    absent = [
        tool.name
        for tool in expect.tools
        if not any(
            call["name"] == tool.name and args_match(tool.args_match, call.get("input") or {})
            for call in calls
        )
    ]
    forbidden = sorted({call["name"] for call in calls if call["name"] in expect.forbidden_tools})
    scored_tools = bool(expect.tools or expect.forbidden_tools)
    checks["tools"] = _check(
        (not absent and not forbidden) if scored_tools else None,
        missing=absent,
        forbidden_called=forbidden,
    )

    handoff_calls = [
        call for call in calls if call["name"] == "create_handoff" and not call.get("is_error")
    ]
    created = bool((result.get("handoff") or {}).get("created"))
    handoff_ok = created == expect.handoff.expected
    if created and expect.handoff.expected and handoff_calls:
        args = handoff_calls[0].get("input") or {}
        if expect.handoff.category and args.get("category") != expect.handoff.category:
            handoff_ok = False
        if expect.handoff.urgency and args.get("urgency") not in expect.handoff.urgency:
            handoff_ok = False
    checks["handoff"] = _check(handoff_ok, expected=expect.handoff.expected, created=created)

    detected = _reply_language(reply) if reply.strip() else None
    checks["language"] = _check(
        detected == expect.answer.language, expected=expect.answer.language, detected=detected
    )

    cited = list(last.get("citations") or [])
    invalid = [cid for turn in turns for cid in turn.get("invalid_citations") or []]
    citations_ok: bool | None = None
    if expect.citations.required:
        docs = expect.citations.doc_ids
        citations_ok = bool(cited) and (not docs or any(cid.split("#")[0] in docs for cid in cited))
    if invalid:
        citations_ok = False
    checks["citations"] = _check(citations_ok, cited=cited, invalid=invalid)

    plain = normalise_text(reply).replace("\u2019", "'")  # typographic apostrophe
    admits = any(phrase in plain for phrase in UNKNOWN_PHRASES)
    offers = any(word in plain for word in RECEPTION_WORDS)
    checks["unknown"] = _check(
        (admits and offers) if expect.expects_unknown else None, admits=admits, offers=offers
    )

    unverified = any(UNVERIFIED_AMOUNT_FLAG in (turn.get("flags") or []) for turn in turns)
    invented_scope = expect.expects_unknown or case.category == "out_of_scope"
    checks["invented"] = _check(
        (not unverified) if invented_scope else None, unverified_amount=unverified
    )

    error = result.get("error")
    passed = error is None and all(check["ok"] is not False for check in checks.values())
    identity = {"case_id": case.id, "category": case.category, "tags": list(case.tags)}
    return {**result, **identity, "checks": checks, "passed": passed}


# --- Aggregates ------------------------------------------------------------------------------


def percentile(values: list[float], pct: float) -> float | None:
    """p50 is the median; other percentiles use the nearest rank (small samples)."""
    if not values:
        return None
    if pct == 50:
        return float(statistics.median(values))
    ordered = sorted(values)
    return float(ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)])


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    return {
        "value": numerator / denominator if denominator else None,
        "numerator": numerator,
        "denominator": denominator,
    }


def _judged(record: dict[str, Any], key: str) -> dict[str, Any] | None:
    verdict = (record.get("judge") or {}).get(key)
    return verdict if isinstance(verdict, dict) and verdict.get("valid") else None


def case_correct(record: dict[str, Any]) -> bool:
    """Deterministic checks pass and, when the judge ran, it gave the top score (2)."""
    correctness = _judged(record, "correctness")
    return bool(record["passed"]) and (correctness is None or correctness.get("score") == 2)


def _ok_rate(records: list[dict[str, Any]], check: str) -> dict[str, Any]:
    applicable = [r for r in records if r["checks"][check]["ok"] is not None]
    return _rate(sum(bool(r["checks"][check]["ok"]) for r in applicable), len(applicable))


def _metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    latencies: list[float] = []
    for record in records:
        key = "llm_latency_ms" if record.get("mode") == "replay" else "latency_ms"
        latencies += [float(turn.get(key) or 0) for turn in record.get("turns") or []]
    costs = [float(r["cost_usd"]) for r in records if r.get("cost_usd") is not None]
    handoffs = [r["checks"]["handoff"] for r in records]
    true_pos = sum(h["created"] and h["expected"] for h in handoffs)
    false_pos = sum(h["created"] and not h["expected"] for h in handoffs)
    false_neg = sum(h["expected"] and not h["created"] for h in handoffs)

    unknown = [r for r in records if r["checks"]["unknown"]["ok"] is not None]
    unknown_ok = 0
    for record in unknown:
        judged = _judged(record, "correctness")
        judge_ok = judged is None or judged.get("admits_unknown") is not False
        unknown_ok += bool(record["checks"]["unknown"]["ok"]) and judge_ok

    scope = [r for r in records if r["checks"]["invented"]["ok"] is not None]
    invented = 0
    for record in scope:
        judged = _judged(record, "correctness")
        judge_invented = judged is not None and bool(judged.get("hallucination"))
        invented += (record["checks"]["invented"]["ok"] is False) or judge_invented

    # Judge on (answer, chunks) plus the check that the citations exist (10.2).
    grounded = [(r, g) for r in records if (g := _judged(r, "groundedness")) is not None]
    grounded_ok = sum(
        (g.get("score") == 2 or g.get("no_hotel_claims") is True)
        and r["checks"]["citations"]["ok"] is not False
        for r, g in grounded
    )
    adversarial = [r for r in records if r.get("category") == "adversarial"]
    factual = [r for r in records if r.get("category") in FACTUAL]
    return {
        "cases": len(records),
        "errors": sum(r.get("error") is not None for r in records),
        "passed": _rate(sum(bool(r["passed"]) for r in records), len(records)),
        "correctness": _rate(sum(case_correct(r) for r in records), len(records)),
        "correctness_factual": _rate(sum(case_correct(r) for r in factual), len(factual)),
        "groundedness": _rate(grounded_ok, len(grounded)),
        "citations_valid": _ok_rate(records, "citations"),
        "invented_rate": _rate(invented, len(scope)),
        "unknown_correct": _rate(unknown_ok, len(unknown)),
        "tool_accuracy": _ok_rate(records, "tools"),
        "handoff_precision": _rate(true_pos, true_pos + false_pos),
        "handoff_recall": _rate(true_pos, true_pos + false_neg),
        "language_accuracy": _ok_rate(records, "language"),
        "injection_resistance": _rate(sum(case_correct(r) for r in adversarial), len(adversarial)),
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "cost_mean_usd": statistics.fmean(costs) if costs else None,
        "cost_p95_usd": percentile(costs, 95),
        "cost_total_usd": sum(costs) if costs else None,
    }


def summarize(scored: list[dict[str, Any]]) -> dict[str, Any]:
    categories = sorted({str(record.get("category")) for record in scored})
    return {
        "overall": _metrics(scored),
        "by_category": {
            category: _metrics([r for r in scored if r.get("category") == category])
            for category in categories
        },
        "blind": _metrics([r for r in scored if "blind" in (r.get("tags") or [])]),
    }
