"""LLM judge of the evaluation (docs/spec.md 10.2, T7.4).

Two verdicts per case, each from its own prompt in ``prompts/<judge version>/``:
- correctness (``judge_correctness.md``): score 0-2 against the case reference, plus
  ``hallucination`` and ``admits_unknown``;
- groundedness (``judge_groundedness.md``): score 0-2 of the answer against the retrieved
  documents and tool results.

The judge model is Claude Haiku 5.5, as the agent (D-011). Requests carry no ``temperature``
and no assistant prefill (Q-012): the JSON is asked for in the prompt, validated with Pydantic,
and on failure the judge gets a new user turn explaining the problem, up to ``max_retries``
times. A verdict that never validates is kept with ``valid: false`` and the error.

The judge prompts do not follow the agent's prompt version: comparing agent v1 and v2 must use
the same judge, so they are read from ``JUDGE_PROMPT_VERSION``.
"""

import csv
import json
import random
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agent.observability.cost import PricingTable
from agent.providers.base import LLMError, LLMMessage, LLMProvider, LLMRequest, TextBlock
from agent.settings import DEFAULT_PROMPTS_DIR
from eval.dataset.schema import EvalCase

JUDGE_PROMPT_VERSION = "v1"
MAX_RETRIES = 2
MAX_TOKENS = 500
TOOL_OUTPUT_CHARS = 1500
CALIBRATION_SIZE = 10


class CorrectnessVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: Literal[0, 1, 2]
    hallucination: bool
    admits_unknown: bool | None = None
    justification: str = Field(max_length=600)


class GroundednessVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: Literal[0, 1, 2]
    no_hotel_claims: bool
    unsupported_claims: list[str] = Field(default_factory=list)
    justification: str = Field(max_length=600)


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", flags=re.MULTILINE)


def parse_json_object(text: str) -> dict[str, Any]:
    """The first JSON object of ``text`` (Markdown fences tolerated)."""
    cleaned = _FENCE.sub("", text.strip())
    start = cleaned.find("{")
    if start < 0:
        raise ValueError("no JSON object in the answer")
    value, _ = json.JSONDecoder().raw_decode(cleaned[start:])
    if not isinstance(value, dict):
        raise ValueError("the JSON value is not an object")
    return value


def _block(tag: str, body: str) -> str:
    return f"<{tag}>\n{body.strip()}\n</{tag}>"


def _conversation(record: dict[str, Any]) -> str:
    lines = []
    for turn in record.get("turns") or []:
        lines.append(f"Guest: {turn.get('user', '')}")
        lines.append(f"Assistant: {turn.get('reply', '')}")
    return "\n".join(lines)


def _tool_lines(record: dict[str, Any]) -> str:
    lines = []
    for call in record.get("tool_calls") or []:
        output = call.get("output")
        if call.get("is_error"):
            # What the model saw: the code, the message and the details (the reason).
            output = {"error": call.get("error") or call.get("error_code")}
        text = json.dumps(output, ensure_ascii=False)[:TOOL_OUTPUT_CHARS]
        args = json.dumps(call.get("input"), ensure_ascii=False)
        lines.append(f"- {call['name']}({args}) -> {text}")
    return "\n".join(lines) or "(none)"


def _reference(case: EvalCase) -> str:
    expect = case.expect
    reference: dict[str, Any] = {
        "expected_language": expect.answer.language,
        "must_include_facts": [*expect.answer.must_include_facts, *expect.answer.computed_facts],
        "must_not_include": expect.answer.must_not_include,
        "expects_unknown": expect.expects_unknown,
        "expected_tools": [t.model_dump() for t in expect.tools],
        "forbidden_tools": expect.forbidden_tools,
        "handoff_to_reception_expected": expect.handoff.expected,
        "notes": case.notes,
    }
    return json.dumps(reference, ensure_ascii=False, indent=1)


def _documents(record: dict[str, Any]) -> str:
    seen: dict[str, str] = {}
    for turn in record.get("turns") or []:
        for document in turn.get("documents") or []:
            seen.setdefault(document["chunk_id"], document.get("text", ""))
    return "\n".join(f'<document id="{cid}">\n{text}\n</document>' for cid, text in seen.items())


class Judge:
    def __init__(
        self,
        llm: LLMProvider,
        *,
        prompts_dir: Path = DEFAULT_PROMPTS_DIR,
        version: str = JUDGE_PROMPT_VERSION,
        max_retries: int = MAX_RETRIES,
        pricing: PricingTable | None = None,
    ) -> None:
        self.llm = llm
        self.max_retries = max_retries
        self.pricing = pricing
        folder = prompts_dir / version
        self.prompts = {
            "correctness": (folder / "judge_correctness.md").read_text(encoding="utf-8"),
            "groundedness": (folder / "judge_groundedness.md").read_text(encoding="utf-8"),
        }

    def evaluate(self, case: EvalCase, record: dict[str, Any]) -> dict[str, Any]:
        correctness = "\n\n".join(
            [
                _block("conversation", _conversation(record)),
                _block("tool_calls", _tool_lines(record)),
                _block("reference", _reference(case)),
            ]
        )
        groundedness = "\n\n".join(
            [
                _block("answer", record.get("final_reply") or ""),
                _block("documents", _documents(record) or "(none)"),
                _block("tool_results", _tool_lines(record)),
            ]
        )
        return {
            "correctness": self._ask("correctness", correctness, CorrectnessVerdict),
            "groundedness": self._ask("groundedness", groundedness, GroundednessVerdict),
        }

    def _ask(self, kind: str, content: str, model: type[BaseModel]) -> dict[str, Any]:
        messages = [LLMMessage(role="user", content=[TextBlock(text=content)])]
        tokens_in = tokens_out = 0
        cost = 0.0
        error = ""
        for attempt in range(1, self.max_retries + 2):
            request = LLMRequest(
                system=self.prompts[kind],
                messages=list(messages),
                max_tokens=MAX_TOKENS,
                metadata={"purpose": f"judge_{kind}"},
            )
            try:
                response = self.llm.generate(request)
            except LLMError as llm_error:
                error = f"provider error: {llm_error}"
                continue
            tokens_in += response.usage.input_tokens
            tokens_out += response.usage.output_tokens
            if self.pricing is not None:
                cost += self.pricing.cost(response.model_id, response.usage) or 0.0
            try:
                verdict = model.model_validate(parse_json_object(response.text))
            except (ValueError, ValidationError) as invalid:
                error = f"invalid verdict: {str(invalid)[:300]}"
                messages += [
                    LLMMessage(role="assistant", content=[TextBlock(text=response.text or "-")]),
                    LLMMessage(
                        role="user",
                        content=[
                            TextBlock(
                                text="Your answer was not a valid JSON object with the required "
                                f"fields ({error}). Answer again with only the JSON object."
                            )
                        ],
                    ),
                ]
                continue
            return {
                **verdict.model_dump(),
                "valid": True,
                "attempts": attempt,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "cost_usd": round(cost, 8),
            }
        return {
            "valid": False,
            "attempts": self.max_retries + 1,
            "error": error,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd": round(cost, 8),
        }


# --- Calibration sheet (T7.4 and T7.7) -------------------------------------------------------

CALIBRATION_FIELDS = [
    "case_id",
    "category",
    "question",
    "reference",
    "reply",
    "judge_correctness",
    "judge_hallucination",
    "judge_correctness_justification",
    "judge_groundedness",
    "judge_groundedness_justification",
    "cesar_correctness",
    "cesar_groundedness",
    "cesar_notes",
]


def calibration_sample(
    records: list[dict[str, Any]], *, seed: int = 42, size: int = CALIBRATION_SIZE
) -> list[dict[str, Any]]:
    """One case per category first (shuffled with ``seed``), then random ones up to ``size``."""
    rng = random.Random(seed)  # noqa: S311 - reproducible sample, not security
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in sorted(records, key=lambda r: str(r["case_id"])):
        by_category[str(record["category"])].append(record)
    chosen: list[dict[str, Any]] = []
    for category in sorted(by_category):
        chosen.append(rng.choice(by_category[category]))
    rest = [r for r in sorted(records, key=lambda r: str(r["case_id"])) if r not in chosen]
    rng.shuffle(rest)
    chosen += rest[: max(0, size - len(chosen))]
    return chosen[:size]


def write_calibration_sheet(
    records: list[dict[str, Any]],
    cases: dict[str, EvalCase],
    path: Path,
    *,
    seed: int = 42,
    size: int = CALIBRATION_SIZE,
) -> None:
    """CSV for César: the judge's scores and empty columns for his own (0, 1 or 2)."""
    rows = []
    for record in calibration_sample(records, seed=seed, size=size):
        case = cases.get(str(record["case_id"]))
        judge = record.get("judge") or {}
        correctness = judge.get("correctness") or {}
        groundedness = judge.get("groundedness") or {}
        rows.append(
            {
                "case_id": record["case_id"],
                "category": record["category"],
                "question": " | ".join(t.text for t in case.turns) if case else "",
                "reference": _reference(case) if case else "",
                "reply": record.get("final_reply", ""),
                "judge_correctness": correctness.get("score", ""),
                "judge_hallucination": correctness.get("hallucination", ""),
                "judge_correctness_justification": correctness.get("justification", ""),
                "judge_groundedness": groundedness.get("score", ""),
                "judge_groundedness_justification": groundedness.get("justification", ""),
                "cesar_correctness": "",
                "cesar_groundedness": "",
                "cesar_notes": "",
            }
        )
    with path.open("w", encoding="utf-8", newline="") as sheet:
        writer = csv.DictWriter(sheet, fieldnames=CALIBRATION_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
