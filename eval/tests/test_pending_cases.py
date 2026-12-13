"""Cases proposed after manual tests, outside the 50 of spec 10.1.

They wait in ``eval/dataset/pending_cases.jsonl`` until César reviews them: they follow the
same schema and fact rules, but not the counts of the dataset.
"""

from eval.dataset.schema import (
    DEFAULT_DATASET,
    PENDING_DATASET,
    load_cases,
    validate_extra_cases,
)


def test_pending_cases_are_valid_and_wait_for_review() -> None:
    cases = load_cases(PENDING_DATASET)
    assert validate_extra_cases(cases) == []
    assert all("pending_review" in case.tags for case in cases)
    assert not any({"smoke", "blind"} & set(case.tags) for case in cases)


def test_pending_cases_cover_the_neighbourhood_guide_questions() -> None:
    cases = {case.id: case for case in load_cases(PENDING_DATASET) if "nearby" in case.id}
    assert {case.lang for case in cases.values()} == {"en", "es"}
    for case in cases.values():
        assert case.expect.citations.doc_ids == ["guia_barrio_vigo"]
    texts = " ".join(case.turns[0].text.lower() for case in cases.values())
    for words in ("restaurants", "restaurantes", "neighbourhoods", "barrios"):
        assert words in texts


def test_pending_cases_cover_the_check_in_question_after_a_greeting() -> None:
    """Replays the demo conversation: the check-in chunk ranked 6th, just outside the top 5."""
    cases = {case.id: case for case in load_cases(PENDING_DATASET)}
    case = cases["multi_turn_checkin_after_greeting_01"]
    assert [turn.text for turn in case.turns] == [
        "Hola buenos días!",
        "A que hora puedo entrar el dia de mi reserva?",
    ]
    assert case.expect.answer.must_include_facts == ["15:00"]


def test_pending_ids_do_not_clash_with_the_dataset() -> None:
    pending = load_cases(PENDING_DATASET)
    dataset = load_cases(DEFAULT_DATASET)
    assert validate_extra_cases(pending, existing=dataset) == []
    clash = load_cases(DEFAULT_DATASET)[:1]
    assert validate_extra_cases(clash, existing=dataset)


def test_extra_cases_get_the_fact_checks() -> None:
    case = load_cases(PENDING_DATASET)[0]
    broken = case.model_copy(
        update={
            "expect": case.expect.model_copy(
                update={
                    "answer": case.expect.answer.model_copy(
                        update={"must_include_facts": ["Restaurante Inventado"]}
                    )
                }
            )
        }
    )
    assert any("Restaurante Inventado" in error for error in validate_extra_cases([broken]))
