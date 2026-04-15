#!/usr/bin/env python3
"""
Import Lesca product images and info into the showroom catalog.

Analog zu import_ahlem.py / import_dickmoby.py, aber rein CSV-basiert:

1. Liest Hersteller/Lesca/Produktinformationen_Lesca.csv
2. Gruppiert Zeilen pro Modellname (eine Zeile = eine Farbvariante)
3. Kopiert referenzierte Bilder aus Hersteller/Lesca/bilder/... nach
   dist/showroom/assets/lesca/<slug>/
4. Baut Paragraphs (Beschreibung, Material, Form, Grösse, Farben,
   Herstellung, Preis, Typ) und imageLabels (Farbnummer) pro Eintrag
5. Aktualisiert bestehende Lesca-Einträge in catalog.json oder legt neue
   an. Einträge ohne gefundene Bilder werden entfernt.
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import sys
import unicodedata
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "dist" / "showroom" / "catalog.json"
CSV_PATH = ROOT / "Hersteller" / "Lesca" / "Produktinformationen_Lesca.csv"
IMAGES_SRC = ROOT / "Hersteller" / "Lesca" / "bilder"
ASSETS_DIR = ROOT / "dist" / "showroom" / "assets" / "lesca"

BRAND_SLUG = "lesca"
BRAND_DISPLAY = "Lesca"


# ---------------------------------------------------------------------------
# HTML / Shortcode stripping
# ---------------------------------------------------------------------------
class _Strip(HTMLParser):
    def __init__(self):
        super().__init__()
        self._parts: list[str] = []

    def handle_data(self, d):
        self._parts.append(d)

    def get_text(self):
        return " ".join(self._parts)


_VC_SHORTCODE_RE = re.compile(r"\[/?vc_[^\]]*\]", re.IGNORECASE)
_BASE64_BLOB_RE = re.compile(r"[A-Za-z0-9+/=%]{200,}")
_ENTITY_WORD_RE = re.compile(r"&#\d+;")


def clean_description(raw: str) -> str:
    if not raw:
        return ""
    s = raw
    # Visual-Composer-Shortcodes entfernen
    s = _VC_SHORTCODE_RE.sub(" ", s)
    # Grosse Base64-/URL-encoded Blobs (vc_raw_html) entfernen
    s = _BASE64_BLOB_RE.sub(" ", s)
    # HTML entities wie &#8211; (–)
    s = s.replace("&#8211;", "-").replace("&#8217;", "'")
    s = _ENTITY_WORD_RE.sub(" ", s)
    # HTML strippen
    parser = _Strip()
    try:
        parser.feed(s)
        s = parser.get_text()
    except Exception:
        pass
    # französische Guillemets/Whitespace normalisieren
    s = s.replace("« »", " ").replace("»", " ").replace("«", " ")
    s = re.sub(r"\s+", " ", s).strip()
    # trailing artefact aus alter CSV
    if s.endswith(")]"):
        s = s[:-2].strip()
    return s


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


def unique_ordered(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        if it and it not in seen:
            seen.add(it)
            out.append(it)
    return out


def find_col(headers: list[str], *fragments: str) -> str | None:
    for frag in fragments:
        fl = frag.lower()
        for h in headers:
            if fl in h.lower():
                return h
    return None


def parse_image_list(raw: str) -> list[str]:
    """Pipe-getrennte Liste lokaler Bildpfade."""
    if not raw:
        return []
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    return parts


def _decode_entities(s: str) -> str:
    return (
        s.replace("&#8211;", "-")
         .replace("&#8217;", "'")
         .replace("&#8220;", '"')
         .replace("&#8221;", '"')
         .replace("&amp;", "&")
    )


def _model_key(model: str) -> str:
    """Split off a trailing color-description (after ' | ') to group variants."""
    model = _decode_entities(model)
    return model.split(" | ", 1)[0].strip(" -")


# ---------------------------------------------------------------------------
# Color code from filename (übernommen/angepasst aus import_lesca_csv.py)
# ---------------------------------------------------------------------------
FILENAME_PREFIX_OVERRIDES: dict[str, list[str]] = {
    "KLAR": ["NH_KLAR-", "KLAR-"],
    "VOD.K": ["VODK-", "VOD-K-"],
    "MOSE REEDITION": ["MOSE-REEDITION-", "MOSE-"],
    "TORO XL": ["TORO-XL-", "TOROXL-"],
    "CROWN XL LIMITED EDITION": ["CROWN-XL-"],
    "DECA LIMITED EDITION": ["DECA-"],
    "TUPAC": ["TUPAC-V2-", "TUPAC-"],
    "CUBA": ["CUBA-XL-", "CUBA-"],
    "GASTON XL": ["GASTON-XL-", "GASTON-"],
    "ICON XL": ["ICON-XL-", "ICON-"],
    "PUNO XL": ["PUNO-XL-", "PUNO-"],
}


def _norm_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def extract_color_code(filename: str, model_title: str) -> str:
    stem = Path(filename).stem.upper()
    model_up = model_title.upper()

    candidates = list(FILENAME_PREFIX_OVERRIDES.get(model_up, []))
    default = model_up.replace(" ", "-") + "-"
    if default not in candidates:
        candidates.append(default)
    no_hyph = model_up.replace(" ", "").replace("-", "") + "-"
    if no_hyph not in candidates:
        candidates.append(no_hyph)

    remaining = None
    for prefix in candidates:
        if stem.startswith(prefix):
            remaining = stem[len(prefix):]
            break

    if not remaining:
        return ""
    if remaining.startswith(("F-", "S-")):
        return ""
    for sep in ("-F-", "-S-"):
        if sep in remaining:
            remaining = remaining.split(sep, 1)[0]
            break
    return remaining.strip("-") if remaining else ""


# ---------------------------------------------------------------------------
# Typ-Erkennung aus Dateinamen (-F- = Korrektur, -S- = Sonne)
# ---------------------------------------------------------------------------
def detect_type(filenames: list[str]) -> str:
    sun = opt = 0
    for fn in filenames:
        up = fn.upper()
        if "-S-" in up or "_S_" in up:
            sun += 1
        if "-F-" in up or "_F_" in up:
            opt += 1
    if sun > 0 and opt == 0:
        return "Sonne"
    if opt > 0 and sun == 0:
        return "Korrektur"
    if sun > opt:
        return "Sonne"
    return "Korrektur"


# ---------------------------------------------------------------------------
# Image copy
# ---------------------------------------------------------------------------
def copy_images(
    local_paths: list[str],
    asset_dir: Path,
) -> tuple[list[str], list[str]]:
    """Kopiert die referenzierten Bilder in asset_dir.

    Returns (catalog_paths, copied_filenames).
    """
    if asset_dir.exists():
        shutil.rmtree(asset_dir)
    asset_dir.mkdir(parents=True, exist_ok=True)

    catalog_paths: list[str] = []
    filenames: list[str] = []
    for rel in local_paths:
        rel_clean = rel.replace("\\", "/").lstrip("./")
        src = (ROOT / rel_clean).resolve()
        if not src.is_file():
            # Fallback: vielleicht wurde nur der Dateiname angegeben
            guess = IMAGES_SRC.rglob(Path(rel_clean).name)
            first = next(guess, None)
            if first is None:
                print(f"  WARN: Bild nicht gefunden: {rel_clean}")
                continue
            src = first
        fname = src.name
        dest = asset_dir / fname
        try:
            shutil.copyfile(src, dest)
        except Exception as e:
            print(f"  WARN copy failed {src} -> {dest}: {e}")
            continue
        catalog_paths.append(f"assets/{BRAND_SLUG}/{asset_dir.name}/{fname}")
        filenames.append(fname)
    return catalog_paths, filenames


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    if not CSV_PATH.is_file():
        raise SystemExit(f"CSV not found: {CSV_PATH}")
    if not CATALOG_PATH.is_file():
        raise SystemExit(f"catalog.json not found: {CATALOG_PATH}")

    with open(CSV_PATH, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        col = {
            "brand": find_col(headers, "Brand", "Hersteller") or headers[0],
            "model": find_col(headers, "Modellname", "Model Name") or headers[1],
            "desc": find_col(headers, "Kurzbeschreibung", "Brief description") or headers[2],
            "main": find_col(headers, "Hauptbild", "Main image") or headers[3],
            "gallery": find_col(headers, "Galerie", "Gallery") or headers[4],
            "form": find_col(headers, "Form"),
            "color": find_col(headers, "Farbnummer", "Farbbezeichnung", "Color"),
            "material": find_col(headers, "Material"),
            "size": find_col(headers, "Scheibengroesse", "Scheibengrösse", "Glass size"),
            "bridge": find_col(headers, "Nasensteg", "nose bridge"),
            "country": find_col(headers, "Herstellungsland", "Country"),
            "price": find_col(headers, "Preis", "Purchase price"),
        }
        rows = [r for r in reader if (r.get(col["model"]) or "").strip()]

    print(f"Read {len(rows)} data rows from {CSV_PATH.name}")

    # Gruppieren nach Grundmodellname (vor ' | ')
    grouped: dict[str, list[dict]] = defaultdict(list)
    canonical: dict[str, str] = {}
    for r in rows:
        model_full = (r.get(col["model"]) or "").strip()
        key = _model_key(model_full).lower()
        grouped[key].append(r)
        if key not in canonical:
            canonical[key] = _model_key(model_full)

    print(f"Found {len(grouped)} unique models\n")

    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    slug_to_item: dict[str, dict] = {}
    for item in catalog.get("items", []):
        if item.get("brandSlug") == BRAND_SLUG:
            slug_to_item[item["slug"]] = item

    updated = created = removed = 0
    img_count = 0
    to_remove_slugs: list[str] = []
    processed_slugs: set[str] = set()

    def _val(row: dict, key: str) -> str:
        cn = col.get(key) or ""
        if not cn:
            return ""
        return (row.get(cn) or "").strip()

    for model_lower, variants in sorted(grouped.items()):
        model_display = canonical[model_lower]
        slug = f"{BRAND_SLUG}-{slugify(model_display)}"

        main_imgs = unique_ordered([_val(v, "main") for v in variants])
        gallery_imgs: list[str] = []
        for v in variants:
            gallery_imgs.extend(parse_image_list(_val(v, "gallery")))
        all_imgs = unique_ordered(main_imgs + gallery_imgs)

        asset_dir = ASSETS_DIR / slug
        catalog_paths, filenames = copy_images(all_imgs, asset_dir)

        if not catalog_paths:
            print(f"  REMOVE (no images): {model_display}")
            if slug in slug_to_item:
                to_remove_slugs.append(slug)
                removed += 1
            continue

        processed_slugs.add(slug)
        img_count += len(catalog_paths)

        # Text-Attribute
        descriptions = unique_ordered([
            clean_description(_val(v, "desc")) for v in variants if _val(v, "desc")
        ])
        description = " ".join(descriptions).strip()
        # Kürzen auf ersten Satz-Block falls riesig
        if len(description) > 1500:
            description = description[:1500].rsplit(" ", 1)[0] + "…"

        forms = unique_ordered([_val(v, "form") for v in variants])
        materials = unique_ordered([_val(v, "material") for v in variants])
        sizes = unique_ordered([_val(v, "size") for v in variants])
        bridges = unique_ordered([_val(v, "bridge") for v in variants])
        countries = unique_ordered([_val(v, "country") for v in variants])
        prices = unique_ordered([_val(v, "price") for v in variants])

        # Farben (Farbnummer / -bezeichnung je Variante, in CSV-Reihenfolge)
        colors: list[str] = []
        for v in variants:
            c = _val(v, "color")
            if c:
                colors.append(c)
        colors = unique_ordered(colors)

        # imageLabels: Code aus Dateiname -> sinnvoll labeln
        # Wenn nur 1 Farbe in CSV -> alle Bilder bekommen dieses Label
        image_labels: list[str] = []
        for fn in filenames:
            code = extract_color_code(fn, model_display)
            label = ""
            if code:
                # versuche in colors zu matchen
                norm_code = _norm_code(code)
                for c in colors:
                    first = c.split()[0] if c else ""
                    if _norm_code(first) == norm_code or _norm_code(c).startswith(norm_code):
                        label = c
                        break
                if not label:
                    label = code
            elif len(colors) == 1:
                label = colors[0]
            image_labels.append(label)

        typ = detect_type(filenames)

        paragraphs: list[str] = []
        if description:
            paragraphs.append(description)
        if materials:
            paragraphs.append("Material: " + ", ".join(materials))
        if forms:
            paragraphs.append("Form: " + ", ".join(forms))
        size_parts: list[str] = []
        if sizes:
            size_parts.append(", ".join(s + "mm" if s and not s.lower().endswith("mm") else s for s in sizes))
        if bridges:
            size_parts.append("Steg: " + ", ".join(b + "mm" if b and not b.lower().endswith("mm") else b for b in bridges))
        if size_parts:
            paragraphs.append("Grösse: " + " | ".join(size_parts))
        if colors:
            paragraphs.append("Farben: " + ", ".join(colors))
        if countries:
            paragraphs.append("Herstellung: " + ", ".join(countries))
        if prices:
            paragraphs.append("Preis: " + ", ".join(
                (p + " CHF") if p and not re.search(r"[a-zA-Z]", p) else p for p in prices
            ))
        paragraphs.append(f"Typ: {typ}")

        if slug in slug_to_item:
            item = slug_to_item[slug]
            item["title"] = model_display
            item["thumb"] = catalog_paths[0]
            item["images"] = catalog_paths
            item["imageLabels"] = image_labels
            item["paragraphs"] = paragraphs
            updated += 1
            print(f"  OK update: {model_display} ({len(catalog_paths)} imgs, {typ})")
        else:
            new_item = {
                "slug": slug,
                "brandSlug": BRAND_SLUG,
                "brand": BRAND_DISPLAY,
                "title": model_display,
                "thumb": catalog_paths[0],
                "images": catalog_paths,
                "imageLabels": image_labels,
                "paragraphs": paragraphs,
            }
            catalog["items"].append(new_item)
            created += 1
            print(f"  OK create: {model_display} ({len(catalog_paths)} imgs, {typ})")

    # Stale Lesca-Einträge entfernen, die nicht in der aktuellen CSV vorkommen
    stale = [
        it["slug"] for it in catalog["items"]
        if it.get("brandSlug") == BRAND_SLUG
        and it.get("slug") not in processed_slugs
    ]
    if stale:
        print(f"\n  Removing {len(stale)} stale Lesca entries (not in CSV): {stale}")
    catalog["items"] = [
        it for it in catalog["items"]
        if not (
            it.get("brandSlug") == BRAND_SLUG
            and (it.get("slug") in to_remove_slugs or it.get("slug") in stale)
        )
    ]
    # zugehörige Asset-Verzeichnisse aufräumen
    for s in stale:
        d = ASSETS_DIR / s
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
    removed += len(stale)

    # brand.modelCount aktualisieren
    total_lesca = sum(1 for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG)
    for brand in catalog.get("brands", []):
        if brand.get("slug") == BRAND_SLUG:
            brand["modelCount"] = total_lesca
            break

    CATALOG_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nDone!")
    print(f"  Updated:  {updated}")
    print(f"  Created:  {created}")
    print(f"  Removed:  {removed}")
    print(f"  Images:   {img_count}")
    print(f"  Total Lesca in catalog: {total_lesca}")
    print(f"  Catalog:  {CATALOG_PATH}")


if __name__ == "__main__":
    main()
