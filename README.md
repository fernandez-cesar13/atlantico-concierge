# Atlantico Concierge

A guest assistant for a fictional hotel, **Hotel Atlántico Vigo**, that answers with RAG and cites its sources, books through tools, alerts the front desk through n8n when it cannot resolve something, and is measured against 50 test cases: we know how often it is right, when it makes things up and how much each conversation costs.

> Status: milestone 0 (repository foundations). Nothing runs yet beyond linting and tests.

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
