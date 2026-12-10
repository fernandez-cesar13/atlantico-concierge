# Registro de cambios de los prompts

Cada versión vive en `prompts/<versión>/`. La versión activa se lee de `prompts/active.yaml`, salvo que `PROMPT_VERSION` tenga valor. Para crear una versión nueva se copia la anterior, se edita y se compara con la evaluación (`make eval-compare A=v1 B=v2`, Hito 7).

## v1 (2026-12-10)

- Primera versión, Hito 3: chat con RAG y sin herramientas.
- `system.md` sigue los 12 puntos de la sección 8.2 de la especificación, en inglés y con respuesta en el idioma del huésped. Marcadores: `{{hotel_name}}`, `{{today}}` y `{{language}}`.
- Se renderiza una vez por conversación (Q-012 y Q-021): el idioma de cada turno, el estado `OK` o `INSUFFICIENT` y los fragmentos van en el mensaje del usuario (`<turn_context>`, `<documents>` y `<guest_message>`).
- Sin herramientas: la disponibilidad, las tarifas por fecha y las reservas se derivan a recepción. `tools.md` llega con el Hito 4.
- `refusal_templates.md`: respuesta fija de "no lo sé" en es, en y gl para rechazos del modelo y errores del proveedor.
- Métricas: sin medir todavía (la evaluación es el Hito 7).
