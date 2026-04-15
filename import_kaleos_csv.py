#!/usr/bin/env python3
"""
Enrich existing Kaleos entries in catalog.json with data from the Kaleos showroom CSV.
- Generates image URLs from the reference number using the pattern:
  https://kaleoscollection.com/fotos/monturas/{REF}/originals/{REF}-1.jpg
- Only updates entries that already exist in catalog.json (from Showroom_Komplett).
- Does NOT create new entries or remove entries without images.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

BRAND_SLUG = "kaleos"
BRAND_DISPLAY = "Kaleos"
IMAGE_URL_TEMPLATE = "https://kaleoscollection.com/fotos/monturas/{ref}/originals/{ref}-1.jpg"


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
    with open(csv_path, encoding="mac_roman") as f:
        reader = csv.DictReader(f, delimiter=";")
        headers = reader.fieldnames or []
        col_map = {
            "ref": headers[0],
            "brand": find_col(headers, "Brand") or headers[1],
            "model": find_col(headers, "Model Name") or headers[2],
            "description": find_col(headers, "Brief description") or headers[3],
            "form": find_col(headers, "Form") or headers[7],
            "color_num": find_col(headers, "Color number") or headers[8],
            "color_name": find_col(headers, "Color (please specify") or headers[9],
            "material": find_col(headers, "Material") or headers[10],
            "glass_size": find_col(headers, "Glass size") or headers[11],
            "nose_bridge": find_col(headers, "nose bridge") or headers[14],
            "surface": find_col(headers, "Surface") or headers[16],
            "delivery": find_col(headers, "Scope of delivery") or headers[17],
            "clip": find_col(headers, "Clip") or headers[18],
            "country": find_col(headers, "Country of manufacture") or headers[19],
            "sustainability": find_col(headers, "Sustainability") or headers[20],
            "price": find_col(headers, "Purchase price") or headers[21],
        }
        rows = []
        for row in reader:
            ref = (row.get(col_map["ref"]) or "").strip()
            model = (row.get(col_map["model"]) or "").strip()
            if not ref or not model:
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


def make_image_url(ref: str) -> str:
    return IMAGE_URL_TEMPLATE.format(ref=ref)


def main() -> None:
    root = Path(__file__).resolve().parent
    csv_path = root / "Hersteller" / "Kaleos" / "modelle" / "kaleos.csv"
    catalog_path = root / "dist" / "showroom" / "catalog.json"

    if not csv_path.is_file():
        raise SystemExit(f"CSV not found: {csv_path}")
    if not catalog_path.is_file():
        raise SystemExit(f"catalog.json not found: {catalog_path}")

    rows, col = read_csv_rows(csv_path)
    print(f"Read {len(rows)} data rows from CSV")

    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    ref_to_color: dict[str, str] = {}

    scraped_colors_path = root / "_kaleos_scraped_colors.json"
    if scraped_colors_path.is_file():
        with open(scraped_colors_path, encoding="utf-8") as f:
            scraped = json.load(f)
        ref_to_color.update(scraped)
        print(f"Loaded {len(scraped)} scraped colors from {scraped_colors_path.name}")

    grouped: dict[str, list[dict]] = defaultdict(list)
    canonical_name: dict[str, str] = {}
    for row in rows:
        model = (row.get(col["model"]) or "").strip()
        ref = (row.get(col["ref"]) or "").strip()
        color_num = (row.get(col["color_num"]) or "").strip()
        color_name = (row.get(col["color_name"]) or "").strip()
        key = model.lower()
        grouped[key].append(row)
        if key not in canonical_name:
            canonical_name[key] = model.title()
        if ref:
            label = f"COL {color_num} {color_name}".strip()
            ref_to_color[ref] = label

    slug_to_item: dict[str, dict] = {}
    title_to_item: dict[str, dict] = {}
    for item in catalog.get("items", []):
        if item.get("brandSlug") == BRAND_SLUG:
            slug_to_item[item["slug"]] = item
            title_to_item[item["title"].lower()] = item

    updated = 0
    skipped = 0

    for model_lower, variants in sorted(grouped.items()):
        item_slug = slugify(f"{BRAND_SLUG}-{model_lower}")

        image_urls = unique_ordered([
            make_image_url((v.get(col["ref"]) or "").strip())
            for v in variants
            if (v.get(col["ref"]) or "").strip()
        ])

        colors = unique_ordered([
            f"COL {(v.get(col['color_num']) or '').strip()} {(v.get(col['color_name']) or '').strip()}".strip()
            for v in variants
        ])

        descriptions = unique_ordered([
            (v.get(col["description"]) or "").strip()
            for v in variants
            if (v.get(col["description"]) or "").strip()
            and (v.get(col["description"]) or "").strip() not in ("#REF!", "#BEZUG!")
        ])

        forms = unique_ordered([
            (v.get(col["form"]) or "").strip()
            for v in variants
        ])

        countries = unique_ordered([
            (v.get(col["country"]) or "").strip()
            for v in variants
        ])

        item = slug_to_item.get(item_slug)
        if not item:
            for cat_title, cat_item in title_to_item.items():
                if cat_title.startswith(model_lower) or model_lower.startswith(cat_title):
                    item = cat_item
                    break

        if not item:
            skipped += 1
            print(f"  Skipped (not in Showroom): {model_lower}")
            continue

        if image_urls:
            if not item.get("images"):
                item["thumb"] = image_urls[0]
                item["images"] = image_urls

        labels = []
        for img_path in item.get("images", []):
            fname = img_path.rsplit("/", 1)[-1] if "/" in img_path else img_path
            ref_match = re.match(r"(A\d{5,7})", fname)
            if ref_match and ref_match.group(1) in ref_to_color:
                labels.append(ref_to_color[ref_match.group(1)])
            else:
                labels.append("")
        if any(labels):
            item["imageLabels"] = labels

        existing_prefixes = set()
        for p in item.get("paragraphs", []):
            prefix = p.split(":")[0].strip().lower() if ":" in p else ""
            existing_prefixes.add(prefix)

        new_paragraphs = []
        if forms and "form" not in existing_prefixes:
            new_paragraphs.append("Form: " + ", ".join(forms))
        if descriptions:
            first_desc = descriptions[0]
            if "beschreibung" not in existing_prefixes:
                new_paragraphs.append("Beschreibung: " + first_desc)
        if colors:
            new_paragraphs.append("Farben (Details): " + " | ".join(colors))
        if countries and "herstellung" not in existing_prefixes:
            new_paragraphs.append("Herstellung: " + ", ".join(countries))

        if new_paragraphs:
            merged = item.get("paragraphs", []) + new_paragraphs
            seen = []
            for pp in merged:
                if pp not in seen:
                    seen.append(pp)
            item["paragraphs"] = seen

        updated += 1
        print(f"  Updated: {item['slug']} ({len(image_urls)} images)")

    # Second pass: label any remaining Kaleos items using ref_to_color
    # (covers showroom-only models not in kaleos.csv)
    labeled_extra = 0
    for item in catalog.get("items", []):
        if item.get("brandSlug") != BRAND_SLUG or item.get("imageLabels"):
            continue
        labels = []
        for img_path in item.get("images", []):
            fname = img_path.rsplit("/", 1)[-1] if "/" in img_path else img_path
            ref_match = re.match(r"(A\d{5,7})", fname)
            if ref_match and ref_match.group(1) in ref_to_color:
                labels.append(ref_to_color[ref_match.group(1)])
            else:
                labels.append("")
        if any(labels):
            item["imageLabels"] = labels
            labeled_extra += 1

    total = sum(1 for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG)

    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nDone: {updated} updated, {skipped} skipped (not in Showroom)")
    print(f"Extra models labeled from scraped data: {labeled_extra}")
    print(f"Total Kaleos models in catalog: {total}")


if __name__ == "__main__":
    main()
