#!/usr/bin/env python3
"""
Enrich Reiz entries in catalog.json with data from the Reiz showroom CSV.
- Matches CSV models to existing catalog entries by model name (case-insensitive).
- Updates thumb/images with URLs from the CSV.
- Adds description, material, color, manufacturing, and feature paragraphs.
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


def find_col(headers: list[str], fragment: str) -> str | None:
    frag_lower = fragment.lower()
    for h in headers:
        if frag_lower in h.lower():
            return h
    return None


def read_csv_rows(csv_path: Path) -> tuple[list[dict], dict[str, str]]:
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        col_map = {
            "brand": find_col(headers, "Brand") or headers[0],
            "model": find_col(headers, "Model Name") or headers[1],
            "description": find_col(headers, "Brief description") or headers[2],
            "image": find_col(headers, "Main image") or headers[3],
            "color": find_col(headers, "Color number") or "",
            "material": find_col(headers, "Material") or "",
            "glass_size": find_col(headers, "Glass size") or "",
            "overall_size": find_col(headers, "Overall size") or "",
            "bridge": find_col(headers, "Width of nose bridge") or "",
            "surface": find_col(headers, "Surface finishes") or "",
            "country": find_col(headers, "Country of manufacture") or "",
            "sustainability": find_col(headers, "Sustainability") or "",
            "price": find_col(headers, "Purchase price") or "",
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
    csv_path = root / "Hersteller" / "Reiz" / "REIZGERMANY - REIZGERMANY.csv.csv"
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
        if item.get("brandSlug") == "reiz":
            slug_to_item[item["slug"]] = item

    updated = 0
    created = 0

    for model_lower, variants in sorted(grouped.items()):
        model_display = canonical_name[model_lower]
        item_slug = slugify(f"reiz-{model_lower}")

        image_urls = unique_ordered([
            (v.get(col["image"]) or "").strip()
            for v in variants
        ])
        image_urls = [u for u in image_urls if u.startswith("http")]

        descriptions = unique_ordered([
            (v.get(col["description"]) or "").strip()
            for v in variants
        ])

        colors = unique_ordered([
            (v.get(col["color"]) or "").strip()
            for v in variants
        ]) if col["color"] else []

        materials = unique_ordered([
            (v.get(col["material"]) or "").strip()
            for v in variants
        ]) if col["material"] else []

        sizes = unique_ordered([
            (v.get(col["glass_size"]) or "").strip()
            for v in variants
        ]) if col["glass_size"] else []

        overall = unique_ordered([
            (v.get(col["overall_size"]) or "").strip()
            for v in variants
        ]) if col["overall_size"] else []

        surfaces = unique_ordered([
            (v.get(col["surface"]) or "").strip()
            for v in variants
        ]) if col["surface"] else []

        countries = unique_ordered([
            (v.get(col["country"]) or "").strip()
            for v in variants
        ]) if col["country"] else []

        features = unique_ordered([
            (v.get(col["sustainability"]) or "").strip()
            for v in variants
        ]) if col["sustainability"] else []

        prices = unique_ordered([
            (v.get(col["price"]) or "").strip()
            for v in variants
        ]) if col["price"] else []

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
            if descriptions:
                for d in descriptions:
                    if d not in item.get("paragraphs", []):
                        new_paragraphs.append(d)
            if colors and "farben" not in existing_prefixes:
                new_paragraphs.append("Farben: " + " | ".join(colors))
            if surfaces and "oberfläche" not in existing_prefixes:
                new_paragraphs.append("Oberfläche: " + ", ".join(surfaces))
            if countries and "herstellung" not in existing_prefixes:
                new_paragraphs.append("Herstellung: " + ", ".join(countries))
            if features and "nachhaltigkeit" not in existing_prefixes:
                new_paragraphs.append("Nachhaltigkeit: " + ", ".join(features))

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
            if descriptions:
                new_paragraphs.extend(descriptions)
            if materials:
                new_paragraphs.append("Material: " + ", ".join(materials))
            if sizes:
                size_str = ", ".join(sizes)
                if overall:
                    size_str += " (" + ", ".join(overall) + ")"
                new_paragraphs.append("Grösse: " + size_str)
            if colors:
                new_paragraphs.append("Farben: " + " | ".join(colors))
            if surfaces:
                new_paragraphs.append("Oberfläche: " + ", ".join(surfaces))
            if prices:
                new_paragraphs.append("Preis: CHF " + ", ".join(prices))
            if countries:
                new_paragraphs.append("Herstellung: " + ", ".join(countries))
            if features:
                new_paragraphs.append("Nachhaltigkeit: " + ", ".join(features))

            new_item = {
                "slug": item_slug,
                "brandSlug": "reiz",
                "brand": "Reiz",
                "title": model_display,
                "thumb": image_urls[0] if image_urls else "",
                "images": image_urls,
                "paragraphs": new_paragraphs,
            }
            catalog["items"].append(new_item)
            created += 1
            print(f"  Created: {item_slug} ({len(image_urls)} images)")

    before = sum(1 for it in catalog["items"] if it.get("brandSlug") == "reiz")
    catalog["items"] = [
        it for it in catalog["items"]
        if it.get("brandSlug") != "reiz" or it.get("thumb")
    ]
    after = sum(1 for it in catalog["items"] if it.get("brandSlug") == "reiz")
    removed = before - after
    if removed:
        print(f"\n  Removed {removed} Reiz entries without images")

    for brand in catalog.get("brands", []):
        if brand.get("slug") == "reiz":
            brand["modelCount"] = after
            break

    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nDone: {updated} updated, {created} created, {removed} removed")
    print(f"Total Reiz models in catalog: {after}")


if __name__ == "__main__":
    main()
