# Guion del vídeo de demo (2 minutos)

Basado en la sección 15 de `docs/spec.md`. Objetivo: que un responsable no técnico entienda el valor en 2 minutos y uno técnico vea la solidez. Lo graba César, con su voz o con subtítulos. Ensayar dos veces antes de grabar.

## Preparación

1. En `.env` (lo rellena César): el modelo sin AWS que se vaya a enseñar (por ejemplo `LLM_PROVIDER=openai` con `gpt-6-luna`, D-022, o `xai` con `grok-4.7`, D-020), `EMBEDDING_PROVIDER=openai`, `RAG_MIN_SCORE=0.50`, `RAG_QUERY_TRANSLATION=true` (para que el gallego y el inglés encuentren el corpus, D-024) y `DEBUG_TRACE=true` (panel de traza).
2. `make demo` y esperar a que todos los servicios estén sanos.
3. Abrir en pestañas: la demo con el panel de traza (`http://localhost:8000/?trace=1`), Mailpit (`http://localhost:8025`), n8n con el workflow `daily_manager_summary` (`http://localhost:5678`), el README en GitHub con la tabla de resultados y la portada del repositorio.
4. Una conversación nueva por escena (recargar la página), para que una escena no influya en la siguiente.
5. Ensayo: si el asistente no responde como dice el guion, se cambia la pregunta o el texto de la voz, nunca se edita el vídeo para aparentar otro resultado. Las fechas de la reserva funcionan con `FIXED_TODAY=2026-12-14`, el valor de `.env.example`.

## Escenas

| Tiempo | Pantalla | Texto (voz) |
|---|---|---|
| 0:00 a 0:10 | Título "Atlántico Concierge" y aviso "Hotel y datos ficticios" | "Soy César. Esto es un asistente de huéspedes para un hotel ficticio: contesta con información fiable, reserva y avisa a recepción cuando hace falta." |
| 0:10 a 0:35 | Chat en gallego: "Bos días, ten aparcadoiro o hotel? Canto custa?"; se pulsa el chip de la cita | "Pregunto en gallego. Responde en gallego, con el precio y la fuente. Si pulso la cita, veo el fragmento del documento del que sale." |
| 0:35 a 0:50 | "¿Hay un cajero automático en el hotel?" | "Si no está en la documentación, no se lo inventa: lo dice y ofrece pasar el caso a recepción." |
| 0:50 a 1:15 | Chat en inglés: "Hi, do you have a double room for 2 adults from 18 to 20 December?", después "Yes, go ahead" y los datos que pida; panel de traza con `check_availability` y `create_booking_request` | "En inglés pide una habitación. Consulta disponibilidad y precio en la API, me resume todo y solo crea la solicitud cuando confirmo. En la traza se ve qué herramienta llamó y con qué datos." |
| 1:15 a 1:35 | "La habitación de al lado hace muchísimo ruido y no puedo dormir. Estoy en la 305." Banner de derivación; Mailpit con el email recibido; pantalla breve de n8n | "Una queja por ruido: el asistente se disculpa, abre un caso y n8n avisa a recepción con el resumen y la urgencia. Cada mañana, otro flujo envía al gerente el resumen del día." |
| 1:35 a 1:50 | Tablas de resultados y de coste del README | "Lo he medido con 50 casos de prueba: acierto, respuestas inventadas, herramientas correctas, latencia y coste por conversación. Estos son los números reales, también los que no llegan al objetivo." |
| 1:50 a 2:00 | Portada del repositorio en GitHub | "El modelo se cambia con una variable: Bedrock, OpenAI, Azure OpenAI o Grok. El código y los resultados son públicos. Gracias." |

Los números de la escena de resultados se leen en pantalla, en el README final (tablas generadas con `make eval-readme` y `make cost-report`); la voz no dice ninguna cifra. Si se publica una ejecución nueva antes de grabar, se graba con su tabla.

## Después de grabar

1. Comprobar que dura 2:00 como máximo.
2. Subirlo a YouTube como "no listado" (o a otro sitio con enlace público).
3. En la sección "Demo" del README, sustituir la línea del vídeo pendiente por el enlace, y añadirlo a `docs/cv_and_letter_bullets.md` en la frase de la carta que lo menciona.
