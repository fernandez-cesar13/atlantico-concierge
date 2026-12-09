Lee CLAUDE.md y lo que indica su tabla "Lectura por hito" para el hito 3. Vamos a implementar el HITO 3: Capa LLM y chat con RAG.
Comprueba primero que los tickets bloqueantes de la tabla están cerrados; si no, para y avísame.
Implementa solo las tareas T0.3 (aplazada del hito 0) y después T3.1 a T3.5, en ese orden.
Trabaja en la rama feat/m3-llm-chat, creada desde main actualizado.
Para cada tarea:
1) Resume en 3 líneas lo que vas a hacer.
2) Escribe primero los tests de aceptación cuando sea razonable.
3) Implementa, ejecuta make lint test y muestra el resultado.
Restricciones: no hagas git push; no leas ni escribas .env ni ficheros de credenciales; las llamadas reales a Bedrock solo con el perfil local de AWS y solo para los criterios de aceptación que las exigen (check_env --check-bedrock, las 5 preguntas manuales de T3.4 y la calibración de RAG_MIN_SCORE); avisa antes de cada tanda y anota el coste. Aplica Q-012 (thinking desactivado, temperature opcional, historial que solo se amplía) y usa siempre el perfil de inferencia eu., nunca el id del modelo a secas.
Al final: lista qué criterio de aceptación se cumple y cuál no, dudas en docs/open_questions.md,
y propón el mensaje del pull request. No empieces el siguiente hito.
