"""
Scrapes REIZ Germany product data from reiz.net (custom website).
Discovers products from series pages, fetches each product page for
color variants and images, then creates a Produktinformationen CSV.

Website: https://www.reiz.net  (Custom, no API)
Image pattern: https://www.reiz.net/files/products/{series}/{model}/_product/{model}-{variant}.jpg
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
BRAND_DIR = BASE_DIR / "Hersteller" / "Reiz"
BILDER_DIR = BRAND_DIR / "bilder"
OUTPUT_CSV = BRAND_DIR / "Produktinformationen_Reiz.csv"
SHOWROOM_OUTPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett_mit_Reiz.csv"
BASE_URL = "https://www.reiz.net"

BRAND_LINIE = "REIZ"

SERIES_PAGES = [
    "/de/produkte/optitektur",
    "/de/produkte/optitektur-structure",
    "/de/produkte/optitektur-crystal",
    "/de/produkte/optitektur-aquarell",
    "/de/produkte/al13",
]

HEADERS = {"User-Agent": "Mozilla/5.0", "Accept-Language": "de-CH,de;q=0.9"}


def _normalise(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", name).lower().strip()


def sanitise_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().lower().replace(" ", "-")


def sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def _fetch_html(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def discover_products() -> dict[str, dict]:
    """Scrape series pages to find all product links and images."""
    print("=== Phase 1: Discovering REIZ products ===")
    products: dict[str, dict] = {}

    SKIP_SLUGS = {"optitektur", "optitektur-structure", "optitektur-crystal",
                  "optitektur-aquarell", "al13", "eco", "produkte"}

    for series_path in SERIES_PAGES:
        url = BASE_URL + series_path
        series_name = series_path.split("/")[-1]
        print(f"  {series_name}...", end=" ", flush=True)
        try:
            html = _fetch_html(url)
        except Exception as e:
            print(f"SKIP ({e})")
            continue

        links = re.findall(
            r'href="(?:https://www\.reiz\.net)?(/de/produkte/([^/"]+))"', html
        )
        product_imgs = re.findall(
            r'src="(https://www\.reiz\.net/files/products/[^"]+/_product/[^"]+\.jpg)"', html
        )

        count = 0
        for href, slug in links:
            if slug in SKIP_SLUGS:
                continue
            if slug not in products:
                img = ""
                for pimg in product_imgs:
                    if f"/{slug}/" in pimg:
                        img = pimg
                        break
                products[slug] = {
                    "slug": slug,
                    "name": slug.replace("-", " ").title(),
                    "series": series_name,
                    "url": BASE_URL + href,
                    "thumb": img,
                    "variants": [],
                    "size": "",
                }
                count += 1
        print(f"{count} products")
        time.sleep(0.3)

    print(f"  Total unique products: {len(products)}")
    return products


def fetch_product_details(products: dict[str, dict]) -> dict[str, dict]:
    """Visit each product page to get color variants and size info."""
    print(f"\n=== Phase 2: Fetching details for {len(products)} products ===")

    for i, (slug, prod) in enumerate(products.items(), 1):
        print(f"  [{i}/{len(products)}] {prod['name']}...", end=" ", flush=True)
        try:
            html = _fetch_html(prod["url"])
        except Exception as e:
            print(f"SKIP ({e})")
            continue

        variant_links = re.findall(
            r'href="(?:https://www\.reiz\.net)?' + re.escape(f"/de/produkte/{slug}/variant/") + r'(\d+)"[^>]*>\s*([^<]+)',
            html,
        )
        variants = []
        for vid, vlabel in variant_links:
            vlabel = vlabel.strip()
            img_url = f"{BASE_URL}/files/products/{prod['series']}/{slug}/{slug}-{vid}.jpg"
            variants.append({"id": vid, "label": vlabel, "image": img_url})
        prod["variants"] = variants

        size_match = re.search(r"Gr[öo](?:ß|ss)e:\s*([\d]+-[\d]+)", html)
        if size_match:
            prod["size"] = size_match.group(1)

        print(f"{len(variants)} colors, size={prod['size'] or '?'}")
        time.sleep(0.2)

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
    except Exception:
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

    print(f"=== Phase 3: Matching & downloading ===")
    BILDER_DIR.mkdir(parents=True, exist_ok=True)

    for row in showroom_rows:
        if row.get("Linie") != BRAND_LINIE:
            continue

        model = row.get("Modell", "").strip()
        colour = row.get("Farbe", "").strip()
        material = row.get("Material", "").strip()
        groesse = row.get("Groesse", "").strip()
        preis = row.get("VK-Preis", "").strip()

        model_norm = _normalise(model)
        product = None
        for slug, prod in products.items():
            if _normalise(prod["name"]) == model_norm or slug == model_norm:
                product = prod
                break
        if not product:
            for slug, prod in products.items():
                if model_norm in _normalise(prod["name"]) or _normalise(prod["name"]) in model_norm:
                    product = prod
                    break

        if not product:
            unmatched.add(model)
            continue

        matched_count += 1
        series_desc = f"REIZ {product['series'].replace('-', ' ').title()} Kollektion"

        size_str = product.get("size", "") or groesse
        lens_size, bridge_width = "", ""
        size_match = re.match(r"(\d+)-(\d+)", size_str)
        if size_match:
            lens_size, bridge_width = size_match.group(1), size_match.group(2)

        colour_norm = _normalise(colour)
        matched_variant = None
        for v in product.get("variants", []):
            if colour_norm and colour_norm in _normalise(v["label"]):
                matched_variant = v
                break
        if not matched_variant and product.get("variants"):
            matched_variant = product["variants"][0]

        model_folder = sanitise_folder(f"reiz-{model}")
        model_bilder_dir = BILDER_DIR / model_folder
        model_bilder_dir.mkdir(parents=True, exist_ok=True)

        main_img_rel = ""
        main_img_url = matched_variant["image"] if matched_variant else (product.get("thumb") or "")
        if main_img_url:
            fname = main_img_url.split("/")[-1]
            local_path = model_bilder_dir / sanitise_filename(fname)
            if download_image(main_img_url, local_path):
                main_img_rel = f"Hersteller/Reiz/bilder/{model_folder}/{sanitise_filename(fname)}"
                images_downloaded += 1

        gallery_rels: list[str] = []
        for v in product.get("variants", []):
            if v == matched_variant:
                continue
            vimg = v["image"]
            fname = vimg.split("/")[-1]
            local_path = model_bilder_dir / sanitise_filename(fname)
            if download_image(vimg, local_path):
                gallery_rels.append(f"Hersteller/Reiz/bilder/{model_folder}/{sanitise_filename(fname)}")
                images_downloaded += 1

        row["Beschreibung"] = series_desc
        row["Bild_URL"] = main_img_url
        row["Bild_Lokal"] = main_img_rel

        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            produktinfo_rows.append({
                "Brand / Hersteller": "REIZ",
                "Modellname": model,
                "Kurzbeschreibung (ca. 80 - 100 Woerter)": series_desc,
                "Hauptbild (URL oder Bildname)": main_img_rel,
                "Galerie / weitere Bilder (URLs oder Bildnamen)": "|".join(gallery_rels),
                "Form": "",
                "Farbnummer / Farbbezeichnung": colour,
                "Material (Acetat, Metall, Titan, 3D etc.)": material or "Acetat",
                "Scheibengroesse (in mm)": lens_size,
                "Breite Nasensteg (in mm)": bridge_width,
                "Herstellungsland / Art": "Germany / Handcrafted",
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
