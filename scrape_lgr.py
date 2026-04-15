"""
Scrapes L.G.R product data from WooCommerce API and creates a Produktinformationen CSV.
Also downloads all product images.

Website: https://www.lgrworld.com  (WooCommerce)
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
BRAND_DIR = BASE_DIR / "Hersteller" / "LGR"
BILDER_DIR = BRAND_DIR / "bilder"
OUTPUT_CSV = BRAND_DIR / "Produktinformationen_LGR.csv"
SHOWROOM_OUTPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett_mit_LGR.csv"
API_URL = "https://www.lgrworld.com/wp-json/wc/store/v1/products?per_page=100&page={}"

BRAND_LINIE = "L.G.R"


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
    name = name.replace("-", " ")
    return re.sub(r"\s+", " ", name).lower().strip()


def sanitise_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().lower().replace(" ", "-")


def sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def url_to_filename(url: str) -> str:
    name = url.split("/")[-1].split("?")[0]
    return sanitise_filename(name)


def fetch_all_products() -> list[dict]:
    print("=== Fetching L.G.R products from WooCommerce API ===")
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
            products = json.loads(resp.read().decode("utf-8"))
        if not products:
            break
        all_products.extend(products)
        print(f"    -> {len(products)} products")
        page += 1
        time.sleep(0.3)
    print(f"  Total: {len(all_products)} products\n")
    return all_products


def _extract_woo_attribute(product: dict, attr_name: str) -> str:
    for attr in product.get("attributes", []):
        if attr.get("name", "").lower() == attr_name.lower():
            terms = attr.get("terms", [])
            return ", ".join(t.get("name", "") for t in terms)
    return ""


# Aliase: Master-CSV-Modellname -> Basis-Modell + evtl. Typ-Override
# base = Wortstamm, der im Woo-Slug erscheint (alles mit '-' verbunden)
# wanted = "sun" | "opt" | None (None = aus Modellname ableiten)
MASTER_TO_WOO_ALIASES: dict[str, tuple[str, str | None]] = {
    "l.g.r x mara de la orden": ("mara", None),
    "norton sun": ("norton", "sun"),
    "raffaello sun": ("raffaello", "sun"),
    "raffaello ii": ("raffaello-ii", "opt"),
    "reunion": ("reunion", "opt"),
    "reunion sun": ("reunion", "sun"),
    "reunion clip": ("clip-on-for-reunion", None),
    "reunion flap sun": ("reunion-flap", "sun"),
    "reunion sun flap": ("reunion-flap", "sun"),
}


def _category_type(product: dict) -> str | None:
    cats = [c.get("name", "").lower() for c in product.get("categories", [])]
    if any("occhiali da sole" in c for c in cats):
        return "sun"
    if any("occhiali da vista" in c for c in cats):
        return "opt"
    return None


def _slug_tokens(slug: str) -> list[str]:
    return [t for t in re.split(r"[-_]+", slug.lower()) if t]


def _colour_tokens(colour: str) -> list[str]:
    # "01D  Black Crystal Gold" -> ['01d', 'black', 'crystal', 'gold']
    # zusätzlich ersetze deutsche Umlaute / Müll
    c = colour.lower().replace("�", "")
    c = re.sub(r"[^a-z0-9\s]+", " ", c)
    parts = [p for p in c.split() if p and p not in {"the", "de", "la"}]
    return parts


def _base_matches_slug(base: str, slug: str) -> bool:
    """Prüft ob base als Präfix der Slug-Token steht (Wort-genau)."""
    slug_low = slug.lower()
    base_low = base.lower().strip("-")
    if not slug_low.startswith(base_low):
        return False
    nxt = slug_low[len(base_low):]
    return nxt == "" or nxt.startswith("-")


def match_product(model: str, colour: str, products: list[dict]) -> dict | None:
    model_low = model.lower().strip()

    # Alias auflösen
    alias = MASTER_TO_WOO_ALIASES.get(model_low)
    if alias:
        base, wanted = alias
    else:
        # Modellnamen normalisieren: " sun" / " ii" behalten wir, aber ableitbar:
        base = re.sub(r"[^a-z0-9]+", "-", model_low).strip("-")
        wanted = "sun" if re.search(r"\bsun\b", model_low) else None
        # Strip "-sun" am Ende, da Woo-Slugs kein "-sun" haben (Sun = Kategorie)
        if base.endswith("-sun"):
            base = base[:-4]

    col_tokens = _colour_tokens(colour)
    candidates: list[tuple[float, dict]] = []

    for product in products:
        slug = product.get("slug", "") or ""
        if not slug:
            continue
        if not _base_matches_slug(base, slug):
            continue

        ptype = _category_type(product)
        # Typ-Filter
        if wanted and ptype and ptype != wanted:
            # bei Opt-Modellen dürfen wir Sun nicht nehmen und umgekehrt
            continue

        # Exclude Varianten-Modelle (z. B. "Reunion Explorer" wenn Base=Reunion)
        slug_rest = slug[len(base):].lstrip("-")
        first_token = slug_rest.split("-", 1)[0] if slug_rest else ""
        # wenn base="reunion" und slug-rest startet mit "explorer"/"bold"/"metal"/"ii" -> andere Modellreihe
        variant_blacklist = {"explorer", "bold", "metal", "ii", "carnet", "superleggero", "flap"} if base not in {
            "reunion-flap", "reunion-bold", "reunion-explorer", "reunion-metal-explorer",
            "asmara-ii", "raffaello-ii", "dancalia-ii", "luanda-ii",
        } else set()
        # Für base="raffaello" soll "raffaello-ii-*" NICHT matchen
        if first_token in variant_blacklist:
            continue

        score = 10.0  # Basis-Match
        # Color-Tokens zählen
        slug_tokens = set(_slug_tokens(slug))
        hits = sum(1 for t in col_tokens if t in slug_tokens)
        score += hits * 5
        if col_tokens:
            score += 3 * hits / max(len(col_tokens), 1)

        # Kategoriebonus für passenden Typ
        if wanted and ptype == wanted:
            score += 20

        candidates.append((score, product))

    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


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
    print(f"  Products fetched: {len(products)}\n")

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

        product = match_product(model, colour, products)
        if not product:
            unmatched.add(model)
            continue

        matched_count += 1
        description = strip_html(product.get("description", "")) or strip_html(product.get("short_description", ""))

        woo_material = _extract_woo_attribute(product, "Materiale")
        woo_form = _extract_woo_attribute(product, "Forma")

        lens_size, bridge_width = "", ""
        size_match = re.match(r"(\d+(?:\.\d+)?)\s*[/-]\s*(\d+(?:\.\d+)?)", groesse)
        if size_match:
            lens_size, bridge_width = size_match.group(1), size_match.group(2)

        model_folder = sanitise_folder(f"lgr-{model}")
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
                main_img_rel = f"Hersteller/LGR/bilder/{model_folder}/{fname}"
                images_downloaded += 1

        gallery_rels: list[str] = []
        for gurl in gallery_urls:
            fname = url_to_filename(gurl)
            local_path = model_bilder_dir / fname
            if download_image(gurl, local_path):
                gallery_rels.append(f"Hersteller/LGR/bilder/{model_folder}/{fname}")
                images_downloaded += 1

        row["Beschreibung"] = description
        row["Bild_URL"] = main_img_url or ""
        row["Bild_Lokal"] = main_img_rel

        combo_key = f"{model}|{colour}"
        if combo_key not in seen_combos:
            seen_combos.add(combo_key)
            produktinfo_rows.append({
                "Brand / Hersteller": "L.G.R",
                "Modellname": product.get("name", "").strip() or model,
                "Kurzbeschreibung (ca. 80 - 100 Woerter)": description,
                "Hauptbild (URL oder Bildname)": main_img_rel,
                "Galerie / weitere Bilder (URLs oder Bildnamen)": "|".join(gallery_rels),
                "Form": woo_form,
                "Farbnummer / Farbbezeichnung": colour,
                "Material (Acetat, Metall, Titan, 3D etc.)": woo_material or material,
                "Scheibengroesse (in mm)": lens_size,
                "Breite Nasensteg (in mm)": bridge_width,
                "Herstellungsland / Art": "Italy / Handcrafted",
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
    print(f"  Unmatched ({len(unmatched)}): {sorted(unmatched)}")
    print("  Done!")


if __name__ == "__main__":
    main()
