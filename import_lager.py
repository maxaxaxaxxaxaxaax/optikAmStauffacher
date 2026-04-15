#!/usr/bin/env python3
"""
Import glasses from the Lager CSV into catalog.json for the showroom.
Only imports models for the allowed showroom brands (see BRAND_MAP).
Groups color/size variants into a single entry per model.
After import, the catalog is filtered to those brands only; Götti image items get brandSlug goetti.
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import unicodedata
from collections import defaultdict
from pathlib import Path

# CSV column "Linie" (exact string) -> catalog brandSlug
BRAND_MAP: dict[str, str] = {
    "AHLEM": "ahlem",
    "Brett": "brett",
    "Dick Moby": "dick-moby",
    "DuCloux": "ducloux",
    "DuCloux XIX": "ducloux",
    "Edwardson Eyewear": "edwardson",
    "Götti": "goetti",
    "Kaleos": "kaleos",
    "Klenze & Baum": "klenze-baum",
    "Lesca": "lesca",
    "LGR": "lgr",
    "Matsuda": "matsuda",
    "Pontet": "pontet",
    "REIZ": "reiz",
    "Suzy Glam": "suzy-glam",
    "The Other Glasses": "the-other-glasses",
}

ALLOWED_BRAND_SLUGS: frozenset[str] = frozenset(BRAND_MAP.values())

# Display order and default names for catalog["brands"] after filtering
BRAND_DISPLAY: list[tuple[str, str]] = [
    ("reiz", "Reiz"),
    ("lesca", "Lesca"),
    ("goetti", "Götti"),
    ("the-other-glasses", "The Other Glasses"),
    ("suzy-glam", "Suzy Glam"),
    ("ducloux", "Ducloux"),
    ("edwardson", "Edwardson"),
    ("kaleos", "Kaleos"),
    ("ahlem", "Ahlem"),
    ("pontet", "Pontet"),
    ("brett", "Brett"),
    ("dick-moby", "Dick Moby"),
    ("klenze-baum", "Klenze & Baum"),
    ("lgr", "LGR"),
    ("matsuda", "Matsuda"),
]


def slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


def effective_brand_slug(item: dict) -> str | None:
    bs = (item.get("brandSlug") or "").strip()
    if bs in ALLOWED_BRAND_SLUGS:
        return bs
    brand = (item.get("brand") or "").strip()
    if not brand:
        return None
    s = slugify(brand)
    if s.startswith("goetti"):
        return "goetti"
    if s in ALLOWED_BRAND_SLUGS:
        return s
    first = brand.split()[0]
    sf = slugify(first)
    if sf in ALLOWED_BRAND_SLUGS:
        return sf
    return None


def filter_catalog_to_allowed_brands(
    catalog: dict,
    logo_paths: dict[str, str] | None = None,
) -> None:
    slug_to_display = {slug: name for slug, name in BRAND_DISPLAY}
    logo_paths = logo_paths or {}

    kept: list[dict] = []
    for item in catalog.get("items", []):
        eff = effective_brand_slug(item)
        if eff is None:
            continue
        item["brandSlug"] = eff
        item["brand"] = slug_to_display.get(eff, item.get("brand", ""))
        kept.append(item)
    catalog["items"] = kept

    brand_counts: dict[str, int] = defaultdict(int)
    for item in kept:
        brand_counts[item["brandSlug"]] += 1

    old_by_slug = {b.get("slug", ""): b for b in catalog.get("brands", [])}
    new_brands: list[dict] = []
    for slug, default_name in BRAND_DISPLAY:
        prev = old_by_slug.get(slug, {})
        default_logo = logo_paths.get(slug, f"assets/brand-logos/{slug}.png")
        thumb = prev.get("thumb") or default_logo
        logo = prev.get("logo") or default_logo
        name = prev.get("name") or default_name
        new_brands.append({
            "name": name,
            "slug": slug,
            "thumb": thumb,
            "logo": logo,
            "modelCount": brand_counts.get(slug, 0),
        })
    catalog["brands"] = new_brands


IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"}

HERSTELLER_FOLDER_SLUG: dict[str, str] = {
    "DickMoby": "dick-moby",
    "SuzyGlam": "suzy-glam",
    "TheOtherGlasses": "the-other-glasses",
}


def ensure_brand_logo_files(root: Path, assets_logos: Path) -> None:
    """Scan Hersteller/*/logo/ and copy the first image found per brand."""
    assets_logos.mkdir(parents=True, exist_ok=True)
    hersteller_dir = root / "Hersteller"
    if not hersteller_dir.is_dir():
        return
    for brand_dir in sorted(hersteller_dir.iterdir()):
        if not brand_dir.is_dir():
            continue
        logo_dir = brand_dir / "logo"
        if not logo_dir.is_dir():
            continue
        imgs = sorted(
            (p for p in logo_dir.iterdir()
             if p.is_file() and p.suffix.lower() in IMAGE_EXT),
            key=lambda p: p.name.lower(),
        )
        if not imgs:
            continue
        slug = HERSTELLER_FOLDER_SLUG.get(brand_dir.name, slugify(brand_dir.name))
        ext = imgs[0].suffix.lower()
        shutil.copy2(imgs[0], assets_logos / f"{slug}{ext}")


def discover_brand_logo_paths(assets_logos: Path) -> dict[str, str]:
    """Return {slug: relative_path} for every brand logo file in assets_logos."""
    result: dict[str, str] = {}
    if not assets_logos.is_dir():
        return result
    for f in assets_logos.iterdir():
        if f.is_file() and f.suffix.lower() in IMAGE_EXT:
            result[f.stem] = f"assets/brand-logos/{f.name}"
    return result


def unique_ordered(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def format_price_range(prices: list[str]) -> str:
    nums = []
    for p in prices:
        p = p.strip().replace(",", ".")
        try:
            nums.append(float(p))
        except ValueError:
            continue
    if not nums:
        return ""
    lo, hi = min(nums), max(nums)
    if lo == hi:
        return f"CHF {lo:.2f}"
    return f"CHF {lo:.2f} – {hi:.2f}"


def main() -> None:
    root = Path(__file__).resolve().parent
    csv_path = root / "Lager" / "liste.xlsx - Export.csv"
    catalog_path = root / "dist" / "showroom" / "catalog.json"
    assets_logos = root / "dist" / "showroom" / "assets" / "brand-logos"

    ensure_brand_logo_files(root, assets_logos)

    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    canonical_model: dict[tuple[str, str], str] = {}
    for row in rows:
        brand_csv = row["Linie"].strip()
        if brand_csv not in BRAND_MAP:
            continue
        model = row["Modell"].strip()
        if not model:
            continue
        brand_slug = BRAND_MAP[brand_csv]
        key = (brand_slug, model.lower())
        grouped[key].append(row)
        if key not in canonical_model:
            canonical_model[key] = model

    existing_slugs = {item["slug"] for item in catalog.get("items", [])}

    new_items: list[dict] = []
    for (brand_slug, model_lower), variants in sorted(grouped.items()):
        model = canonical_model[(brand_slug, model_lower)]
        item_slug = slugify(f"{brand_slug}-{model}")

        if item_slug in existing_slugs:
            continue

        brand_csv = variants[0]["Linie"].strip()
        colors = unique_ordered([v["Farbe"].strip() for v in variants])
        sizes = unique_ordered([v["Größe"].strip() for v in variants])
        materials = unique_ordered([v["Material"].strip() for v in variants])
        groups = unique_ordered([v["Gruppe"].strip() for v in variants])
        prices = [v["VK-Preis"].strip() for v in variants if v["VK-Preis"].strip()]

        paragraphs: list[str] = []
        if materials:
            paragraphs.append("Material: " + ", ".join(materials))
        if sizes:
            paragraphs.append("Grösse: " + ", ".join(sizes))
        if colors:
            paragraphs.append("Farben: " + ", ".join(colors))
        price_str = format_price_range(prices)
        if price_str:
            paragraphs.append("Preis: " + price_str)
        if groups:
            paragraphs.append("Kategorie: " + ", ".join(groups))

        new_items.append({
            "slug": item_slug,
            "brandSlug": brand_slug,
            "brand": brand_csv,
            "title": model,
            "thumb": "",
            "images": [],
            "paragraphs": paragraphs,
        })

    catalog["items"].extend(new_items)
    logo_paths = discover_brand_logo_paths(assets_logos)
    filter_catalog_to_allowed_brands(catalog, logo_paths)

    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Imported {len(new_items)} new models from CSV (before filter, incl. duplicates skipped)")
    print(f"Total items in catalog: {len(catalog['items'])}")
    for brand in catalog.get("brands", []):
        print(f"  {brand['name']}: {brand.get('modelCount', 0)} models")


if __name__ == "__main__":
    main()
