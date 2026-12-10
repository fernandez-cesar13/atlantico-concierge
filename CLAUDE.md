# Reglas del proyecto
- Idioma: código, comentarios y commits en inglés. Documentación en español.
- Antes de empezar un hito, lee lo que indica la tabla "Lectura por hito" (más abajo). docs/spec.md es la especificación completa: no la leas entera. Trabaja SOLO en el hito indicado.
- Python 3.12, uv, FastAPI, Pydantic v2. Tipos en todo el código nuevo.
- Antes de terminar: make lint test debe pasar. No desactives tests ni reglas de lint para pasar.
- No inventes precios, horarios ni políticas: la fuente de verdad es data/hotel_facts.yaml.
- Nunca escribas secretos. Usa variables de entorno y .env.example.
- No uses el guion largo (em dash) en la documentación.
- Cambios pequeños: un pull request por hito, commits convencionales.
- Si una instrucción de la especificación es ambigua o contradictoria, anótalo en docs/open_questions.md y elige la opción más simple.
- No añadas dependencias sin justificarlas en docs/decisions.md.

## Lectura por hito

Antes de empezar el hito N:

1. Lee **solo** las secciones de `docs/spec.md` indicadas en la tabla. Localízalas por su encabezado (por ejemplo, Grep `^### 7.1` o `^### Hito 1`) y lee desde ahí hasta el siguiente encabezado del mismo nivel. "12 (Hito N)" significa la subsección `### Hito N` de la sección 12.
2. Lee las entradas indicadas de `docs/open_questions.md`. Si una entrada contradice `docs/spec.md`, manda la entrada. Si una entrada enlaza notas en `docs/research/`, léelas cuando la tarea toque ese tema.
3. Comprueba con `gh issue view <número>` que los tickets bloqueantes están cerrados. Si alguno sigue abierto, no empieces: avisa a César.
4. Si necesitas una sección que no está en la tabla, léela y menciónalo en el resumen final.

| Hito                                | Secciones de `docs/spec.md`                                                                               | `docs/open_questions.md`    | Bloqueado por                                                |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------- | --------------------------- | ------------------------------------------------------------ |
| M0 Cimientos                        | 4.5, 11, 12 (Hito 0), 17, 20.1                                                                            | Q-005 a Q-008               | -                                                            |
| M1 API de reservas                  | 5.4, 6.1, 6.4, 7.1, 12 (Hito 1), Anexo A                                                                  | Q-001 a Q-004               | -                                                            |
| M2 Corpus y RAG                     | 4.4, 5.1 (embeddings), 5.2, 6.1 a 6.3, 8.5 (capa de documentos), 12 (Hito 2)                              | Q-004, Q-010                | -                                                            |
| M3 LLM y chat                       | 4.1, 4.2, 5.1, 5.2, 5.8, 7.2, 8.1, 8.2, 11 (variables y política IAM), 12 (Hito 0, T0.3), 12 (Hito 3), 18 | Q-009, Q-010, Q-012         | Ticket #5 "Modelo, región y perfil para el agente y el juez" |
| M4 Herramientas y derivación        | 7.1 (como cliente), 7.3, 8.3, 8.4, 12 (Hito 4)                                                            | Q-003, Q-012                | -                                                            |
| M5 n8n                              | 4.3, 7.3, 9, 12 (Hito 5)                                                                                  | Q-007, Q-011                | -                                                            |
| M6 Web, guardrails y observabilidad | 5.6, 5.8, 8.5, 12 (Hito 6)                                                                                | Q-009                       | -                                                            |
| M7 Evaluación                       | 10, 12 (Hito 7), 14 (R5, R6, R12)                                                                         | Q-001 a Q-003, Q-009, Q-012 | Ticket #8 "Casos de evaluación ciegos"                       |
| M8 CI y Docker                      | 4.3, 10.4, 11, 12 (Hito 8), 13                                                                            | Q-007, Q-010, Q-011         | -                                                            |
| M9 Entregables                      | 1, 12 (Hito 9), 15 a 19                                                                                   | todas                       | -                                                            |

## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues (fernandez-cesar13/atlantico-concierge) via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` at the repo root, decisions in `docs/decisions.md`, resolved spec doubts in `docs/open_questions.md`. See `docs/agents/domain.md`.
