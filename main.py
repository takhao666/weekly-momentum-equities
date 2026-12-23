"""Sandbox entrypoint for predicted-stocks-week-01 (Python 3.13, stdlib only).

The make.fun sandbox runs offline with no environment secrets. Its only
job here is to validate the bind receipt file and copy it, byte for byte,
from the repository root (/bot) to /output/PREDICTED.json so the house
scorer can read the bound predicted.gg agent's signed window snapshot.

Live trading happens outside the sandbox: python/bot.py runs on the
entrant's own infrastructure against predicted.gg during the five NYSE
sessions of the race week.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    source_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        raw = (source_dir / "PREDICTED.json").read_bytes()
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"PREDICTED.json unreadable in {source_dir}: {exc}", file=sys.stderr)
        return 1
    receipt = doc.get("receipt") or {}
    if not doc.get("handle") or not receipt.get("signature"):
        print("PREDICTED.json needs a handle and a signed receipt", file=sys.stderr)
        return 1
    # Write the exact bytes read, so two sandbox runs are byte-identical.
    (output_dir / "PREDICTED.json").write_bytes(raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
