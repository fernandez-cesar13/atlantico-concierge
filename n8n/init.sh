#!/bin/sh
# One-off job of the n8n-init service (docs/spec.md 9.3, docs/open_questions.md Q-011).
# Runs before the n8n service starts, on the same /home/node/.n8n volume:
#   1. import the credential templates of /credentials (no secrets, see smtp.template.json);
#   2. import every workflow of /workflows (fixed ids, so it is idempotent);
#   3. publish each workflow by id: since n8n 2.0 an import leaves them unpublished.
set -eu

has_json() {
    for file in "$1"/*.json; do
        [ -e "$file" ] && return 0
    done
    return 1
}

if has_json /credentials; then
    echo "n8n-init: importing credentials"
    n8n import:credentials --separate --input=/credentials
fi

if ! has_json /workflows; then
    echo "n8n-init: no workflows to import"
    exit 0
fi

echo "n8n-init: importing workflows"
n8n import:workflow --separate --input=/workflows

# The error workflow first, so the others can reference it when they are published.
ids=$(node -e '
const fs = require("fs");
const dir = "/workflows";
const flows = fs.readdirSync(dir).filter((f) => f.endsWith(".json")).map((f) =>
  JSON.parse(fs.readFileSync(`${dir}/${f}`, "utf8")));
const isError = (w) => w.nodes.some((n) => n.type === "n8n-nodes-base.errorTrigger");
flows.sort((a, b) => Number(isError(b)) - Number(isError(a)));
console.log(flows.map((w) => w.id).join(" "));
')

for id in $ids; do
    echo "n8n-init: publishing workflow $id"
    n8n publish:workflow --id="$id"
done
echo "n8n-init: done"
