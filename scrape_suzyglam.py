"""
Scrapes Suzy Glam product data from suzyglam.com (custom WordPress site).
Parses the collection page for model names, then fetches individual product
pages for images and descriptions.

Website: https://www.suzyglam.com  (Custom WordPress, no WooCommerce API)
"""

import csv
import re
import time
import urllib.request
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

BASE_DIR = Path(r"C:\Users\maxst\Desktop\OptikAmStauffacher")
CSV_INPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett - Showroom_Komplett.csv.csv"
BRAND_DIR = BASE_DIR / "Hersteller" / "SuzyGlam"
BILDER_DIR = BRAND_DIR / "bilder"
OUTPUT_CSV = BRAND_DIR / "Produktinformationen_SuzyGlam.csv"
SHOWROOM_OUTPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett_mit_SuzyGlam.csv"
BASE_URL = "https://www.suzyglam.com"
COLLECTION_URL = BASE_URL + "/collection/"

BRAND_LINIE = "Suzy Glam"

HEADERS = {"User-Agent": "Mozilla/5.0", "Accept-Language": "de-CH,de;q=0.9"}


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


def _normalise(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", name).lower().strip()


def sanitise_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().lower().replace(" ", "-")


def sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def url_to_filename(url: str) -> str:
    name = url.split("/")[-1].split("?")[0]
    return sanitise_filename(name)


def _fetch_html(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def discover_products() -> dict[str, dict]:
    """Parse the collection gallery page. Products are listed as headings
    with format 'model name &#8211; colour' and associated images."""
    print("=== Phase 1: Parsing Suzy Glam collection gallery ===")
    products: dict[str, dict] = {}

    try:
        html = _fetch_html(COLLECTION_URL)
    except Exception as e:
        print(f"  ERROR fetching collection: {e}")
        return products

    headings = re.findall(r'<h[2-4][^>]*>(.*?)</h[2-4]>', html)
    images = re.findall(
        r'src="(https://www\.suzyglam\.com/wp-content/uploads/[^"]+\.(?:jpg|png|webp))"',
        html,
    )
    unique_imgs = list(dict.fromkeys(images))

    for raw_heading in headings:
        text = strip_html(raw_heading).replace("\u2013", "-").strip()
        if not text or " - " not in text:
            text = strip_html(raw_heading).replace("&#8211;", "-").strip()
        if " - " not in text:
            continue

        parts = text.split(" - ", 1)
        model_name = parts[0].strip()
        colour = parts[1].strip()

        slug = _normalise(f"{model_name} {colour}").replace(" ", "-")
        img_prefix = slug.replace(" ", "-")

        matched_imgs = []
        for img_url in unique_imgs:
            fname = img_url.split("/")[-1].split(".")[0].lower()
            fname_norm = fname.replace("_", "-").replace("scaled", "").rstrip("-")
            if _normalise(model_name).replace(" ", "-") in fname_norm:
                colour_norm = _normalise(colour).replace(" ", "-")
                if colour_norm in fname_norm:
                    matched_imgs.append(img_url)

        if not matched_imgs:
            for img_url in unique_imgs:
                fname = img_url.split("/")[-1].split(".")[0].lower()
                if _normalise(model_name).replace(" ", "-") in fname:
                    matched_imgs.append(img_url)

        products[slug] = {
            "slug": slug,
            "name": model_name,
            "colour": colour,
            "images": matched_imgs[:5],
            "description": "",
        }

    print(f"  Found {len(products)} model+colour entries")
    return products


def fetch_product_details(products: dict[str, dict]) -> dict[str, dict]:
    """No individual pages to fetch - all data comes from collection page."""
    return products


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


PRODUKTINFO_HEADER = [
    "Brand / Hersteller",
    "Modellname",
    "Kurzbeschreibung (ca. 80 - 100 Woerter)",
    "Hauptbild (URL oder Bildname)",
    "Galerie / weitere Bilder (URLs oder Bildnamen)",
    "Form",
    "Farbnummer / Farbbezeichnung",
    "Material (Acetat, Metall, Titan, 3D etc.)",
    "Scheibengroesse (in mm)",
    "Breite Nasensteg (in mm)",
    "Herstellungsland / Art",
    "Preis",
]


def _match_product(model: str, colour: str, products: dict[str, dict]) -> dict | None:
    model_norm = _normalise(model)
    colour_norm = _normalise(colour)

    for slug, prod in products.items():
        prod_model = _normalise(prod.get("name", ""))
        prod_colour = _normalise(prod.get("colour", ""))
        if model_norm == prod_model:
            if colour_norm and colour_norm in prod_colour:
                return prod

    for slug, prod in products.items():
        prod_model = _normalise(prod.get("name", ""))
        if model_norm == prod_model:
            return prod

    for slug, prod in products.items():
        prod_model = _normalise(prod.get("name", ""))
        if model_norm in prod_model or prod_model in model_norm:
            if colour_norm:
                prod_colour = _normalise(prod.get("colour", ""))
                if colour_norm in prod_colour or prod_colour in colour_norm:
                    return prod

    for slug, prod in products.items():
        prod_model = _normalise(prod.get("name", ""))
        if model_norm in prod_model or prod_model in model_norm:
            return prod

    return None


def main():
    products = discover_products()
    products = fetch_product_details(products)

    print("\n=== Reading Showroom CSV ===")
    showroom_rows: list[dict] = []
    with open(CSV_INPUT, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        showroom_fieldnames = list(reader.fieldnames or [])
        for row in reader:
            showroom_rows.append(row)

    brand_rows = [r for r in showroom_rows if r.get("Linie") == BRAND_LINIE]
    print(f"  Total rows: {len(showroom_rows)}, {BRAND_LINIE}: {len(brand_rows)}\n")

    for row in showroom_rows:
        row["Beschreibung"] = ""
        row["Bild_URL"] = ""
        row["Bild_Lokal"] = ""

    seen_combos: set[str] = set()
    produktinfo_rows: list[dict] = []
    matched_count = 0
    unmatched: set[str] = set()
    images_downloaded = 0

    print("=== Phase 3: Matching & downloading ===")
    BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for row in showroom_rows:
        if row.get("Linie") != BRAND_LINIE:
            continue

        model = row.get("Modell", "").strip()
        colour = row.get("Farbe", "").strip()
        material = row.get("Material", "").strip()
        groesse = row.get("Groesse", "").strip()
        preis = row.get("VK-Preis", "").strip()

        product = _match_product(model, colour, products)
        if not product:
            unmatched.add(f"{model}|{colour}")
            continue

        matched_count += 1
        description = product.get("description", "")

        lens_size, bridge_width = "", ""
        size_match = re.match(r"(\d+(?:\.\d+)?)\s*[/-]\s*(\d+(?:\.\d+)?)", groesse)
        if size_match:
            lens_size, bridge_width = size_match.group(1), size_match.group(2)

        model_folder = sanitise_folder(f"suzyglam-{model}-{colour}")
        model_bilder_dir = BILDER_DIR / model_folder
        model_bilder_dir.mkdir(parents=True, exist_ok=True)

        all_imgs = product.get("images", [])
        main_img_url = all_imgs[0] if all_imgs else ""
        gallery_urls = all_imgs[1:] if len(all_imgs) > 1 else []

        main_img_rel = ""
        if main_img_url:
            fname = url_to_filename(main_img_url)
            local_path = model_bilder_dir / fname
            if download_image(main_img_url, local_path):
                main_img_rel = f"Hersteller/SuzyGlam/bilder/{model_folder}/{fname}"
                images_downloaded += 1

        gallery_rels: list[str] = []
        for gurl in gallery_urls:
            fname = url_to_filename(gurl)
            local_path = model_bilder_dir / fname
            if download_image(gurl, local_path):
                gallery_rels.append(f"Hersteller/SuzyGlam/bilder/{model_folder}/{fname}")
                images_downloaded += 1

        row["Beschreibung"] = description
        row["Bild_URL"] = main_img_url
        row["Bild_Lokal"] = main_img_rel

        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            produktinfo_rows.append({
                "Brand / Hersteller": "Suzy Glam",
                "Modellname": model,
                "Kurzbeschreibung (ca. 80 - 100 Woerter)": description,
                "Hauptbild (URL oder Bildname)": main_img_rel,
                "Galerie / weitere Bilder (URLs oder Bildnamen)": "|".join(gallery_rels),
                "Form": "",
                "Farbnummer / Farbbezeichnung": colour,
                "Material (Acetat, Metall, Titan, 3D etc.)": material or "Bio-Acetat",
                "Scheibengroesse (in mm)": lens_size,
                "Breite Nasensteg (in mm)": bridge_width,
                "Herstellungsland / Art": "EU / Handcrafted",
                "Preis": preis,
            })

    print(f"\n=== Writing CSVs ===")
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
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
    print(f"  {BRAND_LINIE} rows matched:  {matched_count}/{len(brand_rows)}")
    print(f"  Unique model+colour:     {len(produktinfo_rows)}")
    print(f"  Images downloaded:       {images_downloaded}")
    print(f"  Unmatched ({len(unmatched)}): {sorted(unmatched)}")
    print("  Done!")


if __name__ == "__main__":
    main()
