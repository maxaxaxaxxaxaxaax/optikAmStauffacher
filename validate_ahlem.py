#!/usr/bin/env python3
"""
Validate and enrich AHLEM models from the master CSV against the Shopify API.

Pipeline:
  1. Read master CSV, extract AHLEM rows
  2. Fetch all products from Ahlem Shopify API (source of truth)
  3. Match each CSV model against API products (fuzzy matching + aliases)
  4. Remove unmatched models from CSV
  5. Enrich matched models with API data (description, images, category, etc.)
  6. Overwrite Typ (Optical/Sun) exclusively from API -- never from CSV
  7. Write outputs: validated CSV, Produktinformationen CSV, catalog.json, report

Usage:
  python validate_ahlem.py                 # full run
  python validate_ahlem.py --dry-run       # preview without writing files
  python validate_ahlem.py --report-only   # just show match statistics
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
import urllib.request
from collections import defaultdict
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
CSV_INPUT = ROOT / "CSV" / "Merge" / "Showroom_Komplett - Showroom_Komplett.csv.csv"
CSV_VALIDATED = ROOT / "CSV" / "Merge" / "Showroom_Komplett_validated.csv"
REPORT_PATH = ROOT / "CSV" / "Merge" / "ahlem_validation_report.txt"
PRODUKTINFO_CSV = ROOT / "Hersteller" / "Ahlem" / "Produktinformationen_Ahlem.csv"
BILDER_DIR = ROOT / "Hersteller" / "Ahlem" / "bilder"
CATALOG_PATH = ROOT / "dist" / "showroom" / "catalog.json"
CATALOG_ASSETS = ROOT / "dist" / "showroom" / "assets" / "ahlem"

API_URL = "https://www.ahlemeyewear.com/products.json?limit=250&page={}"

TYPE_SUN = "sunglasses"
TYPE_OPT = "optical"


# ---------------------------------------------------------------------------
# HTML stripping
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Text normalisation
# ---------------------------------------------------------------------------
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
    """Strip trailing SUN / Sun / Mittelteil suffixes from CSV model names."""
    return re.sub(r"\s+(SUN|Sun|sun|Mittelteil|mittelteil)\s*$", "", name).strip()


def _sanitise_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().lower().replace(" ", "-")


def _sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def _url_filename(url: str) -> str:
    return _sanitise_filename(url.split("/")[-1].split("?")[0])


def _slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


# ---------------------------------------------------------------------------
# Known aliases: CSV model name (normalised) -> possible API names
# Merged superset from scrape_ahlem.py and import_ahlem.py
# ---------------------------------------------------------------------------
KNOWN_ALIASES: dict[str, list[str]] = {
    "alexandre lll": ["alexandre iii"],
    "beabourg": ["beaubourg"],
    "beaux arts": ["beaux-arts"],
    "etas-unis": ["etats-unis", "etats unis"],
    "etas-unis sun": ["etats-unis", "etats unis"],
    "galliera sun": ["galliera", "palais galliera", "ahlem x palais galliera"],
    "george v limited": ["george v"],
    "lombards limited": ["lombards"],
    "louxor sun": ["louxor"],
    "moliere sun": ["moliere"],
    "petit champs": ["petits champs"],
    "place de madeleine": ["place de la madeleine", "madeleine"],
    "place de l'opera": ["place de l opera", "opera"],
    "pont lincoln sun": ["pont lincoln"],
    "saint german": ["saint germain", "st germain"],
    "saint german sun": ["saint germain", "st germain"],
    "st germain 8mm": ["saint germain", "st germain"],
    "st germain 8mm sun": ["saint germain", "st germain"],
    "coluche": ["place coluche", "coluche"],
    "dauphine": ["place dauphine", "dauphine"],
    "jussieu": ["place jussieu", "jussieu"],
    "rue du soleil sun": ["rue du soleil"],
    "abbesses sun": ["abbesses"],
    "belleville sun": ["belleville"],
    "jasmin sun": ["jasmin"],
    "marcadet sun": ["marcadet"],
    "bellechasse sun": ["bellechasse"],
    "constantine sun": ["constantine"],
    "vivienne sun": ["vivienne"],
    "grenelle sun": ["grenelle", "place grenelle"],
    "rue bosquet mittelteil": ["rue bosquet"],
    "tour maubourg mittelteil": ["tour maubourg"],
    "auber mittelteil": ["auber"],
    "moliere": ["moliere"],
}


# ---------------------------------------------------------------------------
# Shopify API
# ---------------------------------------------------------------------------
def fetch_all_products() -> list[dict]:
    print("=== Fetching AHLEM products from Shopify API ===")
    all_prods: list[dict] = []
    page = 1
    while True:
        url = API_URL.format(page)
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


def _category_label(cat: str) -> str:
    """API category -> German display label for Typ column."""
    return "Sonne" if cat == TYPE_SUN else "Korrektur"


# ---------------------------------------------------------------------------
# Typed product index (supports optical + sun variants of the same name)
# ---------------------------------------------------------------------------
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


def match_product(
    model: str, idx: dict[str, dict[str, dict]], wanted: str,
) -> tuple[dict | None, str]:
    """Try to match a CSV model name against the API index.

    Returns (product_dict, api_category) or (None, "").
    """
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
        for k in idx:
            if an in k or k in an:
                p = _pick(idx, k, wanted)
                if p:
                    return p, _product_category(p)

    if base != n:
        for alias in KNOWN_ALIASES.get(base, []):
            an = _norm(alias)
            p = _pick(idx, an, wanted)
            if p:
                return p, _product_category(p)

    if len(base) >= 4:
        for k, bucket in idx.items():
            if base in k or k in base:
                if wanted in bucket:
                    return bucket[wanted], _product_category(bucket[wanted])
                for cat, prod in bucket.items():
                    return prod, _product_category(prod)

    return None, ""


# ---------------------------------------------------------------------------
# Image filtering by SUN / OPT filename markers
# ---------------------------------------------------------------------------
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
    neutral_urls = [u for u, f in zip(image_urls, filenames)
                    if not _has_sun_marker(f) and not _has_opt_marker(f)]

    if wanted == TYPE_SUN:
        return sun_urls if sun_urls else neutral_urls
    return opt_urls + neutral_urls


# ---------------------------------------------------------------------------
# Color extraction from image filenames
# ---------------------------------------------------------------------------
_COLOR_JUNK = {
    "01", "02", "03", "04", "05", "web", "grey", "beige", "crop", "shadow",
    "center", "edited", "1", "2", "new", "view", "front", "frame",
}


def extract_color_from_filename(filename: str, model_title: str) -> str:
    name = filename.rsplit(".", 1)[0]
    name = re.sub(r"_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "", name)
    name = re.sub(r"_\d{2,4}x\d{2,4}_crop_center", "", name)

    model_norm = re.sub(r"[^a-zA-Z0-9]", "", model_title).lower()

    for prefix in ["AHLEM_SS25_", "AHLEM_SS26_", "AHLEM_FW24_", "AHLEM_FW25_",
                    "AHLEM_SS24_", "AHLEM_FW23_", "AHLEM_"]:
        if name.upper().startswith(prefix.upper()):
            name = name[len(prefix):]
            break

    model_norms = {model_norm}
    base_n = _base_name(_norm(model_title))
    model_norms.add(re.sub(r"[^a-z0-9]", "", base_n))
    for al_list in KNOWN_ALIASES.get(_norm(model_title), []):
        model_norms.add(re.sub(r"[^a-z0-9]", "", al_list.lower()))
    for al_list in KNOWN_ALIASES.get(base_n, []):
        model_norms.add(re.sub(r"[^a-z0-9]", "", al_list.lower()))
    model_norms.discard("")

    for marker in ["_SUN_", "_Opt-", "_OPT_", "-Opt-", "-OPT-", "_SUN-", "-SUN_", "-SUN-"]:
        mi = name.upper().find(marker.upper())
        if mi >= 0:
            before = name[:mi]
            after = name[mi + len(marker):]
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
    name = re.sub(r"_\d{2}(?:_WEB)?(?:_grey|_beige|_crop|_shadow|_grey_shadow).*", "",
                  name, flags=re.IGNORECASE)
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


# ---------------------------------------------------------------------------
# Image download
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Material extraction from API tags
# ---------------------------------------------------------------------------
_MATERIAL_MAP = {
    "acetate": "Acetat",
    "metal": "Metall",
    "metals": "Metall",
    "beta titanium": "Titan",
    "titanium": "Titan",
}


def extract_material_from_tags(tags: list[str]) -> str:
    found: list[str] = []
    for t in tags:
        mapped = _MATERIAL_MAP.get(t.lower().strip())
        if mapped and mapped not in found:
            found.append(mapped)
    return ", ".join(found) if found else ""


# ---------------------------------------------------------------------------
# Size extraction from API tags
# ---------------------------------------------------------------------------
def extract_size_from_tags(tags: list[str]) -> str:
    for t in tags:
        low = t.lower().strip()
        if low in ("medium", "wide", "small", "narrow"):
            return t.strip().capitalize()
    return ""


# ---------------------------------------------------------------------------
# Form / shape extraction from API tags
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Produktinformationen CSV header (same format as existing)
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="Validate AHLEM models against Shopify API")
    parser.add_argument("--dry-run", action="store_true",
                        help="Preview changes without writing any files")
    parser.add_argument("--report-only", action="store_true",
                        help="Only show match/unmatch statistics, no file output")
    args = parser.parse_args()

    dry_run = args.dry_run or args.report_only

    if not CSV_INPUT.is_file():
        raise SystemExit(f"CSV not found: {CSV_INPUT}")

    # ------------------------------------------------------------------
    # Step 1: Read master CSV
    # ------------------------------------------------------------------
    print("=== Step 1: Reading master CSV ===")
    with open(CSV_INPUT, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        csv_fieldnames = list(reader.fieldnames or [])
        all_rows: list[dict] = list(reader)

    ahlem_rows = [r for r in all_rows if r.get("Linie", "").strip() == "AHLEM"]
    other_rows = [r for r in all_rows if r.get("Linie", "").strip() != "AHLEM"]
    unique_models = sorted({r.get("Modell", "").strip() for r in ahlem_rows if r.get("Modell", "").strip()})

    print(f"  Total CSV rows:    {len(all_rows)}")
    print(f"  AHLEM rows:        {len(ahlem_rows)}")
    print(f"  Non-AHLEM rows:    {len(other_rows)}")
    print(f"  Unique AHLEM models: {len(unique_models)}\n")

    # ------------------------------------------------------------------
    # Step 2: Fetch all products from API
    # ------------------------------------------------------------------
    products = fetch_all_products()
    typed_idx = build_typed_index(products)

    n_opt = sum(1 for p in products if _product_category(p) == TYPE_OPT)
    n_sun = sum(1 for p in products if _product_category(p) == TYPE_SUN)
    print(f"  API index: {len(typed_idx)} names, {n_opt} optical, {n_sun} sunglasses\n")

    # ------------------------------------------------------------------
    # Step 3: Validate each CSV model against API
    # ------------------------------------------------------------------
    print("=== Step 3: Matching CSV models against API ===")
    matched_models: dict[str, tuple[dict, str]] = {}
    unmatched_models: list[str] = []

    for model in unique_models:
        wanted = _wanted_type(model)
        product, api_cat = match_product(model, typed_idx, wanted)
        if product:
            matched_models[model] = (product, api_cat)
            api_typ = _category_label(api_cat)
            print(f"  MATCH: {model:30s} -> {product['title']:30s}  [{api_typ}]")
        else:
            unmatched_models.append(model)
            print(f"  MISS:  {model}")

    print(f"\n  Matched:   {len(matched_models)}/{len(unique_models)}")
    print(f"  Unmatched: {len(unmatched_models)}/{len(unique_models)}\n")

    if args.report_only:
        if unmatched_models:
            print("Unmatched models:")
            for m in unmatched_models:
                print(f"  - {m}")
        print("\n(--report-only mode, no files written)")
        return

    # ------------------------------------------------------------------
    # Step 4: Filter master CSV (remove unmatched AHLEM rows)
    # ------------------------------------------------------------------
    print("=== Step 4: Filtering CSV ===")
    unmatched_set = set(unmatched_models)
    removed_rows: list[dict] = []
    kept_ahlem_rows: list[dict] = []

    for row in ahlem_rows:
        model = row.get("Modell", "").strip()
        if model in unmatched_set:
            removed_rows.append(row)
        else:
            kept_ahlem_rows.append(row)

    print(f"  AHLEM rows kept:    {len(kept_ahlem_rows)}")
    print(f"  AHLEM rows removed: {len(removed_rows)}\n")

    # ------------------------------------------------------------------
    # Step 5: Enrich kept AHLEM rows with API data
    # ------------------------------------------------------------------
    print("=== Step 5: Enriching matched models ===")

    typ_corrections = 0

    name_cleanups = 0
    original_model_for_row: dict[int, str] = {}

    for i, row in enumerate(kept_ahlem_rows):
        model = row.get("Modell", "").strip()
        original_model_for_row[i] = model
        product, api_cat = matched_models[model]

        api_typ = _category_label(api_cat)
        csv_typ = row.get("Typ", "").strip()
        if csv_typ != api_typ:
            typ_corrections += 1
        row["Typ"] = api_typ

        cleaned_name = _clean_model_name(model)
        if cleaned_name != model:
            name_cleanups += 1
            row["Modell"] = cleaned_name

        api_material = extract_material_from_tags(product.get("tags", []))
        if api_material:
            row["Material"] = api_material

    print(f"  Typ corrections (CSV != API): {typ_corrections}")
    print(f"  Model name cleanups (SUN/Mittelteil removed): {name_cleanups}\n")

    # ------------------------------------------------------------------
    # Step 5b: Build Produktinformationen CSV rows + download images
    # ------------------------------------------------------------------
    print("=== Step 5b: Building Produktinformationen & downloading images ===")
    produktinfo_rows: list[dict] = []
    seen_combos: set[str] = set()
    images_downloaded = 0

    if not dry_run:
        BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for i, row in enumerate(kept_ahlem_rows):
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

        overall_size = extract_size_from_tags(tags)

        variant_skus: list[str] = []
        variant_prices: list[str] = []
        for v in product.get("variants", []):
            sku = v.get("sku", "")
            if sku:
                variant_skus.append(sku)
            price = v.get("price", "")
            if price:
                variant_prices.append(price)

        colour_norm = _norm(colour)
        matched_sku = ""
        matched_price = ""
        for v in product.get("variants", []):
            vtitle = _norm(v.get("title", ""))
            if colour_norm == vtitle or colour_norm in vtitle or vtitle in colour_norm:
                matched_sku = v.get("sku", "")
                matched_price = v.get("price", "")
                break
        if not matched_sku and variant_skus:
            matched_sku = variant_skus[0]
        if not matched_price and variant_prices:
            matched_price = variant_prices[0]

        model_folder = _sanitise_folder(f"ahlem-{model}")
        all_imgs = [img["src"] for img in product.get("images", []) if img.get("src")]
        filtered_imgs = filter_images_by_type(all_imgs, api_cat)

        main_img_url = ""
        main_img_rel = ""
        gallery_rels: list[str] = []

        if filtered_imgs and not dry_run:
            model_bilder_dir = BILDER_DIR / model_folder
            model_bilder_dir.mkdir(parents=True, exist_ok=True)

            for i, img_url in enumerate(filtered_imgs):
                fname = _url_filename(img_url)
                local_path = model_bilder_dir / fname
                if download_image(img_url, local_path):
                    rel = f"Hersteller/Ahlem/bilder/{model_folder}/{fname}"
                    if i == 0:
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
            form = determine_form(tags)
            produktinfo_rows.append({
                "Brand / Hersteller": "AHLEM",
                "Modellname": model,
                "Typ (API)": _category_label(api_cat),
                "Kurzbeschreibung (ca. 80 - 100 Wörter)": description,
                "Hauptbild (URL oder Bildname)": main_img_rel or main_img_url,
                "Galerie / weitere Bilder (URLs oder Bildnamen)": "|".join(gallery_rels),
                "Form": form,
                "Farbnummer / Farbbezeichnung": colour,
                "Material (Acetat, Metall, Titan, 3D etc.)": extract_material_from_tags(tags),
                "Scheibengrösse (in mm)": lens_size,
                "Gesamtgrösse (S/M/L/XL)": overall_size,
                "Breite Nasensteg (in mm)": bridge_width,
                "SKU": matched_sku,
                "VK-Preis (USD)": matched_price,
                "Herstellungsland / Art (z.B. Schweiz / Handcrafted)": "France / Handcrafted",
            })

    print(f"  Produktinformationen entries: {len(produktinfo_rows)}")
    print(f"  Images downloaded: {images_downloaded}\n")

    # ------------------------------------------------------------------
    # Step 6: Write outputs
    # ------------------------------------------------------------------
    if dry_run:
        print("=== DRY RUN -- no files written ===\n")
        _print_summary(matched_models, unmatched_models, removed_rows,
                       kept_ahlem_rows, produktinfo_rows, typ_corrections)
        return

    print("=== Step 6: Writing outputs ===")

    # 6a: Validated master CSV
    validated_rows = other_rows + kept_ahlem_rows
    with open(CSV_VALIDATED, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fieldnames)
        writer.writeheader()
        writer.writerows(validated_rows)
    print(f"  Validated CSV:          {CSV_VALIDATED}")
    print(f"    Total rows: {len(validated_rows)} ({len(other_rows)} non-AHLEM + {len(kept_ahlem_rows)} AHLEM)")

    # 6b: Produktinformationen CSV
    PRODUKTINFO_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(PRODUKTINFO_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PRODUKTINFO_HEADER)
        writer.writeheader()
        writer.writerows(produktinfo_rows)
    print(f"  Produktinformationen:   {PRODUKTINFO_CSV} ({len(produktinfo_rows)} entries)")

    # 6c: Update catalog.json
    _update_catalog(kept_ahlem_rows, matched_models, products)

    # 6d: Validation report
    _write_report(matched_models, unmatched_models, removed_rows,
                  kept_ahlem_rows, produktinfo_rows, typ_corrections)
    print(f"  Validation report:      {REPORT_PATH}")

    print()
    _print_summary(matched_models, unmatched_models, removed_rows,
                   kept_ahlem_rows, produktinfo_rows, typ_corrections)


# ---------------------------------------------------------------------------
# Catalog.json update
# ---------------------------------------------------------------------------
def _update_catalog(
    kept_rows: list[dict],
    matched: dict[str, tuple[dict, str]],
    all_api_products: list[dict],
) -> None:
    if not CATALOG_PATH.is_file():
        print(f"  SKIP catalog update (file not found: {CATALOG_PATH})")
        return

    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    items = catalog.get("items", [])
    ahlem_slugs = {it["slug"] for it in items if it.get("brandSlug") == "ahlem"}

    valid_models_lower = {r.get("Modell", "").strip().lower() for r in kept_rows}

    to_remove: set[str] = set()
    for item in items:
        if item.get("brandSlug") != "ahlem":
            continue
        title_lower = item.get("title", "").lower()
        if title_lower not in valid_models_lower:
            to_remove.add(item["slug"])

    typed_idx = build_typed_index(all_api_products)

    for item in items:
        if item.get("brandSlug") != "ahlem":
            continue
        if item["slug"] in to_remove:
            continue

        title = item.get("title", "")
        wanted = _wanted_type(title)
        product, api_cat = match_product(title, typed_idx, wanted)
        if not product:
            continue

        effective_type = api_cat or wanted
        desc = strip_html(product.get("body_html", ""))
        all_imgs = [img["src"] for img in product.get("images", []) if img.get("src")]
        filtered_imgs = filter_images_by_type(all_imgs, effective_type)

        if not filtered_imgs:
            to_remove.add(item["slug"])
            continue

        correct_typ = _category_label(effective_type)

        asset_dir = CATALOG_ASSETS / item["slug"]
        if asset_dir.exists():
            shutil.rmtree(asset_dir)
        asset_dir.mkdir(parents=True, exist_ok=True)

        local_paths: list[str] = []
        color_labels: list[str] = []

        for img_url in filtered_imgs:
            fname = _url_filename(img_url)
            dest = asset_dir / fname
            if download_image(img_url, dest):
                rel = f"assets/ahlem/{item['slug']}/{fname}"
                local_paths.append(rel)
                color_labels.append(extract_color_from_filename(fname, title))

        if not local_paths:
            continue

        item["thumb"] = local_paths[0]
        item["images"] = local_paths
        item["imageLabels"] = color_labels

        old_paras = item.get("paragraphs", [])
        structured = [p for p in old_paras
                      if not p.startswith("Typ:") and any(
                          p.startswith(pf) for pf in
                          ("Material:", "Grösse:", "Farben:", "Preis:", "Kategorie:"))]

        new_paras = []
        if desc:
            new_paras.append(desc)
        new_paras.extend(structured)
        new_paras.append(f"Typ: {correct_typ}")
        item["paragraphs"] = new_paras

    if to_remove:
        catalog["items"] = [it for it in catalog["items"]
                            if it.get("slug") not in to_remove]

    CATALOG_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    remaining_ahlem = sum(1 for it in catalog["items"] if it.get("brandSlug") == "ahlem")
    print(f"  Catalog updated:        {CATALOG_PATH}")
    print(f"    AHLEM items: {remaining_ahlem} (removed {len(to_remove)})")


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def _write_report(
    matched: dict[str, tuple[dict, str]],
    unmatched: list[str],
    removed_rows: list[dict],
    kept_rows: list[dict],
    produktinfo: list[dict],
    typ_corrections: int,
) -> None:
    lines: list[str] = []
    lines.append(f"AHLEM Validation Report  ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
    lines.append("=" * 70)
    lines.append("")
    lines.append(f"Models in CSV:        {len(matched) + len(unmatched)}")
    lines.append(f"Matched (API found):  {len(matched)}")
    lines.append(f"Unmatched (removed):  {len(unmatched)}")
    lines.append(f"CSV rows kept:        {len(kept_rows)}")
    lines.append(f"CSV rows removed:     {len(removed_rows)}")
    lines.append(f"Typ corrections:      {typ_corrections}")
    lines.append(f"Produktinfo entries:  {len(produktinfo)}")
    lines.append("")

    if unmatched:
        lines.append("UNMATCHED MODELS (removed from CSV):")
        lines.append("-" * 40)
        for m in sorted(unmatched):
            lines.append(f"  - {m}")
        lines.append("")

    lines.append("MATCHED MODELS:")
    lines.append("-" * 40)
    for csv_name in sorted(matched.keys()):
        product, api_cat = matched[csv_name]
        api_name = product["title"]
        typ = _category_label(api_cat)
        lines.append(f"  {csv_name:30s} -> {api_name:30s}  [{typ}]")
    lines.append("")

    if removed_rows:
        lines.append("REMOVED CSV ROWS (detail):")
        lines.append("-" * 40)
        for r in removed_rows:
            lines.append(f"  {r.get('Modell', ''):20s} | {r.get('Farbe', ''):25s} | {r.get('Typ', '')}")
        lines.append("")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def _print_summary(
    matched: dict[str, tuple[dict, str]],
    unmatched: list[str],
    removed_rows: list[dict],
    kept_rows: list[dict],
    produktinfo: list[dict],
    typ_corrections: int,
) -> None:
    print("=" * 60)
    print("  SUMMARY")
    print("=" * 60)
    print(f"  Unique models in CSV:   {len(matched) + len(unmatched)}")
    print(f"  Matched (API found):    {len(matched)}")
    print(f"  Unmatched (removed):    {len(unmatched)}")
    print(f"  CSV rows kept:          {len(kept_rows)}")
    print(f"  CSV rows removed:       {len(removed_rows)}")
    print(f"  Typ corrections:        {typ_corrections}")
    print(f"  Produktinfo entries:    {len(produktinfo)}")
    if unmatched:
        print(f"\n  Unmatched models:")
        for m in sorted(unmatched):
            print(f"    - {m}")
    print()


if __name__ == "__main__":
    main()
