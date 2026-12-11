"""T7.4: the LLM judge with a fake provider (docs/spec.md 10.2, D-011, Q-012)."""

import csv
import json
from pathlib import Path
from typing import Any

import pytest

from agent.providers.base import LLMError, LLMRequest
from agent.providers.fake import ScriptedProvider, scripted_text
from eval.calibration import agreement
from eval.calibration import main as calibration_main
from eval.dataset.schema import DEFAULT_DATASET, EvalCase, load_cases
from eval.judge import Judge, write_calibration_sheet
from eval.run import RunConfig, run_eval

CORRECT = {"score": 2, "hallucination": False, "admits_unknown": None, "justification": "Ok."}
GROUNDED = {"score": 2, "no_hotel_claims": False, "unsupported_claims": [], "justification": "Ok."}


def _both_valid() -> ScriptedProvider:
    return ScriptedProvider(
        [scripted_text(json.dumps(CORRECT)), scripted_text(json.dumps(GROUNDED))]
    )


@pytest.fixture(scope="module")
def cases() -> dict[str, EvalCase]:
    return {case.id: case for case in load_cases(DEFAULT_DATASET)}


def _record(
    reply: str = "El parking cuesta 18 € por 24 h. [fuente: parking_y_movilidad#1]",
) -> dict[str, Any]:
    return {
        "final_reply": reply,
        "turns": [
            {
                "user": "Bos días, ten aparcadoiro o hotel e canto custa?",
                "reply": reply,
                "documents": [{"chunk_id": "parking_y_movilidad#1", "text": "18 € por 24 h."}],
                "tool_calls": [],
            }
        ],
        "tool_calls": [],
    }


def test_the_judge_returns_both_validated_verdicts(cases: dict[str, EvalCase]) -> None:
    llm = _both_valid()
    verdicts = Judge(llm).evaluate(cases["factual_gl_parking_01"], _record())
    assert verdicts["correctness"]["valid"] and verdicts["correctness"]["score"] == 2
    assert verdicts["groundedness"]["valid"] and verdicts["groundedness"]["score"] == 2


def test_requests_have_no_temperature_and_no_prefill(cases: dict[str, EvalCase]) -> None:
    llm = _both_valid()
    Judge(llm).evaluate(cases["factual_gl_parking_01"], _record())
    for request in llm.requests:
        assert request.temperature is None
        assert request.messages[-1].role == "user"  # never an assistant prefill
    correctness, groundedness = (r.system for r in llm.requests)
    assert "correctness" in correctness.lower() and "ground" in groundedness.lower()


def test_the_judge_sees_the_reference_the_reply_and_the_documents(
    cases: dict[str, EvalCase],
) -> None:
    llm = _both_valid()
    Judge(llm).evaluate(cases["factual_gl_parking_01"], _record())
    correctness, groundedness = (str(r.messages[0].content[0]) for r in llm.requests)
    assert "18 €" in correctness and "aparcadoiro" in correctness
    assert "parking_y_movilidad#1" in groundedness


def test_invalid_json_is_retried(cases: dict[str, EvalCase]) -> None:
    llm = ScriptedProvider(
        [
            scripted_text("The answer is correct, score 2."),
            scripted_text("```json\n" + json.dumps(CORRECT) + "\n```"),
            scripted_text(json.dumps(GROUNDED)),
        ]
    )
    verdicts = Judge(llm).evaluate(cases["factual_gl_parking_01"], _record())
    assert verdicts["correctness"]["valid"]
    assert verdicts["correctness"]["attempts"] == 2
    # The retry is a new user turn that explains the problem, not a prefill.
    retry = llm.requests[1]
    assert [m.role for m in retry.messages] == ["user", "assistant", "user"]
    assert "JSON" in str(retry.messages[-1].content[0])


def test_json_outside_the_schema_is_retried(cases: dict[str, EvalCase]) -> None:
    llm = ScriptedProvider(
        [
            scripted_text(json.dumps({**CORRECT, "score": 3})),
            scripted_text(json.dumps(CORRECT)),
            scripted_text(json.dumps(GROUNDED)),
        ]
    )
    assert Judge(llm).evaluate(cases["factual_gl_parking_01"], _record())["correctness"]["valid"]


def test_after_the_retries_the_verdict_is_marked_invalid(cases: dict[str, EvalCase]) -> None:
    llm = ScriptedProvider([scripted_text("no json")] * 3 + [scripted_text(json.dumps(GROUNDED))])
    verdict = Judge(llm, max_retries=2).evaluate(cases["factual_gl_parking_01"], _record())
    assert verdict["correctness"]["valid"] is False
    assert verdict["correctness"]["attempts"] == 3
    assert verdict["correctness"]["error"]
    assert verdict["groundedness"]["valid"]


def test_a_provider_error_gives_an_invalid_verdict(cases: dict[str, EvalCase]) -> None:
    llm = ScriptedProvider([LLMError("throttled", provider="fake")] * 2)
    verdicts = Judge(llm, max_retries=0).evaluate(cases["factual_gl_parking_01"], _record())
    assert verdicts["correctness"]["valid"] is False
    assert "throttled" in verdicts["correctness"]["error"]


def _judge_factory(case: EvalCase) -> ScriptedProvider:
    def reply(request: LLMRequest) -> Any:
        verdict = GROUNDED if "ground" in request.system.lower() else CORRECT
        return scripted_text(json.dumps(verdict))

    return ScriptedProvider([reply, reply])


def test_the_run_judges_every_case_and_writes_the_calibration_sheet(tmp_path: Path) -> None:
    run = run_eval(
        RunConfig(mode="live", provider="oracle", embedding_provider="fake", out=tmp_path),
        judge_factory=_judge_factory,
    )
    assert len(run.results) == 50
    assert all(r["judge"]["correctness"]["valid"] for r in run.results)
    assert all(r["judge"]["groundedness"]["valid"] for r in run.results)
    assert run.summary["overall"]["groundedness"]["denominator"] == 50
    with (tmp_path / "calibration_sheet.csv").open(encoding="utf-8") as sheet:
        rows = list(csv.DictReader(sheet))
    assert len(rows) == 10
    assert len({row["category"] for row in rows}) == 9  # every category, one twice
    assert {"judge_correctness", "cesar_correctness", "reply"} <= set(rows[0])


def test_the_calibration_sample_is_stable_for_a_seed(tmp_path: Path) -> None:
    records = [
        {"case_id": f"c{i}", "category": f"cat{i % 3}", "final_reply": "", "judge": {}}
        for i in range(12)
    ]
    first, second = tmp_path / "a.csv", tmp_path / "b.csv"
    write_calibration_sheet(records, {}, first, seed=42, size=4)
    write_calibration_sheet(records, {}, second, seed=42, size=4)
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")


def test_agreement_of_a_filled_sheet(tmp_path: Path) -> None:
    sheet = tmp_path / "calibration_sheet.csv"
    rows = [
        {"case_id": "a", "judge_correctness": "2", "cesar_correctness": "2",
         "judge_groundedness": "2", "cesar_groundedness": "2"},
        {"case_id": "b", "judge_correctness": "1", "cesar_correctness": "2",
         "judge_groundedness": "2", "cesar_groundedness": "2"},
        {"case_id": "c", "judge_correctness": "0", "cesar_correctness": "",
         "judge_groundedness": "2", "cesar_groundedness": ""},
    ]  # fmt: skip
    with sheet.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    result = agreement(sheet)
    assert result["correctness"] == {"agree": 1, "reviewed": 2, "rate": 0.5}
    assert result["groundedness"] == {"agree": 2, "reviewed": 2, "rate": 1.0}
    assert calibration_main([str(sheet)]) == 0


def test_agreement_without_reviews_is_none(tmp_path: Path) -> None:
    sheet = tmp_path / "calibration_sheet.csv"
    sheet.write_text(
        "case_id,judge_correctness,cesar_correctness,judge_groundedness,cesar_groundedness\n"
        "a,2,,2,\n",
        encoding="utf-8",
    )
    assert agreement(sheet)["correctness"] == {"agree": 0, "reviewed": 0, "rate": None}


def test_the_judge_sees_the_error_the_model_saw() -> None:
    """A denied late check-out says why; with only the code the judge marked the reason as
    unsupported (tool_late_checkout_denied_01, live run of 2026-12-11)."""
    from eval.judge import _tool_lines

    record = {
        "tool_calls": [
            {
                "name": "request_late_checkout",
                "input": {"booking_id": "HAV-2026-0005"},
                "is_error": True,
                "error_code": "late_checkout_denied",
                "error": {
                    "code": "late_checkout_denied",
                    "message": "late check-out is only available for confirmed bookings",
                    "details": {"reason": "booking_not_confirmed"},
                },
                "output": None,
            }
        ]
    }
    line = _tool_lines(record)
    assert "only available for confirmed bookings" in line
    assert "booking_not_confirmed" in line


def test_the_trace_of_a_failed_call_keeps_the_error_the_model_saw() -> None:
    from agent.providers.base import ToolResultBlock
    from agent.tools.registry import ToolCallRecord

    error = {"error": {"code": "x", "message": "why", "details": {"reason": "r"}}}
    record = ToolCallRecord(
        name="t",
        input={},
        result=ToolResultBlock(tool_use_id="c", content=json.dumps(error), is_error=True),
        error_code="x",
        latency_ms=1,
    )
    assert record.trace()["error"] == error["error"]
