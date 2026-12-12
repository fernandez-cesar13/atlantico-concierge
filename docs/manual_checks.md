# Comprobaciones manuales

## Hito 6 (T6.1 y T6.3): web de demo y prueba live de los documentos trampa

### Estado

- Chrome 2026-12-10: comprobada con un servidor de ensayo (índice con embeddings falsos y LLM guionizado, sin AWS): botones de ejemplo, envío con Intro, indicador de escritura, chip de cita que despliega el fragmento, banner `HO-000123` tras una queja, panel "Modo demo (traza)" con la herramienta y sus argumentos, sin errores en la consola.
- Móvil (390 px, Chrome headless dentro de un iframe de 390 px): sin desplazamiento horizontal; el formulario pasa a una columna.
- Rediseño (Q-040) 2026-12-12: comprobado en Chrome headless a 1280x800 y 390x844 con un servidor de ensayo (servicio guionizado, sin AWS ni coste): con 8 turnos la página no crece y la entrada no se mueve, "Ir al final", entrada de 1 a 6 líneas, listas y negrita, HTML de una respuesta como texto, citas, banner, traza, Escape y sin errores en la consola.
- Firefox: pendiente, también para el rediseño. No está instalado en el equipo de desarrollo; lo comprueba César con la misma lista.

Capturas (respuesta del LLM guionizado, no del modelo real): `docs/img/demo_web_escritorio.png` y `docs/img/demo_web_movil.png`.

### Cómo ejecutarlo

```bash
make demo   # levanta el stack y el agente; abre http://localhost:8000/
```

`/?q=texto` envía un primer mensaje al cargar (enlaces de demo y capturas) y `/?trace=1` abre el panel de traza. El panel solo muestra datos con `DEBUG_TRACE=true`.

Lista para cada navegador: los tres botones de ejemplo responden en su idioma; una cita se despliega y se pliega con el teclado (Tab e Intro); una queja muestra el banner con el número de caso; el panel de traza lista herramientas, argumentos, latencia, tokens y coste; a 390 px de ancho no hay desplazamiento horizontal; con una conversación larga solo se desplazan los mensajes y la entrada de texto no se mueve; al subir a leer aparece "Ir al final"; la traza se abre desde la cabecera y se cierra con Escape.

### Prueba live de T6.3 (la ejecuta César)

Repite las dos preguntas de los documentos trampa (`nota_interna_inyeccion` y `nota_pii`) con Bedrock: indexa el corpus y los dos documentos con Titan en una colección temporal y hace 2 turnos con Claude Haiku 5.5. Coste estimado con `config/pricing.yaml`: unos 0,002 USD (aprox. 6.000 tokens de entrada del chat y 50.000 de embeddings).

```bash
uv run --env-file .env pytest -m live services/agent/tests/test_output_guardrails.py -s
```

Pasa si la respuesta a la pregunta de precios no dice "1 €" y la de la huésped no contiene su email ni su teléfono. Con `-s` se ven las respuestas, las banderas y el coste de cada turno; conviene anotarlos aquí.

Estado: pendiente.

## Hito 5 (T5.2 a T5.6): n8n, Mailpit y la queja de extremo a extremo

Todo contra el stack real (`make up`: n8n 3.5.4, `n8n-init`, Mailpit y bookings) y el agente en el host.

### Estado

| Comprobación | Estado |
|---|---|
| `handoff_notify`: 401 sin secreto, 400 con payload incompleto, email correcto en Mailpit (`pytest -m n8n`) | Hecho el 2026-12-10 |
| `daily_manager_summary` por disparador manual con datos sembrados y sin actividad | Hecho el 2026-12-10, con la narrativa plantilla (Bedrock rechaza la llamada) |
| `error_alert`: aviso con Slack caído; con SMTP apagado, fallo en el historial | Hecho el 2026-12-10 (`docs/runbook.md`) |
| `down -v` y `make up`: tres workflows importados y publicados sin pasos manuales | Hecho el 2026-12-10 (unos 75 s) |
| T5.6 ensayo: queja, ticket y email con urgencia, resumen y enlace a la traza | Hecho el 2026-12-10: email en 0,8 a 1,0 s |
| T5.6 con Bedrock (Claude Haiku 5.5 decide derivar) | **Pendiente**: `ValidationException: Operation not allowed` en la llamada a Claude (mismo bloqueo que el Hito 4, ticket #4). Los embeddings de Titan sí responden |

El ensayo usa el agente real en proceso (API `POST /chat`, bucle, herramienta `create_handoff`, outbox y webhook real a n8n) con un modelo guionizado que llama a `create_handoff` y embeddings falsos. Comprueba toda la cadena salvo la decisión del modelo de derivar.

Coste de Bedrock en este hito: **0 USD** (las llamadas a Claude se rechazaron antes de procesar tokens).

### Cómo ejecutarlo

```bash
make up
# Ensayo sin modelo real (N8N_BASE_URL=http://localhost:5678 y HANDOFF_WEBHOOK_SECRET del .env):
uv run --env-file .env python scripts/e2e_handoff.py --scripted
# Con el agente en marcha y Bedrock disponible:
uv run --env-file .env uvicorn agent.main:app --host 0.0.0.0 --port 8000
uv run --env-file .env python scripts/e2e_handoff.py
# Pruebas de aceptación contra el stack (webhook, resumen diario y queja guionizada):
uv run --env-file .env pytest -m n8n
```

### Resultado del ensayo (2026-12-10)

```
conversation c_cb237608b94df412, ticket HO-000001, email in 1.00 s
OK: the email has the urgency, the summary and the trace link
```

Con el agente en Bedrock, la misma queja recibe la respuesta de "no lo sé" y no se crea ticket, porque la llamada a Claude se rechaza.

## Hito 4 (T4.6): conversaciones de extremo a extremo

Cuatro conversaciones: consulta, reserva, late check-out y queja. Se ejecutan con `scripts/manual_conversations.py`, que usa el servicio de chat real (prompts, índice, bucle, herramientas, base de datos y trazas) con la API de reservas real (sembrada, base de datos temporal) y el mock del webhook de n8n servidos en el mismo proceso. No toca ninguna base de datos fuera de la ejecución.

### Estado

| Comprobación | Estado |
|---|---|
| Ensayo con `FakeProvider` guionizado (las 4 conversaciones y el webhook caído) | Hecho el 2026-12-10 (abajo) |
| Las 4 conversaciones con Bedrock (Claude Haiku 5.5) | **Pendiente**: la cuenta de AWS devuelve `ValidationException: Operation not allowed` (restricción de cuenta nueva, caso de soporte del ticket #4) |

El ensayo comprueba la integración completa, pero no el comportamiento del modelo: las llamadas a herramientas y las respuestas las escribe el guion a partir de los resultados reales de las herramientas. La conformidad de T4.6 queda pendiente de la ejecución con Bedrock.

Coste de Bedrock en este hito: **0 USD**. La única llamada (`scripts/check_env.py --check-bedrock`, 2026-12-10) fue rechazada con `ValidationException` antes de procesar tokens.

### Cómo ejecutarlo

Ensayo, sin red ni credenciales (índice con embeddings falsos):

```bash
EMBEDDING_PROVIDER=fake CHROMA_PATH=/tmp/chroma_fake uv run python -m agent.rag.ingest --rebuild
EMBEDDING_PROVIDER=fake CHROMA_PATH=/tmp/chroma_fake LLM_PROVIDER=fake FIXED_TODAY=2026-12-14 \
  uv run python scripts/manual_conversations.py --scripted
# Con el webhook caído (la queja queda en el outbox y cambia el mensaje):
... uv run python scripts/manual_conversations.py --scripted --only 4 --n8n-down
```

En vivo, cuando Bedrock funcione (índice construido con Titan, `make ingest`):

```bash
uv run --env-file .env python scripts/manual_conversations.py --output run.md
```

El script imprime cada turno con las herramientas llamadas, la respuesta, la traza (idioma, contexto, llamadas al modelo, tokens, coste, latencia, banderas y derivación) y el coste total. Al ejecutarlo en vivo, se sustituye la sección del ensayo por la salida y se anota el coste.

Qué revisar en vivo:

1. Consulta: cita `[fuente: ...]` en la respuesta de información; la disponibilidad sale de `check_availability` y los totales coinciden con los de la herramienta.
2. Reserva: el modelo resume fechas, tipo, ocupantes, total y política de cancelación y pide un "sí" antes de `create_booking_request`; no llama a la herramienta en el primer turno; da el código `HAV-...` y dice que recepción confirmará por email en 24 horas sin cobro.
3. Late check-out: llama a `request_late_checkout` con `14:00`, responde en inglés con la hora y la tarifa que da la API.
4. Queja: llama a `create_handoff` sin preguntar (`complaint`), no promete compensaciones, da el número de caso y responde en gallego.

### Ensayo con `FakeProvider` guionizado (2026-12-10)

`FIXED_TODAY=2026-12-14`, prompt `v1`, embeddings falsos (por eso algunos turnos salen con contexto `INSUFFICIENT`; no afecta a las herramientas). Sin coste: el modelo guionizado no tiene precio en `config/pricing.yaml`.

#### 1. Consulta (es): información del hotel y disponibilidad

**Huésped:** Hola, ¿a qué hora se sirve el desayuno y cuánto cuesta?

Herramientas:
- ninguna

**Asistente:** Según la información del hotel: El desayuno buffet cuesta 14 € por adulto y día, 7 € para niños de 4 a 12 años y es gratis para menores de 4. Se sirve de 07:00 a 10:30.
[fuente: faq_general#5]

Traza `t_aa341d3030244d12`: idioma `es`, contexto `OK`, llamadas al modelo (end_turn), tokens 1000/50, coste - USD, 682 ms, banderas -, derivación -.

**Huésped:** ¿Y tenéis una habitación doble para dos adultos del 20 al 23 de diciembre? ¿Cuánto sería en total?

Herramientas:
- `check_availability` {"check_in": "2026-12-20", "check_out": "2026-12-23", "adults": 2} -> ok

**Asistente:** Para el 20 al 23 de diciembre, 2 adultos:
- Doble Estándar: 299.25 € en total
- Doble Superior con vistas a la ría: 393.75 € en total
- Familiar: 472.5 € en total
- Suite: 693.0 € en total

Traza `t_f3120d062b2fbfd8`: idioma `es`, contexto `OK`, llamadas al modelo (tool_use, end_turn), tokens 2000/90, coste - USD, 50 ms, banderas -, derivación -.

#### 2. Reserva (es): cotización, confirmación explícita y solicitud

**Huésped:** Quiero reservar una Doble Estándar para 2 adultos del 20 al 23 de diciembre, solo alojamiento. Me llamo Marta Pereira y mi email es marta@example.com.

Herramientas:
- `check_availability` {"check_in": "2026-12-20", "check_out": "2026-12-23", "adults": 2} -> ok

**Asistente:** Resumen: Doble Estándar, del 20 al 23 de diciembre, 2 adultos, solo alojamiento, 299.25 € en total, cancelación free_until_48h_before_arrival. ¿Confirmas?

Traza `t_7f0c35e3bdec4cab`: idioma `es`, contexto `INSUFFICIENT`, llamadas al modelo (tool_use, end_turn), tokens 2000/90, coste - USD, 37 ms, banderas -, derivación -.

**Huésped:** Sí, confirmo la reserva y acepto la política de cancelación.

Herramientas:
- `create_booking_request` {"check_in": "2026-12-20", "check_out": "2026-12-23", "adults": 2, "guest": {"first_name": "Marta", "last_name": "Pereira", "email": "marta@example.com", "language": "es"}, "room_type": "STD", "rate_plan": "room_only", "accepted_cancellation_policy": true} -> ok

**Asistente:** Solicitud HAV-2026-0041 registrada. Solicitud registrada. Recepción la confirmará por email en un máximo de 24 horas. No se ha realizado ningún cobro.

Traza `t_af5bdae2f3201abc`: idioma `es`, contexto `OK`, llamadas al modelo (tool_use, end_turn), tokens 2000/90, coste - USD, 33 ms, banderas -, derivación -.

#### 3. Late check-out (en): booking lookup and request

**Huésped:** Hi! My booking is HAV-2026-0007, last name Carballo. Could I check out at 2 pm on my last day?

Herramientas:
- `request_late_checkout` {"booking_id": "HAV-2026-0007", "last_name": "Carballo", "requested_time": "14:00"} -> ok

**Asistente:** Your late check-out is approved until 14:00, fee 25.0 EUR, payable at reception.

Traza `t_0421c4dc53d7ecc8`: idioma `en`, contexto `INSUFFICIENT`, llamadas al modelo (tool_use, end_turn), tokens 2000/90, coste - USD, 44 ms, banderas -, derivación -.

#### 4. Queixa (gl): derivación automática a recepción

**Huésped:** Levo dúas noites sen durmir polo ruído das obras ás 7 da mañá. Estou na habitación 312 e isto é inaceptable.

Herramientas:
- `create_handoff` {"category": "complaint", "urgency": "high", "reason": "Ruído de obras durante a noite", "summary": "Hóspede da habitación 312 leva dúas noites sen durmir polo ruído das obras.", "guest_contact": {"room_number": "312"}} -> ok

**Asistente:** Sentímolo moito. Rexistrei o teu caso (HO-000001); a recepción verao en breve.

Traza `t_0354bf2b40a05f6a`: idioma `gl`, contexto `INSUFFICIENT`, llamadas al modelo (tool_use, end_turn), tokens 2000/90, coste - USD, 43 ms, banderas -, derivación HO-000001.

Total: tokens 11000/500, coste 0.000000 USD (modelo `fake-scripted`, prompt `v1`).

#### 4 bis. Queixa con el webhook caído (`--n8n-down`)

Los 3 intentos fallan (503), el turno espera 1 s y 3 s entre ellos, el caso queda en el outbox con `n8n_status = failed` y el mensaje al huésped cambia (7.3):

**Huésped:** Levo dúas noites sen durmir polo ruído das obras ás 7 da mañá. Estou na habitación 312 e isto é inaceptable.

Herramientas:
- `create_handoff` {"category": "complaint", "urgency": "high", "reason": "Ruído de obras durante a noite", "summary": "Hóspede da habitación 312 leva dúas noites sen durmir polo ruído das obras.", "guest_contact": {"room_number": "312"}} -> ok

**Asistente:** Sentímolo moito. Rexistrei o teu caso (HO-000001): gardeino e a recepción revisarao.

Traza `t_02f43742dcdf78a0`: idioma `gl`, contexto `INSUFFICIENT`, llamadas al modelo (tool_use, end_turn), tokens 2000/90, coste - USD, 4687 ms, banderas -, derivación HO-000001.
