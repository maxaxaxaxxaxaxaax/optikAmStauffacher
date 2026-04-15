#!/usr/bin/env python3
"""
Enrich The Other Glasses entries in catalog.json with data from the CSV.
- Scrapes product pages on theotherglasses.com for high-quality image URLs.
- Matches CSV models to existing catalog entries by slug.
- Creates new entries for models not yet present.
- Removes entries without images.
"""
from __future__ import annotations

import csv
import json
import re
import time
import unicodedata
import urllib.request
from collections import defaultdict
from pathlib import Path

BRAND_SLUG = "the-other-glasses"
BRAND_DISPLAY = "The Other Glasses"


def slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


def find_col(headers: list[str], fragment: str) -> str | None:
    frag_lower = fragment.lower()
    for h in headers:
        if frag_lower in h.lower():
            return h
    return None


def read_csv_rows(csv_path: Path) -> tuple[list[dict], dict[str, str]]:
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        col_map = {
            "brand": find_col(headers, "Brand") or headers[0],
            "model": find_col(headers, "Model Name") or headers[1],
            "description": find_col(headers, "Brief description") or headers[2],
            "main_image": find_col(headers, "Main image") or headers[3],
            "gallery": find_col(headers, "Gallery") or headers[4],
            "note": find_col(headers, "Note") or headers[5],
            "form": find_col(headers, "Form (") or find_col(headers, "Form") or "",
            "color_num": find_col(headers, "Color number") or "",
            "color_hex": find_col(headers, "Color") or "",
            "material": find_col(headers, "Material") or "",
            "glass_size": find_col(headers, "Glass size") or "",
            "frame_width": find_col(headers, "Frame width") or "",
            "overall_size": find_col(headers, "Overall size") or "",
            "nose_bridge": find_col(headers, "nose bridge") or "",
            "weight": find_col(headers, "Weight") or "",
            "surface": find_col(headers, "Surface") or "",
            "delivery": find_col(headers, "Scope of delivery") or "",
            "clip": find_col(headers, "Clip") or "",
            "country": find_col(headers, "Country") or "",
            "sustainability": find_col(headers, "Sustainability") or "",
            "price": find_col(headers, "Purchase price") or "",
        }
        rows = []
        for row in reader:
            brand = (row.get(col_map["brand"]) or "").strip()
            model = (row.get(col_map["model"]) or "").strip()
            if not brand or not model:
                continue
            rows.append(row)
    return rows, col_map


def val(row: dict, col_map: dict, key: str) -> str:
    col_name = col_map.get(key, "")
    if not col_name:
        return ""
    return (row.get(col_name) or "").strip()


def extract_product_url(note: str) -> str:
    """Extract the theotherglasses.com product URL from the Note column."""
    match = re.search(r"(https://theotherglasses\.com/shop/product/[^\s,]+)", note)
    return match.group(1).rstrip("/") + "/" if match else ""


def scrape_product_page(product_url: str) -> tuple[list[str], str]:
    """Scrape images and description from a product page.

    Returns (image_urls, description_text).
    """
    if not product_url:
        return [], ""
    try:
        req = urllib.request.Request(product_url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "de-CH,de;q=0.9"})
        html = urllib.request.urlopen(req, timeout=15).read().decode("utf-8")
        large_imgs = re.findall(r'data-large_image="([^"]+)"', html)
        packaging_keywords = ["Set-Box", "packaging", "logo"]
        filtered = [
            u for u in large_imgs
            if not any(kw.lower() in u.lower() for kw in packaging_keywords)
        ]
        images = filtered if filtered else large_imgs[:5]

        description = ""
        desc_match = re.search(
            r'<div[^>]*class="[^"]*woocommerce-product-details__short-description[^"]*"[^>]*>(.*?)</div>',
            html, re.DOTALL,
        )
        if desc_match:
            from html.parser import HTMLParser

            class _Strip(HTMLParser):
                def __init__(self):
                    super().__init__()
                    self._p: list[str] = []
                def handle_data(self, d):
                    self._p.append(d)
                def text(self):
                    return re.sub(r"\s+", " ", " ".join(self._p)).strip()

            s = _Strip()
            s.feed(desc_match.group(1))
            description = s.text()

        if not description:
            desc_match2 = re.search(
                r'<div[^>]*class="[^"]*product-short-description[^"]*"[^>]*>(.*?)</div>',
                html, re.DOTALL,
            )
            if desc_match2:
                s2 = _Strip()
                s2.feed(desc_match2.group(1))
                description = s2.text()

        return images, description
    except Exception as e:
        print(f"    Warning: could not scrape {product_url}: {e}")
        return [], ""


def scrape_product_images(product_url: str) -> list[str]:
    """Backward-compatible wrapper."""
    images, _ = scrape_product_page(product_url)
    return images


def unique_ordered(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def make_dropbox_direct(url: str) -> str:
    """Convert Dropbox share link to direct download URL as fallback."""
    if "dropbox.com" in url and "dl=0" in url:
        return url.replace("dl=0", "raw=1")
    return url


def main() -> None:
    root = Path(__file__).resolve().parent
    csv_path = (
        root / "Hersteller" / "TheOtherGlasses"
        / "Product_Information_For_Showroom_The_Other_Glasses_The_Origins_Collection_"
        " - Product_Information_For_Showroom_The_Other_Glasses_The_Origins_Collection_.csv.csv"
    )
    catalog_path = root / "dist" / "showroom" / "catalog.json"

    if not csv_path.is_file():
        raise SystemExit(f"CSV not found: {csv_path}")
    if not catalog_path.is_file():
        raise SystemExit(f"catalog.json not found: {catalog_path}")

    rows, col = read_csv_rows(csv_path)
    print(f"Read {len(rows)} data rows from CSV")

    with open(catalog_path, encoding="utf-8") as f:
        catalog = json.load(f)

    grouped: dict[str, list[dict]] = defaultdict(list)
    canonical_name: dict[str, str] = {}
    for row in rows:
        model = val(row, col, "model")
        key = model.lower()
        grouped[key].append(row)
        if key not in canonical_name:
            canonical_name[key] = model

    print(f"Found {len(grouped)} unique models\n")

    print("Scraping product pages for images and descriptions...")
    variant_images: dict[str, list[str]] = {}
    variant_descriptions: dict[str, str] = {}
    for model_lower, variants in sorted(grouped.items()):
        for v in variants:
            note = val(v, col, "note")
            product_url = extract_product_url(note)
            color = val(v, col, "color_num")
            if product_url and product_url not in variant_images:
                print(f"  Scraping: {color} -> {product_url}")
                imgs, desc = scrape_product_page(product_url)
                variant_images[product_url] = imgs
                variant_descriptions[product_url] = desc
                print(f"    Found {len(imgs)} images, desc={len(desc)} chars")
                time.sleep(0.3)

    slug_to_item: dict[str, dict] = {}
    for item in catalog.get("items", []):
        if item.get("brandSlug") == BRAND_SLUG:
            slug_to_item[item["slug"]] = item

    def find_existing(generated_slug: str) -> dict | None:
        """Find existing item by exact slug or prefix match."""
        if generated_slug in slug_to_item:
            return slug_to_item[generated_slug]
        for slug, item in slug_to_item.items():
            if slug.startswith(generated_slug + "-"):
                return item
        return None

    updated = 0
    created = 0

    for model_lower, variants in sorted(grouped.items()):
        model_display = canonical_name[model_lower]
        item_slug = slugify(f"{BRAND_SLUG}-{model_lower}")

        all_images: list[str] = []
        for v in variants:
            note = val(v, col, "note")
            product_url = extract_product_url(note)
            imgs = variant_images.get(product_url, [])
            if imgs:
                all_images.extend(imgs)
            else:
                dropbox_url = val(v, col, "main_image")
                if dropbox_url and "dropbox.com" in dropbox_url:
                    all_images.append(make_dropbox_direct(dropbox_url))
        all_images = unique_ordered(all_images)

        web_descs = []
        for v in variants:
            note = val(v, col, "note")
            purl = extract_product_url(note)
            if purl and variant_descriptions.get(purl):
                web_descs.append(variant_descriptions[purl])
        web_descs = unique_ordered(web_descs)
        descriptions = web_descs or unique_ordered([
            val(v, col, "description") for v in variants if val(v, col, "description")
        ])
        forms = unique_ordered([val(v, col, "form") for v in variants if val(v, col, "form")])
        materials = unique_ordered([val(v, col, "material") for v in variants if val(v, col, "material")])
        sizes = unique_ordered([val(v, col, "glass_size") for v in variants if val(v, col, "glass_size")])
        frame_widths = unique_ordered([val(v, col, "frame_width") for v in variants if val(v, col, "frame_width")])
        overall_sizes = unique_ordered([val(v, col, "overall_size") for v in variants if val(v, col, "overall_size")])
        nose_bridges = unique_ordered([val(v, col, "nose_bridge") for v in variants if val(v, col, "nose_bridge")])
        weights = unique_ordered([val(v, col, "weight") for v in variants if val(v, col, "weight")])
        surfaces = unique_ordered([val(v, col, "surface") for v in variants if val(v, col, "surface")])
        clips = unique_ordered([val(v, col, "clip") for v in variants if val(v, col, "clip")])
        countries = unique_ordered([val(v, col, "country") for v in variants if val(v, col, "country")])
        features = unique_ordered([val(v, col, "sustainability") for v in variants if val(v, col, "sustainability")])
        prices = unique_ordered([val(v, col, "price") for v in variants if val(v, col, "price")])

        color_details: list[str] = []
        for v in variants:
            cn = val(v, col, "color_num")
            ch = val(v, col, "color_hex")
            sf = val(v, col, "surface")
            parts = []
            if cn:
                parts.append(cn)
            if sf:
                parts.append(sf)
            color_details.append(" – ".join(parts) if parts else "")
        color_details = unique_ordered(color_details)

        existing = find_existing(item_slug)
        if existing is not None:
            item = existing

            if all_images:
                item["thumb"] = all_images[0]
                item["images"] = all_images

            existing_prefixes = set()
            for p in item.get("paragraphs", []):
                prefix = p.split(":")[0].strip().lower() if ":" in p else ""
                existing_prefixes.add(prefix)

            new_paragraphs = []
            if descriptions and "beschreibung" not in existing_prefixes:
                new_paragraphs.append("Beschreibung: " + " ".join(descriptions))
            if materials and "material" not in existing_prefixes:
                new_paragraphs.append("Material: " + ", ".join(materials))
            if forms and "form" not in existing_prefixes:
                new_paragraphs.append("Form: " + ", ".join(forms))
            if sizes and "grösse" not in existing_prefixes:
                size_text = ", ".join(s + "mm" if not s.endswith("mm") else s for s in sizes)
                if frame_widths:
                    size_text += " | Rahmenbreite: " + ", ".join(
                        w + "mm" if not w.endswith("mm") else w for w in frame_widths
                    )
                if nose_bridges:
                    size_text += " | Steg: " + ", ".join(
                        b + "mm" if not b.endswith("mm") else b for b in nose_bridges
                    )
                if overall_sizes:
                    size_text += " | Grösse: " + ", ".join(overall_sizes)
                new_paragraphs.append("Grösse: " + size_text)
            if weights and "gewicht" not in existing_prefixes:
                new_paragraphs.append("Gewicht: " + ", ".join(
                    w + "g" if not w.endswith("g") else w for w in weights
                ))
            if surfaces and "oberfläche" not in existing_prefixes:
                new_paragraphs.append("Oberfläche: " + ", ".join(surfaces))
            if color_details:
                new_paragraphs.append("Farben (Details): " + " | ".join(color_details))
            if clips and any(c.lower() == "yes" for c in clips):
                new_paragraphs.append("Sonnenclip: Ja")
            if countries and "herstellung" not in existing_prefixes:
                new_paragraphs.append("Herstellung: " + ", ".join(countries))
            if features and "features" not in existing_prefixes:
                new_paragraphs.append("Features: " + ", ".join(features))

            if new_paragraphs:
                merged = item.get("paragraphs", []) + new_paragraphs
                seen = []
                for pp in merged:
                    if pp not in seen:
                        seen.append(pp)
                item["paragraphs"] = seen

            updated += 1
            print(f"  Updated: {item_slug} ({len(all_images)} images)")

        else:
            new_paragraphs = []
            if descriptions:
                new_paragraphs.append("Beschreibung: " + " ".join(descriptions))
            if materials:
                new_paragraphs.append("Material: " + ", ".join(materials))
            if forms:
                new_paragraphs.append("Form: " + ", ".join(forms))
            if sizes:
                size_text = ", ".join(s + "mm" if not s.endswith("mm") else s for s in sizes)
                if frame_widths:
                    size_text += " | Rahmenbreite: " + ", ".join(
                        w + "mm" if not w.endswith("mm") else w for w in frame_widths
                    )
                if nose_bridges:
                    size_text += " | Steg: " + ", ".join(
                        b + "mm" if not b.endswith("mm") else b for b in nose_bridges
                    )
                if overall_sizes:
                    size_text += " | Grösse: " + ", ".join(overall_sizes)
                new_paragraphs.append("Grösse: " + size_text)
            if weights:
                new_paragraphs.append("Gewicht: " + ", ".join(
                    w + "g" if not w.endswith("g") else w for w in weights
                ))
            if surfaces:
                new_paragraphs.append("Oberfläche: " + ", ".join(surfaces))
            if color_details:
                new_paragraphs.append("Farben (Details): " + " | ".join(color_details))
            if clips and any(c.lower() == "yes" for c in clips):
                new_paragraphs.append("Sonnenclip: Ja")
            if prices:
                new_paragraphs.append("EK-Preis: " + ", ".join(prices))
            if countries:
                new_paragraphs.append("Herstellung: " + ", ".join(countries))
            if features:
                new_paragraphs.append("Features: " + ", ".join(features))

            new_item = {
                "slug": item_slug,
                "brandSlug": BRAND_SLUG,
                "brand": BRAND_DISPLAY,
                "title": model_display,
                "thumb": all_images[0] if all_images else "",
                "images": all_images,
                "paragraphs": new_paragraphs,
            }
            catalog["items"].append(new_item)
            created += 1
            print(f"  Created: {item_slug} ({len(all_images)} images)")

    before = sum(1 for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG)
    catalog["items"] = [
        it for it in catalog["items"]
        if it.get("brandSlug") != BRAND_SLUG or it.get("thumb")
    ]
    after = sum(1 for it in catalog["items"] if it.get("brandSlug") == BRAND_SLUG)
    removed = before - after
    if removed:
        print(f"\n  Removed {removed} The Other Glasses entries without images")

    for brand in catalog.get("brands", []):
        if brand.get("slug") == BRAND_SLUG:
            brand["modelCount"] = after
            break

    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\nDone: {updated} updated, {created} created, {removed} removed")
    print(f"Total The Other Glasses models in catalog: {after}")


if __name__ == "__main__":
    main()
