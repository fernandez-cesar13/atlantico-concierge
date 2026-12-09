Lee CLAUDE.md y lo que indica su tabla "Lectura por hito" para el hito 4. Vamos a implementar el HITO 4: Agente con herramientas y derivación.
Comprueba primero que los tickets bloqueantes de la tabla están cerrados; si no, para y avísame.
Implementa solo las tareas T4.1 a T4.6, en ese orden.
Trabaja en la rama feat/m4-tools-handoff, creada desde main actualizado.
Para cada tarea:
1) Resume en 3 líneas lo que vas a hacer.
2) Escribe primero los tests de aceptación cuando sea razonable.
3) Implementa, ejecuta make lint test y muestra el resultado.
Restricciones: no hagas git push; no leas ni escribas .env; el webhook de n8n se simula con un mock (n8n real llega en el hito 5); las pruebas automáticas usan FakeProvider guionizado; las 4 conversaciones manuales de T4.6 pueden usar Bedrock con el perfil local, avisando antes y anotando el coste.
Al final: lista qué criterio de aceptación se cumple y cuál no, dudas en docs/open_questions.md,
y propón el mensaje del pull request. No empieces el siguiente hito.
