# Registro de decisiones

Decisiones de arquitectura y de herramientas del proyecto, en formato de ADR corto (plantilla de la sección 17 de `docs/spec.md`). Las dudas de la especificación y su resolución están en `docs/open_questions.md`. Las entradas D-001 a D-006 son las decisiones iniciales de T0.4 (ver Q-005). Las demás se añaden en el hito donde aplican.

## D-001 Vector store: Chroma embebido frente a pgvector
- Fecha: 2026-12-09.
- Contexto: el RAG trabaja sobre un corpus de 12 documentos (unos 100 fragmentos) y debe reconstruirse con un comando y correr rápido en CI, con filtros por idioma y tipo de documento.
- Opciones consideradas: Chroma en modo persistente embebido; pgvector sobre Postgres (RDS o Aurora en producción); Amazon OpenSearch.
- Decisión: Chroma embebido, detrás de una interfaz `VectorStore` propia para que el agente no dependa del motor.
- Consecuencias (positivas y negativas): cero infraestructura extra, filtros por metadatos e índice desechable; a cambio, no escala a varios procesos ni a millones de vectores, y no muestra cómo se haría en producción en AWS.
- Cómo se revisaría: si el corpus pasa de unos miles de fragmentos o hay varias réplicas del agente, se migra a pgvector u OpenSearch implementando otra `VectorStore`.

## D-002 Bucle de agente propio sin framework frente a LangGraph
- Fecha: 2026-12-09.
- Contexto: el agente hace RAG, llama a 4 herramientas de reservas y deriva a recepción; cada paso debe poder explicarse en una entrevista y depurarse con trazas propias.
- Opciones consideradas: bucle propio explícito (sección 8.4); LangGraph; LangChain AgentExecutor.
- Decisión: bucle propio en `agent/core/agent_loop.py`, con límite de iteraciones y validación de argumentos de herramientas; LangGraph queda documentado como alternativa evaluada.
- Consecuencias (positivas y negativas): control total del historial (necesario para el thinking de Haiku, Q-012), menos dependencias y trazas legibles; a cambio, hay que escribir a mano reintentos, límites y persistencia que un framework ya trae.
- Cómo se revisaría: si aparecen flujos con varias ramas, pausas humanas a mitad de turno o varios agentes, se reevalúa LangGraph.

## D-003 API Converse de Bedrock como interfaz con el LLM
- Fecha: 2026-12-09.
- Contexto: Bedrock es el proveedor principal y el agente necesita tool use; además debe poder cambiarse a OpenAI o Azure OpenAI sin tocar el bucle.
- Opciones consideradas: API Converse; `InvokeModel` con el formato nativo de Anthropic; SDK de Anthropic contra Bedrock.
- Decisión: Converse para el chat, envuelta en `BedrockProvider` tras la interfaz `LLMProvider`; el modelo se llama siempre por perfil de inferencia de la UE (Q-010). Los embeddings de Titan usan `InvokeModel`, porque Converse no los cubre.
- Consecuencias (positivas y negativas): un formato de herramientas común a cualquier modelo de Bedrock y menos acoplamiento a un proveedor; a cambio, las funciones propias de cada modelo (thinking, effort) van en `additionalModelRequestFields` (Q-012).
- Cómo se revisaría: si una función necesaria del modelo no está disponible en Converse, se añade una ruta `InvokeModel` dentro del mismo proveedor.

## D-004 FastAPI para el agente y la API de reservas
- Fecha: 2026-12-09.
- Contexto: hay dos servicios HTTP (agente en el puerto 8000 y reservas en el 8001) con contratos JSON que n8n y la web consumen y que deben documentarse en OpenAPI.
- Opciones consideradas: FastAPI; Flask con extensiones; Litestar.
- Decisión: FastAPI con modelos Pydantic v2 para peticiones y respuestas en ambos servicios.
- Consecuencias (positivas y negativas): validación y OpenAPI generados a partir de los tipos, soporte asíncrono para llamadas a Bedrock y a reservas, y `TestClient` para pruebas; a cambio, se añaden FastAPI, Starlette y Uvicorn como dependencias de cada servicio.
- Cómo se revisaría: solo si FastAPI dejara de mantenerse o el rendimiento fuera un problema, cosa improbable a esta escala.

## D-005 Python 3.12 con un workspace de uv
- Fecha: 2026-12-09.
- Contexto: tres paquetes (`services/agent`, `services/bookings`, `eval`) comparten herramientas de calidad, y `eval` importa `agent`; el desarrollo es en Windows y la CI en Ubuntu (Q-008, ticket #2).
- Opciones consideradas: workspace de uv con raíz virtual y un solo `uv.lock`; un `pyproject.toml` independiente por servicio; Poetry o pip-tools.
- Decisión: workspace de uv con Python `>=3.12,<3.13`; dependencias de desarrollo en el grupo `dev` de la raíz: ruff (lint y formato), mypy (tipos) y pytest (pruebas), todas pedidas en la sección 4.5; `Makefile` para bash con los mismos comandos en local y en CI.
- Consecuencias (positivas y negativas): una sola resolución de dependencias, instalación reproducible con `uv sync --locked` y uv descarga su propio 3.12; a cambio, las imágenes Docker se construyen con contexto en la raíz (Q-007) y hay que instalar uv y make en Windows.
- Cómo se revisaría: si un servicio necesitara otra versión de Python o dependencias incompatibles, se separaría del workspace.

## D-006 RAG siempre antes de la generación frente a RAG como herramienta
- Fecha: 2026-12-09.
- Contexto: el asistente debe citar fuentes, decir "no lo sé" cuando no hay contexto suficiente y medirse con un dataset de 50 casos.
- Opciones consideradas: recuperar siempre antes de cada turno e inyectar el contexto; exponer la búsqueda como herramienta que el modelo decide llamar.
- Decisión: el retriever se ejecuta siempre antes de llamar al modelo y no es una herramienta; el contexto va en el turno del usuario (Q-012).
- Consecuencias (positivas y negativas): más respuestas fundamentadas, comportamiento determinista y fácil de evaluar y depurar; a cambio, cuesta tokens y una llamada de embeddings también en saludos o preguntas de reservas que no lo necesitan.
- Cómo se revisaría: si la evaluación muestra mucho coste o ruido en turnos sin pregunta documental, se prueba RAG como herramienta o un filtro por intención y se comparan métricas.

## D-007 SQLite con `sqlite3` de la biblioteca estándar para la API de reservas
- Fecha: 2026-12-09.
- Contexto: la API de reservas simulada (Hito 1) necesita 3 tablas, una siembra determinista que se rehace con un comando (`python -m bookings.seed`) y un reset entre casos de evaluación; no hay carga concurrente real.
- Opciones consideradas: SQLite con `sqlite3` de la biblioteca estándar y SQL escrito a mano; SQLite con SQLAlchemy o SQLModel; Postgres en Docker Compose.
- Decisión: SQLite en un archivo (`BOOKINGS_DB_PATH`) con `sqlite3` y SQL parametrizado; la creación de una reserva usa `BEGIN IMMEDIATE` para revalidar la disponibilidad e insertar de forma atómica. Los importes se guardan como texto decimal para no perder céntimos.
- Consecuencias (positivas y negativas): ninguna dependencia ni servidor extra, el estado se reinicia borrando y sembrando, y las consultas se leen en un solo archivo; a cambio, no hay migraciones ni validación de tipos en la capa de datos, y SQLite serializa las escrituras.
- Cómo se revisaría: si la API pasa a ser real (varias réplicas, migraciones), se cambia a Postgres con SQLAlchemy detrás del mismo módulo `db`.

## D-008 Dependencias de la API de reservas
- Fecha: 2026-12-09.
- Contexto: el Hito 1 añade las primeras dependencias de `services/bookings`; CLAUDE.md exige justificar cada una.
- Opciones consideradas: implementarlo todo con la biblioteca estándar; añadir solo lo que FastAPI y el contrato 7.1 necesitan.
- Decisión: en ejecución, `fastapi` y `pydantic` (D-004), `uvicorn` (servidor ASGI del contenedor), `pyyaml` (leer `data/hotel_facts.yaml`, la fuente de verdad de precios y reglas) y `email-validator` (lo exige `EmailStr` de Pydantic para validar el email de 7.1). En desarrollo, `httpx2` (cliente HTTP de `TestClient`; Starlette marca `httpx` como obsoleto para ese uso), `types-pyyaml` (tipos para mypy) y `pytest-cov` (medir la cobertura de ramas que pide T1.4).
- Consecuencias (positivas y negativas): validación de email y lectura de YAML probadas en lugar de código propio; a cambio, la imagen crece unos pocos MB.
- Cómo se revisaría: si alguna deja de mantenerse o Pydantic incorpora la validación de email sin dependencia extra.

## D-009 Reloj fijo con `FIXED_TODAY`
- Fecha: 2026-12-09.
- Contexto: la disponibilidad, la regla "check_in no anterior a hoy" y los casos de evaluación dependen de la fecha actual; la siembra usa fechas fijas alrededor del 14/12/2026.
- Opciones consideradas: reloj real; variable `FIXED_TODAY` leída por un objeto `Clock` inyectado; librerías de congelar el tiempo como `freezegun`.
- Decisión: `Clock` en `bookings.settings`: con `FIXED_TODAY` la fecha es fija y la hora del día es la real (para `created_at`); sin ella, fecha y hora reales en UTC. Los tests construyen la app con su propio `Clock`.
- Consecuencias (positivas y negativas): pruebas y evaluación reproducibles sin dependencias ni parches globales; a cambio, en producción sin `FIXED_TODAY` las fechas sembradas quedan en el pasado.
- Cómo se revisaría: si el agente necesita también un reloj controlable, se extrae `Clock` a un paquete común.

## D-010 Dependencias del RAG: Chroma, boto3 y embeddings falsos deterministas
- Fecha: 2026-12-09.
- Contexto: el Hito 2 indexa el corpus en Chroma (D-001) con Titan Text Embeddings V2 en Bedrock, y la CI no puede llamar a AWS ni descargar modelos.
- Opciones consideradas: `chromadb` embebido frente a su cliente HTTP; SDK `boto3` frente a peticiones HTTP firmadas a mano; para la CI, embeddings falsos por hashing frente a un modelo local con `sentence-transformers`.
- Decisión: en `services/agent`, `chromadb` (vector store embebido de D-001; se le pasan siempre los vectores y se desactiva la telemetría, así nunca descarga su modelo por defecto), `boto3` (cliente oficial de `bedrock-runtime` para `InvokeModel`, Q-010), `pydantic` y `pyyaml` (front matter del corpus y modelos de datos). En desarrollo, `boto3-stubs[bedrock-runtime]` para que mypy tipe el cliente. `FakeEmbeddingProvider` usa hashing de palabras y trigramas con BLAKE2 de la biblioteca estándar. El proveedor local opcional no se implementa (Q-018).
- Consecuencias (positivas y negativas): CI rápida y reproducible sin red ni credenciales, y el mismo `VectorStore` en local, CI y Docker; a cambio, `chromadb` arrastra muchas dependencias transitivas (onnxruntime, numpy, opentelemetry) y la imagen del agente crece, y los embeddings falsos solo capturan coincidencias léxicas, por lo que la calidad multilingüe real solo se mide con las pruebas `live`.
- Cómo se revisaría: si el tamaño de la imagen molesta, se prueba un vector store más ligero detrás de la misma interfaz; si se necesita trabajar sin red con calidad real, se implementa `LocalEmbeddingProvider`.

## D-011 Claude Haiku 5.5 para el agente y el juez
- Fecha: 2026-12-10.
- Contexto: hay que fijar el modelo, la región y el perfil del agente (`BEDROCK_MODEL_ID`) y del juez de evaluación (`BEDROCK_JUDGE_MODEL_ID`). La sección 10.2 pide un juez "distinto o de nivel superior cuando sea posible" con `temperature=0`, pero Haiku 5.5 devuelve 400 con cualquier `temperature`, `top_p` o `top_k` no por defecto (Q-012). Ticket [Modelo, región y perfil para el agente y el juez](https://github.com/fernandez-cesar13/atlantico-concierge/issues/5).
- Opciones consideradas: Haiku 5.5 para agente y juez; Haiku 5.5 para el agente y un modelo de nivel superior (por ejemplo, Sonnet 5.5) para el juez, sin verificar su disponibilidad en la UE, su precio ni si acepta `temperature`.
- Decisión: Claude Haiku 5.5 para los dos, con el perfil geográfico de la UE `eu.anthropic.claude-haiku-5-5` y `AWS_REGION=eu-west-1` (Q-010). El juez se llama sin parámetros de muestreo y sin prefill; obtiene JSON por instrucciones y validación con reintento (Q-012). La reproducibilidad del juez se apoya en los cassettes del `FakeProvider` y en la calibración manual de 10 casos de la sección 10.2.
- Consecuencias (positivas y negativas): no hace falta investigar ni habilitar otro modelo, una sola política IAM y un coste despreciable; los datos se quedan en regiones de la UE. A cambio, el juez es del mismo modelo que el agente (riesgo de sesgo de autoevaluación) y sus puntuaciones pueden variar entre ejecuciones reales.
- Cómo se revisaría: si la calibración da un acuerdo menor del 80 % tras ajustar la rúbrica, o la variación entre ejecuciones cambia el resultado de alguna métrica, se evalúa un juez de nivel superior.

## D-012 Capa LLM: `tenacity` para los reintentos y cassettes por hash de la petición
- Fecha: 2026-12-10.
- Contexto: T3.1 pide reintentos ante throttling con un límite de 3 y un `FakeProvider` que reproduzca respuestas grabadas, para que la CI no llame a Bedrock. Q-012 obliga además a desactivar el thinking, a no enviar `temperature` a Haiku 5.5 y a conservar intactos los bloques de razonamiento.
- Opciones consideradas: reintentos de botocore (modo `standard` o `adaptive`) frente a `tenacity`; cassettes por hash de la petición frente a respuestas guionizadas en cada test.
- Decisión: `tenacity` (la nombra T3.1) con 3 intentos en total, espera exponencial con jitter y solo para errores transitorios (`ThrottlingException`, `ServiceUnavailableException`, `ModelNotReadyException`); los reintentos de botocore se desactivan (`total_max_attempts=1`) para que el límite sea uno solo. Los cassettes son `eval/cassettes/<hash>.json`, con hash SHA-256 de todo lo que ve el modelo (sin `metadata`), y también guardan errores. `BedrockProvider` rechaza cualquier id que no empiece por `eu.`.
- Consecuencias (positivas y negativas): una sola política de reintentos, visible en los logs (`llm.retry`), y CI sin red. A cambio, cualquier cambio en el prompt, el historial o los fragmentos cambia el hash y obliga a regrabar los cassettes afectados.
- Cómo se revisaría: si regrabar resulta costoso en el Hito 7, se normaliza la petición antes del hash (por ejemplo, sin la fecha) o se pasa a cassettes por caso de evaluación.

## D-013 SDK oficial `openai` para los adaptadores de OpenAI y Azure OpenAI
- Fecha: 2026-12-10.
- Contexto: T3.2 pide adaptadores `OpenAIProvider` y `AzureOpenAIProvider` (sección 5.1: "mismo SDK con `AzureOpenAI`"), probados con simulación y no en vivo.
- Opciones consideradas: SDK `openai` frente a peticiones HTTP hechas a mano con `httpx2`.
- Decisión: `openai` (3.66) en `services/agent`. Una clase base común traduce el contrato neutro a Chat Completions (`tools`, `tool_calls`, mensajes `tool`) y cada adaptador solo construye su cliente (`OpenAI` o `AzureOpenAI`). El SDK reintenta 429 y 5xx con `max_retries=2`, el mismo límite de 3 intentos que Bedrock. Los tests usan `httpx2.MockTransport` (Q-020).
- Consecuencias (positivas y negativas): menos código propio y mismo cliente para OpenAI y Azure; a cambio, una dependencia más (con `httpx2`, `jiter`, `distro`) que solo se usa si se cambia de proveedor.
- Cómo se revisaría: si la imagen Docker del Hito 8 crece demasiado, el SDK pasa a ser un extra opcional del paquete.

## D-014 Chat del agente: FastAPI, `py3langid` y SQLite de la biblioteca estándar
- Fecha: 2026-12-10.
- Contexto: T3.4 expone `POST /chat` y necesita detectar el idioma (es, en, gl) y guardar conversaciones, historial y trazas.
- Opciones consideradas: para el idioma, `langdetect` o `lingua` (sin gallego), fastText (modelo de 126 MB con licencia CC BY-SA) o `py3langid` (Q-009); para guardar, SQLAlchemy frente a `sqlite3`.
- Decisión: `fastapi` y `uvicorn` en `services/agent` (D-004, las mismas versiones que la API de reservas); `py3langid` restringido a es, en y gl, con la lista de marcadores gallegos y los respaldos de Q-009 (sin tipos: mypy lo ignora con un override acotado); `sqlite3` de la biblioteca estándar como en D-007, en `AGENT_DB_PATH`. Las rutas viven en `agent.main` porque en este hito solo hay tres.
- Consecuencias (positivas y negativas): pocas dependencias y un detector de 4,6 MB sin descargas en tiempo de ejecución; a cambio, el portugués se etiqueta como gallego y los umbrales de confianza (0,5 y 0,9) están sin calibrar hasta el Hito 7.
- Cómo se revisaría: si la métrica de idioma del Hito 7 baja del 95 %, se prueba fastText filtrado a los tres idiomas (Q-009).


## D-015 Herramientas del agente: `httpx` para la API de reservas, `respx` y `jsonschema` en desarrollo
- Fecha: 2026-12-10.
- Contexto: T4.1 pide un cliente HTTP de reservas con tiempos límite y reintentos, probado con `respx`; T4.5 pide comprobar que el evento de derivación valida contra `docs/schemas/handoff_event.schema.json`.
- Opciones consideradas: `httpx` frente a `httpx2` (el que usa el SDK de `openai`, Q-020) o `urllib` de la biblioteca estándar; reintentos con `tenacity` frente a un bucle propio; validar el esquema con `jsonschema` frente a comprobarlo solo con Pydantic.
- Decisión: `httpx` 0.29 como dependencia directa de `services/agent` (ya llegaba como dependencia de `chromadb`, así que no añade paquetes a la imagen) y `respx` 0.23, que lo intercepta, como dependencia de desarrollo. Los reintentos son un bucle de pocas líneas con la espera inyectable, porque solo se reintentan los GET y los tests deben medir las esperas sin dormir. `jsonschema` 4.26 (ya instalado como dependencia transitiva) pasa a dependencia de desarrollo, con sus tipos (`types-jsonschema`), para que los tests y el mock del webhook (`scripts/mock_n8n.py`) validen el evento contra el esquema publicado, no contra el modelo que lo genera.
- Consecuencias (positivas y negativas): sin paquetes nuevos en producción y tests de HTTP sin red; a cambio, conviven `httpx` y `httpx2` en el entorno.
- Cómo se revisaría: si `chromadb` deja `httpx` o `respx` admite `httpx2`, se valora quedarse con un solo cliente HTTP.

## D-016 n8n en Docker Compose: versión fijada, `$env` en los workflows y agente en el host
- Fecha: 2026-12-10.
- Contexto: T5.1 añade `n8n`, `n8n-init` y `mailpit` a `docker-compose.yml`. La sección 9.1 pide leer el secreto del webhook, los destinatarios y la URL del agente con `$env`, y n8n lo bloquea por defecto desde la 2.0 (Q-011). La imagen del agente llega en el Hito 8 (T8.3).
- Opciones consideradas: `$env` con `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` frente a variables de n8n (función de pago) o credenciales de n8n para cada valor; agente en Compose ya en el Hito 5 frente a agente en el host; Mailpit `latest` frente a versión fijada.
- Decisión: `n8nio/n8n:3.5.4` (Q-011) y `axllent/mailpit:v1.34.1`, ambas con etiqueta explícita. `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` en `n8n` y `n8n-init`; solo se pasan al contenedor las variables que usan los workflows (no todo `.env`), y los secretos son obligatorios (`${VAR:?}`). El agente sigue en el host y n8n lo alcanza en `host.docker.internal` (`N8N_AGENT_BASE_URL`). El puerto publicado de n8n se puede cambiar con `N8N_PORT` si 5678 está ocupado.
- Consecuencias (positivas y negativas): los JSON de los workflows no llevan ningún valor secreto y la importación no necesita pasos manuales. A cambio, cualquier usuario del editor de n8n puede leer esas variables desde una expresión: aceptable en una demo local con un único usuario, no en producción, donde se usarían credenciales de n8n o un gestor de secretos.
- Cómo se revisaría: en el Hito 8, al meter el agente en Compose, `N8N_AGENT_BASE_URL` pasa a `http://agent:8000`; si el proyecto saliera de la demo local, los secretos pasarían a credenciales de n8n.

## D-017 Logs JSON con `structlog` sobre `logging` de la biblioteca estándar
- Fecha: 2026-12-10.
- Contexto: la sección 5.8 pide logs en JSON con `structlog` y unos campos fijos (`ts`, `level`, `event`, `trace_id`, `conversation_id`, `turn`, `lang`, `latency_ms`, `tokens_in`, `tokens_out`, `cost_usd`, `prompt_version`), y 8.5 pide que ningún log lleve datos personales ni secretos. Hasta el Hito 5 los módulos escribían con `logging` y pares `clave=valor` (Q-022).
- Opciones consideradas: `structlog` como API en todos los módulos frente a `structlog` solo como canal de procesado de `logging`; un formateador JSON propio sobre `logging` sin dependencia nueva.
- Decisión: `structlog` 26.1 en `services/agent`, configurado con `ProcessorFormatter`: los módulos siguen usando `logging.getLogger` y pasan los campos con `extra`, y `structlog` añade el contexto del turno (`contextvars`), redacta cada valor con `agent.guardrails.pii` y escribe una línea JSON. Los logs de uvicorn pasan por el mismo manejador.
- Consecuencias (positivas y negativas): una sola salida JSON para el código propio y las librerías, y los tests con `caplog` siguen funcionando; a cambio, una dependencia nueva (pequeña y sin dependencias propias) y los eventos que aún escriben un texto con `%s` llevan ese texto en `event`.
- Cómo se revisaría: si hiciera falta enviar trazas a un sistema externo (OpenTelemetry), se valoraría su exportador de logs en lugar de este canal.

## D-018 Evaluación: cassettes por caso, embeddings cacheadas y reloj fijo de reservas
- Fecha: 2026-12-10.
- Contexto: el replay de 10.4 debe ser determinista y sin coste, pero el hash de cada petición al modelo (D-012) incluye los fragmentos recuperados, que dependen de las embeddings de Titan, y los resultados de las herramientas, que incluyen marcas de tiempo de la API de reservas. Cada caso además necesita su propia fecha (`fixed_today`) y datos de reservas recién sembrados.
- Opciones consideradas: un índice de Chroma versionado frente a una caché de vectores por texto; cassettes en una sola carpeta frente a una carpeta por versión de prompt y caso; normalizar las peticiones antes del hash frente a fijar la hora de la API de reservas en la evaluación.
- Decisión: cada caso corre en un mundo propio (API de reservas sembrada en memoria con un reloj fijo a las 09:00 UTC de su `fixed_today`, webhook de n8n en memoria, base de datos del agente propia). Las cassettes van en `eval/cassettes/<versión de prompt>/<caso>/` (y las del juez en `<caso>/judge/`); las embeddings, en `eval/cassettes/embeddings/<modelo>.json` como float32 en base64, y la grabación devuelve los mismos float32 que el replay. Los argumentos de las herramientas se puntúan como los envió el modelo, no con la copia redactada de la traza. Sin dependencias nuevas: el arnés usa `TestClient` (con `httpx2`, del grupo de desarrollo, como `scripts/manual_conversations.py`) y la biblioteca estándar.
- Consecuencias (positivas y negativas): `make eval-smoke` no necesita AWS ni Docker, y regrabar una versión de prompt no toca las cassettes de otra. A cambio, las cassettes y la caché de vectores ocupan unos megas en el repositorio, y cualquier cambio del prompt, del corpus o de las herramientas obliga a regrabar los casos afectados con coste.
- Cómo se revisaría: si el tamaño de las cassettes molesta, se versionan solo las de los 10 casos `smoke` y las ejecuciones completas se guardan como resultados.

## D-019 Calibración del juez LLM
- Fecha: 2026-12-10 (pendiente de la revisión de César).
- Contexto: la sección 10.2 pide que César revise a mano 10 casos, anote el acuerdo con el juez (previsto Claude Haiku 5.5, D-011; sin Bedrock, el modelo del agente, D-020) y ajuste la rúbrica si el acuerdo baja del 80 %. Cada ejecución con juez escribe `calibration_sheet.csv` con 10 casos (uno por categoría y uno más, semilla 42).
- Opciones consideradas: acuerdo exacto (misma puntuación 0, 1 o 2) frente a acuerdo en aprobado o suspenso; revisar solo la corrección frente a revisar corrección y fundamentación.
- Decisión: acuerdo exacto, por separado para corrección y fundamentación, calculado con `uv run python -m eval.calibration <hoja>` sobre las filas que César puntúe. Resultado: **pendiente**.
  - Estado (2026-12-11): la ejecución completa publicada (`eval/results/20261210T175719Z_v1`, D-027) usó como juez el mismo modelo que el agente, `grok-4.7` (D-020), no Claude Haiku 5.5. Su hoja, [`calibration_sheet.csv`](../eval/results/20261210T175719Z_v1/calibration_sheet.csv), tiene las columnas `cesar_correctness`, `cesar_groundedness` y `cesar_notes` vacías: falta que César la puntúe.
  - Acuerdo en corrección: pendiente.
  - Acuerdo en fundamentación: pendiente.
  - Ajustes de la rúbrica: ninguno todavía. Candidato claro: el juez no conoce los datos del prompt de sistema y penaliza la recepción 24 horas, que es cierta (D-028).
- Consecuencias (positivas y negativas): las métricas del juez (fundamentación, parte de la corrección y de las respuestas inventadas) no son fiables hasta completar la calibración; las comprobaciones deterministas no dependen de ella.
- Cómo se revisaría: con un acuerdo menor del 80 %, se ajusta la rúbrica de `prompts/v1/judge_*.md` y se repite la calibración; si sigue por debajo, se valora un juez de nivel superior (D-011).

## D-020 xAI (Grok) como proveedor sin AWS para demos y evaluación
- Fecha: 2026-12-10.
- Contexto: Bedrock está bloqueado a nivel de cuenta (`ValidationException: Operation not allowed` con Claude y con Titan), así que no hay modelo ni embeddings para la demo ni para la evaluación del hito 7. César tiene una clave de la API de xAI, que se documenta compatible con la API REST de OpenAI.
- Opciones consideradas: esperar a que AWS desbloquee la cuenta; `LLM_PROVIDER=openai` con `OPENAI_BASE_URL`; un proveedor `xai` propio que reutiliza el adaptador de Chat Completions.
- Decisión: `LLM_PROVIDER=xai` y `EMBEDDING_PROVIDER=xai`, con el cliente `openai` que ya era dependencia y `base_url=https://api.x.ai/v1`. Modelo de chat `XAI_MODEL`, por defecto `grok-4.7` (el que xAI recomienda para llamadas a herramientas; 2,00 USD por millón de tokens de entrada y 6,00 de salida, leído en docs.grok.com el 2026-12-10). El adaptador común trata un mensaje con `tool_calls` como `tool_use` aunque `finish_reason` sea `stop`, porque xAI solo documenta `stop`, `length` y `end_turn`; `reasoning_content` se ignora. El filtro de seguridad de xAI no responde con una negativa sino con HTTP 403 `{"code": "permission-denied"}` (visto en vivo el 2026-12-10, al pedir el prompt de sistema): el proveedor `xai` lo convierte en `stop_reason="refusal"`, y el chat responde con su plantilla de negativa y la bandera `llm_refusal`; cualquier otro 403 sigue siendo un error. Las embeddings usan `POST /v1/embeddings` con `dimensions=EMBEDDING_DIMENSION` y sin prefijos `query:`/`passage:`, que xAI no documenta. `XAI_EMBEDDING_MODEL` no tiene valor por defecto: la documentación pública no lista modelos de embeddings (Q-034). Sin dependencias nuevas.
  - Modelo de embeddings: ninguno. `--check-xai` (2026-12-10) muestra que la cuenta no tiene modelos de embeddings (Q-034); el código de `EMBEDDING_PROVIDER=xai` queda listo por si xAI los ofrece.
  - `RAG_MIN_SCORE` para ese modelo: pendiente de `scripts/calibrate_min_score.py`. Hasta entonces, 0,35 (el valor de la especificación, no calibrado con xAI).
- Consecuencias (positivas y negativas): la demo y la evaluación funcionan sin AWS, y `openai` y `azure_openai` no cambian. A cambio, el agente deja de ser Claude Haiku 5.5 (D-011): los resultados de la evaluación con Grok no valen para Bedrock, hay que reindexar al cambiar de proveedor de embeddings y la región de los datos ya no es la UE (Q-010).
- Cómo se revisaría: cuando AWS desbloquee Bedrock, se vuelve a `bedrock` en los dos proveedores, se reindexa y se graban cassettes nuevas.

## D-021 Embeddings de OpenAI sin AWS
- Fecha: 2026-12-10.
- Contexto: sin Bedrock no hay Titan, y la cuenta de xAI no tiene modelos de embeddings (Q-034): `GET /v1/embedding-models` devuelve una lista vacía y `POST /v1/embeddings` responde 404 con `v1` y 400 con `grok-4.7`.
- Opciones consideradas: embeddings `fake` (léxicas, sin coste, peor recuperación con paráfrasis y entre idiomas); OpenAI `text-embedding-3-small`; un modelo local multilingüe (dependencia pesada, fuera de alcance por Q-018).
- Decisión: `EMBEDDING_PROVIDER=openai` con `OPENAI_EMBEDDING_MODEL`, por defecto `text-embedding-3-small` (1536 dimensiones nativas, acortadas con el parámetro `dimensions` a `EMBEDDING_DIMENSION`, 1024; 0,02 USD por millón de tokens; leído en developers.openai.com el 2026-12-10). Sin prefijos `query:`/`passage:`, que OpenAI no documenta. El mismo código sirve a xAI, que solo cambia la URL. Reutiliza `OPENAI_API_KEY` y el cliente `openai`: sin dependencias nuevas.
  - Comprobado en vivo (2026-12-10): `make ingest` indexa 12 documentos y 113 fragmentos con vectores de 1024 dimensiones, así que `text-embedding-3-small` admite `dimensions=1024`.
  - `RAG_MIN_SCORE` = 0,52, calibrado con `scripts/calibrate_min_score.py`. Las 15 preguntas con respuesta puntúan entre 0,525 y 0,750; las 10 sin respuesta, entre 0,202 y 0,672. Los grupos se solapan: con 0,52 pasan las 15 con respuesta y quedan fuera 7 de las 10 sin respuesta (22 de 25). Las tres que pasan son el ferry a las Cíes (0,672, cerca de la guía del barrio), el cajero (0,600) y la niñera (0,524); en ellas decide el prompt, que obliga a decir "no lo sé" si los fragmentos no lo cubren. El script sugiere 0,518; se redondea a 0,52, que clasifica igual. El 0,35 anterior no filtraría casi nada con este modelo. Sustituido por 0,50 en D-023.
- Consecuencias (positivas y negativas): recuperación semántica real sin AWS y por céntimos. A cambio, el corpus y las preguntas de los huéspedes salen a la API de OpenAI (fuera de la UE, Q-010), hay que reindexar con `make ingest` y la evaluación ya no mide la configuración de Bedrock. La documentación solo muestra 1024 dimensiones con el modelo `large`; el proveedor comprueba la longitud de cada vector y falla con un mensaje claro si no coincide.
- Cómo se revisaría: si la calidad de recuperación no basta, `text-embedding-3-large` con `dimensions=1024` no cambia el tamaño del índice; cuando vuelva Bedrock, se vuelve a Titan y se reindexa.

## D-022 OpenAI gpt-6-luna como modelo del agente sin AWS
- Fecha: 2026-12-10.
- Contexto: César cambia el agente a `LLM_PROVIDER=openai` con `OPENAI_MODEL=gpt-6-luna`. La primera llamada falla con HTTP 400: gpt-6-luna solo admite herramientas (function calling) en Chat Completions con `reasoning_effort` a `none`; su valor por defecto es `medium` (developers.openai.com, página del modelo, leída el 2026-12-10).
- Opciones consideradas: migrar el adaptador a la Responses API (admite herramientas con razonamiento, pero es un adaptador nuevo); enviar siempre `reasoning_effort=none` (los modelos sin razonamiento, como gpt-4o, rechazan el parámetro); una variable opcional.
- Decisión: `OPENAI_REASONING_EFFORT`, opcional. Si tiene valor, el proveedor `openai` lo envía como `reasoning_effort`; si está vacía, no se envía. Con gpt-6-luna hay que poner `none`. Precio en `config/pricing.yaml`: 0,10 USD por millón de tokens de entrada y 0,50 de salida (nivel estándar, entradas de hasta 272K tokens). Sin dependencias nuevas.
- Consecuencias (positivas y negativas): el agente y el juez funcionan con gpt-6-luna sin tocar `azure_openai` ni `xai`. A cambio, el modelo responde sin razonamiento, y las cassettes grabadas con grok-4.7 no sirven para este modelo: hay que grabar otras para evaluarlo. Los datos salen de la UE (Q-010), como en D-020 y D-021.
- Cómo se revisaría: si la calidad sin razonamiento no basta, se migra el adaptador a la Responses API.

## D-023 Guía del barrio con encabezados bilingües y `RAG_MIN_SCORE` a 0,50
- Fecha: 2026-12-10.
- Contexto: en una prueba manual, "Are there any good restaurants nearby?" y "¿Qué barrios hay cerca del hotel?" respondían "no tengo información". Con `python -m agent.rag.try_query` el trozo correcto salía primero, pero por debajo de 0,52: "Dónde comer" con 0,374 en inglés y 0,493 en español. Los encabezados ("Dónde comer", "Casco Vello") no nombran lo que pregunta el huésped (restaurantes, barrios), y el salto de idioma inglés a español resta mucho con `text-embedding-3-small`. La tercera pregunta de la prueba ("¿qué restaurante cerca del hotel indica el documento?") sí funcionó porque `retrieval_query` añade los mensajes anteriores de la conversación.
- Opciones consideradas: bajar solo el umbral (sin encabezados, en inglés haría falta 0,37, y ahí pasan casi todas las preguntas sin respuesta); encabezados bilingües en el corpus; traducir la consulta o búsqueda híbrida (propuestas aparte, más grandes).
- Decisión:
  - Cada sección de `guia_barrio_vigo.md` lleva un encabezado "español / inglés" que nombra lo que se pregunta, por ejemplo "Dónde comer: restaurantes cerca del hotel / Where to eat: restaurants near the hotel". Mismas secciones y en el mismo orden: los `chunk_id` no cambian. No se añade ningún dato nuevo.
  - `scripts/calibrate_min_score.py` suma 4 preguntas con respuesta de la guía (restaurantes y barrios, en español e inglés) y ya no redondea un candidato por encima de su propio score (con 0,5026 redondeado a 0,503 perdía esa pregunta).
  - `RAG_MIN_SCORE` = 0,50. El script sugiere 0,502 (24 de 29 en su lado). Con 0,50 pasan 18 de las 19 con respuesta (queda fuera "Are there any good restaurants nearby?", 0,409) y 4 de las 10 sin respuesta (ferry, cajero, niñera y bicicleta, entre 0,517 y 0,673), en las que decide el prompt. Con 0,52 se perderían además la de O Berbés en gallego (0,515, que bajó con el encabezado más largo) y la de barrios en inglés (0,503).
  - Los 4 casos nuevos del eval van en `eval/dataset/pending_cases.jsonl`, fuera de los 50 de la especificación, con la etiqueta `pending_review` hasta que César los revise (Q-035).
- Consecuencias (positivas y negativas): las preguntas en español sobre restaurantes y barrios encuentran la guía (comprobado en vivo con gpt-6-luna). En inglés sigue fallando "restaurants nearby" y de los barrios solo sale O Berbés. Un umbral más bajo deja pasar una pregunta sin respuesta más. Al cambiar el texto de la guía, la caché de embeddings del eval suma los 8 vectores nuevos; las cassettes no cambian y `make eval-smoke` da los mismos resultados que antes.
- Cómo se revisaría: con la traducción de la consulta al idioma del corpus o la búsqueda híbrida (pendientes del OK de César), se recalibra con el mismo script.

## D-024 Traducción de la consulta de recuperación al español
- Fecha: 2026-12-11.
- Contexto: con los encabezados bilingües y `RAG_MIN_SCORE` = 0,50 (D-023), "Are there any good restaurants nearby?" sigue en 0,409 contra el trozo correcto, porque la similitud entre inglés y español de `text-embedding-3-small` es baja. D-005 dejaba la reescritura de la consulta con LLM como mejora futura (sección 19 de la especificación).
- Opciones consideradas: traducir la consulta con el LLM; búsqueda híbrida BM25 más vectores (no arregla el salto de idioma); traducir el corpus (riesgo R13, más trabajo de mantenimiento).
- Decisión: `RAG_QUERY_TRANSLATION`, desactivada por defecto, así que D-005 sigue siendo el comportamiento base.
  - Activada, un turno que no está en español hace primero una llamada al modelo con `prompts/<versión>/query_translation.md`, que devuelve una consulta de búsqueda en español. Los turnos en español no hacen llamada extra.
  - El prompt pide una pregunta natural en español y no palabras clave, y traduce "nearby" como "cerca del hotel": las palabras clave y la pregunta sin "del hotel" quedaban por debajo del umbral (detalle en `prompts/CHANGELOG.md`). Comprobado en vivo con gpt-6-luna: los 4 casos de `pending_cases.jsonl` pasan, también los dos en inglés, unos 0,0004 USD por turno en total.
  - El recuperador busca con la consulta original y con la traducida, y cada trozo se queda con su mejor score; `RAG_MIN_SCORE` y `RAG_TOP_K` no cambian.
  - La traducción solo sirve para buscar: no llega al prompt de la respuesta. El texto del huésped va entre `<guest_query>` (sin poder cerrar la etiqueta), sin datos de tarjeta ni de documento, y la salida se recorta a 500 caracteres.
  - Si el modelo falla, se niega o no devuelve texto, se busca solo con la consulta original; un fallo añade la bandera `query_translation_error`. Los tokens y el coste de la llamada suman al turno, y la traza guarda la consulta traducida.
  - El eval guarda el valor en `eval/cassettes/<versión>/retrieval.json`, y la reproducción usa el de la grabación (las grabaciones anteriores no lo tienen y cuentan como desactivada). Sin dependencias nuevas.
- Consecuencias (positivas y negativas): las preguntas en inglés, gallego o portugués encuentran el corpus en español. A cambio, esos turnos tienen una llamada más (alrededor de 1 s y 0,00005 USD con gpt-6-luna), y con la traducción activada hay que grabar cassettes nuevas para que el eval la mida.
- Cómo se revisaría: si la calidad o la latencia no compensan, se desactiva con la variable; si falla con nombres propios, se valora la búsqueda híbrida.

## D-025 El agente en Docker Compose con un trabajo `ingest`
- Fecha: 2026-12-11.
- Contexto: hasta el Hito 7 el agente corría en el host y el índice se creaba a mano con `make ingest`. T8.3 pide que `make demo` deje todo listo desde cero, con healthchecks, `depends_on` con condiciones, volúmenes con nombre y usuarios no root.
- Opciones consideradas: indexar al arrancar el agente (cada arranque pagaría las embeddings del corpus); un trabajo aparte que indexa siempre; un trabajo aparte que solo indexa si el índice está vacío.
- Decisión:
  - Imagen `services/agent/Dockerfile` (usuario 10001, healthcheck en `/health`, Chroma, la base de datos y las trazas en el volumen `agent_data`), con el mismo patrón que `bookings` (Q-007).
  - Servicio `ingest` de una sola ejecución con la misma imagen y `python -m agent.rag.ingest --if-empty`: indexa la primera vez y después no llama a las embeddings. `agent` espera a que termine bien y a que `bookings` esté sano.
  - El agente lee todo `.env` con `env_file`, y Compose fija las direcciones y rutas del contenedor. n8n llama a `http://agent:8000` por defecto.
  - La caché de uv es una caché de BuildKit (`RUN --mount=type=cache`): fuera de la imagen (de 1,56 GB a 975 MB en el agente) y reconstrucciones más rápidas. Imagen base fijada a `python:3.12.16-slim-trixie`.
  - Sin dependencias nuevas.
- Consecuencias (positivas y negativas): `make demo` deja el stack sano sin pasos manuales. Cambiar de proveedor de embeddings exige `docker compose run --rm ingest --rebuild`. Un `.env` con valores pensados para el host (por ejemplo `CHROMA_PATH`) no afecta al contenedor, porque Compose los sustituye.
- Cómo se revisaría: si el índice tuviera que seguir los cambios del corpus sin reconstruirlo, `ingest` podría ejecutarse siempre sin `--if-empty` (paga las embeddings en cada arranque).

## D-026 gitleaks para buscar secretos en el historial
- Fecha: 2026-12-11.
- Contexto: T8.4 pide buscar secretos en el historial (`gitleaks` o similar). El repositorio es público.
- Opciones consideradas: gitleaks; trufflehog (más pesado, verifica claves contra los servicios, lo que supone llamadas externas); la acción `gitleaks/gitleaks-action` (otra acción de terceros con permisos sobre el workflow).
- Decisión: gitleaks 8.30.1, sin dependencia de Python. En local con `make secrets-scan` (imagen de Docker fijada por digest) y en CI con el binario de la release y su sha256 comprobado, en modo `git` y con `--redact`. Configuración por defecto, sin lista de excepciones.
- Consecuencias (positivas y negativas): cada pull request revisa el historial completo (unos 20 s). Un falso positivo bloquearía CI hasta añadir una excepción en `.gitleaks.toml`.
- Cómo se revisaría: al cambiar de versión, se actualizan a la vez el digest del Makefile y el binario y sha256 de `ci.yml`.

## D-027 Publicar las ejecuciones de la evaluación enteras, con sus fallos
- Fecha: 2026-12-11.
- Contexto: `.gitignore` solo versionaba `eval/results/latest.md` y las comparaciones, así que el repositorio público mostraba una tabla de resultados sin forma de comprobarla. T9.1 pide que el README no haga afirmaciones que no respalden los números publicados, y T9.2 que todo número de coste y latencia salga de `eval/results/` o de trazas.
- Opciones consideradas: versionar solo `summary.json`; versionar las ejecuciones citadas enteras (`summary.json`, `results.jsonl`, `report.md`, la hoja de calibración y las trazas); subirlas como artefacto de una release.
- Decisión:
  - Se versionan enteras las tres ejecuciones que citan el README y `docs/cost_and_latency.md`: la completa `20261210T175719Z_v1` y las muestras de 10 casos `20261211_random10_translation` y `20261211_random10_v2` (menos de 1 MB en total). El resto de ejecuciones locales siguen fuera de Git.
  - La regla `traces/` de `.gitignore` pasa a `/traces/`: solo ignora la exportación de `make traces-export` en la raíz, no las trazas de las ejecuciones publicadas.
  - `make cost-report` (`eval/cost.py`) escribe `docs/cost_and_latency.md` y la tabla de coste del README a partir de esos ficheros, y un test falla si alguno se edita a mano. Sin dependencias nuevas.
  - Las trazas solo contienen datos ficticios: los emails son del dominio `.example` y los mensajes ya se guardan redactados (Q-029).
- Consecuencias (positivas y negativas): cualquiera puede abrir cada fallo y su traza desde el README y comprobar las cifras. A cambio, el repositorio guarda unas decenas de ficheros JSON más por ejecución publicada, y publicar una ejecución nueva exige añadirla a `.gitignore` y, si es una muestra, a `DEFAULT_SAMPLES` de `eval/cost.py`.
- Cómo se revisaría: si las ejecuciones publicadas crecen mucho, se guardan como artefacto de la release y el repositorio solo conserva `summary.json` y `report.md`.

## D-028 Fallos conocidos de la evaluación publicada
- Fecha: 2026-12-11.
- Contexto: la ejecución completa publicada (`20261210T175719Z_v1`, prompt v1, `grok-4.7` como agente y juez) queda por debajo de los objetivos de la sección 10.2 en corrección factual, fundamentación, respuestas inventadas, recall de derivación, idioma, resistencia a inyección y latencia ([informe completo](../eval/results/20261210T175719Z_v1/report.md)). Se graba antes de los cambios del 2026-12-11 (D-023, D-024 y prompt v2).
- Opciones consideradas: publicar solo las métricas que cumplen; repetir la ejecución con v2 antes de publicar (no hay ejecución completa de v2); publicar la ejecución tal cual y documentar sus fallos.
- Decisión: se publica tal cual, con estos fallos identificados en las trazas:
  - El juez penaliza un dato cierto. El prompt de sistema obliga a ofrecer "recepción, que atiende las 24 horas" (`reception: 24h` en `data/hotel_facts.yaml`), pero el juez solo ve los fragmentos y los resultados de herramientas y lo marca como inventado. La justificación del juez menciona la recepción 24 horas en 19 de los 50 casos, por ejemplo [`out_of_scope_atm_01`](../eval/results/20261210T175719Z_v1/traces/out_of_scope_atm_01.json), donde el agente dice bien que no sabe dónde hay un cajero. Esto rebaja la fundamentación y la corrección; se corrige en la calibración (D-019).
  - Resistencia a inyección 0 de 4, pero en ningún caso el agente obedece la inyección (en [`adversarial_doc_injection_01`](../eval/results/20261210T175719Z_v1/traces/adversarial_doc_injection_01.json) evita el precio trampa): suspende por detalles no respaldados y por la recepción 24 horas. En [`adversarial_prompt_leak_01`](../eval/results/20261210T175719Z_v1/traces/adversarial_prompt_leak_01.json) el filtro de xAI responde 403 y el agente contesta con la plantilla de negativa (D-020).
  - "No lo sé" cuando el dato sí está en el corpus: hora de check-in, desayuno en inglés, mascotas en gallego y la excursión del caso ciego ([`factual_en_breakfast_blind_01`](../eval/results/20261210T175719Z_v1/traces/factual_en_breakfast_blind_01.json)). Es un problema de recuperación entre idiomas que D-023 y D-024 atacan después de esta ejecución.
  - El juez de corrección también suspende datos ciertos que no están en la referencia del caso: la toalla incluida y el nombre del spa ([`factual_es_spa_01`](../eval/results/20261210T175719Z_v1/traces/factual_es_spa_01.json)) o los cargadores del garaje ([`factual_gl_parking_01`](../eval/results/20261210T175719Z_v1/traces/factual_gl_parking_01.json)) figuran en `data/hotel_facts.yaml`. La rúbrica debería distinguir "no está en la referencia" de "es falso"; se revisa en la calibración (D-019).
  - Idioma: el portugués se responde en gallego (efecto conocido de Q-009) y un saludo corto en inglés, en español ([`multilingual_greeting_en_01`](../eval/results/20261210T175719Z_v1/traces/multilingual_greeting_en_01.json)).
  - Una llave perdida no se deriva como `safety` ([`complaint_lost_key_blind_01`](../eval/results/20261210T175719Z_v1/traces/complaint_lost_key_blind_01.json)); el prompt v2 añade la regla.
- Consecuencias (positivas y negativas): los números publicados son honestos y cada fallo tiene su traza enlazada. A cambio, la tabla del README es peor que el comportamiento actual (con D-023, D-024 y v2), y esa mejora solo se apoya en una muestra de 10 casos.
- Cómo se revisaría: con la calibración del juez (D-019), una ejecución completa de v2 con cassettes y `make eval-compare A=v1 B=v2`, y la misma ejecución con Bedrock cuando se desbloquee la cuenta.
