"""
Scrapes KALEOS product images from kaleoscollection.com and creates a
Produktinformationen CSV in the same format as the showroom expects.
Also downloads all product images into organised subfolders.

Uses the Kaleos brand CSV (Hersteller/Kaleos/modelle/kaleos.csv) as the
source of reference numbers, descriptions, and product details.
Images are fetched from:
  https://kaleoscollection.com/fotos/monturas/{REF}/originals/{REF}-{N}.jpg

Note: The Kaleos website (kaleoscollection.com) requires a country selection
before showing product pages, so web-scraping of descriptions is not feasible.
Descriptions come from the local Kaleos brand CSV (already in German).
"""

import csv
import os
import re
import time
import unicodedata
import urllib.request
from pathlib import Path

BASE_DIR = Path(r"C:\Users\maxst\Desktop\OptikAmStauffacher")
CSV_INPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett - Showroom_Komplett.csv.csv"
KALEOS_CSV = BASE_DIR / "Hersteller" / "Kaleos" / "modelle" / "kaleos.csv"
KALEOS_DIR = BASE_DIR / "Hersteller" / "Kaleos"
BILDER_DIR = KALEOS_DIR / "bilder"
OUTPUT_CSV = KALEOS_DIR / "Produktinformationen_Kaleos.csv"
SHOWROOM_OUTPUT = BASE_DIR / "CSV" / "Merge" / "Showroom_Komplett_mit_Kaleos.csv"
IMAGE_URL = "https://kaleoscollection.com/fotos/monturas/{ref}/originals/{ref}-{n}.jpg"
MAX_IMAGES_PER_VARIANT = 3


def _normalise(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", name).lower().strip()


def sanitise_folder(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip().lower().replace(" ", "-")


def sanitise_filename(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def find_col(headers: list[str], fragment: str) -> str | None:
    frag_lower = fragment.lower()
    for h in headers:
        if frag_lower in h.lower():
            return h
    return None


def read_kaleos_csv() -> tuple[list[dict], dict[str, str]]:
    """Read the brand-specific Kaleos CSV with all product details."""
    with open(KALEOS_CSV, encoding="mac_roman") as f:
        reader = csv.DictReader(f, delimiter=";")
        headers = list(reader.fieldnames or [])
        col_map = {
            "ref": headers[0],
            "brand": find_col(headers, "Brand") or headers[1],
            "model": find_col(headers, "Model Name") or headers[2],
            "description": find_col(headers, "Brief description") or headers[3],
            "form": find_col(headers, "Form") or headers[7],
            "color_num": find_col(headers, "Color number") or headers[8],
            "color_name": find_col(headers, "Color (please") or find_col(headers, "HEX") or headers[9],
            "material": find_col(headers, "Material") or headers[10],
            "glass_size": find_col(headers, "Glass size") or headers[11],
            "nose_bridge": find_col(headers, "nose bridge") or headers[14],
            "surface": find_col(headers, "Surface") or headers[16],
            "delivery": find_col(headers, "Scope of delivery") or headers[17],
            "clip": find_col(headers, "Clip") or headers[18],
            "country": find_col(headers, "Country of manufacture") or headers[19],
            "sustainability": find_col(headers, "Sustainability") or headers[20],
            "price": find_col(headers, "Purchase price") or headers[21],
        }
        rows: list[dict] = []
        for row in reader:
            ref = (row.get(col_map["ref"]) or "").strip()
            model = (row.get(col_map["model"]) or "").strip()
            if ref and model:
                rows.append(row)
    return rows, col_map


def build_kaleos_index(
    rows: list[dict], col: dict[str, str]
) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """
    Build two indices:
    - exact_index: (model_lower, color_num) -> CSV row  (for showroom matching)
    - model_index: model_lower -> [CSV rows]             (for Produktinformationen)
    """
    exact_index: dict[str, dict] = {}
    model_index: dict[str, list[dict]] = {}

    for row in rows:
        model = (row.get(col["model"]) or "").strip()
        color_num = (row.get(col["color_num"]) or "").strip()
        model_lower = _normalise(model)

        key = f"{model_lower}|{color_num}"
        if key not in exact_index:
            exact_index[key] = row

        model_index.setdefault(model_lower, []).append(row)

    return exact_index, model_index


def match_showroom_to_csv(
    showroom_model: str, showroom_farbe: str, exact_index: dict[str, dict],
    model_index: dict[str, list[dict]]
) -> dict | None:
    model_norm = _normalise(showroom_model)
    farbe = showroom_farbe.strip()

    key = f"{model_norm}|{farbe}"
    if key in exact_index:
        return exact_index[key]

    # Try without SUN/Pola/L/M suffixes
    cleaned = model_norm
    for suffix in (" sun", " pola", " photocromic", " photochromic"):
        cleaned = cleaned.replace(suffix, "")
    cleaned = re.sub(r"\s+[lm]$", "", cleaned).strip()
    key2 = f"{cleaned}|{farbe}"
    if key2 in exact_index:
        return exact_index[key2]

    # Fuzzy: find by model name only (take first matching color)
    for idx_model in (model_norm, cleaned):
        if idx_model in model_index:
            variants = model_index[idx_model]
            for v in variants:
                if (v.get("_col_color_num") or "").strip() == farbe:
                    return v
            return variants[0] if variants else None

    # Substring matching
    for idx_model, variants in model_index.items():
        if len(cleaned) >= 4 and (cleaned in idx_model or idx_model in cleaned):
            for v in variants:
                if (v.get("_col_color_num") or "").strip() == farbe:
                    return v
            return variants[0] if variants else None

    return None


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
        print(f"    WARN download: {e}")
        return False


def probe_image(url: str) -> bool:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except Exception:
        return False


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


def map_surface(raw: str) -> str:
    raw_upper = raw.strip().upper()
    if raw_upper == "MATT":
        return "Matt"
    if raw_upper == "GLOSS":
        return "Hochglanz"
    return raw.strip()


def main():
    print("=== Reading Kaleos brand CSV ===")
    kaleos_rows, col = read_kaleos_csv()
    print(f"  {len(kaleos_rows)} entries\n")

    # Inject helper column name for color_num lookups
    for row in kaleos_rows:
        row["_col_color_num"] = (row.get(col["color_num"]) or "").strip()

    exact_index, model_index = build_kaleos_index(kaleos_rows, col)
    print(f"  Exact index: {len(exact_index)} entries")
    print(f"  Model index: {len(model_index)} models\n")

    # --- Read Showroom CSV ---
    print("=== Reading Showroom CSV ===")
    showroom_rows: list[dict] = []
    with open(CSV_INPUT, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        showroom_fieldnames = list(reader.fieldnames)
        for row in reader:
            showroom_rows.append(row)

    kaleos_showroom = [r for r in showroom_rows if r.get("Linie") == "Kaleos"]
    print(f"  Total rows: {len(showroom_rows)}, Kaleos: {len(kaleos_showroom)}\n")

    # --- Download images for ALL entries in Kaleos CSV ---
    print("=== Downloading images for all Kaleos CSV entries ===")
    BILDER_DIR.mkdir(parents=True, exist_ok=True)
    images_downloaded = 0
    download_errors = 0

    ref_to_images: dict[str, list[str]] = {}

    unique_refs = []
    seen_refs = set()
    for row in kaleos_rows:
        ref = (row.get(col["ref"]) or "").strip()
        if ref and ref not in seen_refs:
            seen_refs.add(ref)
            unique_refs.append((ref, (row.get(col["model"]) or "").strip()))

    print(f"  {len(unique_refs)} unique references to download\n")

    for idx, (ref, model_name) in enumerate(unique_refs):
        model_folder = sanitise_folder(f"kaleos-{model_name}")
        model_bilder_dir = BILDER_DIR / model_folder
        model_bilder_dir.mkdir(parents=True, exist_ok=True)

        local_paths: list[str] = []
        for n in range(1, MAX_IMAGES_PER_VARIANT + 1):
            url = IMAGE_URL.format(ref=ref, n=n)
            fname = f"{ref}-{n}.jpg"
            local_path = model_bilder_dir / fname

            if local_path.exists():
                rel = f"Hersteller/Kaleos/bilder/{model_folder}/{fname}"
                local_paths.append(rel)
                continue

            if not probe_image(url):
                break

            if download_image(url, local_path):
                rel = f"Hersteller/Kaleos/bilder/{model_folder}/{fname}"
                local_paths.append(rel)
                images_downloaded += 1
            else:
                download_errors += 1

        ref_to_images[ref] = local_paths

        if (idx + 1) % 20 == 0 or idx == len(unique_refs) - 1:
            print(f"  Progress: {idx + 1}/{len(unique_refs)} refs, {images_downloaded} images downloaded")

        time.sleep(0.15)

    print(f"\n  Total images downloaded: {images_downloaded}")
    print(f"  Download errors: {download_errors}\n")

    # --- Prepare extra columns for showroom CSV ---
    for row in showroom_rows:
        row["Beschreibung"] = ""
        row["Bild_URL"] = ""
        row["Bild_Lokal"] = ""

    # --- Process Showroom Kaleos rows ---
    print("=== Matching Showroom rows ===")
    matched_count = 0
    unmatched: set[str] = set()

    for row in showroom_rows:
        if row.get("Linie") != "Kaleos":
            continue

        model = row.get("Modell", "").strip()
        farbe = row.get("Farbe", "").strip()

        csv_match = match_showroom_to_csv(model, farbe, exact_index, model_index)
        if not csv_match:
            unmatched.add(model)
            continue

        matched_count += 1
        ref = (csv_match.get(col["ref"]) or "").strip()
        description = (csv_match.get(col["description"]) or "").strip()
        if description in ("#REF!", "#BEZUG!"):
            description = ""

        images = ref_to_images.get(ref, [])
        main_img_url = IMAGE_URL.format(ref=ref, n=1) if ref else ""
        main_img_local = images[0] if images else ""

        row["Beschreibung"] = description
        row["Bild_URL"] = main_img_url
        row["Bild_Lokal"] = main_img_local

    print(f"  Matched: {matched_count}/{len(kaleos_showroom)}")
    print(f"  Unmatched models ({len(unmatched)}): {sorted(unmatched)}\n")

    # --- Build Produktinformationen CSV (one row per unique ref in Kaleos CSV) ---
    print("=== Building Produktinformationen CSV ===")
    produktinfo_rows: list[dict] = []
    seen_combos: set[str] = set()

    for row in kaleos_rows:
        ref = (row.get(col["ref"]) or "").strip()
        model = (row.get(col["model"]) or "").strip()
        color_num = (row.get(col["color_num"]) or "").strip()
        color_name = (row.get(col["color_name"]) or "").strip()
        description = (row.get(col["description"]) or "").strip()
        form = (row.get(col["form"]) or "").strip()
        material = (row.get(col["material"]) or "").strip()
        glass_size = (row.get(col["glass_size"]) or "").strip()
        nose_bridge = (row.get(col["nose_bridge"]) or "").strip()
        surface = (row.get(col["surface"]) or "").strip()
        delivery = (row.get(col["delivery"]) or "").strip()
        clip = (row.get(col["clip"]) or "").strip()
        country = (row.get(col["country"]) or "").strip()
        sustainability = (row.get(col["sustainability"]) or "").strip()
        price = (row.get(col["price"]) or "").strip()

        if description in ("#REF!", "#BEZUG!"):
            description = ""

        combo_key = f"{model}|{color_num}"
        if combo_key in seen_combos:
            continue
        seen_combos.add(combo_key)

        images = ref_to_images.get(ref, [])
        main_img = images[0] if images else ""
        gallery = "|".join(images[1:]) if len(images) > 1 else ""

        farb_bez = f"COL {color_num} {color_name}".strip() if color_num else color_name

        produktinfo_rows.append({
            "Brand / Hersteller": "KALEOS",
            "Modellname": model,
            "Kurzbeschreibung (ca. 80 - 100 Wörter)": description,
            "Hauptbild (URL oder Bildname)": main_img,
            "Galerie / weitere Bilder (URLs oder Bildnamen)": gallery,
            "Hinweis: Querformat, min. Auflösung: 72dpi; 1920 x 1280px; Alternativ Quadratisch": "",
            "Form": form,
            "Farbnummer / Farbbezeichnung": farb_bez,
            "Farbe (Bitte Angabe in HEX zB #000000 für Schwarz)": "",
            "Material (Acetat, Metall, Titan, 3D etc.)": material,
            "Scheibengrösse (in mm)": glass_size,
            "Fassungsbreite (gesamt, in mm)": "",
            "Gesamtgrösse (S/M/L/XL)": "",
            "Breite Nasensteg (in mm)": nose_bridge,
            "Gewicht (in g)": "",
            "Oberflächenveredelungen (matt, hochglanz, gebürstet, galvanisch 14, 18, oder 24K Gold etc.)": map_surface(surface),
            "Lieferumfang (z. B. Etui, Microfasertuch, Zubehör)": delivery.title() if delivery else "Etui, Mikrofasertuch",
            "Clip erhältlich (Ja / Nein)": "Nein" if clip.upper() == "NO" else ("Ja" if clip.upper() == "YES" else clip),
            "Herstellungsland / Art (z.B. Schweiz / Handcrafted)": f"{country} / Handcrafted" if country else "Barcelona / Handcrafted",
            "Nachhaltigkeitsmerkmal (z.B. non-allergenic, ISO-zertifiziert etc.)": sustainability if sustainability else "ISO-zertifiziert",
            "Preis (nicht ausfüllen)": price,
        })

    # --- Write Produktinformationen CSV ---
    print(f"\n=== Writing Produktinformationen CSV ===")
    with open(OUTPUT_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PRODUKTINFO_HEADER)
        writer.writeheader()
        writer.writerows(produktinfo_rows)
    print(f"  {len(produktinfo_rows)} entries -> {OUTPUT_CSV}")

    # --- Write updated Showroom CSV ---
    new_fieldnames = showroom_fieldnames + ["Beschreibung", "Bild_URL", "Bild_Lokal"]
    with open(SHOWROOM_OUTPUT, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=new_fieldnames)
        writer.writeheader()
        writer.writerows(showroom_rows)
    print(f"  Showroom CSV -> {SHOWROOM_OUTPUT}")

    print(f"\n=== Results ===")
    print(f"  Kaleos CSV entries:          {len(kaleos_rows)}")
    print(f"  Unique refs downloaded:      {len(unique_refs)}")
    print(f"  Images downloaded:           {images_downloaded}")
    print(f"  Showroom rows matched:       {matched_count}/{len(kaleos_showroom)}")
    print(f"  Unique model+colour (CSV):   {len(produktinfo_rows)}")
    print(f"  Unmatched showroom ({len(unmatched)}):  {sorted(unmatched)}")
    print(f"\n  Produktinformationen CSV:    {OUTPUT_CSV}")
    print(f"  Images folder:               {BILDER_DIR}")
    print("  Done!")


if __name__ == "__main__":
    main()
