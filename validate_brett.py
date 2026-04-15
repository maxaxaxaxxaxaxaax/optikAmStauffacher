#!/usr/bin/env python3
"""
Validate and enrich BRETT models from the master CSV against the Shopify API.

Pipeline:
  1. Read master CSV, extract BRETT rows
  2. Fetch all products from BRETT Shopify API (source of truth)
  3. Match each CSV model against API products
  4. Remove unmatched models from CSV
  5. Enrich matched models with API data (description, images, category, etc.)
  6. Overwrite Typ (Optical/Sun) exclusively from API -- never from CSV
  7. Write outputs: validated CSV, Produktinformationen CSV, catalog.json, report
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
CSV_INPUT = ROOT / "CSV" / "Merge" / "Showroom_Komplett - Showroom_Komplett.csv.csv"
CSV_VALIDATED = ROOT / "CSV" / "Merge" / "Showroom_Komplett_validated.csv"
REPORT_PATH = ROOT / "CSV" / "Merge" / "brett_validation_report.txt"
PRODUKTINFO_CSV = ROOT / "Hersteller" / "Brett" / "Produktinformationen_Brett.csv"
BILDER_DIR = ROOT / "Hersteller" / "Brett" / "bilder"
CATALOG_PATH = ROOT / "dist" / "showroom" / "catalog.json"
CATALOG_ASSETS = ROOT / "dist" / "showroom" / "assets" / "brett"

API_URLS = [
    "https://shop.brett-eyewear.com/products.json?limit=250&page={}",
    "https://brett-eyewear.com/products.json?limit=250&page={}",
]

TYPE_SUN = "sunglasses"
TYPE_OPT = "optical"
BRAND_NAME = "BRETT"
BRAND_SLUG = "brett"


class _HTMLStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self._parts: list[str] = []

    def handle_data(self, data):
        self._parts.append(data)

    def get_text(self):
        return " ".join(self._parts)


def strip_html(html: str) -> str:
    if not html:
        return ""
    s = _HTMLStripper()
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


def _clean_model_name(name: str) -> str:
    return re.sub(r"\s+(SUN|Sun|sun|Mittelteil|mittelteil)\s*$", "", name).strip()


def _sanitise_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().lower().replace(" ", "-")


def _sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def _url_filename(url: str) -> str:
    return _sanitise_filename(url.split("/")[-1].split("?")[0])


KNOWN_ALIASES: dict[str, list[str]] = {}


def _fetch_products_from_url(api_url: str) -> list[dict]:
    all_prods: list[dict] = []
    page = 1
    while True:
        url = api_url.format(page)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        prods = data.get("products", [])
        if not prods:
            break
        all_prods.extend(prods)
        print(f"  Page {page}: {len(prods)} products")
        page += 1
        time.sleep(0.3)
    return all_prods


def fetch_all_products() -> tuple[list[dict], str]:
    print(f"=== Fetching {BRAND_NAME} products from Shopify API ===")
    errors: list[str] = []
    for api_url in API_URLS:
        print(f"Trying endpoint: {api_url}")
        try:
            products = _fetch_products_from_url(api_url)
            if products:
                print(f"  Total: {len(products)} products\n")
                return products, api_url
            errors.append(f"{api_url} -> empty response")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as e:
            errors.append(f"{api_url} -> {e}")
            print(f"  WARN: {e}")
    msg = "\n".join(errors) if errors else "No endpoints configured."
    raise RuntimeError(f"Could not fetch products from any endpoint:\n{msg}")


def _product_category(product: dict) -> str:
    pt = (product.get("product_type") or "").lower().strip()
    tags = ",".join(product.get("tags", [])).lower()
    title = (product.get("title") or "").lower().strip()

    if "sun" in pt or "sunglass" in pt:
        return TYPE_SUN
    if "opt" in pt or "optical" in pt:
        return TYPE_OPT
    if "sunglasses" in tags or re.search(r"\bsun\b", tags):
        return TYPE_SUN
    if re.search(r"\bsun\b", title):
        return TYPE_SUN
    return TYPE_OPT


def _category_label(cat: str) -> str:
    return "Sonne" if cat == TYPE_SUN else "Korrektur"


def build_typed_index(products: list[dict]) -> dict[str, dict[str, dict]]:
    idx: dict[str, dict[str, dict]] = {}

    def _add(key: str, cat: str, prod: dict):
        if key not in idx:
            idx[key] = {}
        if cat not in idx[key]:
            idx[key][cat] = prod

    for p in products:
        cat = _product_category(p)
        tn = _norm(p.get("title", ""))
        hn = _norm((p.get("handle") or "").replace("-", " "))
        for k in (tn, hn):
            if k:
                _add(k, cat, p)

    return idx


def _wanted_type(model_name: str) -> str:
    low = model_name.lower()
    if "sun" in low.split() or low.endswith(" sun"):
        return TYPE_SUN
    return TYPE_OPT


def _pick(idx: dict, key: str, wanted: str) -> dict | None:
    bucket = idx.get(key)
    if not bucket:
        return None
    if wanted in bucket:
        return bucket[wanted]
    other = TYPE_OPT if wanted == TYPE_SUN else TYPE_SUN
    return bucket.get(other)


def match_product(model: str, idx: dict[str, dict[str, dict]], wanted: str) -> tuple[dict | None, str]:
    n = _norm(model)
    base = _base_name(n)

    p = _pick(idx, n, wanted)
    if p:
        return p, _product_category(p)

    if base != n:
        p = _pick(idx, base, wanted)
        if p:
            return p, _product_category(p)

    for alias in KNOWN_ALIASES.get(n, []):
        an = _norm(alias)
        p = _pick(idx, an, wanted)
        if p:
            return p, _product_category(p)

    if len(base) >= 3:
        for k, bucket in idx.items():
            if base in k or k in base:
                if wanted in bucket:
                    return bucket[wanted], _product_category(bucket[wanted])
                for _, prod in bucket.items():
                    return prod, _product_category(prod)
    return None, ""


def _has_sun_marker(filename: str) -> bool:
    upper = filename.upper()
    return "_SUN_" in upper or "_SUN-" in upper or "-SUN_" in upper or "-SUN-" in upper


def _has_opt_marker(filename: str) -> bool:
    upper = filename.upper()
    return "_OPT_" in upper or "_OPT-" in upper or "-OPT_" in upper or "-OPT-" in upper


def filter_images_by_type(image_urls: list[str], wanted: str) -> list[str]:
    filenames = [url.split("/")[-1].split("?")[0] for url in image_urls]
    sun_urls = [u for u, f in zip(image_urls, filenames) if _has_sun_marker(f)]
    opt_urls = [u for u, f in zip(image_urls, filenames) if _has_opt_marker(f)]
    neutral_urls = [u for u, f in zip(image_urls, filenames) if not _has_sun_marker(f) and not _has_opt_marker(f)]

    if wanted == TYPE_SUN:
        return sun_urls if sun_urls else neutral_urls
    return opt_urls + neutral_urls if (opt_urls or neutral_urls) else image_urls


def _image_dedup_key(url: str) -> str:
    """
    Normalise Shopify image filenames so duplicated assets with trailing UUIDs
    collapse to one logical image.
    """
    fname = url.split("/")[-1].split("?")[0]
    stem, dot, ext = fname.rpartition(".")
    if not dot:
        stem, ext = fname, ""
    stem = re.sub(
        r"_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
        "",
        stem,
        flags=re.IGNORECASE,
    )
    return f"{stem.lower()}.{ext.lower()}" if ext else stem.lower()


def dedupe_image_urls(image_urls: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for url in image_urls:
        key = _image_dedup_key(url)
        if key in seen:
            continue
        seen.add(key)
        out.append(url)
    return out


_COLOR_JUNK = {
    "01", "02", "03", "04", "05", "web", "grey", "beige", "crop", "shadow",
    "center", "edited", "1", "2", "new", "view", "front", "frame",
}


def extract_color_from_filename(filename: str, model_title: str) -> str:
    name = filename.rsplit(".", 1)[0]
    name = re.sub(r"_\d{2,4}x\d{2,4}_crop_center", "", name)

    model_norm = re.sub(r"[^a-zA-Z0-9]", "", model_title).lower()
    for marker in ["_SUN_", "_OPT_", "-SUN-", "-OPT-", "_SUN-", "_OPT-"]:
        mi = name.upper().find(marker)
        if mi >= 0:
            before = name[:mi]
            after = name[mi + len(marker):]
            before_norm = re.sub(r"[^a-zA-Z0-9]", "", before).lower()
            if model_norm and (model_norm in before_norm or before_norm in model_norm):
                name = after
            else:
                name = before + "_" + after
            break

    name = name.strip("-_ ")
    name = name.replace("_", " ").replace("-", " ")
    name = re.sub(r"\s+", " ", name).strip()
    words = [w for w in name.split() if w.lower() not in _COLOR_JUNK]
    return " ".join(words).strip()


def _clean_color_label(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return ""
    t = re.sub(r"^\s*color\s*[:\-]?\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _variant_color_map(product: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    for v in product.get("variants", []):
        vtitle = (v.get("title") or "").strip()
        if not vtitle:
            continue
        out[_norm(vtitle)] = _clean_color_label(vtitle)
    return out


def _variant_id_to_color(product: dict) -> dict[int, str]:
    out: dict[int, str] = {}
    for v in product.get("variants", []):
        vid = v.get("id")
        vtitle = (v.get("title") or "").strip()
        if vid and vtitle:
            out[vid] = _clean_color_label(vtitle)
    return out


def build_image_color_labels(product: dict) -> dict[str, str]:
    """
    Map image src URL -> color label using Shopify variant_ids on images.
    Images without variant_ids inherit the label of the preceding image.
    """
    vid_to_color = _variant_id_to_color(product)
    url_to_label: dict[str, str] = {}
    last_label = ""

    for img in product.get("images", []):
        src = img.get("src", "")
        if not src:
            continue
        vids = img.get("variant_ids", [])
        if vids:
            labels = [vid_to_color[vid] for vid in vids if vid in vid_to_color]
            if labels:
                last_label = labels[0]
        url_to_label[src] = last_label

    return url_to_label


def _extract_color_code(text: str) -> str:
    m = re.search(r"\bC\d{2}\b", text.upper())
    return m.group(0) if m else ""


def download_image(url: str, dest: Path) -> bool:
    if dest.exists():
        return True
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(resp.read())
        return True
    except Exception as e:
        print(f"    WARN download: {e}")
        return False


_MATERIAL_MAP = {
    "acetate": "Acetat",
    "metal": "Metall",
    "metals": "Metall",
    "stainless steel": "Metall",
    "steel": "Metall",
    "beta titanium": "Titan",
    "titanium": "Titan",
    "carbon": "Carbon",
}


def extract_material_from_tags(tags: list[str]) -> str:
    found: list[str] = []
    for t in tags:
        mapped = _MATERIAL_MAP.get(t.lower().strip())
        if mapped and mapped not in found:
            found.append(mapped)
    return ", ".join(found) if found else ""


def extract_size_from_tags(tags: list[str]) -> str:
    for t in tags:
        low = t.lower().strip()
        if low in ("xl", "large", "l"):
            return "L"
        if low in ("medium", "m"):
            return "M"
        if low in ("small", "s", "narrow"):
            return "S"
        if low in ("wide",):
            return "L"
    return ""


def determine_form(tags: list[str]) -> str:
    tag_set = {t.lower().strip() for t in tags}
    if "round" in tag_set:
        return "Rund"
    if "square" in tag_set:
        return "Eckig"
    if "cat eye" in tag_set or "cat-eye" in tag_set:
        return "Cat-Eye"
    if "aviator" in tag_set:
        return "Aviator"
    if "geometric" in tag_set:
        return "Geometric"
    if "oval" in tag_set:
        return "Oval"
    return ""


def make_unique_model_descriptions(rows: list[dict]) -> None:
    """
    Ensure duplicate descriptions across different models become unique.
    Keeps API text intact and only appends a short model marker when needed.
    """
    desc_to_models: dict[str, set[str]] = {}
    for row in rows:
        desc = (row.get("Kurzbeschreibung (ca. 80 - 100 Wörter)") or "").strip()
        model = (row.get("Modellname") or "").strip()
        if not desc or not model:
            continue
        if desc not in desc_to_models:
            desc_to_models[desc] = set()
        desc_to_models[desc].add(model)

    duplicated = {d for d, models in desc_to_models.items() if len(models) > 1}
    if not duplicated:
        return

    for row in rows:
        desc = (row.get("Kurzbeschreibung (ca. 80 - 100 Wörter)") or "").strip()
        model = (row.get("Modellname") or "").strip()
        if desc in duplicated and model:
            row["Kurzbeschreibung (ca. 80 - 100 Wörter)"] = f"{desc} Model: {model}."


PRODUKTINFO_HEADER = [
    "Brand / Hersteller",
    "Modellname",
    "Typ (API)",
    "Kurzbeschreibung (ca. 80 - 100 Wörter)",
    "Hauptbild (URL oder Bildname)",
    "Galerie / weitere Bilder (URLs oder Bildnamen)",
    "Form",
    "Farbnummer / Farbbezeichnung",
    "Material (Acetat, Metall, Titan, 3D etc.)",
    "Scheibengrösse (in mm)",
    "Gesamtgrösse (S/M/L/XL)",
    "Breite Nasensteg (in mm)",
    "SKU",
    "VK-Preis (USD)",
    "Herstellungsland / Art (z.B. Schweiz / Handcrafted)",
]


def _update_catalog(kept_rows: list[dict], all_api_products: list[dict], dry_run: bool) -> tuple[int, int]:
    if not CATALOG_PATH.is_file():
        print(f"  SKIP catalog update (file not found: {CATALOG_PATH})")
        return 0, 0

    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)
    items = catalog.get("items", [])

    valid_models_lower = {r.get("Modell", "").strip().lower() for r in kept_rows}
    to_remove: set[str] = set()

    for item in items:
        if item.get("brandSlug") != BRAND_SLUG:
            continue
        title_lower = item.get("title", "").lower()
        if title_lower not in valid_models_lower:
            to_remove.add(item["slug"])

    typed_idx = build_typed_index(all_api_products)
    updated = 0
    desc_to_titles: dict[str, set[str]] = {}
    title_to_desc: dict[str, str] = {}

    for p in all_api_products:
        title = (p.get("title") or "").strip()
        desc = strip_html(p.get("body_html", "")).strip()
        if not title or not desc:
            continue
        title_to_desc[title] = desc
        if desc not in desc_to_titles:
            desc_to_titles[desc] = set()
        desc_to_titles[desc].add(title)

    for item in items:
        if item.get("brandSlug") != BRAND_SLUG or item.get("slug") in to_remove:
            continue

        title = item.get("title", "")
        wanted = _wanted_type(title)
        product, api_cat = match_product(title, typed_idx, wanted)
        if not product:
            continue

        desc = strip_html(product.get("body_html", ""))
        if desc and len(desc_to_titles.get(desc, set())) > 1:
            desc = f"{desc} Model: {title}."
        all_imgs = [img["src"] for img in product.get("images", []) if img.get("src")]
        filtered_imgs = dedupe_image_urls(filter_images_by_type(all_imgs, api_cat or wanted))
        if not filtered_imgs:
            to_remove.add(item["slug"])
            continue

        local_paths: list[str] = []
        color_labels: list[str] = []
        img_color_map = build_image_color_labels(product)
        if not dry_run:
            asset_dir = CATALOG_ASSETS / item["slug"]
            if asset_dir.exists():
                shutil.rmtree(asset_dir)
            asset_dir.mkdir(parents=True, exist_ok=True)
            for img_url in filtered_imgs:
                fname = _url_filename(img_url)
                dest = asset_dir / fname
                if download_image(img_url, dest):
                    rel = f"assets/{BRAND_SLUG}/{item['slug']}/{fname}"
                    local_paths.append(rel)
                    color_labels.append(img_color_map.get(img_url, ""))
        else:
            local_paths = [filtered_imgs[0]]
            color_labels = [img_color_map.get(filtered_imgs[0], "")]

        if not local_paths:
            continue

        item["thumb"] = local_paths[0]
        item["images"] = local_paths
        item["imageLabels"] = color_labels

        structured = [
            p for p in item.get("paragraphs", [])
            if not p.startswith("Typ:") and any(
                p.startswith(prefix) for prefix in ("Material:", "Grösse:", "Farben:", "Preis:", "Kategorie:")
            )
        ]
        new_paras = [desc] if desc else []
        new_paras.extend(structured)
        new_paras.append(f"Typ: {_category_label(api_cat or wanted)}")
        item["paragraphs"] = new_paras
        updated += 1

    if to_remove:
        catalog["items"] = [it for it in catalog["items"] if it.get("slug") not in to_remove]

    if not dry_run:
        CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  Catalog updated: {CATALOG_PATH}")

    return updated, len(to_remove)


def _write_report(
    matched: dict[str, tuple[dict, str]],
    unmatched: list[str],
    removed_rows: list[dict],
    kept_rows: list[dict],
    produktinfo: list[dict],
    typ_corrections: int,
    endpoint_used: str,
    catalog_updated: int,
    catalog_removed: int,
) -> None:
    lines: list[str] = []
    lines.append(f"{BRAND_NAME} Validation Report  ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
    lines.append("=" * 70)
    lines.append(f"API endpoint used: {endpoint_used}")
    lines.append("")
    lines.append(f"Models in CSV:        {len(matched) + len(unmatched)}")
    lines.append(f"Matched (API found):  {len(matched)}")
    lines.append(f"Unmatched (removed):  {len(unmatched)}")
    lines.append(f"CSV rows kept:        {len(kept_rows)}")
    lines.append(f"CSV rows removed:     {len(removed_rows)}")
    lines.append(f"Typ corrections:      {typ_corrections}")
    lines.append(f"Produktinfo entries:  {len(produktinfo)}")
    lines.append(f"Catalog updated:      {catalog_updated}")
    lines.append(f"Catalog removed:      {catalog_removed}")
    lines.append("")
    if unmatched:
        lines.append("UNMATCHED MODELS (removed from CSV):")
        lines.append("-" * 40)
        for m in sorted(unmatched):
            lines.append(f"  - {m}")
        lines.append("")
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=f"Validate {BRAND_NAME} models against Shopify API")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing any files")
    parser.add_argument("--report-only", action="store_true", help="Only show match statistics, no file output")
    args = parser.parse_args()
    dry_run = args.dry_run or args.report_only

    if not CSV_INPUT.is_file():
        raise SystemExit(f"CSV not found: {CSV_INPUT}")

    print("=== Step 1: Reading master CSV ===")
    with open(CSV_INPUT, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        csv_fieldnames = list(reader.fieldnames or [])
        all_rows: list[dict] = list(reader)

    brand_rows = [r for r in all_rows if r.get("Linie", "").strip() == BRAND_NAME]
    other_rows = [r for r in all_rows if r.get("Linie", "").strip() != BRAND_NAME]
    unique_models = sorted({r.get("Modell", "").strip() for r in brand_rows if r.get("Modell", "").strip()})

    print(f"  Total CSV rows:      {len(all_rows)}")
    print(f"  {BRAND_NAME} rows:            {len(brand_rows)}")
    print(f"  Non-{BRAND_NAME} rows:        {len(other_rows)}")
    print(f"  Unique {BRAND_NAME} models:   {len(unique_models)}\n")

    products, endpoint_used = fetch_all_products()
    typed_idx = build_typed_index(products)
    print(f"  API index: {len(typed_idx)} names\n")

    print("=== Step 3: Matching CSV models against API ===")
    matched_models: dict[str, tuple[dict, str]] = {}
    unmatched_models: list[str] = []
    for model in unique_models:
        wanted = _wanted_type(model)
        product, api_cat = match_product(model, typed_idx, wanted)
        if product:
            matched_models[model] = (product, api_cat)
            print(f"  MATCH: {model:30s} -> {product.get('title', ''):30s} [{_category_label(api_cat)}]")
        else:
            unmatched_models.append(model)
            print(f"  MISS:  {model}")

    unmatched_set = set(unmatched_models)
    removed_rows: list[dict] = []
    kept_rows: list[dict] = []
    for row in brand_rows:
        if row.get("Modell", "").strip() in unmatched_set:
            removed_rows.append(row)
        else:
            kept_rows.append(row)

    print(f"\n  Matched: {len(matched_models)}/{len(unique_models)}")
    print(f"  Unmatched: {len(unmatched_models)}/{len(unique_models)}")
    print(f"  Rows kept: {len(kept_rows)}")
    print(f"  Rows removed: {len(removed_rows)}\n")

    if args.report_only:
        if unmatched_models:
            print("Unmatched models:")
            for m in unmatched_models:
                print(f"  - {m}")
        print("\n(--report-only mode, no files written)")
        return

    typ_corrections = 0
    name_cleanups = 0
    original_model_for_row: dict[int, str] = {}
    for i, row in enumerate(kept_rows):
        model = row.get("Modell", "").strip()
        original_model_for_row[i] = model
        product, api_cat = matched_models[model]
        api_typ = _category_label(api_cat)
        if row.get("Typ", "").strip() != api_typ:
            typ_corrections += 1
        row["Typ"] = api_typ

        cleaned_name = _clean_model_name(model)
        if cleaned_name != model:
            name_cleanups += 1
            row["Modell"] = cleaned_name

        api_material = extract_material_from_tags(product.get("tags", []))
        if api_material:
            row["Material"] = api_material

    print(f"  Typ corrections: {typ_corrections}")
    print(f"  Model name cleanups: {name_cleanups}\n")

    produktinfo_rows: list[dict] = []
    seen_combos: set[str] = set()
    images_downloaded = 0
    if not dry_run:
        BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for i, row in enumerate(kept_rows):
        original_model = original_model_for_row[i]
        model = row.get("Modell", "").strip()
        colour = row.get("Farbe", "").strip()
        groesse = row.get("Groesse", "").strip()

        product, api_cat = matched_models[original_model]
        tags = product.get("tags", [])
        description = strip_html(product.get("body_html", ""))

        lens_size = ""
        bridge_width = ""
        size_match = re.match(r"(\d+(?:\.\d+)?)\s*[/-]\s*(\d+(?:\.\d+)?)", groesse)
        if size_match:
            lens_size = size_match.group(1)
            bridge_width = size_match.group(2)

        matched_sku = ""
        matched_price = ""
        matched_variant_title = ""
        colour_norm = _norm(colour)
        variant_color_lookup = _variant_color_map(product)
        for v in product.get("variants", []):
            vtitle = _norm(v.get("title", ""))
            if colour_norm == vtitle or colour_norm in vtitle or vtitle in colour_norm:
                matched_sku = v.get("sku", "")
                matched_price = v.get("price", "")
                matched_variant_title = v.get("title", "")
                break
        if not matched_sku and product.get("variants"):
            matched_sku = product["variants"][0].get("sku", "")
            matched_price = product["variants"][0].get("price", "")
            matched_variant_title = product["variants"][0].get("title", "")

        api_colour_label = _clean_color_label(matched_variant_title)
        if not api_colour_label:
            code = _extract_color_code(colour)
            if code:
                for lbl in variant_color_lookup.values():
                    if code in lbl.upper():
                        api_colour_label = lbl
                        break
        if not api_colour_label:
            api_colour_label = colour

        model_folder = _sanitise_folder(f"{BRAND_SLUG}-{model}")
        all_imgs = [img["src"] for img in product.get("images", []) if img.get("src")]
        filtered_imgs = dedupe_image_urls(filter_images_by_type(all_imgs, api_cat))
        main_img_url = ""
        main_img_rel = ""
        gallery_rels: list[str] = []

        if filtered_imgs and not dry_run:
            model_bilder_dir = BILDER_DIR / model_folder
            model_bilder_dir.mkdir(parents=True, exist_ok=True)
            for j, img_url in enumerate(filtered_imgs):
                fname = _url_filename(img_url)
                local_path = model_bilder_dir / fname
                if download_image(img_url, local_path):
                    rel = f"Hersteller/Brett/bilder/{model_folder}/{fname}"
                    if j == 0:
                        main_img_url = img_url
                        main_img_rel = rel
                    else:
                        gallery_rels.append(rel)
                    images_downloaded += 1
        elif filtered_imgs and dry_run:
            main_img_url = filtered_imgs[0]

        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            produktinfo_rows.append({
                "Brand / Hersteller": BRAND_NAME,
                "Modellname": model,
                "Typ (API)": _category_label(api_cat),
                "Kurzbeschreibung (ca. 80 - 100 Wörter)": description,
                "Hauptbild (URL oder Bildname)": main_img_rel or main_img_url,
                "Galerie / weitere Bilder (URLs oder Bildnamen)": "|".join(gallery_rels),
                "Form": determine_form(tags),
                "Farbnummer / Farbbezeichnung": api_colour_label,
                "Material (Acetat, Metall, Titan, 3D etc.)": extract_material_from_tags(tags),
                "Scheibengrösse (in mm)": lens_size,
                "Gesamtgrösse (S/M/L/XL)": extract_size_from_tags(tags),
                "Breite Nasensteg (in mm)": bridge_width,
                "SKU": matched_sku,
                "VK-Preis (USD)": matched_price,
                "Herstellungsland / Art (z.B. Schweiz / Handcrafted)": "France / Handcrafted",
            })

    make_unique_model_descriptions(produktinfo_rows)
    catalog_updated, catalog_removed = _update_catalog(kept_rows, products, dry_run=dry_run)

    if dry_run:
        print("=== DRY RUN -- no files written ===")
        print(f"  Produktinformationen entries: {len(produktinfo_rows)}")
        print(f"  Images downloaded: {images_downloaded}")
        print(f"  Catalog updated: {catalog_updated}, removed: {catalog_removed}")
        return

    validated_rows = other_rows + kept_rows
    with open(CSV_VALIDATED, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fieldnames)
        writer.writeheader()
        writer.writerows(validated_rows)

    PRODUKTINFO_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(PRODUKTINFO_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PRODUKTINFO_HEADER)
        writer.writeheader()
        writer.writerows(produktinfo_rows)

    _write_report(
        matched_models,
        unmatched_models,
        removed_rows,
        kept_rows,
        produktinfo_rows,
        typ_corrections,
        endpoint_used,
        catalog_updated,
        catalog_removed,
    )

    print(f"Validated CSV: {CSV_VALIDATED}")
    print(f"Produktinformationen: {PRODUKTINFO_CSV}")
    print(f"Report: {REPORT_PATH}")
    print(f"Images downloaded: {images_downloaded}")


if __name__ == "__main__":
    main()
