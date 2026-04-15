import csv
import os
import glob
import re
from urllib.parse import unquote, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HERSTELLER_DIR = os.path.join(BASE_DIR, "Hersteller")
MUSTER_DIR = os.path.join(BASE_DIR, "MusterCSV")

TEMPLATE_HEADERS = [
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

KEYWORD_TO_INDEX = [
    (["brand", "manufacturer"], 0),
    (["brand", "hersteller"], 0),
    (["model", "name"], 1),
    (["modellname"], 1),
    (["brief", "description"], 2),
    (["kurzbeschreibung"], 2),
    (["main", "image"], 3),
    (["hauptbild"], 3),
    (["gallery", "more", "images"], 4),
    (["galerie", "weitere", "bilder"], 4),
    (["form", "example"], 6),
    (["form", "panto"], 6),
    (["color", "number", "color", "name"], 7),
    (["farbnummer", "farbbezeichnung"], 7),
    (["color", "hex"], 8),
    (["farbe", "hex"], 8),
    (["material", "acetate"], 9),
    (["material", "acetat"], 9),
    (["glass", "size"], 10),
    (["scheibengr"], 10),
    (["frame", "width"], 11),
    (["fassungsbreite"], 11),
    (["overall", "size"], 12),
    (["gesamtgr"], 12),
    (["nose", "bridge"], 13),
    (["nasensteg"], 13),
    (["weight"], 14),
    (["gewicht"], 14),
    (["surface", "finishes"], 15),
    (["oberfl"], 15),
    (["scope", "delivery"], 16),
    (["lieferumfang"], 16),
    (["clip", "available"], 17),
    (["clip", "erh"], 17),
    (["country", "manufacture"], 18),
    (["herstellungsland"], 18),
    (["sustainability"], 19),
    (["nachhaltigkeitsmerkmal"], 19),
    (["purchase", "price"], 20),
    (["preis"], 20),
]

HINT_PHRASES = [
    "ideally, images should be collected",
    "the respective image names must be specified",
    "im besten fall werden die bilder",
    "angabe der jeweiligen bildnamen",
]

SOURCE_FILES = {
    "TheOtherGlasses": "Product_Information_For_Showroom_The_Other_Glasses_The_Origins_Collection_ - Product_Information_For_Showroom_The_Other_Glasses_The_Origins_Collection_.csv.csv",
    "Lesca": "lesca_showroom - lesca_showroom.csv.csv",
    "Kaleos": os.path.join("modelle", "RODUCT INFORMATION FOR SHOWROOM.xlsx - Hoja1.csv"),
    "Edwardson": os.path.join("modelle", "showroom optic am stauffacher.xls - Tabelle1.csv"),
    "Reiz": "REIZGERMANY - REIZGERMANY.csv.csv",
}

DISPLAY_NAMES = {
    "Ahlem": "Ahlem",
    "BartonPereira": "Barton Perreira",
    "Cuttler&Gross": "Cuttler & Gross",
    "DickMoby": "Dick Moby",
    "Ducloux": "Ducloux",
    "Edwardson": "Edwardson Eyewear",
    "GigiStudios": "Gigi Studios",
    "Götti": "Götti",
    "Kaleos": "Kaleos",
    "Lazare": "Lazare",
    "Lesca": "Lesca Lunetier",
    "Nylor": "Nylor",
    "Pontet": "Pontet",
    "Reiz": "Reiz Germany",
    "SuzyGlam": "Suzy Glam",
    "TheOtherGlasses": "The Other Glasses",
}


def is_hint_row(row_values):
    joined = " ".join(str(v) for v in row_values).lower()
    return any(phrase in joined for phrase in HINT_PHRASES)


EXACT_MATCH = {
    "form": 6,
}


def build_column_mapping(header_row):
    mapping = {}
    used_targets = set()
    for col_idx, col_name in enumerate(header_row):
        clean = col_name.strip().lower()
        clean = clean.replace("\r", "").replace("\n", " ")
        if clean in EXACT_MATCH and EXACT_MATCH[clean] not in used_targets:
            mapping[col_idx] = EXACT_MATCH[clean]
            used_targets.add(EXACT_MATCH[clean])
            continue
        for keywords, target_idx in KEYWORD_TO_INDEX:
            if target_idx in used_targets:
                continue
            if all(kw in clean for kw in keywords):
                mapping[col_idx] = target_idx
                used_targets.add(target_idx)
                break
    return mapping


def read_source_csv(filepath):
    rows = []
    try:
        with open(filepath, "r", encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            all_rows = list(reader)
    except UnicodeDecodeError:
        with open(filepath, "r", encoding="latin-1") as f:
            reader = csv.reader(f)
            all_rows = list(reader)

    if not all_rows:
        return [], {}

    header = all_rows[0]
    col_mapping = build_column_mapping(header)

    for row in all_rows[1:]:
        if is_hint_row(row):
            continue
        if all(not v.strip() for v in row):
            continue
        rows.append(row)

    return rows, col_mapping


def build_local_image_index(hersteller_dir):
    """Build a dict: normalized_stem -> relative_path for all images in bilder/."""
    bilder_dir = os.path.join(hersteller_dir, "bilder")
    index = {}
    if not os.path.isdir(bilder_dir):
        return index
    for root, dirs, files in os.walk(bilder_dir):
        for fname in files:
            ext = os.path.splitext(fname)[1].lower()
            if ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff"):
                full = os.path.join(root, fname)
                rel = os.path.relpath(full, BASE_DIR).replace("\\", "/")
                stem = os.path.splitext(fname)[0]
                norm = normalize_stem(stem)
                index[norm] = rel
    return index


def normalize_stem(s):
    """Normalize a filename stem for fuzzy matching."""
    s = unquote(s)
    s = s.lower()
    s = re.sub(r"[^a-z0-9]", "", s)
    return s


def extract_filename_from_url(url):
    """Extract the filename stem from a URL."""
    url = url.strip()
    if not url:
        return ""
    parsed = urlparse(url.split("?")[0])
    path = parsed.path
    fname = os.path.basename(path)
    stem = os.path.splitext(fname)[0]
    if stem.lower().endswith(".png"):
        stem = stem[:-4]
    return stem


def resolve_url_to_local(url, image_index):
    """Try to find a local image matching the URL. Return local path or empty string."""
    stem = extract_filename_from_url(url)
    if not stem:
        return ""
    norm = normalize_stem(stem)
    if norm in image_index:
        return image_index[norm]
    for key, path in image_index.items():
        if norm in key or key in norm:
            return path
    return ""


def resolve_image_field(value, image_index):
    """Resolve a single URL or pipe-separated list of URLs to local paths."""
    if not value.strip():
        return ""
    urls = re.split(r"[|\n]", value) if "|" in value or "\n" in value else [value]
    results = []
    for url in urls:
        url = url.strip()
        if not url:
            continue
        local = resolve_url_to_local(url, image_index)
        if local:
            results.append(local)
    return "|".join(results)


def find_images_by_prefix(prefix, image_index):
    """Find all local images whose normalized stem starts with the given prefix."""
    norm_prefix = normalize_stem(prefix)
    if not norm_prefix:
        return []
    matches = []
    for key, path in image_index.items():
        if key.startswith(norm_prefix):
            matches.append(path)
    matches.sort()
    return matches


def resolve_images_for_row(mapped_row, source_row, image_index, manufacturer):
    """Resolve image columns based on manufacturer-specific logic."""
    if not image_index:
        return

    if manufacturer == "Kaleos":
        article = source_row[0].strip() if source_row else ""
        if article:
            matches = find_images_by_prefix(article, image_index)
            if matches:
                mapped_row[3] = matches[0]
                mapped_row[4] = "|".join(matches[1:]) if len(matches) > 1 else ""
        return

    if manufacturer == "TheOtherGlasses":
        color_code = mapped_row[7].strip()
        if color_code:
            matches = find_images_by_prefix(color_code, image_index)
            if matches:
                mapped_row[3] = matches[0]
                mapped_row[4] = "|".join(matches[1:]) if len(matches) > 1 else ""
        return

    mapped_row[3] = resolve_image_field(mapped_row[3], image_index)
    mapped_row[4] = resolve_image_field(mapped_row[4], image_index)


def map_row(source_row, col_mapping, num_source_cols, image_index=None, manufacturer=None):
    output = [""] * len(TEMPLATE_HEADERS)
    for src_idx, tgt_idx in col_mapping.items():
        if src_idx < len(source_row):
            output[tgt_idx] = source_row[src_idx].strip()
    resolve_images_for_row(output, source_row, image_index, manufacturer)
    return output


def write_csv(filepath, rows):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(TEMPLATE_HEADERS)
        for row in rows:
            writer.writerow(row)


def main():
    all_dirs = sorted(os.listdir(HERSTELLER_DIR))
    all_mapped_rows = []
    total_products = 0

    for dirname in all_dirs:
        dirpath = os.path.join(HERSTELLER_DIR, dirname)
        if not os.path.isdir(dirpath):
            continue

        display_name = DISPLAY_NAMES.get(dirname, dirname)
        safe_name = dirname.replace("&", "_").replace(" ", "_")
        output_path = os.path.join(dirpath, f"Produktinformationen_{safe_name}.csv")

        if dirname in SOURCE_FILES:
            source_path = os.path.join(dirpath, SOURCE_FILES[dirname])
            if os.path.exists(source_path):
                image_index = build_local_image_index(dirpath)
                source_rows, col_mapping = read_source_csv(source_path)
                mapped = []
                img_found = 0
                for row in source_rows:
                    m = map_row(row, col_mapping, len(row), image_index, dirname)
                    if not m[0].strip():
                        m[0] = display_name
                    if m[3]:
                        img_found += 1
                    mapped.append(m)
                write_csv(output_path, mapped)
                all_mapped_rows.extend(mapped)
                total_products += len(mapped)
                print(f"[OK] {display_name}: {len(mapped)} Produkte, {img_found} mit lokalen Bildern -> {output_path}")
            else:
                placeholder = [[""] * len(TEMPLATE_HEADERS)]
                placeholder[0][0] = display_name
                write_csv(output_path, placeholder)
                all_mapped_rows.extend(placeholder)
                total_products += 1
                print(f"[LEER] {display_name}: Quelldatei nicht gefunden -> Platzhalter-Zeile")
        else:
            placeholder = [[""] * len(TEMPLATE_HEADERS)]
            placeholder[0][0] = display_name
            write_csv(output_path, placeholder)
            all_mapped_rows.extend(placeholder)
            total_products += 1
            print(f"[LEER] {display_name}: Keine Daten vorhanden -> Platzhalter-Zeile")

    placeholder_rows = [r for r in all_mapped_rows if not r[1].strip()]
    data_rows = [r for r in all_mapped_rows if r[1].strip()]
    sorted_rows = placeholder_rows + data_rows

    gesamt_path = os.path.join(MUSTER_DIR, "Alle_Produktinformationen.csv")
    write_csv(gesamt_path, sorted_rows)
    print(f"\n=== GESAMT: {total_products} Produkte in {gesamt_path} ===")
    print(f"    {len(placeholder_rows)} Hersteller ohne Daten (oben), {len(data_rows)} Produkte mit Daten")


if __name__ == "__main__":
    main()
