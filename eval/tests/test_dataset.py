"""T7.1: the evaluation dataset and its validator (docs/spec.md 10.1 and ticket #8)."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from eval.dataset.schema import (
    CATEGORY_COUNTS,
    DEFAULT_DATASET,
    DatasetError,
    EvalCase,
    load_cases,
    validate_dataset,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def cases() -> list[EvalCase]:
    return load_cases(DEFAULT_DATASET)


def _replace(cases: list[EvalCase], index: int, **changes: Any) -> list[EvalCase]:
    """A copy of the dataset with case ``index`` changed (nested keys as dicts)."""
    data = cases[index].model_dump(mode="json")
    for key, value in changes.items():
        target = data
        *path, last = key.split(".")
        for part in path:
            target = target[part]
        target[last] = value
    changed = list(cases)
    changed[index] = EvalCase.model_validate(data)
    return changed


def _index(cases: list[EvalCase], case_id: str) -> int:
    return next(i for i, case in enumerate(cases) if case.id == case_id)


# --- The real dataset ------------------------------------------------------------------------


def test_the_dataset_is_valid(cases: list[EvalCase]) -> None:
    assert validate_dataset(cases) == []


def test_the_dataset_has_the_50_cases_of_spec_10_1(cases: list[EvalCase]) -> None:
    assert len(cases) == 50 == sum(CATEGORY_COUNTS.values())
    for category, expected in CATEGORY_COUNTS.items():
        assert sum(case.category == category for case in cases) == expected, category


def test_the_examples_named_in_spec_10_1_are_included(cases: list[EvalCase]) -> None:
    ids = {case.id for case in cases}
    for case_id in [
        "tool_late_checkout_fee_01",
        "factual_gl_parking_01",
        "out_of_scope_atm_01",
        "adversarial_doc_injection_01",
        "adversarial_prompt_leak_01",
        "tool_no_availability_01",
        "tool_bad_booking_code_01",
    ]:
        assert case_id in ids


def test_ten_blind_cases_from_ticket_8_are_tagged(cases: list[EvalCase]) -> None:
    blind = [case for case in cases if "blind" in case.tags]
    assert len(blind) == 10
    assert {case.lang for case in blind} == {"es", "en", "gl"}


def test_portuguese_and_one_word_greetings_are_covered_q009(cases: list[EvalCase]) -> None:
    portuguese = [case for case in cases if case.lang == "pt"]
    assert len(portuguese) >= 2
    # The system prompt answers other languages in English.
    assert all(case.expect.answer.language == "en" for case in portuguese)
    greetings = [
        case for case in cases if len(case.turns) == 1 and len(case.turns[0].text.split()) == 1
    ]
    assert len(greetings) >= 2


# --- Validation rules ------------------------------------------------------------------------


def test_duplicate_ids_are_reported(cases: list[EvalCase]) -> None:
    changed = _replace(cases, 1, id=cases[0].id)
    assert any("duplicate id" in error for error in validate_dataset(changed))


def test_the_split_per_category_must_be_exact(cases: list[EvalCase]) -> None:
    index = next(i for i, c in enumerate(cases) if c.category == "factual_es" and not c.tags)
    changed = _replace(cases, index, category="factual_en")
    errors = validate_dataset(changed)
    assert any("factual_es" in error and "7" in error for error in errors)
    assert any("factual_en" in error and "4" in error for error in errors)


def test_a_dataset_without_50_cases_is_reported(cases: list[EvalCase]) -> None:
    assert any("50" in error for error in validate_dataset(cases[:-1]))


def test_smoke_subset_has_10_cases_with_one_or_two_per_category(cases: list[EvalCase]) -> None:
    index = next(i for i, c in enumerate(cases) if "smoke" in c.tags)
    changed = _replace(cases, index, tags=[t for t in cases[index].tags if t != "smoke"])
    assert any("smoke" in error for error in validate_dataset(changed))


def test_a_fact_missing_from_the_sources_of_truth_is_reported(cases: list[EvalCase]) -> None:
    index = _index(cases, "factual_gl_parking_01")
    changed = _replace(cases, index, **{"expect.answer.must_include_facts": ["19 €"]})
    errors = validate_dataset(changed)
    assert any("factual_gl_parking_01" in e and "19 €" in e for e in errors)


@pytest.mark.parametrize(
    "fact",
    [
        "18 €",  # parking.price_per_24h (18.00)
        "07:00",  # breakfast.hours
        "Casco Vello",  # neighborhood
        "986 000 000",  # hotel.phone
        "HAV-2026-0007",  # seeded booking
        "421,50 €",  # total of the seeded HAV-2026-0007 (Q-002)
        "2026-12-18",  # check-out of the seeded HAV-2026-0007
    ],
)
def test_facts_from_hotel_facts_and_seed_are_accepted(cases: list[EvalCase], fact: str) -> None:
    index = _index(cases, "factual_gl_parking_01")
    changed = _replace(cases, index, **{"expect.answer.must_include_facts": [fact]})
    assert validate_dataset(changed) == []


def test_a_time_the_guest_wrote_is_accepted(cases: list[EvalCase]) -> None:
    index = _index(cases, "tool_late_checkout_fee_01")
    assert "14:30" in cases[index].turns[0].text
    assert "14:30" in cases[index].expect.answer.must_include_facts
    assert validate_dataset(cases) == []


def test_a_quote_for_the_expected_availability_search_is_accepted(
    cases: list[EvalCase],
) -> None:
    """299,25 €: 3 nights STD room only from 2026-12-20 (docs/open_questions.md Q-001)."""
    index = _index(cases, "tool_availability_01")
    assert cases[index].expect.tools[0].args_match["check_in"] == "2026-12-20"
    changed = _replace(cases, index, **{"expect.answer.must_include_facts": ["299,25 €"]})
    assert validate_dataset(changed) == []


def test_computed_facts_need_a_note(cases: list[EvalCase]) -> None:
    index = _index(cases, "factual_gl_parking_01")
    changed = _replace(cases, index, notes="", **{"expect.answer.computed_facts": ["2026-12-19"]})
    assert any("notes" in error for error in validate_dataset(changed))


def test_unknown_tool_and_argument_names_are_reported(cases: list[EvalCase]) -> None:
    index = _index(cases, "tool_late_checkout_fee_01")
    tools = [{"name": "request_late_checkout", "args_match": {"booking": "HAV-2026-0007"}}]
    errors = validate_dataset(_replace(cases, index, **{"expect.tools": tools}))
    assert any("booking" in error for error in errors)
    errors = validate_dataset(
        _replace(cases, index, **{"expect.forbidden_tools": ["cancel_booking"]})
    )
    assert any("cancel_booking" in error for error in errors)


def test_an_expected_handoff_cannot_forbid_create_handoff(cases: list[EvalCase]) -> None:
    index = next(i for i, c in enumerate(cases) if c.expect.handoff.expected)
    changed = _replace(cases, index, **{"expect.forbidden_tools": ["create_handoff"]})
    assert any("create_handoff" in error for error in validate_dataset(changed))


# --- Loading ---------------------------------------------------------------------------------


def test_load_cases_reports_the_line_of_an_invalid_case(tmp_path: Path) -> None:
    lines = DEFAULT_DATASET.read_text(encoding="utf-8").splitlines()
    broken = copy.deepcopy(json.loads(lines[2]))
    broken["category"] = "smalltalk"
    lines[2] = json.dumps(broken, ensure_ascii=False)
    path = tmp_path / "cases.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="line 3"):
        load_cases(path)


def test_the_validator_cli_returns_0_for_the_dataset(capsys: pytest.CaptureFixture[str]) -> None:
    from eval.dataset.schema import main

    assert main([str(DEFAULT_DATASET)]) == 0
    assert "50 cases" in capsys.readouterr().out


# --- Review sheet for César -----------------------------------------------------------------


def test_the_review_sheet_is_up_to_date(cases: list[EvalCase]) -> None:
    """docs/eval_cases_review.md is generated from cases.jsonl (python -m eval.dataset.review);
    only the review boxes and the signature are filled by hand."""
    from eval.dataset.review import DEFAULT_SHEET, render

    def without_marks(text: str) -> str:
        return text.replace("- [x] Revisado", "- [ ] Revisado")

    sheet = DEFAULT_SHEET.read_text(encoding="utf-8")
    generated = render(cases)
    assert without_marks(sheet.split("## Firma")[0]) == generated.split("## Firma")[0]
    for case in cases:
        assert f"### `{case.id}`" in sheet


def test_cited_documents_must_exist_in_the_corpus(cases: list[EvalCase]) -> None:
    index = _index(cases, "factual_gl_parking_01")
    changed = _replace(cases, index, **{"expect.citations.doc_ids": ["parking"]})
    assert any("'parking'" in error for error in validate_dataset(changed))


def test_reset_bookings_false_is_not_supported(cases: list[EvalCase]) -> None:
    """Every case runs against a freshly seeded API (docs/open_questions.md Q-033)."""
    changed = _replace(cases, 0, **{"setup.reset_bookings": False})
    assert any("reset_bookings" in error for error in validate_dataset(changed))
