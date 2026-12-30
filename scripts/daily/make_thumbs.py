#!/usr/bin/env python3
"""Generate lightweight WebP covers and low-quality placeholders.

Reads images from ``static/daily`` and writes:
- ``static/thumbs/daily``: 480px WebP card covers
- ``static/thumbs-large/daily``: 960px WebP detail/hero images
- ``data/generated/thumbs.json``: path map plus tiny inline LQIP data URIs
"""

from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = ROOT / "static" / "daily"
CARD_ROOT = ROOT / "static" / "thumbs" / "daily"
LARGE_ROOT = ROOT / "static" / "thumbs-large" / "daily"
MANIFEST = ROOT / "data" / "generated" / "thumbs.json"
CARD_WIDTH = 480
LARGE_WIDTH = 960
CARD_QUALITY = 62
LARGE_QUALITY = 72
LQIP_WIDTH = 48
LQIP_QUALITY = 35
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def flatten_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA"):
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.split()[-1])
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def resize_to_width(image: Image.Image, width: int) -> Image.Image:
    if image.width <= width:
        return image
    height = max(1, round(image.height * width / image.width))
    return image.resize((width, height), Image.Resampling.LANCZOS)


def encode_webp(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    flatten_rgb(image).save(buffer, format="WEBP", quality=quality, method=4)
    return buffer.getvalue()


def build_variants(src: Path) -> tuple[bytes, bytes, str]:
    with Image.open(src) as opened:
        image = ImageOps.exif_transpose(opened)

        card_bytes = encode_webp(resize_to_width(image, CARD_WIDTH), CARD_QUALITY)
        large_bytes = encode_webp(resize_to_width(image, LARGE_WIDTH), LARGE_QUALITY)

        lqip_image = resize_to_width(image, LQIP_WIDTH)
        lqip_bytes = encode_webp(lqip_image, LQIP_QUALITY)
        lqip = "data:image/webp;base64," + base64.b64encode(lqip_bytes).decode("ascii")

    return card_bytes, large_bytes, lqip


def up_to_date(src: Path, dst: Path) -> bool:
    return dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime


def main() -> int:
    if not SRC_ROOT.exists():
        print(f"Source directory not found: {SRC_ROOT}")
        return 1

    existing_webp: set[Path] = set()
    manifest: dict[str, dict[str, str]] = {}
    processed = 0
    failed = 0

    for src in sorted(SRC_ROOT.rglob("*")):
        if not src.is_file() or src.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        rel_original = src.relative_to(SRC_ROOT)
        rel_webp = rel_original.with_suffix(".webp")
        card_dst = CARD_ROOT / rel_webp
        large_dst = LARGE_ROOT / rel_webp
        existing_webp.update({card_dst, large_dst})

        try:
            if not up_to_date(src, card_dst) or not up_to_date(src, large_dst):
                card_bytes, large_bytes, lqip = build_variants(src)
                card_dst.parent.mkdir(parents=True, exist_ok=True)
                large_dst.parent.mkdir(parents=True, exist_ok=True)
                card_dst.write_bytes(card_bytes)
                large_dst.write_bytes(large_bytes)
            else:
                # Rebuild only the tiny LQIP from the existing card cover.
                with Image.open(card_dst) as card_image:
                    lqip_bytes = encode_webp(resize_to_width(card_image, LQIP_WIDTH), LQIP_QUALITY)
                lqip = "data:image/webp;base64," + base64.b64encode(lqip_bytes).decode("ascii")

            image_url = "/" + (Path("daily") / rel_original).as_posix()
            card_url = "/thumbs/daily/" + rel_webp.as_posix()
            large_url = "/thumbs-large/daily/" + rel_webp.as_posix()
            manifest[image_url] = {
                "card": card_url,
                "large": large_url,
                "lqip": lqip,
            }
            processed += 1
        except Exception as exc:  # noqa: BLE001 - keep build moving on one bad image
            failed += 1
            print(f"Thumbnail failed for {rel_original}: {exc}", file=sys.stderr)

    # Remove stale files (e.g. old JPEG thumbnails) from previous builds.
    for root in (CARD_ROOT, LARGE_ROOT):
        if not root.exists():
            continue
        for old in root.rglob("*"):
            if old.is_file() and old not in existing_webp:
                old.unlink()

    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    print(f"Thumbnails ready: {processed} processed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
