# Runbook

Operaciones manuales del proyecto.

## Acceso a Amazon Bedrock

### Política IAM mínima

Política para la identidad que usa el agente (perfil de AWS local o usuario IAM). Sustituye `<account-id>` por el id de la cuenta.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InvokeClaudeAndTitan",
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
      "Resource": [
        "arn:aws:bedrock:*::foundation-model/anthropic.claude-haiku-5-5",
        "arn:aws:bedrock:*::foundation-model/amazon.titan-embed-text-v2:0",
        "arn:aws:bedrock:eu-west-1:<account-id>:inference-profile/eu.anthropic.claude-haiku-5-5"
      ]
    },
    {
      "Sid": "EnableModelOnFirstCall",
      "Effect": "Allow",
      "Action": [
        "aws-marketplace:Subscribe",
        "aws-marketplace:Unsubscribe",
        "aws-marketplace:ViewSubscriptions"
      ],
      "Resource": "*"
    }
  ]
}
```

Notas:

- Converse usa la acción `bedrock:InvokeModel`. El modelo de Claude se llama siempre con el perfil de inferencia `eu.` (Q-010), que puede enrutar a varias regiones de la UE; por eso el ARN del modelo base lleva la región `*`.
- Los permisos de AWS Marketplace solo hacen falta para habilitar Claude en la primera llamada. La cuenta necesita además un método de pago válido. Titan no pasa por Marketplace.
- Antes de la primera llamada, crea un presupuesto de AWS Budgets de 5 USD con alerta por email.

### Comprobar el acceso

```bash
uv run --env-file .env python scripts/check_env.py --check-bedrock
```

El script imprime modelo, región, respuesta, tokens y latencia, o un error con el paso siguiente. Si la respuesta es `ValidationException: Operation not allowed` tanto con Claude como con Titan (`make ingest`), el problema no está en la petición sino en la cuenta: revisa la política anterior, el método de pago y si la cuenta tiene Bedrock restringido.

## Sin AWS: xAI (Grok) y embeddings de OpenAI

Bedrock está bloqueado a nivel de cuenta, así que las demos y la evaluación van con Grok por la API de xAI, compatible con OpenAI (D-020), y con las embeddings de OpenAI, porque la cuenta de xAI no tiene modelos de embeddings (Q-034, D-021). En `.env` (lo rellena César):

```bash
LLM_PROVIDER=xai
XAI_API_KEY=...
XAI_MODEL=grok-4.7
EMBEDDING_PROVIDER=openai
OPENAI_API_KEY=...
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSION=1024
CHROMA_PATH=chroma
# Calibrado para text-embedding-3-small a 1024 dimensiones (D-021 y D-023)
RAG_MIN_SCORE=0.50
```

`AWS_*` y `BEDROCK_*` se pueden dejar como están: con estos proveedores no se usan.

1. `uv run --env-file .env python scripts/check_env.py --check-xai`: hace una llamada mínima a `XAI_MODEL` (menos de 0,001 USD) y lista los modelos de embeddings de xAI.
2. `make ingest`: reindexa el corpus con las embeddings de OpenAI (unos 0,02 USD por millón de tokens; el corpus entero cuesta menos de 0,01 USD). Es obligatorio: el índice de Titan no sirve con otro modelo o dimensión, y el agente lo rechaza. Si falla con `unexpected embedding dimension`, el modelo no admite `EMBEDDING_DIMENSION`: ajústala y repite.
3. Solo si cambia el modelo o la dimensión: `uv run --env-file .env python scripts/calibrate_min_score.py` imprime los scores de 25 preguntas y sugiere `RAG_MIN_SCORE`. Pon el valor en `.env` y anótalo en D-021 de `docs/decisions.md`.

`CHROMA_PATH=/data/chroma` es la ruta dentro de Docker; con el agente en el host (Windows) apunta a `C:\data\chroma`. Usa `chroma`, la carpeta del repositorio, ignorada por git.
4. `make up` y `uv run --env-file .env uvicorn agent.main:app --host 0.0.0.0 --port 8000` (o `make demo`): la web de demo queda en `http://localhost:8000/`.

Evaluación con xAI (cuesta dinero; confirmar antes): `make eval-record` con este `.env` graba las cassettes en `eval/cassettes/` y la caché de vectores en `eval/cassettes/embeddings/<OPENAI_EMBEDDING_MODEL>.json`. Después, `make eval-smoke` las reproduce sin red y sin `.env`: la grabación guarda en `eval/cassettes/<versión>/retrieval.json` el modelo de embeddings, `RAG_TOP_K` y `RAG_MIN_SCORE`, y el replay los usa, porque cambian los fragmentos recuperados y con ellos el hash de cada petición. El juez usa el mismo proveedor que el agente (`--judge-provider` lo cambia). El precio de `grok-4.7` está en `config/pricing.yaml`.

## n8n y Mailpit

### Arrancar el stack

```bash
cp .env.example .env    # y rellena el modelo y los secretos (BOOKINGS_API_KEY, INTERNAL_API_KEY, HANDOFF_WEBHOOK_SECRET)
make demo               # construye las imágenes y espera a que todo esté sano
make down               # para el stack; los volúmenes se conservan
```

- Orden de arranque: `mailpit`, después `n8n-init` y `n8n`; `bookings` e `ingest`, después `agent`. Cada servicio que se queda en marcha tiene healthcheck y `make up` (o `make demo`) no termina hasta que todos están sanos.
- Desde cero (sin imágenes, volúmenes ni caché de construcción) tarda unos 4 minutos y 15 segundos en Windows con Docker Desktop, más la descarga de la imagen de n8n (unos 370 MB comprimidos) si no está. Unos 2 minutos son de construir las imágenes y otros 2 del primer arranque de `n8n-init` (claves de cifrado, importación y publicación). Los arranques siguientes tardan segundos.
- `ingest` es un trabajo de una sola ejecución con la imagen del agente: indexa `data/corpus` en el volumen `agent_data` solo si el índice está vacío (`--if-empty`). Tras cambiar `EMBEDDING_PROVIDER`, el modelo, la dimensión, el corpus o el troceado (por ejemplo, al pasar a la versión de Q-041): `docker compose run --rm ingest --rebuild` y `docker compose restart agent`.
- El agente lee todo `.env` (`env_file`), pero en el contenedor usa siempre `http://bookings:8001`, `http://n8n:5678` y `/data` para Chroma, la base de datos y las trazas. Con `AWS_PROFILE`, `~/.aws` se monta en solo lectura (`AWS_CONFIG_DIR` para otra carpeta). Si el perfil es de SSO, renueva la sesión en el host con `aws sso login` antes de arrancar.
- Con otro fichero de entorno: `make demo ENV_FILE=otro.env`.

- n8n: http://localhost:5678 (o `N8N_PORT` si el puerto 5678 está ocupado). La primera vez que se abre el editor pide crear la cuenta del propietario; no hace falta para que los workflows funcionen.
- Mailpit: http://localhost:8025. Recibe todos los correos de n8n (SMTP `mailpit:1025`, sin usuario).
- n8n llama al agente en `N8N_AGENT_BASE_URL` (por defecto `http://agent:8000`, el contenedor). Para depurar el agente en el host: `docker compose stop agent`, `N8N_AGENT_BASE_URL=http://host.docker.internal:8000`, `N8N_BASE_URL=http://localhost:5678` y `BOOKINGS_BASE_URL=http://localhost:8001`, y `uv run --env-file .env uvicorn agent.main:app --port 8000`.

### Importar y exportar workflows

- Al arrancar, `n8n-init` (script `n8n/init.sh`) importa `n8n/credentials/*.json` y `n8n/workflows/*.json` y publica cada workflow por id, `error_alert` el primero. En un volumen nuevo arranca n8n una vez para que cree sus claves de cifrado (Q-011): el primer `make up` tarda algo más de un minuto.
- `make n8n-import`: vuelve a importar y publicar lo que hay en `n8n/workflows` (para n8n mientras tanto).
- `make n8n-export`: tras editar un workflow en el editor, lo exporta a `n8n/workflows/<nombre>.json` sin datos de la instancia. Se niega a escribir si encuentra algo parecido a un secreto; los valores secretos van siempre en expresiones `{{ $env.VARIABLE }}`. Después, `make test` comprueba los JSON (`tests/test_n8n_workflows.py`).
- Para empezar de cero: `docker compose down -v` y `make up`.

### Ejecutar un workflow a mano

El disparador manual del resumen diario se puede lanzar desde el editor (botón "Execute workflow") o con la CLI dentro del contenedor. La CLI arranca su propio "task broker", que necesita un puerto distinto del que usa n8n:

```bash
docker compose exec -e N8N_RUNNERS_BROKER_PORT=5681 n8n n8n execute --id=dailySummary0001
```

En Git Bash, antepón `MSYS_NO_PATHCONV=1` a cualquier comando de `docker` que lleve rutas del contenedor (`/home/node/...`); si no, Git Bash las convierte en rutas de Windows.

### Fallos y workflow de error

- `handoff_notify` y `daily_manager_summary` tienen `error_alert` como workflow de error: si fallan, llega a `MAINTAINER_EMAIL` un correo "n8n workflow failed: nombre, nodo" con el mensaje de error.
- n8n solo lanza el workflow de error en ejecuciones de producción (webhook o Schedule Trigger), no en las manuales ni en las de `n8n execute`.
- Un fallo de Slack no hace fallar la derivación: el correo a recepción ya salió y el webhook responde 200 con `notified: ["email"]` (Q-028).
- Si el SMTP está apagado (Mailpit parado), el webhook responde 500, el agente guarda el caso en el outbox y lo reintenta (Q-025), y el aviso de `error_alert` tampoco puede salir. Los dos fallos quedan en el historial de ejecuciones:
  - en el editor, menú "Overview", pestaña "Executions" (estado "Error" en `handoff_notify` y en `error_alert`);
  - sin el editor, copiando la base de datos de n8n y consultándola:

```bash
mkdir -p .n8n-db   # git ignores it; delete it afterwards
for f in database.sqlite database.sqlite-wal database.sqlite-shm; do
  MSYS_NO_PATHCONV=1 docker compose cp "n8n:/home/node/.n8n/$f" .n8n-db/ 2>/dev/null
done
uv run python -c "
import sqlite3
db = sqlite3.connect('.n8n-db/database.sqlite')
query = ('SELECT e.id, w.name, e.mode, e.status, e.startedAt FROM execution_entity e '
         'JOIN workflow_entity w ON w.id = e.workflowId ORDER BY e.id DESC LIMIT 10')
for row in db.execute(query): print(row)"
```

## Evaluación (Hito 7)

Sin coste ni AWS:

- `uv run python -m eval.dataset.schema`: valida los 50 casos. `uv run python -m eval.dataset.review` regenera `docs/eval_cases_review.md`, la hoja de revisión de los casos.
- `uv run python -m eval.run --provider oracle --embeddings fake`: ensayo con un modelo guionizado que hace lo esperado. Comprueba el arnés y la API de reservas, no el modelo.
- `make eval-smoke`: reproduce los 10 casos `smoke` desde `eval/cassettes/` (falla si faltan cassettes).

Con coste (Bedrock, `.env` con `LLM_PROVIDER=bedrock` y `EMBEDDING_PROVIDER=bedrock`). Coste estimado, todavía sin medir, de una ejecución completa (50 casos con juez): unos 0,09 USD; el real se anota tras la primera ejecución:

1. `make eval-record`: graba las cassettes de `v1` y deja el resultado en `eval/results/<fecha>_v1/` (`report.md`, `summary.json`, `calibration_sheet.csv`, `traces/`). El coste real está en la sección "Coste de la ejecución" de `report.md`.
2. Se analizan los fallos de `report.md`, se crea `prompts/v2` copiando `v1` y se ejecuta `make eval-record PROMPT_VERSION=v2`.
3. `make eval-compare A=v1 B=v2` escribe `eval/results/compare_v1_v2.md`; los resultados de las dos versiones se anotan en `prompts/CHANGELOG.md`.
4. `make eval-readme` publica la última ejecución completa en el README.

Calibración del juez (T7.7): en el `calibration_sheet.csv` de la ejecución, César rellena `cesar_correctness` y `cesar_groundedness` (0, 1 o 2) sin mirar antes las columnas del juez. Después, `uv run python -m eval.calibration <hoja>` calcula el acuerdo, que se anota en D-019 de `docs/decisions.md`.

## Evaluación en GitHub Actions (`eval-live`)

El workflow `.github/workflows/eval-live.yml` ejecuta `make eval` contra Bedrock y sube `report.md` y `summary.json` como artefacto (`eval-live-report`). Solo se lanza a mano (Actions, "eval-live", "Run workflow") desde `main`, con dos entradas opcionales: etiquetas (`smoke`, vacío para los 50 casos) y versión del prompt. Cuesta lo mismo que `make eval` en local (unos 0,09 USD con juez) y tiene un límite de 30 minutos.

No hay claves de AWS en el repositorio ni en los secretos de GitHub: el workflow pide un token OIDC a GitHub y asume un rol de IAM de corta duración (1 hora). César crea el rol en AWS; el repositorio solo guarda su ARN en una variable.

### Pasos en AWS (los hace César)

1. En IAM, "Identity providers", añade el proveedor OpenID Connect `https://token.actions.githubusercontent.com` con audiencia `sts.amazonaws.com` (una vez por cuenta).
2. Crea el rol `atlantico-eval-live` con la política de confianza siguiente. Solo admite ejecuciones de este repositorio lanzadas desde `main`: ni otras ramas, ni forks, ni otros repositorios.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": "repo:fernandez-cesar13/atlantico-concierge:ref:refs/heads/main"
        }
      }
    }
  ]
}
```

3. Adjunta al rol esta política en línea, de permisos mínimos: solo invocar Claude Haiku 5.5 (agente y juez) a través del perfil de inferencia de la UE y Titan para las embeddings.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InvokeClaudeAndTitan",
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel"],
      "Resource": [
        "arn:aws:bedrock:*::foundation-model/anthropic.claude-haiku-5-5",
        "arn:aws:bedrock:eu-west-1::foundation-model/amazon.titan-embed-text-v2:0",
        "arn:aws:bedrock:eu-west-1:<account-id>:inference-profile/eu.anthropic.claude-haiku-5-5"
      ]
    }
  ]
}
```

4. Deja la duración máxima de sesión del rol en 1 hora.

Diferencias con la política del agente (arriba): no lleva los permisos de AWS Marketplace, porque el modelo ya quedó habilitado en la primera llamada desde el perfil local, ni `InvokeModelWithResponseStream`, porque la evaluación no usa streaming.

### Pasos en GitHub

En Settings, "Secrets and variables", "Actions", pestaña "Variables" (no "Secrets": un ARN no es secreto):

- `AWS_EVAL_ROLE_ARN`: `arn:aws:iam::<account-id>:role/atlantico-eval-live` (obligatoria; sin ella el workflow falla en el primer paso).
- `AWS_REGION` (opcional, por defecto `eu-west-1`) y `BEDROCK_MODEL_ID` (opcional, por defecto `eu.anthropic.claude-haiku-5-5`). Si cambias la región o el modelo, cambia también los ARN de la política.

### Sin GitHub Actions

La misma evaluación se ejecuta en local con el perfil de AWS: `make eval` (o `make eval TAGS=smoke`) con `.env` en `LLM_PROVIDER=bedrock` y `EMBEDDING_PROVIDER=bedrock`. El informe queda en `eval/results/<fecha>_<versión>/report.md`.

## Revisión de seguridad (Hito 8)

- Secretos en el historial: `make secrets-scan` ejecuta gitleaks (imagen fijada por digest) sobre todos los commits, nunca sobre el árbol de trabajo, así que no lee `.env`, y oculta lo que encuentra (`--redact`). CI repite la búsqueda en cada pull request (trabajo `secrets`, historial completo, binario de la release con su sha256 comprobado). Resultado el 2026-12-11: 70 commits sin fusión revisados (todos), sin fugas.
- `.env`: lo ignora `.gitignore` (también `.env.*` salvo `.env.example`) y ningún commit lo ha incluido nunca; `tests/test_security.py` lo comprueba con `git`. `.dockerignore` es una lista de permitidos, así que tampoco entra en las imágenes.
- Dependencias fijadas: `docs/dependencies.md` (`make deps`) lista las versiones exactas de `uv.lock`, las imágenes de Docker y las acciones de GitHub fijadas por SHA. CI falla si el fichero no está al día.
- Si gitleaks encuentra algo: rota la clave primero (borrarla del historial no basta, el repositorio es público) y después decide si reescribir el historial.
