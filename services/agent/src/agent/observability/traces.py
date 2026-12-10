"""Export the traces of a conversation to ``traces/<conversation_id>.jsonl`` (spec 5.8).

``make traces-export ID=c_...`` or ``python -m agent.observability.traces c_...``. The traces
are already redacted in the database; the file has one JSON trace per line, oldest first.
"""

import argparse
import json
import sys
from pathlib import Path

from agent.settings import Settings
from agent.storage.db import ConversationStore


def export_traces(store: ConversationStore, conversation_id: str, traces_dir: Path) -> Path:
    if store.get_conversation(conversation_id) is None:
        raise KeyError(f"conversation {conversation_id} does not exist")
    traces = store.traces(conversation_id)
    traces_dir.mkdir(parents=True, exist_ok=True)
    path = traces_dir / f"{conversation_id}.jsonl"
    lines = [json.dumps(trace, ensure_ascii=False) for trace in traces]
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("conversation_id")
    parser.add_argument("--out", type=Path, help="directory (TRACES_DIR, default traces)")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    try:
        path = export_traces(
            ConversationStore(settings.agent_db_path),
            args.conversation_id,
            args.out or settings.traces_dir,
        )
    except KeyError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    print(f"exported {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
