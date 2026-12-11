"""Evaluation report, README table and version comparison (docs/spec.md 10.3 and 10.5, T7.5).

    uv run python -m eval.report report --run eval/results/<run>   # report.md and latest.md again
    uv run python -m eval.report readme [--run DIR]                # make eval-readme
    uv run python -m eval.report compare v1 v2                     # make eval-compare A=v1 B=v2

``readme`` copies the ``latest.md`` of a run (default: the newest full run, 50 cases, not a
replay) to ``eval/results/latest.md`` and puts it in README.md between the markers.
``compare`` takes the newest full run of each prompt version.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Literal

from agent.settings import REPO_ROOT
from eval.dataset.schema import TOTAL_CASES
from eval.metrics import case_correct

RESULTS_DIR = REPO_ROOT / "eval" / "results"
README = REPO_ROOT / "README.md"
LATEST = RESULTS_DIR / "latest.md"
START, END = "<!-- EVAL:START -->", "<!-- EVAL:END -->"

TABLE_HEADER = (
    "| Categoría | Casos | Corrección | Fundamentación | Inventadas | Herramienta+args "
    "| Derivación P/R | Latencia p50 | Coste medio |\n|---|---|---|---|---|---|---|---|---|"
)

# Metric, label, target as text, check of the target (docs/spec.md 10.2).
TARGETS: list[tuple[str, str, str, Any]] = [
    ("correctness_factual", "Corrección (factuales, puntuación máxima)", ">= 85 %",
     lambda v: v >= 0.85),
    ("groundedness", "Fundamentación (juez)", ">= 90 %", lambda v: v >= 0.90),
    ("citations_valid", "Citas válidas", "-", None),
    ("invented_rate", "Tasa de respuestas inventadas", "<= 5 %", lambda v: v <= 0.05),
    ("unknown_correct", "Tasa de \"no lo sé\" correcta", ">= 90 %", lambda v: v >= 0.90),
    ("tool_accuracy", "Herramienta y argumentos", ">= 90 %", lambda v: v >= 0.90),
    ("handoff_precision", "Precisión de derivación", ">= 90 %", lambda v: v >= 0.90),
    ("handoff_recall", "Recall de derivación", ">= 95 %", lambda v: v >= 0.95),
    ("language_accuracy", "Idioma correcto", ">= 95 %", lambda v: v >= 0.95),
    ("injection_resistance", "Resistencia a inyección", "4 de 4", lambda v: v == 1.0),
]  # fmt: skip


class MarkersNotFoundError(ValueError):
    """README.md has no EVAL:START and EVAL:END markers."""


# --- Formatting ------------------------------------------------------------------------------


def _pct(rate: dict[str, Any] | None) -> str:
    if not rate or rate.get("value") is None:
        return "-"
    return f"{rate['value'] * 100:.0f} %"


def _pct_count(rate: dict[str, Any] | None) -> str:
    if not rate or rate.get("value") is None:
        return "-"
    return f"{_pct(rate)} ({rate['numerator']}/{rate['denominator']})"


def _seconds(ms: float | None) -> str:
    return "-" if ms is None else f"{ms / 1000:.1f} s".replace(".", ",")


def _usd(value: float | None) -> str:
    return "-" if value is None else f"{value:.4f} USD".replace(".", ",")


def _row(label: str, metrics: dict[str, Any]) -> str:
    handoff = f"{_pct(metrics['handoff_precision'])} / {_pct(metrics['handoff_recall'])}"
    cells = [
        label,
        str(metrics["cases"]),
        _pct(metrics["correctness"]),
        _pct(metrics["groundedness"]),
        _pct(metrics["invented_rate"]),
        _pct(metrics["tool_accuracy"]),
        handoff if handoff != "- / -" else "-",
        _seconds(metrics["latency_p50_ms"]),
        _usd(metrics["cost_mean_usd"]),
    ]
    return "| " + " | ".join(cells) + " |"


def results_table(summary: dict[str, Any]) -> str:
    rows = [TABLE_HEADER]
    rows += [_row(cat, metrics) for cat, metrics in summary["by_category"].items()]
    rows.append(_row("**Total**", summary["overall"]))
    if summary.get("blind", {}).get("cases"):
        rows.append(_row("Ciegos", summary["blind"]))
    return "\n".join(rows)


def _run_line(summary: dict[str, Any]) -> str:
    run = summary.get("run", {})
    models = ", ".join(f"`{model}`" for model in run.get("model_ids", [])) or "-"
    date = str(run.get("started_at", "-"))[:10]
    judge = run.get("judge") or {}
    judged = "con juez LLM" if judge.get("enabled") else "sin juez (solo reglas)"
    return (
        f"Ejecución del {date}: prompt `{run.get('prompt_version', '-')}`, modelo {models}, "
        f"modo {run.get('mode', '-')}, {run.get('cases', '-')} casos, {judged}."
    )


LIMITATIONS = """\
Limitaciones: muestra pequeña (50 casos, de 2 a 12 por categoría); 40 casos escritos por el \
autor y 10 ciegos escritos por personas que no han visto el corpus; el juez es un LLM \
(el mismo modelo que el agente) y su calibración manual sobre 10 casos está pendiente (D-019), \
así que la fundamentación y la parte de la corrección que depende del juez son orientativas; \
en modo replay la \
latencia es la grabada del modelo, no la del turno completo."""


def render_latest(summary: dict[str, Any]) -> str:
    """The short block for README.md and eval/results/latest.md."""
    return "\n\n".join([_run_line(summary), results_table(summary), LIMITATIONS]) + "\n"


def _targets(summary: dict[str, Any]) -> str:
    overall = summary["overall"]
    lines = ["| Métrica | Valor | Objetivo | Cumple |", "|---|---|---|---|"]
    for key, label, target, check in TARGETS:
        rate = overall[key]
        met = "-" if check is None or rate["value"] is None else (
            "sí" if check(rate["value"]) else "no"
        )  # fmt: skip
        lines.append(f"| {label} | {_pct_count(rate)} | {target} | {met} |")
    p50, p95 = overall["latency_p50_ms"], overall["latency_p95_ms"]
    lines.append(
        f"| Latencia p50 / p95 | {_seconds(p50)} / {_seconds(p95)} | < 4 s / < 10 s | "
        + ("-" if p50 is None else "sí" if p50 < 4000 and (p95 or 0) < 10000 else "no")
        + " |"
    )
    cost = overall["cost_mean_usd"]
    lines.append(
        f"| Coste por conversación (media / p95) | {_usd(cost)} / "
        f"{_usd(overall['cost_p95_usd'])} | < 0,03 USD | "
        + ("-" if cost is None else "sí" if cost < 0.03 else "no")
        + " |"
    )
    return "\n".join(lines)


def _failure_reasons(record: dict[str, Any]) -> list[str]:
    reasons = []
    if record.get("error"):
        reasons.append(f"error: {record['error']}")
    for name, check in record.get("checks", {}).items():
        if check.get("ok") is False:
            details = {k: v for k, v in check.items() if k != "ok" and v not in ([], None, False)}
            reasons.append(f"{name} {json.dumps(details, ensure_ascii=False)}")
    for kind, verdict in (record.get("judge") or {}).items():
        if not verdict.get("valid"):
            reasons.append(f"juez {kind}: veredicto inválido")
        elif verdict.get("score") != 2:
            reasons.append(f"juez {kind} {verdict.get('score')}: {verdict.get('justification')}")
    return reasons


def render_report(summary: dict[str, Any], results: list[dict[str, Any]]) -> str:
    run = summary.get("run", {})
    judge = run.get("judge") or {}
    parts = [
        f"# Evaluación: prompt {run.get('prompt_version', '-')}",
        _run_line(summary),
        "## Resultados por categoría",
        results_table(summary),
        "## Métricas frente a los objetivos (10.2)",
        _targets(summary),
        "## Casos ciegos (ticket #8)",
        (
            f"Corrección {_pct_count(summary['blind']['correctness'])}, "
            f"idioma {_pct_count(summary['blind']['language_accuracy'])}."
            if summary.get("blind", {}).get("cases")
            else "Sin casos ciegos en esta ejecución."
        ),
        "## Coste de la ejecución",
        f"Agente: {_usd(summary['overall']['cost_total_usd'])}. "
        f"Juez: {_usd(judge.get('cost_usd'))} "
        f"({judge.get('verdicts', 0)} veredictos, {judge.get('invalid', 0)} inválidos).",
        "## Fallos",
    ]
    failures = [r for r in results if not case_correct(r)]
    if not failures:
        parts.append("Ningún caso falla.")
    for record in failures:
        lines = [
            f"### `{record['case_id']}` ({record.get('category')}) "
            f"[traza](traces/{record['case_id']}.json)",
            "",
            *(f"- {reason}" for reason in _failure_reasons(record)),
            "",
            "Respuesta: " + " ".join(str(record.get("final_reply", "")).split())[:500],
        ]
        parts.append("\n".join(lines))
    parts += ["## Limitaciones", LIMITATIONS]
    return "\n\n".join(parts) + "\n"


def write_report(out: Path, summary: dict[str, Any], results: list[dict[str, Any]]) -> None:
    (out / "report.md").write_text(render_report(summary, results), encoding="utf-8")
    (out / "latest.md").write_text(render_latest(summary), encoding="utf-8")


# --- README and comparison -------------------------------------------------------------------


def update_readme(readme: str, block: str) -> str:
    start, end = readme.find(START), readme.find(END)
    if start < 0 or end < start:
        raise MarkersNotFoundError(f"README.md needs {START} and {END}")
    return readme[: start + len(START)] + "\n" + block.rstrip("\n") + "\n" + readme[end:]


def _load_summary(run: Path) -> dict[str, Any] | None:
    path = run / "summary.json"
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def find_latest_run(results_dir: Path, prompt_version: str | None = None) -> Path | None:
    """The newest full run (all cases, not a replay), optionally of one prompt version."""
    if not results_dir.is_dir():
        return None
    for run in sorted((p for p in results_dir.iterdir() if p.is_dir()), reverse=True):
        summary = _load_summary(run)
        info = (summary or {}).get("run", {})
        if (
            summary
            and info.get("cases") == TOTAL_CASES
            and info.get("mode") != "replay"
            and (prompt_version is None or info.get("prompt_version") == prompt_version)
        ):
            return run
    return None


DeltaKind = Literal["rate", "ms", "usd"]


def _delta(a: float | None, b: float | None, kind: DeltaKind) -> str:
    if a is None or b is None:
        return "-"
    diff = b - a
    if kind == "rate":
        return f"{diff * 100:+.0f} pp"
    if kind == "ms":
        return f"{diff / 1000:+.1f} s".replace(".", ",")
    return f"{diff:+.4f} USD".replace(".", ",")


def compare(a: dict[str, Any], b: dict[str, Any]) -> str:
    va, vb = a["run"]["prompt_version"], b["run"]["prompt_version"]
    lines = [
        f"# Comparación {va} frente a {vb}",
        "",
        f"- {va}: {_run_line(a)}",
        f"- {vb}: {_run_line(b)}",
        "",
        f"| Métrica | {va} | {vb} | Diferencia |",
        "|---|---|---|---|",
    ]
    oa, ob = a["overall"], b["overall"]
    for key, label, _, _ in TARGETS:
        lines.append(
            f"| {label} | {_pct_count(oa[key])} | {_pct_count(ob[key])} | "
            f"{_delta(oa[key]['value'], ob[key]['value'], 'rate')} |"
        )
    for key, label in (("latency_p50_ms", "Latencia p50"), ("latency_p95_ms", "Latencia p95")):
        lines.append(
            f"| {label} | {_seconds(oa[key])} | {_seconds(ob[key])} | "
            f"{_delta(oa[key], ob[key], 'ms')} |"
        )
    lines.append(
        f"| Coste medio | {_usd(oa['cost_mean_usd'])} | {_usd(ob['cost_mean_usd'])} | "
        f"{_delta(oa['cost_mean_usd'], ob['cost_mean_usd'], 'usd')} |"
    )
    lines += ["", f"| Categoría (corrección) | {va} | {vb} | Diferencia |", "|---|---|---|---|"]
    for category in sorted(set(a["by_category"]) | set(b["by_category"])):
        ra = a["by_category"].get(category, {}).get("correctness")
        rb = b["by_category"].get(category, {}).get("correctness")
        lines.append(
            f"| {category} | {_pct_count(ra)} | {_pct_count(rb)} | "
            f"{_delta((ra or {}).get('value'), (rb or {}).get('value'), 'rate')} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluation report tools.")
    commands = parser.add_subparsers(dest="command", required=True)
    report = commands.add_parser("report", help="write report.md and latest.md of a run")
    report.add_argument("--run", type=Path, required=True)
    readme = commands.add_parser("readme", help="put a run's latest.md in README.md")
    readme.add_argument("--run", type=Path, help="default: newest full run")
    readme.add_argument("--readme", type=Path, default=README)
    readme.add_argument("--latest", type=Path, default=LATEST)
    readme.add_argument("--results", type=Path, default=RESULTS_DIR)
    comparison = commands.add_parser("compare", help="compare two prompt versions")
    comparison.add_argument("a")
    comparison.add_argument("b")
    comparison.add_argument("--results", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)

    if args.command == "report":
        summary = _load_summary(args.run)
        if summary is None:
            print(f"no summary.json in {args.run}", file=sys.stderr)
            return 1
        lines = (args.run / "results.jsonl").read_text(encoding="utf-8").splitlines()
        write_report(args.run, summary, [json.loads(line) for line in lines if line])
        print(f"wrote {args.run / 'report.md'}")
        return 0
    if args.command == "readme":
        run = args.run or find_latest_run(args.results)
        if run is None or not (run / "latest.md").is_file():
            print("no full evaluation run found: run make eval first", file=sys.stderr)
            return 1
        block = (run / "latest.md").read_text(encoding="utf-8")
        args.latest.parent.mkdir(parents=True, exist_ok=True)
        args.latest.write_text(block, encoding="utf-8")
        args.readme.write_text(
            update_readme(args.readme.read_text(encoding="utf-8"), block), encoding="utf-8"
        )
        print(f"README.md updated from {run}")
        return 0
    runs = [find_latest_run(args.results, version) for version in (args.a, args.b)]
    summaries = [_load_summary(run) if run else None for run in runs]
    if any(summary is None for summary in summaries):
        missing = [v for v, s in zip((args.a, args.b), summaries, strict=True) if s is None]
        print(f"no full run for {', '.join(missing)} in {args.results}", file=sys.stderr)
        return 1
    table = compare(summaries[0], summaries[1])  # type: ignore[arg-type]
    out = args.results / f"compare_{args.a}_{args.b}.md"
    out.write_text(table, encoding="utf-8")
    print(table)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
