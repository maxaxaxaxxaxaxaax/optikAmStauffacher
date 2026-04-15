#!/usr/bin/env python3
"""
Import L.G.R product images and info into the showroom catalog.

Gleicher Aufbau wie import_lesca.py (CSV-basiert):

1. Liest Hersteller/LGR/Produktinformationen_LGR.csv
2. Gruppiert Zeilen pro Modellname (eine Zeile = eine Farbvariante)
3. Kopiert Bilder aus Hersteller/LGR/bilder/... nach
   dist/showroom/assets/lgr/<slug>/ (generisches Zubehör wie
   'Original-Hard-Case' / 'Packaging' wird herausgefiltert)
4. Baut Paragraphs (Beschreibung, Material, Form, Grösse, Farben,
   Herstellung, Preis, Typ) und imageLabels pro Eintrag
5. imageLabels = Farbbezeichnung der jeweiligen CSV-Zeile (jedes
   Hauptbild + Galerie-Bild dieser Variante bekommt dieses Label)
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
CSV_PATH = ROOT / "Hersteller" / "LGR" / "Produktinformationen_LGR.csv"
IMAGES_SRC = ROOT / "Hersteller" / "LGR" / "bilder"
ASSETS_DIR = ROOT / "dist" / "showroom" / "assets" / "lgr"

BRAND_SLUG = "lgr"
BRAND_DISPLAY = "L.G.R"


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
    s = _VC_SHORTCODE_RE.sub(" ", s)
    s = _BASE64_BLOB_RE.sub(" ", s)
    s = s.replace("&#8211;", "-").replace("&#8217;", "'")
    s = _ENTITY_WORD_RE.sub(" ", s)
    parser = _Strip()
    try:
        parser.feed(s)
        s = parser.get_text()
    except Exception:
        pass
    s = s.replace("« »", " ").replace("»", " ").replace("«", " ")
    s = re.sub(r"\s+", " ", s).strip()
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
    if not raw:
        return []
    return [p.strip() for p in raw.split("|") if p.strip()]


def _decode_entities(s: str) -> str:
    return (
        s.replace("&#8211;", "-")
         .replace("&#8217;", "'")
         .replace("&#8220;", '"')
         .replace("&#8221;", '"')
         .replace("&amp;", "&")
    )


def _model_key(model: str) -> str:
    model = _decode_entities(model)
    return model.split(" | ", 1)[0].strip(" -")


# ---------------------------------------------------------------------------
# Generische Zubehör-Bilder (Case, Packaging) ausfiltern
# ---------------------------------------------------------------------------
_GENERIC_FILENAME_RE = re.compile(
    r"(hard[-_]?case|original[-_]?hard|packaging|case[-_]\d|lingette)",
    re.IGNORECASE,
)


def _is_generic_image(path: str) -> bool:
    fn = Path(path).name
    return bool(_GENERIC_FILENAME_RE.search(fn))


# ---------------------------------------------------------------------------
# Typ-Erkennung (Sonne / Korrektur)
# ---------------------------------------------------------------------------
_SUN_HINT_RE = re.compile(r"\b(sun|sonne|solaire|sunglasses|sun-?flap|flap[-_]sun)\b", re.IGNORECASE)
_OPT_HINT_RE = re.compile(r"\b(optical|korrektur|eyeglasses|rx)\b", re.IGNORECASE)


def detect_type(model: str, description: str, filenames: list[str], forms: list[str]) -> str:
    haystack = " ".join([model, description, " ".join(filenames), " ".join(forms)])
    if _SUN_HINT_RE.search(haystack):
        return "Sonne"
    if _OPT_HINT_RE.search(haystack):
        return "Korrektur"
    return "Korrektur"


# ---------------------------------------------------------------------------
# Image copy
# ---------------------------------------------------------------------------
def copy_images(
    local_paths: list[str],
    asset_dir: Path,
) -> tuple[list[str], list[str]]:
    if asset_dir.exists():
        shutil.rmtree(asset_dir)
    asset_dir.mkdir(parents=True, exist_ok=True)

    catalog_paths: list[str] = []
    filenames: list[str] = []
    for rel in local_paths:
        rel_clean = rel.replace("\\", "/").lstrip("./")
        src = (ROOT / rel_clean).resolve()
        if not src.is_file():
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

        # Pro Variante Bilder + Label sammeln, dabei Generisches filtern
        variant_images: list[tuple[str, str]] = []  # (local_path, label)
        for v in variants:
            color_label = _val(v, "color")
            for p in [_val(v, "main")] + parse_image_list(_val(v, "gallery")):
                if not p or _is_generic_image(p):
                    continue
                variant_images.append((p, color_label))

        # dedupe nach local_path, Reihenfolge erhalten
        seen_paths: set[str] = set()
        ordered_local: list[str] = []
        path_to_label: dict[str, str] = {}
        for p, lbl in variant_images:
            if p in seen_paths:
                continue
            seen_paths.add(p)
            ordered_local.append(p)
            path_to_label[p] = lbl

        asset_dir = ASSETS_DIR / slug
        catalog_paths, filenames = copy_images(ordered_local, asset_dir)

        if not catalog_paths:
            print(f"  REMOVE (no images): {model_display}")
            if slug in slug_to_item:
                to_remove_slugs.append(slug)
                removed += 1
            continue

        # Labels in gleicher Reihenfolge wie catalog_paths
        image_labels: list[str] = []
        for cp in catalog_paths:
            cp_name = Path(cp).name
            # finde die zugehörige local_path (selber Dateiname)
            lbl = ""
            for lp in ordered_local:
                if Path(lp).name == cp_name:
                    lbl = path_to_label.get(lp, "")
                    break
            image_labels.append(lbl)

        processed_slugs.add(slug)
        img_count += len(catalog_paths)

        descriptions = unique_ordered([
            clean_description(_val(v, "desc")) for v in variants if _val(v, "desc")
        ])
        description = " ".join(descriptions).strip()
        if len(description) > 1500:
            description = description[:1500].rsplit(" ", 1)[0] + "…"

        forms = unique_ordered([_val(v, "form") for v in variants])
        materials = unique_ordered([_val(v, "material") for v in variants])
        sizes = unique_ordered([_val(v, "size") for v in variants])
        bridges = unique_ordered([_val(v, "bridge") for v in variants])
        countries = unique_ordered([_val(v, "country") for v in variants])
        prices = unique_ordered([_val(v, "price") for v in variants])

        colors: list[str] = []
        for v in variants:
            c = _val(v, "color")
            if c:
                colors.append(c)
        colors = unique_ordered(colors)

        typ = detect_type(model_display, description, filenames, forms)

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

    # Stale LGR-Einträge entfernen (nicht mehr in CSV)
    stale = [
        it["slug"] for it in catalog["items"]
        if it.get("brandSlug") == BRAND_SLUG
        and it.get("slug") not in processed_slugs
    ]
    if stale:
        print(f"\n  Removing {len(stale)} stale LGR entries (not in CSV): {stale}")
    catalog["items"] = [
        it for it in catalog["items"]
        if not (
            it.get("brandSlug") == BRAND_SLUG
            and (it.get("slug") in to_remove_slugs or it.get("slug") in stale)
        )
    ]
    for s in stale:
        d = ASSETS_DIR / s
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
    removed += len(stale)

    total_lgr = sum(1 for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG)
    for brand in catalog.get("brands", []):
        if brand.get("slug") == BRAND_SLUG:
            brand["modelCount"] = total_lgr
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
    print(f"  Total LGR in catalog: {total_lgr}")
    print(f"  Catalog:  {CATALOG_PATH}")


if __name__ == "__main__":
    main()
