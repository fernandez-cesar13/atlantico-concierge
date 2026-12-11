# Coste y latencia

Generado con `make cost-report` (`eval/cost.py`) a partir de `summary.json` y `results.jsonl` de las ejecuciones de `eval/results/`. No se edita a mano: un test comprueba que coincide con lo que escribe el generador. Método: sección 18 de `docs/spec.md`.

## Medición

Ejecución [`20261210T175719Z_v1`](../eval/results/20261210T175719Z_v1/report.md) del 2026-12-10: prompt `v1`, modelo `grok-4.7`, modo record, 50 conversaciones con 52 turnos, juez LLM con 100 veredictos. Hubo 1 turno con error del proveedor, sin tokens: las medias de tokens no lo cuentan y el coste por conversación es la media de las 49 de 50 conversaciones con coste registrado. La latencia sí cuenta todos los turnos.

| Métrica | Valor |
|---|---|
| Tokens de entrada por turno (media) | 6702 |
| Tokens de salida por turno (media) | 100 |
| Coste por conversación (media) | 0,0146 USD |
| Coste por conversación (p95) | 0,0227 USD |
| Latencia del turno (p50) | 4,6 s |
| Latencia del turno (p95) | 10,7 s |
| Coste de la ejecución: agente | 0,7143 USD |
| Coste de la ejecución: juez | 0,4536 USD |
| Coste de la ejecución: total | 1,1680 USD |

## Estimación mensual

1000 conversaciones al mes costarían unos **14,58 USD** en llamadas al modelo. Es una extrapolación lineal del coste medio por conversación medido arriba, no una medición: supone conversaciones como las del dataset (52 turnos en 50 conversaciones), el mismo modelo y los mismos precios. Conversaciones más largas, otro modelo o la traducción de la consulta (D-024) cambian la cifra.

## Qué se mide

- Tokens: suma de las llamadas al modelo de cada turno (el bucle de herramientas puede hacer varias), tal como los guarda la traza del turno.
- Coste: tokens por los precios de `config/pricing.yaml`, con la fecha de lectura de cada precio anotada en ese fichero. No incluye las embeddings de la consulta ni del índice.
- Latencia: el turno completo medido por el harness (detección de idioma, recuperación, modelo, herramientas y guardrails). En modo replay sería la latencia grabada del modelo.
- Juez: el coste de las llamadas del juez LLM (corrección y fundamentación) de toda la ejecución.
- El modelo medido no es Claude Haiku 5.5 en Bedrock, que está bloqueado en la cuenta (D-020): con Bedrock hay que repetir la medición.

## Muestras de 10 casos

Ejecuciones en vivo sobre los mismos 10 casos elegidos al azar, con las que se escribió el prompt v2 (`prompts/CHANGELOG.md`). Muestra pequeña: sirve para ver el orden de magnitud con otro modelo, no para comparar con la ejecución completa.

| Ejecución | Fecha | Prompt | Modelo | Casos | Turnos | Tokens entrada / salida por turno | Coste medio por conversación | Latencia p50 / p95 | Coste del juez |
|---|---|---|---|---|---|---|---|---|---|
| [`20261211_random10_translation`](../eval/results/20261211_random10_translation/report.md) | 2026-12-11 | `v1` | `gpt-6-luna` | 10 | 10 | 4621 / 79 | 0,0005 USD | 3,5 s / 4,9 s | 0,0022 USD |
| [`20261211_random10_v2`](../eval/results/20261211_random10_v2/report.md) | 2026-12-11 | `v2` | `gpt-6-luna` | 10 | 10 | 4505 / 79 | 0,0005 USD | 3,6 s / 4,7 s | 0,0021 USD |
