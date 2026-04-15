#!/usr/bin/env python3
"""
Validate and enrich Dick Moby models from the master CSV against the Shopify API.

Pipeline:
  1. Read master CSV, extract Dick Moby rows
  2. Fetch all products from Dick Moby Shopify API (source of truth)
  3. Match each CSV model against API products via SKU prefix
  4. Remove unmatched models from CSV
  5. Enrich matched models with API data (description, images, category, etc.)
  6. Overwrite Typ (Sonne/Korrektur) exclusively from API -- never from CSV
  7. Write outputs: validated CSV, Produktinformationen CSV, catalog.json, report

Usage:
  python validate_dickmoby.py                 # full run
  python validate_dickmoby.py --dry-run       # preview without writing files
  python validate_dickmoby.py --report-only   # just show match statistics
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
REPORT_PATH = ROOT / "CSV" / "Merge" / "dickmoby_validation_report.txt"
PRODUKTINFO_CSV = ROOT / "Hersteller" / "DickMoby" / "Produktinformationen_DickMoby.csv"
BILDER_DIR = ROOT / "Hersteller" / "DickMoby" / "bilder"
CATALOG_PATH = ROOT / "dist" / "showroom" / "catalog.json"
CATALOG_ASSETS = ROOT / "dist" / "showroom" / "assets" / "dick-moby"

API_URL = "https://www.dick-moby.com/products.json?limit=250&page={}"

BRAND_LINIE = "Dick Moby"
BRAND_SLUG = "dick-moby"

TYPE_SUN = "sunglasses"
TYPE_OPT = "eyeglasses"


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


def _clean_model_name(name: str) -> str:
    """Strip trailing SUN / Mittelteil / Polarised suffixes from CSV model names."""
    return re.sub(r"\s+(SUN|Sun|sun|Mittelteil|mittelteil|Polarised|polarised)\s*$", "", name).strip()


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
# SKU prefix extraction
# ---------------------------------------------------------------------------
def _sku_prefix(sku: str) -> str:
    """Strip trailing digits from a full SKU to get the model prefix.
    E.g. 'O-VCR165' -> 'O-VCR', 'S-ESU100' -> 'S-ESU'
    """
    return re.sub(r"\d+$", "", sku).strip()


def _strip_csv_suffix(model: str) -> str:
    """Remove trailing suffixes for matching purposes."""
    return re.sub(r"\s+(Mittelteil|mittelteil|Polarised|polarised|SUN|sun)\s*$", "", model).strip()


# ---------------------------------------------------------------------------
# Shopify API
# ---------------------------------------------------------------------------
def fetch_all_products() -> list[dict]:
    print("=== Fetching Dick Moby products from Shopify API ===")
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
    if pt in ("sunglasses", "sun"):
        return TYPE_SUN
    if pt in ("eyeglasses", "optical"):
        return TYPE_OPT
    tags = ",".join(product.get("tags", [])).lower()
    if "sunglasses" in tags:
        return TYPE_SUN
    return TYPE_OPT


def _category_label(cat: str) -> str:
    """API category -> German display label for Typ column."""
    return "Sonne" if cat == TYPE_SUN else "Korrektur"


# ---------------------------------------------------------------------------
# SKU-prefix product index
# ---------------------------------------------------------------------------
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


def match_product(
    model: str, sku_index: dict[str, list[dict]],
) -> tuple[dict | None, str]:
    """Match a CSV model code against the SKU prefix index.

    Returns (product_dict, api_category) or (None, "").
    """
    code = model.strip().upper()
    if code in sku_index:
        prod = sku_index[code][0]["product"]
        return prod, _product_category(prod)

    base = _strip_csv_suffix(model).strip().upper()
    if base != code and base in sku_index:
        prod = sku_index[base][0]["product"]
        return prod, _product_category(prod)

    return None, ""


def _pick_best_entry(entries: list[dict], csv_colour: str) -> dict:
    """From multiple API entries sharing a SKU prefix, pick the best match for a CSV colour."""
    colour_norm = _norm(csv_colour)

    for entry in entries:
        title = _norm(entry["product"].get("title", ""))
        if colour_norm and colour_norm in title:
            return entry

    colour_digits = re.sub(r"\D", "", csv_colour.split()[0] if csv_colour else "")
    if colour_digits:
        for entry in entries:
            sku_digits = re.sub(r"^[A-Za-z-]+", "", entry["sku"])
            if sku_digits == colour_digits:
                return entry

    return entries[0]


# ---------------------------------------------------------------------------
# Color extraction from product title
# ---------------------------------------------------------------------------
def _color_from_title(product_title: str) -> str:
    """E.g. 'Vancouver - Taupe' -> 'Taupe'"""
    parts = product_title.split(" - ", 1)
    return parts[1].strip() if len(parts) == 2 else ""


def _website_base_title(shopify_title: str) -> str:
    """Shopify product title -> frame name (before ' - '), e.g. 'Vancouver - Taupe' -> 'Vancouver'."""
    parts = (shopify_title or "").split(" - ", 1)
    return parts[0].strip() if parts[0].strip() else (shopify_title or "").strip()


def _strip_typ_disambiguation_suffix(title: str) -> str:
    """Remove legacy suffixes like ' (Korrektur)' / ' (Sonne)' from display titles."""
    if not title:
        return ""
    return re.sub(r"\s*\((Korrektur|Sonne)\)\s*$", "", title.strip(), flags=re.I).strip()


def _dm_code_from_slug(slug: str) -> str:
    """Recover CSV model code from slug dick-moby-o-vcr -> O-VCR."""
    p = f"{BRAND_SLUG}-"
    if not slug.startswith(p):
        return ""
    rest = slug[len(p):]
    if re.match(r"^[os]-", rest, re.I):
        return rest.upper()
    return ""


def _item_typ_guess(item: dict) -> str | None:
    """Korrektur vs Sonne from existing paragraphs (for title-based fallback)."""
    for p in item.get("paragraphs") or []:
        if isinstance(p, str) and p.startswith("Typ:"):
            if "Sonne" in p:
                return TYPE_SUN
            return TYPE_OPT
    return None


def build_base_title_typ_index(
    sku_index: dict[str, list[dict]],
) -> dict[tuple[str, str], str]:
    """(lowercase base title, api category) -> SKU prefix (disambiguates O-BEU vs S-BEU)."""
    out: dict[tuple[str, str], str] = {}
    for prefix, entries in sku_index.items():
        if not entries:
            continue
        prod = entries[0]["product"]
        base = _website_base_title(prod.get("title", "")).strip().lower()
        if not base:
            continue
        cat = _product_category(prod)
        key = (base, cat)
        if key not in out:
            out[key] = prefix
    return out


def _catalog_dm_sku_code(
    item: dict,
    base_title_index: dict[tuple[str, str], str] | None = None,
) -> str:
    """Stable Dick Moby model code for API lookup (O-MLA, S-NYC, …)."""
    sp = (item.get("skuPrefix") or "").strip().upper()
    if sp:
        return sp
    code = _dm_code_from_slug(item.get("slug", ""))
    if code:
        return code
    t = (item.get("title") or "").strip().upper()
    if re.match(r"^[OS]-[A-Z0-9]", t):
        return t
    if base_title_index:
        title_low = (item.get("title") or "").strip().lower()
        typ_g = _item_typ_guess(item)
        if title_low and typ_g:
            hit = base_title_index.get((title_low, typ_g))
            if hit:
                return hit
    return ""


def _unique_products_sorted(entries: list[dict]) -> list[dict]:
    """One Shopify product per id, sorted by title (all colorways for a frame line)."""
    seen: dict[int, dict] = {}
    for e in entries:
        prod = e["product"]
        pid = prod.get("id")
        if pid is not None and pid not in seen:
            seen[pid] = prod
    products = list(seen.values())
    products.sort(key=lambda p: (p.get("title") or "").lower())
    return products


def _is_packaging_image_url(url: str) -> bool:
    fn = url.split("/")[-1].split("?")[0].lower()
    return "packaging" in fn


def merge_dick_moby_colorway_images(
    entries: list[dict],
    asset_dir: Path,
    item_slug: str,
    url_prefix: str,
) -> tuple[list[str], list[str]]:
    """Download all images for every colorway sharing a SKU prefix; labels = full Shopify titles."""
    if not entries:
        return [], []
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
            fname = _url_filename(src)
            unique = f"{pid}_{fname}"
            dest = asset_dir / unique
            if download_image(src, dest):
                rel = f"{url_prefix}/{item_slug}/{unique}"
                local_paths.append(rel)
                labels.append(full_title)

    return local_paths, labels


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
    "recycled metal": "Metall (recycled)",
    "recycled acetate": "Acetat (recycled)",
    "biodegradable": "Bio-Acetat",
    "biodegradable acetate": "Bio-Acetat",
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
# Produktinformationen CSV header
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
    "VK-Preis (EUR)",
    "Herstellungsland / Art (z.B. Schweiz / Handcrafted)",
]


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="Validate Dick Moby models against Shopify API")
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
    with open(CSV_INPUT, encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        csv_fieldnames = list(reader.fieldnames or [])
        all_rows: list[dict] = list(reader)

    dm_rows = [r for r in all_rows if r.get("Linie", "").strip() == BRAND_LINIE]
    other_rows = [r for r in all_rows if r.get("Linie", "").strip() != BRAND_LINIE]
    unique_models = sorted({r.get("Modell", "").strip() for r in dm_rows if r.get("Modell", "").strip()})

    print(f"  Total CSV rows:          {len(all_rows)}")
    print(f"  Dick Moby rows:          {len(dm_rows)}")
    print(f"  Non-Dick Moby rows:      {len(other_rows)}")
    print(f"  Unique Dick Moby models: {len(unique_models)}\n")

    # ------------------------------------------------------------------
    # Step 2: Fetch all products from API
    # ------------------------------------------------------------------
    products = fetch_all_products()
    sku_index = build_sku_index(products)

    n_sun = sum(1 for p in products if _product_category(p) == TYPE_SUN)
    n_opt = sum(1 for p in products if _product_category(p) == TYPE_OPT)
    print(f"  SKU index: {len(sku_index)} prefixes, {n_opt} eyeglasses, {n_sun} sunglasses\n")

    # ------------------------------------------------------------------
    # Step 3: Validate each CSV model against API
    # ------------------------------------------------------------------
    print("=== Step 3: Matching CSV models against API ===")
    matched_models: dict[str, tuple[dict, str]] = {}
    unmatched_models: list[str] = []

    for model in unique_models:
        product, api_cat = match_product(model, sku_index)
        if product:
            matched_models[model] = (product, api_cat)
            api_typ = _category_label(api_cat)
            api_title = product.get("title", "")
            print(f"  MATCH: {model:30s} -> {api_title:35s}  [{api_typ}]")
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
    # Step 4: Filter master CSV (remove unmatched Dick Moby rows)
    # ------------------------------------------------------------------
    print("=== Step 4: Filtering CSV ===")
    unmatched_set = set(unmatched_models)
    removed_rows: list[dict] = []
    kept_dm_rows: list[dict] = []

    for row in dm_rows:
        model = row.get("Modell", "").strip()
        if model in unmatched_set:
            removed_rows.append(row)
        else:
            kept_dm_rows.append(row)

    print(f"  Dick Moby rows kept:    {len(kept_dm_rows)}")
    print(f"  Dick Moby rows removed: {len(removed_rows)}\n")

    # ------------------------------------------------------------------
    # Step 5: Enrich kept Dick Moby rows with API data
    # ------------------------------------------------------------------
    print("=== Step 5: Enriching matched models ===")

    typ_corrections = 0
    name_cleanups = 0
    original_model_for_row: dict[int, str] = {}

    for i, row in enumerate(kept_dm_rows):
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
    print(f"  Model name cleanups (SUN/Mittelteil/Polarised removed): {name_cleanups}\n")

    # ------------------------------------------------------------------
    # Step 5b: Build Produktinformationen CSV rows + download images
    # ------------------------------------------------------------------
    print("=== Step 5b: Building Produktinformationen & downloading images ===")
    produktinfo_rows: list[dict] = []
    seen_combos: set[str] = set()
    images_downloaded = 0

    if not dry_run:
        BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for i, row in enumerate(kept_dm_rows):
        original_model = original_model_for_row[i]
        model = row.get("Modell", "").strip()
        colour = row.get("Farbe", "").strip()
        groesse = row.get("Groesse", "").strip()

        product, api_cat = matched_models[original_model]
        entries = sku_index.get(original_model.strip().upper()) or \
            sku_index.get(_strip_csv_suffix(original_model).strip().upper()) or []
        best = _pick_best_entry(entries, colour) if entries else None
        row_product = best["product"] if best else product
        tags = row_product.get("tags", [])
        description = strip_html(row_product.get("body_html", ""))
        website_title = (row_product.get("title") or "").strip()

        lens_size = ""
        bridge_width = ""
        size_match = re.match(r"(\d+(?:\.\d+)?)\s*[/-]\s*(\d+(?:\.\d+)?)", groesse)
        if size_match:
            lens_size = size_match.group(1)
            bridge_width = size_match.group(2)

        matched_sku = best["sku"] if best else ""
        matched_price = best["variant"].get("price", "") if best else ""

        model_folder = _sanitise_folder(f"dick-moby-{model}")
        all_imgs = [
            img["src"] for img in row_product.get("images", [])
            if img.get("src") and not _is_packaging_image_url(img["src"])
        ]

        main_img_url = ""
        main_img_rel = ""
        gallery_rels: list[str] = []

        if all_imgs and not dry_run:
            model_bilder_dir = BILDER_DIR / model_folder
            model_bilder_dir.mkdir(parents=True, exist_ok=True)

            for j, img_url in enumerate(all_imgs):
                fname = _url_filename(img_url)
                local_path = model_bilder_dir / fname
                if download_image(img_url, local_path):
                    rel = f"Hersteller/DickMoby/bilder/{model_folder}/{fname}"
                    if j == 0:
                        main_img_url = img_url
                        main_img_rel = rel
                    else:
                        gallery_rels.append(rel)
                    images_downloaded += 1
        elif all_imgs and dry_run:
            main_img_url = all_imgs[0]

        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            form = determine_form(tags)
            produktinfo_rows.append({
                "Brand / Hersteller": "Dick Moby",
                "Modellname": website_title or model,
                "Typ (API)": _category_label(api_cat),
                "Kurzbeschreibung (ca. 80 - 100 Wörter)": description,
                "Hauptbild (URL oder Bildname)": main_img_rel or main_img_url,
                "Galerie / weitere Bilder (URLs oder Bildnamen)": "|".join(gallery_rels),
                "Form": form,
                "Farbnummer / Farbbezeichnung": colour,
                "Material (Acetat, Metall, Titan, 3D etc.)": extract_material_from_tags(tags),
                "Scheibengrösse (in mm)": lens_size,
                "Gesamtgrösse (S/M/L/XL)": "",
                "Breite Nasensteg (in mm)": bridge_width,
                "SKU": matched_sku,
                "VK-Preis (EUR)": matched_price,
                "Herstellungsland / Art (z.B. Schweiz / Handcrafted)": "Italy / Handcrafted",
            })

    print(f"  Produktinformationen entries: {len(produktinfo_rows)}")
    print(f"  Images downloaded: {images_downloaded}\n")

    # ------------------------------------------------------------------
    # Step 6: Write outputs
    # ------------------------------------------------------------------
    if dry_run:
        print("=== DRY RUN -- no files written ===\n")
        _print_summary(matched_models, unmatched_models, removed_rows,
                       kept_dm_rows, produktinfo_rows, typ_corrections)
        return

    print("=== Step 6: Writing outputs ===")

    # 6a: Validated master CSV
    validated_rows = other_rows + kept_dm_rows
    with open(CSV_VALIDATED, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fieldnames)
        writer.writeheader()
        writer.writerows(validated_rows)
    print(f"  Validated CSV:          {CSV_VALIDATED}")
    print(f"    Total rows: {len(validated_rows)} ({len(other_rows)} non-DM + {len(kept_dm_rows)} DM)")

    # 6b: Produktinformationen CSV
    PRODUKTINFO_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(PRODUKTINFO_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PRODUKTINFO_HEADER)
        writer.writeheader()
        writer.writerows(produktinfo_rows)
    print(f"  Produktinformationen:   {PRODUKTINFO_CSV} ({len(produktinfo_rows)} entries)")

    # 6c: Update catalog.json
    _update_catalog(kept_dm_rows, matched_models, sku_index)

    # 6d: Validation report
    _write_report(matched_models, unmatched_models, removed_rows,
                  kept_dm_rows, produktinfo_rows, typ_corrections)
    print(f"  Validation report:      {REPORT_PATH}")

    print()
    _print_summary(matched_models, unmatched_models, removed_rows,
                   kept_dm_rows, produktinfo_rows, typ_corrections)


# ---------------------------------------------------------------------------
# Catalog.json update
# ---------------------------------------------------------------------------
def _update_catalog(
    kept_rows: list[dict],
    matched: dict[str, tuple[dict, str]],
    sku_index: dict[str, list[dict]],
) -> None:
    if not CATALOG_PATH.is_file():
        print(f"  SKIP catalog update (file not found: {CATALOG_PATH})")
        return

    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    items = catalog.get("items", [])
    base_title_index = build_base_title_typ_index(sku_index)

    valid_models_lower = {r.get("Modell", "").strip().lower() for r in kept_rows}

    to_remove: set[str] = set()
    for item in items:
        if item.get("brandSlug") != BRAND_SLUG:
            continue
        code = _catalog_dm_sku_code(item, base_title_index)
        if not code or code.lower() not in valid_models_lower:
            to_remove.add(item["slug"])

    for item in items:
        if item.get("brandSlug") != BRAND_SLUG:
            continue
        if item["slug"] in to_remove:
            continue

        code = _catalog_dm_sku_code(item, base_title_index)
        entries = sku_index.get(code, [])
        if not entries:
            to_remove.add(item["slug"])
            continue

        products_merged = _unique_products_sorted(entries)
        if not products_merged:
            to_remove.add(item["slug"])
            continue

        api_cat = _product_category(products_merged[0])
        correct_typ = _category_label(api_cat)

        desc = strip_html(
            max((p.get("body_html", "") or "" for p in products_merged), key=len),
        )

        website_variant_titles = [p.get("title", "").strip() for p in products_merged if p.get("title")]
        farben_web = "; ".join(website_variant_titles)

        asset_dir = CATALOG_ASSETS / item["slug"]
        if asset_dir.exists():
            shutil.rmtree(asset_dir)
        asset_dir.mkdir(parents=True, exist_ok=True)

        local_paths, color_labels = merge_dick_moby_colorway_images(
            entries, asset_dir, item["slug"], "assets/dick-moby",
        )

        if not local_paths:
            to_remove.add(item["slug"])
            continue

        item["skuPrefix"] = code
        item["title"] = _strip_typ_disambiguation_suffix(
            _website_base_title(products_merged[0].get("title", "")),
        )
        item["thumb"] = local_paths[0]
        item["images"] = local_paths
        item["imageLabels"] = color_labels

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

    if to_remove:
        catalog["items"] = [it for it in catalog["items"]
                            if it.get("slug") not in to_remove]

    # Merge O-/S- pairs that share the same title into single entries
    dm_items = [it for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG]
    by_title: dict[str, list[dict]] = defaultdict(list)
    for it in dm_items:
        by_title[it.get("title", "")].append(it)

    merged_slugs: set[str] = set()
    merge_count = 0
    for title, group in by_title.items():
        if len(group) != 2:
            continue
        typs = {}
        for it in group:
            for p in it.get("paragraphs", []):
                if p.startswith("Typ:"):
                    typs[it["slug"]] = p[4:].strip()
        korrektur = [it for it in group if typs.get(it["slug"]) == "Korrektur"]
        sonne = [it for it in group if typs.get(it["slug"]) == "Sonne"]
        if len(korrektur) != 1 or len(sonne) != 1:
            continue
        opt_item = korrektur[0]
        sun_item = sonne[0]

        opt_imgs = opt_item.get("images", [])
        sun_imgs = sun_item.get("images", [])
        existing = set(opt_imgs)
        for img in sun_imgs:
            if img not in existing:
                opt_imgs.append(img)
                existing.add(img)
        opt_item["images"] = opt_imgs
        if not opt_item.get("thumb") and sun_item.get("thumb"):
            opt_item["thumb"] = sun_item["thumb"]

        opt_labels = opt_item.get("imageLabels") or []
        sun_labels = sun_item.get("imageLabels") or []
        if opt_labels or sun_labels:
            opt_item["imageLabels"] = opt_labels + sun_labels

        new_paras = []
        for p in opt_item.get("paragraphs", []):
            if p.startswith("Typ:"):
                new_paras.append("Typ: Sonne und Korrektur")
            else:
                new_paras.append(p)
        opt_item["paragraphs"] = new_paras

        merged_slugs.add(sun_item["slug"])
        merge_count += 1

    if merged_slugs:
        catalog["items"] = [it for it in catalog["items"]
                            if it.get("slug") not in merged_slugs]
    print(f"  Merged O-/S- pairs:     {merge_count}")

    CATALOG_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    remaining_dm = sum(1 for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG)
    print(f"  Catalog updated:        {CATALOG_PATH}")
    print(f"    Dick Moby items: {remaining_dm} (removed {len(to_remove)}, merged {merge_count})")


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
    lines.append(f"Dick Moby Validation Report  ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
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
        api_title = product["title"]
        typ = _category_label(api_cat)
        lines.append(f"  {csv_name:30s} -> {api_title:35s}  [{typ}]")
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
