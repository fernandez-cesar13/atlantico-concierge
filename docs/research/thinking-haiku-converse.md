# Thinking adaptativo de Claude Haiku 5.5 en el bucle de herramientas con Converse

Investigación para el issue #9 (bloquea la decisión #5; hito 3, T3.1; spec secciones 5.1 y 8.4).
Fuentes leídas el 2026-12-09. Solo fuentes primarias: guía de usuario y referencia de API de Amazon Bedrock, referencia de boto3 y documentación de Anthropic (platform.claude.com). No se ha llamado a AWS ni se han usado credenciales: nada de lo que sigue está probado contra la cuenta.
Contexto previo: `docs/research/bedrock-modelos-ue.md`.

## Respuesta corta

- **Desactivar**: en Converse se manda `additionalModelRequestFields={"thinking": {"type": "disabled"}}`. Omitir el campo **no** lo desactiva (Haiku 5.5 piensa por defecto) y `"enabled"` con `budget_tokens` devuelve 400. `disabled` solo vale con esfuerzo `low`, `medium` o `high`; con `xhigh` o `max` da 400.
- **Limitar sin desactivar**: `additionalModelRequestFields={"output_config": {"effort": "low"}}` (por defecto `medium`). El esfuerzo es orientativo, no un presupuesto de tokens. El único tope duro es `maxTokens`, que incluye thinking y texto.
- **Facturación**: los tokens de thinking se facturan como tokens de **salida**, aunque el texto del thinking no se devuelva (en Haiku 5.5 el `display` por defecto es `omitted`). En Converse, `usage.outputTokens` es el total; `TokenUsage` **no** tiene un campo con el desglose de thinking (el Messages nativo sí: `usage.output_tokens_details.thinking_tokens`).
- **Si se deja activo**: cada turno del asistente se devuelve tal cual, incluidos los bloques `reasoningContent` (con `text` vacío y `signature`), sin reordenar ni editar nada, y sin cambiar `system`, `tools` ni mensajes anteriores. En Haiku 5.5 la firma está ligada a modelo, prefijo de la conversación y cuenta de AWS; para cuentas que usaron Claude en Bedrock por primera vez desde el 31 de agosto de 2026 (como la del proyecto), un prefijo cambiado da **400**.
- **`toolChoice`**: Haiku 5.5 acepta `auto`, `any` y `tool` con thinking adaptativo; con `any` o `tool` la respuesta empieza por la llamada y sin thinking. (Opus 5.5 y Sonnet 5.5, en cambio, rechazan el uso forzado.)
- **`temperature`: hallazgo importante, independiente del thinking.** En Haiku 5.5 cualquier valor no por defecto de `temperature`, `top_p` o `top_k` devuelve **400 en todas las peticiones**, con o sin thinking. La spec manda `temperature=0.2` (agente) y `temperature=0` (juez): ambas peticiones fallarían. Hay que dejar de enviar `temperature` a este modelo.
- **Coste y latencia**: un turno de 3.000 tokens de entrada y 250 de salida cuesta unos 0,00047 USD sin thinking (perfil `eu.`). Cada 500 tokens de thinking añaden 0,000275 USD (+59 %) y alargan la generación en la misma proporción que los tokens de salida (la salida pasa de 250 a 750 tokens). En euros es irrelevante para el presupuesto; en latencia sí se nota.
- **Recomendación**: agente con `thinking: disabled` y `effort` explícito (empezar en `medium`, probar `low` en la evaluación), sin `temperature`; el bucle conserva igualmente los `reasoningContent` si aparecen. Juez sin `temperature`, con thinking adaptativo o desactivado según la evaluación. Detalle en la sección 7.

## 1. Cómo se desactiva o limita el thinking en Converse

### 1.1 Comportamiento por defecto y valores admitidos

Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/claude-messages-adaptive-thinking.html (leído 2026-12-09)

- "Adaptive thinking is on by default on Claude 5 and later models. A request that omits the `thinking` field runs with adaptive thinking." Y: "Omitting the `thinking` field doesn't turn thinking off, and neither does a zero or reduced `budget_tokens` (`"enabled"` returns a 400 error on these models). To turn thinking off where the model allows it, send `"thinking": {"type": "disabled"}`".
- Tabla "Thinking configuration by model", fila Claude Haiku 5.5: sin campo `thinking` = adaptativo; `"adaptive"` = adaptativo; `"enabled"` con `budget_tokens` = 400; `"between_tools"` = 400; `"disabled"` = "Thinking off at high effort or below". Combinado con `xhigh` o `max` devuelve 400 (`output_config.effort 'xhigh' is not supported when thinking is disabled on this model`). Un 400 aquí es una `ValidationException`.
- La ficha del modelo lo resume igual: "adaptive thinking is on by default and can be turned off; effort level configurable (low, medium, high, xhigh, max; default: medium; effort capped at high when thinking is disabled)". Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html (leído 2026-12-09)
- Anthropic confirma lo mismo para Haiku 5.5: acepta `thinking: {type: "disabled"}` con esfuerzo `high` o inferior. Fuente: https://platform.claude.com/docs/en/build-with-claude/thinking (leído 2026-12-09)

### 1.2 Dónde van los campos en Converse

Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/claude-messages-adaptive-thinking.html, sección "Using adaptive thinking with the Converse API" (leído 2026-12-09)

- "When using the Converse API, pass the `thinking` and `effort` parameters inside `additionalModelRequestFields`."
- `effort` va dentro de un objeto `output_config` separado, **no** dentro de `thinking`. Ponerlo dentro de `thinking` da 400: `thinking.adaptive.effort: Extra inputs are not permitted`.
- `display` (`omitted` por defecto en Claude 5, o `summarized`) va dentro de `thinking` y no es válido con `type: "disabled"`. Se factura el thinking completo sea cual sea el `display`.

### 1.3 Ejemplo boto3 (no ejecutado)

Construido a partir de los ejemplos de la página anterior y de la sintaxis de `converse` en boto3 (https://docs.aws.amazon.com/boto3/latest/reference/services/bedrock-runtime/client/converse.html, leído 2026-12-09):

```python
import boto3

client = boto3.client("bedrock-runtime", region_name="eu-west-1")

response = client.converse(
    modelId="eu.anthropic.claude-haiku-5-5",
    system=[{"text": SYSTEM_PROMPT}],
    messages=messages,
    toolConfig={"tools": TOOLS, "toolChoice": {"auto": {}}},
    # Sin temperature, topP ni topK: Haiku 5.5 devuelve 400 con valores no por defecto (sección 4.2).
    inferenceConfig={"maxTokens": 700},
    additionalModelRequestFields={
        "thinking": {"type": "disabled"},   # desactivar (solo con effort low, medium o high)
        "output_config": {"effort": "medium"},
    },
)
```

Variante para limitar sin desactivar:

```python
additionalModelRequestFields={
    "thinking": {"type": "adaptive"},       # equivale a omitir "thinking"
    "output_config": {"effort": "low"},
}
```

### 1.4 Qué hace cada palanca

- `effort` afecta a **todos** los tokens de salida (texto, llamadas a herramientas y thinking), con o sin thinking. A menor esfuerzo, menos llamadas a herramientas y más escuetas. `medium` es el valor por defecto en Haiku 5.5; `low` es "the cheapest and fastest level. Use it for chat, short tool tasks, and simple, high-volume requests"; `high` "for knowledge work, longer agent tasks, and strict instruction following". Fuentes: https://platform.claude.com/docs/en/build-with-claude/effort y https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5 (leídos 2026-12-09)
- Pedir en el prompt que no piense **no funciona** en Haiku 5.5: "In Anthropic's testing, telling Claude Haiku 5.5 in the prompt to answer directly didn't stop it from thinking." Fuente: https://platform.claude.com/docs/en/build-with-claude/thinking-steering-and-cost (leído 2026-12-09). AWS lo repite en la página de adaptive thinking.
- Ningún nivel de esfuerzo garantiza ni impide un bloque de thinking en modo adaptativo; en un bucle de herramientas, las peticiones que solo procesan resultados de herramientas pueden saltarse el thinking. Fuente: página de adaptive thinking de AWS.
- Cambiar `thinking` (por ejemplo de `adaptive` a `disabled`) o el `effort` de nivel superior entre peticiones invalida la caché de prompts. Hay que elegir una configuración por conversación y mantenerla. Fuente: página de adaptive thinking de AWS, sección "Prompt caching".
- No se puede cambiar el modo de thinking en mitad de un turno con herramientas (un bucle de herramientas es un único turno del asistente). Si se hace, la API no da error: desactiva el thinking en silencio para esa petición. Fuente: https://platform.claude.com/docs/en/build-with-claude/thinking, sección "Thinking with tool use" (leído 2026-12-09)
- Efectos secundarios documentados de `disabled` en Haiku 5.5:
  - Con thinking desactivado y salida JSON estructurada, el modelo puede saltarse una llamada a herramienta que necesita. Fuente: guía de prompting de Haiku 5.5 (arriba). No afecta al agente de la spec (no pide `output_config.format`), sí habría que vigilarlo si el agente o el juez usan structured outputs junto con herramientas.
  - "Claude Haiku 5.5 sometimes writes reasoning-like text in the reply that users see. This occurs more often with thinking off or at `low` effort." Remedio que propone Anthropic: thinking adaptativo y `medium`. Misma fuente. Es un riesgo para la experiencia del huésped que la evaluación debe medir.
  - Con `disabled`, el esfuerzo no se puede cambiar a mitad de conversación (cambio por mensaje en beta): da 400. Fuente: página de adaptive thinking de AWS.

## 2. Facturación y `usage` en Converse

- "Thinking tokens are billed as output tokens." Y: "You're billed for the full thinking tokens regardless of the `display` value." Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/claude-messages-adaptive-thinking.html (leído 2026-12-09)
- El Messages nativo devuelve el desglose en `usage.output_tokens_details.thinking_tokens`; "`output_tokens` remains the total used for billing". Misma fuente, y https://platform.claude.com/docs/en/build-with-claude/thinking-steering-and-cost (leído 2026-12-09).
- La respuesta de Converse usa `TokenUsage`, cuyos campos son `inputTokens`, `outputTokens`, `totalTokens`, `cacheReadInputTokens`, `cacheWriteInputTokens` y `cacheDetails`. **No hay campo de tokens de thinking.** `outputTokens` es "The number of tokens that the model generated for the request". Fuente: https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_TokenUsage.html (leído 2026-12-09)
- Converse descarta por defecto los campos nativos del modelo; se pueden pedir con `additionalModelResponseFieldPaths` (punteros JSON, RFC 6901), que se devuelven en `additionalModelResponseFields`; un puntero válido que no exista se ignora en silencio. Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html (leído 2026-12-09). **No verificado**: si `["/usage/output_tokens_details/thinking_tokens"]` funciona para Haiku 5.5. Probarlo es barato y no rompe nada.
- En Haiku 5.5 los bloques de thinking de turnos anteriores **se quedan en contexto** y cuentan como entrada (Haiku 4.5 solo conservaba los del último turno). Fuentes: https://platform.claude.com/docs/en/build-with-claude/thinking, sección "Thinking block preservation by model", y https://platform.claude.com/docs/en/models/haiku-5-5/whats-new-haiku-5-5 (leídos 2026-12-09)
- Con thinking activo, la API añade automáticamente un prompt de sistema especializado (no dice cuántos tokens en Claude 5; para modelos anteriores AWS hablaba de 28 o 29). Fuentes: https://platform.claude.com/docs/en/build-with-claude/thinking-steering-and-cost y https://docs.aws.amazon.com/bedrock/latest/userguide/claude-messages-extended-thinking.html (leídos 2026-12-09)

## 3. Si el thinking sigue activo: qué exige el bucle de herramientas

### 3.1 Forma del bloque en Converse

Fuentes: https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ReasoningContentBlock.html, https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ReasoningTextBlock.html, https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ContentBlock.html y la sintaxis de boto3 citada arriba (leídos 2026-12-09)

El thinking llega en `output.message.content` como un `ContentBlock` con la clave `reasoningContent`, que es una unión (solo uno de los dos miembros):

```python
# Thinking normal. Con display "omitted" (defecto de Haiku 5.5) el texto llega vacío.
{"reasoningContent": {"reasoningText": {"text": "", "signature": "EqQB..."}}}

# Thinking redactado por seguridad (bytes opacos).
{"reasoningContent": {"redactedContent": b"..."}}
```

- `reasoningText.text` es obligatorio (string) y `signature` es opcional en el esquema. Descripción de `signature`: "If you pass a reasoning block back to the API in a multi-turn conversation, include the text and its signature unmodified."
- Guía de Converse: "The `signature` field is a hash of all the messages in the conversation and is a safeguard against tampering of the reasoning used by the model. You must include the signature and all previous messages in subsequent `Converse` requests. If any of the messages are changed, the response throws an error." Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html (leído 2026-12-09)
- En streaming (`ConverseStream`), el razonamiento llega en `contentBlockDelta` como `reasoningContent` y hay que reconstruir el bloque con su `signature` antes de devolverlo. Misma fuente.

### 3.2 Reglas para devolver los turnos

- **Dentro de un turno con herramientas (obligatorio)**: al devolver el `toolResult`, el mensaje del asistente anterior va **completo y sin modificar**, con sus `reasoningContent` junto a los `toolUse`. La secuencia de bloques de thinking del último mensaje del asistente no se puede reordenar, editar ni recortar parcialmente; un bloque modificado da 400. Fuente: https://platform.claude.com/docs/en/build-with-claude/thinking, "Preserving thinking blocks" (leído 2026-12-09)
- **Bloques vacíos**: "Replay assistant turns exactly as they were returned, including thinking blocks with empty `thinking` text [...] A serializer that skips empty thinking blocks silently removes the model's earlier reasoning." Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/claude-messages-thinking-block-binding.html (leído 2026-12-09). Implicación para el código: un `ContentBlock` interno que descarte bloques con texto vacío rompe el protocolo.
- **Bloques redactados**: también hay que devolverlos; filtrar solo por "thinking" pierde los `redacted_thinking` (en Converse, `redactedContent`). Fuente: https://platform.claude.com/docs/en/build-with-claude/thinking, "Redacted thinking blocks".
- **Entre turnos de usuario (opcional)**: fuera del uso de herramientas se pueden omitir bloques de thinking de turnos anteriores, "but not a block between two that you keep". AWS: "Removing thinking blocks from the start or end of the history, or removing all of them, is valid. Removing a thinking block from the middle invalidates every later thinking block." Anthropic recomienda devolverlo todo. Fuentes: https://platform.claude.com/docs/en/build-with-claude/thinking ("Thinking encryption") y la página de preserved thinking de AWS.
- No hace falta que cada turno del asistente empiece con thinking en modo adaptativo: un historial con turnos sin thinking es válido. Fuente: https://platform.claude.com/docs/en/build-with-claude/thinking-steering-and-cost, "Turn validation".

### 3.3 Vinculación de la firma (preserved thinking) en Haiku 5.5

Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/claude-messages-thinking-block-binding.html (leído 2026-12-09)

- Comprobaciones al reenviar un bloque en Haiku 5.5:
  - **Modelo**: un modelo que no puede leer el bloque lo descarta y la petición sigue adelante (los de Haiku 5.5 no los lee, por ejemplo, Claude Opus 5).
  - **Prefijo de la conversación**: `system`, `tools` y todo el contenido anterior al bloque deben ser idénticos a los de la petición que lo generó.
  - **Organización**: el bloque debe proceder de la misma cuenta de AWS (o del mismo grupo de clientes); si no, se descarta en silencio.
- Resultado por defecto de un prefijo distinto en Haiku 5.5: "For AWS accounts that first used Claude on Amazon Bedrock on or after August 31, 2026 (00:00 UTC), the request fails with a 400 error. For other accounts, the request succeeds and the block reaches the model unchanged." La cuenta del proyecto es nueva, así que se espera el 400. Comprobación sugerida por AWS: cambiar contenido anterior a un bloque y enviar sin `block_binding`.
- Cambios que invalidan bloques posteriores: editar mensajes anteriores, cambiar `system` o `tools`, "re-rendering an earlier message with different values (such as the current date)", cambiar resultados de herramientas anteriores. Cambios seguros: añadir mensajes al final y cambiar `output_config.effort`, `max_tokens`, `tool_choice`, `metadata` o `cache_control`.
- El error 400 es permanente para esa petición (reintentar no sirve). Salidas: quitar todos los bloques de thinking del historial y reenviar, o usar la beta `thinking-binding-controls-2026-08-01` con `thinking.block_binding.prefix_mismatch_behavior: "drop_block"`. En Converse, el valor beta y `block_binding` se pasan por `additionalModelRequestFields`. En Haiku 5.5 `block_binding` solo funciona con `thinking.type: "adaptive"`.

### 3.4 Riesgo concreto con la spec (sección 8.4)

El pseudocódigo hace `prompt.render(...)` en **cada** llamada del bucle y `history.build(conversation, user_message, docs, context_state)` en cada turno. Si `system` cambia entre llamadas (fecha, `context_state`, versión de prompt) o si el historial se reconstruye con contenido distinto al enviado antes (por ejemplo, otros fragmentos RAG inyectados en turnos previos), cualquier `reasoningContent` reenviado provoca 400 en esta cuenta. Además, el `LLMMessage` de la spec solo admite `text | tool_use | tool_result`, así que hoy el bucle **perdería** los bloques de razonamiento. Con thinking activo habría que (a) añadir un tipo `reasoning` opaco a `ContentBlock`, (b) renderizar `system` una sola vez por conversación y (c) hacer el historial estrictamente incremental.

## 4. Compatibilidad con `toolChoice` y `temperature`

### 4.1 `toolChoice`

- Converse admite `{"auto": {}}`, `{"any": {}}` y `{"tool": {"name": ...}}`. Fuente: https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ToolChoice.html (leído 2026-12-09). (La referencia dice que `tool` solo lo admiten "Anthropic Claude 3 and Amazon Nova models"; el texto parece no actualizado, no lo he podido contrastar.)
- Con thinking manual (`enabled`), solo `auto` o `none`. Con thinking adaptativo, el uso forzado se acepta salvo en Opus 5.5, Sonnet 5.5, Fable 5.2, Mythos 5.2, Fable 5.1 y Mythos 5.1. **Haiku 5.5 no está en esa lista**: "Claude Haiku 5.5 accepts a forced `tool_choice` (`any` or a named tool), but the response starts with the tool call and has no `thinking` block." Fuentes: https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide y https://platform.claude.com/docs/en/build-with-claude/thinking-tool-workflows (leídos 2026-12-09)
- Con thinking desactivado no hay restricción relacionada con el thinking.
- Cambiar `tool_choice` entre peticiones no invalida los bloques de thinking (sección 3.3).

### 4.2 `temperature` (afecta a la spec aunque se desactive el thinking)

- "On [...] Claude Haiku 5.5, non-default `temperature`, `top_p`, or `top_k` values return a 400 error on every request, regardless of whether thinking is used. On these models, the `top_p` default is `0.99`, so a `top_p` of `1` returns a 400 error, and so does a request that includes both `temperature` and `top_p`, even at their defaults." Fuente: https://platform.claude.com/docs/en/build-with-claude/thinking, "Sampling parameters" (leído 2026-12-09)
- Guía de migración a Haiku 5.5: "Remove `temperature`, `top_p`, and `top_k` from your requests." y "On Claude Haiku 5.5, omit `temperature`, `top_p`, and `top_k` and use prompting to guide the model's behavior instead." Fuente: https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide (leído 2026-12-09). La página "What's new" lo marca como cambio incompatible ("Sampling parameters can return an error").
- Bedrock: la documentación de AWS que he leído no lo repite para Haiku 5.5 (la página de parámetros de Messages sigue mostrando `temperature` de 0 a 1 con defecto 1), pero AWS remite a los requisitos del proveedor: "Third-party model provider requirements apply when you use `InvokeModel`, `InvokeModelWithResponseStream`, `Converse`, and `ConverseStream` operations, and may result in an error if not met." Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/inference-api-restrictions.html (leído 2026-12-09). La documentación de Anthropic marca Amazon Bedrock como plataforma soportada de esa misma página. **No verificado en la cuenta**: que Converse traduzca `inferenceConfig.temperature=0.2` a un 400 (lo esperable es que sí).
- Consecuencias: `temperature=0` en el juez (spec 10.2 y T7.4) y `temperature=0.2` en `LLMRequest` (spec 5.1) **no son posibles** con Haiku 5.5. La reproducibilidad no se puede apoyar en la temperatura: ya se apoya en los cassettes del `FakeProvider`, y para el juez habrá que aceptar algo de variación (o repetir la evaluación y promediar).

### 4.3 Otros cambios incompatibles cercanos (de paso)

- Prefill del asistente (terminar `messages` con un turno `assistant`): 400 en Haiku 5.5 incluso sin thinking. Fuente: guía de migración de Haiku 5.5. El juez no debe usar prefill para forzar JSON; usar structured outputs o una herramienta.
- `stop_reason: "refusal"` (en Converse, el `stopReason` correspondiente) por clasificadores de seguridad, sin fallback en servidor; y pedir al modelo que escriba su razonamiento en la respuesta puede provocar la categoría `reasoning_extraction`. Fuente: guía de prompting de Haiku 5.5. El prompt del agente no debe pedir etiquetas `<thinking>` ni similares. **No verificado**: el nombre exacto del valor de `stopReason` de Converse para este caso.
- El tokenizador de Haiku 5.5 cuenta aproximadamente un 30 % más de tokens que Haiku 4.5 para el mismo texto. Fuente: guía de migración.

## 5. Coste y latencia de un turno típico

Precios de Haiku 5.5 con perfil `eu.` (de `bedrock-modelos-ue.md`, sección 3.1): 0,11 USD por millón de tokens de entrada y 0,55 USD por millón de salida. Cálculo propio.

### 5.1 Una llamada (3.000 tokens de entrada)

| Escenario | Salida facturada | Coste entrada | Coste salida | Total | Respecto a sin thinking |
| --- | --- | --- | --- | --- | --- |
| Sin thinking, 150 de salida | 150 | 0,00033 | 0,0000825 | 0,00041 USD | |
| Sin thinking, 250 de salida | 250 | 0,00033 | 0,0001375 | 0,00047 USD | referencia |
| Sin thinking, 300 de salida | 300 | 0,00033 | 0,000165 | 0,00050 USD | |
| 250 de salida + 200 de thinking | 450 | 0,00033 | 0,0002475 | 0,00058 USD | +24 % |
| 250 de salida + 500 de thinking | 750 | 0,00033 | 0,0004125 | 0,00074 USD | +59 % |
| 250 de salida + 1.500 de thinking | 1.750 | 0,00033 | 0,0009625 | 0,0013 USD | +176 % |

- Los tokens de thinking (200, 500 y 1.500) son **supuestos**: no hay cifras publicadas de cuánto piensa Haiku 5.5 con esfuerzo `medium` en un turno así. Hay que medirlo (sección 6).
- En un bucle de dos llamadas, la segunda reenvía el thinking de la primera como entrada (0,11 USD por millón): 500 tokens de thinking añaden unos 0,000055 USD, despreciable. En conversaciones largas los bloques se acumulan como entrada porque Haiku 5.5 los conserva todos.
- Conversación de 4 turnos (hipótesis de la spec, sección 18): unos 0,0019 USD sin thinking y unos 0,003 USD con 500 tokens de thinking por llamada. Con el presupuesto de 5 USD, el coste no decide nada.

### 5.2 Latencia

- No he encontrado cifras primarias de tokens por segundo ni de tiempo hasta el primer token para Haiku 5.5 en Bedrock (ni en la ficha de AWS ni en Anthropic): **no verificado**.
- Lo que sí está documentado: el thinking se genera **antes** del texto, cuenta como salida y alarga la respuesta ("Model reasoning [...] does come with additional overhead, including increased latency and output tokens", https://docs.aws.amazon.com/bedrock/latest/userguide/inference-reasoning.html, leído 2026-12-09). `display: "omitted"` reduce latencia de transmisión pero no el coste ni la generación del thinking ("Omitting reduces latency, not cost", https://platform.claude.com/docs/en/build-with-claude/thinking).
- Estimación de orden de magnitud: si la latencia de un turno de 250 tokens visibles está dominada por la generación, 500 tokens de thinking la multiplican aproximadamente por 3 (750 tokens generados en lugar de 250), más el procesado de la entrada, que no cambia. En un bucle con herramientas se suma en cada llamada que piense.
- Medida práctica: `metrics.latencyMs` de la respuesta de Converse (`ConverseMetrics`) y `usage.outputTokens`, comparando `disabled` frente a `adaptive` con los mismos casos.

## 6. Qué medir en cuanto haya credenciales (hito 3)

1. Una petición mínima con `inferenceConfig.temperature=0.2` para confirmar el 400 en Converse.
2. Mismos 10 o 20 casos con `thinking: disabled` y con adaptativo `medium`: `outputTokens`, `latencyMs`, presencia de `reasoningContent` y calidad (citas, idioma, "no lo sé").
3. `additionalModelResponseFieldPaths=["/usage/output_tokens_details/thinking_tokens"]` para ver si Converse devuelve el desglose.
4. Con thinking adaptativo: un bucle de dos llamadas reenviando el `reasoningContent` intacto (debe ir bien) y otro cambiando `system` entre llamadas (se espera 400 en esta cuenta).

## 7. Recomendación para `BedrockProvider` y el bucle de herramientas

**Agente (chat con herramientas):**

1. **Desactivar el thinking**: `additionalModelRequestFields={"thinking": {"type": "disabled"}, "output_config": {"effort": BEDROCK_EFFORT}}`. Motivos: turnos cortos y guiados por RAG, sensibilidad a la latencia, `max_tokens=700` pensado para respuestas sin thinking, y sobre todo que la sección 8.4 vuelve a renderizar `system` y reconstruye el historial, lo que con thinking activo daría 400 en esta cuenta. Con `disabled` no hay `reasoningContent` que conservar ni vinculación de firmas.
2. **Esfuerzo explícito y configurable** (`BEDROCK_EFFORT`, por defecto `medium`). En la evaluación del hito 7, comparar `low` frente a `medium`, vigilando el texto con "razonamiento" visible y el seguimiento de reglas (citas, derivación). Fijar un único valor por conversación para no romper la caché.
3. **No enviar `temperature`** a Haiku 5.5. En el contrato (spec 5.1), `LLMRequest.temperature` pasa a `float | None = None`; `BedrockProvider` solo pone `inferenceConfig.temperature` si no es `None` y el modelo lo admite (lista o indicador por modelo en configuración). Los adaptadores de OpenAI y Azure pueden seguir usándola.
4. **`toolChoice`**: `auto` (el defecto). No hace falta forzar herramientas.
5. **Robustez del bucle aunque el thinking esté desactivado**, porque es barato y evita sorpresas si alguien cambia la configuración o el modelo:
   - Añadir a `ContentBlock` un tipo `reasoning` opaco que guarde el `reasoningContent` de Converse tal cual (incluidos `text` vacío, `signature` y `redactedContent`) y se reenvíe sin tocar en el mensaje del asistente.
   - Seleccionar bloques por tipo, nunca por posición (la respuesta puede empezar con razonamiento).
   - Renderizar `system` y `tools` una vez por conversación y construir el historial solo añadiendo al final; meter el contexto variable (fragmentos RAG, `context_state`) en el turno de usuario nuevo, no en `system` ni en turnos anteriores.
   - Tratar `stopReason` de rechazo como una ruta propia (derivación o mensaje de disculpa).
6. Si en el futuro se activa el thinking en el agente: subir `max_tokens` (thinking y texto comparten el tope), conservar los `reasoningContent` como en el punto 5 y no cambiar el modo de thinking en mitad de un turno.

**Juez (sin herramientas, una sola llamada):**

- Sin `temperature` (spec 10.2 y T7.4 deben cambiar `temperature=0` por "sin parámetros de muestreo; reproducibilidad por cassettes").
- El thinking no complica al juez (no hay bucle ni reenvío de bloques). Puede quedarse en adaptativo `medium` si mejora el acuerdo con la revisión manual, con `max_tokens` holgado; si se usa structured outputs para el JSON, no hay riesgo de saltarse herramientas porque no tiene ninguna. Sin prefill.

**Cambios sugeridos en la spec:**

- 5.1: `temperature: float | None = None` y nota de que Haiku 5.5 rechaza parámetros de muestreo; `BedrockProvider` manda `thinking` y `output_config.effort` por `additionalModelRequestFields`; `ContentBlock` admite `reasoning`; `Usage` puede llevar `thinking_tokens: int | None`.
- 8.4: `system` renderizado una vez por conversación; historial solo incremental; bloques del asistente devueltos tal cual.
- 11 (`.env.example`): `BEDROCK_THINKING=disabled` y `BEDROCK_EFFORT=medium` (y equivalentes para el juez si se quiere separar).
- 10.2 y T7.4: quitar `temperature=0` del juez.

## 8. No verificado

- Que Converse devuelva 400 con `inferenceConfig.temperature` para Haiku 5.5 (lo afirma Anthropic para el modelo en todas las plataformas; la documentación de AWS no lo repite).
- Cuántos tokens de thinking genera Haiku 5.5 con `medium` en un turno de este proyecto, y su velocidad de generación en Bedrock (no hay cifras publicadas).
- Si `additionalModelResponseFieldPaths` puede devolver `usage.output_tokens_details.thinking_tokens` en Converse.
- Que Converse acepte un `reasoningText` con `text` vacío al reenviarlo (el esquema marca `text` como obligatorio; con `display: "omitted"` llega vacío y AWS pide reenviarlo así, pero no lo he visto en un ejemplo de Converse).
- El valor exacto de `stopReason` en Converse para un rechazo de los clasificadores de seguridad.
- La nota de la referencia de `ToolChoice` de que `tool` solo vale para Claude 3 y Nova (probablemente desactualizada; Anthropic dice que Haiku 5.5 acepta una herramienta concreta).
- Que la cuenta del proyecto cae en el grupo "primer uso de Claude en Bedrock desde el 31 de agosto de 2026" (es lo esperable para una cuenta nueva; AWS indica cómo comprobarlo).
