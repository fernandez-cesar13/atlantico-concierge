"""Cost and latency report from an evaluation run (docs/spec.md 18, T9.2).

    uv run python -m eval.cost   # make cost-report

Reads ``summary.json`` and ``results.jsonl`` of the newest full run (or ``--run``) and of the
published 10-case samples, and writes ``docs/cost_and_latency.md`` and the README block between
the COST markers. Every number in both comes from those files: nothing is typed by hand.
"""

import argparse
import json
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.settings import REPO_ROOT
from eval.report import README, RESULTS_DIR, find_latest_run

COST_DOC = REPO_ROOT / "docs" / "cost_and_latency.md"
START, END = "<!-- COST:START -->", "<!-- COST:END -->"
MONTHLY_CONVERSATIONS = 1000
# The 10-case live samples published with the full run (README, prompts/CHANGELOG.md v2).
DEFAULT_SAMPLES = ("20261211_random10_translation", "20261211_random10_v2")


@dataclass(frozen=True)
class CostFigures:
    name: str
    date: str
    prompt_version: str
    models: list[str]
    mode: str
    cases: int
    costed: int
    """Conversations with a recorded cost (a provider error leaves the case without one)."""
    turns: int
    failed_turns: int
    tokens_in_mean: int
    tokens_out_mean: int
    cost_mean_usd: float
    cost_p95_usd: float
    agent_cost_usd: float
    judge_cost_usd: float | None
    judge_verdicts: int
    latency_p50_ms: float
    latency_p95_ms: float

    @property
    def run_cost_usd(self) -> float:
        return self.agent_cost_usd + (self.judge_cost_usd or 0.0)

    @property
    def monthly_estimate_usd(self) -> float:
        return self.cost_mean_usd * MONTHLY_CONVERSATIONS


def cost_figures(run: Path) -> CostFigures:
    """The cost and latency figures of one run directory of eval/results."""
    summary: dict[str, Any] = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    lines = (run / "results.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines if line]
    turns = [turn for record in records for turn in record.get("turns") or []]
    answered = [turn for turn in turns if not turn.get("error")]
    info, overall = summary["run"], summary["overall"]
    judge = info.get("judge") or {}
    return CostFigures(
        name=run.name,
        date=str(info["started_at"])[:10],
        prompt_version=str(info["prompt_version"]),
        models=list(info["model_ids"]),
        mode=str(info["mode"]),
        cases=int(info["cases"]),
        costed=sum(record.get("cost_usd") is not None for record in records),
        turns=len(turns),
        failed_turns=len(turns) - len(answered),
        tokens_in_mean=round(statistics.fmean(int(t.get("tokens_in") or 0) for t in answered)),
        tokens_out_mean=round(statistics.fmean(int(t.get("tokens_out") or 0) for t in answered)),
        cost_mean_usd=float(overall["cost_mean_usd"]),
        cost_p95_usd=float(overall["cost_p95_usd"]),
        agent_cost_usd=float(overall["cost_total_usd"]),
        judge_cost_usd=judge.get("cost_usd"),
        judge_verdicts=int(judge.get("verdicts") or 0),
        latency_p50_ms=float(overall["latency_p50_ms"]),
        latency_p95_ms=float(overall["latency_p95_ms"]),
    )


# --- Formatting ------------------------------------------------------------------------------


def _decimal(text: str, es: bool) -> str:
    """Spanish documents use a decimal comma; the README, a decimal point."""
    return text.replace(".", ",") if es else text


def _usd(value: float | None, digits: int = 4, *, es: bool = True) -> str:
    return "-" if value is None else _decimal(f"{value:.{digits}f} USD", es)


def _seconds(ms: float, *, es: bool = True) -> str:
    return _decimal(f"{ms / 1000:.1f} s", es)


def _models(figures: CostFigures) -> str:
    return ", ".join(f"`{model}`" for model in figures.models)


def _failures(figures: CostFigures) -> str:
    if not figures.failed_turns:
        return "Todos los turnos tienen respuesta del modelo."
    turns = (
        "1 turno con error"
        if figures.failed_turns == 1
        else f"{figures.failed_turns} turnos con error"
    )
    return (
        f"Hubo {turns} del proveedor, sin tokens: las medias de tokens no lo cuentan y el "
        f"coste por conversación es la media de las {figures.costed} de {figures.cases} "
        "conversaciones con coste registrado. La latencia sí cuenta todos los turnos."
    )


def render_cost_doc(main: CostFigures, samples: list[CostFigures]) -> str:
    """docs/cost_and_latency.md (in Spanish, like the rest of docs/)."""
    judge = (
        f"juez LLM con {main.judge_verdicts} veredictos"
        if main.judge_cost_usd is not None
        else "sin juez"
    )
    parts = [
        "# Coste y latencia",
        "Generado con `make cost-report` (`eval/cost.py`) a partir de `summary.json` y "
        "`results.jsonl` de las ejecuciones de `eval/results/`. No se edita a mano: un test "
        "comprueba que coincide con lo que escribe el generador. Método: sección 18 de "
        "`docs/spec.md`.",
        "## Medición",
        f"Ejecución [`{main.name}`](../eval/results/{main.name}/report.md) del {main.date}: "
        f"prompt `{main.prompt_version}`, modelo {_models(main)}, modo {main.mode}, "
        f"{main.cases} conversaciones con {main.turns} turnos, {judge}. "
        f"{_failures(main)}",
        "| Métrica | Valor |\n|---|---|\n"
        f"| Tokens de entrada por turno (media) | {main.tokens_in_mean} |\n"
        f"| Tokens de salida por turno (media) | {main.tokens_out_mean} |\n"
        f"| Coste por conversación (media) | {_usd(main.cost_mean_usd)} |\n"
        f"| Coste por conversación (p95) | {_usd(main.cost_p95_usd)} |\n"
        f"| Latencia del turno (p50) | {_seconds(main.latency_p50_ms)} |\n"
        f"| Latencia del turno (p95) | {_seconds(main.latency_p95_ms)} |\n"
        f"| Coste de la ejecución: agente | {_usd(main.agent_cost_usd)} |\n"
        f"| Coste de la ejecución: juez | {_usd(main.judge_cost_usd)} |\n"
        f"| Coste de la ejecución: total | {_usd(main.run_cost_usd)} |",
        "## Estimación mensual",
        f"{MONTHLY_CONVERSATIONS} conversaciones al mes costarían unos "
        f"**{_usd(main.monthly_estimate_usd, 2)}** en llamadas al modelo. Es una extrapolación "
        f"lineal del coste medio por conversación medido arriba, no una medición: supone "
        f"conversaciones como las del dataset ({main.turns} turnos en {main.cases} "
        "conversaciones), el mismo modelo y los mismos precios. Conversaciones más largas, "
        "otro modelo o la traducción de la consulta (D-024) cambian la cifra.",
        "## Qué se mide",
        "- Tokens: suma de las llamadas al modelo de cada turno (el bucle de herramientas puede "
        "hacer varias), tal como los guarda la traza del turno.\n"
        "- Coste: tokens por los precios de `config/pricing.yaml`, con la fecha de lectura de "
        "cada precio anotada en ese fichero. No incluye las embeddings de la consulta ni del "
        "índice.\n"
        "- Latencia: el turno completo medido por el harness (detección de idioma, "
        "recuperación, modelo, herramientas y guardrails). En modo replay sería la latencia "
        "grabada del modelo.\n"
        "- Juez: el coste de las llamadas del juez LLM (corrección y fundamentación) de toda "
        "la ejecución.\n"
        "- El modelo medido no es Claude Haiku 5.5 en Bedrock, que está bloqueado en la cuenta "
        "(D-020): con Bedrock hay que repetir la medición.",
    ]
    if samples:
        rows = [
            "| Ejecución | Fecha | Prompt | Modelo | Casos | Turnos | Tokens entrada / salida "
            "por turno | Coste medio por conversación | Latencia p50 / p95 | Coste del juez |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        rows += [
            f"| [`{s.name}`](../eval/results/{s.name}/report.md) | {s.date} | "
            f"`{s.prompt_version}` | {_models(s)} | {s.cases} | {s.turns} | "
            f"{s.tokens_in_mean} / {s.tokens_out_mean} | {_usd(s.cost_mean_usd)} | "
            f"{_seconds(s.latency_p50_ms)} / {_seconds(s.latency_p95_ms)} | "
            f"{_usd(s.judge_cost_usd)} |"
            for s in samples
        ]
        parts += [
            "## Muestras de 10 casos",
            "Ejecuciones en vivo sobre los mismos 10 casos elegidos al azar, con las que se "
            "escribió el prompt v2 (`prompts/CHANGELOG.md`). Muestra pequeña: sirve para ver el "
            "orden de magnitud con otro modelo, no para comparar con la ejecución completa.",
            "\n".join(rows),
        ]
    return "\n\n".join(parts) + "\n"


def render_readme_block(main: CostFigures) -> str:
    """The short table of README.md (in English, like the README)."""
    return (
        f"Measured on the published run (prompt `{main.prompt_version}`, {_models(main)}, "
        f"{main.date}, {main.cases} conversations, {main.turns} turns). Method, scope and the "
        "10-case samples: [`docs/cost_and_latency.md`](docs/cost_and_latency.md).\n\n"
        "| Metric | Value |\n|---|---|\n"
        f"| Tokens per turn (mean, input / output) | {main.tokens_in_mean} / "
        f"{main.tokens_out_mean} |\n"
        f"| Cost per conversation (mean / p95) | {_usd(main.cost_mean_usd, es=False)} / "
        f"{_usd(main.cost_p95_usd, es=False)} |\n"
        f"| Turn latency (p50 / p95) | {_seconds(main.latency_p50_ms, es=False)} / "
        f"{_seconds(main.latency_p95_ms, es=False)} |\n"
        f"| One evaluation run (agent + judge) | {_usd(main.run_cost_usd, es=False)} |\n"
        f"| {MONTHLY_CONVERSATIONS} conversations a month (linear extrapolation, not measured) "
        f"| {_usd(main.monthly_estimate_usd, 2, es=False)} |\n"
    )


def _replace_block(readme: str, block: str) -> str:
    start, end = readme.find(START), readme.find(END)
    if start < 0 or end < start:
        raise ValueError(f"README.md needs {START} and {END}")
    return readme[: start + len(START)] + "\n" + block.rstrip("\n") + "\n" + readme[end:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write docs/cost_and_latency.md.")
    parser.add_argument(
        "--run", type=Path, help="default: newest full run, with the published 10-case samples"
    )
    parser.add_argument("--doc", type=Path, default=COST_DOC)
    parser.add_argument("--readme", type=Path, default=README)
    args = parser.parse_args(argv)

    run = args.run or find_latest_run(RESULTS_DIR)
    if run is None:
        print("no full evaluation run found: run make eval first", file=sys.stderr)
        return 1
    main_figures = cost_figures(run)
    # The published samples go with the published run; another --run is reported alone.
    samples = [] if args.run else [cost_figures(RESULTS_DIR / name) for name in DEFAULT_SAMPLES]
    args.doc.write_text(render_cost_doc(main_figures, samples), encoding="utf-8", newline="\n")
    readme = args.readme.read_text(encoding="utf-8")
    args.readme.write_text(
        _replace_block(readme, render_readme_block(main_figures)), encoding="utf-8"
    )
    print(f"wrote {args.doc} and the cost block of {args.readme}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
