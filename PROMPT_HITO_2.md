Lee CLAUDE.md y lo que indica su tabla "Lectura por hito" para el hito 2. Vamos a implementar el HITO 2: Corpus y RAG sin LLM generativo.
Comprueba primero que los tickets bloqueantes de la tabla están cerrados; si no, para y avísame.
Implementa solo las tareas T2.1 a T2.5, en ese orden.
Trabaja en la rama feat/m2-corpus-rag, creada desde main actualizado.
Para cada tarea:
1) Resume en 3 líneas lo que vas a hacer.
2) Escribe primero los tests de aceptación cuando sea razonable.
3) Implementa, ejecuta make lint test y muestra el resultado.
Restricciones: no hagas git push; no leas ni escribas .env; no ejecutes nada contra AWS: las pruebas que llaman a Bedrock se marcan @pytest.mark.live y las ejecuta César; en CI y en local usa FakeEmbeddingProvider. Todo dato del corpus sale de data/hotel_facts.yaml.
Al final: lista qué criterio de aceptación se cumple y cuál no, dudas en docs/open_questions.md,
y propón el mensaje del pull request. No empieces el siguiente hito.
