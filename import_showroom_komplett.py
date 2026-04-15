#!/usr/bin/env python3
"""
Replace the entire showroom catalog with data from the master CSV.

Reads:  CSV/Merge/Showroom_Komplett - Showroom_Komplett.csv.csv
Reads:  Scraped Produktinformationen CSVs from Hersteller/*/Produktinformationen_*.csv
Keeps:  existing images & rich descriptions from current catalog.json (as fallback)
Writes: dist/showroom/catalog.json  (full replacement)

Re-run whenever the CSV is updated or scrapers have produced new data.
"""
from __future__ import annotations

import csv
import glob
import json
import re
import shutil
import unicodedata
from collections import defaultdict
from pathlib import Path

# ---------------------------------------------------------------------------
# Brand mapping: CSV "Linie" value  ->  (brandSlug, displayName)
# ---------------------------------------------------------------------------
BRAND_MAP: dict[str, tuple[str, str]] = {
    "AHLEM":                ("ahlem",           "Ahlem"),
    "BRETT":                 ("brett",           "Brett"),
    "Dick Moby":            ("dick-moby",       "Dick Moby"),
    "DuCloux":              ("ducloux",         "Ducloux"),
    "Edwardson Eyewear":    ("edwardson",       "Edwardson"),
    "Götti":                ("goetti",          "Götti"),
    "Kaleos":               ("kaleos",          "Kaleos"),
    "Klenze&Baum Sleek":    ("klenze-baum",     "Klenze & Baum"),
    "Klenze&Baum AceLike":  ("klenze-baum",     "Klenze & Baum"),
    "Klenze&Baum VoYou":    ("klenze-baum",     "Klenze & Baum"),
    "Klenze&Baum Asket":    ("klenze-baum",     "Klenze & Baum"),
    "L.G.R":                ("lgr",             "LGR"),
    "Lesca":                ("lesca",           "Lesca"),
    "MATSUDA":              ("matsuda",         "Matsuda"),
    "Pontet":               ("pontet",          "Pontet"),
    "REIZ":                 ("reiz",            "Reiz"),
    "Suzy Glam":            ("suzy-glam",       "Suzy Glam"),
    "The Other Glasses":    ("the-other-glasses","The Other Glasses"),
}

BRAND_ORDER: list[tuple[str, str]] = [
    ("reiz",                "Reiz"),
    ("lesca",               "Lesca"),
    ("goetti",              "Götti"),
    ("the-other-glasses",   "The Other Glasses"),
    ("suzy-glam",           "Suzy Glam"),
    ("ducloux",             "Ducloux"),
    ("edwardson",           "Edwardson"),
    ("kaleos",              "Kaleos"),
    ("ahlem",               "Ahlem"),
    ("pontet",              "Pontet"),
    ("brett",               "Brett"),
    ("dick-moby",           "Dick Moby"),
    ("klenze-baum",         "Klenze & Baum"),
    ("lgr",                 "LGR"),
    ("matsuda",             "Matsuda"),
]

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"}

SCRAPED_BRAND_MAP: dict[str, str] = {
    "AHLEM": "ahlem",
    "BRETT": "brett",
    "DICKMOBY": "dick-moby",
    "Dick Moby": "dick-moby",
    "DUCLOUX": "ducloux",
    "DuCloux": "ducloux",
    "EDWARDSON": "edwardson",
    "Edwardson": "edwardson",
    "Edwardson Eyewear": "edwardson",
    "GOETTI": "goetti",
    "Götti": "goetti",
    "Goetti": "goetti",
    "KALEOS": "kaleos",
    "Kaleos": "kaleos",
    "Klenze & Baum": "klenze-baum",
    "KLENZEBAUM": "klenze-baum",
    "KlenzeBaum": "klenze-baum",
    "LESCA": "lesca",
    "Lesca": "lesca",
    "L.G.R": "lgr",
    "LGR": "lgr",
    "Lesca": "lesca",
    "MATSUDA": "matsuda",
    "Matsuda": "matsuda",
    "Pontet": "pontet",
    "REIZ": "reiz",
    "Suzy Glam": "suzy-glam",
    "The Other Glasses": "the-other-glasses",
}


def _normalise_for_match(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", name).lower().strip()


def load_scraped_data(root: Path) -> dict[str, dict[str, dict]]:
    """Load all Produktinformationen CSVs from Hersteller/*/.

    Returns: { brandSlug: { model_lower: {description, thumb, images, form, material, ...} } }
    """
    scraped: dict[str, dict[str, dict]] = {}
    pattern = str(root / "Hersteller" / "*" / "Produktinformationen_*.csv")
    csv_files = glob.glob(pattern)

    if not csv_files:
        print("  No scraped Produktinformationen CSVs found.")
        return scraped

    for csv_file in sorted(csv_files):
        path = Path(csv_file)
        print(f"  Loading {path.name}...")
        try:
            with open(path, encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    brand_raw = (row.get("Brand / Hersteller") or "").strip()
                    model = (row.get("Modellname") or "").strip()
                    if not brand_raw or not model:
                        continue

                    brand_slug = SCRAPED_BRAND_MAP.get(brand_raw)
                    if not brand_slug:
                        for key, slug in SCRAPED_BRAND_MAP.items():
                            if _normalise_for_match(brand_raw).startswith(_normalise_for_match(key)):
                                brand_slug = slug
                                break
                    if not brand_slug:
                        continue

                    scraped.setdefault(brand_slug, {})
                    model_key = _normalise_for_match(model)

                    desc = (row.get("Kurzbeschreibung (ca. 80 - 100 Woerter)")
                            or row.get("Kurzbeschreibung (ca. 80 - 100 Wörter)")
                            or "").strip()
                    main_img = (row.get("Hauptbild (URL oder Bildname)") or "").strip()
                    gallery_raw = (row.get("Galerie / weitere Bilder (URLs oder Bildnamen)") or "").strip()
                    gallery = [g.strip() for g in gallery_raw.split("|") if g.strip()] if gallery_raw else []
                    form = (row.get("Form") or "").strip()
                    material_s = (row.get("Material (Acetat, Metall, Titan, 3D etc.)") or "").strip()
                    colour = (row.get("Farbnummer / Farbbezeichnung") or "").strip()

                    all_imgs = ([main_img] if main_img else []) + gallery

                    if model_key not in scraped[brand_slug]:
                        scraped[brand_slug][model_key] = {
                            "description": desc,
                            "thumb": main_img,
                            "images": all_imgs,
                            "form": form,
                            "material": material_s,
                            "colours": [colour] if colour else [],
                        }
                    else:
                        existing = scraped[brand_slug][model_key]
                        if colour and colour not in existing["colours"]:
                            existing["colours"].append(colour)
                        for img in all_imgs:
                            if img and img not in existing["images"]:
                                existing["images"].append(img)
        except Exception as e:
            print(f"    WARNING: Failed to load {path.name}: {e}")

    total = sum(len(models) for models in scraped.values())
    print(f"  Loaded scraped data: {total} models across {len(scraped)} brands\n")
    return scraped


def _strip_typ_disambiguation_suffix(title: str) -> str:
    """Remove ' (Korrektur)' / ' (Sonne)' from Dick Moby titles when re-importing."""
    if not title:
        return ""
    return re.sub(r"\s*\((Korrektur|Sonne)\)\s*$", "", title.strip(), flags=re.I).strip()


def slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


def unique_ordered(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def format_price_range(prices: list[str]) -> str:
    nums: list[float] = []
    for p in prices:
        p = p.strip().replace(",", ".")
        try:
            nums.append(float(p))
        except ValueError:
            continue
    nums = [n for n in nums if n > 0]
    if not nums:
        return ""
    lo, hi = min(nums), max(nums)
    if lo == hi:
        return f"CHF {lo:.2f}"
    return f"CHF {lo:.2f} – {hi:.2f}"


def resolve_brand(linie: str) -> tuple[str, str] | None:
    """Return (brandSlug, displayName) or None if brand unknown."""
    entry = BRAND_MAP.get(linie)
    if entry:
        return entry
    for prefix, val in BRAND_MAP.items():
        if linie.startswith(prefix):
            return val
    return None


def load_old_catalog(path: Path) -> dict:
    if not path.is_file():
        return {"generated": True, "brands": [], "items": [], "warnings": []}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_old_index(catalog: dict) -> dict[str, dict]:
    """Index old items by slug for image lookup."""
    idx: dict[str, dict] = {}
    for item in catalog.get("items", []):
        idx[item["slug"]] = item
    return idx


def discover_brand_logos(assets_logos: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    if not assets_logos.is_dir():
        return result
    for f in assets_logos.iterdir():
        if f.is_file() and f.suffix.lower() in IMAGE_EXT:
            result[f.stem] = f"assets/brand-logos/{f.name}"
    return result


def ensure_brand_logo_files(root: Path, assets_logos: Path) -> None:
    assets_logos.mkdir(parents=True, exist_ok=True)
    hersteller_dir = root / "Hersteller"
    if not hersteller_dir.is_dir():
        return
    folder_slug_override = {
        "DickMoby": "dick-moby",
        "SuzyGlam": "suzy-glam",
        "TheOtherGlasses": "the-other-glasses",
    }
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
        slug = folder_slug_override.get(brand_dir.name, slugify(brand_dir.name))
        ext = imgs[0].suffix.lower()
        shutil.copy2(imgs[0], assets_logos / f"{slug}{ext}")


def main() -> None:
    root = Path(__file__).resolve().parent
    csv_path = root / "CSV" / "Merge" / "Showroom_Komplett - Showroom_Komplett.csv.csv"
    catalog_path = root / "dist" / "showroom" / "catalog.json"
    assets_logos = root / "dist" / "showroom" / "assets" / "brand-logos"

    if not csv_path.is_file():
        raise SystemExit(f"CSV not found: {csv_path}")

    # --- 1. Read CSV ---
    with open(csv_path, encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    print(f"Read {len(rows)} rows from CSV")

    # --- 2a. Load scraped product data ---
    print("Loading scraped Produktinformationen CSVs...")
    scraped_data = load_scraped_data(root)

    # --- 2b. Load old catalog for image reuse (fallback) ---
    old_catalog = load_old_catalog(catalog_path)
    old_index = build_old_index(old_catalog)
    print(f"Old catalog has {len(old_index)} items (fallback image lookup)")

    # --- 3. Group CSV rows by (brandSlug, model_lower) ---
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    canonical_model: dict[tuple[str, str], str] = {}
    canonical_brand: dict[tuple[str, str], tuple[str, str]] = {}
    skipped_brands: set[str] = set()

    for row in rows:
        linie = row.get("Linie", "").strip()
        model = row.get("Modell", "").strip()
        if not linie or not model:
            continue

        brand_info = resolve_brand(linie)
        if brand_info is None:
            skipped_brands.add(linie)
            continue

        brand_slug, display_name = brand_info
        key = (brand_slug, model.lower())
        grouped[key].append(row)
        if key not in canonical_model:
            canonical_model[key] = model
            canonical_brand[key] = (brand_slug, display_name)

    if skipped_brands:
        print(f"WARNING: Skipped unknown brands: {', '.join(sorted(skipped_brands))}")

    # --- 4. Build new items ---
    new_items: list[dict] = []
    images_from_scrape = 0
    images_from_old = 0
    descs_from_scrape = 0

    for key in sorted(grouped.keys()):
        brand_slug, model_lower = key
        model = canonical_model[key]
        _, display_name = canonical_brand[key]
        variants = grouped[key]

        item_slug = slugify(f"{brand_slug}-{model}")

        colors = unique_ordered([v.get("Farbe", "").strip() for v in variants])
        sizes = unique_ordered([v.get("Groesse", "").strip() for v in variants])
        materials = unique_ordered([v.get("Material", "").strip() for v in variants])
        groups = unique_ordered([v.get("Gruppe", "").strip() for v in variants])
        raw_types = unique_ordered([v.get("Typ", "").strip() for v in variants])
        has_sonne = any("Sonne" in t for t in raw_types)
        has_korrektur = any("Korrektur" in t for t in raw_types)
        if has_sonne and has_korrektur:
            types = ["Sonne und Korrektur"]
        elif has_sonne:
            types = ["Sonne"]
        elif has_korrektur:
            types = ["Korrektur"]
        else:
            types = raw_types
        prices = [v.get("VK-Preis", "").strip() for v in variants if v.get("VK-Preis", "").strip()]

        paragraphs: list[str] = []

        scraped_model = None
        brand_scraped = scraped_data.get(brand_slug, {})
        if brand_scraped:
            scraped_model = brand_scraped.get(model_lower)
            if not scraped_model:
                model_norm = _normalise_for_match(model)
                for skey, sval in brand_scraped.items():
                    if model_norm in skey or skey in model_norm:
                        scraped_model = sval
                        break

        if scraped_model and scraped_model.get("description"):
            paragraphs.append(scraped_model["description"])
            descs_from_scrape += 1

        if scraped_model and scraped_model.get("form"):
            paragraphs.append("Form: " + scraped_model["form"])
        if scraped_model and scraped_model.get("material"):
            paragraphs.append("Material: " + scraped_model["material"])
        elif materials:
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
        if types:
            paragraphs.append("Typ: " + ", ".join(types))

        thumb = ""
        images: list[str] = []
        image_labels: list[str] | None = None
        title = model

        if scraped_model and scraped_model.get("images"):
            images = list(scraped_model["images"])
            thumb = scraped_model.get("thumb", "") or (images[0] if images else "")
            images_from_scrape += 1
        else:
            old_item = old_index.get(item_slug)
            if old_item:
                thumb = old_item.get("thumb", "")
                images = list(old_item.get("images", []))
                images_from_old += 1
                old_paras = old_item.get("paragraphs", [])
                for op in old_paras:
                    is_structured = any(
                        op.startswith(prefix)
                        for prefix in (
                            "Material:", "Grösse:", "Farben:", "Preis:",
                            "Kategorie:", "Farben (Details):", "Typ:", "Form:",
                        )
                    )
                    if not is_structured and op not in paragraphs:
                        paragraphs.append(op)
                if brand_slug == "dick-moby":
                    ot = old_item.get("title", "").strip()
                    if ot and not re.match(r"^[OS]-", ot, re.I):
                        title = _strip_typ_disambiguation_suffix(ot)
                    il = old_item.get("imageLabels")
                    if isinstance(il, list) and il:
                        image_labels = il

        # Merge images from SUN variant (old catalog slug with -sun suffix)
        sun_slug = item_slug + "-sun"
        old_sun = old_index.get(sun_slug)
        if old_sun:
            sun_imgs = old_sun.get("images", [])
            existing = set(images)
            for img in sun_imgs:
                if img and img not in existing:
                    images.append(img)
                    existing.add(img)
            if not thumb and sun_imgs:
                thumb = sun_imgs[0]
        # Also merge scraped SUN data
        if brand_scraped:
            sun_key = model_lower + " sun"
            sun_scraped = brand_scraped.get(sun_key)
            if sun_scraped and sun_scraped.get("images"):
                existing = set(images)
                for img in sun_scraped["images"]:
                    if img and img not in existing:
                        images.append(img)
                        existing.add(img)
                if not thumb and sun_scraped.get("thumb"):
                    thumb = sun_scraped["thumb"]

        # Scan image folders directly for both base and -sun variants
        hersteller_bilder = root / "Hersteller"
        for brand_folder_name in ("Ahlem", "Brett", "DickMoby", "Ducloux", "Edwardson", "Goetti", "Kaleos", "KlenzeBaum", "Lesca"):
            bilder_base = hersteller_bilder / brand_folder_name / "bilder"
            if not bilder_base.is_dir() or brand_slug != SCRAPED_BRAND_MAP.get(brand_folder_name.upper(), slugify(brand_folder_name)):
                continue
            for suffix in ("", "-sun"):
                folder = bilder_base / (item_slug + suffix)
                if not folder.is_dir():
                    continue
                existing = set(images)
                for img_file in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
                    if img_file.is_file() and img_file.suffix.lower() in IMAGE_EXT:
                        rel = f"Hersteller/{brand_folder_name}/bilder/{folder.name}/{img_file.name}"
                        if rel not in existing:
                            images.append(rel)
                            existing.add(rel)
                if not thumb and images:
                    thumb = images[0]

        entry: dict = {
            "slug": item_slug,
            "brandSlug": brand_slug,
            "brand": display_name,
            "title": title,
            "thumb": thumb,
            "images": images,
            "paragraphs": paragraphs,
        }
        if brand_slug == "dick-moby":
            entry["skuPrefix"] = model
        if image_labels is not None:
            entry["imageLabels"] = image_labels
        new_items.append(entry)

    print(f"Built {len(new_items)} models from CSV")
    print(f"Images from scrape: {images_from_scrape}")
    print(f"Images from old catalog (fallback): {images_from_old}")
    print(f"Descriptions from scrape: {descs_from_scrape}")

    # --- 5. Build brands list ---
    ensure_brand_logo_files(root, assets_logos)
    logo_paths = discover_brand_logos(assets_logos)

    brand_counts: dict[str, int] = defaultdict(int)
    for item in new_items:
        brand_counts[item["brandSlug"]] += 1

    brands_list: list[dict] = []
    for slug, default_name in BRAND_ORDER:
        count = brand_counts.get(slug, 0)
        logo = logo_paths.get(slug, f"assets/brand-logos/{slug}.png")
        brands_list.append({
            "name": default_name,
            "slug": slug,
            "thumb": logo,
            "logo": logo,
            "modelCount": count,
        })

    # --- 6. Write catalog ---
    catalog = {
        "generated": True,
        "brands": brands_list,
        "items": new_items,
        "warnings": [],
    }

    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nWrote {catalog_path}")
    print(f"Total: {len(new_items)} models across {sum(1 for c in brand_counts.values() if c > 0)} brands")
    print("\nBrand summary:")
    for slug, name in BRAND_ORDER:
        c = brand_counts.get(slug, 0)
        if c > 0:
            print(f"  {name}: {c} models")

    # --- 7. Copy images to dist/showroom so relative paths work ---
    print("\n--- Copying images to dist/showroom ---")
    hersteller_src = root / "Hersteller"
    hersteller_dst = catalog_path.parent / "Hersteller"
    copied = 0
    if hersteller_src.is_dir():
        for brand_dir in sorted(hersteller_src.iterdir()):
            if not brand_dir.is_dir():
                continue
            bilder_src = brand_dir / "bilder"
            if not bilder_src.is_dir():
                continue
            bilder_dst = hersteller_dst / brand_dir.name / "bilder"
            for src_file in bilder_src.rglob("*"):
                if not src_file.is_file():
                    continue
                rel = src_file.relative_to(bilder_src)
                dst_file = bilder_dst / rel
                if dst_file.exists() and dst_file.stat().st_size == src_file.stat().st_size:
                    continue
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)
                copied += 1
    print(f"  {copied} new image files copied to dist/showroom/Hersteller/")

    # Verify
    total_refs = sum(len(it.get("images", [])) for it in new_items)
    found = sum(1 for it in new_items for img in it.get("images", []) if img and (catalog_path.parent / img).exists())
    print(f"  Image refs: {found}/{total_refs} accessible locally")


if __name__ == "__main__":
    main()
