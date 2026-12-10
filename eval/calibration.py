"""Agreement between César and the judge on a filled calibration sheet (T7.7).

    uv run python -m eval.calibration eval/results/<run>/calibration_sheet.csv

Only rows where César wrote a score count. The agreement is exact (same 0, 1 or 2). Below
80 % the rubric is adjusted (docs/spec.md 10.2) and the result goes to docs/decisions.md.
"""

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

TARGET = 0.8


def agreement(path: Path) -> dict[str, dict[str, Any]]:
    with path.open(encoding="utf-8", newline="") as sheet:
        rows = list(csv.DictReader(sheet))
    result = {}
    for kind in ("correctness", "groundedness"):
        reviewed = [
            row for row in rows if (row.get(f"cesar_{kind}") or "").strip() not in ("", None)
        ]
        agree = sum(
            row[f"cesar_{kind}"].strip() == (row.get(f"judge_{kind}") or "").strip()
            for row in reviewed
        )
        result[kind] = {
            "agree": agree,
            "reviewed": len(reviewed),
            "rate": agree / len(reviewed) if reviewed else None,
        }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Judge agreement on a calibration sheet.")
    parser.add_argument("sheet", type=Path)
    args = parser.parse_args(argv)
    for kind, stats in agreement(args.sheet).items():
        rate = "-" if stats["rate"] is None else f"{stats['rate']:.0%}"
        status = "" if stats["rate"] is None else (" ok" if stats["rate"] >= TARGET else " <80%")
        print(f"{kind}: {stats['agree']}/{stats['reviewed']} ({rate}){status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
