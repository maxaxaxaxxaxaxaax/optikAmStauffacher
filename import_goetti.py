#!/usr/bin/env python3
"""
Import Götti product images and descriptions into the showroom catalog.

Reads scraped data from:
  - Hersteller/Goetti/Produktinformationen_Goetti.csv  (descriptions, form, material)
  - Hersteller/Goetti/bilder/{model-folder}/            (product images)

Copies images into dist/showroom/assets/goetti/{slug}/ and updates
catalog.json with thumb, images, imageLabels, and enriched paragraphs.
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "dist" / "showroom" / "catalog.json"
ASSETS_DIR = ROOT / "dist" / "showroom" / "assets" / "goetti"
BILDER_DIR = ROOT / "Hersteller" / "Goetti" / "bilder"
CSV_PATH = ROOT / "Hersteller" / "Goetti" / "Produktinformationen_Goetti.csv"
BRAND_SLUG = "goetti"

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


def load_csv_data() -> dict[str, dict]:
    """Load Produktinformationen CSV grouped by model name.

    Returns a dict keyed by the catalog slug (goetti-{model}) with merged
    data: description, form, material, main image path, gallery paths, and
    per-variant color labels.
    """
    if not CSV_PATH.is_file():
        print(f"  WARNING: CSV not found: {CSV_PATH}")
        return {}

    with open(CSV_PATH, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    models: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        model = row.get("Modellname", "").strip()
        if model:
            models[model].append(row)

    result: dict[str, dict] = {}
    for model, variants in models.items():
        slug = f"goetti-{slugify(model)}"
        first = variants[0]

        description = first.get("Kurzbeschreibung (ca. 80 - 100 Woerter)", "").strip()
        form = first.get("Form", "").strip()
        material = first.get("Material (Acetat, Metall, Titan, 3D etc.)", "").strip()
        surface = first.get(
            "Oberflaechenveredelungen (matt, hochglanz, geburstet, galvanisch 14, 18, oder 24K Gold etc.)", ""
        ).strip()
        origin = first.get("Herstellungsland / Art (z.B. Schweiz / Handcrafted)", "").strip()
        sustainability = first.get(
            "Nachhaltigkeitsmerkmal (z.B. non-allergenic, ISO-zertifiziert etc.)", ""
        ).strip()
        clip = first.get("Clip erhaeltlich (Ja / Nein)", "").strip()
        lens_size = first.get("Scheibengroesse (in mm)", "").strip()
        bridge = first.get("Breite Nasensteg (in mm)", "").strip()

        main_img = first.get("Hauptbild (URL oder Bildname)", "").strip()
        gallery_raw = first.get("Galerie / weitere Bilder (URLs oder Bildnamen)", "").strip()
        gallery_imgs = [g.strip() for g in gallery_raw.split("|") if g.strip()] if gallery_raw else []

        colors = [v.get("Farbnummer / Farbbezeichnung", "").strip() for v in variants]

        result[slug] = {
            "description": description,
            "form": form,
            "material": material,
            "surface": surface,
            "origin": origin,
            "sustainability": sustainability,
            "clip": clip,
            "lens_size": lens_size,
            "bridge": bridge,
            "main_img": main_img,
            "gallery_imgs": gallery_imgs,
            "colors": colors,
        }

    print(f"  CSV: {len(result)} models loaded from {CSV_PATH.name}")
    return result


def collect_images(slug: str) -> list[Path]:
    """Collect all large images from the bilder folder for a given slug.

    Prefers *_large.* images; falls back to all images if no large ones exist.
    """
    folder = BILDER_DIR / slug
    if not folder.is_dir():
        return []

    all_imgs = sorted(
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXT
    )
    large = [p for p in all_imgs if "_large" in p.stem.lower()]
    return large if large else all_imgs


def collect_sun_images(slug: str) -> list[Path]:
    """Collect all images from the -sun bilder folder for a given slug."""
    folder = BILDER_DIR / (slug + "-sun")
    if not folder.is_dir():
        return []

    all_imgs = sorted(
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXT
    )
    large = [p for p in all_imgs if "_large" in p.stem.lower()]
    return large if large else all_imgs


def copy_images(slug: str, images: list[Path]) -> list[str]:
    """Copy images to dist/showroom/assets/goetti/{slug}/ and return relative paths."""
    if not images:
        return []

    dest_dir = ASSETS_DIR / slug
    dest_dir.mkdir(parents=True, exist_ok=True)

    rel_paths: list[str] = []
    for img in images:
        dest = dest_dir / img.name
        if not dest.exists():
            shutil.copy2(img, dest)
        rel_paths.append(f"assets/goetti/{slug}/{img.name}")
    return rel_paths


def build_image_labels(image_paths: list[Path]) -> list[str]:
    """Extract human-readable color labels from image filenames.

    E.g. 'ALEA_BLKM_large.jpg' -> 'BLKM'
    """
    labels: list[str] = []
    for p in image_paths:
        stem = p.stem
        stem = re.sub(r"_large$", "", stem, flags=re.I)
        stem = re.sub(r"_medium$", "", stem, flags=re.I)
        stem = re.sub(r"^0_", "", stem)
        parts = stem.split("_")
        if len(parts) >= 2:
            labels.append("_".join(parts[1:]))
        else:
            labels.append(stem)
    return labels


def main() -> None:
    print("=" * 50)
    print("  Götti Image Import")
    print("=" * 50)

    csv_data = load_csv_data()

    print("\nLoading catalog.json ...")
    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    items = catalog.get("items", [])
    goetti_items = [it for it in items if it.get("brandSlug") == BRAND_SLUG]
    print(f"  {len(goetti_items)} Götti items in catalog\n")

    updated = 0
    skipped = 0
    img_count = 0

    for item in goetti_items:
        slug = item["slug"]
        title = item.get("title", "")

        images = collect_images(slug)
        if not images:
            print(f"  SKIP (no images): {title}")
            skipped += 1
            continue

        rel_paths = copy_images(slug, images)
        if not rel_paths:
            print(f"  SKIP (copy failed): {title}")
            skipped += 1
            continue

        image_labels = build_image_labels(images)

        sun_images = collect_sun_images(slug)
        sun_rel_paths = copy_images(slug + "-sun", sun_images) if sun_images else []
        sun_labels = build_image_labels(sun_images) if sun_images else []

        item["thumb"] = rel_paths[0]
        item["images"] = rel_paths + sun_rel_paths
        if image_labels or sun_labels:
            item["imageLabels"] = image_labels + sun_labels
        img_count += len(rel_paths) + len(sun_rel_paths)

        csv_info = csv_data.get(slug)
        if csv_info:
            old_paras = item.get("paragraphs", [])
            structured: list[str] = []
            for p in old_paras:
                if any(p.startswith(pf) for pf in (
                    "Material:", "Grösse:", "Farben:", "Preis:",
                    "Kategorie:", "Typ:",
                )):
                    structured.append(p)

            new_paras: list[str] = []
            if csv_info["description"]:
                new_paras.append(csv_info["description"])
            new_paras.extend(structured)

            extras: list[str] = []
            if csv_info["form"]:
                extras.append(f"Form: {csv_info['form']}")
            if csv_info["surface"]:
                extras.append(f"Oberfläche: {csv_info['surface']}")
            if csv_info["origin"]:
                extras.append(f"Herkunft: {csv_info['origin']}")
            if csv_info["sustainability"]:
                extras.append(f"Nachhaltigkeit: {csv_info['sustainability']}")
            if csv_info["clip"] and csv_info["clip"].lower() == "ja":
                extras.append("Sonnenclip erhältlich")
            if csv_info["lens_size"] and csv_info["bridge"]:
                extras.append(f"Masse: {csv_info['lens_size']}/{csv_info['bridge']}")

            for ex in extras:
                if ex not in new_paras:
                    new_paras.append(ex)

            item["paragraphs"] = new_paras

        updated += 1
        print(f"  OK: {title} -> {len(rel_paths)} imgs")

    CATALOG_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nDone!")
    print(f"  Updated:  {updated}/{len(goetti_items)} Götti items")
    print(f"  Skipped:  {skipped} (no images found)")
    print(f"  Images:   {img_count}")
    print(f"  Catalog:  {CATALOG_PATH}")


if __name__ == "__main__":
    main()
