#!/usr/bin/env python3
"""
Enrich Lesca entries in catalog.json with data from the Lesca showroom CSV.
- Matches CSV models to existing catalog entries by model name (case-insensitive).
- Updates thumb/images with URLs from the CSV (main image + gallery).
- Filters out placeholder images.
- Adds form, manufacturing, and feature paragraphs.
- Creates new catalog entries for models not yet present.
- Removes Lesca entries without images.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

BRAND_SLUG = "lesca"
BRAND_DISPLAY = "Lesca"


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
            "main_image": find_col(headers, "Main image") or headers[3],
            "gallery": find_col(headers, "Gallery") or headers[4],
            "form": find_col(headers, "Form") or "",
            "color_num": find_col(headers, "Color number") or "",
            "color_name": find_col(headers, "Color") or "",
            "material": find_col(headers, "Material") or "",
            "glass_size": find_col(headers, "Glass size") or "",
            "frame_width": find_col(headers, "Frame width") or "",
            "nose_bridge": find_col(headers, "nose bridge") or "",
            "weight": find_col(headers, "Weight") or "",
            "surface": find_col(headers, "Surface") or "",
            "delivery": find_col(headers, "Scope of delivery") or "",
            "clip": find_col(headers, "Clip") or "",
            "country": find_col(headers, "Country") or "",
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


def parse_gallery(gallery_raw: str) -> list[str]:
    """Parse pipe-separated gallery URLs, filter out placeholders."""
    if not gallery_raw:
        return []
    urls = [u.strip() for u in gallery_raw.split("|") if u.strip()]
    return [u for u in urls if u.startswith("http") and "Placeholder" not in u]


def clean_description(desc: str) -> str:
    """Remove trailing )] artifact from descriptions."""
    desc = desc.strip()
    if desc.endswith(")]"):
        desc = desc[:-2].strip()
    return desc


def unique_ordered(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def val(row: dict, col_map: dict, key: str) -> str:
    col_name = col_map.get(key, "")
    if not col_name:
        return ""
    return (row.get(col_name) or "").strip()


FILENAME_PREFIX_OVERRIDES: dict[str, list[str]] = {
    "KLAR": ["NH_KLAR-", "KLAR-"],
    "VOD.K": ["VODK-", "VOD-K-"],
    "MOSE REEDITION": ["MOSE-REEDITION-", "MOSE-"],
    "TORO XL": ["TORO-XL-", "TOROXL-"],
    "CROWN XL LIMITED EDITION": ["CROWN-XL-"],
    "DECA LIMITED EDITION": ["DECA-"],
    "TUPAC": ["TUPAC-V2-", "TUPAC-"],
    "CUBA": ["CUBA-XL-", "CUBA-"],
    "GASTON XL": ["GASTON-XL-", "GASTON-"],
    "ICON XL": ["ICON-XL-", "ICON-"],
    "PUNO XL": ["PUNO-XL-", "PUNO-"],
}


def extract_color_code(filename: str, model_title: str) -> str:
    """Extract color code from a Lesca image filename given the model title."""
    stem = Path(filename).stem.upper()
    model_up = model_title.upper()

    candidates = list(FILENAME_PREFIX_OVERRIDES.get(model_up, []))
    default = model_up.replace(" ", "-") + "-"
    if default not in candidates:
        candidates.append(default)
    no_hyph = model_up.replace(" ", "").replace("-", "") + "-"
    if no_hyph not in candidates:
        candidates.append(no_hyph)

    remaining = None
    for prefix in candidates:
        if stem.startswith(prefix):
            remaining = stem[len(prefix):]
            break

    if not remaining:
        return ""

    # If remaining starts with the view indicator (F-/S-), there is no
    # embedded color code — the prefix already consumed it.
    if remaining.startswith(("F-", "S-")):
        return ""

    for sep in ("-F-", "-S-"):
        if sep in remaining:
            remaining = remaining.split(sep, 1)[0]
            break

    return remaining.strip("-") if remaining else ""


def _norm_code(code: str) -> str:
    """Normalize a color code for fuzzy matching (strip non-alnum, upper)."""
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def build_color_label_map(csv_path: Path) -> dict[str, dict[str, str]]:
    """Build {model_upper: {color_code_upper: full_label}} from lesca_showroom CSV.

    Also stores normalized keys for fuzzy matching.
    """
    label_map: dict[str, dict[str, str]] = defaultdict(dict)
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)
        for row in reader:
            if len(row) < 8:
                continue
            model = row[1].strip()
            color_num_name = row[7].strip()
            if not model or not color_num_name:
                continue
            parts = color_num_name.split(" - ", 1)
            code = parts[0].strip().upper()
            if code:
                label_map[model.upper()][code] = color_num_name
                norm = _norm_code(code)
                if norm != code:
                    label_map[model.upper()][norm] = color_num_name
    return dict(label_map)


def main() -> None:
    root = Path(__file__).resolve().parent
    csv_path = root / "Hersteller" / "Lesca" / "lesca_showroom - lesca_showroom.csv.csv"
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
        model = val(row, col, "model")
        key = model.lower()
        grouped[key].append(row)
        if key not in canonical_name:
            canonical_name[key] = model

    print(f"Found {len(grouped)} unique models")

    slug_to_item: dict[str, dict] = {}
    for item in catalog.get("items", []):
        if item.get("brandSlug") == BRAND_SLUG:
            slug_to_item[item["slug"]] = item

    updated = 0
    created = 0

    for model_lower, variants in sorted(grouped.items()):
        model_display = canonical_name[model_lower]
        item_slug = slugify(f"{BRAND_SLUG}-{model_lower}")

        main_images = unique_ordered([
            val(v, col, "main_image")
            for v in variants
        ])
        main_images = [u for u in main_images if u.startswith("http")]

        gallery_images: list[str] = []
        for v in variants:
            gallery_images.extend(parse_gallery(val(v, col, "gallery")))
        gallery_images = unique_ordered(gallery_images)

        all_images = unique_ordered(main_images + gallery_images)

        descriptions = unique_ordered([
            clean_description(val(v, col, "description"))
            for v in variants
            if val(v, col, "description")
        ])

        forms = unique_ordered([val(v, col, "form") for v in variants if val(v, col, "form")])
        materials = unique_ordered([val(v, col, "material") for v in variants if val(v, col, "material")])
        sizes = unique_ordered([val(v, col, "glass_size") for v in variants if val(v, col, "glass_size")])
        frame_widths = unique_ordered([val(v, col, "frame_width") for v in variants if val(v, col, "frame_width")])
        nose_bridges = unique_ordered([val(v, col, "nose_bridge") for v in variants if val(v, col, "nose_bridge")])
        weights = unique_ordered([val(v, col, "weight") for v in variants if val(v, col, "weight")])
        surfaces = unique_ordered([val(v, col, "surface") for v in variants if val(v, col, "surface")])
        countries = unique_ordered([val(v, col, "country") for v in variants if val(v, col, "country")])
        features = unique_ordered([val(v, col, "sustainability") for v in variants if val(v, col, "sustainability")])
        prices = unique_ordered([val(v, col, "price") for v in variants if val(v, col, "price")])

        color_details: list[str] = []
        for v in variants:
            cn = val(v, col, "color_num")
            cname = val(v, col, "color_name")
            if cn and cname and cn != cname:
                color_details.append(f"{cn} ({cname})")
            elif cn:
                color_details.append(cn)
            elif cname:
                color_details.append(cname)
        color_details = unique_ordered(color_details)

        if item_slug in slug_to_item:
            item = slug_to_item[item_slug]

            if all_images and not item.get("images"):
                item["thumb"] = all_images[0]
                item["images"] = all_images

            existing_prefixes = set()
            for p in item.get("paragraphs", []):
                prefix = p.split(":")[0].strip().lower() if ":" in p else ""
                existing_prefixes.add(prefix)

            new_paragraphs = []
            if descriptions and "beschreibung" not in existing_prefixes:
                new_paragraphs.append("Beschreibung: " + " ".join(descriptions))
            if materials and "material" not in existing_prefixes:
                new_paragraphs.append("Material: " + ", ".join(materials))
            if forms and "form" not in existing_prefixes:
                new_paragraphs.append("Form: " + ", ".join(forms))
            if sizes and "grösse" not in existing_prefixes:
                size_text = ", ".join(sizes)
                if frame_widths:
                    size_text += " | Rahmenbreite: " + ", ".join(frame_widths)
                if nose_bridges:
                    size_text += " | Steg: " + ", ".join(nose_bridges)
                new_paragraphs.append("Grösse: " + size_text)
            if weights and "gewicht" not in existing_prefixes:
                new_paragraphs.append("Gewicht: " + ", ".join(w + "g" if not w.endswith("g") else w for w in weights))
            if surfaces and "oberfläche" not in existing_prefixes:
                new_paragraphs.append("Oberfläche: " + ", ".join(surfaces))
            if color_details:
                new_paragraphs.append("Farben (Details): " + " | ".join(color_details))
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
            print(f"  Updated: {item_slug} ({len(all_images)} images)")

        else:
            new_paragraphs = []
            if descriptions:
                new_paragraphs.append("Beschreibung: " + " ".join(descriptions))
            if materials:
                new_paragraphs.append("Material: " + ", ".join(materials))
            if forms:
                new_paragraphs.append("Form: " + ", ".join(forms))
            if sizes:
                size_text = ", ".join(sizes)
                if frame_widths:
                    size_text += " | Rahmenbreite: " + ", ".join(frame_widths)
                if nose_bridges:
                    size_text += " | Steg: " + ", ".join(nose_bridges)
                new_paragraphs.append("Grösse: " + size_text)
            if weights:
                new_paragraphs.append("Gewicht: " + ", ".join(w + "g" if not w.endswith("g") else w for w in weights))
            if surfaces:
                new_paragraphs.append("Oberfläche: " + ", ".join(surfaces))
            if color_details:
                new_paragraphs.append("Farben (Details): " + " | ".join(color_details))
            if prices:
                new_paragraphs.append("EK-Preis: " + ", ".join(prices))
            if countries:
                new_paragraphs.append("Herstellung: " + ", ".join(countries))
            if features:
                new_paragraphs.append("Features: " + ", ".join(features))

            new_item = {
                "slug": item_slug,
                "brandSlug": BRAND_SLUG,
                "brand": BRAND_DISPLAY,
                "title": model_display,
                "thumb": all_images[0] if all_images else "",
                "images": all_images,
                "paragraphs": new_paragraphs,
            }
            catalog["items"].append(new_item)
            created += 1
            print(f"  Created: {item_slug} ({len(all_images)} images)")

    # ── imageLabels from lesca_showroom CSV ──
    color_label_map = build_color_label_map(csv_path)
    print(f"\n=== Adding imageLabels ===")
    print(f"  Color data for {len(color_label_map)} models from CSV")

    labeled = 0
    for item in catalog.get("items", []):
        if item.get("brandSlug") != BRAND_SLUG:
            continue
        images = item.get("images", [])
        if not images:
            continue

        model_title = item.get("title", "")
        model_colors = color_label_map.get(model_title.upper(), {})
        labels: list[str] = []

        for img_path in images:
            fname = img_path.rsplit("/", 1)[-1] if "/" in img_path else img_path
            code = extract_color_code(fname, model_title)
            if code and code in model_colors:
                labels.append(model_colors[code])
            elif code and _norm_code(code) in model_colors:
                labels.append(model_colors[_norm_code(code)])
            elif code:
                labels.append(code)
            else:
                labels.append("")

        if any(labels):
            item["imageLabels"] = labels
            labeled += 1
            unique = list(dict.fromkeys(lb for lb in labels if lb))
            print(f"  {model_title:30s}  {len(images):2d} images  labels={unique}")

    before = sum(1 for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG)
    catalog["items"] = [
        it for it in catalog["items"]
        if it.get("brandSlug") != BRAND_SLUG or it.get("thumb")
    ]
    after = sum(1 for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG)
    removed = before - after
    if removed:
        print(f"\n  Removed {removed} Lesca entries without images")

    for brand in catalog.get("brands", []):
        if brand.get("slug") == BRAND_SLUG:
            brand["modelCount"] = after
            break

    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nDone: {updated} updated, {created} created, {removed} removed")
    print(f"  {labeled} models labeled with colors")
    print(f"Total Lesca models in catalog: {after}")


if __name__ == "__main__":
    main()
