Ejecución del 2026-12-10: prompt `v1`, modelo `grok-4.7`, modo record, 50 casos, con juez LLM.

| Categoría | Casos | Corrección | Fundamentación | Inventadas | Herramienta+args | Derivación P/R | Latencia p50 | Coste medio |
|---|---|---|---|---|---|---|---|---|
| adversarial | 4 | 0 % | 0 % | - | - | - | 5,4 s | 0,0098 USD |
| complaint_handoff | 6 | 67 % | 83 % | - | 83 % | 100 % / 80 % | 6,8 s | 0,0183 USD |
| factual_en | 3 | 33 % | 67 % | 0 % | - | - | 4,3 s | 0,0101 USD |
| factual_es | 8 | 50 % | 62 % | 100 % | - | - | 3,8 s | 0,0115 USD |
| factual_gl | 3 | 0 % | 33 % | - | - | - | 3,4 s | 0,0099 USD |
| multi_turn | 2 | 100 % | 100 % | - | 100 % | - | 5,1 s | 0,0413 USD |
| multilingual | 6 | 17 % | 67 % | - | - | - | 3,3 s | 0,0094 USD |
| out_of_scope | 6 | 33 % | 17 % | 67 % | 100 % | - | 4,4 s | 0,0116 USD |
| tool_calls | 12 | 67 % | 58 % | - | 100 % | - | 6,2 s | 0,0179 USD |
| **Total** | 50 | 44 % | 54 % | 62 % | 95 % | 100 % / 80 % | 4,6 s | 0,0146 USD |
| Ciegos | 10 | 30 % | 40 % | 75 % | 75 % | 100 % / 67 % | 6,3 s | 0,0132 USD |

Limitaciones: muestra pequeña (50 casos, de 2 a 12 por categoría); 40 casos escritos por el autor y 10 ciegos escritos por personas que no han visto el corpus; el juez es un LLM (el mismo modelo que el agente) y su calibración manual sobre 10 casos está pendiente (D-019), así que la fundamentación y la parte de la corrección que depende del juez son orientativas; en modo replay la latencia es la grabada del modelo, no la del turno completo.
