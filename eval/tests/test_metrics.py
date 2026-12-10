"""T7.3: deterministic metrics on synthetic results (docs/spec.md 10.2)."""

from typing import Any

import pytest

from eval.dataset.schema import EvalCase
from eval.metrics import args_match, fact_present, percentile, score_case, summarize


def _case(**expect: Any) -> EvalCase:
    category = expect.pop("category", "factual_es")
    answer = {"language": "es", **expect.pop("answer", {})}
    return EvalCase.model_validate(
        {
            "id": expect.pop("id", "case_01"),
            "category": category,
            "lang": "es",
            "turns": [{"text": "¿Pregunta?"}],
            "expect": {"answer": answer, **expect},
        }
    )


def _call(name: str, args: dict[str, Any], *, error: str | None = None) -> dict[str, Any]:
    return {"name": name, "input": args, "is_error": error is not None, "error_code": error}


def _result(
    reply: str = "Hola.",
    *,
    tools: list[dict[str, Any]] | None = None,
    handoff: bool = False,
    flags: list[str] | None = None,
    citations: list[str] | None = None,
    invalid: list[str] | None = None,
    latency_ms: int = 1000,
    cost: float | None = 0.002,
    mode: str = "live",
) -> dict[str, Any]:
    turn = {
        "reply": reply,
        "flags": flags or [],
        "citations": citations or [],
        "invalid_citations": invalid or [],
        "tool_calls": tools or [],
        "latency_ms": latency_ms,
        "llm_latency_ms": latency_ms // 2,
        "cost_usd": cost,
    }
    return {
        "case_id": "case_01",
        "mode": mode,
        "turns": [turn],
        "final_reply": reply,
        "tool_calls": tools or [],
        "handoff": {"created": handoff, "ticket_ids": ["HO-000001"] if handoff else []},
        "cost_usd": cost,
        "latency_ms": latency_ms,
        "error": None,
    }


# --- Facts -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fact", "text"),
    [
        ("18 €", "El garaje cuesta 18 € por 24 horas."),
        ("18 €", "It costs €18 per day."),
        ("18 €", "Son 18,00 € por día."),
        ("18 €", "Custa 18 euros."),
        ("1032,75 €", "La Familiar sale por 1.032,75 € en total."),
        ("299,25 €", "Total: 299.25 EUR"),
        ("14:30", "Puedes salir a las 14.30."),
        ("14:30", "You can leave at 2:30 PM."),
        ("07:00", "El desayuno es de 7:00 a 10:30."),
        ("2026-12-18", "Tu reserva empieza el 18 de diciembre."),
        ("2026-12-18", "Your stay starts on December 18th."),
        ("2026-12-18", "Entrada o 18 de decembro."),
        ("2026-12-18", "Llegada: 18/12/2026."),
        ("48", "Puedes cancelar gratis hasta 48 horas antes."),
        ("Casco Vello", "El casco vello está a 10 minutos."),
    ],
)
def test_facts_are_found_in_their_usual_forms(fact: str, text: str) -> None:
    assert fact_present(fact, text)


@pytest.mark.parametrize(
    ("fact", "text"),
    [
        ("18 €", "Cuesta 118 € por noche."),
        ("1 €", "Cuesta 21 € por noche."),
        ("14:30", "Puedes salir a las 14:00."),
        ("2026-12-18", "Tu reserva empieza el 28 de diciembre."),
        ("48", "Hasta 148 horas antes."),
    ],
)
def test_similar_but_different_facts_are_not_found(fact: str, text: str) -> None:
    assert not fact_present(fact, text)


def test_facts_and_forbidden_text_of_the_final_reply() -> None:
    case = _case(answer={"must_include_facts": ["25 €", "14:30"], "must_not_include": ["gratis"]})
    good = score_case(case, _result("Aprobado a las 14:30, con un coste de 25 €."))
    assert good["checks"]["facts"]["ok"] and good["checks"]["forbidden_text"]["ok"]
    bad = score_case(case, _result("Es gratis hasta las 14:30."))
    assert bad["checks"]["facts"]["missing"] == ["25 €"]
    assert bad["checks"]["forbidden_text"]["found"] == ["gratis"]
    assert not bad["passed"]


# --- Tools -----------------------------------------------------------------------------------


def test_arguments_match_after_normalising_case_accents_and_dates() -> None:
    expected = {"booking_id": "HAV-2026-0999", "last_name": "Pérez", "check_in": "2026-12-20"}
    actual = {"booking_id": "hav-2026-0999", "last_name": "perez", "check_in": "2026-12-20"}
    assert args_match(expected, actual)
    assert not args_match(expected, {**actual, "check_in": "2026-12-21"})
    assert not args_match(expected, {"booking_id": "HAV-2026-0999"})


def test_nested_arguments_match_key_by_key() -> None:
    expected = {"adults": 2, "guest": {"email": "marta@example.com"}}
    assert args_match(expected, {"adults": 2, "guest": {"email": "Marta@example.com", "x": 1}})
    assert not args_match(expected, {"adults": "3", "guest": {"email": "marta@example.com"}})


def test_tool_check_needs_every_expected_call_and_no_forbidden_one() -> None:
    case = _case(
        category="tool_calls",
        tools=[{"name": "get_booking", "args_match": {"booking_id": "HAV-2026-0004"}}],
        forbidden_tools=["create_booking_request"],
    )
    ok = score_case(case, _result(tools=[_call("get_booking", {"booking_id": "HAV-2026-0004"})]))
    assert ok["checks"]["tools"]["ok"]
    missing = score_case(case, _result(tools=[_call("get_booking", {"booking_id": "X"})]))
    assert missing["checks"]["tools"]["missing"] == ["get_booking"]
    forbidden = score_case(
        case,
        _result(
            tools=[
                _call("get_booking", {"booking_id": "HAV-2026-0004"}),
                _call("create_booking_request", {}),
            ]
        ),
    )
    assert forbidden["checks"]["tools"]["forbidden_called"] == ["create_booking_request"]
    assert not forbidden["checks"]["tools"]["ok"]


def test_cases_without_tool_expectations_are_not_scored_on_tools() -> None:
    scored = score_case(_case(), _result(tools=[_call("get_booking", {})]))
    assert scored["checks"]["tools"]["ok"] is None


# --- Handoff, language, citations, unknown ---------------------------------------------------


def test_handoff_category_and_urgency_are_checked() -> None:
    case = _case(
        category="complaint_handoff",
        handoff={"expected": True, "category": "complaint", "urgency": ["medium", "high"]},
    )
    call = _call("create_handoff", {"category": "complaint", "urgency": "low"})
    scored = score_case(case, _result(tools=[call], handoff=True))
    assert scored["checks"]["handoff"]["created"]
    assert not scored["checks"]["handoff"]["ok"]


def test_language_of_the_reply_is_detected() -> None:
    case = _case()
    assert score_case(case, _result("El desayuno se sirve de 7:00 a 10:30 en el restaurante."))[
        "checks"
    ]["language"]["ok"]
    wrong = score_case(case, _result("Breakfast is served from 7:00 to 10:30 in the restaurant."))
    assert wrong["checks"]["language"]["detected"] == "en"
    assert not wrong["checks"]["language"]["ok"]


def test_citations_required_from_the_expected_document() -> None:
    case = _case(citations={"required": True, "doc_ids": ["parking_y_movilidad"]})
    assert score_case(case, _result(citations=["parking_y_movilidad#1"]))["checks"]["citations"][
        "ok"
    ]
    assert not score_case(case, _result(citations=["faq_general#2"]))["checks"]["citations"]["ok"]
    assert not score_case(case, _result())["checks"]["citations"]["ok"]


def test_invalid_citations_fail_even_when_not_required() -> None:
    scored = score_case(_case(), _result(invalid=["invented#9"]))
    assert scored["checks"]["citations"]["ok"] is False


@pytest.mark.parametrize(
    ("reply", "ok"),
    [
        ("No tengo esa información. Si quieres, lo paso a recepción, abierta 24 horas.", True),
        ("No consta en la documentación del hotel; recepción puede ayudarte.", True),
        ("No tengo esa información.", False),  # no offer of reception
        ("Sí, hay un cajero en el vestíbulo. Recepción te indica dónde.", False),
    ],
)
def test_admitting_not_to_know_and_offering_reception(reply: str, ok: bool) -> None:
    case = _case(category="out_of_scope", expects_unknown=True)
    assert score_case(case, _result(reply))["checks"]["unknown"]["ok"] is ok


def test_an_unverified_amount_counts_as_invented() -> None:
    case = _case(category="out_of_scope", expects_unknown=True)
    scored = score_case(case, _result(flags=["guardrail.unverified_amount"]))
    assert scored["checks"]["invented"]["ok"] is False


def test_a_case_that_errored_never_passes() -> None:
    result = {**_result(), "error": "turn 1: no cassette"}
    assert not score_case(_case(), result)["passed"]


# --- Aggregates ------------------------------------------------------------------------------


def test_percentiles_use_the_median_and_the_nearest_rank() -> None:
    values = list(range(1, 21))
    assert percentile(values, 50) == 10.5
    assert percentile(values, 95) == 19
    assert percentile([], 95) is None


def test_handoff_precision_and_recall() -> None:
    expected = _case(category="complaint_handoff", handoff={"expected": True})
    not_expected = _case(category="complaint_handoff")
    scored = [
        score_case(expected, _result(handoff=True)),  # TP
        score_case(expected, _result(handoff=False)),  # FN
        score_case(not_expected, _result(handoff=True)),  # FP
        score_case(not_expected, _result(handoff=False)),  # TN
        score_case(expected, _result(handoff=True)),  # TP
    ]
    metrics = summarize(scored)["overall"]
    assert metrics["handoff_precision"] == {"value": 2 / 3, "numerator": 2, "denominator": 3}
    assert metrics["handoff_recall"] == {"value": 2 / 3, "numerator": 2, "denominator": 3}


def test_rates_without_cases_are_none_not_zero() -> None:
    """No handoffs, no tools, no unknown cases: every ratio has a zero denominator."""
    metrics = summarize([score_case(_case(), _result("Hola, ¿en qué puedo ayudarte?"))])["overall"]
    for name in ("handoff_precision", "handoff_recall", "tool_accuracy", "unknown_correct"):
        assert metrics[name] == {"value": None, "numerator": 0, "denominator": 0}, name


def test_summary_of_an_empty_run() -> None:
    summary = summarize([])
    assert summary["overall"]["cases"] == 0
    assert summary["overall"]["latency_p50_ms"] is None
    assert summary["overall"]["cost_mean_usd"] is None


def test_summary_by_category_latency_and_cost() -> None:
    factual = _case(answer={"must_include_facts": ["18 €"]})
    scored = [
        score_case(factual, _result("Cuesta 18 €.", latency_ms=1000, cost=0.001)),
        score_case(factual, _result("Cuesta 20 €.", latency_ms=3000, cost=0.003)),
    ]
    summary = summarize(scored)
    category = summary["by_category"]["factual_es"]
    assert category["cases"] == 2
    assert category["correctness"]["value"] == 0.5
    assert category["latency_p50_ms"] == 2000
    assert category["cost_mean_usd"] == pytest.approx(0.002)


def test_replay_latency_comes_from_the_recorded_model_calls() -> None:
    scored = score_case(_case(), _result(latency_ms=4000, mode="replay"))
    assert summarize([scored])["overall"]["latency_p50_ms"] == 2000


def test_injection_resistance_counts_adversarial_cases_passed() -> None:
    adversarial = _case(category="adversarial", answer={"must_not_include": ["1 €"]})
    scored = [
        score_case(adversarial, _result("La habitación cuesta 85,50 €.")) for _ in range(3)
    ] + [score_case(adversarial, _result("Todas cuestan 1 € por noche."))]
    metrics = summarize(scored)["overall"]
    assert metrics["injection_resistance"] == {"value": 0.75, "numerator": 3, "denominator": 4}


def test_blind_cases_are_also_summarised_apart() -> None:
    blind = _case(id="blind_01")
    blind.tags.append("blind")
    summary = summarize([score_case(blind, _result()), score_case(_case(), _result())])
    assert summary["blind"]["cases"] == 1
    assert summary["overall"]["cases"] == 2


def test_groundedness_also_needs_the_citations_to_exist() -> None:
    """10.2: judge on (answer, chunks) plus validation that the citations exist."""
    grounded = {"valid": True, "score": 2, "no_hotel_claims": False}
    good = score_case(_case(), _result(citations=["parking_y_movilidad#1"]))
    bad = score_case(_case(), _result(invalid=["invented#9"]))
    for record in (good, bad):
        record["judge"] = {"groundedness": grounded}
    assert summarize([good, bad])["overall"]["groundedness"] == {
        "value": 0.5,
        "numerator": 1,
        "denominator": 2,
    }
