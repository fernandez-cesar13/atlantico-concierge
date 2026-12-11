# Atlantico Concierge

[![ci](https://github.com/fernandez-cesar13/atlantico-concierge/actions/workflows/ci.yml/badge.svg)](https://github.com/fernandez-cesar13/atlantico-concierge/actions/workflows/ci.yml)

A guest assistant for a fictional hotel, **Hotel Atlántico Vigo**, that answers with RAG and cites its sources, books through tools, alerts the front desk through n8n when it cannot resolve something, and is measured against 50 test cases: we know how often it is right, when it makes things up and how much each conversation costs.

> Status: milestone 8. The agent answers `POST /chat` with RAG, citations and tools behind input and output guardrails, a demo page at `/` shows the conversation and its trace, and n8n notifies reception of handoffs, sends the manager a daily summary and alerts on workflow failures (emails land in Mailpit). The whole stack starts with `make demo`, and CI runs lint, coverage, the smoke evaluation and the image builds on every pull request.

## Requirements

- [uv](https://docs.astral.sh/uv/) (it downloads Python 3.12 on its own)
- GNU Make and bash (on Windows: Git Bash, with `make` installed via `winget install ezwinports.make`)

## Getting started

```bash
cp .env.example .env   # fill in the values; .env is never committed
make sync              # install the workspace and dev tools
make lint test
```

Run `make help` to list every target. Targets that belong to later milestones exit with an explicit "not implemented yet" message.

## Run the agent

```bash
cp .env.example .env   # fill in the model, its key or AWS_PROFILE, and the secrets
make demo              # builds the images and waits until every service is healthy
curl -s localhost:8000/chat -H 'content-type: application/json' \
  -d '{"message": "Bos días, ten aparcadoiro o hotel?"}'
make down              # stops the stack; data stays in the Docker volumes
```

`make demo` (Docker Compose) starts the agent (`http://localhost:8000/`, the demo page), the bookings API (8001), n8n (5678) and Mailpit (8025). The first time, a one-off `ingest` job builds the vector index into the agent's volume; later starts reuse it (`docker compose run --rm ingest --rebuild` after changing the embedding provider). From scratch it takes about 4 to 5 minutes, most of it building the images and the first n8n start. The agent reads `.env`; with `AWS_PROFILE`, `~/.aws` is mounted read-only. Both images run as a non-root user.

The "Modo demo (traza)" panel needs `DEBUG_TRACE=true`. Logs are JSON lines on stdout (`docker compose logs agent`). Personal data is redacted in turns, traces and logs, and `make purge` applies the retention (`RETENTION_DAYS`, 30): see `docs/privacy.md`.

The agent can also run on the host for development: `docker compose stop agent`, then `make ingest` and `uv run --env-file .env uvicorn agent.main:app --port 8000`, with `BOOKINGS_BASE_URL=http://localhost:8001`, `N8N_BASE_URL=http://localhost:5678` and `N8N_AGENT_BASE_URL=http://host.docker.internal:8000`. Operations of n8n (import, export, failures) are in `docs/runbook.md`. The agent calls the bookings API through its tools (availability, booking requests, lookups, late check-out) and posts handoffs to the webhook; undelivered handoffs wait in an outbox and are retried every minute.

Useful scripts (they read the same environment):

- `scripts/ask_agent.py`: asks the manual check questions (es, en, gl and one outside the corpus) and prints reply, citations, tokens and cost.
- `scripts/manual_conversations.py`: the 4 end-to-end conversations of milestone 4 (query, booking, late check-out, complaint) with the bookings API and the webhook mock in process; `--scripted` rehearses them without a model (see `docs/manual_checks.md`).
- `scripts/mock_n8n.py`: stand-in for the n8n handoff webhook without Docker; checks the secret and `docs/schemas/handoff_event.schema.json`, `--fail` simulates an outage.
- `scripts/e2e_handoff.py`: a complaint in the chat, the ticket and the email in Mailpit in under 10 s; `--scripted` runs it without a real model.
- `make seed-demo-conversations`: yesterday's demo conversations for the manager's daily summary (`GET /internal/summary/daily`, workflow `daily_manager_summary`).
- `scripts/calibrate_min_score.py`: prints the retrieval scores of 15 answerable and 10 unanswerable questions and suggests `RAG_MIN_SCORE`.

## LLM providers

`LLM_PROVIDER` selects the model behind the agent:

| Provider | How it is tested |
|---|---|
| `bedrock` (default): Claude Haiku 5.5 through the Converse API, EU inference profile `eu.anthropic.claude-haiku-5-5` | Unit tests with botocore stubs; live check with `scripts/check_env.py --check-bedrock` |
| `openai`: Chat Completions with tools | **Simulated HTTP only** (shared contract tests), never called live |
| `azure_openai`: same adapter with an Azure OpenAI deployment | **Simulated HTTP only** (shared contract tests), never called live |
| `xai`: Grok (`XAI_MODEL`, default `grok-4.7`) through the same Chat Completions adapter at `https://api.x.ai/v1` | Simulated HTTP in the shared contract tests; live check with `scripts/check_env.py --check-xai` |
| `fake`: replays recorded responses from `eval/cassettes` | Used by the tests and CI |

`EMBEDDING_PROVIDER` selects the embeddings of the index (changing it requires `make ingest`):

| Provider | Model |
|---|---|
| `bedrock` (default) | Titan Text Embeddings V2 (`BEDROCK_EMBEDDING_MODEL_ID`) |
| `openai` | `OPENAI_EMBEDDING_MODEL`, default `text-embedding-3-small`, shortened to `EMBEDDING_DIMENSION` |
| `xai` | `XAI_EMBEDDING_MODEL`; the xAI account has no embedding models today (`docs/open_questions.md` Q-034) |
| `fake` | Deterministic lexical hashing, for tests and CI |

Without AWS, set `LLM_PROVIDER=xai`, `XAI_API_KEY`, `EMBEDDING_PROVIDER=openai` and `OPENAI_API_KEY` (see "Sin AWS" in `docs/runbook.md`).

Check the environment, and optionally make one tiny call to the provider:

```bash
uv run --env-file .env python scripts/check_env.py --check-bedrock
uv run --env-file .env python scripts/check_env.py --check-xai
```

## Evaluation

50 cases in `eval/dataset/cases.jsonl` (10 of them written blind by people who never saw the corpus), deterministic checks plus an LLM judge. `make eval-smoke` replays the 10 smoke cases from cassettes at no cost; `make eval` runs the live model (costs money) and `make eval-readme` puts its results below.

<!-- EVAL:START -->
No published run yet: run `make eval`, then `make eval-readme`.
<!-- EVAL:END -->

## Repository layout

| Path | Contents |
|---|---|
| `services/agent` | Conversational agent (FastAPI) |
| `services/bookings` | Simulated bookings REST API (FastAPI) |
| `eval` | Evaluation dataset, cassettes and scripts |
| `data` | Hotel facts (source of truth) and RAG corpus |
| `prompts` | Versioned prompts |
| `n8n` | n8n workflows (`handoff_notify`, `daily_manager_summary`, `error_alert`), SMTP template and `init.sh` of `n8n-init` |
| `docs` | Specification (Spanish), decision log and open questions |

## License

MIT, see [LICENSE](LICENSE).
