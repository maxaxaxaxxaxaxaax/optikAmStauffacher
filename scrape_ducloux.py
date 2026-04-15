"""
Scrapes Ducloux product data from WooCommerce API and creates a Produktinformationen CSV
in the same format as the showroom expects.
Also downloads all product images into organised subfolders.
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
DUCLOUX_DIR = BASE_DIR / "Hersteller" / "Ducloux"
BILDER_DIR = DUCLOUX_DIR / "bilder"
OUTPUT_CSV = DUCLOUX_DIR / "Produktinformationen_Ducloux.csv"
SHOWROOM_OUTPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett_mit_Ducloux.csv"
API_URL = "https://ducloux-lunettes.com/wp-json/wc/store/v1/products?per_page=100&page={}"

BRAND_LINIE = "DuCloux"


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
    name = name.replace("-", " ")
    return re.sub(r"\s+", " ", name).lower().strip()


def _only_alnum_upper(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def sanitise_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().lower().replace(" ", "-")


def sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def fetch_all_products() -> list[dict]:
    print("=== Fetching Ducloux products from WooCommerce API ===")
    all_products: list[dict] = []
    page = 1
    while True:
        url = API_URL.format(page)
        print(f"  Page {page} ...")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "de-CH,de;q=0.9"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            products = json.loads(resp.read().decode("utf-8"))
        if not products:
            break
        all_products.extend(products)
        print(f"    -> {len(products)} products")
        page += 1
        time.sleep(0.3)
    print(f"  Total: {len(all_products)} products\n")
    return all_products


def _is_sun_product(product_name: str) -> bool:
    low = _normalise(product_name)
    return "solaire" in low or "solar" in low or low.endswith(" sun")


def _csv_wants_sun(row_type: str, model: str) -> bool:
    low_type = _normalise(row_type)
    low_model = _normalise(model)
    return ("sonne" in low_type) or low_model.endswith(" sun")


def _strip_model_suffixes(model: str) -> str:
    return re.sub(r"\s+(sun|solaire)\s*$", "", _normalise(model)).strip()


def _match_score(model: str, colour: str, product_name: str, wants_sun: bool) -> int:
    pname_norm = _normalise(product_name)
    model_norm = _strip_model_suffixes(model)
    colour_compact = _only_alnum_upper(colour)
    product_compact = _only_alnum_upper(product_name)
    score = 0

    if pname_norm.startswith(model_norm):
        score += 50
    elif model_norm in pname_norm:
        score += 20

    if colour_compact and colour_compact in product_compact:
        score += 80

    has_sun = _is_sun_product(product_name)
    if has_sun == wants_sun:
        score += 30
    else:
        score -= 20

    return score


def match_product(model: str, colour: str, row_type: str, products: list[dict]) -> dict | None:
    model_norm = _strip_model_suffixes(model)
    if not model_norm:
        return None

    wants_sun = _csv_wants_sun(row_type, model)
    candidates: list[tuple[int, dict]] = []

    for product in products:
        pname = (product.get("name") or "").strip()
        if not pname:
            continue
        pname_norm = _normalise(pname)
        if not (pname_norm.startswith(model_norm) or model_norm in pname_norm):
            continue
        score = _match_score(model, colour, pname, wants_sun)
        candidates.append((score, product))

    if not candidates:
        return None

    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def determine_form(model_name: str) -> str:
    m = _normalise(model_name)
    if "ronde" in m:
        return "Rund"
    if "pantos" in m or "octo" in m:
        return "Eckig"
    if "ovale" in m:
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


def main():
    products = fetch_all_products()
    print("=== Reading Showroom CSV ===")
    showroom_rows: list[dict] = []
    with open(CSV_INPUT, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        showroom_fieldnames = list(reader.fieldnames)
        for row in reader:
            showroom_rows.append(row)

    ducloux_rows = [r for r in showroom_rows if r.get("Linie") == BRAND_LINIE]
    print(f"  Total rows: {len(showroom_rows)}, Ducloux: {len(ducloux_rows)}\n")

    seen_combos: set[str] = set()
    produktinfo_rows: list[dict] = []
    matched_count = 0
    unmatched: set[str] = set()
    images_downloaded = 0

    for row in showroom_rows:
        row["Beschreibung"] = ""
        row["Bild_URL"] = ""
        row["Bild_Lokal"] = ""

    print("=== Processing Ducloux models ===")
    BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for row in showroom_rows:
        if row.get("Linie") != BRAND_LINIE:
            continue

        model = row.get("Modell", "").strip()
        colour = row.get("Farbe", "").strip()
        material = row.get("Material", "").strip()
        groesse = row.get("Groesse", "").strip()
        preis = row.get("VK-Preis", "").strip()
        typ = row.get("Typ", "").strip()

        product = match_product(model, colour, typ, products)
        if not product:
            unmatched.add(f"{model}|{colour}")
            continue

        matched_count += 1
        description = strip_html(product.get("description", "")) or strip_html(product.get("short_description", ""))

        lens_size = ""
        bridge_width = ""
        size_match = re.match(r"(\d+(?:\.\d+)?)\s*[/-]\s*(\d+(?:\.\d+)?)", groesse)
        if size_match:
            lens_size = size_match.group(1)
            bridge_width = size_match.group(2)

        model_folder = sanitise_folder(f"ducloux-{model}")
        model_bilder_dir = BILDER_DIR / model_folder
        model_bilder_dir.mkdir(parents=True, exist_ok=True)

        all_imgs = [img.get("src", "") for img in product.get("images", []) if img.get("src")]
        main_img_url = all_imgs[0] if all_imgs else None
        gallery_urls = all_imgs[1:] if len(all_imgs) > 1 else []

        main_img_rel = ""
        if main_img_url:
            fname = url_to_filename(main_img_url)
            local_path = model_bilder_dir / fname
            if download_image(main_img_url, local_path):
                main_img_rel = f"Hersteller/Ducloux/bilder/{model_folder}/{fname}"
                images_downloaded += 1

        gallery_rels: list[str] = []
        for gurl in gallery_urls:
            fname = url_to_filename(gurl)
            local_path = model_bilder_dir / fname
            if download_image(gurl, local_path):
                gallery_rels.append(f"Hersteller/Ducloux/bilder/{model_folder}/{fname}")
                images_downloaded += 1

        row["Beschreibung"] = description
        row["Bild_URL"] = main_img_url or ""
        row["Bild_Lokal"] = main_img_rel

        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            form = determine_form(model)
            produktinfo_rows.append({
                "Brand / Hersteller": "Ducloux",
                "Modellname": product.get("name", "").strip() or model,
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
                "Lieferumfang (z. B. Etui, Microfasertuch, Zubehör)": "Etui, Mikrofasertuch",
                "Clip erhältlich (Ja / Nein)": "Ja",
                "Herstellungsland / Art (z.B. Schweiz / Handcrafted)": "France / Handcrafted",
                "Nachhaltigkeitsmerkmal (z.B. non-allergenic, ISO-zertifiziert etc.)": "",
                "Preis (nicht ausfüllen)": preis,
            })

    print(f"\n=== Writing Produktinformationen CSV ===")
    DUCLOUX_DIR.mkdir(parents=True, exist_ok=True)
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
    print(f"  Ducloux rows matched:    {matched_count}/{len(ducloux_rows)}")
    print(f"  Unique model+colour:     {len(produktinfo_rows)}")
    print(f"  Images downloaded:       {images_downloaded}")
    print(f"  Unmatched models ({len(unmatched)}):  {sorted(unmatched)}")
    print(f"\n  Produktinformationen CSV: {OUTPUT_CSV}")
    print(f"  Images folder:            {BILDER_DIR}")
    print("  Done!")


if __name__ == "__main__":
    main()
