"""Regenerate the customise-panel thumbnails of the protection designs (app/assets/protection/thumbs/).

Each thumbnail shows the artwork as supplied (original prism colours; the real output recolours it with a
random tone) fitted into a 400 x 240 transparent canvas.  Run after replacing an artwork:

    python scripts/make_protection_thumbs.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from app.services import protect as P  # noqa: E402

W, H, PAD = 400, 240, 14


def main():
    out = P.frame_asset_path().parent / "thumbs"
    out.mkdir(exist_ok=True)
    for design in P.DESIGNS:
        art = P.artwork(design)
        if art is None:
            print(f"missing artwork: {design}")
            continue
        k = min((W - 2 * PAD) / art.width, (H - 2 * PAD) / art.height)
        w, h = max(1, round(art.width * k)), max(1, round(art.height * k))
        small = art.convert("RGBa").resize((w, h), Image.LANCZOS).convert("RGBA")
        small = P.feather(small, P.ARTWORKS[design].feather)
        canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        canvas.alpha_composite(small, ((W - w) // 2, (H - h) // 2))
        canvas.save(out / f"{design}.png", optimize=True)
        print(out / f"{design}.png")


if __name__ == "__main__":
    main()
