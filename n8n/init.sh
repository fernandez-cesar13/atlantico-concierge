#!/bin/sh
# One-off job of the n8n-init service (docs/spec.md 9.3, docs/open_questions.md Q-011).
# Runs before the n8n service starts, on the same /home/node/.n8n volume:
#   1. import the credential templates of /credentials (no secrets, see smtp.template.json);
#   2. import every workflow of /workflows (fixed ids, so it is idempotent);
#   3. publish each workflow by id: since n8n 2.0 an import leaves them unpublished.
set -eu

SEEDED_MARK=/home/node/.n8n/.atlantico-seeded

# n8n 3.5.4 only creates its encryption keys in the database when a server command
# (start, webhook, worker) runs; import:credentials on a new database fails with "No active
# encryption key found" (docs/open_questions.md Q-011). On a new volume, start n8n once on an
# internal port, before any workflow exists, and stop it once the editor is up: /healthz
# answers earlier, before the keys exist.
seed_new_database() {
    echo "n8n-init: new database, starting n8n once to create its encryption keys"
    N8N_PORT=5690 N8N_RUNNERS_BROKER_PORT=5691 n8n start >/tmp/n8n-seed.log 2>&1 &
    pid=$!
    waited=0
    until grep -q "Editor is now accessible" /tmp/n8n-seed.log; do
        waited=$((waited + 1))
        if [ "$waited" -gt 120 ] || ! kill -0 "$pid" 2>/dev/null; then
            echo "n8n-init: n8n did not start" >&2
            cat /tmp/n8n-seed.log >&2
            kill "$pid" 2>/dev/null || true
            exit 1
        fi
        sleep 1
    done
    kill "$pid"
    wait "$pid" || true
    touch "$SEEDED_MARK"
}

if [ ! -e "$SEEDED_MARK" ]; then
    seed_new_database
fi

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
