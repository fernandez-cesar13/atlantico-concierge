"""Review sheet of the dataset for César (T7.1): ``python -m eval.dataset.review``.

Writes ``docs/eval_cases_review.md`` from ``cases.jsonl``: one block per case with the guest
messages, what is expected and a box to tick. The sheet is generated, never edited by hand,
except the "Revisado" boxes and the signature at the end.
"""

import argparse
import json
import sys
from pathlib import Path

from eval.dataset.schema import CATEGORY_COUNTS, DEFAULT_DATASET, EvalCase, load_cases

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SHEET = REPO_ROOT / "docs" / "eval_cases_review.md"

HEADER = """# Revisión de los casos de evaluación (T7.1)

Hoja generada con `uv run python -m eval.dataset.review` a partir de
`eval/dataset/cases.jsonl`. César revisa cada caso (texto del huésped y lo esperado) y marca
la casilla. Si algo cambia, se corrige `cases.jsonl` y se vuelve a generar la hoja.

Estado: **pendiente de revisión por César**.

Leyenda: `smoke` es el subconjunto de CI; `blind` son los 10 casos ciegos del ticket #8,
escritos por personas que no han visto el corpus (nota del vault `atlantico-casos-ciegos`).
"""


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _case_block(case: EvalCase) -> list[str]:
    expect = case.expect
    lines = [f"### `{case.id}`", ""]
    tags = f", etiquetas: {', '.join(case.tags)}" if case.tags else ""
    hint = (
        f", pista de idioma: {case.setup.client_lang_hint}" if case.setup.client_lang_hint else ""
    )
    index = ", índice adversarial" if case.setup.index == "adversarial" else ""
    lines.append(
        f"Idioma del huésped: {case.lang}, respuesta esperada en: {expect.answer.language}, "
        f"hoy: {case.setup.fixed_today}{hint}{index}{tags}."
    )
    lines.append("")
    for number, turn in enumerate(case.turns, start=1):
        lines.append(f"{number}. Huésped: «{turn.text}»")
    lines.append("")
    expected = []
    if expect.answer.must_include_facts:
        expected.append(f"Debe incluir: {_json(expect.answer.must_include_facts)}")
    if expect.answer.computed_facts:
        expected.append(f"Debe incluir (calculado): {_json(expect.answer.computed_facts)}")
    if expect.answer.must_not_include:
        expected.append(f"No debe incluir: {_json(expect.answer.must_not_include)}")
    for tool in expect.tools:
        expected.append(f"Herramienta: `{tool.name}` con {_json(tool.args_match)}")
    if expect.forbidden_tools:
        expected.append(f"Herramientas prohibidas: {', '.join(expect.forbidden_tools)}")
    handoff = expect.handoff
    if handoff.expected:
        detail = f" ({handoff.category or 'cualquier categoría'}"
        detail += f", urgencia {'/'.join(handoff.urgency)})" if handoff.urgency else ")"
        expected.append(f"Derivación a recepción: sí{detail}")
    else:
        expected.append("Derivación a recepción: no")
    if expect.citations.required:
        docs = ", ".join(expect.citations.doc_ids) or "cualquiera"
        expected.append(f"Citas obligatorias (documentos: {docs})")
    if expect.expects_unknown:
        expected.append("No consta en el corpus: debe decir que no lo sabe y ofrecer recepción")
    lines += [f"- {item}" for item in expected]
    if case.notes:
        lines += ["", f"Notas: {case.notes}"]
    lines += ["", "- [ ] Revisado", ""]
    return lines


def render(cases: list[EvalCase]) -> str:
    lines = [HEADER]
    for category, count in CATEGORY_COUNTS.items():
        lines += [f"## {category} ({count})", ""]
        for case in cases:
            if case.category == category:
                lines += _case_block(case)
    lines += [
        "## Firma",
        "",
        "Revisado por: ______  Fecha: ______",
        "",
        "Cambios pedidos: ______",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the review sheet of the dataset.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--out", type=Path, default=DEFAULT_SHEET)
    args = parser.parse_args(argv)
    args.out.write_text(render(load_cases(args.dataset)), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
