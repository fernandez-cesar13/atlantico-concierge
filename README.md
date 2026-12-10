# Atlantico Concierge

A guest assistant for a fictional hotel, **Hotel Atlántico Vigo**, that answers with RAG and cites its sources, books through tools, alerts the front desk through n8n when it cannot resolve something, and is measured against 50 test cases: we know how often it is right, when it makes things up and how much each conversation costs.

> Status: milestone 3. The bookings API runs, and the agent answers `POST /chat` with RAG and citations (no tools yet).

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
make ingest                                              # index data/corpus (EMBEDDING_PROVIDER)
uv run --env-file .env uvicorn bookings.main:app --port 8001   # bookings API used by the tools
uv run --env-file .env python scripts/mock_n8n.py              # handoff webhook mock until n8n
uv run --env-file .env uvicorn agent.main:app --port 8000
curl -s localhost:8000/chat -H 'content-type: application/json' \
  -d '{"message": "Bos días, ten aparcadoiro o hotel?"}'
```

Outside Docker, point `BOOKINGS_BASE_URL` and `N8N_BASE_URL` at `http://localhost:8001` and `http://localhost:5678`. The agent calls the bookings API through its tools (availability, booking requests, lookups, late check-out) and posts handoffs to the webhook; undelivered handoffs wait in an outbox and are retried every minute.

Useful scripts (they read the same environment):

- `scripts/ask_agent.py`: asks the manual check questions (es, en, gl and one outside the corpus) and prints reply, citations, tokens and cost.
- `scripts/manual_conversations.py`: the 4 end-to-end conversations of milestone 4 (query, booking, late check-out, complaint) with the bookings API and the webhook mock in process; `--scripted` rehearses them without a model (see `docs/manual_checks.md`).
- `scripts/mock_n8n.py`: stand-in for the n8n handoff webhook; checks the secret and `docs/schemas/handoff_event.schema.json`, `--fail` simulates an outage.
- `scripts/calibrate_min_score.py`: prints the retrieval scores of 15 answerable and 10 unanswerable questions and suggests `RAG_MIN_SCORE`.

## LLM providers

`LLM_PROVIDER` selects the model behind the agent:

| Provider | How it is tested |
|---|---|
| `bedrock` (default): Claude Haiku 5.5 through the Converse API, EU inference profile `eu.anthropic.claude-haiku-5-5` | Unit tests with botocore stubs; live check with `scripts/check_env.py --check-bedrock` |
| `openai`: Chat Completions with tools | **Simulated HTTP only** (shared contract tests), never called live |
| `azure_openai`: same adapter with an Azure OpenAI deployment | **Simulated HTTP only** (shared contract tests), never called live |
| `fake`: replays recorded responses from `eval/cassettes` | Used by the tests and CI |

Check the environment, and optionally make one tiny Bedrock call:

```bash
uv run --env-file .env python scripts/check_env.py --check-bedrock
```

## Repository layout

| Path | Contents |
|---|---|
| `services/agent` | Conversational agent (FastAPI) |
| `services/bookings` | Simulated bookings REST API (FastAPI) |
| `eval` | Evaluation dataset, cassettes and scripts |
| `data` | Hotel facts (source of truth) and RAG corpus |
| `prompts` | Versioned prompts |
| `n8n` | Exported n8n workflows |
| `docs` | Specification (Spanish), decision log and open questions |

## License

MIT, see [LICENSE](LICENSE).
