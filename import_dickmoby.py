#!/usr/bin/env python3
"""
Import Dick Moby product images and descriptions into the showroom catalog.

1. Fetches product data from Dick Moby Shopify API
2. Matches catalog items to API products via SKU prefix
3. Downloads images into dist/showroom/assets/dick-moby/{slug}/
4. Extracts color names from product titles into imageLabels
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

from validate_dickmoby import (
    _catalog_dm_sku_code,
    _strip_typ_disambiguation_suffix,
    build_base_title_typ_index,
)

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "dist" / "showroom" / "catalog.json"
ASSETS_DIR = ROOT / "dist" / "showroom" / "assets" / "dick-moby"
API_URL = "https://www.dick-moby.com/products.json?limit=50&page={}"

BRAND_SLUG = "dick-moby"

TYPE_SUN = "sunglasses"
TYPE_OPT = "eyeglasses"


# ---------------------------------------------------------------------------
# HTML stripping
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Shopify API
# ---------------------------------------------------------------------------
def fetch_all_products() -> list[dict]:
    print("Fetching Dick Moby products from Shopify API ...")
    all_prods: list[dict] = []
    page = 1
    while True:
        url = API_URL.format(page)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "de-CH,de;q=0.9"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        prods = data.get("products", [])
        if not prods:
            break
        all_prods.extend(prods)
        print(f"  Page {page}: {len(prods)} products")
        page += 1
        time.sleep(0.3)
    print(f"  Total: {len(all_prods)} products\n")
    return all_prods


def _product_category(product: dict) -> str:
    pt = (product.get("product_type") or "").lower().strip()
    if pt in ("sunglasses", "sun"):
        return TYPE_SUN
    if pt in ("eyeglasses", "optical"):
        return TYPE_OPT
    tags = ",".join(product.get("tags", [])).lower()
    if "sunglasses" in tags:
        return TYPE_SUN
    return TYPE_OPT


def _sku_prefix(sku: str) -> str:
    """Strip trailing digits from SKU to get model prefix.
    E.g. 'O-VCR165' -> 'O-VCR', 'S-ESU100' -> 'S-ESU'
    """
    return re.sub(r"\d+$", "", sku).strip()


def _strip_model_suffix(model: str) -> str:
    """Remove trailing suffixes like Mittelteil, Polarised, SUN from catalog title."""
    return re.sub(r"\s+(Mittelteil|mittelteil|Polarised|polarised|SUN|sun)\s*$", "", model).strip()


def build_sku_index(products: list[dict]) -> dict[str, list[dict]]:
    """Build index: SKU prefix (uppercase) -> list of {product, variant, sku}."""
    index: dict[str, list[dict]] = {}
    for p in products:
        for v in p.get("variants", []):
            sku = (v.get("sku") or "").strip()
            if not sku:
                continue
            prefix = _sku_prefix(sku).upper()
            if prefix not in index:
                index[prefix] = []
            index[prefix].append({"product": p, "variant": v, "sku": sku})
    return index


def match_product_by_title(title: str, sku_index: dict[str, list[dict]]) -> tuple[dict | None, str]:
    """Legacy: match catalog title as CSV code."""
    code = title.strip().upper()
    if code in sku_index:
        entry = sku_index[code][0]
        return entry["product"], _product_category(entry["product"])

    base = _strip_model_suffix(title).strip().upper()
    if base != code and base in sku_index:
        entry = sku_index[base][0]
        return entry["product"], _product_category(entry["product"])

    return None, ""


def _unique_products_sorted(entries: list[dict]) -> list[dict]:
    seen: dict[int, dict] = {}
    for e in entries:
        prod = e["product"]
        pid = prod.get("id")
        if pid is not None and pid not in seen:
            seen[pid] = prod
    products = list(seen.values())
    products.sort(key=lambda p: (p.get("title") or "").lower())
    return products


def _website_base_title(shopify_title: str) -> str:
    parts = (shopify_title or "").split(" - ", 1)
    return parts[0].strip() if parts[0].strip() else (shopify_title or "").strip()


def _is_packaging_image_url(url: str) -> bool:
    fn = url.split("/")[-1].split("?")[0].lower()
    return "packaging" in fn


def entries_for_catalog_item(
    item: dict,
    sku_index: dict[str, list[dict]],
    base_title_index: dict[tuple[str, str], str],
) -> tuple[str, list[dict]]:
    """Resolve Dick Moby SKU prefix and API index entries for a catalog item."""
    code = _catalog_dm_sku_code(item, base_title_index)
    if code:
        return code, sku_index.get(code, [])
    prod, _ = match_product_by_title(item.get("title", ""), sku_index)
    if not prod:
        return "", []
    for v in prod.get("variants", []):
        sku = (v.get("sku") or "").strip()
        if sku:
            c = _sku_prefix(sku).upper()
            return c, sku_index.get(c, [])
    return "", []


def merge_colorways_to_assets(
    entries: list[dict],
    asset_dir: Path,
    slug: str,
) -> tuple[list[str], list[str], list[dict]]:
    """Returns (local_paths, image_labels_full_shopify_title, products_merged)."""
    if not entries:
        return [], [], []
    products = _unique_products_sorted(entries)
    local_paths: list[str] = []
    labels: list[str] = []
    seen_urls: set[str] = set()

    for prod in products:
        full_title = (prod.get("title") or "").strip()
        pid = prod.get("id", 0)
        for img in prod.get("images", []):
            src = img.get("src")
            if not src or src in seen_urls:
                continue
            if _is_packaging_image_url(src):
                continue
            seen_urls.add(src)
            fname = url_filename(src)
            unique = f"{pid}_{fname}"
            dest = asset_dir / unique
            if download(src, dest):
                rel = f"assets/dick-moby/{slug}/{unique}"
                local_paths.append(rel)
                labels.append(full_title)

    return local_paths, labels, products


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


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    products = fetch_all_products()
    sku_index = build_sku_index(products)

    n_sun = sum(1 for p in products if _product_category(p) == TYPE_SUN)
    n_opt = sum(1 for p in products if _product_category(p) == TYPE_OPT)
    print(f"SKU index: {len(sku_index)} prefixes, {n_opt} eyeglasses, {n_sun} sunglasses products\n")

    base_title_index = build_base_title_typ_index(sku_index)

    print("Loading catalog.json ...")
    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    items = catalog.get("items", [])
    dm_items = [it for it in items if it.get("brandSlug") == BRAND_SLUG]
    print(f"  {len(dm_items)} Dick Moby items in catalog\n")

    updated = 0
    removed = 0
    img_count = 0
    to_remove: list[str] = []

    for item in dm_items:
        slug = item["slug"]
        code, entries = entries_for_catalog_item(item, sku_index, base_title_index)
        if not entries:
            print(f"  SKIP (no API entries): title={item.get('title')!r} slug={slug}")
            continue

        products_merged = _unique_products_sorted(entries)
        if not products_merged:
            print(f"  SKIP (empty merge): {code}")
            continue

        api_cat = _product_category(products_merged[0])
        correct_typ = "Sonne" if api_cat == TYPE_SUN else "Korrektur"

        desc = strip_html(
            max((p.get("body_html", "") or "" for p in products_merged), key=len),
        )
        farben_web = "; ".join(
            p.get("title", "").strip() for p in products_merged if p.get("title")
        )

        asset_dir = ASSETS_DIR / slug
        if asset_dir.exists():
            shutil.rmtree(asset_dir)
        asset_dir.mkdir(parents=True, exist_ok=True)

        local_paths, color_labels, _ = merge_colorways_to_assets(entries, asset_dir, slug)
        img_count += len(local_paths)

        if not local_paths:
            print(f"  REMOVE (download failed): {code}")
            to_remove.append(slug)
            removed += 1
            continue

        item["skuPrefix"] = code
        item["title"] = _strip_typ_disambiguation_suffix(
            _website_base_title(products_merged[0].get("title", "")),
        )
        item["thumb"] = local_paths[0]
        item["images"] = local_paths
        item["imageLabels"] = color_labels

        old_paras = item.get("paragraphs", [])
        structured = []
        has_farben = False
        for p in old_paras:
            if p.startswith("Typ:"):
                continue
            if p.startswith("Farben:"):
                has_farben = True
                structured.append("Farben: " + farben_web)
                continue
            if any(p.startswith(pf) for pf in (
                "Material:", "Grösse:", "Preis:", "Kategorie:",
            )):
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
        print(f"  OK: {item['title']} ({code}) -> {correct_typ}, {len(local_paths)} imgs")

    if to_remove:
        catalog["items"] = [it for it in catalog["items"] if it.get("slug") not in to_remove]

    CATALOG_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nDone!")
    print(f"  Updated:  {updated}/{len(dm_items)} Dick Moby items")
    print(f"  Removed:  {removed} (no matching images)")
    print(f"  Images:   {img_count}")
    print(f"  Catalog:  {CATALOG_PATH}")


if __name__ == "__main__":
    main()
