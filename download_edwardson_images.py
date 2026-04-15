#!/usr/bin/env python3
"""
Download Edwardson product images from external URLs and update catalog.json.

Reads:  Hersteller/Edwardson/modelle/showroom optic am stauffacher.xls - Tabelle1.csv
Updates: dist/showroom/catalog.json
Saves:  dist/showroom/assets/edwardson/<model-slug>/<filename>.webp
"""
from __future__ import annotations

import csv
import json
import re
import time
import unicodedata
import urllib.request
import urllib.error
import ssl
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote, urlparse


def slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


def filename_from_url(url: str) -> str:
    """Extract a clean filename from an Edwardson image URL."""
    path = urlparse(url).path
    raw = unquote(path).split("/")[-1]
    raw = re.sub(r"\.png\.webp$", ".webp", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\.png$", ".webp", raw, flags=re.IGNORECASE)
    raw = raw.replace(" ", "_")
    return raw


def download_image(url: str, dest: Path, retries: int = 2) -> bool:
    """Download a single image. Returns True on success."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }

    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, context=ctx, timeout=30) as resp:
                data = resp.read()
                if len(data) < 200:
                    print(f"    WARN: Very small file ({len(data)} bytes), skipping")
                    return False
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                return True
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            if attempt < retries:
                time.sleep(1 * (attempt + 1))
                continue
            print(f"    FAIL: {e}")
            return False
    return False


def main() -> None:
    root = Path(__file__).resolve().parent
    ext_csv = root / "Hersteller" / "Edwardson" / "modelle" / "showroom optic am stauffacher.xls - Tabelle1.csv"
    catalog_path = root / "dist" / "showroom" / "catalog.json"
    assets_base = root / "dist" / "showroom" / "assets" / "edwardson"

    if not ext_csv.is_file():
        raise SystemExit(f"External CSV not found: {ext_csv}")
    if not catalog_path.is_file():
        raise SystemExit(f"catalog.json not found: {catalog_path}")

    # ── 1. Parse external CSV: model_name (lower) -> list of image URLs ──
    url_map: dict[str, list[str]] = defaultdict(list)

    with open(ext_csv, encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        for row in reader:
            if len(row) < 4:
                continue
            model = row[1].strip()
            url = row[3].strip()
            if not model or not url or not url.startswith("http"):
                continue
            url_map[model.lower()].append(url)

    print(f"External CSV: {sum(len(v) for v in url_map.values())} URLs for {len(url_map)} models")
    for m, urls in sorted(url_map.items()):
        print(f"  {m}: {len(urls)} image(s)")

    # ── 2. Load catalog and find Edwardson models ──
    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    edwardson_items = [
        item for item in catalog.get("items", [])
        if item.get("brandSlug") == "edwardson"
    ]
    print(f"\nCatalog: {len(edwardson_items)} Edwardson models")

    # ── 3. Match and download ──
    downloaded_count = 0
    skipped_count = 0
    failed_models: list[str] = []

    for item in edwardson_items:
        title = item["title"]
        slug = item["slug"]
        title_lower = title.lower().strip()

        # Check if local images already exist on disk
        existing_images = item.get("images", [])
        has_files = False
        if existing_images:
            has_files = all(
                (root / "dist" / "showroom" / img).is_file()
                for img in existing_images
            )

        if has_files:
            print(f"\n[SKIP] {title} -- already has {len(existing_images)} images on disk")
            skipped_count += 1
            continue

        # Try matching: exact -> base name (strip "sun"/"SUN" suffix)
        urls = url_map.get(title_lower)
        if not urls:
            base = re.sub(r"\s*sun$", "", title_lower).strip()
            if base != title_lower:
                urls = url_map.get(base)

        if not urls:
            print(f"\n[NO MATCH] {title} -- no URLs found in external CSV")
            failed_models.append(title)
            continue

        print(f"\n[DOWNLOAD] {title} -- {len(urls)} image(s)")

        model_folder_slug = f"edwardson-{slugify(title)}"
        model_dir = assets_base / model_folder_slug
        local_paths: list[str] = []

        for url in urls:
            fname = filename_from_url(url)
            dest = model_dir / fname
            rel_path = f"assets/edwardson/{model_folder_slug}/{fname}"

            if dest.is_file():
                print(f"  EXISTS: {fname}")
                local_paths.append(rel_path)
                continue

            print(f"  Downloading: {fname} ...")
            if download_image(url, dest):
                print(f"  OK: {fname} ({dest.stat().st_size:,} bytes)")
                local_paths.append(rel_path)
            else:
                print(f"  FAILED: {fname}")

        if local_paths:
            item["thumb"] = local_paths[0]
            item["images"] = local_paths
            downloaded_count += 1
            print(f"  -> Updated catalog: {len(local_paths)} image(s)")
        else:
            print(f"  -> No images downloaded successfully")
            failed_models.append(title)

    # ── 4. Save updated catalog ──
    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n{'='*60}")
    print(f"DONE!")
    print(f"  Models updated with images: {downloaded_count}")
    print(f"  Models skipped (already had files): {skipped_count}")
    print(f"  Models without match/failed: {len(failed_models)}")
    if failed_models:
        print(f"  No images for: {', '.join(failed_models)}")
    print(f"\nCatalog written to: {catalog_path}")


if __name__ == "__main__":
    main()
