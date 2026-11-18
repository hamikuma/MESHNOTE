"""Public protection layer (v8): one artwork per image (UV pages: one per UV layout), placed on the real content.

Designs (all supplied artwork in app/assets/protection; no text, logo, name or emblem):

* ``image_frame``   - フレーム（標準）: chamfered prism frame with a corner-to-corner diagonal (frame.png).
* ``prism_line``    - プリズムライン: parallel diagonal prism strokes (prism_line.png).
* ``cross_lattice`` - クロスラティス: diagonal prism bands crossed by a node lattice (cross_lattice.png).
* ``topology_net``  - トポロジーネット: a flowing triangulated net with translucent facets (topology_net.png).

Placement (every design): the artwork is centred on the structure the page shows (the wireframe figure /
each UV layout / the bone layout) and scaled to ~80 % of that area's width and height; its aspect ratio
changes by at most 1.25x (area kept), and it never leaves the target. The wide line artworks (16:9) may be
turned by 90 degrees when that fits the target better (tall figures), and their edges are feathered so
strokes that run off the artwork's canvas fade out instead of ending in a hard cut on the drawing.
The frame keeps its orientation and its crisp edges. Deterministic: the same model and page always give the
same result.

Colour tone: every placed artwork is recoloured with a random tone (hue spread scaled 0.14-0.5 and moved to a
random centre hue picked evenly among those clear of red, saturation x1.0-1.32; ~12 % keep the original prism;
lightness, alpha and white/grey parts unchanged), so images do not all carry the same watermark. Tones that
would reach the red of the UV-overlap hatching are rejected. The tone follows the placement seed (model, page,
UV tile), so a re-run gives the same image.

The drawing underneath is never weakened. The artwork is a deterrent; it cannot prevent editing
or AI-based removal.
"""
from __future__ import annotations

import hashlib
import io
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageCms, ImageOps


@dataclass(frozen=True)
class Artwork:
    file: str
    rotate: bool = False  # may be turned by 90 degrees to suit tall / wide targets
    feather: float = 0.0  # share of the placed width / height over which the edges fade out


ARTWORKS = {
    "image_frame": Artwork("frame.png"),
    "prism_line": Artwork("prism_line.png", rotate=True, feather=0.06),
    "cross_lattice": Artwork("cross_lattice.png", rotate=True, feather=0.06),
    "topology_net": Artwork("topology_net.png", rotate=True, feather=0.06),
}
DESIGNS = tuple(ARTWORKS)
DEFAULT_DESIGN = "image_frame"
FRAME_SIZE = 0.80  # share of the target's width and height
FRAME_MAX_STRETCH = 1.25  # largest change of the artwork's aspect ratio
Q = 4  # scoring raster: 1/4 of the output resolution


# ----------------------------------------------------------------------------- inputs


@dataclass
class Inputs:
    size: int  # output pixels (square)
    figure_box: tuple  # pixel box of the area the page protects
    content: np.ndarray  # uint8 HxW: where the drawing is (silhouette / UV fill / diagram)
    lines: np.ndarray  # uint8 HxW: drawn line alpha (structure detail)
    forbidden: list  # pixel boxes (text, tree, stats)
    keep_points: list = field(default_factory=list)  # pixel points of bone joints (informational)
    avoid: Optional[np.ndarray] = None  # bool HxW: UV-overlap hatching
    seed: int = 0
    regions: list = field(default_factory=list)  # pixel boxes of the UV tiles


def prepare(inp: Inputs) -> dict:
    """Quarter-resolution masks used for the placement metrics."""
    S = inp.size // Q
    small = {"content": np.asarray(Image.fromarray(inp.content).resize((S, S), Image.BOX)) > 40}
    t = np.zeros((S, S), bool)
    pad = 6
    for x0, y0, x1, y1 in inp.forbidden:
        t[max(0, int(y0 / Q) - pad):max(0, int(math.ceil(y1 / Q)) + pad),
          max(0, int(x0 / Q) - pad):max(0, int(math.ceil(x1 / Q)) + pad)] = True
    small["text"] = t
    return small


# ----------------------------------------------------------------------------- supplied artwork


def asset_path(design: str = DEFAULT_DESIGN) -> Path:
    art = ARTWORKS.get(design, ARTWORKS[DEFAULT_DESIGN])
    return Path(__file__).resolve().parents[1] / "assets" / "protection" / art.file


def frame_asset_path() -> Path:
    return asset_path("image_frame")


@lru_cache(maxsize=8)
def artwork(design: str = DEFAULT_DESIGN) -> Optional[Image.Image]:
    p = asset_path(design)
    if not p.exists():
        return None
    with Image.open(p) as im:
        return im.convert("RGBA")


def frame_art() -> Optional[Image.Image]:
    return artwork("image_frame")


def image_frame_box(target, art_size, size_share: float = FRAME_SIZE, max_stretch: float = FRAME_MAX_STRETCH):
    """Pixel box of the artwork: centred on target, ~size_share of its width and height; the artwork's
    aspect ratio changes by at most max_stretch (area kept), and the box never leaves the target."""
    x0, y0, x1, y1 = target
    tw, th = (x1 - x0) * size_share, (y1 - y0) * size_share
    a0 = art_size[0] / art_size[1]
    a = min(max(tw / th, a0 / max_stretch), a0 * max_stretch)
    area = tw * th
    w, h = math.sqrt(area * a), math.sqrt(area / a)
    k = min(1.0, (x1 - x0) / w, (y1 - y0) / h)  # stay inside the target
    w, h = w * k, h * k
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return (int(round(cx - w / 2)), int(round(cy - h / 2)), int(round(cx + w / 2)), int(round(cy + h / 2)))


def wants_rotation(target, art_size) -> bool:
    """True when the artwork turned by 90 degrees matches the target's proportions clearly better."""
    tw, th = max(1, target[2] - target[0]), max(1, target[3] - target[1])
    ta, a0 = tw / th, art_size[0] / art_size[1]
    return abs(math.log(ta * a0)) + 0.05 < abs(math.log(ta / a0))


def feather(img: Image.Image, share: float) -> Image.Image:
    """Fade the alpha toward the four edges (smoothstep over share of the width / height)."""
    if share <= 0:
        return img
    w, h = img.size

    def ramp(n):
        d = max(1.0, n * share)
        x = np.minimum(np.arange(n) + 0.5, n - np.arange(n) - 0.5) / d
        x = np.clip(x, 0, 1)
        return x * x * (3 - 2 * x)

    m = ramp(h)[:, None] * ramp(w)[None, :]
    a = np.asarray(img).copy()
    a[..., 3] = np.round(a[..., 3] * m).astype(np.uint8)
    return Image.fromarray(a, "RGBA")


def load_custom(path):
    source = Path(path)
    formats = {".png": "PNG", ".webp": "WEBP", ".jpg": "JPEG", ".jpeg": "JPEG"}
    try:
        with source.open("rb") as stream:
            data = stream.read(32 * 1024 * 1024 + 1)
        if len(data) > 32 * 1024 * 1024:
            raise ValueError("画像は32 MB以下にしてください")
        with Image.open(io.BytesIO(data), formats=list(set(formats.values()))) as image:
            if image.format != formats.get(source.suffix.lower()):
                raise ValueError("拡張子と画像形式が一致しません")
            if image.width * image.height > 16000000:
                raise ValueError("画像は1600万画素以下にしてください")
            oriented = ImageOps.exif_transpose(image)
            art = oriented.convert("RGBA")
            profile = image.info.get("icc_profile")
            if profile:
                rgb = ImageCms.profileToProfile(oriented.convert("RGB") if oriented.mode != "CMYK" else oriented,
                                                io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB")
                rgb.putalpha(art.getchannel("A"))
                art = rgb
    except (OSError, Image.DecompressionBombError, ImageCms.PyCMSError) as exc:
        raise ValueError("カスタム画像を読み込めません。画像を選び直してください") from exc
    box = art.getchannel("A").getbbox()
    if not box:
        raise ValueError("画像が完全に透明です")
    return art.crop(box), hashlib.sha256(data).hexdigest()


def rotate_hue(image, degrees):
    """Rotate HSV hue in floating point, keeping the original RGB minimum and maximum."""
    rgb = np.array(image.convert("RGB"))
    for start in range(0, image.height, 64):
        rows = rgb[start:start + 64]
        r, g, b = rows.astype(np.float32).transpose(2, 0, 1)
        low, high = rows.min(axis=2), rows.max(axis=2)
        chroma = high - low
        divisor = np.maximum(chroma, 1)
        hue = np.where(high == r, (g-b)/divisor,
                       np.where(high == g, (b-r)/divisor + 2, (r-g)/divisor + 4))
        hue = (hue + degrees / 60) % 6
        # HSV hexagon: one channel stays at the maximum and one at the minimum.
        for channel, phase in enumerate((5, 3, 1)):
            k = (hue + phase) % 6
            rows[:, :, channel] = np.rint(high - chroma * np.clip(np.minimum(k, 4-k), 0, 1))
    return Image.fromarray(rgb)


def custom_artwork(options, seed, source=None):
    art, digest = source or load_custom(options.custom_path)
    art = art.copy()
    limit = {"weak": 20, "medium": 60, "strong": 180}[options.hue_strength]
    angle = float(np.random.default_rng(seed ^ 0xBC13).uniform(-limit, limit)) if options.hue_randomize else 0
    alpha = art.getchannel("A")
    if angle:
        art = rotate_hue(art, angle)
    art.putalpha(alpha.point([round(i * options.opacity / 100) for i in range(256)]))
    return art, {"source_name": Path(options.custom_path).name, "source_sha256": digest,
                 "opacity": options.opacity / 100, "hue_randomize": options.hue_randomize,
                 "hue_strength": options.hue_strength, "hue_offset_degrees": angle}


def render_image_frame(inp: Inputs, target, design: str = DEFAULT_DESIGN, custom=None, size_share=FRAME_SIZE):
    """Place the supplied artwork (premultiplied resampling: no dark fringes)."""
    spec = ARTWORKS.get(design, Artwork(""))
    art = custom if custom is not None else artwork(design)
    if art is None:
        return None, {"design": design, "applied": False, "reason": "artwork missing"}
    if custom is None:
        art = art.copy()
        art.putalpha(art.getchannel("A").point([0] + [255] * 255))
    rotated = bool(spec.rotate and wants_rotation(target, art.size))
    if rotated:
        art = art.transpose(Image.Transpose.ROTATE_90)
    x0, y0, x1, y1 = image_frame_box(target, art.size, size_share=size_share, max_stretch=1 if custom is not None else FRAME_MAX_STRETCH)
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    scaled = art.convert("RGBa").resize((w, h), Image.LANCZOS).convert("RGBA")
    scaled = feather(scaled, spec.feather)
    if custom is not None:
        alpha = np.asarray(scaled.getchannel("A"))
        visible = alpha > 0
        if visible.any() and not np.any(visible & (inp.content[y0:y0+h, x0:x0+w] > 0)):
            # A ring or separated islands may surround an empty centre. Align an actual
            # visible artwork pixel with a drawn pixel, staying within this figure or UV tile.
            ys, xs = np.nonzero(inp.content)
            ay, ax = np.nonzero(visible)
            left, top, right, bottom = inp.figure_box
            for i in np.linspace(0, len(xs)-1, min(32, len(xs)), dtype=int):
                j = len(ax) // 2
                x = int(np.clip(xs[i] - ax[j], max(0, left), min(inp.size, right) - w))
                y = int(np.clip(ys[i] - ay[j], max(0, top), min(inp.size, bottom) - h))
                if x >= 0 and y >= 0 and np.any(visible & (inp.content[y:y+h, x:x+w] > 0)):
                    x0, y0, x1, y1 = x, y, x+w, y+h
                    break
    layer = Image.new("RGBA", (inp.size, inp.size), (0, 0, 0, 0))
    layer.alpha_composite(scaled, (max(0, x0), max(0, y0)), (max(0, -x0), max(0, -y0)))
    A = np.asarray(layer.getchannel("A"))
    small = prepare(inp)
    S = inp.size // Q
    B = np.asarray(layer.getchannel("A").resize((S, S), Image.BOX)) > 40
    C = small["content"]
    tw, th = target[2] - target[0], target[3] - target[1]
    m = {"design": design, "applied": True, "frame_box": [x0, y0, x1, y1], "rotated": rotated,
         "requested_size": size_share, "size_of_target": [round(w / max(1, tw), 3), round(h / max(1, th), 3)],
         "on_content": round(float((B & C).sum() / max(1, B.sum())), 3),
         "content_covered": round(float((B & C).sum() / max(1, C.sum())), 3),
         "text_overlap": int((B & small["text"]).sum()),
         "opaque_px": int((A == 255).sum()), "translucent_px": int(((A > 0) & (A < 255)).sum())}
    return layer, m


# ----------------------------------------------------------------------------- random colour tone

# Hue window kept free for the UV-overlap hatching (salmon red, ~10 deg) so the motif is never mistaken for it.
RED_WINDOW = (332.0, 32.0)
TONE_SCALE = (0.14, 0.5)  # hue spread after recolouring (1.0 = the full original prism): a clear single tone
TONE_SAT = (1.0, 1.32)    # saturation multiplier (the artwork is pastel; tones should read as different colours)
TONE_ORIGINAL = 0.12      # share of images that keep the original prism colours


TONE_MARGIN = 6.0  # deg kept outside the red window when recolouring (8-bit HSV/RGB round trips drift a few deg)


def _in_red(h: np.ndarray, margin: float = 0.0) -> np.ndarray:
    h = np.mod(h, 360.0)
    return (h >= RED_WINDOW[0] - margin) | (h <= RED_WINDOW[1] + margin)


def _occupied_hues(rgba: np.ndarray):
    """Hues (deg) of the clearly coloured pixels, as 2-degree bins with real coverage."""
    A = rgba[..., 3]
    hsv = np.asarray(Image.fromarray(np.ascontiguousarray(rgba[..., :3]), "RGB").convert("HSV"))
    m = (A > 40) & (hsv[..., 1] > 40)
    if m.sum() < 50:
        return None, hsv
    h = hsv[..., 0][m].astype(float) * 360.0 / 256.0
    hist, edges = np.histogram(h, bins=180, range=(0, 360))
    occ = edges[:-1][hist > max(3, 0.0005 * m.sum())] + 1.0
    return occ, hsv


def pick_tone(occ: np.ndarray, rng: np.random.Generator):
    """Random (pivot, centre, scale): hue offsets around the pivot are scaled and moved to the new centre.
    The pivot sits opposite the largest empty hue gap, so neighbouring colours stay neighbours.
    Rejects tones whose coloured parts would fall into the red window."""
    srt = np.sort(occ)
    gaps = np.diff(np.concatenate([srt, srt[:1] + 360.0]))
    i = int(np.argmax(gaps))
    cut = (srt[i] + gaps[i] / 2) % 360.0
    pivot = (cut + 180.0) % 360.0
    off = (occ - pivot + 180.0) % 360.0 - 180.0
    if rng.random() < TONE_ORIGINAL and not _in_red(pivot + off, TONE_MARGIN).any():
        return pivot, pivot, 1.0  # original colours
    # random direction too: the bulk of the colours sits on one side of the pivot, so mirroring the
    # hue order is what lets the tone reach blue / violet / pink as well as green / gold
    k = float(rng.uniform(*TONE_SCALE)) * (1.0 if rng.random() < 0.5 else -1.0)
    # every centre hue that keeps the whole motif out of the red window; pick one evenly
    cs = np.arange(0.0, 360.0, 1.0)
    ok = cs[~_in_red(cs[:, None] + k * off[None, :], TONE_MARGIN).any(axis=1)]
    if not len(ok):
        return pivot, pivot, 1.0
    return pivot, float(ok[int(rng.integers(0, len(ok)))]) + float(rng.uniform(0, 1)), k


def apply_tone(layer: Image.Image, seed: int):
    """Recolour the motif with a random colour tone (deterministic for the seed). Alpha, lightness and
    the white / grey parts (hairlines, glass, shadow) are kept; only hue and saturation change."""
    full = layer.convert("RGBA")
    box = full.getchannel("A").getbbox()  # only the motif's own pixels are recoloured (it is a small part of the page)
    if box is None:
        return layer, {"applied": False}
    rgba = np.asarray(full.crop(box))
    occ, hsv = _occupied_hues(rgba)
    if occ is None:
        return layer, {"applied": False}
    rng = np.random.default_rng((int(seed) ^ 0x7E5A11) & 0xFFFFFFFFFFFF)
    pivot, c, k = pick_tone(occ, rng)
    sat = float(rng.uniform(*TONE_SAT))
    h = hsv[..., 0].astype(float) * 360.0 / 256.0
    off = (h - pivot + 180.0) % 360.0 - 180.0
    deg = np.mod(c + k * off, 360.0)
    # stray pixels (anti-aliased edges, rare colours) still landing in the red window: push to its nearest edge
    red = _in_red(deg, TONE_MARGIN)
    lo, hi = RED_WINDOW[0] - TONE_MARGIN, RED_WINDOW[1] + TONE_MARGIN
    deg[red] = np.where(np.mod(deg[red] - lo, 360.0) < np.mod(hi - deg[red], 360.0), lo, hi)
    nh = np.floor(deg * 256.0 / 360.0).astype(np.int32) % 256
    ns = np.clip(hsv[..., 1].astype(float) * sat, 0, 255).astype(np.uint8)
    out = np.dstack([nh.astype(np.uint8), ns, hsv[..., 2]])
    rgb = np.asarray(Image.fromarray(out, "HSV").convert("RGB"))
    res = np.dstack([rgb, rgba[..., 3]])
    keep = rgba[..., 3] == 0
    res[keep] = rgba[keep]
    out_layer = full.copy()
    out_layer.paste(Image.fromarray(res.astype(np.uint8), "RGBA"), box[:2])
    return out_layer, {
        "applied": True, "hue_centre": round(c, 1), "hue_scale": round(k, 3), "saturation": round(sat, 3)}


def render(design: str, inp: Inputs, scale: float = 1.0, target=None, opacity: int = 100, size_share=FRAME_SIZE):
    """Place and recolour the artwork. Returns (RGBA layer or None, metrics).
    target: pixel box of the structure to hide; defaults to the figure box. (scale: kept for callers.)"""
    design = design if design in DESIGNS else DEFAULT_DESIGN
    layer, m = render_image_frame(inp, target or inp.figure_box, design, size_share=size_share)
    if layer is not None:
        layer, m["tone"] = apply_tone(layer, inp.seed)
        m["opacity"] = opacity / 100
        if opacity != 100:
            alpha = layer.getchannel("A").point([round(v * opacity / 100) for v in range(256)])
            layer.putalpha(alpha)
            m["opaque_px"] = 0
            m["translucent_px"] = int(np.count_nonzero(np.asarray(alpha)))
            if opacity == 0:
                m.update(applied=False, reason="不透明度 0%", on_content=0, content_covered=0)
    return layer, m
