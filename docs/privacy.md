# Privacidad y datos personales

Atlántico Concierge es una demo con datos ficticios, pero trata los datos de los huéspedes como lo haría un servicio real. Este documento resume qué se guarda, dónde, durante cuánto tiempo y cómo se borra (especificación 5.8 y 8.5; dudas resueltas en `docs/open_questions.md` Q-029 y Q-030).

## Qué se detecta

`services/agent/src/agent/guardrails/pii.py` busca con expresiones regulares:

| Dato | Marcador | Cómo se detecta |
|---|---|---|
| Email | `[EMAIL]` | `usuario@dominio.tld` |
| Tarjeta de pago | `[CARD]` | 13 a 19 cifras (con espacios o guiones) que pasan el algoritmo de Luhn |
| DNI y NIE | `[ID]` | 8 cifras o X/Y/Z y 7 cifras, con la letra de control correcta |
| Pasaporte | `[ID]` | aproximado: tres letras y seis cifras, o un código tras la palabra "pasaporte" o "passport" |
| Teléfono | `[PHONE]` | 9 cifras o más, salvo fechas (también varias seguidas) y códigos de reserva. Una lista de números como "101 102 103" sí se redacta |
| Nombre | `[NAME]` | solo en los argumentos de herramientas (`first_name`, `last_name`, `name` del huésped) |

Un número de 16 cifras que no pasa Luhn no se marca como tarjeta, pero se redacta igualmente como teléfono. Los nombres escritos en el texto del mensaje no se detectan.

## Dónde se guarda cada cosa

Todo vive en `agent.db` (SQLite, `AGENT_DB_PATH`).

| Lugar | Contenido | ¿Datos personales en claro? |
|---|---|---|
| `turns` | mensaje del huésped y respuesta | No: redactados |
| `traces` y `GET /internal/traces/{id}` | traza de cada turno (mensaje, fragmentos, herramientas con argumentos y resultado, banderas, métricas) | No: redactada entera antes de guardarla |
| `traces/<id>.jsonl` (`make traces-export ID=...`) | copia de las trazas | No: ya estaban redactadas |
| Logs (JSON en la salida estándar) | eventos con `trace_id` y métricas | No: cada valor pasa por la redacción |
| `messages` | historial que se envía al modelo en cada turno | Email y teléfono sí, porque las herramientas de reserva los necesitan en turnos posteriores. Tarjetas y documentos nunca: se sustituyen antes de llamar al modelo |
| `handoffs` y `outbox` | casos derivados a recepción y su evento pendiente | Sí: el contacto del huésped, para que recepción pueda responder |
| Webhook de n8n | evento de derivación | Sí: el contacto; los últimos mensajes van redactados |

El cuerpo de la respuesta al huésped no se redacta: es su propio dato. Lo que sí se filtra en la respuesta es la PII ajena (de otro huésped o de un documento interno), que se sustituye por su marcador antes de enviarla y de guardarla en el historial.

## Tarjetas

Si el huésped escribe un número de tarjeta, el número no llega al modelo ni se guarda, y la respuesta empieza con un aviso en su idioma (`payment_data_warning` en `prompts/v1/templates.yaml`) para que no comparta datos de pago por el chat.

## Retención y borrado

- Retención por defecto: 30 días desde la última actividad de la conversación, configurable con `RETENTION_DAYS`.
- `make purge` borra las conversaciones más antiguas (historial, turnos y trazas) y sus ficheros `traces/<id>.jsonl`, y las derivaciones creadas antes de esa fecha con su entrada del outbox.
- `make purge DRY_RUN=1` solo cuenta lo que borraría; `make purge DAYS=7` cambia la retención en esa ejecución.
- La purga no es automática: en producción se programaría una vez al día (cron o un workflow de n8n).

## Seguridad básica del servicio

- Claves solo en variables de entorno (`.env`, nunca en el repositorio); los endpoints `/internal` exigen `X-Internal-Key`.
- CORS limitado a `CORS_ORIGINS` (por defecto el origen de la propia demo).
- Límite de 30 peticiones por minuto e IP (`RATE_LIMIT_PER_MINUTE`), que responde 429 con `Retry-After`; `/health` queda fuera.
- Cabeceras en todas las respuestas: `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` y una `Content-Security-Policy` que solo permite el propio origen.
- El log de cada petición guarda método, ruta, estado, latencia y `trace_id`, nunca la cadena de consulta ni el cuerpo. El log de acceso de uvicorn, que sí imprime la URL completa, queda desactivado, y los valores con codificación URL (`%40`) se decodifican antes de redactarlos.
