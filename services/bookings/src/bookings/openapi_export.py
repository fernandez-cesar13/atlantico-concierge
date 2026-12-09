"""Export the OpenAPI document of the bookings API to docs/openapi_bookings.json.

Usage: ``python -m bookings.openapi_export`` writes the file; ``--check`` only compares it and
exits with code 1 if it is out of date. Building the app this way does not open the database.
"""

import argparse
import json
import sys
from pathlib import Path

from bookings.main import create_app
from bookings.settings import Settings

# services/bookings/src/bookings/openapi_export.py -> repository root is four levels up.
OPENAPI_PATH = Path(__file__).resolve().parents[4] / "docs" / "openapi_bookings.json"


def render_openapi() -> str:
    app = create_app(Settings(api_key="openapi-export", env="prod"))
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the file is out of date")
    args = parser.parse_args(argv)

    document = render_openapi()
    if args.check:
        current = OPENAPI_PATH.read_text(encoding="utf-8") if OPENAPI_PATH.exists() else ""
        if current != document:
            print(f"{OPENAPI_PATH} is out of date: run make openapi", file=sys.stderr)
            return 1
        print(f"{OPENAPI_PATH} is up to date")
        return 0

    OPENAPI_PATH.write_text(document, encoding="utf-8", newline="\n")
    print(f"Wrote {OPENAPI_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
