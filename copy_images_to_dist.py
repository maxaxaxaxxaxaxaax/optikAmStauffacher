#!/usr/bin/env python3
"""
Copies all scraped product images from Hersteller/*/bilder/ into
dist/showroom/Hersteller/*/bilder/ so the showroom can display them
via relative paths.

Also copies brand logos from dist/showroom/assets/brand-logos/ (already there).

Run after scraping and after import_showroom_komplett.py.
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_SHOWROOM = ROOT / "dist" / "showroom"
CATALOG_PATH = DIST_SHOWROOM / "catalog.json"
HERSTELLER_SRC = ROOT / "Hersteller"
HERSTELLER_DST = DIST_SHOWROOM / "Hersteller"


def copy_hersteller_images():
    """Copy all bilder/ folders from Hersteller/ to dist/showroom/Hersteller/."""
    if not HERSTELLER_SRC.is_dir():
        print("  No Hersteller/ directory found.")
        return 0

    total_copied = 0
    total_skipped = 0

    for brand_dir in sorted(HERSTELLER_SRC.iterdir()):
        if not brand_dir.is_dir():
            continue
        bilder_src = brand_dir / "bilder"
        if not bilder_src.is_dir():
            continue

        bilder_dst = HERSTELLER_DST / brand_dir.name / "bilder"
        bilder_dst.mkdir(parents=True, exist_ok=True)

        brand_copied = 0
        brand_skipped = 0

        for src_file in bilder_src.rglob("*"):
            if not src_file.is_file():
                continue
            rel = src_file.relative_to(bilder_src)
            dst_file = bilder_dst / rel

            if dst_file.exists() and dst_file.stat().st_size == src_file.stat().st_size:
                brand_skipped += 1
                continue

            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            brand_copied += 1

        total_copied += brand_copied
        total_skipped += brand_skipped
        if brand_copied > 0:
            print(f"  {brand_dir.name}: {brand_copied} copied, {brand_skipped} skipped")

    return total_copied


def verify_catalog_images():
    """Check how many catalog images are now accessible."""
    if not CATALOG_PATH.is_file():
        print("  No catalog.json found.")
        return

    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    items = catalog.get("items", [])
    total_imgs = 0
    found_imgs = 0
    missing_imgs = 0
    missing_examples: list[str] = []

    for item in items:
        for img_path in item.get("images", []):
            if not img_path:
                continue
            total_imgs += 1
            full_path = DIST_SHOWROOM / img_path
            if full_path.exists():
                found_imgs += 1
            else:
                missing_imgs += 1
                if len(missing_examples) < 5:
                    missing_examples.append(f"  {item['brand']}/{item['title']}: {img_path[:80]}")

        thumb = item.get("thumb", "")
        if thumb and not thumb.startswith("http"):
            full_path = DIST_SHOWROOM / thumb
            if not full_path.exists():
                pass

    print(f"\n=== Image verification ===")
    print(f"  Total image references: {total_imgs}")
    print(f"  Found locally:          {found_imgs}")
    print(f"  Missing:                {missing_imgs}")
    if missing_examples:
        print(f"  Missing examples:")
        for ex in missing_examples:
            print(f"    {ex}")


def main():
    print("=== Copying Hersteller images to dist/showroom ===")
    copied = copy_hersteller_images()
    print(f"\n  Total files copied: {copied}")

    verify_catalog_images()
    print("\n  Done!")


if __name__ == "__main__":
    main()
