"""Readability check: composite exported transparent PNGs onto white, black and a photo.

    python scripts/preview_backgrounds.py <png-or-folder> <out-dir> [--photo some.jpg] [--size 900]

The composites are for checking only; exported PNGs never contain these backgrounds.
"""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


def fake_photo(size):
    im = Image.new("RGB", (size, size))
    d = ImageDraw.Draw(im)
    for y in range(size):
        t = y / size
        d.line((0, y, size, y), fill=(int(70 + 120 * t), int(110 + 60 * (1 - t)), int(150 - 60 * t)))
    for i in range(14):
        x = (i * 397) % size
        y = (i * 211) % size
        r = size // 7
        d.ellipse((x - r, y - r, x + r, y + r), fill=((i * 53) % 255, (i * 97) % 255, (i * 31 + 90) % 255))
    return im.filter(ImageFilter.GaussianBlur(size // 60))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--photo")
    ap.add_argument("--size", type=int, default=900)
    a = ap.parse_args()
    src = Path(a.src)
    files = sorted(src.glob("*.png")) if src.is_dir() else [src]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    S = a.size
    photo = Image.open(a.photo).convert("RGB").resize((S, S)) if a.photo else fake_photo(S)
    for f in files:
        im = Image.open(f).convert("RGBA").resize((S, S), Image.LANCZOS)
        strip = Image.new("RGB", (S * 3, S))
        for i, bg in enumerate([Image.new("RGB", (S, S), "white"), Image.new("RGB", (S, S), "black"), photo]):
            b = bg.convert("RGBA")
            b.alpha_composite(im)
            strip.paste(b.convert("RGB"), (i * S, 0))
        strip.save(out / f"{f.stem}_bg.png")
        print(out / f"{f.stem}_bg.png")


if __name__ == "__main__":
    main()
