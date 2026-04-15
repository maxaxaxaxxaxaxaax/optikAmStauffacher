#!/usr/bin/env python3
"""
Import AHLEM product images and descriptions into the showroom catalog.

1. Fetches product data from AHLEM Shopify API
2. API determines available type (Optical/Sunglasses) per model
3. Strictly filters images by _SUN_ / _OPT_ filename markers
4. Extracts color names from filenames into imageLabels
5. Removes catalog entries with no matching images
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import sys
import time
import unicodedata
import urllib.request
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "dist" / "showroom" / "catalog.json"
ASSETS_DIR = ROOT / "dist" / "showroom" / "assets" / "ahlem"
API_URL = "https://www.ahlemeyewear.com/products.json?limit=50&page={}"

TYPE_SUN = "sunglasses"
TYPE_OPT = "optical"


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


def _norm(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", name).lower().strip()


def _base_name(normed: str) -> str:
    c = normed
    for suf in (" sun", " limited", " mittelteil"):
        c = c.replace(suf, "")
    return c.strip()


KNOWN_ALIASES: dict[str, list[str]] = {
    "alexandre lll": ["alexandre iii"],
    "beabourg": ["beaubourg"],
    "beaux arts": ["beaux-arts"],
    "etas-unis": ["etats-unis", "etats unis"],
    "galliera sun": ["galliera", "palais galliera", "ahlem x palais galliera"],
    "george v limited": ["george v"],
    "lombards limited": ["lombards"],
    "petit champs": ["petits champs"],
    "place de madeleine": ["place de la madeleine", "madeleine"],
    "place de l'opera": ["place de l opera", "opera"],
    "saint german": ["saint germain", "st germain"],
    "saint german sun": ["saint germain", "st germain"],
    "st germain 8mm": ["saint germain", "st germain"],
    "st germain 8mm sun": ["saint germain", "st germain"],
    "coluche": ["place coluche"],
    "dauphine": ["place dauphine"],
    "jussieu": ["place jussieu"],
    "rue bosquet mittelteil": ["rue bosquet"],
    "tour maubourg mittelteil": ["tour maubourg"],
    "auber mittelteil": ["auber"],
}


# ---------------------------------------------------------------------------
# Shopify API
# ---------------------------------------------------------------------------
def fetch_all_products() -> list[dict]:
    print("Fetching AHLEM products from Shopify API ...")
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
    if pt == "sunglasses":
        return TYPE_SUN
    if pt == "optical":
        return TYPE_OPT
    tags = ",".join(product.get("tags", [])).lower()
    if "sunglasses" in tags or "sun" in tags:
        return TYPE_SUN
    return TYPE_OPT


def build_typed_index(products: list[dict]) -> dict[str, dict[str, dict]]:
    idx: dict[str, dict[str, dict]] = {}

    def _add(key: str, cat: str, prod: dict):
        if key not in idx:
            idx[key] = {}
        if cat not in idx[key]:
            idx[key][cat] = prod

    for p in products:
        cat = _product_category(p)
        tn = _norm(p["title"])
        hn = _norm(p["handle"].replace("-", " "))
        for k in (tn, hn):
            _add(k, cat, p)
        for prefix in ("limited edition: ", "limited edition ", "ahlem x ",
                        "ahlem x palais ", "(re)ahlem "):
            if tn.startswith(prefix):
                _add(tn[len(prefix):], cat, p)

    return idx


def _pick_from_index(idx, key, wanted_type):
    bucket = idx.get(key)
    if not bucket:
        return None
    if wanted_type in bucket:
        return bucket[wanted_type]
    other = TYPE_OPT if wanted_type == TYPE_SUN else TYPE_SUN
    return bucket.get(other)


def match_product(model, idx, wanted_type):
    n = _norm(model)
    base = _base_name(n)

    p = _pick_from_index(idx, n, wanted_type)
    if p:
        return p, _product_category(p)

    if base != n:
        p = _pick_from_index(idx, base, wanted_type)
        if p:
            return p, _product_category(p)

    for alias in KNOWN_ALIASES.get(n, []):
        an = _norm(alias)
        p = _pick_from_index(idx, an, wanted_type)
        if p:
            return p, _product_category(p)
        for k in idx:
            if an in k or k in an:
                p = _pick_from_index(idx, k, wanted_type)
                if p:
                    return p, _product_category(p)

    if base != n:
        for alias in KNOWN_ALIASES.get(base, []):
            an = _norm(alias)
            p = _pick_from_index(idx, an, wanted_type)
            if p:
                return p, _product_category(p)

    if len(base) >= 4:
        for k, bucket in idx.items():
            if base in k or k in base:
                if wanted_type in bucket:
                    return bucket[wanted_type], _product_category(bucket[wanted_type])
                for cat, prod in bucket.items():
                    return prod, _product_category(prod)

    return None, ""


def wanted_type_for_model(title: str) -> str:
    low = title.lower()
    if "sun" in low.split() or low.endswith(" sun"):
        return TYPE_SUN
    return TYPE_OPT


# ---------------------------------------------------------------------------
# Image filtering & color extraction
# ---------------------------------------------------------------------------
def _has_sun_marker(filename: str) -> bool:
    upper = filename.upper()
    return "_SUN_" in upper or "_SUN-" in upper or "-SUN_" in upper or "-SUN-" in upper


def _has_opt_marker(filename: str) -> bool:
    upper = filename.upper()
    return "_OPT_" in upper or "_OPT-" in upper or "-OPT_" in upper or "-OPT-" in upper


def filter_images_by_type(image_urls: list[str], wanted: str) -> list[str]:
    """Strictly filter images: SUN models get only SUN images, OPT models never get SUN images."""
    filenames = [url.split("/")[-1].split("?")[0] for url in image_urls]
    sun_urls = [u for u, f in zip(image_urls, filenames) if _has_sun_marker(f)]
    opt_urls = [u for u, f in zip(image_urls, filenames) if _has_opt_marker(f)]
    neutral_urls = [u for u, f in zip(image_urls, filenames)
                    if not _has_sun_marker(f) and not _has_opt_marker(f)]

    if wanted == TYPE_SUN:
        if sun_urls:
            return sun_urls
        return neutral_urls
    else:
        result = opt_urls + neutral_urls
        return result


_SUFFIX_STRIP = re.compile(
    r"(?:_\d{2,4}x\d{2,4}.*|_\d{1,2}(?:_WEB)?(?:_grey|_beige|_crop|_shadow|_grey_shadow).*|"
    r"_\d{1,2}$)",
    re.IGNORECASE,
)

_COLOR_JUNK = {
    "01", "02", "03", "04", "05", "web", "grey", "beige", "crop", "shadow",
    "center", "edited", "1", "2", "new", "view", "front", "frame",
}


def extract_color_from_filename(filename: str, model_title: str) -> str:
    """Extract a human-readable color name from an image filename."""
    name = filename.rsplit(".", 1)[0]

    name = re.sub(r"_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "", name)
    name = re.sub(r"_\d{2,4}x\d{2,4}_crop_center", "", name)

    model_norm = re.sub(r"[^a-zA-Z0-9]", "", model_title).lower()

    parts_to_remove = []
    for prefix in ["AHLEM_SS25_", "AHLEM_SS26_", "AHLEM_FW24_", "AHLEM_FW25_",
                    "AHLEM_SS24_", "AHLEM_FW23_", "AHLEM_"]:
        if name.upper().startswith(prefix.upper()):
            parts_to_remove.append(prefix)
            break

    for p in parts_to_remove:
        name = name[len(p):]

    model_norms = {model_norm}
    base_n = _base_name(_norm(model_title))
    model_norms.add(re.sub(r"[^a-z0-9]", "", base_n))
    for al_list in KNOWN_ALIASES.get(_norm(model_title), []):
        model_norms.add(re.sub(r"[^a-z0-9]", "", al_list.lower()))
    for al_list in KNOWN_ALIASES.get(base_n, []):
        model_norms.add(re.sub(r"[^a-z0-9]", "", al_list.lower()))
    model_norms.discard("")

    for marker in ["_SUN_", "_Opt-", "_OPT_", "-Opt-", "-OPT-", "_SUN-", "-SUN_", "-SUN-"]:
        idx = name.upper().find(marker.upper())
        if idx >= 0:
            before = name[:idx]
            after = name[idx + len(marker):]
            before_norm = re.sub(r"[^a-zA-Z0-9]", "", before).lower()
            if any(mn in before_norm or before_norm in mn for mn in model_norms if mn):
                name = after
            else:
                name = before + "_" + after
            break
    else:
        model_variants = [model_title]
        if base_n != _norm(model_title):
            model_variants.append(base_n)
        for al_key in [_norm(model_title), base_n]:
            for al in KNOWN_ALIASES.get(al_key, []):
                model_variants.append(al)
        for mv in model_variants:
            mv_pattern = re.sub(r"[^a-zA-Z0-9]", r"[^a-zA-Z0-9]*", re.escape(mv))
            m = re.match(mv_pattern, name, re.IGNORECASE)
            if m:
                name = name[m.end():]
                break

    name = name.strip("-_ ")

    name = re.sub(r"_\d{2}(?:_WEB)?(?:_grey|_beige|_crop|_shadow|_grey_shadow).*", "", name, flags=re.IGNORECASE)
    name = re.sub(r"_\d{2}$", "", name)
    name = re.sub(r"-edited.*", "", name, flags=re.IGNORECASE)

    name = name.replace("_", " ").replace("-", " ")
    name = re.sub(r"\s+", " ", name).strip()

    words = [w for w in name.split() if w.lower() not in _COLOR_JUNK]
    color = " ".join(words).strip()

    if not color:
        return ""

    color = re.sub(r"\s*/\s*", " / ", color)
    color = re.sub(r"([a-z])([A-Z])", r"\1 \2", color)

    return color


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
    typed_idx = build_typed_index(products)

    n_opt = sum(1 for p in products if _product_category(p) == TYPE_OPT)
    n_sun = sum(1 for p in products if _product_category(p) == TYPE_SUN)
    print(f"Index: {len(typed_idx)} names, {n_opt} optical, {n_sun} sunglasses products\n")

    print("Loading catalog.json ...")
    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    items = catalog.get("items", [])
    ahlem_items = [it for it in items if it.get("brandSlug") == "ahlem"]
    print(f"  {len(ahlem_items)} AHLEM items in catalog\n")

    updated = 0
    removed = 0
    img_count = 0
    to_remove: list[str] = []

    for item in ahlem_items:
        slug = item["slug"]
        title = item.get("title", "")
        wanted = wanted_type_for_model(title)

        product, actual_type = match_product(title, typed_idx, wanted)
        if not product:
            print(f"  SKIP (no match): {title}")
            continue

        desc = strip_html(product.get("body_html", ""))
        all_imgs = [img["src"] for img in product.get("images", []) if img.get("src")]

        if not all_imgs:
            print(f"  SKIP (no images): {title}")
            continue

        effective_type = actual_type if actual_type else wanted
        if effective_type != wanted:
            print(f"  NOTE: {title}: title suggests {wanted}, API says {actual_type}")

        filtered_imgs = filter_images_by_type(all_imgs, effective_type)

        if not filtered_imgs:
            print(f"  REMOVE (no {effective_type} images): {title}")
            to_remove.append(slug)
            removed += 1
            continue

        correct_typ = "Sonne" if effective_type == TYPE_SUN else "Korrektur"

        asset_dir = ASSETS_DIR / slug
        if asset_dir.exists():
            shutil.rmtree(asset_dir)
        asset_dir.mkdir(parents=True, exist_ok=True)
        local_paths: list[str] = []
        color_labels: list[str] = []

        for img_url in filtered_imgs:
            fname = url_filename(img_url)
            dest = asset_dir / fname
            if download(img_url, dest):
                rel = f"assets/ahlem/{slug}/{fname}"
                local_paths.append(rel)
                color = extract_color_from_filename(fname, title)
                color_labels.append(color)
                img_count += 1

        if not local_paths:
            continue

        item["thumb"] = local_paths[0]
        item["images"] = local_paths
        item["imageLabels"] = color_labels

        old_paras = item.get("paragraphs", [])
        structured = []
        for p in old_paras:
            if p.startswith("Typ:"):
                continue
            if any(p.startswith(pf) for pf in (
                "Material:", "Grösse:", "Farben:", "Preis:", "Kategorie:",
            )):
                structured.append(p)

        new_paras = []
        if desc:
            new_paras.append(desc)
        new_paras.extend(structured)
        new_paras.append(f"Typ: {correct_typ}")
        item["paragraphs"] = new_paras

        api_tag = "SUN" if actual_type == TYPE_SUN else "OPT"
        updated += 1
        print(f"  OK: {title} -> {correct_typ}, {len(local_paths)} imgs [{api_tag}]")

    if to_remove:
        catalog["items"] = [it for it in catalog["items"] if it.get("slug") not in to_remove]

    CATALOG_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nDone!")
    print(f"  Updated:  {updated}/{len(ahlem_items)} AHLEM items")
    print(f"  Removed:  {removed} (no matching images)")
    print(f"  Images:   {img_count}")
    print(f"  Catalog:  {CATALOG_PATH}")


if __name__ == "__main__":
    main()
