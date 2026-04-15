#!/usr/bin/env python3
"""
Rebuild dist/showroom/catalog.json from the master CSV, then enrich brands
with images and descriptions from their respective APIs / scraped data.

Run this after updating:
  CSV/Merge/Showroom_Komplett - Showroom_Komplett.csv.csv

Steps (fixed order):
  1. import_showroom_komplett.py
  2. import_dickmoby.py
  3. import_lesca.py
  4. import_lgr.py
  5. import_goetti.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parent
    steps = [
        root / "import_showroom_komplett.py",
        root / "import_dickmoby.py",
        root / "import_lesca.py",
        root / "import_lgr.py",
        root / "import_goetti.py",
    ]
    for script in steps:
        if not script.is_file():
            print(f"Missing script: {script}", file=sys.stderr)
            return 1
        print(f"\n=== {script.name} ===\n")
        proc = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(root),
        )
        if proc.returncode != 0:
            print(
                f"\nStopped: {script.name} exited with {proc.returncode}",
                file=sys.stderr,
            )
            return proc.returncode
    print("\n=== Showroom catalog sync complete ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
