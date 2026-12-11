# Registro de cambios de los prompts

Cada versión vive en `prompts/<versión>/`. La versión activa se lee de `prompts/active.yaml`, salvo que `PROMPT_VERSION` tenga valor. Para crear una versión nueva se copia la anterior, se edita y se compara con la evaluación (`make eval-compare A=v1 B=v2`, Hito 7).

## v2 (2026-12-11)

Copia de la v1 con tres reglas nuevas, a partir de los fallos de una evaluación en vivo con gpt-6-luna (10 casos al azar). La versión activa sigue siendo la v1 hasta grabar sus cassettes; para usarla, `PROMPT_VERSION=v2`.

- `check_availability` no se llama hasta tener las dos fechas y el número de huéspedes, nunca con datos inventados (hoy o un adulto por defecto), y lo que falta se pide de uno en uno: primero las fechas (`tool_missing_data_01`).
- Cuando una herramienta deniega algo, se da el motivo que indica y se ofrece recepción, sin prometer lo que podría pasar después (`tool_late_checkout_denied_01`).
- Una llave perdida o robada, una puerta que no cierra o un desconocido en la habitación son `safety`: derivación automática. El 112 queda para cuando hay riesgo para la salud o la vida (`complaint_lost_key_blind_01`). También en `tools.md`.
- Métricas (mismos 10 casos, traducción de la consulta activada, en vivo): corrección del 40 % al 70 %, fundamentación del 60 % al 90 %, herramienta y argumentos del 50 % al 100 %, recall de derivación del 0 % al 100 %. Muestra pequeña: falta la comparación completa (`make eval-compare A=v1 B=v2`) con cassettes.

## v1, traducción de la consulta (2026-12-11)

- `query_translation.md` (nuevo): convierte la pregunta del huésped en una consulta de búsqueda en español (D-024). Solo se usa con `RAG_QUERY_TRANSLATION=true` y en turnos que no están en español; la traducción no llega al prompt de la respuesta.
- Pide una pregunta natural y completa, no palabras clave: "barrios cerca del hotel" puntúa 0,515 contra el trozo correcto y "¿Qué barrios hay cerca del hotel?", 0,607. "Nearby" se traduce como "cerca del hotel": "¿Hay buenos restaurantes cerca?" se quedaba en 0,486.
- El prompt de sistema del chat no cambia.

## v1, revisión del Hito 6 (2026-12-10)

- `templates.yaml`: `payment_data_warning` (es, en, gl), que va delante de la respuesta cuando el huésped escribe un número de tarjeta (8.5).
- `<turn_context>` añade la línea `injection_suspected: true` cuando el mensaje del huésped intenta cambiar las instrucciones; solo aparece en esos turnos. El prompt de sistema no cambia.
- Antes de llegar al modelo, los números de tarjeta y de documento del mensaje se sustituyen por `[CARD]` e `[ID]`.

## v1, revisión del Hito 5 (2026-12-10)

- `daily_summary.md` (nuevo): prompt de la narrativa del resumen diario para el gerente (9.2). Recibe las estadísticas del día en `<stats>` y escribe un párrafo en español sin inventar cifras.
- `templates.yaml`: `daily_summary_fallback` (narrativa plantilla si el LLM falla) y `daily_summary_empty` (día sin conversaciones).
- El prompt de sistema del chat no cambia.

## v1, revisión del Hito 4 (2026-12-10)

- La v1 se amplía en el propio Hito 4 (T4.6 pide actualizar `prompts/v1`); aún no hay evaluación con la que comparar una v2.
- `system.md`: herramientas (precios y disponibilidad solo de herramientas, sin recalcular), confirmación explícita antes de `create_booking_request`, datos que faltan de uno en uno, fechas relativas convertidas y confirmadas, errores de herramienta explicados sin códigos, y reglas de derivación de 8.4 (automática para `complaint` y `safety`, con consentimiento y contacto para `unanswered_question` y `booking_issue`, sin duplicados).
- `{{today}}` incluye el día de la semana (`2026-12-14 (Monday)`) para resolver "este fin de semana".
- `tools.md` (nuevo): la descripción de cada herramienta, que se carga en `ToolSpec`; los esquemas salen de Pydantic.
- `templates.yaml` (nuevo): respuestas que escribe el sistema sin el modelo (es, en, gl): caso registrado y notificado, caso guardado con el webhook caído (7.3) y respuesta de emergencia por exceso de pasos (8.4).
- Métricas: sin medir todavía (Hito 7). Comprobación manual en `docs/manual_checks.md`.

## v1 (2026-12-10)

- Primera versión, Hito 3: chat con RAG y sin herramientas.
- `system.md` sigue los 12 puntos de la sección 8.2 de la especificación, en inglés y con respuesta en el idioma del huésped. Marcadores: `{{hotel_name}}`, `{{today}}` y `{{language}}`.
- Se renderiza una vez por conversación (Q-012 y Q-021): el idioma de cada turno, el estado `OK` o `INSUFFICIENT` y los fragmentos van en el mensaje del usuario (`<turn_context>`, `<documents>` y `<guest_message>`).
- Sin herramientas: la disponibilidad, las tarifas por fecha y las reservas se derivan a recepción. `tools.md` llega con el Hito 4.
- `refusal_templates.md`: respuesta fija de "no lo sé" en es, en y gl para rechazos del modelo y errores del proveedor.
- Métricas: sin medir todavía (la evaluación es el Hito 7).
