# Dudas abiertas y resueltas

Contradicciones o ambigüedades encontradas en `docs/spec.md` y cómo se han resuelto. `docs/spec.md` no se modifica: cuando una entrada de este archivo contradice la especificación, manda este archivo.

Formato: identificador, sección de la especificación, problema, decisión y estado.

## Q-001 Temporada del ejemplo de precio

- Sección: 7.1, T1.2 y Anexo A.
- Problema: el Anexo A trata las noches del 20 y 21/12/2026 como temporada media (1,00) y da un total de 318,25 €. Según la tabla 6.1, la temporada baja va del 1 de noviembre al 28 de febrero, salvo del 22 de diciembre al 6 de enero, así que esas noches son de temporada baja (0,90).
- Decisión: manda la tabla 6.1. El total de referencia del test de T1.2 (3 noches STD, `room_only`, del 20 al 23/12/2026) es **299,25 €**: 85,50 + 85,50 + 128,25.
- Estado: resuelta (2026-12-09).

## Q-002 Total de la reserva sembrada HAV-2026-0007

- Sección: 6.4 y 7.1.
- Problema: el ejemplo de `GET /v1/bookings/HAV-2026-0007` (SUP, `bed_and_breakfast`, 2 adultos, del 15 al 18/12/2026) muestra un total de 531,25 €. Ninguna combinación de las reglas de precios da esa cifra.
- Decisión: `seed.py` calcula todos los totales con `pricing.py`, de modo que la siembra y la API siempre coinciden. El 531,25 € es ilustrativo. Según las reglas, el total es 421,50 €: (125 x 0,90 + 28) x 3.
- Estado: resuelta (2026-12-09).

## Q-003 Ventana de late check-out

- Sección: 7.1, `POST /v1/bookings/{booking_id}/late-checkout`.
- Problema: la regla 3 aprueba gratis cualquier hora "hasta 13:00", pero la regla 5 rechaza las horas "antes de las 12:00". No está definido el orden de evaluación.
- Decisión: la ventana válida va de 12:00 a 16:00 y la regla 5 se evalúa antes que la 3. Orden completo:
  1. Reserva no encontrada o apellido incorrecto: 404 `booking_not_found`.
  2. Estado distinto de `confirmed`: 409 `late_checkout_denied`, motivo `booking_not_confirmed`.
  3. Antes de las 12:00 o después de las 16:00: 422 `late_checkout_denied`, motivo `time_not_allowed`.
  4. De 12:00 a 13:00: `approved`, tarifa 0.
  5. De 13:01 a 16:00: `approved` con tarifa de 25 € si la ocupación de ese tipo de habitación esa noche es inferior al 95 %; si no, `denied` con motivo `high_occupancy`.
- Estado: resuelta (2026-12-09).

## Q-004 Fechas de Semana Santa

- Sección: 6.1, multiplicadores de temporada.
- Problema: Semana Santa es temporada alta (1,35), pero la especificación no da sus fechas, que cambian cada año.
- Decisión: se definen rangos explícitos por año en `data/hotel_facts.yaml`, desde el Domingo de Ramos hasta el Domingo de Pascua:
  - 2027: noches del 21 al 28 de marzo.
  - 2028: noches del 9 al 16 de abril.

  Los años que no figuran no tienen recargo de Semana Santa. No se añade ninguna dependencia para calcular la Pascua.
- Estado: resuelta (2026-12-09).

## Q-005 Decisiones iniciales del Hito 0

- Sección: T0.4 y sección 17.
- Problema: T0.4 pide 6 decisiones concretas (Chroma, bucle propio, API Converse, FastAPI, Python 3.12 con uv, RAG antes de generar) en 4 a 8 líneas cada una. La sección 17 enumera otras 10 (D-001 a D-010) con temas distintos y una plantilla de 6 campos.
- Decisión: T0.4 entrega las 6 decisiones de T0.4 como D-001 a D-006. Usan los campos de la plantilla de la sección 17, condensados en 4 a 8 líneas. El resto de temas de la sección 17 (SQLite, Mailpit, reloj fijo, derivación automática, etc.) se añaden en el hito donde aplican.
- Estado: resuelta (2026-12-09).

## Q-006 Nombre de la carpeta raíz

- Sección: 11.
- Problema: la especificación usa `hotel-atlantico-concierge/` y el repositorio real se llama `atlantico-concierge`.
- Decisión: se mantiene el nombre real del repositorio. No afecta al código.
- Estado: resuelta (2026-12-09).

## Q-007 Contexto de construcción de las imágenes Docker

- Sección: 4.3.
- Problema: la tabla 4.3 construye cada servicio con contexto `./services/<servicio>`, pero con un workspace de uv el `uv.lock` vive en la raíz y no es accesible desde ese contexto.
- Decisión: contexto en la raíz del repositorio (`context: .`, `dockerfile: services/<servicio>/Dockerfile`), `uv sync --frozen --package <servicio> --no-dev` dentro de la imagen y `.dockerignore` para no copiar el resto. Detalle en el ticket [Estructura de Python y nivel de exigencia de ruff y mypy](https://github.com/fernandez-cesar13/atlantico-concierge/issues/2).
- Estado: resuelta (2026-12-09).

## Q-008 Estructura de Python, ruff, mypy y make en Windows

- Sección: 4.5, 11 y T0.1.
- Problema: la especificación no fija el detalle del workspace, el conjunto de reglas de ruff ni el modo de mypy, y en la máquina de desarrollo (Windows) no hay `make` ni `uv`.
- Decisión:
  - Workspace de uv único con raíz virtual; miembros `services/agent`, `services/bookings` y `eval` (que depende de `agent`).
  - ruff con `line-length = 100`, reglas `E, W, F, I, UP, B, SIM, RUF, N, S` (`S` desactivada en tests) y `ruff format`.
  - mypy razonable (no `strict`) con `disallow_untyped_defs` y plugin de Pydantic, sobre `services/*/src` y `eval`.
  - Python `>=3.12,<3.13` con `.python-version` 3.12.
  - `uv` y `make` instalados con winget; `Makefile` para Git Bash (`SHELL := bash`, comandos POSIX).

  La decisión D-005 de T0.4 (Python 3.12 con uv) recoge el workspace. Detalle en el ticket [Estructura de Python y nivel de exigencia de ruff y mypy](https://github.com/fernandez-cesar13/atlantico-concierge/issues/2).
- Estado: resuelta (2026-12-09).

## Q-009 Librería de detección de idioma

- Sección: 4.5 y riesgo R3.
- Problema: la especificación propone `langdetect` o `lingua-language-detector`, pero ninguna de las dos reconoce el gallego.
- Decisión: `py3langid` restringido a es, en y gl. Para mensajes muy cortos o con poca confianza se usa, por orden, el idioma del turno anterior, `client_lang_hint` y es; una lista corta de palabras gallegas frecuentes desempata. Efecto conocido: el portugués se detecta como gl, lo que choca con la regla de responder en inglés a otros idiomas; el Hito 7 añade casos en portugués y saludos de una palabra. La dependencia se justifica en `docs/decisions.md` cuando se añada. Detalle en el ticket [Detección de idioma con soporte de gallego](https://github.com/fernandez-cesar13/atlantico-concierge/issues/6) y en `docs/research/deteccion-idioma-gallego.md`.
- Estado: resuelta (2026-12-09).

## Q-010 Acceso a Bedrock, perfil de inferencia y coste

- Sección: Hito 0 (lo que hace César), 5.1, 11 (variables y política IAM) y 18.
- Problema: la especificación pide "activar acceso a modelos" y deja abiertos el id del modelo y la región; sus estimaciones de coste corresponden a un modelo más caro.
- Decisión (hechos verificados; la elección final, Haiku 5.5 para agente y juez, está en D-011 de `docs/decisions.md`):
  - Ya no existe la página de acceso a modelos: el modelo se habilita en la primera llamada vía AWS Marketplace si la identidad tiene `aws-marketplace:Subscribe`, `aws-marketplace:Unsubscribe` y `aws-marketplace:ViewSubscriptions` y la cuenta tiene un método de pago válido. La política IAM mínima debe incluirlos.
  - Claude Haiku 5.5 solo funciona con perfil de inferencia (`eu.anthropic.claude-haiku-5-5`), nunca con el id del modelo a secas; `BedrockProvider` siempre usa el perfil.
  - Titan Text Embeddings V2 (`amazon.titan-embed-text-v2:0`) se llama en la propia región con `InvokeModel`, no con Converse. Evitar eu-central-1 como región principal por su precio.
  - El coste estimado por conversación con Haiku 5.5 ronda 0,2 céntimos, por debajo de la estimación de la sección 18.

  Detalle en el ticket [Modelos de Bedrock disponibles en regiones de la UE](https://github.com/fernandez-cesar13/atlantico-concierge/issues/3) y en `docs/research/bedrock-modelos-ue.md`.
- Estado: resuelta (2026-12-09).

## Q-011 n8n: versión, importación y publicación de workflows

- Sección: 9.1, 9.3 y 9.4.
- Problema: varias instrucciones de la sección 9 están desfasadas respecto a n8n 2.x y 3.x.
- Decisión:
  - Versión fijada: `n8nio/n8n:3.5.4`.
  - Desde 2.0, "activar" se llama "publicar". `import:workflow` deja los workflows sin publicar y el webhook de producción no se registra hasta publicarlos. `update:workflow --all --active=true` ya no existe: `n8n-init` ejecuta `n8n publish:workflow --id=<ID>` por cada workflow.
  - Orden de `n8n-init`: `import:credentials --separate`, `import:workflow --separate` y `publish:workflow` por id. El entrypoint de la imagen ya antepone `n8n`, así que los comandos no lo repiten (o se sobrescribe el entrypoint con un script). `n8n` arranca con `depends_on` sobre `n8n-init` con `condition: service_completed_successfully`.
  - `n8n-init` y `n8n` comparten `N8N_ENCRYPTION_KEY` (o el volumen `/home/node/.n8n`).
  - `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` sigue siendo necesario; leer `$env` en expresiones de IF y Set mejor que en nodos Code.
  - El nodo es "Send Email" (`n8n-nodes-base.emailSend`) con credencial `smtp`; desactivar "Append n8n Attribution".
  - `error_alert` también se publica y cada workflow lo referencia en `settings.errorWorkflow`.
  - Exportar con `--pretty` (o `--backup`); si los nombres de archivo no coinciden con los de 9.3, `make n8n-export` los renombra.

  Detalle en el ticket [Versión de n8n y comandos de importación verificados](https://github.com/fernandez-cesar13/atlantico-concierge/issues/7) y en `docs/research/n8n-version-y-cli.md`.
- Verificado contra el contenedor real (Hito 5, 2026-12-10):
  - La imagen `n8nio/n8n:3.5.4` tiene el digest `sha256:711ef4ab...325da2` de la investigación y el entrypoint `tini -- /docker-entrypoint.sh` (que antepone `n8n`).
  - `import:credentials --separate`, `import:workflow --separate` y `publish:workflow --id=<ID>` funcionan en ese orden. `publish:workflow` responde "A running n8n applies this change shortly"; el webhook de producción responde en cuanto n8n arranca. `n8n list:workflow --active=true` lista los publicados.
  - Los IDs fijos de 16 caracteres alfanuméricos (`handoffNotify001`, `smtpMailpit00001`) se aceptan y reimportar con el mismo ID sobrescribe: la importación es idempotente.
  - `settings.errorWorkflow` con el ID de `error_alert` es el campo correcto: el aviso llega al fallar `handoff_notify`.
  - `$env` funciona en expresiones de IF, Set, HTTP Request y Send Email con `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`. Los nodos Code no leen `$env` (no se ha probado ahí).
  - `export:workflow --backup` nombra cada fichero `<ID>.json` y añade datos de la instancia (`shared` con el id del proyecto, `versionId`, `activeVersionId`, `versionCounter`, `triggerCount`, fechas y `active: true` si está publicado). `make n8n-export` los quita y renombra a `<nombre>.json` (`scripts/n8n_export.py`).
- Resultó distinto:
  - En una base de datos nueva, `import:credentials` falla con "No active encryption key found": en 3.5.4 solo `start`, `webhook` y `worker` crean las claves de cifrado en la tabla `deployment_key`, y `/healthz` responde antes de que existan. `n8n-init` arranca n8n una vez en un puerto interno, espera a "Editor is now accessible", lo para y deja una marca en el volumen (`.atlantico-seeded`) para no repetirlo. Con eso, `down -v` y `make up` dejan los tres workflows publicados sin pasos manuales (unos 75 s la primera vez).
  - El comando de 9.3 `docker compose run --rm n8n-init n8n import:workflow ...` no aplica: `n8n-init` tiene su propio script como entrypoint. Para reimportar se usa `make n8n-import`, que para `n8n`, ejecuta `n8n-init` y lo vuelve a arrancar (evita el problema conocido de los cron).
  - `n8n execute --id=<ID>` dentro del contenedor en marcha falla con "Task Broker's port 5679 is already in use": necesita `N8N_RUNNERS_BROKER_PORT` con otro puerto. Las ejecuciones por CLI (modo `cli`) y manuales no lanzan el workflow de error.
  - En Git Bash, las rutas del contenedor que se pasan a `docker` (`/home/node/...`) se convierten en rutas de Windows; el Makefile exporta `MSYS_NO_PATHCONV=1`.
- Estado: resuelta (2026-12-09); verificada en el Hito 5 (2026-12-10).

## Q-012 Haiku 5.5: thinking, temperatura e historial

- Sección: 5.1 (`LLMRequest`, `ContentBlock`), 8.4 (bucle del agente) y 10.2 (juez con `temperature=0`).
- Problema: la especificación fija `temperature` en todas las peticiones, asume que el historial se puede reconstruir en cada turno y no prevé bloques de razonamiento; Claude Haiku 5.5 no encaja con esas tres suposiciones.
- Decisión (hechos documentados, pendientes de confirmar en el Hito 3; la elección de modelo para el agente y el juez está en D-011 de `docs/decisions.md`):
  - El thinking adaptativo se desactiva con `additionalModelRequestFields={"thinking":{"type":"disabled"},"output_config":{"effort":"medium"}}`, configurable por entorno (`BEDROCK_THINKING`, `BEDROCK_EFFORT`).
  - Haiku 5.5 devuelve 400 con cualquier `temperature`, `top_p` o `top_k` distinto del valor por defecto. `LLMRequest.temperature` pasa a ser opcional (`float | None = None`) y `BedrockProvider` solo lo envía a modelos que lo acepten.
  - El bucle solo amplía el historial, nunca lo reescribe: `system` y herramientas se renderizan una vez por conversación, el contexto RAG va en el nuevo turno del usuario y `ContentBlock` admite un bloque opaco `reasoning` que se devuelve sin tocar.
  - No se admite prefill del asistente: el juez obtiene JSON por instrucciones y validación con reintento.
  - `toolChoice` en `auto`. Existe un nuevo `stop_reason` de rechazo que el bucle debe tratar.

  Detalle en el ticket [Thinking adaptativo de Haiku 5.5 en el bucle de herramientas con Converse](https://github.com/fernandez-cesar13/atlantico-concierge/issues/9) y en `docs/research/thinking-haiku-converse.md`.
- Estado: resuelta (2026-12-09).

## Q-013 Alcance del esqueleto de T0.1

- Sección: 11 y T0.1.
- Problema: T0.1 pide que la estructura "coincida con la sección 11", pero buena parte de esos archivos (`docker-compose.yml`, `Dockerfile`, `data/hotel_facts.yaml`, subpaquetes de `agent`, workflows de n8n, `docs/architecture.md`, etc.) tienen contenido que corresponde a hitos posteriores. Tampoco hay sitio en la sección 11 para pruebas que afectan a todo el repositorio, y los objetivos obligatorios del `Makefile` no tienen aún nada que ejecutar.
- Decisión:
  - T0.1 crea todas las carpetas de la sección 11 (con `.gitkeep` si están vacías), los `pyproject.toml` de los tres miembros y los paquetes `agent` y `bookings` vacíos. Cada archivo con contenido propio se crea en el hito que lo necesita.
  - Las pruebas de aceptación del repositorio (estructura, CI, registro de decisiones) viven en `tests/` en la raíz, incluido en `testpaths` de pytest.
  - Los objetivos del `Makefile` de hitos futuros existen y terminan con código 1 y el mensaje "not implemented yet (milestone MN)". Se añade `make sync` (`uv sync --locked`) y `make format`.
- Estado: resuelta (2026-12-09).

## Q-014 Alcance de mypy en el Hito 0

- Sección: 4.5 y Q-008.
- Problema: Q-008 fija mypy sobre `services/*/src` y `eval` con el plugin de Pydantic, pero en el Hito 0 `eval` no tiene ningún archivo `.py` (mypy falla con "There are no .py[i] files") y Pydantic aún no es dependencia (el plugin no se puede cargar).
- Decisión: en el Hito 0, mypy solo revisa `services/agent/src` y `services/bookings/src`. `eval` se añade a `files` en el Hito 7 y el plugin `pydantic.mypy` cuando Pydantic entre como dependencia (Hito 1). El resto de opciones de Q-008 ya están activas.
- Estado: resuelta (2026-12-09).

## Q-015 Disponibilidad: tipo pedido que no admite al grupo y reservas que ocupan inventario

- Sección: 6.1 y 7.1, `GET /v1/availability`.
- Problema: 7.1 dice "si ninguna opción cumple: 422 `invalid_party`" y "si `room_type` se indica y no hay disponibilidad: 200 con `alternatives`", pero no aclara qué pasa si el tipo pedido no admite al grupo (por ejemplo, STD para 4 adultos) ni qué estados de reserva ocupan habitación. Tampoco dice si el 29 de febrero es temporada baja ("1 nov a 28 feb").
- Decisión:
  - `invalid_party` solo cuando ningún tipo del hotel admite al grupo. Si el tipo pedido no lo admite o está agotado, 200 con `options: []` y `alternatives` con los demás tipos que lo admiten y tienen habitaciones (cada alternativa con su precio).
  - El campo `alternatives` aparece siempre (lista vacía si no aplica).
  - Ocupan inventario las reservas `requested` y `confirmed`; las `cancelled`, no. Así una solicitud pendiente no permite vender dos veces la misma habitación.
  - Las fechas inválidas (`invalid_dates`) se comprueban antes que el grupo (`invalid_party`).
  - Todo febrero es temporada baja, también el 29 en años bisiestos.
- Estado: resuelta (2026-12-09).

## Q-016 Detalles del contrato de reservas no fijados en 7.1

- Sección: 7.1.
- Problema: 7.1 no da el código HTTP de varios errores ni aclara algunos casos límite del contrato.
- Decisión:
  - Códigos HTTP: `invalid_dates`, `invalid_party` y `validation_error` 422; `no_availability` 409 (con `details.alternatives`, la lista de tipos que sí admiten al grupo); `booking_not_found` 404; `unauthorized` 401; `late_checkout_denied` 409 o 422 según Q-003, con el motivo en `details.reason`.
  - `GET /health` no pide `X-API-Key` (lo usan Docker y el agente para comprobar que el servicio está vivo). El resto de rutas, incluido `/v1/_test/reset`, sí.
  - `accepted_cancellation_policy: false` es un `validation_error`. Una solicitud de reserva con un tipo que no admite al grupo es `invalid_party` (no se ofrecen alternativas al crear: el agente ya las obtuvo al consultar disponibilidad).
  - Una `Idempotency-Key` repetida devuelve la respuesta guardada con 200 aunque cambie el cuerpo de la petición.
  - El `booking_id` nuevo continúa la numeración más alta existente con el año de `today` (`HAV-2026-0041` tras la siembra).
  - `created_at` usa la fecha del reloj (`FIXED_TODAY` si existe) y la hora real en UTC.
  - El late check-out mira la ocupación de la noche que empieza el día de salida. Se guarda en la reserva la última decisión (`approved` o `denied`); los rechazos 409 y 422 no se guardan.
  - `/v1/_test/reset` solo existe con `ENV=dev` (por defecto, `ENV` se considera `prod`) y no aparece en OpenAPI, para que `docs/openapi_bookings.json` no dependa del entorno.
- Estado: resuelta (2026-12-09).

## Q-017 Datos del corpus que no están en la tabla 6.1

- Sección: 6.1, 6.2 y T2.1.
- Problema: 6.2 pide documentos con datos que la tabla 6.1 no da (daños en la habitación, menú de ejemplo, alérgenos, número de emergencias, lugares de Vigo con tiempos "inventados y aproximados" y restaurantes inventados), y CLAUDE.md exige que todo dato salga de `data/hotel_facts.yaml`. T2.1 tampoco dice dónde se define la "búsqueda de cadenas" ni qué cifras deben comprobarse.
- Decisión:
  - Se añaden al YAML, marcados como datos del corpus, solo los mínimos: `damages.report_to` (se comunica en recepción, sin importes), `emergencies.phone` (112), `restaurant.allergen_info` y `restaurant.sample_menu` (sin precios), y `neighborhood` (cinco lugares con minutos y modo, y cinco locales ficticios). `restaurant.closed` pasa a "domingos por la noche" para coincidir con el texto.
  - La búsqueda de cadenas vive en `corpus_checks.documents` del propio YAML: cada entrada da la ruta del hecho y el texto literal del documento, y el test comprueba que el texto contiene el valor del hecho (formato español). Todo número, hora o fecha del YAML necesita al menos un check o una entrada justificada en `corpus_checks.exempt` (códigos internos, cortes de año de los rangos de temporada y el umbral de ocupación del 95 %, que el corpus expresa como "sujeto a disponibilidad").
  - Los documentos no dan importes ni condiciones que no estén en el YAML (sin precios de carta, de taxi ni de energía, sin excepciones para mascotas). La descripción genérica de Vigo (barrios, transporte público) no lleva cifras.
- Estado: resuelta (2026-12-09). César debería revisar los datos nuevos del barrio y del menú.

## Q-018 Proveedor de embeddings local

- Sección: 5.1 y T2.2.
- Problema: T2.2 pide "Bedrock Titan V2, local opcional y Fake". El local necesita `sentence-transformers` (con PyTorch, cientos de MB) y descargar un modelo, cosa que la CI no debe hacer.
- Decisión: no se implementa en el Hito 2. `EMBEDDING_PROVIDER=local` es un valor válido, pero la fábrica falla con un mensaje claro. El `FakeEmbeddingProvider` cubre la CI y las pruebas `live` miden la calidad real con Titan.
- Estado: resuelta (2026-12-09). Se puede añadir en el Hito 9 o como extra si hace falta trabajar sin red.

## Q-019 Tamaño de fragmento frente a número de fragmentos

- Sección: 5.2, 6.2 y T2.3.
- Problema: 5.2 fija un tamaño objetivo de 250 a 400 tokens con solape de 40, pero 6.2 pide 12 documentos de 300 a 900 palabras y T2.3 exige entre 80 y 120 fragmentos. Con fragmentos de 250 a 400 tokens el corpus daría unos 30, no 80. Tampoco se dice cómo se cuentan los tokens.
- Decisión: manda el troceado por secciones `##`: cada sección es un fragmento y las secciones no se fusionan; 400 tokens es el máximo a partir del cual una sección se parte por palabras con solape de 40. Los tokens se aproximan como caracteres / 4. Cada fragmento lleva la cabecera "Título > Sección". Resultado actual: 113 fragmentos, mediana de 71 tokens y máximo de 226.
- Estado: resuelta (2026-12-09).

## Q-020 `respx` no intercepta el cliente HTTP de `openai` 3.x

- Sección: T3.2.
- Problema: T3.2 pide probar OpenAI y Azure con `respx`, pero `openai` 3.66 usa `httpx2` y `respx` 0.23 solo intercepta `httpx`: con `respx.mock` activo, la llamada sale a la red y falla con `APIConnectionError`. Hay un paquete `respx2` en PyPI, publicado el 2026-12-06 sin autor ni repositorio declarados, que no conviene añadir sin verificar.
- Decisión: los contract tests de OpenAI y Azure usan `httpx2.MockTransport`, que viene con `httpx2` (ya es dependencia de desarrollo), pasado al SDK con `openai.DefaultHttpx2Client(transport=...)`. Cubre lo mismo que `respx` (rutas, cuerpos y respuestas simuladas) sin dependencias nuevas.
- Estado: resuelta (2026-12-10). Si `respx` publica soporte para `httpx2`, se puede cambiar sin tocar los proveedores.

## Q-021 `{{language}}` en el prompt de sistema frente a un historial que solo se amplía

- Sección: 8.1, 8.2 (punto 2), 8.4 y T3.3.
- Problema: 8.1 pone `{{language}}` y `{{today}}` en `system.md` y 8.4 renderiza el prompt en cada llamada, pero Q-012 exige renderizar `system` una sola vez por conversación y no reescribir el historial. El idioma puede cambiar de un turno a otro.
- Decisión: `system.md` se renderiza una vez, al crear la conversación, con el idioma del primer mensaje y la fecha de ese día, y se guarda con la conversación junto a su `prompt_version`. Los turnos siguientes reutilizan ese texto exacto aunque cambie `active.yaml`. Lo que varía en cada turno va en el mensaje del usuario: `<turn_context>` (idioma del mensaje y `context_status` `OK` o `INSUFFICIENT`), `<documents>` (fragmentos recuperados) y `<guest_message>`. El prompt indica que manda el idioma de `<turn_context>`.
- Estado: resuelta (2026-12-10).

## Q-022 Alcance de T3.4 frente a los guardrails y la observabilidad del Hito 6

- Sección: 4.2, 5.8, 7.2 y T3.4.
- Problema: T3.4 pide guardar trazas, pero 5.8 dice que la traza lleva el mensaje "redactado" y pide `structlog` y `GET /internal/traces/{conversation_id}`, que son del Hito 6. Tampoco se dice qué devuelve `/chat` si el modelo rechaza la petición o el proveedor falla.
- Decisión: en el Hito 3 la traza guarda el mensaje tal cual y los logs usan `logging` de la biblioteca estándar con pares `clave=valor`; la redacción de PII, `structlog`, el endpoint interno y la exportación a `traces/<conversation_id>.jsonl` llegan con el Hito 6. Si el proveedor falla o el modelo rechaza, `/chat` responde 200 con la plantilla de "no lo sé" del idioma del huésped (ofrece recepción) y la bandera `llm_error`, `llm_refusal` o `retrieval_error` (fallo de los embeddings; entonces no se llama al modelo) en la traza. Ese intercambio no entra en el historial del modelo, que sigue alternando usuario y asistente. Un `conversation_id` desconocido da 404; el turno 31 y dos turnos simultáneos de la misma conversación dan 409 (`turn_limit_reached` y `concurrent_turn`), con el formato de error común.
- Estado: resuelta (2026-12-10).


## Q-023 Límite de pasos del bucle: herramientas de la última llamada e historial

- Sección: 8.4 y T4.3.
- Problema: el pseudocódigo de 8.4 ejecuta las herramientas de la cuarta llamada y luego responde con la plantilla de emergencia, de modo que el modelo nunca ve esos resultados (una reserva podría quedar creada sin que nadie lo diga). Además, si el turno acaba sin respuesta del modelo después de usar herramientas, el historial termina en un mensaje de usuario con `tool_result` y el siguiente turno rompería la alternancia que exige Converse.
- Decisión: las herramientas que pide la última llamada permitida no se ejecutan; cada una recibe un `tool_result` de error `step_limit_reached`, para que todo `tool_use` tenga su resultado. Cuando un turno que ya usó herramientas acaba en límite de pasos, error del proveedor o rechazo, el intercambio se guarda y se cierra con un mensaje de asistente que contiene la respuesta que recibió el huésped. Si no se usó ninguna herramienta, el intercambio fallido sigue fuera del historial (Q-022). La derivación de emergencia usa la categoría `other` y urgencia `medium`.
- Estado: resuelta (2026-12-10).

## Q-024 Regla de confirmación antes de `create_booking_request`

- Sección: 8.3 (validaciones del lado servidor) y T4.4.
- Problema: 8.3 pide "un mensaje de usuario posterior a la última cotización que contenga una confirmación afirmativa", sin decir qué cuenta como cotización ni qué pasa si después del "sí" el huésped se echa atrás.
- Decisión: cuenta como cotización un `check_availability` sin error para las mismas fechas, adultos y niños que la reserva (si el huésped cambió de fechas, hace falta cotizar de nuevo). Decide el último mensaje del huésped posterior a esa cotización: debe contener una palabra o frase afirmativa (es, en, gl: "sí", "vale", "confirmo", "de acuerdo", "yes", "go ahead", "de acordo"...) y ninguna negación ("no", "non", "not", "espera", "cancela"...). Un "sí" escrito antes de la cotización no vale. Los errores son `cancellation_policy_not_accepted`, `quote_required` y `confirmation_required`. La regla es conservadora: un "sí, no hay problema" se rechaza y el modelo vuelve a pedir la confirmación.
- Estado: resuelta (2026-12-10).

## Q-025 Reintentos del webhook de derivación, outbox y contacto del huésped

- Sección: 7.3, 8.4 y T4.5.
- Problema: 7.3 dice "3 intentos con backoff exponencial (1 s, 3 s, 9 s)", tres esperas para tres intentos, y no define cómo se guarda el `outbox`. Tampoco dice cómo garantizar que `guest_contact` "solo incluye lo que el huésped dio voluntariamente".
- Decisión:
  - 3 intentos en total dentro del turno, con esperas de 1 s y 3 s entre ellos (la de 9 s solo se usaría con un cuarto intento). Así el huésped espera como mucho unos 4 s más los tiempos límite (5 s por intento) si n8n está caído.
  - Outbox transaccional: el caso (`handoffs`) y su evento (`outbox`) se guardan en la misma transacción antes de enviarlo. Si los 3 intentos fallan, `n8n_status = failed` y `next_attempt_at` = ahora + 60 s; un hilo del servicio (`OUTBOX_INTERVAL_S`, 60 s) hace un intento por evento pendiente en cada pasada hasta que el webhook responde 2xx. Un 4xx (por ejemplo, secreto incorrecto) también queda pendiente.
  - Los tickets son correlativos (`HO-000001`). Si la conversación ya tiene una derivación de esa categoría, se devuelve el mismo ticket con `duplicate: true` y no se envía otro evento.
  - `guest_contact`: el email, el teléfono (por sus dígitos), la habitación y cada palabra del nombre deben aparecer en los mensajes del huésped; si no, ese campo va a `null`. `last_messages` son los 6 últimos textos con emails y teléfonos (9 dígitos o más) sustituidos por `[EMAIL]` y `[PHONE]`.
  - Hasta el Hito 5, el webhook es un mock: `respx` en los tests y `scripts/mock_n8n.py` en las pruebas manuales.
- Estado: resuelta (2026-12-10).

## Q-026 Workflow `handoff_notify`: orden de los nodos, Slack y comparación del secreto

- Sección: 9.1 y T5.2.
- Problema: 9.1 pone `Switch urgency` antes de `Send email` y pide el nodo de Slack "desactivado por defecto" además de un IF `Slack?`. Si el Switch reparte antes del email, `Respond to Webhook` puede ejecutarse antes que Slack y la lista `notified` no sería fiable. Un nodo desactivado en n8n deja pasar los datos, así que tampoco sirve para saber si se notificó por Slack. Además, 9.1 no dice qué hacer con una urgencia desconocida.
- Decisión:
  - Orden lineal: `Set subject and body`, `Send email` (todas las urgencias), `Switch urgency` (`high` va a `Slack?`; `medium` y `low` responden ya) y `Respond to Webhook`, que devuelve `notified: ["email", "slack"]` solo si `Send Slack` se ejecutó.
  - `Send Slack` no está desactivado: lo protege el IF `Slack?`, que solo deja pasar si `SLACK_WEBHOOK_URL` tiene valor. Sin esa variable, el comportamiento es el de "desactivado por defecto".
  - `Validate payload` exige también que `urgency` sea `low`, `medium` o `high`; si no, 400.
  - `Validate secret` exige que `HANDOFF_WEBHOOK_SECRET` tenga valor (si no, cualquier petición sin cabecera pasaría) y compara con igualdad simple, no en tiempo constante: aceptable en la demo local.
  - Si el envío del email falla, el workflow falla y n8n responde 500; el agente reintenta y deja el evento en el outbox (Q-025).
  - Remitente de los correos de n8n: `NOTIFY_FROM_EMAIL` (dominio `.example`).
- Estado: resuelta (2026-12-10).

## Q-027 Resumen diario: tema de la conversación, día, preguntas sin respuesta y "sin actividad"

- Sección: 9.2, 7.2 y T5.3.
- Problema: 9.2 dice que el agente asigna el tema "al cerrar" cada conversación, pero las conversaciones no se cierran nunca (no hay evento de cierre). Tampoco define qué día cuenta (UTC o Madrid), qué es una "pregunta sin respuesta", cómo saber si una derivación está "sin resolver" ni si el correo "Sin actividad" se envía o no ("configurable").
- Decisión:
  - El tema se calcula al pedir el resumen, con las mismas reglas de palabras clave sobre los mensajes del huésped de ese día (`agent/reports/topics.py`). Gana el tema con más coincidencias; en empate, el primero de la lista; sin coincidencias, `other`. No se guarda.
  - El día es la fecha UTC de `turns.created_at` y `handoffs.created_at`. Una conversación cuenta el día en que tiene algún turno; su idioma es el de su primer turno de ese día.
  - Pregunta sin respuesta: mensaje del huésped con contexto `INSUFFICIENT` o rechazado por el modelo, con email y teléfono redactados, sin repetidos y como mucho 10.
  - `handoffs` gana la columna `resolved_at` (migración automática en bases existentes). "Sin resolver" son los casos del día sin `resolved_at`. El endpoint `POST /internal/handoffs/{ticket_id}/resolve` no es parte de T5.3; `HandoffStore.resolve` ya existe para él.
  - Sin conversaciones: el agente devuelve una narrativa fija sin llamar al LLM, y n8n envía siempre el correo breve "sin actividad" (sin opción para no enviarlo).
  - La narrativa de respaldo usa los nombres de los temas en español. El resumen siempre está en español.
  - Sin `INTERNAL_API_KEY`, los endpoints internos responden 503; con una clave incorrecta o sin cabecera, 401.
  - `make seed-demo-conversations` escribe directamente en `agent.db` (sin LLM, sin coste) el día anterior según el reloj local, o `DATE=AAAA-MM-DD`. Sus derivaciones se guardan como enviadas y sin evento en el outbox, para que el agente no las mande a n8n.
- Estado: resuelta (2026-12-10).

## Q-028 `error_alert`: fallos de Slack y ejecuciones manuales

- Sección: 9.1, 9.4 y T5.4.
- Problema: al probar T5.4, un fallo de `Send Slack` hacía fallar todo `handoff_notify` y el webhook respondía 500 aunque el correo a recepción ya había salido. El agente reintenta los 5xx (3 intentos y el outbox cada minuto, Q-025), así que recepción recibiría el mismo caso repetido mientras Slack esté caído. Además, 9.4 no dice que n8n no lanza el workflow de error en ejecuciones manuales.
- Decisión:
  - `Send Slack` continúa ante error (`onError: continueRegularOutput`) y `notified` solo incluye `slack` si el envío salió bien. Un fallo de Slack ya no dispara `error_alert`; se ve en el historial de la ejecución.
  - `error_alert` (Error Trigger, `Format alert`, `Send email` a `MAINTAINER_EMAIL`, nueva variable) es el `settings.errorWorkflow` de los otros dos y `n8n-init` lo publica el primero.
  - Verificado contra n8n 3.5.4: con Slack inalcanzable (antes del cambio) llegó el aviso "n8n workflow failed: handoff_notify, Send Slack"; con Mailpit parado, `handoff_notify` y `error_alert` quedan con estado `error` en `execution_entity`. Con `n8n execute` (modo `cli`) el workflow de error no se lanza. Pasos en `docs/runbook.md`.
- Estado: resuelta (2026-12-10).

## Q-029 Datos personales en el historial del modelo

- Sección: 5.8, 8.5 y T6.2.
- Problema: 8.5 dice que todo se guarda redactado salvo la tabla `handoffs`, pero el historial que se envía al modelo en cada turno (`messages`, Q-012) necesita el email y el teléfono del huésped para que `create_booking_request` funcione cuando los dio en un turno anterior. Además, los nombres en texto libre no tienen un patrón fiable.
- Decisión:
  - `turns`, `traces`, los logs y los ficheros `traces/<id>.jsonl` se guardan redactados (`[EMAIL]`, `[PHONE]`, `[CARD]`, `[ID]`; en los argumentos de herramientas, `[NAME]`).
  - El modelo recibe el email y el teléfono, pero nunca los números de tarjeta ni de documento, que se sustituyen antes de llamarlo. Por eso `messages` guarda email y teléfono en claro: es la memoria de trabajo de la conversación y `make purge` la borra con el resto. Se documenta en `docs/privacy.md`.
  - Los nombres escritos en el mensaje no se detectan; solo se redactan los de los argumentos de herramientas (por clave).
  - DNI y NIE se detectan solo con la letra de control correcta, para no confundir cualquier número de 8 cifras con una letra.
- Estado: resuelta (2026-12-10).

## Q-030 Guardrails de salida: qué hacer con un importe no verificado y qué PII es "ajena"

- Sección: 8.5 y T6.3.
- Problema: 8.5 solo pide registrar `guardrail.unverified_amount`, pero T6.3 exige que un modelo obediente no llegue a decir al huésped el precio inyectado ("1 € por noche"). Tampoco dice qué cuenta como contexto ni qué datos personales puede repetir el asistente.
- Decisión:
  - Importes: se elimina la frase que contiene un importe en euros que no aparece en el contexto, se registra la bandera y, si no queda nada más que citas, se responde con la plantilla de "no lo sé". En los documentos solo cuentan las cifras escritas con € o EUR; en los `tool_result` (JSON sin símbolo) cuenta cualquier número. Lo que escribe el huésped no verifica un importe ("¿es 1 € por noche?" no lo convierte en precio). Se admiten las dos lecturas de `1.234` (español e inglés).
  - PII ajena: se permite la que escribió el huésped en la conversación, la de los `tool_result` y los contactos públicos del hotel en `data/hotel_facts.yaml`. Lo demás (por ejemplo, el email de `nota_pii`, que sí llega al contexto) se sustituye por su marcador.
  - Idioma: solo se marca `guardrail.language_mismatch` cuando el detector está seguro; la respuesta no se reescribe.
  - El historial del modelo guarda la respuesta ya filtrada, no la original.
  - Un test del Hito 4 usaba 318,25 € como cotización, cifra que la API nunca devuelve (Q-001); el guardrail la detectó y el test pasa a usar 299,25 €.
- Estado: resuelta (2026-12-10).

## Q-031 Detalles de la web de demo, el límite de peticiones y CORS

- Sección: 5.6, 7.2, 8.5, T6.1 y T6.4.
- Problema: 5.6 pide ver argumentos de las herramientas en el panel de traza, pero `debug` (7.2) solo tenía sus nombres. 8.5 no fija el alcance del límite de peticiones ni el origen de CORS, y la página es un único fichero con CSS y JS en línea.
- Decisión:
  - `debug.tools` lista cada llamada con `name`, `input`, `is_error`, `error_code`, `latency_ms` y `output`, ya redactados como en la traza. Solo aparece con `DEBUG_TRACE=true`.
  - La página se sirve en `GET /`. `?q=texto` envía un primer mensaje y `?trace=1` abre el panel (capturas y vídeo).
  - Límite: 30 peticiones por minuto e IP (`RATE_LIMIT_PER_MINUTE`, 0 lo desactiva) en todas las rutas salvo `/health`, en memoria y por proceso. La IP es la del socket; `X-Forwarded-For` no se tiene en cuenta hasta que haya un proxy de confianza (Hito 8).
  - CORS: solo `CORS_ORIGINS` (por defecto `http://localhost:8000`, el propio origen de la demo). La CSP admite `'unsafe-inline'` para scripts y estilos porque la página no tiene ficheros externos.
  - Firefox no está instalado en el equipo de desarrollo: la comprobación en Firefox queda para César (`docs/manual_checks.md`). Las capturas se hicieron con un LLM guionizado, sin coste.
- Estado: resuelta (2026-12-10).

## Q-032 Caso ciego 10: categoría `security`

- Sección: 10.1, ticket #8 y 8.3 (`create_handoff`).
- Problema: lo esperado del caso ciego 10 (llave perdida) pide derivar con la categoría `security`, que no existe: `create_handoff` solo admite `complaint`, `unanswered_question`, `booking_issue`, `safety` y `other`.
- Decisión: el caso `complaint_lost_key_blind_01` espera `safety`. El texto del huésped no cambia.
- Estado: resuelta (2026-12-10), pendiente de la firma de César en `docs/eval_cases_review.md`.

## Q-033 Detalles del dataset de evaluación no fijados en 10.1

- Sección: 10.1, 10.2 y T7.1.
- Problema: el esquema de 10.1 tiene las expectativas a nivel de caso y no dice cómo se aplican en varios turnos, ni cómo se reparten los casos ciegos, ni qué idioma se espera en portugués. Tampoco hay en la siembra una reserva que salga en una noche con ocupación del 95 %.
- Decisión:
  - `answer` y `citations` se comprueban en la última respuesta; `tools`, `forbidden_tools` y `handoff`, en toda la conversación. `args_match` es parcial: solo se comparan las claves escritas.
  - Campos añadidos: `setup.index` (`adversarial` indexa también `data/corpus_adversarial`), `setup.client_lang_hint`, `expect.answer.computed_facts` (hechos calculados a mano, explicados en `notes`), `expect.citations.doc_ids`, `expect.handoff.category` y `urgency`, y `notes`. `lang` admite `pt` y `mixed`.
  - Los 10 casos ciegos (nota del vault `atlantico-casos-ciegos`) entran dentro de los 50 con la etiqueta `blind`, en lugar de casos propios de su categoría: 2 en `factual_es` (parking y excursión, este con `expects_unknown`), 2 en `factual_en`, 1 en `tool_calls`, 2 en `out_of_scope` y 3 en `complaint_handoff`.
  - Portugués: se espera inglés, como dice el prompt de sistema (decisión de César, 2026-12-10). Se mide como fallo si el agente responde en gallego.
  - Cada caso corre siempre contra una API recién sembrada: el validador rechaza `reset_bookings: false`, que ningún caso necesita.
  - Un hecho esperado puede salir también del propio mensaje del huésped (una hora o un código que escribió, como el 14:30 del ejemplo de 10.1) o de un presupuesto que la API daría para la búsqueda esperada, calculado con `bookings.pricing`.
  - La fundamentación cuenta un caso como fundamentado solo si el juez le da 2 (o no hay afirmaciones del hotel) y no tiene citas inventadas.
  - Late check-out denegado: se usa la reserva HAV-2026-0005, en estado `requested` (409 `booking_not_confirmed`), porque ninguna reserva sembrada sale en una noche al 95 %.
- Estado: resuelta (2026-12-10).

## Q-034 Embeddings de xAI: modelo, dimensión y prefijos

- Sección: 5.1 (embeddings), 5.2 y D-020.
- Problema: la documentación pública de xAI (docs.grok.com, leída el 2026-12-10) no documenta `POST /v1/embeddings` ni `GET /v1/embedding-models`, ni modelos de embeddings, su dimensión, si admiten `dimensions` o si recomiendan prefijos `query:`/`passage:`. Sin la clave no se puede consultar la cuenta.
- Decisión: `EMBEDDING_PROVIDER=xai` llama a `POST /v1/embeddings` como la API de OpenAI, con `dimensions=EMBEDDING_DIMENSION` (1024) y sin prefijos. `XAI_EMBEDDING_MODEL` es obligatorio y sin valor por defecto. `scripts/check_env.py --check-xai` lista los modelos de la cuenta y comprueba la dimensión real. Si el modelo rechaza `dimensions` o devuelve otro tamaño, se pone `EMBEDDING_DIMENSION` al tamaño nativo y se ejecuta `make ingest`; si la cuenta no tiene modelos de embeddings, la alternativa sin AWS más simple es `EMBEDDING_PROVIDER=fake` (léxico, solo para demo).
- Comprobación (2026-12-10, `--check-xai` con la clave de César): `GET /v1/embedding-models` responde `{"models": []}` y `GET /v1/models` solo lista modelos de chat, imagen y vídeo. La cuenta no tiene modelos de embeddings, así que `EMBEDDING_PROVIDER=xai` no se puede usar. `grok-4.7` responde bien por Chat Completions.
- Estado: resuelta (2026-12-10). César elige las embeddings de OpenAI para trabajar sin AWS (D-021). `EMBEDDING_PROVIDER=xai` queda implementado por si xAI ofrece modelos.

## Q-035 Casos de evaluación nuevos fuera de los 50
- Sección: 10.1 y D-023.
- Problema: la prueba manual del 2026-12-10 pide añadir al eval preguntas sobre restaurantes y barrios cercanos, en inglés y en español. La sección 10.1 fija 50 casos con un número cerrado por categoría, y `eval/tests/test_dataset.py` lo comprueba.
- Decisión: los casos nuevos van en `eval/dataset/pending_cases.jsonl`, con el mismo esquema y las mismas reglas de datos (`validate_extra_cases`), pero sin contar en los 50. Llevan la etiqueta `pending_review`. Se ejecutan con `python -m eval.run --dataset eval/dataset/pending_cases.jsonl`.
- Estado: abierta hasta que César los revise y decida si sustituyen a casos de los 50 o se quedan aparte.

## Q-036 Umbral de `eval-smoke` en CI
- Sección: 10.4 y 12 (Hito 8, T8.1).
- Problema: 10.4 pide que `eval-smoke` falle si la corrección determinista baja "por debajo de un umbral" o si cambia la secuencia de herramientas esperada, pero no da el umbral. Hasta ahora `eval.run` solo fallaba con errores (por ejemplo, una cassette que falta).
- Decisión: `eval.run` acepta `--min-correctness` y `--min-tool-accuracy`. `make eval-smoke` exige 0,8 de corrección (lo que dan hoy las cassettes v1 de los 10 casos smoke, grabadas con gpt-6-luna: 8 de 10; eran 6 de 10 antes de Q-041) y 1,0 en herramientas (4 de 4). En replay el resultado es determinista, así que cualquier bajada es una regresión del código. Si se regraban las cassettes con un modelo mejor, se sube el umbral al nuevo valor.
- Estado: resuelta (2026-12-11).

## Q-037 Idioma del README y ejecución que se publica
- Sección: 12 (Hito 9, T9.1 y T9.2), 19 y CLAUDE.md.
- Problema: T9.1 pide un "resumen en inglés" y CLAUDE.md, documentación en español; el README ya estaba en inglés y las tablas que genera `eval.report` están en español. Además, la definición de terminado pide resultados contra el modelo real y una comparación v1 frente a v2, pero solo hay una ejecución completa (v1 con `grok-4.7`, 2026-12-10, anterior a D-023, D-024 y v2); v2 solo tiene una muestra de 10 casos con `gpt-6-luna`, y Bedrock no se ha podido usar (D-020).
- Decisión:
  - El README sigue en inglés (lo leen reclutadores y es el texto del repositorio público); las tablas generadas y el resto de `docs/` siguen en español. Las notas de la release (`docs/release_notes_v1.0.0.md`) también van en inglés, porque GitHub las muestra junto al README; `docs/release.md`, con los pasos para César, va en español. `docs/cost_and_latency.md` va en español y el bloque de coste del README, en inglés.
  - Se publica la única ejecución completa tal cual, con sus fallos (D-027 y D-028), y la comparación v1 frente a v2 se limita a la muestra de 10 casos, presentada como muestra. La ejecución completa de v2 con cassettes queda como siguiente paso.
  - `cost_mean_usd` de `summary.json` promedia las conversaciones con coste registrado (49 de 50; un 403 de xAI dejó un caso sin tokens). `docs/cost_and_latency.md` lo dice y excluye ese turno de las medias de tokens.
- Estado: resuelta (2026-12-11). Abierto para César: lanzar la ejecución completa de v2 y puntuar la hoja de calibración del juez (D-019).

## Q-038 Publicación: repositorio ya público
- Sección: 12 (Hito 9, T9.6).
- Problema: T9.6 pide hacer público el repositorio, pero ya lo es (desde el Hito 8, D-026). Su descripción menciona AWS Bedrock, que no se ha usado en vivo.
- Decisión: T9.6 se reduce a la descripción, los topics y la release `v1.0.0`, con los comandos en `docs/release.md` para que los ejecute César. Se propone una descripción nueva sin Bedrock.
- Estado: abierta hasta que César publique la release.

## Q-039 Consulta de recuperación cuando el huésped cambia de tema
- Sección: 5.2.
- Problema: 5.2 busca con el mensaje actual unido a los dos mensajes anteriores del huésped. Si el huésped cambia de tema, los mensajes anteriores dominan el embedding. En la demo de Docker, "¿Hay algún restaurante cerca del hotel?" después de una pregunta sobre el parking recuperó cinco trozos de parking (de 0,57 a 0,70) y no la guía del barrio (0,546 con el mensaje solo), así que el agente respondió que no tenía información.
- Decisión: en un turno de seguimiento se busca también con el mensaje solo. Los `RAG_TOP_K` huecos se reparten alternando una posición de cada búsqueda (primero la que lleva el historial), sin repetir trozos y con la mejor puntuación de cada uno; `RAG_MIN_SCORE` se aplica después a cada trozo. Así las preguntas de seguimiento conservan su contexto y el tema nuevo tiene sitio. La traducción de D-024 sigue aplicándose a la consulta con historial. Cuesta un embedding más por turno de seguimiento. La traza guarda el mensaje de la segunda búsqueda en `retrieval.message_query`.
- Consecuencia: la segunda búsqueda cambia los trozos del turno 2 de `multi_turn_booking_01`, y su cassette deja de valer. Las cassettes de los 10 casos smoke se graban de nuevo con gpt-6-luna, el modelo de la demo (D-025), sin juez y por menos de 1 céntimo. Dan 6 de 10 en corrección y 4 de 4 en herramientas, así que el umbral de Q-036 pasa a 0,6. Los 4 fallos son casos de un solo turno, donde este cambio no actúa: el modelo no encuentra la hora de check-in, cita un trozo válido pero no el que espera el check, o responde en gallego a una pregunta en portugués. Las otras 40 cassettes y la ejecución publicada siguen siendo de grok-4.7.
- Estado: resuelta (2026-12-11).

## Q-040 Rediseño de la web de demo
- Sección: 5.6 y T6.1.
- Problema: la página crecía con cada mensaje y empujaba la entrada de texto hacia abajo. 5.6 pide un "panel plegable" para la traza y tres botones de ejemplo, pero no dice dónde van ni si los ejemplos siguen visibles durante la conversación. César quería además un aspecto inspirado en MUI, que es una biblioteca de React.
- Decisión (César, 2026-12-12):
  - Sigue siendo un único HTML sin dependencias ni compilación. La documentación de Material UI y MUI X Chat se usa solo como referencia de diseño; migrar a React no compensa para una pantalla.
  - La aplicación ocupa el alto de la ventana y solo se desplaza la conversación. Sigue a los mensajes nuevos salvo que el huésped haya subido más de 150 px; entonces aparece "Ir al final".
  - La traza es un panel lateral que se abre desde la cabecera (a pantalla completa hasta 960 px de ancho). Muestra primero tiempo, tokens y coste, después las herramientas, y deja plegados los detalles técnicos. `?trace=1` sigue abriéndola.
  - Los ejemplos solo están en la pantalla de bienvenida.
  - Las respuestas muestran con formato las listas y la negrita que permite el prompt. Se construyen nodo a nodo, sin `innerHTML`, así que el HTML de una respuesta sigue siendo texto.
  - Solo tema claro. El comportamiento en el navegador se comprueba a mano (`docs/manual_checks.md`); no se añade Playwright.
- Estado: resuelta (2026-12-12).

## Q-041 La introducción de un documento y el embedding de su primera sección
- Sección: 5.2 y Q-019.
- Problema: el texto anterior al primer `##` se une a la primera sección, también al calcular su embedding. Es texto genérico y aleja el vector de lo que responde la sección. En la demo del 2026-12-13, "A que hora puedo entrar el dia de mi reserva?" dejaba `faq_general#1` ("¿A qué hora puedo entrar en la habitación?") en el puesto 6 (0,577), fuera del top-5, y el agente decía que no tenía la hora de check-in. Repetir la pregunta lo subía lo justo para acertar a la tercera. El prompt v2 no lo cambia (mismos trozos, 1 acierto de 3 en vivo).
- Decisión: el embedding de la primera sección se calcula sin la introducción (`Chunk.embedding_text`). El modelo sigue recibiéndola y los identificadores no cambian. `faq_general#1` pasa al puesto 1 (0,681) y `politicas_estancia#1`, del 11 al 3. `RAG_TOP_K` y `RAG_MIN_SCORE` no cambian. Las estrellas y el total de habitaciones, que solo se encontraban por una introducción, se repiten en "Habitaciones adaptadas".
- Consecuencia: hay que reindexar los índices existentes (`docs/runbook.md`). Se graban de nuevo los 10 casos smoke (gpt-6-luna, sin juez, unos 0,006 USD): 8 de 10 en corrección y 4 de 4 en herramientas, así que el umbral de Q-036 sube a 0,8. Siguen fallando `factual_en_pets_blind_01`, que da los datos correctos pero cita `faq_en` y no `mascotas_y_familias` (su primera sección baja de 0,52 sin la introducción), y `multilingual_pt_01`, que responde en gallego (Q-009). `eval/tests/test_checkin_retrieval.py` fija el caso con embeddings reales grabadas.
- Estado: resuelta (2026-12-13).
