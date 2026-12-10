"""Turn the output of ``n8n export:workflow --backup`` into the files of n8n/workflows.

    uv run python scripts/n8n_export.py <export dir> n8n/workflows

``make n8n-export`` runs it. n8n names each file after the workflow id and adds instance
data (owner project, version ids, dates, publication state): this keeps only what
``import:workflow`` needs, names the file after the workflow (``handoff_notify.json``) and
refuses to write anything that looks like a secret. Archived workflows are skipped.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

KEPT_KEYS = ("id", "name", "active", "nodes", "connections", "settings", "pinData", "tags")

SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9-]+"),
    re.compile(r"hooks\.slack\.com/services/"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bpassword\b", flags=re.IGNORECASE),
]


def normalize(workflow: dict[str, Any]) -> dict[str, Any]:
    """The stable, instance-free form of an exported workflow."""
    result = {key: workflow[key] for key in KEPT_KEYS if key in workflow}
    result["active"] = False  # import always leaves workflows unpublished (Q-011)
    result["pinData"] = {}  # pinned data holds test payloads
    result["tags"] = [{"name": tag["name"]} for tag in workflow.get("tags") or []]
    return result


def secrets_in(workflow: dict[str, Any]) -> list[str]:
    text = json.dumps(workflow, ensure_ascii=False)
    return [pattern.pattern for pattern in SECRET_PATTERNS if pattern.search(text)]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        raise SystemExit("usage: n8n_export.py <export dir> <workflows dir>")
    source, target = Path(args[0]), Path(args[1])
    workflows = [
        normalize(data)
        for path in sorted(source.glob("*.json"))
        if not (data := json.loads(path.read_text(encoding="utf-8"))).get("isArchived")
    ]
    for workflow in workflows:
        found = secrets_in(workflow)
        if found:
            raise SystemExit(f"{workflow['name']}: looks like a secret ({', '.join(found)})")
    for workflow in workflows:
        path = target / f"{workflow['name']}.json"
        text = json.dumps(workflow, ensure_ascii=False, indent=2) + "\n"
        path.write_bytes(text.encode("utf-8"))
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
