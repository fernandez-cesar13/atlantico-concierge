# Runbook

Operaciones manuales del proyecto. Se amplía en el Hito 8.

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
