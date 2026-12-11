"""Evaluation runner: ``python -m eval.run`` (docs/spec.md 10.3, T7.2).

Modes:
- live (default): the configured provider, nothing recorded.
- ``--record``: the live provider wrapped in ``RecordingProvider``; every model request of
  case ``X`` is saved in ``eval/cassettes/<prompt_version>/X/``, and every embedding in
  ``eval/cassettes/embeddings/<model>.json``. Bedrock and xAI cost money: confirm first.
- ``--replay``: ``FakeProvider`` over those cassettes and the cached embeddings; no network,
  no cost. A missing cassette is reported as a case error.

``--provider oracle`` replaces the model with the scripted rehearsal of ``eval.oracle``.

Examples:
    uv run python -m eval.run --tags smoke --replay
    uv run --env-file .env python -m eval.run --record --tags smoke
"""

import argparse
import dataclasses
import io
import json
import logging
import sys
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from agent.core.prompts import PromptManager
from agent.observability.cost import PricingTable
from agent.providers.base import LLMProvider
from agent.providers.embeddings import EmbeddingProvider, FakeEmbeddingProvider
from agent.providers.factory import (
    embedding_model_id,
    get_embedding_provider,
    get_llm_provider,
)
from agent.providers.fake import FakeProvider
from agent.providers.recording import RecordingProvider
from agent.settings import DEFAULT_CASSETTE_DIR, REPO_ROOT, Settings
from eval.dataset.schema import DEFAULT_DATASET, EvalCase, load_cases
from eval.embeddings import CachedEmbeddings, cache_path
from eval.harness import AgentConfig, Indexes, run_case
from eval.judge import Judge, write_calibration_sheet
from eval.metrics import score_case, summarize
from eval.oracle import OracleProvider
from eval.report import write_report

Mode = Literal["live", "record", "replay"]
RESULTS_DIR = REPO_ROOT / "eval" / "results"
PROVIDERS = ("bedrock", "openai", "azure_openai", "xai", "fake", "oracle")
EMBEDDINGS = ("bedrock", "openai", "xai", "fake")
"""``fake`` is the same as ``--replay``."""

LLMFactory = Callable[[EvalCase], LLMProvider]


@dataclasses.dataclass
class RunConfig:
    dataset: Path = DEFAULT_DATASET
    tags: list[str] = dataclasses.field(default_factory=list)
    ids: list[str] = dataclasses.field(default_factory=list)
    mode: Mode = "live"
    provider: str | None = None
    """None: LLM_PROVIDER from the environment."""
    prompt_version: str | None = None
    """None: PROMPT_VERSION, or prompts/active.yaml."""
    cassette_dir: Path = DEFAULT_CASSETTE_DIR
    embedding_provider: str | None = None
    """None: EMBEDDING_PROVIDER from the environment."""
    out: Path | None = None
    concurrency: int = 4
    seed: int = 42
    """Seed of the calibration sample."""
    judge: bool = True
    judge_provider: str | None = None
    """None: the agent's provider (no judge when it is the oracle)."""


@dataclasses.dataclass
class RunResult:
    out_dir: Path
    prompt_version: str
    results: list[dict[str, Any]]
    summary: dict[str, Any]
    duration_s: float


def select_cases(config: RunConfig) -> list[EvalCase]:
    cases = load_cases(config.dataset)
    if config.tags:
        cases = [case for case in cases if set(config.tags) & set(case.tags)]
    if config.ids:
        unknown = set(config.ids) - {case.id for case in cases}
        if unknown:
            raise ValueError(f"unknown case ids: {sorted(unknown)}")
        cases = [case for case in cases if case.id in config.ids]
    return cases


RETRIEVAL_FILE = "retrieval.json"


def _retrieval_path(config: RunConfig, prompt_version: str) -> Path:
    return config.cassette_dir / prompt_version / RETRIEVAL_FILE


def _retrieval(config: RunConfig, settings: Settings) -> dict[str, Any]:
    """What decides the retrieved excerpts, and so the request hashes of the cassettes."""
    choice = config.embedding_provider or settings.embedding_provider
    chosen = dataclasses.replace(settings, embedding_provider=choice)  # type: ignore[arg-type]
    return {
        "embedding_provider": choice,
        "embedding_model": embedding_model_id(chosen),
        "rag_top_k": settings.rag_top_k,
        "rag_min_score": settings.rag_min_score,
        "rag_query_translation": settings.rag_query_translation,
    }


def _replay_settings(
    config: RunConfig, settings: Settings, prompt_version: str
) -> tuple[Settings, str | None]:
    """In replay, the retrieval settings saved by the recording win over the environment.

    Returns the settings and the embedding model of the recording; an explicit
    ``--embeddings`` keeps its own model. Without a recording file, nothing changes.
    """
    path = _retrieval_path(config, prompt_version)
    if config.mode != "replay" or not path.is_file():
        return settings, None
    recorded = json.loads(path.read_text(encoding="utf-8"))
    settings = dataclasses.replace(
        settings,
        rag_top_k=int(recorded["rag_top_k"]),
        rag_min_score=float(recorded["rag_min_score"]),
        # Recordings made before D-024 have no key: they were made without translation.
        rag_query_translation=bool(recorded.get("rag_query_translation", False)),
    )
    model = None if config.embedding_provider else str(recorded["embedding_model"])
    return settings, model


def _embedder(
    config: RunConfig, settings: Settings, recorded_model: str | None = None
) -> tuple[EmbeddingProvider, CachedEmbeddings | None]:
    """The embedder of the run and the cache to save afterwards (None in live mode)."""
    choice = config.embedding_provider or settings.embedding_provider
    chosen = dataclasses.replace(settings, embedding_provider=choice)  # type: ignore[arg-type]
    path = cache_path(config.cassette_dir, recorded_model or embedding_model_id(chosen))
    if config.mode == "replay":
        return CachedEmbeddings(path), None

    def inner() -> EmbeddingProvider:
        if choice == "fake":
            return FakeEmbeddingProvider()
        return get_embedding_provider(chosen)

    if config.mode == "record":
        cache = CachedEmbeddings(path, inner=inner())
        return cache, cache
    return inner(), None


def _model_factory(
    config: RunConfig, settings: Settings, provider: str, cassettes: Callable[[EvalCase], Path]
) -> LLMFactory:
    """Replay from ``cassettes(case)``, or the live provider, recording there in record mode."""
    if config.mode == "replay" or provider == "fake":
        return lambda case: FakeProvider(cassettes(case))
    if provider == "oracle":
        live: LLMFactory = OracleProvider
    else:
        shared = get_llm_provider(
            dataclasses.replace(settings, llm_provider=provider, llm_record=False)  # type: ignore[arg-type]
        )

        def live(case: EvalCase) -> LLMProvider:
            return shared

    if config.mode == "record":
        return lambda case: RecordingProvider(live(case), cassettes(case))
    return live


def _llm_factory(config: RunConfig, settings: Settings, prompt_version: str) -> LLMFactory:
    return _model_factory(
        config,
        settings,
        config.provider or settings.llm_provider,
        lambda case: config.cassette_dir / prompt_version / case.id,
    )


def _judge_factory(config: RunConfig, settings: Settings, prompt_version: str) -> LLMFactory | None:
    """The judge model per case, with its cassettes in ``<case>/judge/`` (None: no judge)."""
    provider = config.judge_provider or config.provider or settings.llm_provider
    if not config.judge or provider in ("oracle", "none"):
        return None

    return _model_factory(
        config,
        settings,
        provider,
        lambda case: config.cassette_dir / prompt_version / case.id / "judge",
    )


def _default_out(prompt_version: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return RESULTS_DIR / f"{stamp}_{prompt_version}"


def run_eval(
    config: RunConfig,
    *,
    settings: Settings | None = None,
    llm_factory: LLMFactory | None = None,
    judge_factory: LLMFactory | None = None,
) -> RunResult:
    """Run the selected cases and write ``results.jsonl`` and ``traces/`` to the out folder."""
    settings = settings or Settings.from_env()
    prompt_version = (
        config.prompt_version
        or PromptManager(settings.prompts_dir, settings.prompt_version).active_version()
    )
    settings, recorded_model = _replay_settings(config, settings, prompt_version)
    cases = select_cases(config)
    out = config.out or _default_out(prompt_version)
    factory = llm_factory or _llm_factory(config, settings, prompt_version)
    judge_llm = judge_factory or _judge_factory(config, settings, prompt_version)
    embedder, cache = _embedder(config, settings, recorded_model)
    agent_config = AgentConfig.from_settings(settings, prompt_version)
    pricing = PricingTable.load(settings.pricing_path)
    started_at = datetime.now(UTC).replace(microsecond=0).isoformat()
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="eval_index_", ignore_cleanup_errors=True) as tmp:
        indexes = Indexes(embedder, Path(tmp))

        def play(case: EvalCase) -> dict[str, Any]:
            result = run_case(
                case, llm=factory(case), indexes=indexes, config=agent_config, pricing=pricing
            )
            result["prompt_version"] = prompt_version
            result["mode"] = config.mode
            if judge_llm is not None:
                judge = Judge(judge_llm(case), prompts_dir=settings.prompts_dir, pricing=pricing)
                result["judge"] = judge.evaluate(case, result)
            return score_case(case, result)

        with ThreadPoolExecutor(max_workers=max(1, config.concurrency)) as pool:
            results = list(pool.map(play, cases))
    if cache is not None:
        cache.save()
    if config.mode == "record":
        retrieval = _retrieval_path(config, prompt_version)
        retrieval.parent.mkdir(parents=True, exist_ok=True)
        retrieval.write_text(json.dumps(_retrieval(config, settings), indent=2) + "\n", "utf-8")
    duration = time.perf_counter() - started
    summary = summarize(results)
    verdicts = [v for r in results for v in (r.get("judge") or {}).values()]
    judge_costs = [float(v.get("cost_usd") or 0.0) for v in verdicts]
    summary["run"] = {
        "prompt_version": prompt_version,
        "mode": config.mode,
        "provider": "fake" if config.mode == "replay" else (config.provider or "env"),
        "model_ids": sorted({str(r["model_id"]) for r in results}),
        "dataset": str(config.dataset.name),
        "tags": config.tags,
        "cases": len(results),
        "started_at": started_at,
        "duration_s": round(duration, 1),
        "judge": {
            "enabled": judge_llm is not None,
            "verdicts": len(verdicts),
            "invalid": sum(not v.get("valid") for v in verdicts),
            "cost_usd": round(sum(judge_costs), 6) if verdicts else None,
        },
    }
    _write(out, results, summary)
    if judge_llm is not None:
        write_calibration_sheet(
            results,
            {case.id: case for case in cases},
            out / "calibration_sheet.csv",
            seed=config.seed,
        )
    return RunResult(out, prompt_version, results, summary, duration)


def _write(out: Path, results: list[dict[str, Any]], summary: dict[str, Any]) -> None:
    traces_dir = out / "traces"
    traces_dir.mkdir(parents=True, exist_ok=True)
    lines = []
    for result in results:
        traces = result.pop("traces")
        (traces_dir / f"{result['case_id']}.json").write_text(
            json.dumps(traces, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        lines.append(json.dumps(result, ensure_ascii=False))
    (out / "results.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_report(out, summary, results)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the evaluation (docs/spec.md 10.3).")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--tags", action="append", default=[], help="e.g. smoke (repeatable)")
    parser.add_argument("--ids", action="append", default=[], help="case id (repeatable)")
    parser.add_argument("--provider", choices=PROVIDERS, help="default: LLM_PROVIDER")
    parser.add_argument("--prompt-version", help="default: PROMPT_VERSION or active.yaml")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--record", action="store_true", help="record cassettes (costs money)")
    modes.add_argument("--replay", action="store_true", help="replay cassettes (no cost)")
    parser.add_argument("--embeddings", choices=EMBEDDINGS, help="EMBEDDING_PROVIDER")
    parser.add_argument("--cassettes", type=Path, default=DEFAULT_CASSETTE_DIR)
    parser.add_argument(
        "--judge-provider", choices=(*PROVIDERS, "none"), help="default: the agent's provider"
    )
    parser.add_argument("--no-judge", action="store_true", help="deterministic checks only")
    parser.add_argument("--out", type=Path, help="default: eval/results/<timestamp>_<version>")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    # Gate of eval-smoke in CI (docs/spec.md 10.4): exit 1 when a metric falls below its minimum.
    parser.add_argument("--min-correctness", type=_fraction, metavar="0..1")
    parser.add_argument("--min-tool-accuracy", type=_fraction, metavar="0..1")
    return parser


def _fraction(raw: str) -> float:
    value = float(raw)
    if not 0.0 <= value <= 1.0:
        raise argparse.ArgumentTypeError(f"must be between 0 and 1: {raw}")
    return value


def gate_failures(summary: dict[str, Any], minimums: dict[str, float | None]) -> list[str]:
    """Metrics of ``summary["overall"]`` below their minimum; a metric with no cases passes."""
    failures = []
    for metric, minimum in minimums.items():
        value = summary["overall"][metric]["value"]
        if minimum is not None and value is not None and value < minimum:
            failures.append(f"{metric.replace('_', ' ')} {value:.2f} is below {minimum:.2f}")
    return failures


def config_from_args(args: argparse.Namespace) -> RunConfig:
    mode: Mode = "record" if args.record else "replay" if args.replay else "live"
    return RunConfig(
        dataset=args.dataset,
        tags=[tag for value in args.tags for tag in value.split(",") if tag],
        ids=list(args.ids),
        mode=mode,
        provider=args.provider,
        prompt_version=args.prompt_version,
        cassette_dir=args.cassettes,
        embedding_provider=args.embeddings,
        out=args.out,
        concurrency=args.concurrency,
        seed=args.seed,
        judge=not args.no_judge,
        judge_provider=args.judge_provider,
    )


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    args = build_parser().parse_args(argv)
    logging.getLogger("agent").setLevel(logging.ERROR)  # guardrail warnings are in the traces
    run = run_eval(config_from_args(args))
    errors = [r for r in run.results if r["error"]]
    print(
        f"{len(run.results)} cases ({run.prompt_version}, {args.provider or 'env'}) in "
        f"{run.duration_s:.1f} s -> {run.out_dir}"
    )
    for result in errors:
        print(f"  error {result['case_id']}: {result['error']}", file=sys.stderr)
    failures = gate_failures(
        run.summary,
        {"correctness": args.min_correctness, "tool_accuracy": args.min_tool_accuracy},
    )
    for failure in failures:
        print(f"  gate: {failure}", file=sys.stderr)
    return 1 if errors or failures else 0


if __name__ == "__main__":
    sys.exit(main())
