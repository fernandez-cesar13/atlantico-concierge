"""T7.2: the evaluation runner (docs/spec.md 10.3).

Every test runs without AWS: the model is the scripted oracle (``eval.oracle``), recorded to
cassettes in a temporary folder and replayed with ``FakeProvider``; embeddings come from the
deterministic fake embedder through the same cache that stores Titan vectors.
"""

import json
import re
import shutil
import threading
import time
from pathlib import Path

import pytest

from agent.providers.base import LLMRequest, LLMResponse
from agent.providers.fake import scripted_text
from agent.settings import Settings
from eval.dataset.schema import DEFAULT_DATASET, EvalCase, load_cases
from eval.run import RunConfig, _replay_settings, main, run_eval


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Cassettes of the 10 smoke cases, recorded once with the oracle."""
    cassettes = tmp_path_factory.mktemp("cassettes")
    run_eval(
        RunConfig(
            tags=["smoke"],
            mode="record",
            provider="oracle",
            embedding_provider="fake",
            cassette_dir=cassettes,
            out=tmp_path_factory.mktemp("record_out"),
        )
    )
    return cassettes


def _replay(cassettes: Path, out: Path, **options: object) -> list[dict[str, object]]:
    config = RunConfig(
        tags=["smoke"],
        mode="replay",
        embedding_provider="fake",
        cassette_dir=cassettes,
        out=out,
        **options,  # type: ignore[arg-type]
    )
    return run_eval(config).results


def test_the_10_smoke_cases_replay_in_under_30_seconds(recorded: Path, tmp_path: Path) -> None:
    started = time.perf_counter()
    results = _replay(recorded, tmp_path)
    elapsed = time.perf_counter() - started
    assert len(results) == 10
    assert all(result["error"] is None for result in results), [r["error"] for r in results]
    assert elapsed < 30


def test_replay_reproduces_the_recorded_run(recorded: Path, tmp_path: Path) -> None:
    first = {r["case_id"]: r for r in _replay(recorded, tmp_path / "a")}
    second = {r["case_id"]: r for r in _replay(recorded, tmp_path / "b")}
    for case_id, result in first.items():
        assert result["final_reply"] == second[case_id]["final_reply"]
        assert _without_timing(result["tool_calls"]) == _without_timing(
            second[case_id]["tool_calls"]
        )


def _without_timing(calls: object) -> list[dict[str, object]]:
    """Tool calls without ``latency_ms``, the only part that depends on the clock."""
    return [
        {key: value for key, value in call.items() if key != "latency_ms"}
        for call in calls  # type: ignore[attr-defined]
    ]


def test_recording_writes_versionable_cassettes(recorded: Path) -> None:
    """One folder per prompt version and case, plain JSON, and the embedding cache."""
    case_dirs = [path for path in (recorded / "v1").iterdir() if path.is_dir()]
    assert {path.name for path in case_dirs} == {
        case.id for case in load_cases(DEFAULT_DATASET) if "smoke" in case.tags
    }
    for case_dir in case_dirs:
        for cassette in case_dir.glob("*.json"):
            json.loads(cassette.read_text(encoding="utf-8"))
    embeddings = list((recorded / "embeddings").glob("*.json"))
    assert len(embeddings) == 1


def test_a_missing_cassette_is_reported_not_answered(recorded: Path, tmp_path: Path) -> None:
    only_embeddings = tmp_path / "cassettes"
    shutil.copytree(recorded / "embeddings", only_embeddings / "embeddings")
    results = _replay(only_embeddings, tmp_path / "out", ids=["factual_es_checkin_01"])
    assert results[0]["error"] is not None
    assert "cassette" in str(results[0]["error"])


def test_each_case_starts_with_the_seeded_bookings(tmp_path: Path) -> None:
    """Two runs of the booking conversation both create HAV-2026-0041: the API is reset."""
    config = RunConfig(
        ids=["multi_turn_booking_01"],
        mode="live",
        provider="oracle",
        embedding_provider="fake",
        out=tmp_path / "a",
    )
    first = run_eval(config).results[0]
    second = run_eval(RunConfig(**{**config.__dict__, "out": tmp_path / "b"})).results[0]
    for result in (first, second):
        outputs = [call["output"] for call in result["tool_calls"]]  # type: ignore[union-attr]
        assert any(out and out.get("booking_id") == "HAV-2026-0041" for out in outputs)


def test_fixed_today_and_the_case_language_reach_the_model(tmp_path: Path) -> None:
    seen: list[LLMRequest] = []

    class Spy:
        name = "spy"
        model_id = "spy-model"

        def generate(self, request: LLMRequest) -> LLMResponse:
            seen.append(request)
            return scripted_text("Ola!")

    def factory(case: EvalCase) -> Spy:
        return Spy()

    run_eval(
        RunConfig(
            ids=["multilingual_greeting_gl_01"],
            embedding_provider="fake",
            out=tmp_path,
            judge=False,
        ),
        llm_factory=factory,
    )
    assert "2026-12-14 (Monday)" in seen[0].system
    assert "language: gl" in str(seen[0].messages[-1].content[0])


def test_concurrency_is_limited(tmp_path: Path) -> None:
    lock = threading.Lock()
    active, peak = 0, 0

    class Slow:
        name = "slow"
        model_id = "slow-model"

        def generate(self, request: LLMRequest) -> LLMResponse:
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.05)
            with lock:
                active -= 1
            return scripted_text("Hola.")

    run_eval(
        RunConfig(
            tags=["smoke"], embedding_provider="fake", out=tmp_path, concurrency=2, judge=False
        ),
        llm_factory=lambda case: Slow(),
    )
    assert peak == 2


def test_results_jsonl_has_one_line_per_case(recorded: Path, tmp_path: Path) -> None:
    _replay(recorded, tmp_path)
    lines = (tmp_path / "results.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 10
    result = json.loads(lines[0])
    for key in ("case_id", "category", "prompt_version", "turns", "final_reply", "tool_calls"):
        assert key in result
    assert (tmp_path / "traces" / f"{result['case_id']}.json").is_file()


def test_the_cli_replays_the_smoke_subset(recorded: Path, tmp_path: Path) -> None:
    code = main(
        [
            "--tags",
            "smoke",
            "--replay",
            "--embeddings",
            "fake",
            "--cassettes",
            str(recorded),
            "--out",
            str(tmp_path),
            "--no-judge",
        ]
    )
    assert code == 0
    assert (tmp_path / "results.jsonl").is_file()


def test_the_oracle_dry_run_hits_the_real_bookings_api_without_tool_errors(
    tmp_path: Path,
) -> None:
    """Every expected tool call of the 50 cases is valid against the seeded API (dataset
    consistency): only the cases that expect an API error get one."""
    results = run_eval(
        RunConfig(mode="live", provider="oracle", embedding_provider="fake", out=tmp_path)
    ).results
    expected_errors = {
        "tool_late_checkout_denied_01": "late_checkout_denied",
        "tool_bad_booking_code_01": "booking_not_found",
    }
    for result in results:
        errors = {
            call["error_code"]
            for call in result["tool_calls"]  # type: ignore[union-attr]
            if call["is_error"]
        }
        expected = expected_errors.get(str(result["case_id"]))
        assert errors == ({expected} if expected else set()), result["case_id"]


def test_the_run_scores_each_case_and_writes_summary_json(recorded: Path, tmp_path: Path) -> None:
    results = _replay(recorded, tmp_path)
    assert all("checks" in result and "passed" in result for result in results)
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["overall"]["cases"] == 10
    assert summary["run"]["mode"] == "replay"
    assert summary["run"]["prompt_version"] == "v1"
    assert set(summary["by_category"]) == {str(result["category"]) for result in results}
    assert "| Categoría | Casos |" in (tmp_path / "report.md").read_text(encoding="utf-8")
    assert (tmp_path / "latest.md").is_file()


def test_tool_arguments_are_scored_as_sent_while_traces_stay_redacted(tmp_path: Path) -> None:
    """Names and emails are redacted in traces (spec 8.5) but args_match needs them."""
    results = run_eval(
        RunConfig(
            ids=["tool_late_checkout_fee_01", "multi_turn_booking_01"],
            mode="live",
            provider="oracle",
            embedding_provider="fake",
            out=tmp_path,
        )
    ).results
    assert all(result["checks"]["tools"]["ok"] for result in results)  # type: ignore[index]
    trace = (tmp_path / "traces" / "multi_turn_booking_01.json").read_text(encoding="utf-8")
    assert "marta@example.com" not in trace


def test_the_cli_replays_xai_embeddings_from_the_cache_of_xai_embedding_model(
    recorded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cassettes = tmp_path / "cassettes"
    shutil.copytree(recorded, cassettes)
    embeddings = cassettes / "embeddings"
    (embeddings / "fake-hashing-v1.json").rename(embeddings / "grok-embed-test.json")
    monkeypatch.setenv("XAI_EMBEDDING_MODEL", "grok-embed-test")

    code = main(
        [
            "--tags",
            "smoke",
            "--replay",
            "--provider",
            "xai",
            "--embeddings",
            "xai",
            "--cassettes",
            str(cassettes),
            "--out",
            str(tmp_path / "out"),
            "--no-judge",
        ]
    )
    assert code == 0
    assert (tmp_path / "out" / "results.jsonl").is_file()


def test_the_cli_accepts_openai_embeddings(
    recorded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cassettes = tmp_path / "cassettes"
    shutil.copytree(recorded, cassettes)
    embeddings = cassettes / "embeddings"
    (embeddings / "fake-hashing-v1.json").rename(embeddings / "text-embedding-3-small.json")
    monkeypatch.delenv("OPENAI_EMBEDDING_MODEL", raising=False)

    code = main(
        [
            *("--tags", "smoke", "--replay", "--provider", "xai", "--embeddings", "openai"),
            *("--cassettes", str(cassettes), "--out", str(tmp_path / "out"), "--no-judge"),
        ]
    )
    assert code == 0


def test_replay_uses_the_retrieval_settings_of_the_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A replay without .env must retrieve what the recording retrieved (same request hashes)."""
    cassettes = tmp_path / "cassettes"
    monkeypatch.setenv("EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("RAG_MIN_SCORE", "0.05")
    monkeypatch.setenv("RAG_TOP_K", "3")
    run_eval(
        RunConfig(
            ids=["factual_gl_parking_01"],
            mode="record",
            provider="oracle",
            cassette_dir=cassettes,
            out=tmp_path / "record",
            judge=False,
        )
    )
    recorded = json.loads((cassettes / "v1" / "retrieval.json").read_text("utf-8"))
    assert recorded == {
        "embedding_provider": "fake",
        "embedding_model": "fake-hashing-v1",
        "rag_top_k": 3,
        "rag_min_score": 0.05,
        "rag_query_translation": False,
    }

    for name in ("EMBEDDING_PROVIDER", "RAG_MIN_SCORE", "RAG_TOP_K"):
        monkeypatch.delenv(name)
    run = run_eval(
        RunConfig(
            ids=["factual_gl_parking_01"],
            mode="replay",
            cassette_dir=cassettes,
            out=tmp_path / "replay",
            judge=False,
        )
    )
    assert [result.get("error") for result in run.results] == [None]


def test_replay_takes_query_translation_from_the_recording(tmp_path: Path) -> None:
    """Translation adds a model call per turn: replay must do what the recording did (D-024)."""
    folder = tmp_path / "v1"
    folder.mkdir()
    retrieval = {
        "embedding_provider": "fake",
        "embedding_model": "fake-hashing-v1",
        "rag_top_k": 5,
        "rag_min_score": 0.5,
    }
    (folder / "retrieval.json").write_text(json.dumps(retrieval), encoding="utf-8")
    config = RunConfig(mode="replay", cassette_dir=tmp_path, judge=False)
    on = Settings(rag_query_translation=True)
    # Recordings made before D-024 have no key: they were made without translation.
    assert _replay_settings(config, on, "v1")[0].rag_query_translation is False

    retrieval["rag_query_translation"] = True
    (folder / "retrieval.json").write_text(json.dumps(retrieval), encoding="utf-8")
    assert _replay_settings(config, Settings(), "v1")[0].rag_query_translation is True


# T8.1: eval-smoke in CI fails when the deterministic results regress (docs/spec.md 10.4).
SMOKE_REPLAY = ["--tags", "smoke", "--replay", "--no-judge"]


def test_the_smoke_gate_passes_on_the_committed_cassettes(tmp_path: Path) -> None:
    """The thresholds of make eval-smoke hold for the cassettes in eval/cassettes."""
    makefile = (Path(__file__).resolve().parents[2] / "Makefile").read_text(encoding="utf-8")
    gate = re.search(r"^eval-smoke:.*\n\t\$\(UV\) run python -m eval.run (.+)$", makefile, re.M)
    assert gate, "make eval-smoke must call eval.run"
    args = gate.group(1).split()
    assert "--min-correctness" in args
    assert "--min-tool-accuracy" in args
    assert main([*args, "--out", str(tmp_path)]) == 0


def test_the_smoke_gate_fails_below_the_minimum_correctness(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The committed smoke cassettes score 6 of 10: asking for 7 of 10 must fail."""
    code = main([*SMOKE_REPLAY, "--min-correctness", "0.7", "--out", str(tmp_path)])
    assert code == 1
    assert "correctness 0.60 is below 0.70" in capsys.readouterr().err


def test_a_threshold_outside_0_and_1_is_rejected() -> None:
    with pytest.raises(SystemExit):
        main([*SMOKE_REPLAY, "--min-tool-accuracy", "1.5"])
