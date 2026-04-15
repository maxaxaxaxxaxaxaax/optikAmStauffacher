"""
Scrapes Dick Moby product data from Shopify and creates a Produktinformationen CSV
in the same format as the showroom expects.
Also downloads all product images into organised subfolders.

Matching strategy: Dick Moby CSV uses SKU-prefix codes (e.g. O-VCR, S-ESU)
while the API stores full SKUs on variants (e.g. O-VCR165, S-ESU100).
We strip trailing digits from API SKUs to build a prefix index.
"""

import csv
import json
import re
import time
import urllib.request
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from uuid import uuid4

BASE_DIR = Path(r"C:\Users\maxst\Desktop\OptikAmStauffacher")
CSV_INPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett - Showroom_Komplett.csv.csv"
DICKMOBY_DIR = BASE_DIR / "Hersteller" / "DickMoby"
BILDER_DIR = DICKMOBY_DIR / "bilder"
OUTPUT_CSV = DICKMOBY_DIR / "Produktinformationen_DickMoby.csv"
SHOWROOM_OUTPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett_mit_DickMoby.csv"
API_URL = "https://www.dick-moby.com/products.json?limit=50&page={}"
DEBUG_LOG_PATH = BASE_DIR / "debug-920ef6.log"
DEBUG_SESSION_ID = "920ef6"

BRAND_LINIE = "Dick Moby"


def debug_log(run_id: str, hypothesis_id: str, location: str, message: str, data: dict):
    entry = {
        "sessionId": DEBUG_SESSION_ID,
        "runId": run_id,
        "hypothesisId": hypothesis_id,
        "id": f"log_{int(time.time() * 1000)}_{uuid4().hex[:8]}",
        "location": location,
        "message": message,
        "data": data,
        "timestamp": int(time.time() * 1000),
    }
    with open(DEBUG_LOG_PATH, "a", encoding="utf-8") as lf:
        lf.write(json.dumps(entry, ensure_ascii=True) + "\n")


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
    text = s.get_text()
    return re.sub(r"\s+", " ", text).strip()


def _normalise(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", name).lower().strip()


def sanitise_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().lower().replace(" ", "-")


def sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def _strip_csv_model_suffix(model: str) -> str:
    """Remove trailing suffixes like Mittelteil, Polarised, SUN from CSV model codes."""
    return re.sub(r"\s+(Mittelteil|mittelteil|Polarised|polarised|SUN|sun)\s*$", "", model).strip()


def _sku_prefix(sku: str) -> str:
    """Extract the model-code prefix from a full SKU by stripping trailing digits.

    E.g. 'O-VCR165' -> 'O-VCR', 'S-ESU100' -> 'S-ESU'
    """
    return re.sub(r"\d+$", "", sku).strip()


def fetch_all_products() -> list[dict]:
    print("=== Fetching Dick Moby products from Shopify API ===")
    all_products: list[dict] = []
    page = 1
    while True:
        url = API_URL.format(page)
        print(f"  Page {page} ...")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "de-CH,de;q=0.9"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        products = data.get("products", [])
        if not products:
            break
        all_products.extend(products)
        print(f"    -> {len(products)} products")
        page += 1
        time.sleep(0.5)
    print(f"  Total: {len(all_products)} products\n")
    return all_products


def build_sku_index(products: list[dict]) -> dict[str, list[dict]]:
    """Build index: SKU prefix (uppercase) -> list of (product, variant) pairs."""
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


def match_product(model: str, index: dict[str, list[dict]]) -> list[dict] | None:
    """Match a CSV model code against the SKU prefix index.

    Returns the list of matching entries or None.
    """
    code = model.strip().upper()
    if code in index:
        return index[code]

    base = _strip_csv_model_suffix(model).strip().upper()
    if base != code and base in index:
        return index[base]

    return None


def _product_type(product: dict) -> str:
    pt = (product.get("product_type") or "").lower().strip()
    if pt in ("sunglasses", "sun"):
        return "Sonne"
    if pt in ("eyeglasses", "optical"):
        return "Korrektur"
    tags = ",".join(product.get("tags", [])).lower()
    if "sunglasses" in tags:
        return "Sonne"
    return "Korrektur"


def determine_form(product: dict) -> str:
    tags = [t.lower() for t in product.get("tags", [])]
    if "round" in tags:
        return "Rund"
    if "square" in tags:
        return "Eckig"
    if "cat eye" in tags or "cat-eye" in tags:
        return "Cat-Eye"
    if "aviator" in tags:
        return "Aviator"
    if "geometric" in tags:
        return "Geometric"
    if "oval" in tags:
        return "Oval"
    return ""


def download_image(url: str, local_path: Path) -> bool:
    if local_path.exists():
        return True
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            local_path.parent.mkdir(parents=True, exist_ok=True)
            with open(local_path, "wb") as f:
                f.write(resp.read())
        return True
    except Exception as e:
        print(f"    WARN: {e}")
        return False


def url_to_filename(url: str) -> str:
    name = url.split("/")[-1].split("?")[0]
    return sanitise_filename(name)


PRODUKTINFO_HEADER = [
    "Brand / Hersteller",
    "Modellname",
    "Kurzbeschreibung (ca. 80 - 100 Wörter)",
    "Hauptbild (URL oder Bildname)",
    "Galerie / weitere Bilder (URLs oder Bildnamen)",
    "Hinweis: Querformat, min. Auflösung: 72dpi; 1920 x 1280px; Alternativ Quadratisch",
    "Form",
    "Farbnummer / Farbbezeichnung",
    "Farbe (Bitte Angabe in HEX zB #000000 für Schwarz)",
    "Material (Acetat, Metall, Titan, 3D etc.)",
    "Scheibengrösse (in mm)",
    "Fassungsbreite (gesamt, in mm)",
    "Gesamtgrösse (S/M/L/XL)",
    "Breite Nasensteg (in mm)",
    "Gewicht (in g)",
    "Oberflächenveredelungen (matt, hochglanz, gebürstet, galvanisch 14, 18, oder 24K Gold etc.)",
    "Lieferumfang (z. B. Etui, Microfasertuch, Zubehör)",
    "Clip erhältlich (Ja / Nein)",
    "Herstellungsland / Art (z.B. Schweiz / Handcrafted)",
    "Nachhaltigkeitsmerkmal (z.B. non-allergenic, ISO-zertifiziert etc.)",
    "Preis (nicht ausfüllen)",
]


def _is_packaging_image_url(url: str) -> bool:
    fn = url.split("/")[-1].split("?")[0].lower()
    return "packaging" in fn


def _pick_best_product(entries: list[dict], csv_colour: str) -> dict:
    """From multiple API entries sharing a SKU prefix, pick the one best matching the CSV colour."""
    colour_norm = _normalise(csv_colour)

    for entry in entries:
        title = _normalise(entry["product"].get("title", ""))
        if colour_norm and colour_norm in title:
            return entry

    colour_digits = re.sub(r"\D", "", csv_colour.split()[0] if csv_colour else "")
    if colour_digits:
        for entry in entries:
            sku = entry["sku"]
            sku_digits = re.sub(r"^[A-Za-z-]+", "", sku)
            if sku_digits == colour_digits:
                return entry

    return entries[0]


def main():
    run_id = "initial"
    products = fetch_all_products()
    sku_index = build_sku_index(products)
    print(f"  SKU prefix index: {len(sku_index)} entries\n")

    print("=== Reading Showroom CSV ===")
    showroom_rows: list[dict] = []
    with open(CSV_INPUT, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        showroom_fieldnames = list(reader.fieldnames)
        for row in reader:
            showroom_rows.append(row)

    dm_rows = [r for r in showroom_rows if r.get("Linie") == BRAND_LINIE]
    print(f"  Total rows: {len(showroom_rows)}, Dick Moby: {len(dm_rows)}\n")

    seen_combos: set[str] = set()
    produktinfo_rows: list[dict] = []
    matched_count = 0
    unmatched: set[str] = set()
    images_downloaded = 0

    for row in showroom_rows:
        row["Beschreibung"] = ""
        row["Bild_URL"] = ""
        row["Bild_Lokal"] = ""

    print("=== Processing Dick Moby models ===")
    BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for row in showroom_rows:
        if row.get("Linie") != BRAND_LINIE:
            continue

        model = row.get("Modell", "").strip()
        colour = row.get("Farbe", "").strip()
        material = row.get("Material", "").strip()
        groesse = row.get("Groesse", "").strip()
        preis = row.get("VK-Preis", "").strip()

        entries = match_product(model, sku_index)
        if not entries:
            unmatched.add(model)
            # region agent log
            debug_log(
                run_id,
                "H1",
                "scrape_dickmoby.py:290",
                "No API match for CSV model",
                {"brand": row.get("Linie", ""), "model": model, "colour": colour},
            )
            # endregion
            continue

        candidate_image_counts = [len(e["product"].get("images", [])) for e in entries]
        best = _pick_best_product(entries, colour)
        product = best["product"]
        # region agent log
        debug_log(
            run_id,
            "H2",
            "scrape_dickmoby.py:306",
            "Selected candidate from matched entries",
            {
                "model": model,
                "colour": colour,
                "candidates": len(entries),
                "candidate_image_counts": candidate_image_counts,
                "selected_title": product.get("title", ""),
                "selected_image_count_raw": len(product.get("images", [])),
            },
        )
        # endregion

        matched_count += 1
        description = strip_html(product.get("body_html", ""))

        lens_size = ""
        bridge_width = ""
        size_match = re.match(r"(\d+(?:\.\d+)?)\s*[/-]\s*(\d+(?:\.\d+)?)", groesse)
        if size_match:
            lens_size = size_match.group(1)
            bridge_width = size_match.group(2)

        model_folder = sanitise_folder(f"dick-moby-{model}")
        model_bilder_dir = BILDER_DIR / model_folder
        model_bilder_dir.mkdir(parents=True, exist_ok=True)

        all_imgs = [
            img["src"] for img in product.get("images", [])
            if img.get("src") and not _is_packaging_image_url(img["src"])
        ]
        raw_imgs = [img["src"] for img in product.get("images", []) if img.get("src")]
        if raw_imgs and not all_imgs:
            # region agent log
            debug_log(
                run_id,
                "H3",
                "scrape_dickmoby.py:335",
                "All product images removed by packaging filter",
                {"model": model, "selected_title": product.get("title", ""), "raw_image_urls": raw_imgs},
            )
            # endregion
        website_title = (product.get("title") or "").strip()
        main_img_url = all_imgs[0] if all_imgs else None
        gallery_urls = all_imgs[1:] if len(all_imgs) > 1 else []

        if not main_img_url:
            # region agent log
            debug_log(
                run_id,
                "H4",
                "scrape_dickmoby.py:349",
                "Selected product has no usable main image",
                {
                    "model": model,
                    "colour": colour,
                    "selected_title": product.get("title", ""),
                    "selected_image_count_raw": len(raw_imgs),
                    "entries_with_images": sum(1 for c in candidate_image_counts if c > 0),
                },
            )
            # endregion

        main_img_rel = ""
        if main_img_url:
            fname = url_to_filename(main_img_url)
            local_path = model_bilder_dir / fname
            if download_image(main_img_url, local_path):
                main_img_rel = f"Hersteller/DickMoby/bilder/{model_folder}/{fname}"
                images_downloaded += 1
            else:
                # region agent log
                debug_log(
                    run_id,
                    "H5",
                    "scrape_dickmoby.py:372",
                    "Main image download failed",
                    {"model": model, "main_img_url": main_img_url, "target_path": str(local_path)},
                )
                # endregion

        gallery_rels: list[str] = []
        for gurl in gallery_urls:
            fname = url_to_filename(gurl)
            local_path = model_bilder_dir / fname
            if download_image(gurl, local_path):
                gallery_rels.append(f"Hersteller/DickMoby/bilder/{model_folder}/{fname}")
                images_downloaded += 1

        row["Beschreibung"] = description
        row["Bild_URL"] = main_img_url or ""
        row["Bild_Lokal"] = main_img_rel

        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            form = determine_form(product)
            produktinfo_rows.append({
                "Brand / Hersteller": "Dick Moby",
                "Modellname": website_title or model,
                "Kurzbeschreibung (ca. 80 - 100 Wörter)": description,
                "Hauptbild (URL oder Bildname)": main_img_rel,
                "Galerie / weitere Bilder (URLs oder Bildnamen)": "|".join(gallery_rels),
                "Hinweis: Querformat, min. Auflösung: 72dpi; 1920 x 1280px; Alternativ Quadratisch": "",
                "Form": form,
                "Farbnummer / Farbbezeichnung": colour,
                "Farbe (Bitte Angabe in HEX zB #000000 für Schwarz)": "",
                "Material (Acetat, Metall, Titan, 3D etc.)": material,
                "Scheibengrösse (in mm)": lens_size,
                "Fassungsbreite (gesamt, in mm)": "",
                "Gesamtgrösse (S/M/L/XL)": "",
                "Breite Nasensteg (in mm)": bridge_width,
                "Gewicht (in g)": "",
                "Oberflächenveredelungen (matt, hochglanz, gebürstet, galvanisch 14, 18, oder 24K Gold etc.)": "",
                "Lieferumfang (z. B. Etui, Microfasertuch, Zubehör)": "Recycled leather case, Recycled PET pouch",
                "Clip erhältlich (Ja / Nein)": "Nein",
                "Herstellungsland / Art (z.B. Schweiz / Handcrafted)": "Italy / Handcrafted",
                "Nachhaltigkeitsmerkmal (z.B. non-allergenic, ISO-zertifiziert etc.)": "Recycled & Biodegradable Materials, ZEISS Lenses",
                "Preis (nicht ausfüllen)": preis,
            })

    print(f"\n=== Writing Produktinformationen CSV ===")
    DICKMOBY_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PRODUKTINFO_HEADER)
        writer.writeheader()
        writer.writerows(produktinfo_rows)
    print(f"  {len(produktinfo_rows)} entries -> {OUTPUT_CSV}")

    new_fieldnames = showroom_fieldnames + ["Beschreibung", "Bild_URL", "Bild_Lokal"]
    with open(SHOWROOM_OUTPUT, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=new_fieldnames)
        writer.writeheader()
        writer.writerows(showroom_rows)
    print(f"  Showroom CSV -> {SHOWROOM_OUTPUT}")

    print(f"\n=== Results ===")
    print(f"  Dick Moby rows matched:  {matched_count}/{len(dm_rows)}")
    print(f"  Unique model+colour:     {len(produktinfo_rows)}")
    print(f"  Images downloaded:        {images_downloaded}")
    print(f"  Unmatched models ({len(unmatched)}):  {sorted(unmatched)}")
    print(f"\n  Produktinformationen CSV: {OUTPUT_CSV}")
    print(f"  Images folder:            {BILDER_DIR}")
    print("  Done!")


if __name__ == "__main__":
    main()
