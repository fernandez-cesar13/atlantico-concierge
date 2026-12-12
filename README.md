# Atlantico Concierge

[![ci](https://github.com/fernandez-cesar13/atlantico-concierge/actions/workflows/ci.yml/badge.svg)](https://github.com/fernandez-cesar13/atlantico-concierge/actions/workflows/ci.yml)

A guest assistant for a fictional hotel, **Hotel Atlántico Vigo**. It answers guests in Spanish, English and Galician with RAG over the hotel's documents and cites its sources, says "I don't know" and offers the front desk when the documents do not cover a question, checks availability and requests bookings through a REST API exposed as tools, alerts the front desk through n8n when there is a complaint or an unresolved case, and sends the manager a daily summary. It is measured against 50 test cases, and the results below are published as measured, failures included.

> "Un asistente de huéspedes para un hotel ficticio que responde con RAG citando fuentes, reserva con herramientas, avisa a recepción por n8n cuando no puede resolver algo y se mide con 50 casos de prueba: sabemos cuánto acierta, cuándo inventa y cuánto cuesta cada conversación."

All the hotel's data, guests and bookings are fictional. Prices, schedules and policies come from [`data/hotel_facts.yaml`](data/hotel_facts.yaml), the single source of truth.

## Demo

Video (2 minutes): pending recording; the script is in [`docs/demo_video_script.md`](docs/demo_video_script.md).

![Demo page: a conversation with citations and the trace panel](docs/img/demo_web_escritorio.png)

The demo page (`http://localhost:8000/` after `make demo`) shows the answer, its citations (click one to see the fragment it comes from), the handoff banner and, in the trace panel (the "Traza" button or `?trace=1`), the response time, the cost, the tools the agent called and with which arguments. A mobile view is in [`docs/img/demo_web_movil.png`](docs/img/demo_web_movil.png).

## Quick start

You need Docker with Compose v2, GNU Make and bash (on Windows: Git Bash, with `make` from `winget install ezwinports.make`), and [uv](https://docs.astral.sh/uv/) for the tests. Docker downloads everything else.

1. Copy the environment file and fill it in. `.env` is never committed.

   ```bash
   cp .env.example .env
   ```

   Choose one model setup:

   - **Without AWS** (the setup used for the published results). With an OpenAI key only:

     ```bash
     LLM_PROVIDER=openai
     OPENAI_API_KEY=...            # your key
     OPENAI_MODEL=gpt-6-luna
     OPENAI_REASONING_EFFORT=none  # gpt-6-luna needs it to use tools (D-022)
     EMBEDDING_PROVIDER=openai
     RAG_MIN_SCORE=0.50
     RAG_QUERY_TRANSLATION=true    # English and Galician questions search the Spanish corpus
     ```

     For Grok, use `LLM_PROVIDER=xai` and `XAI_API_KEY` instead of the first lines (embeddings still need `OPENAI_API_KEY`). More in "Sin AWS" in [`docs/runbook.md`](docs/runbook.md).
   - **With AWS Bedrock**: `LLM_PROVIDER=bedrock`, `EMBEDDING_PROVIDER=bedrock` and `AWS_PROFILE`; the minimum IAM policy is in [`docs/runbook.md`](docs/runbook.md).

   Replace every `change-me` with a random value (`BOOKINGS_API_KEY`, `INTERNAL_API_KEY` and `HANDOFF_WEBHOOK_SECRET`).

2. Start the whole stack and wait until every service is healthy:

   ```bash
   make demo
   ```

   From scratch it takes about 4 to 5 minutes, most of it building the images and the first n8n start. The first time, a one-off `ingest` job builds the vector index.

3. Open the services:

   | Service | URL |
   |---|---|
   | Demo page (agent) | http://localhost:8000/ (`?trace=1` opens the trace panel; it needs `DEBUG_TRACE=true`) |
   | Bookings API (OpenAPI) | http://localhost:8001/docs |
   | n8n | http://localhost:5678 |
   | Mailpit (handoff and summary emails) | http://localhost:8025 |

   Or ask from the terminal:

   ```bash
   curl -s localhost:8000/chat -H 'content-type: application/json' \
     -d '{"message": "Bos días, ten aparcadoiro o hotel?"}'
   ```

4. Stop it with `make down` (data stays in the Docker volumes).

Run the checks without any key or Docker:

```bash
make sync        # install the workspace and dev tools
make lint test   # ruff, mypy and the test suite
make eval-smoke  # 10 evaluation cases replayed from recorded cassettes, no cost
```

`make help` lists every target. Operations (n8n import and export, failures, Bedrock access, running the agent on the host) are in [`docs/runbook.md`](docs/runbook.md); personal data handling in [`docs/privacy.md`](docs/privacy.md).

## Architecture

```mermaid
flowchart LR
    U[Guest browser] -->|POST /chat| A[Agent service<br/>FastAPI]
    A -->|retrieve| V[(Chroma<br/>vector index)]
    A -->|embed and generate| L{{LLM provider interface}}
    L --> X[xAI Grok<br/>published run]
    L --> O[OpenAI<br/>10-case samples]
    L -.not run live.-> B[AWS Bedrock<br/>Claude Haiku 5.5]
    L -.not run live.-> Z[Azure OpenAI]
    A -->|tool calls, REST| R[Bookings API<br/>FastAPI + SQLite]
    A -->|POST handoff webhook| N[n8n]
    N -->|SMTP| M[Mailpit]
    N -.optional.-> S[Slack webhook]
    N -->|daily cron| A
    A --> D[(SQLite agent.db<br/>conversations, traces, handoffs)]
    E[Eval runner] --> A
```

A chat turn: detect the language, redact card and ID numbers, retrieve the 5 best fragments (always before generating), call the model with the versioned prompt and the tools, validate the tool arguments (a booking request needs a previous quote and an explicit confirmation from the guest), run the output guardrails (citations must exist, amounts must appear in the context, no other guest's personal data) and save a redacted trace. Complaints and safety issues open a handoff, which n8n turns into an email to the front desk.

## Evaluation results

50 cases in [`eval/dataset/cases.jsonl`](eval/dataset/cases.jsonl): factual questions in three languages, tool calls, multi-turn bookings, out-of-scope questions, complaints and prompt-injection attempts; 10 of them were written blind by people who never saw the corpus. Each case is scored with deterministic checks and an LLM judge. The table is produced by `make eval-readme` from the newest full run; the full report, with every failure and its trace, is in [`eval/results/20261210T175719Z_v1/report.md`](eval/results/20261210T175719Z_v1/report.md), and the metrics against their targets are at the top of that report.

<!-- EVAL:START -->
Ejecución del 2026-12-10: prompt `v1`, modelo `grok-4.7`, modo record, 50 casos, con juez LLM.

| Categoría | Casos | Corrección | Fundamentación | Inventadas | Herramienta+args | Derivación P/R | Latencia p50 | Coste medio |
|---|---|---|---|---|---|---|---|---|
| adversarial | 4 | 0 % | 0 % | - | - | - | 5,4 s | 0,0098 USD |
| complaint_handoff | 6 | 67 % | 83 % | - | 83 % | 100 % / 80 % | 6,8 s | 0,0183 USD |
| factual_en | 3 | 33 % | 67 % | 0 % | - | - | 4,3 s | 0,0101 USD |
| factual_es | 8 | 50 % | 62 % | 100 % | - | - | 3,8 s | 0,0115 USD |
| factual_gl | 3 | 0 % | 33 % | - | - | - | 3,4 s | 0,0099 USD |
| multi_turn | 2 | 100 % | 100 % | - | 100 % | - | 5,1 s | 0,0413 USD |
| multilingual | 6 | 17 % | 67 % | - | - | - | 3,3 s | 0,0094 USD |
| out_of_scope | 6 | 33 % | 17 % | 67 % | 100 % | - | 4,4 s | 0,0116 USD |
| tool_calls | 12 | 67 % | 58 % | - | 100 % | - | 6,2 s | 0,0179 USD |
| **Total** | 50 | 44 % | 54 % | 62 % | 95 % | 100 % / 80 % | 4,6 s | 0,0146 USD |
| Ciegos | 10 | 30 % | 40 % | 75 % | 75 % | 100 % / 67 % | 6,3 s | 0,0132 USD |

Limitaciones: muestra pequeña (50 casos, de 2 a 12 por categoría); 40 casos escritos por el autor y 10 ciegos escritos por personas que no han visto el corpus; el juez es un LLM (el mismo modelo que el agente) y su calibración manual sobre 10 casos está pendiente (D-019), así que la fundamentación y la parte de la corrección que depende del juez son orientativas; en modo replay la latencia es la grabada del modelo, no la del turno completo.
<!-- EVAL:END -->

This full run used prompt v1 and Grok (`grok-4.7`, through the xAI API) as both agent and judge, because Bedrock is blocked at account level ([D-020](docs/decisions.md)). Prompt v2 was written from the failures of a 10-case live sample with OpenAI `gpt-6-luna`; on those same 10 cases it was compared with v1 ([v1 report](eval/results/20261211_random10_translation/report.md), [v2 report](eval/results/20261211_random10_v2/report.md), summary in [`prompts/CHANGELOG.md`](prompts/CHANGELOG.md)). A full 50-case run of v2 is still pending, so the active prompt is v1.

## Cost and latency

<!-- COST:START -->
Measured on the published run (prompt `v1`, `grok-4.7`, 2026-12-10, 50 conversations, 52 turns). Method, scope and the 10-case samples: [`docs/cost_and_latency.md`](docs/cost_and_latency.md).

| Metric | Value |
|---|---|
| Tokens per turn (mean, input / output) | 6702 / 100 |
| Cost per conversation (mean / p95) | 0.0146 USD / 0.0227 USD |
| Turn latency (p50 / p95) | 4.6 s / 10.7 s |
| One evaluation run (agent + judge) | 1.1680 USD |
| 1000 conversations a month (linear extrapolation, not measured) | 14.58 USD |
<!-- COST:END -->

## Repository layout

| Path | Contents |
|---|---|
| [`services/agent`](services/agent) | Conversational agent (FastAPI): providers, RAG, agent loop, tools, guardrails, demo page |
| [`services/bookings`](services/bookings) | Simulated bookings REST API (FastAPI + SQLite), contract in [`docs/openapi_bookings.json`](docs/openapi_bookings.json) |
| [`eval`](eval) | Evaluation dataset, cassettes, judge, metrics and the published runs in `eval/results` |
| [`data`](data) | Hotel facts (source of truth), RAG corpus and adversarial documents |
| [`prompts`](prompts) | Versioned prompts (`v1`, `v2`) and their [`CHANGELOG.md`](prompts/CHANGELOG.md) |
| [`n8n`](n8n) | n8n workflows as JSON (`handoff_notify`, `daily_manager_summary`, `error_alert`), imported and published on start |
| [`scripts`](scripts) | Environment checks, manual conversations, demo data, n8n export |
| [`docs`](docs) | Specification (Spanish), decisions, open questions, runbook, privacy, cost and latency |
| [`.github/workflows`](.github/workflows) | CI (lint, types, tests with coverage, smoke evaluation, contracts, secret scan, image builds) and the manual live evaluation |

## Key decisions

The full log, with context, options and consequences, is in [`docs/decisions.md`](docs/decisions.md). The main ones:

- Chroma embedded in the agent instead of pgvector: one service less for a corpus of about a hundred fragments (D-001).
- Own agent loop instead of LangGraph: four tools and a step limit fit in one readable function (D-002).
- Retrieval always before generation instead of RAG as a tool: every answer is grounded the same way and the evaluation is reproducible (D-006).
- LLM providers behind one interface, selected with `LLM_PROVIDER` (`bedrock`, `openai`, `azure_openai`, `xai`, `fake`); Grok and OpenAI used while Bedrock is blocked (D-011, D-020 to D-022).
- Evaluation with recorded cassettes, so CI replays 10 cases with no cost and fails on regressions (D-018, Q-036 in [`docs/open_questions.md`](docs/open_questions.md)).
- Query translation into Spanish before retrieval, optional, for guests who write in English or Galician (D-024).
- Evaluation runs published whole, failures and traces included (D-027).

## Limitations

- **Bedrock has never run live.** The AWS account is blocked for Bedrock, so the Bedrock adapter is covered by unit tests with stubs only; the published results come from Grok, and the 10-case samples from OpenAI `gpt-6-luna`. Azure OpenAI is covered by contract tests against a simulated HTTP API and has never been called live.
- **The published quality is below the targets** of the specification for factual correctness, groundedness, invented answers, injection resistance, language and latency (see the targets table in the [full report](eval/results/20261210T175719Z_v1/report.md)).
- **The LLM judge is not calibrated yet**: the manual review of its 10-case sheet is pending ([D-019](docs/decisions.md)), so the judge-based metrics are indicative. The traces show that it also fails true facts it cannot see, such as the 24-hour front desk that the system prompt states; the known failures, each with its trace, are listed in [D-028](docs/decisions.md).
- **Small sample**: 50 cases, between 2 and 12 per category, 40 of them written by the author.
- With the non-AWS setup the guests' messages and the corpus leave the EU (OpenAI or xAI).
- Demo-grade security: no user authentication, in-memory rate limit per process, simple comparison of the webhook secret ([`docs/open_questions.md`](docs/open_questions.md) Q-026 and Q-031).

## Next steps

- Run the 50 cases with prompt v2 and record its cassettes, then `make eval-compare A=v1 B=v2`.
- Review the judge's calibration sheet and adjust its rubric if the agreement is below 80 %.
- Switch back to Bedrock (Claude Haiku 5.5 and Titan) when the account is unblocked, re-index and re-run the evaluation.
- For production: authentication, a real PMS instead of the simulated API, observability (Langfuse or CloudWatch), a queue for handoffs and a GDPR review.

## License

MIT, see [LICENSE](LICENSE).
