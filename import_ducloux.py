#!/usr/bin/env python3
"""
Import Ducloux product images and descriptions into the showroom catalog.

1. Fetches product data from Ducloux WooCommerce API
2. Matches catalog items to API products by model title + type (SUN/Korrektur)
3. Downloads images into dist/showroom/assets/ducloux/{slug}/
4. Adds imageLabels based on matching product names
5. Removes catalog entries with no matching images
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
import unicodedata
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "dist" / "showroom" / "catalog.json"
ASSETS_DIR = ROOT / "dist" / "showroom" / "assets" / "ducloux"
API_URL = "https://ducloux-lunettes.com/wp-json/wc/store/v1/products?per_page=100&page={}"
BRAND_SLUG = "ducloux"


class _Strip(HTMLParser):
    def __init__(self):
        super().__init__()
        self._parts: list[str] = []

    def handle_data(self, d):
        self._parts.append(d)

    def get_text(self):
        return " ".join(self._parts)


def strip_html(html: str) -> str:
    if not html:
        return ""
    s = _Strip()
    s.feed(html)
    return re.sub(r"\s+", " ", s.get_text()).strip()


def _norm(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    name = name.replace("-", " ")
    return re.sub(r"\s+", " ", name).lower().strip()


def _strip_model_suffix(model: str) -> str:
    return re.sub(r"\s+(sun|solaire)\s*$", "", _norm(model)).strip()


def _is_sun_name(name: str) -> bool:
    low = _norm(name)
    return "solaire" in low or low.endswith(" sun")


def fetch_all_products() -> list[dict]:
    print("Fetching Ducloux products from WooCommerce API ...")
    all_prods: list[dict] = []
    page = 1
    while True:
        url = API_URL.format(page)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "de-CH,de;q=0.9"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            prods = json.loads(resp.read().decode("utf-8"))
        if not prods:
            break
        all_prods.extend(prods)
        print(f"  Page {page}: {len(prods)} products")
        page += 1
        time.sleep(0.2)
    print(f"  Total: {len(all_prods)} products\n")
    return all_prods


def _catalog_wants_sun(item: dict) -> bool:
    title = item.get("title", "")
    for p in item.get("paragraphs", []):
        if p.startswith("Typ:") and "Sonne" in p:
            return True
    return _norm(title).endswith(" sun")


def _collect_matching_products(item: dict, products: list[dict]) -> list[dict]:
    title = item.get("title", "")
    model_base = _strip_model_suffix(title)
    wants_sun = _catalog_wants_sun(item)

    matches: list[tuple[int, dict]] = []
    for p in products:
        pname = p.get("name", "")
        pname_norm = _norm(pname)
        if not pname_norm:
            continue
        if not (pname_norm.startswith(model_base) or model_base in pname_norm):
            continue
        score = 0
        if pname_norm.startswith(model_base):
            score += 40
        else:
            score += 10
        if _is_sun_name(pname) == wants_sun:
            score += 30
        if "clip" in pname_norm:
            score -= 100
        matches.append((score, p))

    if not matches:
        return []

    matches.sort(key=lambda x: x[0], reverse=True)
    best_score = matches[0][0]
    floor = best_score - 20
    selected = [p for s, p in matches if s >= floor and s > -50]

    dedup: dict[int, dict] = {}
    for p in selected:
        pid = p.get("id")
        if isinstance(pid, int):
            dedup[pid] = p
    return sorted(dedup.values(), key=lambda x: _norm(x.get("name", "")))


def url_filename(url: str) -> str:
    return re.sub(r'[<>:"|?*]', "_", url.split("/")[-1].split("?")[0])


def download(url: str, dest: Path) -> bool:
    if dest.exists():
        return True
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(resp.read())
        return True
    except Exception as e:
        print(f"  WARN download failed: {e}")
        return False


def main() -> None:
    products = fetch_all_products()

    print("Loading catalog.json ...")
    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    items = catalog.get("items", [])
    ducloux_items = [it for it in items if it.get("brandSlug") == BRAND_SLUG]
    print(f"  {len(ducloux_items)} Ducloux items in catalog\n")

    updated = 0
    removed = 0
    img_count = 0
    to_remove: list[str] = []

    for item in ducloux_items:
        slug = item["slug"]
        matches = _collect_matching_products(item, products)
        if not matches:
            print(f"  SKIP (no match): {item.get('title', '')}")
            continue

        desc = strip_html(max((p.get("description", "") or "" for p in matches), key=len))
        if not desc:
            desc = strip_html(max((p.get("short_description", "") or "" for p in matches), key=len))
        correct_typ = "Sonne" if _catalog_wants_sun(item) else "Korrektur"

        asset_dir = ASSETS_DIR / slug
        if asset_dir.exists():
            shutil.rmtree(asset_dir)
        asset_dir.mkdir(parents=True, exist_ok=True)

        local_paths: list[str] = []
        image_labels: list[str] = []
        seen_urls: set[str] = set()

        for p in matches:
            label = p.get("name", "").strip()
            for img in p.get("images", []):
                src = img.get("src")
                if not src or src in seen_urls:
                    continue
                seen_urls.add(src)
                fname = url_filename(src)
                unique = f"{p.get('id', 0)}_{fname}"
                dest = asset_dir / unique
                if download(src, dest):
                    rel = f"assets/ducloux/{slug}/{unique}"
                    local_paths.append(rel)
                    image_labels.append(label)
                    img_count += 1

        if not local_paths:
            print(f"  REMOVE (no images): {item.get('title', '')}")
            to_remove.append(slug)
            removed += 1
            continue

        farben_web = "; ".join(p.get("name", "").strip() for p in matches if p.get("name"))

        item["thumb"] = local_paths[0]
        item["images"] = local_paths
        item["imageLabels"] = image_labels

        old_paras = item.get("paragraphs", [])
        structured: list[str] = []
        has_farben = False
        for p in old_paras:
            if p.startswith("Typ:"):
                continue
            if p.startswith("Farben:"):
                has_farben = True
                structured.append("Farben: " + farben_web)
                continue
            if any(p.startswith(pf) for pf in ("Material:", "Grösse:", "Preis:", "Kategorie:")):
                structured.append(p)
        if not has_farben and farben_web:
            structured.append("Farben: " + farben_web)

        new_paras = []
        if desc:
            new_paras.append(desc)
        new_paras.extend(structured)
        new_paras.append(f"Typ: {correct_typ}")
        item["paragraphs"] = new_paras

        updated += 1
        print(f"  OK: {item.get('title', '')} -> {len(local_paths)} imgs")

    if to_remove:
        catalog["items"] = [it for it in catalog["items"] if it.get("slug") not in to_remove]

    CATALOG_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\nDone!")
    print(f"  Updated:  {updated}/{len(ducloux_items)} Ducloux items")
    print(f"  Removed:  {removed} (no matching images)")
    print(f"  Images:   {img_count}")
    print(f"  Catalog:  {CATALOG_PATH}")


if __name__ == "__main__":
    main()
