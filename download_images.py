#!/usr/bin/env python3
"""
Download all external product images from catalog.json to local storage,
then update catalog.json to reference the local paths instead.

Usage:
    python download_images.py [--dry-run]

Workflow:
    1. Reads dist/showroom/catalog.json
    2. For every item whose thumb/images contain https:// URLs:
       - Downloads images to Hersteller/{BrandFolder}/bilder/{item-slug}/
       - Copies them to dist/showroom/assets/{brand-slug}/{item-slug}/
    3. Rewrites catalog.json with local relative paths.

Filenames are derived from the original URL (e.g. "Achille-opt-013-profil.webp")
so they retain color and variant information.

Already-downloaded images are skipped (idempotent).
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse, unquote, quote

ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "dist" / "showroom" / "catalog.json"
DIST_ASSETS = ROOT / "dist" / "showroom" / "assets"

BRAND_FOLDER_MAP: dict[str, str] = {
    "edwardson": "Edwardson",
    "kaleos": "Kaleos",
    "lesca": "Lesca",
    "the-other-glasses": "TheOtherGlasses",
    "reiz": "Reiz",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
}

MAX_RETRIES = 3
TIMEOUT = 30


def filename_from_url(url: str) -> str:
    """Derive a clean, descriptive filename from an image URL.

    Examples:
        .../Achille-opt-013-profil.png.webp?itok=x  -> Achille-opt-013-profil.webp
        .../CLUB-LTD22.jpg                           -> CLUB-LTD22.jpg
        .../ABBEY005-1.jpg                           -> ABBEY005-1.jpg
        .../OG-05-B-Front-Frame-1-scaled.jpg.webp    -> OG-05-B-Front-Frame-1.webp
        .../Tuff_17.jpg                              -> Tuff_17.jpg
    """
    path = unquote(urlparse(url).path)
    raw_name = Path(path).name

    ext = _clean_ext(raw_name)
    all_suffixes = "".join(Path(raw_name).suffixes)
    stem = raw_name[:-len(all_suffixes)] if all_suffixes else raw_name

    stem = re.sub(r"-scaled$", "", stem)

    stem = re.sub(r"[^\w\-.]", "_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_")

    if not stem:
        stem = "image"

    return f"{stem}{ext}"


def _clean_ext(filename: str) -> str:
    """Extract the effective extension, handling double extensions like .png.webp."""
    suffixes = Path(filename).suffixes
    if not suffixes:
        return ".jpg"
    combined = "".join(suffixes).lower()
    for double in (".png.webp", ".jpg.webp", ".jpeg.webp"):
        if combined.endswith(double):
            return ".webp"
    last = suffixes[-1].lower()
    if last in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        return last
    return ".jpg"


def sanitize_url(url: str) -> str:
    """Re-encode URL path to handle spaces and special chars without double-encoding."""
    parsed = urlparse(url)
    decoded_path = unquote(parsed.path)
    safe_path = quote(decoded_path, safe="/:@!$&'()*+,;=-._~")
    return parsed._replace(path=safe_path, query=parsed.query).geturl()


def download_file(url: str, dest: Path) -> bool:
    """Download a single file with retries. Returns True on success."""
    if dest.exists() and dest.stat().st_size > 0:
        return True

    dest.parent.mkdir(parents=True, exist_ok=True)
    clean_url = sanitize_url(url)

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(clean_url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                data = resp.read()
                if len(data) < 100:
                    return False
                dest.write_bytes(data)
                return True
        except Exception as exc:
            if attempt < MAX_RETRIES:
                time.sleep(1.5 * attempt)
            else:
                print(f"    FAILED after {MAX_RETRIES} attempts: {url}  ({exc})")
                return False
    return False


def deduplicate_filename(filename: str, used: set[str]) -> str:
    """If filename already used in this model folder, append a counter."""
    if filename not in used:
        used.add(filename)
        return filename
    stem = Path(filename).stem
    ext = Path(filename).suffix
    counter = 2
    while True:
        candidate = f"{stem}_{counter}{ext}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        counter += 1


def process_catalog(dry_run: bool = False) -> None:
    if not CATALOG_PATH.is_file():
        raise SystemExit(f"catalog.json not found: {CATALOG_PATH}")

    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    items = catalog.get("items", [])
    total_urls = sum(
        len([u for u in it.get("images", []) if u.startswith("https://")])
        for it in items
    )
    print(f"Found {total_urls} external image URLs across {len(items)} items\n")

    downloaded = 0
    skipped = 0
    failed = 0
    changed_items = 0

    for item in items:
        brand_slug = item.get("brandSlug", "")
        item_slug = item.get("slug", "")
        images = item.get("images", [])

        external = [u for u in images if u.startswith("https://")]
        if not external:
            continue

        brand_folder = BRAND_FOLDER_MAP.get(brand_slug)
        if not brand_folder:
            print(f"  WARNING: unknown brand slug '{brand_slug}', skipping {item_slug}")
            continue

        archive_dir = ROOT / "Hersteller" / brand_folder / "bilder" / item_slug
        dist_dir = DIST_ASSETS / brand_slug / item_slug

        new_images: list[str] = []
        item_ok = True
        used_filenames: set[str] = set()

        for url in images:
            if not url.startswith("https://"):
                new_images.append(url)
                continue

            raw_filename = filename_from_url(url)
            filename = deduplicate_filename(raw_filename, used_filenames)
            rel_path = f"assets/{brand_slug}/{item_slug}/{filename}"

            archive_path = archive_dir / filename
            dist_path = dist_dir / filename

            if dry_run:
                print(f"  [DRY-RUN] {url} -> {rel_path}")
                new_images.append(rel_path)
                continue

            already_exists = dist_path.exists() and dist_path.stat().st_size > 0

            if already_exists:
                skipped += 1
            else:
                ok = download_file(url, archive_path)
                if ok:
                    dist_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(archive_path, dist_path)
                    downloaded += 1
                else:
                    failed += 1
                    item_ok = False
                    new_images.append(url)
                    continue

            if not already_exists and not (archive_path.exists() and archive_path.stat().st_size > 0):
                archive_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dist_path, archive_path)

            new_images.append(rel_path)

        if new_images != images:
            item["images"] = new_images
            local_thumbs = [p for p in new_images if not p.startswith("https://")]
            if local_thumbs:
                item["thumb"] = local_thumbs[0]
            changed_items += 1

        brand_label = item.get("brand", brand_slug)
        ext_count = len(external)
        local_count = len([p for p in new_images if not p.startswith("https://")])
        status = "OK" if item_ok else "PARTIAL"
        print(f"  [{status}] {brand_label} / {item.get('title', item_slug)}: "
              f"{local_count}/{ext_count} images")

    if not dry_run:
        CATALOG_PATH.write_text(
            json.dumps(catalog, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    print(f"\n{'=' * 50}")
    print(f"Downloaded: {downloaded}")
    print(f"Skipped (already local): {skipped}")
    print(f"Failed: {failed}")
    print(f"Items updated in catalog.json: {changed_items}")
    if dry_run:
        print("(DRY-RUN mode -- no files were actually written)")


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    process_catalog(dry_run=dry)
