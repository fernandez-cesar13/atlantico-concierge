# Publicación (T9.6)

Pasos para publicar la versión `v1.0.0`. Los ejecuta César: el agente prepara los textos y los comandos, pero no hace push, no publica releases ni cambia la visibilidad o los topics del repositorio.

## Estado de partida (2026-12-11)

- El repositorio `fernandez-cesar13/atlantico-concierge` ya es **público** (`gh repo view --json visibility`): no hay que cambiar la visibilidad.
- Descripción actual: "Asistente de huéspedes y operaciones para un hotel ficticio: RAG, herramientas, n8n y AWS Bedrock". Menciona Bedrock, que nunca se ha usado en vivo (D-020), así que conviene cambiarla.
- Sin topics, sin releases y sin tags.

## Antes de publicar

1. El pull request del Hito 9 está mergeado en `main` y la CI de `main` está en verde.
2. En local, sobre `main` actualizado:

   ```bash
   make lint test
   make eval-smoke
   make check-openapi
   make secrets-scan   # gitleaks sobre todo el historial (Docker)
   git ls-files | grep -E '(^|/)\.env$' && echo "STOP: .env is tracked"
   ```

3. Revisar `docs/cv_and_letter_bullets.md` (T9.5) y, si el vídeo ya está subido, sustituir la línea del vídeo pendiente del README por el enlace (T9.4).
4. Leer el README como alguien que no conoce el proyecto y seguir el inicio rápido en una carpeta limpia (`git clone` y `make demo` con un `.env` nuevo).

## Descripción y topics

Descripción propuesta (máximo 350 caracteres):

> Asistente de huéspedes con IA para un hotel ficticio: RAG con citas en es, en y gl, herramientas sobre una API de reservas, derivación a recepción con n8n y una evaluación de 50 casos publicada con sus fallos. Python, FastAPI, Chroma, Docker.

Alternativa en inglés, como el README:

> AI guest assistant for a fictional hotel: RAG with citations in es, en and gl, tools over a bookings API, front-desk handoff through n8n and a 50-case evaluation published with its failures. Python, FastAPI, Chroma, Docker.

Topics propuestos (minúsculas y guiones, máximo 20; sin `aws-bedrock` mientras no se use en vivo, Q-038): `rag`, `llm`, `ai-agent`, `llm-evaluation`, `tool-calling`, `fastapi`, `python`, `n8n`, `chromadb`, `openai`, `docker`, `github-actions`, `chatbot`, `multilingual`, `hospitality`.

## Comandos

Desde la raíz del repositorio, con `gh` autenticado como `fernandez-cesar13`:

```bash
# Description and topics
gh repo edit fernandez-cesar13/atlantico-concierge \
  --description "Asistente de huéspedes con IA para un hotel ficticio: RAG con citas en es, en y gl, herramientas sobre una API de reservas, derivación a recepción con n8n y una evaluación de 50 casos publicada con sus fallos. Python, FastAPI, Chroma, Docker." \
  --add-topic rag,llm,ai-agent,llm-evaluation,tool-calling,fastapi,python,n8n,chromadb,openai,docker,github-actions,chatbot,multilingual,hospitality

# First release, tagged on the current main
git switch main && git pull --ff-only
gh release create v1.0.0 --target main --title "Atlantico Concierge v1.0.0" \
  --notes-file docs/release_notes_v1.0.0.md

# Checks
gh repo view fernandez-cesar13/atlantico-concierge --json visibility,description,repositoryTopics
gh release view v1.0.0
```

`gh release create` crea el tag `v1.0.0` sobre `main` si no existe. Las notas están en [`release_notes_v1.0.0.md`](release_notes_v1.0.0.md) y no repiten cifras: remiten al README.

## Después

- Comprobar que https://github.com/fernandez-cesar13/atlantico-concierge se abre sin sesión iniciada (ventana privada).
- Añadir el enlace al CV y a la carta con el agente de candidaturas, usando las frases de [`cv_and_letter_bullets.md`](cv_and_letter_bullets.md).
