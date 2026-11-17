"""600 px review sheets for generated outputs (acceptance check of the publish spec).

    python scripts/review_600.py <MESHNOTE_Output/... folder> <out dir>

For every model folder: all white/*.png pages at 600x600 in one grid, plus the
transparent pages composited on dark grey and on a photo-like background.  The review
images are for checking only; they are never written into the output folder.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preview_backgrounds import fake_photo  # noqa: E402

S = 600


def grid(images, cols=3, bg=(136, 136, 136)):
    rows = (len(images) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (S + 10) + 10, rows * (S + 10) + 10), bg)
    for i, im in enumerate(images):
        sheet.paste(im, (10 + (i % cols) * (S + 10), 10 + (i // cols) * (S + 10)))
    return sheet


def main():
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    photo = fake_photo(S).convert("RGBA")
    dark = Image.new("RGBA", (S, S), (40, 44, 52, 255))
    for folder in sorted({p.parent.parent for p in src.rglob("white/*.png")}):
        name = folder.relative_to(src).as_posix().replace("/", "__") or folder.name
        whites = sorted((folder / "white").glob("*.png"))
        ims = [Image.open(p).convert("RGB").resize((S, S), Image.LANCZOS) for p in whites]
        grid(ims).save(out / f"review600_{name}_white.png")
        comp = []
        for p in sorted((folder / "transparent").glob("*.png"))[:6]:
            t = Image.open(p).convert("RGBA").resize((S, S), Image.LANCZOS)
            for bg in (dark, photo):
                b = bg.copy()
                b.alpha_composite(t)
                comp.append(b.convert("RGB"))
        grid(comp, cols=4).save(out / f"review600_{name}_transparent_on_dark_photo.png")
        print(out / f"review600_{name}_white.png")


if __name__ == "__main__":
    main()
