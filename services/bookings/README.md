# API de reservas simulada

Servicio FastAPI del Hotel Atlántico Vigo (ficticio) en el puerto 8001. Implementa el contrato de la sección 7.1 de `docs/spec.md`, con las aclaraciones de `docs/open_questions.md` (Q-001 a Q-003, Q-015 y Q-016). Los precios, capacidades y reglas salen de `data/hotel_facts.yaml`.

## Arranque

Desde la raíz del repositorio:

```bash
make sync
export BOOKINGS_API_KEY=dev-key FIXED_TODAY=2026-12-14 ENV=dev
uv run uvicorn bookings.main:create_app --factory --port 8001
```

Si `BOOKINGS_DB_PATH` (por defecto `bookings.sqlite3`) no existe, se crea y se siembra al arrancar. Para sembrar de nuevo a mano:

```bash
uv run python -m bookings.seed
```

Con Docker (el contexto de construcción es la raíz del repositorio):

```bash
docker build -f services/bookings/Dockerfile -t atlantico-bookings .
docker run --rm -p 8001:8001 -e BOOKINGS_API_KEY=dev-key -e FIXED_TODAY=2026-12-14 -e ENV=dev atlantico-bookings
```

## Variables de entorno

| Variable | Uso |
|---|---|
| `BOOKINGS_API_KEY` | Obligatoria. Valor de la cabecera `X-API-Key`. Sin ella el servicio no arranca |
| `BOOKINGS_DB_PATH` | Archivo SQLite. En la imagen, `/data/bookings.sqlite3` (volumen `/data`) |
| `FIXED_TODAY` | Fecha fija de "hoy" (`2026-12-14` en pruebas y evaluación). Sin ella, fecha real en UTC |
| `ENV` | Con `dev` se habilita `POST /v1/_test/reset`. Por defecto se considera `prod` |
| `HOTEL_FACTS_PATH` | Opcional. Por defecto, `data/hotel_facts.yaml` del repositorio |

## Reservas de ejemplo para la demo

La siembra es determinista: 40 reservas, de `HAV-2026-0001` a `HAV-2026-0040`.

| Código | Apellido | Estado | Para qué sirve |
|---|---|---|---|
| `HAV-2026-0007` | Carballo | `confirmed` | SUP con desayuno del 15 al 18/12/2026, 421,50 € (Q-002). Late check-out aprobado |
| `HAV-2026-0008` | Domínguez | `confirmed` | Apellido con tilde: `dominguez` también lo encuentra |
| `HAV-2026-0005` | Rial | `requested` | Late check-out rechazado con `booking_not_confirmed` |

Las noches del 28/12/2026 al 03/01/2027 tienen todas las SUP y SUI ocupadas (reservas `HAV-2026-0009` a `HAV-2026-0040`), para probar "sin disponibilidad" y las alternativas.

## Ejemplos con `curl`

```bash
KEY="X-API-Key: dev-key"
API=http://localhost:8001

# Estado (sin clave)
curl -s $API/health
# {"status":"ok","today":"2026-12-14"}

# Disponibilidad: ejemplo de referencia, 3 noches en STD, total 299,25 € (Q-001)
curl -s -H "$KEY" "$API/v1/availability?check_in=2026-12-20&check_out=2026-12-23&adults=2&room_type=STD"

# Semana agotada: options vacío y alternativas (STD y FAM)
curl -s -H "$KEY" "$API/v1/availability?check_in=2026-12-28&check_out=2027-01-04&adults=2&room_type=SUP"

# Solicitud de reserva (201; repetir con la misma Idempotency-Key devuelve 200 y la misma respuesta)
curl -s -H "$KEY" -H "Content-Type: application/json" -H "Idempotency-Key: demo-1" \
  -d '{"guest":{"first_name":"Marta","last_name":"Pereira","email":"marta@example.com","language":"gl"},
       "check_in":"2026-12-20","check_out":"2026-12-23","adults":2,"room_type":"STD",
       "rate_plan":"room_only","accepted_cancellation_policy":true}' \
  $API/v1/booking-requests

# Consulta de una reserva (el apellido no distingue mayúsculas ni tildes)
curl -s -H "$KEY" "$API/v1/bookings/HAV-2026-0007?last_name=carballo"

# Late check-out a las 14:00: aprobado con tarifa de 25 €
curl -s -H "$KEY" -H "Content-Type: application/json" \
  -d '{"last_name":"Carballo","requested_time":"14:00"}' \
  $API/v1/bookings/HAV-2026-0007/late-checkout

# Restablecer los datos sembrados (solo con ENV=dev)
curl -s -X POST -H "$KEY" $API/v1/_test/reset
```

## Errores

Todos los errores tienen el mismo formato:

```json
{ "error": { "code": "invalid_dates", "message": "check_out must be after check_in", "details": {} } }
```

| Código | HTTP | Cuándo |
|---|---|---|
| `unauthorized` | 401 | Falta `X-API-Key` o no coincide |
| `validation_error` | 422 | Parámetros o cuerpo con formato incorrecto (`details.errors`), email no válido, política de cancelación no aceptada |
| `invalid_dates` | 422 | `check_out` no posterior a `check_in`, más de 14 noches o `check_in` anterior a hoy |
| `invalid_party` | 422 | Ningún tipo de habitación admite al grupo (o el tipo pedido no lo admite, al crear una reserva) |
| `no_availability` | 409 | Al crear una reserva, el tipo pedido está agotado (`details.alternatives`) |
| `booking_not_found` | 404 | Código inexistente o apellido incorrecto (mismo mensaje en los dos casos) |
| `late_checkout_denied` | 409 o 422 | Reserva no confirmada (409) u hora fuera de 12:00 a 16:00 (422); motivo en `details.reason` |

## OpenAPI

El esquema se exporta a `docs/openapi_bookings.json`. Un test falla si el archivo no coincide con la aplicación:

```bash
make openapi                                       # regenera el archivo
uv run python -m bookings.openapi_export --check   # solo comprueba
```

## Pruebas

```bash
make test
# Cobertura de ramas de la regla de late check-out (T1.4)
uv run pytest services/bookings/tests/test_late_checkout.py --cov=bookings.late_checkout --cov-branch
```
