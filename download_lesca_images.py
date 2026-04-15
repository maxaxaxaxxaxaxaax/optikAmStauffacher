#!/usr/bin/env python3
"""
Download Lesca product images from external URLs and update catalog.json.

Reads:  Hersteller/Lesca/lesca_showroom - lesca_showroom.csv.csv
Updates: dist/showroom/catalog.json
Saves:  dist/showroom/assets/lesca/<model-slug>/<filename>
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


PLACEHOLDER_KEYWORDS = {"placeholder", "charniere", "pica-black", "pica-cognac", "pica-grey"}


def slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


def filename_from_url(url: str) -> str:
    path = urlparse(url).path
    return unquote(path).split("/")[-1]


def is_placeholder(url: str) -> bool:
    lower = url.lower()
    return any(kw in lower for kw in PLACEHOLDER_KEYWORDS)


def download_image(url: str, dest: Path, retries: int = 2) -> bool:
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


def normalize_model_name(name: str) -> str:
    """Normalize model names for matching between CSV and catalog."""
    n = name.strip().lower()
    n = n.replace(".", "-").replace(" ", "-")
    n = re.sub(r"-+", "-", n)
    return n.strip("-")


def main() -> None:
    root = Path(__file__).resolve().parent
    ext_csv = root / "Hersteller" / "Lesca" / "lesca_showroom - lesca_showroom.csv.csv"
    catalog_path = root / "dist" / "showroom" / "catalog.json"
    assets_base = root / "dist" / "showroom" / "assets" / "lesca"

    if not ext_csv.is_file():
        raise SystemExit(f"CSV not found: {ext_csv}")
    if not catalog_path.is_file():
        raise SystemExit(f"catalog.json not found: {catalog_path}")

    # ── 1. Parse CSV: model_name (normalized) -> list of unique image URLs ──
    url_map: dict[str, list[str]] = defaultdict(list)
    seen_urls: dict[str, set[str]] = defaultdict(set)

    with open(ext_csv, encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        for row in reader:
            if len(row) < 5:
                continue
            model = row[1].strip()
            main_url = row[3].strip()
            gallery_raw = row[4].strip() if len(row) > 4 else ""

            if not model or not main_url or not main_url.startswith("http"):
                continue

            key = normalize_model_name(model)

            all_urls = []
            if main_url.startswith("http"):
                all_urls.append(main_url)
            for u in gallery_raw.split("|"):
                u = u.strip()
                if u.startswith("http"):
                    all_urls.append(u)

            for url in all_urls:
                if url not in seen_urls[key] and not is_placeholder(url):
                    seen_urls[key].add(url)
                    url_map[key].append(url)

    print(f"External CSV: {sum(len(v) for v in url_map.values())} unique URLs for {len(url_map)} models")
    for m, urls in sorted(url_map.items()):
        print(f"  {m}: {len(urls)} image(s)")

    # ── 2. Load catalog and find Lesca models ──
    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    lesca_items = [
        item for item in catalog.get("items", [])
        if item.get("brandSlug") == "lesca"
    ]
    print(f"\nCatalog: {len(lesca_items)} Lesca models")

    # ── 3. Match and download ──
    downloaded_count = 0
    skipped_count = 0
    failed_models: list[str] = []

    for item in lesca_items:
        title = item["title"]
        slug = item["slug"]
        title_norm = normalize_model_name(title)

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

        urls = url_map.get(title_norm)

        # Try alternate normalizations
        if not urls:
            for csv_key in url_map:
                if csv_key.replace("-", "") == title_norm.replace("-", ""):
                    urls = url_map[csv_key]
                    break

        if not urls:
            print(f"\n[NO MATCH] {title} (norm: {title_norm}) -- no URLs found in CSV")
            failed_models.append(title)
            continue

        print(f"\n[DOWNLOAD] {title} -- {len(urls)} image(s)")

        model_folder_slug = f"lesca-{slugify(title)}"
        model_dir = assets_base / model_folder_slug
        local_paths: list[str] = []

        for url in urls:
            fname = filename_from_url(url)
            dest = model_dir / fname
            rel_path = f"assets/lesca/{model_folder_slug}/{fname}"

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
