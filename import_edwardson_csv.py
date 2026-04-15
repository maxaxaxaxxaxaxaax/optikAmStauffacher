#!/usr/bin/env python3
"""
Enrich Edwardson entries in catalog.json with data from the Edwardson showroom CSV.
- Matches CSV models to existing catalog entries by model name (case-insensitive).
- Updates thumb/images with URLs from the CSV.
- Adds form, manufacturing, and feature paragraphs.
- Creates new catalog entries for models not yet present.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path


def slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


COL_BRAND = "Brand / Manufacturer"
COL_MODEL = "Model Name"
COL_DESCRIPTION = "Brief description (approx. 80\u201380\u2013100 words)"
COL_IMAGE = "Main image (URL or image name)"
COL_FORM = 'Form (for example, \u201cPanto\u201d)'
COL_MATERIAL = "Material (acetate, metal, titanium, 3D, etc.)"
COL_GLASS_SIZE = "Glass size (in mm)"
COL_CLIP = "Clip available (Yes / No)"
COL_COUNTRY = 'Country of manufacture / Type (e.g., Switzerland / Handcrafted, or \u201cmade in ... / handmade in ... / handcrafted in ... / 100% handmade in ...\u201d)'
COL_SUSTAINABILITY = "Sustainability feature (e.g., non-allergenic, ISO-certified, etc.)"
COL_PRICE = "Purchase price in currency"


def find_col(headers: list[str], fragment: str) -> str | None:
    """Find the actual CSV header that contains `fragment` (case-insensitive)."""
    frag_lower = fragment.lower()
    for h in headers:
        if frag_lower in h.lower():
            return h
    return None


def read_csv_rows(csv_path: Path) -> tuple[list[dict], dict[str, str]]:
    """Read CSV, return (data_rows, col_map) where col_map maps logical names to actual headers."""
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        col_map = {
            "brand": find_col(headers, "Brand") or headers[0],
            "model": find_col(headers, "Model Name") or headers[1],
            "description": find_col(headers, "Brief description") or headers[2],
            "image": find_col(headers, "Main image") or headers[3],
            "form": find_col(headers, "Form") or headers[6],
            "material": find_col(headers, "Material") or headers[9],
            "glass_size": find_col(headers, "Glass size") or headers[10],
            "clip": find_col(headers, "Clip") or headers[17],
            "country": find_col(headers, "Country of manufacture") or headers[18],
            "sustainability": find_col(headers, "Sustainability") or headers[19],
            "price": find_col(headers, "Purchase price") or headers[20],
        }
        rows = []
        for row in reader:
            brand = (row.get(col_map["brand"]) or "").strip()
            model = (row.get(col_map["model"]) or "").strip()
            if not brand or not model:
                continue
            rows.append(row)
    return rows, col_map


def unique_ordered(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def main() -> None:
    root = Path(__file__).resolve().parent
    csv_path = root / "Hersteller" / "Edwardson" / "modelle" / "showroom optic am stauffacher.xls - Tabelle1.csv"
    catalog_path = root / "dist" / "showroom" / "catalog.json"

    if not csv_path.is_file():
        raise SystemExit(f"CSV not found: {csv_path}")
    if not catalog_path.is_file():
        raise SystemExit(f"catalog.json not found: {catalog_path}")

    rows, col = read_csv_rows(csv_path)
    print(f"Read {len(rows)} data rows from CSV")

    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    grouped: dict[str, list[dict]] = defaultdict(list)
    canonical_name: dict[str, str] = {}
    for row in rows:
        model = (row.get(col["model"]) or "").strip()
        key = model.lower()
        grouped[key].append(row)
        if key not in canonical_name:
            canonical_name[key] = model.title()

    slug_to_item: dict[str, dict] = {}
    for item in catalog.get("items", []):
        if item.get("brandSlug") == "edwardson":
            slug_to_item[item["slug"]] = item

    updated = 0
    created = 0

    for model_lower, variants in sorted(grouped.items()):
        model_display = canonical_name[model_lower]
        item_slug = slugify(f"edwardson-{model_lower}")

        image_urls = unique_ordered([
            (v.get(col["image"]) or "").strip()
            for v in variants
        ])
        image_urls = [u for u in image_urls if u.startswith("http")]

        descriptions = unique_ordered([
            (v.get(col["description"]) or "").strip()
            for v in variants
        ])

        forms = unique_ordered([
            (v.get(col["form"]) or "").strip()
            for v in variants
        ])

        materials = unique_ordered([
            (v.get(col["material"]) or "").strip()
            for v in variants
        ])

        sizes = unique_ordered([
            (v.get(col["glass_size"]) or "").strip()
            for v in variants
        ])

        countries = unique_ordered([
            (v.get(col["country"]) or "").strip()
            for v in variants
        ])

        features = unique_ordered([
            (v.get(col["sustainability"]) or "").strip()
            for v in variants
        ])

        prices = unique_ordered([
            (v.get(col["price"]) or "").strip()
            for v in variants
        ])

        if item_slug in slug_to_item:
            item = slug_to_item[item_slug]

            if image_urls:
                item["thumb"] = image_urls[0]
                item["images"] = image_urls

            existing_prefixes = set()
            for p in item.get("paragraphs", []):
                prefix = p.split(":")[0].strip().lower() if ":" in p else ""
                existing_prefixes.add(prefix)

            new_paragraphs = []
            if forms and "form" not in existing_prefixes:
                new_paragraphs.append("Form: " + ", ".join(forms))
            if descriptions:
                new_paragraphs.append("Farben (Details): " + " | ".join(descriptions))
            if countries and "herstellung" not in existing_prefixes:
                new_paragraphs.append("Herstellung: " + ", ".join(countries))
            if features and "features" not in existing_prefixes:
                new_paragraphs.append("Features: " + ", ".join(features))

            if new_paragraphs:
                merged = item.get("paragraphs", []) + new_paragraphs
                seen = []
                for pp in merged:
                    if pp not in seen:
                        seen.append(pp)
                item["paragraphs"] = seen

            updated += 1
            print(f"  Updated: {item_slug} ({len(image_urls)} images)")

        else:
            new_paragraphs = []
            if materials:
                new_paragraphs.append("Material: " + ", ".join(materials))
            if sizes:
                new_paragraphs.append("Grösse: " + ", ".join(sizes))
            if descriptions:
                new_paragraphs.append("Farben: " + " | ".join(descriptions))
            if forms:
                new_paragraphs.append("Form: " + ", ".join(forms))
            if prices:
                new_paragraphs.append("EK-Preis: " + ", ".join(prices))
            if countries:
                new_paragraphs.append("Herstellung: " + ", ".join(countries))
            if features:
                new_paragraphs.append("Features: " + ", ".join(features))

            new_item = {
                "slug": item_slug,
                "brandSlug": "edwardson",
                "brand": "Edwardson",
                "title": model_display,
                "thumb": image_urls[0] if image_urls else "",
                "images": image_urls,
                "paragraphs": new_paragraphs,
            }
            catalog["items"].append(new_item)
            created += 1
            print(f"  Created: {item_slug} ({len(image_urls)} images)")

    before = sum(1 for it in catalog["items"] if it.get("brandSlug") == "edwardson")
    catalog["items"] = [
        it for it in catalog["items"]
        if it.get("brandSlug") != "edwardson" or it.get("thumb")
    ]
    after = sum(1 for it in catalog["items"] if it.get("brandSlug") == "edwardson")
    removed = before - after
    if removed:
        print(f"\n  Removed {removed} Edwardson entries without images")

    for brand in catalog.get("brands", []):
        if brand.get("slug") == "edwardson":
            brand["modelCount"] = after
            break

    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nDone: {updated} updated, {created} created, {removed} removed")
    print(f"Total Edwardson models in catalog: {after}")


if __name__ == "__main__":
    main()
