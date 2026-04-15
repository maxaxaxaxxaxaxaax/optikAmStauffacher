"""
Scrapes Goetti product data from gotti.ch using Playwright browser automation.
The Goetti website is a Vue.js SPA that only loads product data in a real browser.

Playwright navigates to collection pages, extracts product links, then visits
each product page to capture the API response with full details (description,
colors, image URLs, dimensions, material, shape).

Also downloads all product images and generates a Produktinformationen CSV
matching the showroom format.

Usage:
    python scrape_goetti.py
"""

import csv
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE_DIR = Path(r"C:\Users\maxst\Desktop\OptikAmStauffacher")
CSV_INPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett - Showroom_Komplett.csv.csv"
GOETTI_DIR = BASE_DIR / "Hersteller" / "Goetti"
BILDER_DIR = GOETTI_DIR / "bilder"
OUTPUT_CSV = GOETTI_DIR / "Produktinformationen_Goetti.csv"
SHOWROOM_OUTPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett_mit_Goetti.csv"

DIMENSION_CATALOG = Path(r"C:\Users\maxst\Downloads\goetti_showroom - goetti_showroom.csv.csv")

BASE_URL = "https://gotti.ch"

COLLECTIONS = [
    "goetti-switzerland",
    "goetti-perspective",
    "goetti-dimension",
    "goetti-dimension-bionic",
    "goetti-dimension-next",
    "gotti-precious-objects",
    "goetti-haute-contour",
]

BRAND_LINIE_PATTERNS = ["goetti", "gotti", "g\u00f6tti"]

PRODUKTINFO_HEADER = [
    "Brand / Hersteller",
    "Modellname",
    "Kurzbeschreibung (ca. 80 - 100 Woerter)",
    "Hauptbild (URL oder Bildname)",
    "Galerie / weitere Bilder (URLs oder Bildnamen)",
    "Hinweis: Querformat, min. Aufloesung: 72dpi; 1920 x 1280px; Alternativ Quadratisch",
    "Form",
    "Farbnummer / Farbbezeichnung",
    "Farbe (Bitte Angabe in HEX zB #000000 fuer Schwarz)",
    "Material (Acetat, Metall, Titan, 3D etc.)",
    "Scheibengroesse (in mm)",
    "Fassungsbreite (gesamt, in mm)",
    "Gesamtgroesse (S/M/L/XL)",
    "Breite Nasensteg (in mm)",
    "Gewicht (in g)",
    "Oberflaechenveredelungen (matt, hochglanz, geburstet, galvanisch 14, 18, oder 24K Gold etc.)",
    "Lieferumfang (z. B. Etui, Microfasertuch, Zubehoer)",
    "Clip erhaeltlich (Ja / Nein)",
    "Herstellungsland / Art (z.B. Schweiz / Handcrafted)",
    "Nachhaltigkeitsmerkmal (z.B. non-allergenic, ISO-zertifiziert etc.)",
    "Preis (nicht ausfuellen)",
]


def _normalise(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", name).lower().strip()


def sanitise_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().lower().replace(" ", "-")


def sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def _parse_size(size_value: str) -> tuple[str, str]:
    m = re.match(r"(\d+(?:\.\d+)?)\s*[/xX+-]\s*(\d+(?:\.\d+)?)", (size_value or "").strip())
    if not m:
        return "", ""
    return m.group(1), m.group(2)


def _is_goetti_row(row: dict) -> bool:
    linie = _normalise(row.get("Linie", ""))
    return any(p in linie for p in BRAND_LINIE_PATTERNS)


def url_to_filename(url: str) -> str:
    name = url.split("/")[-1].split("?")[0]
    return sanitise_filename(name)


def download_image(url: str, local_path: Path) -> bool:
    if local_path.exists():
        return True
    try:
        full_url = url if url.startswith("http") else f"{BASE_URL}{url}"
        req = urllib.request.Request(full_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            local_path.parent.mkdir(parents=True, exist_ok=True)
            with open(local_path, "wb") as f:
                f.write(resp.read())
        return True
    except Exception as e:
        print(f"    WARN download: {e}")
        return False


def load_dimension_catalog() -> dict[str, dict]:
    catalog: dict[str, dict] = {}
    if not DIMENSION_CATALOG.exists():
        return catalog
    try:
        with open(DIMENSION_CATALOG, "r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f, delimiter=","):
                name = (row.get("Model Name", "") or "").strip().upper()
                if name and name not in catalog:
                    catalog[name] = row
    except Exception as e:
        print(f"  Warning: Could not load Dimension catalog: {e}")
    return catalog


# ---------------------------------------------------------------------------
# Playwright scraping
# ---------------------------------------------------------------------------

def discover_product_links(page) -> dict[str, dict]:
    """Visit all collection pages and extract product links from the DOM."""
    print("\n=== Phase 1: Discovering product links ===")
    all_links: dict[str, dict] = {}

    for collection in COLLECTIONS:
        url = f"{BASE_URL}/de/collections/{collection}"
        print(f"  {collection}...", end=" ", flush=True)
        try:
            page.goto(url, timeout=30000)
            page.wait_for_timeout(3000)
        except Exception as e:
            print(f"SKIP ({e})")
            continue

        anchors = page.query_selector_all(f"a[href*='/collections/{collection}/']")
        count = 0
        for anchor in anchors:
            href = anchor.get_attribute("href") or ""
            text = (anchor.inner_text() or "").strip().split("\n")[0].strip()
            if href and text and ("/optical/" in href or "/sun/" in href):
                slug = href.split("/")[-1]
                category = "optical" if "/optical/" in href else "sun"
                if slug not in all_links:
                    all_links[slug] = {
                        "href": href,
                        "title": text,
                        "collection": collection,
                        "category": category,
                    }
                    count += 1
        print(f"{count} products")

    print(f"  Total unique product links: {len(all_links)}")
    return all_links


def fetch_product_data(page, product_links: dict[str, dict]) -> dict[str, dict]:
    """Visit each product page and capture the API response."""
    print(f"\n=== Phase 2: Fetching product data ({len(product_links)} products) ===")
    products: dict[str, dict] = {}
    api_data: list[dict] = []

    def on_response(response):
        url = response.url
        if "/api/v2/collections/record/" in url and response.status == 200:
            try:
                api_data.append(response.json())
            except Exception:
                pass

    page.on("response", on_response)

    for i, (slug, info) in enumerate(product_links.items(), 1):
        href = info["href"]
        if not href.startswith("http"):
            href = f"{BASE_URL}{href}"

        print(f"  [{i}/{len(product_links)}] {info['title']}...", end=" ", flush=True)
        api_data.clear()

        try:
            page.goto(href, timeout=20000)
            page.wait_for_timeout(2500)
        except Exception as e:
            print(f"SKIP ({e})")
            continue

        product = None
        for resp in api_data:
            body = resp.get("body", {})
            p = body.get("product")
            if p:
                product = p
                break

        if product:
            title = product.get("title", slug.upper())
            products[_normalise(title)] = product
            products[slug] = product

            n_vars = len(product.get("variations", []))
            print(f"OK ({n_vars} colors)")
        else:
            print("no data")

    page.remove_listener("response", on_response)
    print(f"  Products with data: {len(set(id(v) for v in products.values()))}")
    return products


def fetch_extra_products_by_slug(
    page,
    slugs: list[str],
    existing: dict[str, dict],
) -> dict[str, dict]:
    """Try fetching products by slug that weren't found in collection pages."""
    if not slugs:
        return existing

    print(f"\n=== Phase 2b: Fetching {len(slugs)} extra models by slug ===")
    api_data: list[dict] = []

    def on_response(response):
        url = response.url
        if "/api/v2/collections/record/" in url and response.status == 200:
            try:
                api_data.append(response.json())
            except Exception:
                pass

    page.on("response", on_response)

    for slug in slugs:
        print(f"  {slug}...", end=" ", flush=True)
        api_data.clear()
        found = False

        for collection in COLLECTIONS:
            for category in ["optical", "sun"]:
                url = f"{BASE_URL}/de/collections/{collection}/{category}/{slug}"
                try:
                    page.goto(url, timeout=15000)
                    page.wait_for_timeout(2000)
                except Exception:
                    continue

                for resp in api_data:
                    body = resp.get("body", {})
                    p = body.get("product")
                    if p:
                        title = p.get("title", slug.upper())
                        existing[_normalise(title)] = p
                        existing[slug] = p
                        n_vars = len(p.get("variations", []))
                        print(f"OK ({n_vars} colors)")
                        found = True
                        break
                if found:
                    break
            if found:
                break

        if not found:
            print("not found")

    page.remove_listener("response", on_response)
    return existing


# ---------------------------------------------------------------------------
# Data extraction helpers
# ---------------------------------------------------------------------------

def _strip_html(text: str) -> str:
    import html as _html
    text = _html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def extract_description(product: dict) -> str:
    parts = []
    content = product.get("content", "")
    if content:
        parts.append(_strip_html(content))

    mat = product.get("material", {})
    if isinstance(mat, dict):
        mat_dscr = mat.get("dscr", "")
        if mat_dscr:
            parts.append(_strip_html(mat_dscr))

    if not parts:
        coll = product.get("collection", {})
        if isinstance(coll, dict):
            coll_dscr = coll.get("dscr", "")
            if coll_dscr:
                parts.append(_strip_html(coll_dscr))

    return " ".join(parts)


def extract_form(product: dict) -> str:
    erp = product.get("erpData", {})
    if isinstance(erp, dict):
        shape = erp.get("shape", "")
        if shape:
            mapping = {
                "cat eye": "Cat-Eye",
                "round": "Rund",
                "oval": "Oval",
                "square": "Eckig",
                "rectangle": "Eckig",
                "panto": "Panto",
                "aviator": "Aviator",
                "geometric": "Geometric",
                "oversize": "Oversize",
            }
            return mapping.get(shape.lower(), shape)
    return ""


def extract_material_name(product: dict, csv_material: str) -> str:
    if csv_material:
        return csv_material
    mat = product.get("material", {})
    if isinstance(mat, dict):
        name = mat.get("name", "")
        if name:
            mapping = {
                "titanium": "Titan",
                "acetate": "Acetat",
                "genuine horn": "Naturmaterial",
                "stainless steel": "Edelstahl",
                "polyamide": "Kunststoff (3D Druck)",
            }
            return mapping.get(name.lower(), name)
    return csv_material


def extract_variations(product: dict) -> list[dict]:
    """Extract color variations with image URLs."""
    result = []
    for var in product.get("variations", []):
        color_attrs = var.get("colorAttributes", [])
        color_name = color_attrs[0].get("name", "") if color_attrs else ""
        image_link = var.get("image_link", "")
        result.append({"color": color_name, "image": image_link})
    return result


def extract_sizes(product: dict, csv_groesse: str) -> tuple[str, str]:
    erp = product.get("erpData", {})
    if isinstance(erp, dict):
        lens = str(erp.get("lensWidth", "")) if erp.get("lensWidth") else ""
        bridge = str(erp.get("bridgeWidth", "")) if erp.get("bridgeWidth") else ""
        if lens and bridge:
            return lens, bridge
    return _parse_size(csv_groesse)


KNOWN_ALIASES: dict[str, list[str]] = {
    "precious objects 01": ["po-01", "po01"],
    "precious objects 02": ["po-02", "po02"],
    "precious objects 03": ["po-03", "po03"],
    "precious objects 04": ["po-04", "po04"],
}


def match_product(model_name: str, product_index: dict[str, dict]) -> dict | None:
    norm = _normalise(model_name)
    if norm in product_index:
        return product_index[norm]

    slug = norm.replace(" ", "-")
    if slug in product_index:
        return product_index[slug]

    slug2 = norm.replace(" ", "")
    if slug2 in product_index:
        return product_index[slug2]

    for alias in KNOWN_ALIASES.get(norm, []):
        if alias in product_index:
            return product_index[alias]

    for key, prod in product_index.items():
        if len(norm) >= 3 and (norm in key or key in norm):
            return prod

    return None


def get_surface(material: str) -> str:
    ml = material.lower()
    if "gold" in ml:
        return "23K Gold- oder Palladium-Beschichtung"
    if "titan" in ml:
        return "Matt, geburstet"
    if "acetat" in ml or "kunststoff" in ml or "3d" in ml:
        return "Hochglanz poliert"
    if "horn" in ml or "natur" in ml:
        return "Handpoliert"
    if "edelstahl" in ml or "stainless" in ml:
        return "Matt, geburstet"
    return ""


def get_sustainability(material: str) -> str:
    ml = material.lower()
    if "3d" in ml or "kunststoff" in ml or "polyamid" in ml:
        return "Hypoallergenic, Polyamid PA12, Swiss Made"
    if "horn" in ml or "natur" in ml:
        return "Naturmaterial, Hypoallergenic, Swiss Made"
    return "Hypoallergenic, Swiss Made"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    print("=" * 60)
    print("  Goetti Scraper (Playwright)")
    print("=" * 60)

    dim_catalog = load_dimension_catalog()
    print(f"\n  Dimension catalog: {len(dim_catalog)} models loaded")

    # Read showroom CSV
    print("\n=== Reading Showroom CSV ===")
    showroom_rows: list[dict] = []
    with open(CSV_INPUT, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter=",")
        showroom_fieldnames = list(reader.fieldnames or [])
        for row in reader:
            showroom_rows.append(row)

    goetti_rows = [r for r in showroom_rows if _is_goetti_row(r)]
    print(f"  Total rows: {len(showroom_rows)}, Goetti: {len(goetti_rows)}")

    showroom_models = sorted(set(
        r.get("Modell", "").strip()
        for r in goetti_rows
        if r.get("Modell", "").strip()
    ))
    print(f"  Unique Goetti models in showroom: {len(showroom_models)}")

    # Phase 1+2: Playwright scraping
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()

        product_links = discover_product_links(page)
        product_index = fetch_product_data(page, product_links)

        # Check which showroom models are missing
        missing_slugs = []
        for model in showroom_models:
            if not match_product(model, product_index):
                slug = model.lower().replace(" ", "-")
                missing_slugs.append(slug)
                for alias in KNOWN_ALIASES.get(_normalise(model), []):
                    if alias not in missing_slugs:
                        missing_slugs.append(alias)

        if missing_slugs:
            product_index = fetch_extra_products_by_slug(page, missing_slugs, product_index)

        browser.close()

    # Phase 3: Build CSV and download images
    print("\n=== Phase 3: Building CSV & downloading images ===")
    BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for row in showroom_rows:
        row["Beschreibung"] = ""
        row["Bild_URL"] = ""
        row["Bild_Lokal"] = ""

    seen_combos: set[str] = set()
    produktinfo_rows: list[dict] = []
    images_downloaded = 0
    matched_count = 0
    unmatched: set[str] = set()

    for row in showroom_rows:
        if not _is_goetti_row(row):
            continue

        model = row.get("Modell", "").strip()
        colour = row.get("Farbe", "").strip()
        csv_material = row.get("Material", "").strip()
        groesse = row.get("Groesse", "").strip()
        preis = row.get("VK-Preis", "").strip()

        product = match_product(model, product_index)

        if product:
            matched_count += 1
            description = extract_description(product)
            form = extract_form(product)
            material = extract_material_name(product, csv_material)
            lens_size, bridge_width = extract_sizes(product, groesse)
            variations = extract_variations(product)

            erp = product.get("erpData", {})
            sun_clip = "Ja" if (isinstance(erp, dict) and erp.get("sun_clip")) else "Nein"
        else:
            unmatched.add(model)
            description = ""
            form = ""
            material = csv_material
            lens_size, bridge_width = _parse_size(groesse)
            variations = []
            sun_clip = "Nein"

        # Enrich from Dimension catalog
        dim_entry = dim_catalog.get(model.upper())
        gender = ""
        if dim_entry:
            lens_size = dim_entry.get("Lenssize", "") or lens_size
            bridge_width = dim_entry.get("Bridgesize", "") or bridge_width
            g = (dim_entry.get("Gender", "") or "").strip().lower()
            if g == "m":
                gender = "Herren"
            elif g == "f":
                gender = "Damen"

        # Find the matching color image
        colour_code = colour.split(" - ")[0].split(" ")[0].strip().upper() if colour else ""
        img_url = ""
        for var in variations:
            if var["color"].upper() == colour_code:
                img_url = var["image"]
                break
        if not img_url and variations:
            img_url = variations[0]["image"]

        # Download images
        model_folder = sanitise_folder(f"goetti-{model}")
        model_bilder_dir = BILDER_DIR / model_folder

        main_img_rel = ""
        gallery_rels: list[str] = []

        if img_url:
            fname = url_to_filename(img_url)
            local_path = model_bilder_dir / fname
            if download_image(img_url, local_path):
                main_img_rel = f"Hersteller/Goetti/bilder/{model_folder}/{fname}"
                images_downloaded += 1

        # Download additional variation images as gallery
        for var in variations:
            v_img = var["image"]
            if v_img and v_img != img_url:
                fname = url_to_filename(v_img)
                local_path = model_bilder_dir / fname
                if download_image(v_img, local_path):
                    gallery_rels.append(f"Hersteller/Goetti/bilder/{model_folder}/{fname}")
                    images_downloaded += 1

        # Gallery images from imageGallery
        if product:
            for gi in product.get("imageGallery", []):
                gi_url = gi.get("url", "") if isinstance(gi, dict) else ""
                if gi_url:
                    fname = url_to_filename(gi_url)
                    local_path = model_bilder_dir / fname
                    if download_image(gi_url, local_path):
                        gallery_rels.append(f"Hersteller/Goetti/bilder/{model_folder}/{fname}")
                        images_downloaded += 1

        row["Beschreibung"] = description
        row["Bild_URL"] = (BASE_URL + img_url) if img_url and not img_url.startswith("http") else img_url
        row["Bild_Lokal"] = main_img_rel

        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            produktinfo_rows.append({
                "Brand / Hersteller": "Goetti",
                "Modellname": model,
                "Kurzbeschreibung (ca. 80 - 100 Woerter)": description,
                "Hauptbild (URL oder Bildname)": main_img_rel,
                "Galerie / weitere Bilder (URLs oder Bildnamen)": "|".join(gallery_rels),
                "Hinweis: Querformat, min. Aufloesung: 72dpi; 1920 x 1280px; Alternativ Quadratisch": "",
                "Form": form,
                "Farbnummer / Farbbezeichnung": colour,
                "Farbe (Bitte Angabe in HEX zB #000000 fuer Schwarz)": "",
                "Material (Acetat, Metall, Titan, 3D etc.)": material,
                "Scheibengroesse (in mm)": str(lens_size),
                "Fassungsbreite (gesamt, in mm)": "",
                "Gesamtgroesse (S/M/L/XL)": gender,
                "Breite Nasensteg (in mm)": str(bridge_width),
                "Gewicht (in g)": "",
                "Oberflaechenveredelungen (matt, hochglanz, geburstet, galvanisch 14, 18, oder 24K Gold etc.)": get_surface(material),
                "Lieferumfang (z. B. Etui, Microfasertuch, Zubehoer)": "Etui, Mikrofasertuch",
                "Clip erhaeltlich (Ja / Nein)": sun_clip,
                "Herstellungsland / Art (z.B. Schweiz / Handcrafted)": "Schweiz / Handcrafted",
                "Nachhaltigkeitsmerkmal (z.B. non-allergenic, ISO-zertifiziert etc.)": get_sustainability(material),
                "Preis (nicht ausfuellen)": preis,
            })

    # Write Produktinformationen CSV
    print(f"\n=== Writing Produktinformationen CSV ===")
    GOETTI_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PRODUKTINFO_HEADER)
        writer.writeheader()
        writer.writerows(produktinfo_rows)
    print(f"  {len(produktinfo_rows)} entries -> {OUTPUT_CSV}")

    # Write updated showroom CSV
    new_fieldnames = showroom_fieldnames + ["Beschreibung", "Bild_URL", "Bild_Lokal"]
    with open(SHOWROOM_OUTPUT, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=new_fieldnames)
        writer.writeheader()
        writer.writerows(showroom_rows)
    print(f"  Showroom CSV -> {SHOWROOM_OUTPUT}")

    # Final report
    print(f"\n{'=' * 60}")
    print(f"  RESULTS")
    print(f"{'=' * 60}")
    print(f"  Goetti rows processed:    {matched_count}/{len(goetti_rows)}")
    print(f"  Unique model+colour:      {len(produktinfo_rows)}")
    print(f"  Images downloaded:        {images_downloaded}")
    if unmatched:
        print(f"  Models without web data ({len(unmatched)}):")
        for m in sorted(unmatched):
            print(f"    - {m}")
    print(f"\n  Produktinformationen CSV: {OUTPUT_CSV}")
    print(f"  Updated Showroom CSV:    {SHOWROOM_OUTPUT}")
    print(f"  Images folder:           {BILDER_DIR}")
    print(f"\n  Done!")


if __name__ == "__main__":
    main()
