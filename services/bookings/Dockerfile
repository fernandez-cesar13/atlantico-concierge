# syntax=docker/dockerfile:1
# Simulated bookings API (docs/spec.md 7.1). Build context is the repository root, so the
# workspace uv.lock is available (docs/open_questions.md Q-007):
#   docker build -f services/bookings/Dockerfile -t atlantico-bookings .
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
    uv sync --frozen --package bookings --no-dev --no-install-workspace

COPY services/bookings/src services/bookings/src
COPY data/hotel_facts.yaml data/hotel_facts.yaml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --package bookings --no-dev

RUN useradd --system --uid 10001 --home-dir /app bookings \
    && mkdir -p /data \
    && chown bookings /data
USER bookings

ENV PATH=/app/.venv/bin:$PATH \
    BOOKINGS_DB_PATH=/data/bookings.sqlite3 \
    HOTEL_FACTS_PATH=/app/data/hotel_facts.yaml

VOLUME ["/data"]
EXPOSE 8001

HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=2)"]

CMD ["uvicorn", "bookings.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
