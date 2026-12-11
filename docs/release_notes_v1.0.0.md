# Atlantico Concierge v1.0.0

First public release of a guest assistant for a fictional hotel, Hotel Atlántico Vigo, built as a portfolio project.

## What it does

- Answers guests in Spanish, English and Galician with RAG over the hotel's documents, cites its sources and says "I don't know" when the documents do not cover a question, offering the front desk instead.
- Checks availability, requests bookings, looks up a booking and asks for late check-out through a simulated REST bookings API exposed as tools. A booking request needs a previous quote and an explicit confirmation from the guest.
- Hands complaints and safety issues to the front desk through n8n (email to Mailpit, optional Slack), and sends the manager a daily summary.
- Input and output guardrails: personal data redaction, prompt-injection markers, citation and amount checks.
- A demo page with citations, the handoff banner and a trace panel; the whole stack starts with `make demo`.
- LLM providers behind one interface: Bedrock, OpenAI, Azure OpenAI, xAI (Grok) and a cassette replayer for tests.

## How it is measured

50 evaluation cases (10 written blind), deterministic checks plus an LLM judge. The published run, its report with every failure and trace, and the cost and latency figures are in the README; CI replays 10 cases on every pull request and fails on regressions.

## Known limitations

- Bedrock has never run live (the AWS account is blocked); the published results come from Grok (`grok-4.7`) and the 10-case samples from OpenAI `gpt-6-luna`. Azure OpenAI is covered by contract tests only.
- The published quality is below several of the targets, and the LLM judge is not calibrated yet. The known failures, each with its trace, are in `docs/decisions.md` (D-028).
- Demo-grade security: no user authentication, in-memory rate limit, simple webhook secret.

All hotel data, guests and bookings are fictional.
