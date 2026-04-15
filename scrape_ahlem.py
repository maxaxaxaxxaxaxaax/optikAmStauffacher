"""
Scrapes AHLEM product data from Shopify and creates a Produktinformationen CSV
in the same format as the showroom expects (matching TheOtherGlasses format).
Also downloads all product images into organised subfolders.
"""

import csv
import json
import os
import re
import time
import urllib.request
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

BASE_DIR = Path(r"C:\Users\maxst\Desktop\OptikAmStauffacher")
CSV_INPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett - Showroom_Komplett.csv.csv"
AHLEM_DIR = BASE_DIR / "Hersteller" / "Ahlem"
BILDER_DIR = AHLEM_DIR / "bilder"
OUTPUT_CSV = AHLEM_DIR / "Produktinformationen_Ahlem.csv"
SHOWROOM_OUTPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett_mit_AHLEM.csv"
API_URL = "https://www.ahlemeyewear.com/products.json?limit=50&page={}"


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


KNOWN_ALIASES: dict[str, list[str]] = {
    "alexandre lll": ["alexandre iii"],
    "beabourg": ["beaubourg"],
    "beaux arts": ["beaux-arts"],
    "etas-unis": ["etats-unis", "etats unis"],
    "etas-unis sun": ["etats-unis", "etats unis"],
    "galliera sun": ["galliera", "palais galliera"],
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


def fetch_all_products() -> list[dict]:
    print("=== Fetching AHLEM products from Shopify API ===")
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


def build_product_index(products: list[dict]) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for p in products:
        title_norm = _normalise(p["title"])
        handle_norm = _normalise(p["handle"].replace("-", " "))
        for key in (title_norm, handle_norm):
            if key not in index:
                index[key] = p
        for prefix in ("limited edition: ", "limited edition ", "ahlem x ", "ahlem x palais "):
            if title_norm.startswith(prefix):
                stripped = title_norm[len(prefix):]
                if stripped not in index:
                    index[stripped] = p
    return index


def match_product(model_name: str, index: dict[str, dict]) -> dict | None:
    norm = _normalise(model_name)
    if norm in index:
        return index[norm]
    cleaned = norm
    for suffix in (" sun", " limited", " mittelteil"):
        cleaned = cleaned.replace(suffix, "")
    cleaned = cleaned.strip()
    if cleaned in index:
        return index[cleaned]
    aliases = KNOWN_ALIASES.get(norm, [])
    for alias in aliases:
        alias_norm = _normalise(alias)
        if alias_norm in index:
            return index[alias_norm]
        for key in index:
            if alias_norm in key or key in alias_norm:
                return index[key]
    for key, prod in index.items():
        if len(cleaned) >= 4 and (cleaned in key or key in cleaned):
            return prod
    return None


def match_variant_image(product: dict, csv_colour: str) -> tuple[str | None, list[str]]:
    """Returns (main_image_url, gallery_urls)."""
    colour_norm = _normalise(csv_colour)
    main_img = None

    for variant in product.get("variants", []):
        vtitle = _normalise(variant.get("title", ""))
        opt = _normalise(variant.get("option1", "") or "")
        if colour_norm == vtitle or colour_norm in vtitle or vtitle in colour_norm \
           or colour_norm == opt or colour_norm in opt or opt in colour_norm:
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


def main():
    products = fetch_all_products()
    index = build_product_index(products)
    print(f"  Index: {len(index)} entries\n")

    # Read showroom CSV for AHLEM rows
    print("=== Reading Showroom CSV ===")
    showroom_rows: list[dict] = []
    with open(CSV_INPUT, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        showroom_fieldnames = list(reader.fieldnames)
        for row in reader:
            showroom_rows.append(row)

    ahlem_rows = [r for r in showroom_rows if r.get("Linie") == "AHLEM"]
    print(f"  Total rows: {len(showroom_rows)}, AHLEM: {len(ahlem_rows)}\n")

    # Collect unique model+colour combos and group by model
    seen_combos: set[str] = set()
    produktinfo_rows: list[dict] = []
    matched_count = 0
    unmatched: set[str] = set()
    images_downloaded = 0

    # Also update showroom CSV
    for row in showroom_rows:
        row["Beschreibung"] = ""
        row["Bild_URL"] = ""
        row["Bild_Lokal"] = ""

    print("=== Processing AHLEM models ===")
    BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for row in showroom_rows:
        if row.get("Linie") != "AHLEM":
            continue

        model = row.get("Modell", "").strip()
        colour = row.get("Farbe", "").strip()
        material = row.get("Material", "").strip()
        groesse = row.get("Groesse", "").strip()
        preis = row.get("VK-Preis", "").strip()
        gruppe = row.get("Gruppe", "").strip()

        product = match_product(model, index)
        if not product:
            unmatched.add(model)
            continue

        matched_count += 1
        description = strip_html(product.get("body_html", ""))

        # Parse size: "50/19" or "48-21" -> lens=50, bridge=19
        lens_size = ""
        bridge_width = ""
        size_match = re.match(r"(\d+(?:\.\d+)?)\s*[/-]\s*(\d+(?:\.\d+)?)", groesse)
        if size_match:
            lens_size = size_match.group(1)
            bridge_width = size_match.group(2)

        # Determine model subfolder
        model_folder = sanitise_folder(f"ahlem-{model}")
        model_bilder_dir = BILDER_DIR / model_folder
        model_bilder_dir.mkdir(parents=True, exist_ok=True)

        # Get images
        main_img_url, gallery_urls = match_variant_image(product, colour)

        # Download main image
        main_img_rel = ""
        if main_img_url:
            fname = url_to_filename(main_img_url)
            local_path = model_bilder_dir / fname
            if download_image(main_img_url, local_path):
                main_img_rel = f"Hersteller/Ahlem/bilder/{model_folder}/{fname}"
                images_downloaded += 1

        # Download gallery images
        gallery_rels: list[str] = []
        for gurl in gallery_urls:
            fname = url_to_filename(gurl)
            local_path = model_bilder_dir / fname
            if download_image(gurl, local_path):
                gallery_rels.append(f"Hersteller/Ahlem/bilder/{model_folder}/{fname}")
                images_downloaded += 1

        # Update showroom CSV row
        row["Beschreibung"] = description
        row["Bild_URL"] = main_img_url or ""
        row["Bild_Lokal"] = main_img_rel

        # Add to Produktinformationen (one per unique model+colour)
        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            form = determine_form(product)
            produktinfo_rows.append({
                "Brand / Hersteller": "AHLEM",
                "Modellname": model,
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
                "Clip erhältlich (Ja / Nein)": "Nein",
                "Herstellungsland / Art (z.B. Schweiz / Handcrafted)": "France / Handcrafted",
                "Nachhaltigkeitsmerkmal (z.B. non-allergenic, ISO-zertifiziert etc.)": "22K Gold Electroplating, Hand-hammered, Hypoallergenic",
                "Preis (nicht ausfüllen)": preis,
            })

    # Write Produktinformationen CSV
    print(f"\n=== Writing Produktinformationen CSV ===")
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

    print(f"\n=== Results ===")
    print(f"  AHLEM rows matched:      {matched_count}/{len(ahlem_rows)}")
    print(f"  Unique model+colour:     {len(produktinfo_rows)}")
    print(f"  Images downloaded:        {images_downloaded}")
    print(f"  Unmatched models ({len(unmatched)}):  {sorted(unmatched)}")
    print(f"\n  Produktinformationen CSV: {OUTPUT_CSV}")
    print(f"  Images folder:            {BILDER_DIR}")
    print("  Done!")


if __name__ == "__main__":
    main()
