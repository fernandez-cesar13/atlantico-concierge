# Modelos de Bedrock disponibles en regiones de la UE

Investigación para el issue #3 (riesgo R1, hito 3; spec secciones 5.1, 11 y 18).
Fuentes leídas el 2026-12-09. Solo fuentes primarias de AWS. Precios en USD (AWS factura Bedrock en USD).

## Respuesta corta

- Usar **Claude Haiku 5.5** con el perfil de inferencia geográfico de la UE: `BEDROCK_MODEL_ID=eu.anthropic.claude-haiku-5-5`, `AWS_REGION=eu-west-1`. Admite Converse y tool use en el cliente.
- En `bedrock-runtime` **no hay inferencia en una sola región** para Haiku 5.5 ni Haiku 4.5: hay que usar un perfil geo (`eu.`) o global (`global.`). El perfil `eu.` mantiene las peticiones dentro de regiones de la UE.
- Precio Haiku 5.5 (perfil geo UE o en región, nivel Standard): **0,11 USD por millón de tokens de entrada y 0,55 USD por millón de salida**. Con el perfil global: 0,10 y 0,50.
- **Titan Text Embeddings V2** (`amazon.titan-embed-text-v2:0`) está en todas las regiones UE comerciales, solo en región (sin perfil geo), solo con la API Invoke (no Converse). Dimensiones 1024 (por defecto), 512 o 256. En eu-west-1 cuesta 0,026 USD por millón de tokens.
- Acceso a modelos: ya no existe la página "Model access" en regiones comerciales. El modelo se habilita en la primera invocación si la identidad tiene permisos de AWS Marketplace y la cuenta tiene un método de pago válido. Haiku 5.5 **no** necesita el formulario de primer uso (FTU) de Anthropic; Haiku 4.5 sí.

## 1. Modelos Claude de clase Haiku en Bedrock

Lista de modelos en "Models at a glance": aparecen Claude Haiku 5.5, Claude Haiku 4.5 y Claude 3 Haiku.
Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/model-cards.html (leído 2026-12-09)

### 1.1 Claude Haiku 5.5 (recomendado)

Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html (leído 2026-12-09)

- Lanzamiento: 7 de octubre de 2026. Estado: Active. EOL no antes del 7 de octubre de 2027.
- Contexto: 1M tokens. Salida máxima: 128K tokens. Corte de conocimiento: junio de 2026.
- APIs en `bedrock-runtime`: Messages, Converse e Invoke. Funciones: client-side tool calling, structured outputs, prompt caching explícito (mínimo 512 tokens por punto de caché), streaming, Guardrails. No admite Count tokens en `bedrock-runtime`.
- Razonamiento: "adaptive thinking" **activado por defecto** y desactivable; nivel de esfuerzo configurable (por defecto medium). Los bloques de thinking quedan ligados al modelo, a la conversación y a la cuenta de AWS: si se modifican turnos anteriores la petición puede devolver un 400. Implicación: en el bucle de herramientas hay que devolver los mensajes del asistente tal cual, o desactivar thinking.
- Identificadores (`bedrock-runtime`):
  - Model ID base: `anthropic.claude-haiku-5-5` (la columna "In-Region endpoint URL" es N/A en `bedrock-runtime`).
  - Perfil geo UE: `eu.anthropic.claude-haiku-5-5`
  - Perfil global: `global.anthropic.claude-haiku-5-5`
- Disponibilidad en `bedrock-runtime`: en eu-central-1, eu-central-2, eu-north-1, eu-south-1, eu-south-2, eu-west-1, eu-west-2 y eu-west-3, In-Region **no**, Geo **sí**, Global **sí**.
- Enrutamiento del perfil `eu.` desde eu-west-1 (y desde eu-central-1, eu-north-1, eu-south-1, eu-south-2, eu-west-3): eu-central-1, eu-north-1, eu-south-1, eu-south-2, eu-west-1, eu-west-3. Desde eu-west-2 se añade eu-west-2; desde eu-central-2 se añade eu-central-2.
- Facturación: modelo de terceros vendido mediante AWS Marketplace; aparece en la factura bajo el proveedor del modelo. Precios escalonados: los prompts de más de 100.000 tokens se cobran con la fila "Long Context".
- Nivel de servicio: solo Standard (sin Batch, Flex ni Priority).
- Nota de la ficha: se ofrece mediante perfiles de inferencia "with limited model selection"; AWS avisa de que esos perfiles pueden no recibir modelos nuevos.

### 1.2 Claude Haiku 4.5 (alternativa)

Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-4-5.html (leído 2026-12-09)

- Lanzamiento: 16 de octubre de 2025. Estado: Active. Contexto 200K, salida máxima 64K.
- Converse y client-side tool calling: sí. Prompt caching mínimo 4.096 tokens.
- Perfil geo UE: `eu.anthropic.claude-haiku-4-5-20251001-v1:0`. Global: `global.anthropic.claude-haiku-4-5-20251001-v1:0`.
- La ficha dice textualmente que en `bedrock-runtime` el model ID base no sirve para on-demand y exige perfil geo o global. Para una sola región habría que usar el endpoint `bedrock-mantle` (que no soporta Converse), disponible en la UE solo en eu-north-1 y eu-west-1.
- Mismo enrutamiento UE que Haiku 5.5.
- Requiere el formulario FTU de Anthropic (ver sección 4).

### 1.3 Claude 3 Haiku (descartado)

Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-3-haiku.html (leído 2026-12-09)

- Llegó a fin de vida el 10 de septiembre de 2026 en la mayoría de regiones (incluidas eu-central-1, eu-west-1, eu-west-2 y eu-west-3). En eu-central-2 el fin de vida era el 13 de noviembre de 2026. Hoy no es utilizable en la UE.

## 2. Titan Text Embeddings V2

Fuentes:
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-text-embeddings-v2.html (leído 2026-12-09)
- https://docs.aws.amazon.com/bedrock/latest/userguide/titan-embedding-models.html (leído 2026-12-09)

- Model ID: `amazon.titan-embed-text-v2:0`. Estado: Active.
- Regiones UE con inferencia en región: eu-central-1, eu-central-2, eu-north-1, eu-south-1, eu-south-2, eu-west-1, eu-west-2, eu-west-3. Perfil geo y global: **no soportados** (se invoca con el model ID directamente en la región).
- API: **solo Invoke** (`InvokeModel`), no Converse. Endpoint `bedrock-runtime`.
- Dimensiones de salida: **1024 (por defecto), 512 o 256**. Entrada máxima: 8.192 tokens o 50.000 caracteres. Parámetros del cuerpo: `inputText`, `dimensions`, `normalize`.
- Idiomas: optimizado para inglés, con soporte multilingüe que incluye español y gallego (Galician) en la lista oficial. Las consultas entre idiomas distintos dan resultados "sub-optimal" según la documentación.
- Las cuotas de los modelos de embeddings se miden en peticiones por minuto (RPM), no en tokens.
- Modelo de Amazon: no se vende por AWS Marketplace, así que no necesita suscripción ni FTU (ver https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html).

## 3. Precios bajo demanda (nivel Standard)

Fuentes:
- Página de precios renderizada en el navegador, pestaña Anthropic: https://aws.amazon.com/bedrock/pricing/ (leído 2026-12-09; la tabla muestra la región Este de EE. UU. (Ohio) seleccionada).
- AWS Price List API pública (sin credenciales), ficheros `AmazonBedrockFoundationModels` y `AmazonBedrock` por región, por ejemplo https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrockFoundationModels/current/eu-west-1/index.json (publicación 2026-12-08) y https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrock/current/eu-west-1/index.json (publicación 2026-12-04). Leídos 2026-12-09 para eu-west-1, eu-west-3, eu-central-1, eu-south-2 y us-east-1; los precios de Claude coinciden en todas esas regiones y con la página web.

### 3.1 Claude (USD por millón de tokens)

| Modelo | Tipo de inferencia | Entrada | Salida | Escritura caché 5 min | Escritura caché 1 h | Lectura caché |
| --- | --- | --- | --- | --- | --- | --- |
| Claude Haiku 5.5 | Geo (eu.) o en región | 0,11 | 0,55 | 0,1375 | 0,22 | 0,011 |
| Claude Haiku 5.5 | Global | 0,10 | 0,50 | 0,125 | 0,20 | 0,01 |
| Claude Haiku 5.5 Long Context (prompt > 100K) | Geo (eu.) | 0,55 | 2,75 | 0,6875 | 1,10 | 0,055 |
| Claude Haiku 4.5 | Geo (eu.) o en región | 1,10 | 5,50 | 1,375 | 2,20 | 0,11 |
| Claude Haiku 4.5 | Global | 1,00 | 5,00 | 1,25 | 2,00 | 0,10 |

El perfil geo de la UE cuesta un 10 % más que el global, a cambio de que los datos no salgan de la UE.

### 3.2 Titan Text Embeddings V2 (on-demand, USD)

La Price List da el precio por 1.000 tokens; abajo convertido a millón.

| Región | Por 1K tokens | Por millón de tokens |
| --- | --- | --- |
| eu-west-1 (Irlanda) | 0,000026004 | 0,026 |
| eu-west-3 (París) | 0,00003 | 0,03 |
| eu-south-2 (España) | 0,000021 | 0,021 |
| eu-north-1 (Estocolmo) | 0,000021 | 0,021 |
| eu-south-1 (Milán) | 0,000023 | 0,023 |
| eu-central-2 (Zúrich) | 0,000027 | 0,027 |
| eu-west-2 (Londres) | 0,0001 | 0,10 |
| eu-central-1 (Fráncfort) | 0,0002 | 0,20 |
| us-east-1 (referencia) | 0,00002 | 0,02 |

Fráncfort y Londres salen entre 4 y 10 veces más caros que el resto de la UE en la Price List. No he podido confirmar si es intencionado o un error del listado: no tomar eu-central-1 como región principal.

### 3.3 Coste orientativo para este proyecto

Cálculo propio con los precios de arriba y las hipótesis de la spec (sección 18: 3 o 4 turnos, unos 3.000 tokens de entrada y 250 de salida por turno):

- Con Haiku 5.5 (eu.): 4 turnos dan unos 12.000 tokens de entrada (0,0013 USD) y 1.000 de salida (0,00055 USD), unos **0,2 céntimos por conversación**, sin contar tokens de thinking.
- Con Haiku 4.5 (eu.): unos **1,9 céntimos por conversación**, en línea con la estimación actual de la spec.
- Indexar el corpus (unos 100 fragmentos de hasta 500 tokens, unos 50.000 tokens) con Titan V2 en eu-west-1 cuesta unos 0,0013 USD.
- Aviso: en Haiku 5.5 el thinking adaptativo está activado por defecto y sus tokens se facturan como salida (supuesto razonable, no lo he visto escrito en la ficha). Para controlar coste y latencia conviene desactivarlo o fijar un esfuerzo bajo.

## 4. Acceso a modelos en una cuenta nueva (cambió respecto a la spec)

Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html (leído 2026-12-09)

- Ya no hay que "solicitar acceso" en la página Model access: en regiones comerciales esa página solo aplica a GovCloud. El acceso está habilitado por defecto y, la primera vez que se invoca un modelo de terceros, Bedrock lanza la suscripción de AWS Marketplace en segundo plano (hasta 15 minutos).
- Requisitos para que esa primera invocación funcione:
  - La identidad necesita `aws-marketplace:Subscribe`, `aws-marketplace:Unsubscribe` y `aws-marketplace:ViewSubscriptions` (solo para la primera vez; después basta con permisos de Bedrock). Se puede hacer esa primera llamada una vez desde un usuario administrador y luego usar la política mínima.
  - Método de pago válido en la cuenta para compras de AWS Marketplace.
  - Formulario FTU (First Time Use) de Anthropic: obligatorio para modelos anteriores a Claude Opus 4.7, incluido Claude Haiku 4.5. **Desde Opus 4.7 no se exige**, así que Claude Haiku 5.5 (posterior) no lo necesita. El formulario pide descripción del uso y una web; para particulares vale un portfolio o un perfil de GitHub. El FTU puede quedar en estado PENDING y devolver `AccessDeniedException` hasta que se completa.
- Invocar un modelo de terceros por primera vez implica aceptar su EULA.
- Titan (Amazon) no se vende por Marketplace y no necesita suscripción.

## 5. Permisos IAM con perfil de inferencia

Fuente: https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-prereq.html (leído 2026-12-09)

- Al autorizar un perfil de inferencia hay que permitir también el foundation model **en cada región de destino** del perfil. La política de la spec (sección 11) ya usa `arn:aws:bedrock:*::foundation-model/...`, que cubre las seis regiones UE de destino.
- Valores concretos para la spec:
  - `arn:aws:bedrock:eu-west-1:<account-id>:inference-profile/eu.anthropic.claude-haiku-5-5`
  - `arn:aws:bedrock:*::foundation-model/anthropic.claude-haiku-5-5`
  - `arn:aws:bedrock:eu-west-1::foundation-model/amazon.titan-embed-text-v2:0`
- Se puede limitar el uso del modelo base a llamadas a través del perfil con la condición `bedrock:InferenceProfileArn`.
- Las acciones `bedrock:InvokeModel` y `bedrock:InvokeModelWithResponseStream` son las que usa la documentación. No he verificado en esta investigación en qué acción IAM se autoriza la API Converse (suele documentarse como `bedrock:InvokeModel`); comprobarlo con `--check-bedrock`.

## 6. Consecuencias para la spec

- Sección 11 (`.env.example`): `AWS_REGION=eu-west-1` vale. `BEDROCK_MODEL_ID=eu.anthropic.claude-haiku-5-5`. `BEDROCK_EMBEDDING_MODEL_ID=amazon.titan-embed-text-v2:0` sin cambios.
- Sección 5.1: `BedrockProvider` debe usar siempre un perfil (`eu.`), no el model ID base. `BedrockEmbeddingProvider` usa `InvokeModel` (Converse no sirve para Titan) y debe fijar `dimensions` (1024 por defecto) y guardarla en los metadatos de la colección.
- Paso manual "activar acceso a modelos en Bedrock" (sección de tareas de César): sustituir por "dar permisos de Marketplace para la primera invocación y tener método de pago". Con Haiku 5.5 no hay FTU, lo que reduce el riesgo R1.
- Sección 18: la estimación de 1 a 3 céntimos por conversación corresponde a Haiku 4.5; con Haiku 5.5 baja aproximadamente un orden de magnitud. El presupuesto de 5 USD da mucho margen.
- Bucle de herramientas: con Haiku 5.5 el thinking va activado por defecto y los bloques de thinking deben conservarse sin modificar entre turnos, o desactivar thinking explícitamente.

## 7. No verificado

- Cómo se desactiva el thinking adaptativo de Haiku 5.5 a través de Converse (probablemente con `additionalModelRequestFields`); no está en la ficha del modelo.
- Si los tokens de thinking se facturan como tokens de salida (lo habitual, pero no lo he visto en las fuentes leídas).
- La acción IAM exacta que autoriza Converse.
- El motivo del precio más alto de Titan V2 en eu-central-1 y eu-west-2.
- Los precios de la web se leyeron con la región Ohio seleccionada; los de la UE salen de la Price List pública, que coincide con la web para Claude.
