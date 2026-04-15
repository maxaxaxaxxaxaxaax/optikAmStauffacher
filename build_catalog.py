#!/usr/bin/env python3
"""
Scan BilderShowroomMuster folders, parse TXT (UTF-8), copy images with ASCII names,
emit catalog.json and copy static showroom files into dist/showroom/.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import unicodedata
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def slugify(text: str) -> str:
    text = text.strip().lower()
    for src, dst in (
        ("ä", "ae"),
        ("ö", "oe"),
        ("ü", "ue"),
        ("ß", "ss"),
    ):
        text = text.replace(src, dst)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "item"


def find_txt(folder: Path) -> Path | None:
    txts = sorted(folder.glob("*.txt"), key=lambda p: p.name.lower())
    return txts[0] if txts else None


def parse_txt(path: Path, folder_name: str) -> dict:
    try:
        raw = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = path.read_text(encoding="utf-8-sig")
    lines = [ln.rstrip() for ln in raw.splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return {"brand": "", "title": folder_name, "paragraphs": []}
    brand = lines[0].strip()
    title = lines[1].strip() if len(lines) > 1 else folder_name
    rest = "\n".join(lines[2:])
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", rest) if p.strip()]
    if not paragraphs and rest.strip():
        paragraphs = [rest.strip()]
    return {"brand": brand, "title": title, "paragraphs": paragraphs}


def list_images(folder: Path) -> list[Path]:
    imgs = [
        p
        for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXT
    ]
    return sorted(imgs, key=lambda p: p.name.lower())


def resolve_default_source(root: Path) -> Path:
    env = os.environ.get("SHOWROOM_SOURCE")
    if env:
        return Path(env)
    candidates = [
        root / "data" / "BilderShowroomMuster",
    ]
    for c in candidates:
        if c.is_dir():
            return c
    return candidates[0]


def main() -> None:
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Build showroom catalog and assets.")
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="Path to BilderShowroomMuster folder (default: SHOWROOM_SOURCE or data/ or Downloads)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=root / "dist" / "showroom",
        help="Output directory (dist/showroom)",
    )
    args = parser.parse_args()
    source: Path = args.source if args.source is not None else resolve_default_source(root)
    out: Path = args.out

    if not source.is_dir():
        raise SystemExit(f"Source folder not found: {source}")

    showroom_src = root / "showroom"
    assets_root = out / "assets"
    if assets_root.exists():
        shutil.rmtree(assets_root)
    assets_root.mkdir(parents=True, exist_ok=True)

    items: list[dict] = []
    warnings: list[str] = []

    subdirs = sorted(
        [p for p in source.iterdir() if p.is_dir()],
        key=lambda p: p.name.lower(),
    )

    for folder in subdirs:
        folder_name = folder.name
        slug = slugify(folder_name)
        txt_path = find_txt(folder)
        if not txt_path:
            warnings.append(f"{folder_name}: keine .txt-Datei")
            meta = {"brand": "", "title": folder_name, "paragraphs": []}
        else:
            meta = parse_txt(txt_path, folder_name)

        images = list_images(folder)
        if not images:
            warnings.append(f"{folder_name}: keine Bilder")

        dest_dir = assets_root / slug
        dest_dir.mkdir(parents=True, exist_ok=True)

        rel_images: list[str] = []
        for i, img in enumerate(images, start=1):
            ext = img.suffix.lower() if img.suffix else ".jpg"
            if ext not in IMAGE_EXT:
                ext = ".jpg"
            safe_name = f"img_{i:02d}{ext}"
            shutil.copy2(img, dest_dir / safe_name)
            rel_images.append(f"assets/{slug}/{safe_name}")

        thumb = rel_images[0] if rel_images else ""

        items.append(
            {
                "id": folder_name,
                "slug": slug,
                "brand": meta["brand"],
                "title": meta["title"],
                "paragraphs": meta["paragraphs"],
                "images": rel_images,
                "thumb": thumb,
            }
        )

    out.mkdir(parents=True, exist_ok=True)
    catalog = {"generated": True, "items": items, "warnings": warnings}
    (out / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    for name in ("index.html", "app.js", "styles.css"):
        src = showroom_src / name
        if not src.is_file():
            raise SystemExit(f"Missing static file: {src}")
        shutil.copy2(src, out / name)

    fonts_src = showroom_src / "fonts"
    if fonts_src.is_dir():
        fonts_out = out / "fonts"
        if fonts_out.exists():
            shutil.rmtree(fonts_out)
        shutil.copytree(fonts_src, fonts_out)

    logo_src = root / "Logo" / "Optik-Stauffacher.png"
    logo_showroom = showroom_src / "logo-optik-stauffacher.png"
    if logo_src.is_file():
        shutil.copy2(logo_src, out / "logo-optik-stauffacher.png")
    elif logo_showroom.is_file():
        shutil.copy2(logo_showroom, out / "logo-optik-stauffacher.png")

    print(f"Built {len(items)} items -> {out}")
    if warnings:
        print("Warnings:")
        for w in warnings:
            print(f"  - {w}")


if __name__ == "__main__":
    main()
