#!/usr/bin/env python3
"""
Enrich Klenze & Baum entries in catalog.json with color labels from the
Shopify API (klenzebaum.com/products.json).

Image filenames follow the pattern:
  klenze-baum-{collection}-{model}-{color}-{number}.{ext}

Shopify variants provide the mapping from color name to code, e.g.:
  "MOSS COL022", "COAL COL001", "STONE COL004"

This script:
- Fetches all products from the Shopify API
- Builds a color_name -> label mapping (e.g., "moss" -> "MOSS COL022")
- For each Klenze & Baum item in catalog.json, extracts the color from
  each image filename and populates imageLabels
"""
from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

BRAND_SLUG = "klenze-baum"
API_URL = "https://www.klenzebaum.com/products.json?limit=50&page={}"


def fetch_all_products() -> list[dict]:
    all_products: list[dict] = []
    page = 1
    while True:
        url = API_URL.format(page)
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0",
            "Accept-Language": "de-CH,de;q=0.9",
        })
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        products = data.get("products", [])
        if not products:
            break
        all_products.extend(products)
        page += 1
    return all_products


def build_color_map(products: list[dict]) -> dict[str, str]:
    """Build color_name_lower -> 'NAME COLxxx' mapping from Shopify variants."""
    color_map: dict[str, str] = {}
    for p in products:
        for v in p.get("variants", []):
            opt1 = (v.get("option1") or "").strip()
            m = re.match(r"^(\w+)\s+(COL\d+)$", opt1)
            if m:
                name = m.group(1)
                code = m.group(2)
                key = name.lower()
                if key not in color_map:
                    color_map[key] = f"{name} {code}"
    return color_map


def extract_color_from_filename(filename: str) -> str:
    """Extract the color name from a Klenze & Baum image filename.

    Filenames like: klenze-baum-sleek-conti-ash-1.webp
    The color is the segment before the trailing number.
    For sun models: klenze-baum-asket-yamada-sun-cherry-2.webp
    """
    stem = Path(filename).stem
    parts = stem.split("-")
    if len(parts) >= 2:
        # Last part is the number (1, 2, etc.)
        # Second to last is the color name
        candidate = parts[-2]
        if candidate.isdigit():
            return ""
        return candidate.lower()
    return ""


def main() -> None:
    root = Path(__file__).resolve().parent
    catalog_path = root / "dist" / "showroom" / "catalog.json"

    if not catalog_path.is_file():
        raise SystemExit(f"catalog.json not found: {catalog_path}")

    print("=== Fetching Klenze & Baum products from Shopify API ===")
    products = fetch_all_products()
    print(f"  {len(products)} products fetched")

    color_map = build_color_map(products)
    print(f"  {len(color_map)} unique color mappings")

    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    labeled = 0
    for item in catalog.get("items", []):
        if item.get("brandSlug") != BRAND_SLUG:
            continue

        images = item.get("images", [])
        if not images:
            continue

        labels: list[str] = []
        for img_path in images:
            fname = img_path.rsplit("/", 1)[-1] if "/" in img_path else img_path
            color_key = extract_color_from_filename(fname)
            if color_key and color_key in color_map:
                labels.append(color_map[color_key])
            else:
                labels.append("")

        if any(labels):
            item["imageLabels"] = labels
            labeled += 1
            unique = list(dict.fromkeys(l for l in labels if l))
            print(f"  {item['title']:15s}  {len(images)} images  labels={unique}")

    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    total = sum(1 for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG)
    print(f"\nDone: {labeled}/{total} models labeled")


if __name__ == "__main__":
    main()
