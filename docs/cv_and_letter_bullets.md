# Frases para el CV y la carta

Basado en la sección 16 de `docs/spec.md`. Regla: cada frase se usa solo si su prueba existe en el repositorio, y cada frase lleva enlazada esa prueba. Las cifras salen del informe publicado ([`report.md`](../eval/results/20261210T175719Z_v1/report.md), ejecución del 2026-12-10 con `grok-4.7` y el prompt v1) y de [`cost_and_latency.md`](cost_and_latency.md); un test comprueba que cada cifra de este documento aparece en uno de los dos.

**Pendiente de la revisión de César**: confirmar que cada frase es cierta y que el tono encaja. El agente de candidaturas las adapta después a cada oferta.

## Para el CV

- **Atlántico Concierge (asistente de huéspedes con IA, proyecto personal)**: agente con RAG, uso de herramientas y derivación a personas para un hotel ficticio. Python, FastAPI, Chroma, n8n, Docker y GitHub Actions; LLM de Grok (xAI) y OpenAI, con adaptador para AWS Bedrock (Claude). github.com/fernandez-cesar13/atlantico-concierge. Pruebas: [README](../README.md), [proveedores](../services/agent/src/agent/providers), [`docker-compose.yml`](../docker-compose.yml).
- Diseñé un asistente multilingüe (español, inglés y gallego) con RAG sobre la documentación del hotel, que cita sus fuentes y responde "no lo sé" cuando no hay respaldo. Pruebas: [recuperación](../services/agent/src/agent/rag/retriever.py), [citas](../services/agent/src/agent/core/citations.py), [idioma](../services/agent/src/agent/core/language.py), [prompt de sistema](../prompts/v1/system.md).
- Integré una API REST de reservas como herramientas del LLM (disponibilidad, solicitud de reserva, consulta y late check-out) con validación de argumentos y confirmación previa del huésped. Pruebas: [herramientas](../services/agent/src/agent/tools/registry.py), [regla de confirmación](../services/agent/src/agent/tools/confirmation.py), [contrato OpenAPI](openapi_bookings.json), [tests de la confirmación](../services/agent/tests/test_booking_confirmation.py).
- Automaticé con n8n la derivación a recepción y un resumen diario para el gerente, con los workflows versionados como JSON. Pruebas: [`handoff_notify.json`](../n8n/workflows/handoff_notify.json), [`daily_manager_summary.json`](../n8n/workflows/daily_manager_summary.json), [prueba de extremo a extremo](../scripts/e2e_handoff.py).
- Evalué el agente con 50 casos de prueba (10 escritos a ciegas) y publiqué los resultados con sus fallos: 95 % de herramientas con argumentos correctos, 100 % de "no lo sé" correctos en preguntas sin respuesta y un coste medio de 0,0146 USD por conversación; la corrección factual (36 %) y las respuestas inventadas (62 %) quedan por debajo del objetivo, con cada fallo analizado. Pruebas: [dataset](../eval/dataset/cases.jsonl), [informe](../eval/results/20261210T175719Z_v1/report.md), [coste y latencia](cost_and_latency.md), [fallos conocidos (D-028)](decisions.md).
- Dejé el proveedor de LLM intercambiable por configuración (Bedrock, OpenAI, Azure OpenAI y Grok), con adaptador para Azure OpenAI con pruebas de contrato, y una CI con lint, tipos, tests con cobertura, evaluación reducida en replay y búsqueda de secretos. Pruebas: [fábrica de proveedores](../services/agent/src/agent/providers/factory.py), [pruebas de contrato](../services/agent/tests/test_llm_contract.py), [CI](../.github/workflows/ci.yml).

## Para la carta

- "He construido un prototipo con un caso muy parecido a los de vuestro equipo: un asistente de huéspedes con RAG, herramientas y derivación a personas con n8n, y lo he medido con 50 casos de prueba. El repositorio está en mi GitHub." Pruebas: [README](../README.md), [informe de evaluación](../eval/results/20261210T175719Z_v1/report.md). Cuando el vídeo esté publicado y enlazado en el README, se puede añadir "y un vídeo de 2 minutos" ([guion](demo_video_script.md)).
- "En ese proyecto medí cuándo acierta, cuándo se equivoca y cuánto cuesta cada conversación, y publiqué también lo que no funcionaba; es lo que haría con vuestros casos de marketing, operaciones o pricing." Pruebas: [informe con los fallos](../eval/results/20261210T175719Z_v1/report.md), [coste y latencia](cost_and_latency.md), [fallos conocidos (D-028)](decisions.md).

## No incluidas

- "Desplegado en AWS" o "en Azure": Bedrock está bloqueado en la cuenta y nunca se ha llamado en vivo (D-020), y Azure OpenAI solo tiene pruebas de contrato. Se usa "adaptador" en su lugar.
- "Sé que no tengo el grado ni 2 años de experiencia en desarrollo, y por eso prefiero que veáis cómo trabajo." Es una frase personal sin prueba en el repositorio: la valora César con el agente de candidaturas (sección 16 de la especificación).
- Variante corta de la frase de evaluación, si César prefiere no dar cifras por debajo del objetivo: "Evalué el agente con 50 casos de prueba y publiqué los resultados, incluidos los fallos y su análisis." No debe quedarse solo con las cifras buenas.

## Preguntas probables de entrevista

- Por qué Chroma y no pgvector, y cómo migrar: [D-001](decisions.md).
- Cómo evito que invente y qué hago cuando falla, con un fallo real de la evaluación: [D-028](decisions.md), [guardrails de salida](../services/agent/src/agent/guardrails/output.py).
- Qué cambiaría para producción: sección "Next steps" del [README](../README.md).
- Cuánto costaría: [coste y latencia](cost_and_latency.md).
- Qué hace n8n que no haría el código, y cuándo no usarlo: [D-016](decisions.md), [runbook](runbook.md).
