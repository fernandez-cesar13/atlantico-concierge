# n8n: versión fijada y comandos de CLI verificados

Ticket: #7 "Versión de n8n y comandos de importación verificados". Afecta a la sección 9 de `docs/spec.md` (Hito 5, riesgos R7 y R8).

Fecha de la investigación: 2026-12-09. Todas las fuentes se consultaron ese día. No se ha ejecutado Docker: lo que depende de ejecutar la imagen se marca como "no verificado en ejecución".

Fuentes base:

- Código de n8n en la etiqueta `n8n@3.5.4`: https://github.com/n8n-io/n8n/tree/n8n@3.5.4
- Documentación oficial (fuente de docs.n8n.io), repo `n8n-io/n8n-docs`, rama `main` en el commit `e637775` (2026-12-08): https://github.com/n8n-io/n8n-docs
- Releases de GitHub: https://github.com/n8n-io/n8n/releases
- Etiquetas de Docker Hub: https://hub.docker.com/r/n8nio/n8n/tags

## 1. Qué versión fijar

### Estado de las líneas de versión (2026-12-09)

| Línea | Última versión | Estado | Fuente |
| --- | --- | --- | --- |
| 3.x | `3.5.4` (2026-12-07) | Estable. La etiqueta Git `stable` apunta a `release/3.5.4` | https://github.com/n8n-io/n8n/releases/tag/stable , https://github.com/n8n-io/n8n/releases/tag/n8n@3.5.4 |
| 3.x beta | `3.6.0` (2026-12-08) | Prerelease, etiqueta `beta` | https://github.com/n8n-io/n8n/releases/tag/n8n@3.6.0 |
| 2.x | `2.50.8` (2026-12-07) | Sigue recibiendo parches (etiqueta Git `v2`) | https://github.com/n8n-io/n8n/releases/tag/n8n@2.50.8 |
| 1.x | `1.123.104` (2026-12-07) | Sigue recibiendo parches | https://github.com/n8n-io/n8n/releases/tag/n8n@1.123.104 |

- n8n 3.0.0 salió el 2026-10-27 como prerelease. La documentación dice: "n8n 3.0 is the stable release from n8n 3.4.1, released on November 26, 2026. Earlier 3.x versions were beta releases." Fuente: https://github.com/n8n-io/n8n-docs/blob/main/docs/changelog/v30-breaking-changes.md
- En Docker Hub, `n8nio/n8n:3.5.4`, `n8nio/n8n:stable` y `n8nio/n8n:latest` tienen el mismo digest `sha256:711ef4abc9c40831af146ee4ee462761af299e24b204d05544f1f95acb325da2`, para `amd64` y `arm64`. `beta`/`next` apuntan a `3.6.0`. Fuente: API de Docker Hub, https://hub.docker.com/v2/repositories/n8nio/n8n/tags/3.5.4 y `/tags/stable`.
- La guía de cambios de la 2.0 recomienda fijar un número de versión concreto en lugar de `stable`/`latest`. Fuente: https://docs.n8n.io/release-notes/v20-breaking-changes (sección "Release channels").

Conclusión: fijar `n8nio/n8n:3.5.4`. Para reproducibilidad total se puede añadir el digest: `n8nio/n8n:3.5.4@sha256:711ef4abc9c40831af146ee4ee462761af299e24b204d05544f1f95acb325da2`.

### Cambios de la 3.0 que afectan a este proyecto

Revisado contra https://github.com/n8n-io/n8n-docs/blob/main/docs/changelog/v30-breaking-changes.md:

- Ninguno de los nodos que usa la spec (Webhook, Respond to Webhook, IF, Switch, Set, Code, HTTP Request, Send Email, Schedule Trigger, Manual Trigger, Error Trigger) está en la lista de nodos eliminados. Sí se eliminan **Cron** e **Interval** (usar Schedule Trigger, que es lo que ya pide la spec), **Function**/**Function Item** (usar Code) y **Start**.
- "Always Output Data" en nodos con varias salidas (IF, Switch) solo añade un item vacío si todas las salidas están vacías. Relevante solo si se activa esa opción en `Validate secret`, `Validate payload` o `Switch urgency`.
- Timeout por defecto de tareas de Code (`N8N_RUNNERS_TASK_TIMEOUT`) baja de 300 s a 60 s. Sin impacto previsto.
- SSRF: con `N8N_SSRF_PROTECTION_ENABLED=true` se bloquean redes privadas. No está activado por defecto según el texto ("When `N8N_SSRF_PROTECTION_ENABLED` is `true`..."); si se activara, el `HTTP Request` a `AGENT_BASE_URL` (red interna de Docker) fallaría salvo que se añada a `N8N_SSRF_ALLOWED_HOSTNAMES`.
- CSP aplicada por defecto en el editor. Sin impacto en webhooks ("The editor, webhooks, forms, and iframe embedding keep working").
- El directorio `~/.n8n/binaryData` pasa a `~/.n8n/storage`. Sin impacto si se monta el volumen en `/home/node/.n8n`.
- Se elimina "Import from URL" del editor; la importación por CLI se mantiene.
- Instalación solo por Docker (no por npm). Sin impacto.

### Cambios de la 2.0 que siguen vigentes en 3.x

Fuente: https://docs.n8n.io/release-notes/v20-breaking-changes (fuente: https://github.com/n8n-io/n8n-docs/blob/main/docs/changelog/v20-breaking-changes.md).

- **Activar pasa a ser publicar**: "The new workflow publishing system replaces the previous active/inactive toggle." Un workflow tiene un borrador y una versión publicada.
- **`update:workflow` queda obsoleto** y se sustituye por `publish:workflow` (sin `--all`) y `unpublish:workflow`.
- **`N8N_BLOCK_ENV_ACCESS_IN_NODE` pasa a `true` por defecto.**
- Task runners activados por defecto; `N8N_RUNNERS_ENABLED` ya no hace falta (https://docs.n8n.io/deploy/host-n8n/install-options/install-with-docker).

## 2. Comandos de CLI en 3.5.4

Referencia oficial: https://docs.n8n.io/deploy/host-n8n/configure-n8n/use-the-command-line (fuente: https://github.com/n8n-io/n8n-docs/blob/main/docs/deploy/host-n8n/configure-n8n/use-the-command-line.md). Contrastado con el código en `packages/cli/src/commands/` de la etiqueta `n8n@3.5.4`.

### Exportar workflows

```bash
n8n export:workflow --all --separate --pretty --output=/home/node/export/workflows/
# equivalente: n8n export:workflow --backup --output=/home/node/export/workflows/
```

- `--backup` equivale a `--all --pretty --separate`. Con `--separate` es obligatorio `--output` (directorio). Fuente: doc CLI y https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/cli/src/commands/export/workflow.ts
- Por defecto exporta el **borrador** actual. `--published` exporta la versión publicada (y con `--all` omite los no publicados). `--version=<versionId>` exporta una versión histórica.
- El comando de la spec (`--all --separate --output=...`) funciona; se recomienda añadir `--pretty` para que el diff en git sea legible.
- El nombre de fichero lo decide n8n (por ID del workflow, no verificado en ejecución). Si se quieren los nombres `handoff_notify.json`, etc., `make n8n-export` debe renombrar tras copiar.

### Importar workflows

```bash
n8n import:workflow --separate --input=/workflows
```

- Flags en 3.5.4: `--input`, `--separate`, `--userId`, `--projectId`, `--activeState` (`false` por defecto o `fromJson`). Fuente: https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/cli/src/commands/import/workflow.ts
- **Los workflows importados quedan siempre sin publicar** en modo normal. El código hace upsert con `active=false` y `activeVersionId=null`, y si el workflow ya existía publicado lo despublica antes. Fuente: https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/cli/src/services/import.service.ts
- `--activeState=fromJson` solo se admite en modo cola / multi-main; en modo normal el comando falla con: "The "--activeState=fromJson" flag can only be used when n8n is running in queue or multi-main mode." (mismo fichero de comando).
- Si el ID del JSON ya existe, se sobrescribe ("If you have workflows and credentials with the same IDs in your existing database, they will be overwritten"). Por tanto fijar IDs en el JSON sí hace la importación idempotente.
- Requiere que exista el usuario propietario de la instancia (busca el rol `global:owner`; si no, error "Failed to find owner"). En una base de datos nueva, el comentario del publicador CLI ("Only `n8n start` syncs role scopes, so the owner has none on a database it never ran on") indica que el propietario existe aunque n8n no haya arrancado nunca. Inferido del código, no verificado en ejecución.
- Problema conocido documentado: en instancias normales (no multi-main), si se importa sobre un workflow publicado mientras n8n está en marcha, sus disparadores cron siguen activos hasta reiniciar. Mitigación: que `n8n-init` se ejecute antes de arrancar el servicio `n8n`.

### Publicar (antes "activar")

```bash
n8n publish:workflow --id=<ID>
```

- Uno por workflow: **no existe `--all`**. Si se pasa `--all`, el comando lo rechaza: "The --all flag is no longer supported for workflow publishing." Fuente: https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/cli/src/commands/publish/workflow.ts
- Ejecuta las mismas comprobaciones que publicar desde el editor (validación de nodos, conflictos de ruta de webhook).
- `n8n update:workflow --all --active=true` (el plan B de la spec) **ya no funciona**: el código responde "Workflow publishing via "update:workflow --all" is no longer supported." `update:workflow --id=<ID> --active=true` sigue funcionando como alias obsoleto de `publish:workflow`. Fuente: https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/cli/src/commands/update/workflow.ts
- Cuándo se aplica: con `N8N_USE_WORKFLOW_PUBLICATION_SERVICE` activo (por defecto `true`, ver https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/@n8n/config/src/configs/workflows.config.ts) la instancia en marcha aplica el cambio sin reinicio (sondea cada 15 s), y si n8n está parado lo aplica al arrancar. Fuente: doc CLI y https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/cli/src/commands/cli-workflow-publisher.ts
- El publicador CLI contempla explícitamente una base de datos donde n8n nunca arrancó (sincroniza los scopes del rol del propietario), así que publicar desde `n8n-init` antes del primer arranque está soportado por diseño. No verificado en ejecución.

### Webhooks de producción tras importar

- "Production: n8n registers a production webhook when you publish the workflow." Fuente: https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook
- Por tanto, `import:workflow` solo **no** registra `POST /webhook/handoff`. Hace falta `publish:workflow --id=<ID>` y que el proceso principal de n8n aplique la publicación (al arrancar o en el siguiente sondeo). Con esos dos pasos en `n8n-init` no hace falta ningún paso manual en la interfaz. Esto último es una deducción de la documentación y del código; no verificado en ejecución.

### Credenciales

```bash
n8n import:credentials --separate --input=/credentials
# o un único fichero con un array JSON:
n8n import:credentials --input=/credentials/smtp.json
```

- Con `--separate` cada `*.json` debe ser un objeto con `type` (string) y `data`; sin `--separate` el fichero debe contener un **array**. Fuente: https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/cli/src/commands/import/credentials.ts
- Si `data` es un objeto en claro, el comando lo cifra con la clave de la instancia antes de guardarlo ("plain data / decrypted input. Should be encrypted first."). Si es un string, se asume ya cifrado con esa misma clave. Consecuencia: `n8n-init` y `n8n` deben compartir `N8N_ENCRYPTION_KEY` (o el mismo volumen `/home/node/.n8n`, donde vive la clave).
- `n8n export:credentials --all` exporta `data` cifrado; con `--decrypted` en claro ("All sensitive information is visible in the files"). Fuente: doc CLI.
- Para Mailpit no hay secretos: el nodo solo configura autenticación si `user` o `password` no están vacíos (https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/nodes-base/nodes/EmailSend/v2/utils.ts). Plantilla posible (campos tomados de https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/nodes-base/credentials/Smtp.credentials.ts):

```json
{
  "id": "smtpMailpitLocal1",
  "name": "SMTP Mailpit",
  "type": "smtp",
  "data": { "user": "", "password": "", "host": "mailpit", "port": 1025, "secure": false, "disableStartTls": true }
}
```

  El formato exacto del `id` aceptado no se ha verificado; usar uno alfanumérico como los que genera n8n.

### ¿Los JSON exportados contienen secretos?

- Los nodos referencian credenciales por `{ id, name }`; los valores secretos viven en la tabla de credenciales, no en el workflow. La documentación avisa: "Exported workflow JSON files include credential names and IDs" y "HTTP Request nodes may contain authentication headers when imported from cURL". Fuente: https://docs.n8n.io/build/manage-workflows/export-and-import
- Cualquier valor escrito literalmente en un parámetro (por ejemplo una cabecera `X-Internal-Key` con el valor pegado) sí acaba en el JSON. Usar `{{ $env.X }}` evita exportarlo. El test `tests/test_n8n_workflows.py` sigue teniendo sentido.
- Nota: el cambio de la 3.0 "Omit the credential name from exported workflow JSON" (PR #41691, https://github.com/n8n-io/n8n/pull/41691) afecta al módulo de paquetes `n8n-packages`, no a `export:workflow`.

### Ejecutar comandos en el contenedor

- El `ENTRYPOINT` de la imagen es `["tini", "--", "/docker-entrypoint.sh"]` y el script hace `exec n8n "$@"`. Fuentes: https://github.com/n8n-io/n8n/blob/n8n@3.5.4/docker/images/n8n/Dockerfile y https://github.com/n8n-io/n8n/blob/n8n@3.5.4/docker/images/n8n/docker-entrypoint.sh
- Consecuencia: `docker compose run --rm n8n-init n8n import:workflow ...` ejecuta `n8n n8n import:workflow ...` y falla, salvo que `n8n-init` sobrescriba `entrypoint`. Con el entrypoint por defecto el comando sería `docker compose run --rm n8n-init import:workflow ...`.
- `docker compose exec n8n n8n export:workflow ...` sí es correcto (`exec` no pasa por el entrypoint). La doc usa `docker exec -u node -it <container> <comando>`.
- Como `n8n-init` necesita varios comandos seguidos, lo práctico es `entrypoint: ["/bin/sh", "-c"]` con un script, y `depends_on: n8n-init: condition: service_completed_successfully` en el servicio `n8n` para que la importación ocurra antes del arranque (también evita escrituras concurrentes en SQLite y el problema conocido de cron).

## 3. `$env` y `N8N_BLOCK_ENV_ACCESS_IN_NODE`

- Sigue siendo necesario `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` en 3.5.4, y el bloqueo **es** el comportamiento por defecto (desde la 2.0). La doc: default `true`, "Whether to block users from accessing environment variables in expressions and the Code node (true) or allow it (false). n8n only allows access when you set this to the exact string `false`." Fuente: https://docs.n8n.io/deploy/host-n8n/configure-n8n/basic-configuration/use-environment-variables/security
- Código: `isEnvAccessBlocked = process.env.N8N_BLOCK_ENV_ACCESS_IN_NODE !== 'false'`. Fuente: https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/workflow/src/workflow-data-proxy-env-provider.ts
- Afecta a expresiones (`{{ $env.HANDOFF_WEBHOOK_SECRET }}` en el IF) y al nodo Code. No verificado: si dentro de un nodo Code (que corre en el task runner) `$env` recibe la variable correctamente; recomendación, leer `$env` en expresiones de nodos IF/Set y no en Code.
- El compromiso de seguridad que la spec manda anotar sigue siendo correcto.

## 4. Envío de correo

- El nodo se llama **Send Email** (tipo `n8n-nodes-base.emailSend`, versión por defecto 2.1) y "sends emails using an SMTP email server". La credencial es tipo `smtp`. Fuentes: https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.sendemail , https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/nodes-base/nodes/EmailSend/EmailSend.node.ts , https://docs.n8n.io/integrations/builtin/credentials/send-email
- Para Mailpit: host `mailpit`, puerto `1025`, SSL/TLS desactivado, usuario y contraseña vacíos. La doc indica que con SSL/TLS apagado el servidor puede intentar STARTTLS y que "Disable STARTTLS" lo evita.
- Detalle: desde la versión 2.1 del nodo, la opción "Append n8n Attribution" está activada por defecto y añade "This email was sent automatically with n8n" al final del correo. Para correos al gerente conviene ponerla a `false`. Fuente: https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/nodes-base/nodes/EmailSend/v2/send.operation.ts

## 5. Error Trigger, Schedule Trigger y Webhook + Respond to Webhook

- **Error Trigger**: "You have to publish the workflow that uses the Error Trigger node." y "If a workflow contains the Error Trigger node, by default, the workflow uses itself as the error workflow." No se puede probar con ejecución manual. Fuente: https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.errortrigger . En 3.0 se corrigió que se ejecute el propio Error Trigger cuando no hay workflow de error seleccionado (PR #40969, https://github.com/n8n-io/n8n/pull/40969). Para asignarlo a los otros dos workflows hay que poner su ID en `settings.errorWorkflow` del JSON de cada uno (campo no verificado contra un export real) y **publicar también `error_alert`**.
- **Schedule Trigger**: "If a workflow uses the Schedule node as a trigger, make sure that you save and publish the workflow." El horario se evalúa al publicar. Zona horaria: `GENERIC_TIMEZONE` (por defecto `America/New_York`, confirmado en https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/@n8n/config/src/configs/generic.config.ts) y `TZ` para el sistema; la guía Docker fija ambas. También se puede fijar por workflow en Settings > Timezone. Fuentes: https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.scheduletrigger , https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.scheduletrigger/common-issues , https://docs.n8n.io/deploy/host-n8n/install-options/install-with-docker . En 3.x el Schedule Trigger usa por defecto el "durable scheduler" cuando el servicio de publicación está activo (https://github.com/n8n-io/n8n/blob/n8n@3.5.4/packages/@n8n/config/src/configs/scheduler.config.ts); no cambia la configuración necesaria.
- **Webhook + Respond to Webhook**: sin cambios incompatibles. En el Webhook, Respond = "Using 'Respond to Webhook' Node". El Respond to Webhook responde con el primer item; si el workflow termina sin ejecutarlo devuelve 200 estándar; si falla antes, 500; un segundo Respond to Webhook se ignora. Esto encaja con las ramas 401/400/200 de la spec. Fuente: https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.respondtowebhook

## 6. Qué cambiar en la sección 9 de la spec

1. "Los workflows se importan activos": falso en 2.x y 3.x en modo normal. Se importan sin publicar y hay que ejecutar `n8n publish:workflow --id=<ID>` por cada workflow (incluido `error_alert`).
2. `n8n update:workflow --all --active=true`: rechazado en 3.5.4. Sustituir por un `publish:workflow --id=` por ID fijo.
3. `docker compose run --rm n8n-init n8n import:workflow ...`: con el entrypoint de la imagen duplica `n8n`. Quitar `n8n` del comando o sobrescribir `entrypoint`.
4. Terminología: "activo/activar" pasa a "publicado/publicar".
5. Falta el paso `n8n import:credentials` en `n8n-init` y la nota de compartir `N8N_ENCRYPTION_KEY`.
6. "Nodo Email Send": el nombre actual es "Send Email" (`n8n-nodes-base.emailSend`); desactivar la atribución de n8n.
7. `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`: correcto y necesario.
8. Exportación: correcta; añadir `--pretty` (o usar `--backup`).
9. Aviso a futuro: la doc dice que n8n planea deprecar los comandos de export/import del Server CLI en favor del "n8n CLI" (paquetes `.n8np`, en Preview), sin fecha. Fuente: https://docs.n8n.io/build/manage-workflows/export-and-import

## 7. No verificado

Actualización (2026-12-10): todo lo de esta lista se comprobó en el Hito 5 contra el contenedor real, salvo `$env` dentro de nodos Code. Resultados y diferencias en `docs/open_questions.md` Q-011.

- Nada se ha ejecutado: todo lo anterior sale de documentación y código fuente de `n8n@3.5.4`.
- Nombre de fichero que genera `export:workflow --separate`.
- Que `import:workflow` funcione en una base de datos que n8n nunca arrancó (inferido del código).
- Lectura de `$env` dentro del nodo Code a través del task runner.
- Formato admitido para IDs fijos de workflows y credenciales.
- Nombre exacto del campo `settings.errorWorkflow` en el JSON exportado.

## 8. Recomendación

**Etiqueta fijada: `n8nio/n8n:3.5.4`** (opcionalmente `n8nio/n8n:3.5.4@sha256:711ef4abc9c40831af146ee4ee462761af299e24b204d05544f1f95acb325da2`).

Variables mínimas del contenedor (y de `n8n-init`): `GENERIC_TIMEZONE=Europe/Madrid`, `TZ=Europe/Madrid`, `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`, `N8N_ENCRYPTION_KEY` compartida.

Comandos verificados (contra docs y código de 3.5.4; dentro del contenedor):

```bash
# Exportar tras editar en la interfaz
docker compose exec n8n n8n export:workflow --backup --output=/home/node/export/workflows/
docker compose cp n8n:/home/node/export/workflows/. n8n/workflows/

# n8n-init (entrypoint ["/bin/sh","-c"]), antes de arrancar el servicio n8n
n8n import:credentials --separate --input=/credentials
n8n import:workflow --separate --input=/workflows
n8n publish:workflow --id=<ID_error_alert>
n8n publish:workflow --id=<ID_handoff_notify>
n8n publish:workflow --id=<ID_daily_manager_summary>

# Despublicar (si hiciera falta)
n8n unpublish:workflow --id=<ID>
n8n unpublish:workflow --all
```
