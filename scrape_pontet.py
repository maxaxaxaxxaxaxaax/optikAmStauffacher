"""
Scrapes Pontet Eyewear product data from Shopify and creates a Produktinformationen CSV.
Also downloads all product images into organised subfolders.

Website: https://www.pontet-eyewear.com  (Shopify)
"""

import csv
import json
import re
import time
import urllib.request
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

BASE_DIR = Path(r"C:\Users\maxst\Desktop\OptikAmStauffacher")
CSV_INPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett - Showroom_Komplett.csv.csv"
BRAND_DIR = BASE_DIR / "Hersteller" / "Pontet"
BILDER_DIR = BRAND_DIR / "bilder"
OUTPUT_CSV = BRAND_DIR / "Produktinformationen_Pontet.csv"
SHOWROOM_OUTPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett_mit_Pontet.csv"
API_URL = "https://www.pontet-eyewear.com/products.json?limit=50&page={}"

BRAND_LINIE = "Pontet"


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


def fetch_all_products() -> list[dict]:
    print("=== Fetching Pontet products from Shopify API ===")
    all_products: list[dict] = []
    page = 1
    while True:
        url = API_URL.format(page)
        print(f"  Page {page} ...")
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0",
            "Accept-Language": "de-CH,de;q=0.9",
        })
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


def build_product_index(products: list[dict]) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for p in products:
        title_norm = _normalise(p.get("title", ""))
        handle_norm = _normalise((p.get("handle") or "").replace("-", " "))
        for key in (title_norm, handle_norm):
            if key and key not in index:
                index[key] = p
    return index


def match_product(model_name: str, index: dict[str, dict]) -> dict | None:
    norm = _normalise(model_name)
    if norm in index:
        return index[norm]
    cleaned = re.sub(r"\s+(sun|solaire)\s*$", "", norm).strip()
    if cleaned != norm and cleaned in index:
        return index[cleaned]
    for key, prod in index.items():
        if len(norm) >= 4 and (norm in key or key in norm):
            return prod
    return None


def determine_form(product: dict) -> str:
    tags = [t.lower() for t in product.get("tags", [])]
    title = (product.get("title") or "").lower()
    body = (product.get("body_html") or "").lower()
    if "round" in tags or "ronde" in body:
        return "Rund"
    if "square" in tags or "rectangulaire" in body:
        return "Eckig"
    if "cat eye" in tags or "cat-eye" in tags or "cat eye" in body:
        return "Cat-Eye"
    if "aviator" in tags:
        return "Aviator"
    if "oval" in tags or "ovale" in body:
        return "Oval"
    return ""


def match_variant_image(product: dict, csv_colour: str) -> tuple[str | None, list[str]]:
    colour_norm = _normalise(csv_colour)
    main_img = None
    for variant in product.get("variants", []):
        vtitle = _normalise(variant.get("title", ""))
        opt1 = _normalise(variant.get("option1", "") or "")
        if colour_norm and (colour_norm in vtitle or vtitle in colour_norm
                           or colour_norm in opt1 or opt1 in colour_norm):
            fi = variant.get("featured_image")
            if fi and fi.get("src"):
                main_img = fi["src"]
                break
    all_imgs = [img["src"] for img in product.get("images", []) if img.get("src")]
    if not main_img and all_imgs:
        main_img = all_imgs[0]
    gallery = [u for u in all_imgs if u != main_img]
    return main_img, gallery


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


def main():
    products = fetch_all_products()
    index = build_product_index(products)
    print(f"  Index: {len(index)} entries\n")

    print("=== Reading Showroom CSV ===")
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

    print(f"=== Processing {BRAND_LINIE} models ===")
    BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for row in showroom_rows:
        if row.get("Linie") != BRAND_LINIE:
            continue

        model = row.get("Modell", "").strip()
        colour = row.get("Farbe", "").strip()
        material = row.get("Material", "").strip()
        groesse = row.get("Groesse", "").strip()
        preis = row.get("VK-Preis", "").strip()

        product = match_product(model, index)
        if not product:
            unmatched.add(model)
            continue

        matched_count += 1
        description = strip_html(product.get("body_html", ""))

        lens_size, bridge_width = "", ""
        size_match = re.match(r"(\d+(?:\.\d+)?)\s*[/-]\s*(\d+(?:\.\d+)?)", groesse)
        if size_match:
            lens_size, bridge_width = size_match.group(1), size_match.group(2)

        model_folder = sanitise_folder(f"pontet-{model}")
        model_bilder_dir = BILDER_DIR / model_folder
        model_bilder_dir.mkdir(parents=True, exist_ok=True)

        main_img_url, gallery_urls = match_variant_image(product, colour)

        main_img_rel = ""
        if main_img_url:
            fname = url_to_filename(main_img_url)
            local_path = model_bilder_dir / fname
            if download_image(main_img_url, local_path):
                main_img_rel = f"Hersteller/Pontet/bilder/{model_folder}/{fname}"
                images_downloaded += 1

        gallery_rels: list[str] = []
        for gurl in gallery_urls:
            fname = url_to_filename(gurl)
            local_path = model_bilder_dir / fname
            if download_image(gurl, local_path):
                gallery_rels.append(f"Hersteller/Pontet/bilder/{model_folder}/{fname}")
                images_downloaded += 1

        row["Beschreibung"] = description
        row["Bild_URL"] = main_img_url or ""
        row["Bild_Lokal"] = main_img_rel

        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            form = determine_form(product)
            produktinfo_rows.append({
                "Brand / Hersteller": "Pontet",
                "Modellname": model,
                "Kurzbeschreibung (ca. 80 - 100 Woerter)": description,
                "Hauptbild (URL oder Bildname)": main_img_rel,
                "Galerie / weitere Bilder (URLs oder Bildnamen)": "|".join(gallery_rels),
                "Form": form,
                "Farbnummer / Farbbezeichnung": colour,
                "Material (Acetat, Metall, Titan, 3D etc.)": material,
                "Scheibengroesse (in mm)": lens_size,
                "Breite Nasensteg (in mm)": bridge_width,
                "Herstellungsland / Art": "France / Handcrafted",
                "Preis": preis,
            })

    print(f"\n=== Writing Produktinformationen CSV ===")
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
    print(f"  Unmatched models ({len(unmatched)}): {sorted(unmatched)}")
    print("  Done!")


if __name__ == "__main__":
    main()
