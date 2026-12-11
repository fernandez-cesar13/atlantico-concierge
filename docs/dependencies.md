# Dependencias

Generado por `make deps` (`scripts/list_dependencies.py`); no se edita a mano.
`tests/test_security.py` falla si no coincide con `uv.lock`, `docker-compose.yml`, los Dockerfiles y los workflows.

## Python

`uv.lock` fija 120 paquetes (directos y transitivos) con versión exacta y hash. CI instala con `uv sync --locked` y las imágenes con `uv sync --frozen`: si `pyproject.toml` y `uv.lock` no coinciden, fallan. Dependencias directas:

### `agent` (`services/agent/pyproject.toml`)

| Paquete | Versión fijada | Requisito |
|---|---|---|
| `boto3` | 1.44.21 | `boto3>=1.44.21` |
| `chromadb` | 1.5.9 | `chromadb>=1.5.9` |
| `fastapi` | 0.166.0 | `fastapi>=0.166.0` |
| `httpx` | 0.29.0 | `httpx>=0.29.0` |
| `openai` | 3.66.0 | `openai>=3.66.0` |
| `py3langid` | 0.4.0 | `py3langid>=0.4.0` |
| `pydantic` | 2.14.4 | `pydantic>=2.14.4` |
| `pyyaml` | 6.0.4 | `pyyaml>=6.0.4` |
| `structlog` | 26.1.0 | `structlog>=26.1.0` |
| `tenacity` | 9.2.1 | `tenacity>=9.2.1` |
| `uvicorn` | 0.56.0 | `uvicorn>=0.56.0` |

### `bookings` (`services/bookings/pyproject.toml`)

| Paquete | Versión fijada | Requisito |
|---|---|---|
| `email-validator` | 2.4.0 | `email-validator>=2.4.0` |
| `fastapi` | 0.166.0 | `fastapi>=0.166.0` |
| `pydantic` | 2.14.4 | `pydantic>=2.14.4` |
| `pyyaml` | 6.0.4 | `pyyaml>=6.0.4` |
| `uvicorn` | 0.56.0 | `uvicorn>=0.56.0` |

### `eval` (`eval/pyproject.toml`)

Solo paquetes del workspace.

### Desarrollo (`pyproject.toml`, grupo `dev`)

| Paquete | Versión fijada | Requisito |
|---|---|---|
| `boto3-stubs` | 1.44.21 | `boto3-stubs[bedrock-runtime]>=1.44.21` |
| `httpx2` | 2.18.1 | `httpx2>=2.18.1` |
| `jsonschema` | 4.26.0 | `jsonschema>=4.26.0` |
| `mypy` | 2.4.1 | `mypy>=2.4.1` |
| `pytest` | 9.2.0 | `pytest>=9.2.0` |
| `pytest-cov` | 7.1.0 | `pytest-cov>=7.1.0` |
| `respx` | 0.23.1 | `respx>=0.23.1` |
| `ruff` | 0.17.6 | `ruff>=0.17.6` |
| `types-jsonschema` | 4.26.0.20261006 | `types-jsonschema>=4.26.0.20261006` |
| `types-pyyaml` | 6.0.12.20261206 | `types-pyyaml>=6.0.12.20261206` |

## Imágenes de Docker

| Imagen | Dónde |
|---|---|
| `axllent/mailpit:v1.34.1` | `docker-compose.yml` (mailpit) |
| `ghcr.io/astral-sh/uv:0.13.13` | `services/agent/Dockerfile`, `services/bookings/Dockerfile` |
| `n8nio/n8n:3.5.4` | `docker-compose.yml` (n8n-init, n8n) |
| `python:3.12.16-slim-trixie` | `services/agent/Dockerfile`, `services/bookings/Dockerfile` |

## GitHub Actions

Fijadas al SHA del commit, que no se puede mover como una etiqueta.

| Acción | Versión | Commit |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/upload-artifact` | v7.0.2 | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` |
| `astral-sh/setup-uv` | v10.4.2 | `36300bab3f61b84e19f32b6bd26b7897f3c7e951` |
| `aws-actions/configure-aws-credentials` | v6.3.2 | `dc15517bef6b1d2dbba9c6871a971c61ecfbc08e` |
| `docker/build-push-action` | v7.4.0 | `c3c9e263c25d99ce0380d002d59b67737d91b0dc` |
| `docker/setup-buildx-action` | v4.4.1 | `f87e5991a6d7451dcb8d9637bfbc97413f497069` |
