"""Remove duplicate paragraphs from catalog.json items."""
import json
from pathlib import Path

CATALOG = Path(__file__).parent / "dist" / "showroom" / "catalog.json"

data = json.loads(CATALOG.read_text(encoding="utf-8"))
items = data.get("items", [])

fixed = 0
for it in items:
    paras = it.get("paragraphs", [])
    seen = []
    unique = []
    for p in paras:
        if p not in seen:
            seen.append(p)
            unique.append(p)
    if len(unique) < len(paras):
        removed = len(paras) - len(unique)
        print(f"  {it.get('slug','?')}: removed {removed} duplicate(s)")
        it["paragraphs"] = unique
        fixed += 1

if fixed:
    CATALOG.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nFixed {fixed} items. Saved.")
else:
    print("No duplicate paragraphs found.")
