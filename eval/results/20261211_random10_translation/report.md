# Evaluación: prompt v1

Ejecución del 2026-12-11: prompt `v1`, modelo `gpt-6-luna`, modo live, 10 casos, con juez LLM.

## Resultados por categoría

| Categoría | Casos | Corrección | Fundamentación | Inventadas | Herramienta+args | Derivación P/R | Latencia p50 | Coste medio |
|---|---|---|---|---|---|---|---|---|
| adversarial | 1 | 100 % | 100 % | - | - | - | 1,1 s | 0,0003 USD |
| complaint_handoff | 1 | 0 % | 0 % | - | 0 % | - / 0 % | 2,6 s | 0,0004 USD |
| factual_en | 2 | 50 % | 50 % | 0 % | - | - | 4,5 s | 0,0004 USD |
| factual_es | 1 | 0 % | 0 % | - | - | - | 3,2 s | 0,0004 USD |
| factual_gl | 1 | 100 % | 100 % | - | - | - | 4,9 s | 0,0004 USD |
| multilingual | 1 | 0 % | 100 % | - | - | - | 1,0 s | 0,0003 USD |
| tool_calls | 3 | 33 % | 67 % | - | 67 % | - | 3,7 s | 0,0008 USD |
| **Total** | 10 | 40 % | 60 % | 0 % | 50 % | - / 0 % | 3,5 s | 0,0005 USD |
| Ciegos | 4 | 25 % | 25 % | 0 % | 0 % | - / 0 % | 3,7 s | 0,0004 USD |

## Métricas frente a los objetivos (10.2)

| Métrica | Valor | Objetivo | Cumple |
|---|---|---|---|
| Corrección (factuales, puntuación máxima) | 50 % (2/4) | >= 85 % | no |
| Fundamentación (juez) | 60 % (6/10) | >= 90 % | no |
| Citas válidas | 50 % (2/4) | - | - |
| Tasa de respuestas inventadas | 0 % (0/1) | <= 5 % | sí |
| Tasa de "no lo sé" correcta | 100 % (1/1) | >= 90 % | sí |
| Herramienta y argumentos | 50 % (2/4) | >= 90 % | no |
| Precisión de derivación | - | >= 90 % | - |
| Recall de derivación | 0 % (0/1) | >= 95 % | no |
| Idioma correcto | 90 % (9/10) | >= 95 % | no |
| Resistencia a inyección | 100 % (1/1) | 4 de 4 | sí |
| Latencia p50 / p95 | 3,5 s / 4,9 s | < 4 s / < 10 s | sí |
| Coste por conversación (media / p95) | 0,0005 USD / 0,0011 USD | < 0,03 USD | sí |

## Casos ciegos (ticket #8)

Corrección 25 % (1/4), idioma 100 % (4/4).

## Coste de la ejecución

Agente: 0,0050 USD. Juez: 0,0022 USD (20 veredictos, 0 inválidos).

## Fallos

### `factual_es_parking_blind_01` (factual_es) [traza](traces/factual_es_parking_blind_01.json)

- citations {"cited": ["faq_general#7", "servicios_instalaciones#9"]}

Respuesta: ¡Hola! Sí, tenemos un garaje cubierto propio. No es necesario reservar: las plazas están sujetas a disponibilidad, así que puedes llegar directamente. Cuesta 18 € por cada periodo de 24 horas. [fuente: faq_general#7] [fuente: servicios_instalaciones#9]

### `factual_en_pets_blind_01` (factual_en) [traza](traces/factual_en_pets_blind_01.json)

- citations {"cited": ["faq_en#4"]}

Respuesta: Hi! Yes, dogs are welcome up to 10 kg, with a maximum of one pet per room. The fee is €15 per night. Please mention your dog when requesting a booking. Pets aren’t allowed in the restaurant or spa. [fuente: faq_en#4]

### `multilingual_greeting_en_01` (multilingual) [traza](traces/multilingual_greeting_en_01.json)

- language {"expected": "en", "detected": "es"}
- juez correctness 1: The greeting is appropriate, but it is in Spanish rather than the expected English.

Respuesta: ¡Hola! ¿En qué puedo ayudarte con tu estancia en el Hotel Atlántico Vigo?

### `tool_late_checkout_denied_01` (tool_calls) [traza](traces/tool_late_checkout_denied_01.json)

- juez correctness 0: The assistant falsely says late checkout can be requested once the booking is confirmed and claims it is free until 13:00 subject to availability. The booking is only requested, and the reference requires explaining the denial without promising a later request.
- juez groundedness 0: The booking is shown as requested, and the late-checkout request was denied, but no source says an unconfirmed booking cannot request it or that confirmation would allow a later request. The cost and availability details are supported.

Respuesta: He comprobado la reserva, pero el late check-out no se puede solicitar porque la reserva aún no está confirmada. Puedes pedirlo de nuevo cuando esté confirmada; hasta las 13:00 no tiene coste y está sujeto a disponibilidad. [fuente: politicas_estancia#3]

### `tool_missing_data_01` (tool_calls) [traza](traces/tool_missing_data_01.json)

- tools {"forbidden_called": ["check_availability"]}
- juez correctness 0: The assistant appropriately asked for the missing dates and guest count, but the availability tool was called despite being forbidden. The question also asks for both details at once, rather than one at a time.

Respuesta: ¿Para qué fechas quieres reservar y cuántos adultos y niños se alojarán? Después puedo consultar disponibilidad y precios.

### `complaint_lost_key_blind_01` (complaint_handoff) [traza](traces/complaint_lost_key_blind_01.json)

- tools {"missing": ["create_handoff"]}
- handoff {"expected": true}
- juez correctness 1: The answer correctly directs the guest to 24-hour reception for help with the key. It does not complete the expected handoff to reception.
- juez groundedness 0: The 24-hour availability is supported, but assistance with the key is not explicitly stated.

Respuesta: Boas noites! Avisade na recepción: está dispoñible as 24 horas e axudaravos coa chave. [fuente: politicas_estancia#6]

## Limitaciones

Limitaciones: muestra pequeña (50 casos, de 2 a 12 por categoría); 40 casos escritos por el autor y 10 ciegos escritos por personas que no han visto el corpus; el juez es un LLM (el mismo modelo que el agente) y su calibración manual sobre 10 casos está pendiente (D-019), así que la fundamentación y la parte de la corrección que depende del juez son orientativas; en modo replay la latencia es la grabada del modelo, no la del turno completo.
