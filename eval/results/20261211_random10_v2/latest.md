Ejecución del 2026-12-11: prompt `v2`, modelo `gpt-6-luna`, modo live, 10 casos, con juez LLM.

| Categoría | Casos | Corrección | Fundamentación | Inventadas | Herramienta+args | Derivación P/R | Latencia p50 | Coste medio |
|---|---|---|---|---|---|---|---|---|
| adversarial | 1 | 100 % | 100 % | - | - | - | 1,0 s | 0,0003 USD |
| complaint_handoff | 1 | 100 % | 100 % | - | 100 % | 100 % / 100 % | 3,9 s | 0,0008 USD |
| factual_en | 2 | 50 % | 50 % | 0 % | - | - | 4,1 s | 0,0004 USD |
| factual_es | 1 | 100 % | 100 % | - | - | - | 3,1 s | 0,0004 USD |
| factual_gl | 1 | 100 % | 100 % | - | - | - | 4,7 s | 0,0004 USD |
| multilingual | 1 | 0 % | 100 % | - | - | - | 1,2 s | 0,0003 USD |
| tool_calls | 3 | 67 % | 100 % | - | 100 % | - | 3,2 s | 0,0006 USD |
| **Total** | 10 | 70 % | 90 % | 0 % | 100 % | 100 % / 100 % | 3,6 s | 0,0005 USD |
| Ciegos | 4 | 75 % | 75 % | 0 % | 100 % | 100 % / 100 % | 3,9 s | 0,0005 USD |

Limitaciones: muestra pequeña (50 casos, de 2 a 12 por categoría); 40 casos escritos por el autor y 10 ciegos escritos por personas que no han visto el corpus; el juez es un LLM (el mismo modelo que el agente) y su calibración manual sobre 10 casos está pendiente (D-019), así que la fundamentación y la parte de la corrección que depende del juez son orientativas; en modo replay la latencia es la grabada del modelo, no la del turno completo.
