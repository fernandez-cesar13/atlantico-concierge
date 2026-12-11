# syntax=docker/dockerfile:1
# Agent service: chat API, RAG, tools and the demo page (docs/spec.md 4.3 and 7.2). Build context
# is the repository root, so the workspace uv.lock is available (docs/open_questions.md Q-007):
#   docker build -f services/agent/Dockerfile -t atlantico-agent .
# The same image runs the Compose ingest job: python -m agent.rag.ingest --if-empty.
FROM python:3.12.16-slim-trixie

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first, so code changes do not invalidate this layer. The uv cache is a BuildKit
# cache mount: it speeds up rebuilds and stays out of the image.
COPY pyproject.toml uv.lock ./
COPY services/agent/pyproject.toml services/agent/pyproject.toml
COPY services/bookings/pyproject.toml services/bookings/pyproject.toml
COPY eval/pyproject.toml eval/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --package agent --no-dev --no-install-workspace

# Settings resolve prompts/, config/ and data/ from the repository root, here /app.
COPY services/agent/src services/agent/src
COPY services/agent/static services/agent/static
COPY prompts prompts
COPY config config
COPY data/hotel_facts.yaml data/hotel_facts.yaml
COPY data/corpus data/corpus
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --package agent --no-dev

# Non-root user; its home holds the optional read-only ~/.aws mount for AWS_PROFILE.
RUN useradd --system --uid 10001 --create-home --home-dir /home/agent agent \
    && mkdir -p /data \
    && chown agent /data
USER agent

ENV PATH=/app/.venv/bin:$PATH \
    CHROMA_PATH=/data/chroma \
    AGENT_DB_PATH=/data/agent.db \
    TRACES_DIR=/data/traces

VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]

CMD ["uvicorn", "agent.main:app", "--host", "0.0.0.0", "--port", "8000"]
