#!/usr/bin/env python3
"""Generate lightweight cover thumbnails for daily media cards.

Scans ``static/daily`` and mirrors resized/compressed copies into
``static/thumbs/daily``. Hugo copies that directory into the final site,
so list pages load small covers instead of multi-megabyte originals.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = ROOT / "static" / "daily"
OUT_ROOT = ROOT / "static" / "thumbs" / "daily"
MAX_WIDTH = 800
JPEG_QUALITY = 78
WEBP_QUALITY = 76
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def flatten_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA"):
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.split()[-1])
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def build_thumb(src: Path, dst: Path) -> None:
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return

    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as image:
        image = ImageOps.exif_transpose(image)
        if image.width > MAX_WIDTH:
            new_height = max(1, round(image.height * MAX_WIDTH / image.width))
            image = image.resize((MAX_WIDTH, new_height), Image.Resampling.LANCZOS)

        suffix = src.suffix.lower()
        if suffix in (".jpg", ".jpeg"):
            flatten_rgb(image).save(
                dst, format="JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True
            )
        elif suffix == ".png":
            image.save(dst, format="PNG", optimize=True)
        elif suffix == ".webp":
            flatten_rgb(image).save(dst, format="WEBP", quality=WEBP_QUALITY, method=6)
        else:
            raise ValueError(f"Unsupported image format: {src}")


def main() -> int:
    if not SRC_ROOT.exists():
        print(f"Source directory not found: {SRC_ROOT}")
        return 1

    count = 0
    failed = 0
    for src in sorted(SRC_ROOT.rglob("*")):
        if not src.is_file() or src.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        rel = src.relative_to(SRC_ROOT)
        dst = OUT_ROOT / rel
        try:
            build_thumb(src, dst)
            count += 1
        except Exception as exc:  # noqa: BLE001 - keep build moving on one bad image
            failed += 1
            print(f"Thumbnail failed for {rel}: {exc}", file=sys.stderr)

    print(f"Thumbnails ready: {count} processed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
