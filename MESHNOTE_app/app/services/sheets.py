"""Sheets (v7): up to four page kinds per model, each written into two folders with the same name.

    01_topology       one large real wireframe, object/mesh parent tree, 4 counts
                      (Triangles / Vertices / Mesh Objects / Materials)
    02_uv             real UV layouts, 2 x 2 per page (at most four; fewer are enlarged, more continue on
                      02_uv_02 ...), each cell: group, UV map, islands, meshes, texture size
    03_rig_structure  the bone layout fills the page as background, the whole bone tree is drawn over it
                      (2-5 columns around a free central channel, real glyph widths, largest font that fits);
                      only Bones / Deform Bones as numbers - mesh information lives on 01
    04_shape_keys_animations
                      names only: shape key names (grouped by mesh) and animation names, in as many columns
                      as needed at the largest font that fits; a further page only when one page cannot
                      stay readable.  Not written when the model has neither.  No protection motif (text only)

Customise (ComposeOptions) can switch pages and their elements off; the remaining elements take the
freed space.  Basic mode = every page and element.

Pipeline per page: analysis data -> layout -> typography -> content mask -> (03: background lightened
right under the text) -> protection artwork (protect.py: frame by default, prism line / cross lattice /
topology net in customise, random colour tone; one per page - on 02_uv one per UV layout, so none is left bare - on the drawing,
never over text) -> transparent RGBA ->
white = transparent over #FFFFFF.  Files: transparent/<page>.png and white/<page>.png.
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from app.models.analysis import Analysis
from app.models.options import ComposeOptions
from app.services import fonts as F
from app.services import protect as P
from app.services.protect import DESIGNS

DESIGN = 2400
M = 88
BOTTOM = DESIGN - M

INK = (24, 32, 42)
INK2 = (60, 72, 86)
ACCENT = (28, 104, 170)
WIRE = (30, 46, 64)
FILL = (238, 242, 246)
UVFILL = (208, 222, 234)
OVER = (220, 96, 72)
HALO = (255, 255, 255)

T_ITEM = 52  # tree items, labels, legends (minimum)
T_HEAD = 64  # short headings
T_VALUE = 64  # main numbers
T_MODEL = 56  # model identifier line
ROW_GAP = 22  # extra vertical space per tree row
INDENT = 44
MAX_LEVELS = 10


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def r(self):
        return self.x + self.w

    @property
    def b(self):
        return self.y + self.h


# ----------------------------------------------------------------------------- loading


@lru_cache(maxsize=16)
def _load_rgba(path: str, mtime: float) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGBA")


def load_rgba(p) -> Optional[Image.Image]:
    if p is None or not Path(p).exists():
        return None
    return _load_rgba(str(p), Path(p).stat().st_mtime)


@lru_cache(maxsize=32)
def _load_npz(path: str, mtime: float):
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


@lru_cache(maxsize=16)
def _load_npy(path: str, mtime: float):
    return np.load(path)


def load_npz(p: Path):
    return _load_npz(str(p), p.stat().st_mtime)


def load_npy(p: Path):
    return _load_npy(str(p), p.stat().st_mtime)


def fmt_int(v) -> str:
    return "—" if v is None else f"{int(v):,}"


# ----------------------------------------------------------------------------- canvas


class Sheet:
    WEIGHTS = {"Medium": "Inter-Medium", "SemiBold": "Inter-SemiBold"}

    def __init__(self, kind: str, an: Analysis, opts: ComposeOptions):
        self.kind = kind
        self.an = an
        self.opts = opts
        self.res = opts.resolution
        self.k = self.res / DESIGN
        self.ts = 1.0
        size = (self.res, self.res)
        self.under = Image.new("RGBA", size, (0, 0, 0, 0))  # light fills (silhouette, UV islands)
        self.lines = Image.new("RGBA", size, (0, 0, 0, 0))  # figure lines (wire / UV / bones)
        self.top = Image.new("RGBA", size, (0, 0, 0, 0))  # connectors, frames, hatch
        self.halo = Image.new("RGBA", size, (*HALO, 0))
        self.textl = Image.new("RGBA", size, (0, 0, 0, 0))
        self.mask = np.zeros((self.res, self.res), np.uint8)  # drawing area (silhouette / UV fill)
        self.figures: list = []  # design rects of the figures; [0] = main figure (protection motif goes there)
        self.text_boxes: list = []  # pixel boxes of all text
        self.strings: list = []  # every string drawn (content checks)
        self.min_text_px = 10 ** 9
        self.notes: list = []
        self.keep_points: list = []  # design points no opaque protection part may cover (bone joints)
        self.forbid_rects: list = []  # design rects of trees / stats (protection never goes there)
        self.avoid = None  # bool mask of UV-overlap hatching (protection colours must not be confused with it)
        self.protection_layer = None
        self.protect_area = None  # design rect the motif must stay in (default: figures[0])
        self.hide_area = None  # design rect of the structure to hide (frame artwork target; default protect_area)
        self.protect_regions: list = []  # design rects the motif should spread over (UV tiles)
        self.uv_textured: list = []  # UV groups drawn with their texture colour (customise)
        self.dim_under_text = False  # background drawing (03) is lightened right under the text
        self.structure_above_motif = False  # 03: bones / tree lines are drawn over the protection motif

    def px(self, v: float) -> int:
        return int(round(v * self.k))

    def font(self, s: str, size: float, weight: str = "Medium"):
        return F.font_for(s or "A", self.WEIGHTS[weight], max(1, self.px(size * self.ts)))

    def width(self, s: str, size: float, weight: str = "Medium") -> float:
        return self.font(s, size, weight).getlength(s) / self.k

    def text(self, x, y, s: str, size: float, color=INK, weight: str = "Medium", anchor: str = "ls") -> float:
        if not s:
            return 0.0
        f = self.font(s, size, weight)
        pos = (self.px(x), self.px(y))
        sw = max(2, int(round(f.size * 0.09)))
        ImageDraw.Draw(self.halo).text(pos, s, font=f, fill=(*HALO, 255), anchor=anchor, stroke_width=sw,
                                       stroke_fill=(*HALO, 255))
        d = ImageDraw.Draw(self.textl)
        d.text(pos, s, font=f, fill=(*color, 255), anchor=anchor)
        bb = d.textbbox(pos, s, font=f, anchor=anchor)
        self.text_boxes.append(bb)
        self.strings.append(s)
        self.min_text_px = min(self.min_text_px, f.size)
        return f.getlength(s) / self.k

    def wrap(self, s: str, size: float, max_w: float, weight: str = "Medium") -> list:
        """Break a name into lines that fit max_w (prefer _ . - space / boundaries). Never drops characters."""
        if self.width(s, size, weight) <= max_w:
            return [s]
        if ", " in s:  # lists of names: break between names first
            out, cur = [], ""
            for chunk in re.split(r"(?<=, )", s):
                if self.width(cur + chunk, size, weight) <= max_w:
                    cur += chunk
                    continue
                if cur:
                    out.append(cur.rstrip())
                cur = ""
                if self.width(chunk, size, weight) <= max_w:
                    cur = chunk
                else:
                    sub = self.wrap(chunk.rstrip(), size, max_w, weight)
                    out += sub[:-1]
                    cur = sub[-1] + (" " if chunk.endswith(" ") else "")
            if cur.strip():
                out.append(cur.rstrip())
            return out
        parts = re.findall(r"[^_.\- /]+[_.\- /]?|[_.\- /]", s)
        lines, cur = [], ""
        for p in parts:
            if self.width(cur + p, size, weight) <= max_w:
                cur += p
                continue
            if cur:
                lines.append(cur)
                cur = ""
            while self.width(p, size, weight) > max_w and len(p) > 1:  # very long token: hard break
                n = len(p)
                while n > 1 and self.width(p[:n], size, weight) > max_w:
                    n -= 1
                lines.append(p[:n])
                p = p[n:]
            cur = p
        if cur:
            lines.append(cur)
        return lines

    def text_block(self, x, y, s: str, size: float, max_w: float, color=INK2, weight="Medium", draw=True) -> float:
        """Wrapped text; y = top. Returns the height used."""
        lh = size * self.ts * 1.32
        lines = self.wrap(s, size, max_w, weight)
        if draw:
            for i, ln in enumerate(lines):
                self.text(x, y + size * self.ts * 0.98 + i * lh, ln, size, color, weight)
        return lh * len(lines)

    def vector(self, layer: str, rect: Rect, fn: Callable, ss: int = 2):
        x0, y0 = self.px(rect.x), self.px(rect.y)
        pw, ph = max(1, self.px(rect.r) - x0), max(1, self.px(rect.b) - y0)
        big = Image.new("RGBA", (pw * ss, ph * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        f = self.k * ss
        fn(d, lambda x: (x - rect.x) * f, lambda y: (y - rect.y) * f, lambda w: max(1, int(round(w * f))))
        small = big.resize((pw, ph), Image.BOX)
        getattr(self, layer).alpha_composite(small, (x0, y0))
        return small, (x0, y0)

    def add_mask(self, im: Image.Image, pos=(0, 0)):
        a = np.asarray(im.getchannel("A"))
        x, y = pos
        H, W = self.mask.shape
        h, w = a.shape
        x1, y1 = min(W, x + w), min(H, y + h)
        if x1 <= max(0, x) or y1 <= max(0, y):
            return
        sub = a[max(0, -y):y1 - y, max(0, -x):x1 - x]
        self.mask[max(0, y):y1, max(0, x):x1] = np.maximum(self.mask[max(0, y):y1, max(0, x):x1], sub)

    def pbox(self, r: Rect):
        return (self.px(r.x), self.px(r.y), self.px(r.r), self.px(r.b))

    CLUSTER_GAP = 0.12  # an empty gap wider than this share of the drawing separates figures
    CLUSTER_MIN_SHARE = 0.03  # clusters with less of the drawn pixels get no motif of their own

    def _hide_targets(self, box) -> list:
        """Pixel boxes of the separate structures actually drawn inside box, largest first (the artwork is
        sized to each). Figures split by a wide empty gap (e.g. selected parts far apart, UV islands in
        different corners) each get their own box, so none is left without a motif; tiny specks are
        ignored. Very small content gets a minimum box (~22 % of the page) so the frame stays recognisable."""
        x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(self.res, box[2]), min(self.res, box[3])
        m = self.mask > 40

        def tight(t):
            ys, xs = np.nonzero(m[t[1]:t[3], t[0]:t[2]])
            if not len(xs):
                return None
            return [t[0] + xs.min(), t[1] + ys.min(), t[0] + xs.max() + 1, t[1] + ys.max() + 1]

        def cut(t, depth=0):
            sub = m[t[1]:t[3], t[0]:t[2]]
            if depth < 6:
                for axis in (0, 1):  # 0: gap between columns, 1: gap between rows
                    occ = sub.any(axis=axis)
                    n = len(occ)
                    runs, start = [], None
                    for i, v in enumerate(list(occ) + [False]):
                        if v and start is None:
                            start = i
                        elif not v and start is not None:
                            runs.append((start, i))
                            start = None
                    gaps = [runs[k + 1][0] - runs[k][1] for k in range(len(runs) - 1)]
                    if not gaps or max(gaps) < self.CLUSTER_GAP * n:
                        continue
                    groups, cur = [], [runs[0]]
                    for k, g in enumerate(gaps):
                        if g >= self.CLUSTER_GAP * n:
                            groups.append(cur)
                            cur = []
                        cur.append(runs[k + 1])
                    groups.append(cur)
                    out = []
                    for gr in groups:
                        a, b = gr[0][0], gr[-1][1]
                        part = [t[0] + a, t[1], t[0] + b, t[3]] if axis == 0 else [t[0], t[1] + a, t[2], t[1] + b]
                        part = tight(part)
                        if part:
                            out += cut(part, depth + 1)
                    return out
            return [(t, int(sub.sum()))]

        whole = tight([x0, y0, x1, y1])
        if whole is None:
            return [(x0, y0, x1, y1)]
        clusters = sorted(cut(whole), key=lambda c: -c[1])
        total = max(1, sum(c[1] for c in clusters))
        keep = [t for t, n in clusters if n >= self.CLUSTER_MIN_SHARE * total] or [clusters[0][0]]
        mn = self.px(520)
        out = []
        for t in keep:
            t = list(t)
            for a, b, lo, hi in ((0, 2, x0, x1), (1, 3, y0, y1)):
                if t[b] - t[a] < mn:
                    c = (t[a] + t[b]) / 2
                    t[a], t[b] = int(max(lo, c - mn / 2)), int(min(hi, c + mn / 2))
            out.append(tuple(t))
        return out

    def _hide_target(self, box):
        """The largest separate structure drawn inside box (see _hide_targets)."""
        return self._hide_targets(box)[0]

    def _dim_background(self):
        """Lighten the background drawing only right under the text and tree connectors, so the
        names read clearly while the bone layout stays visible everywhere else."""
        a = np.maximum(np.asarray(self.textl.getchannel("A")), np.asarray(self.top.getchannel("A")))
        m = Image.fromarray(max_filter(a, max(1, self.px(7))))
        m = np.asarray(m.filter(ImageFilter.GaussianBlur(max(1.0, self.px(6))))).astype(np.float32) / 255.0
        keep = 1.0 - 0.72 * np.clip(m * 1.4, 0, 1)
        for name in ("under", "lines"):
            arr = np.asarray(getattr(self, name)).copy()
            arr[..., 3] = (arr[..., 3].astype(np.float32) * keep).astype(np.uint8)
            setattr(self, name, Image.fromarray(arr, "RGBA"))

    # -- protection motif
    def _render_protection(self, area: Rect, seed: int, regions=(), hide: Optional[Rect] = None):
        """One motif inside the design rect area (content outside it is ignored)."""
        fb = self.pbox(area)
        content = np.zeros_like(self.mask)
        x0, y0, x1, y1 = max(0, fb[0]), max(0, fb[1]), fb[2], fb[3]
        content[y0:y1, x0:x1] = self.mask[y0:y1, x0:x1]
        inp = P.Inputs(size=self.res, figure_box=fb, content=content,
                       lines=np.asarray(self.lines.getchannel("A")),
                       forbidden=list(self.text_boxes) + [self.pbox(r) for r in self.forbid_rects],
                       keep_points=[(self.px(x), self.px(y)) for x, y in self.keep_points],
                       avoid=self.avoid, seed=seed, regions=[self.pbox(r) for r in regions])
        targets = self._hide_targets(self.pbox(hide or area))
        if self.opts.protection == "custom_image":
            art, details = self.custom_art
            if not content.any():
                return None, dict(details, design="custom_image", applied=False, reason="図形のない領域")
            render = lambda t: P.render_image_frame(inp, t, "custom_image", art, size_share=self.opts.protection_size / 100)
        else:
            render = lambda t: P.render(self.opts.protection, inp, self.k, target=t, opacity=self.opts.opacity,
                                        size_share=self.opts.protection_size / 100)
        # one motif per separate figure (same seed: the same tone on the whole page)
        layer, metrics, per = None, None, []
        for t in targets:
            lay, mt = render(t)
            per.append(mt)
            if lay is None:
                continue
            if layer is None:
                layer, metrics = lay, mt
            else:
                layer.alpha_composite(lay)
        if metrics is None:
            metrics = per[0]
        if len(targets) > 1:
            metrics = dict(metrics, clusters=len(targets), clusters_protected=sum(1 for mt in per if mt.get("applied")),
                           cluster_boxes=[mt.get("frame_box") for mt in per])
        if self.opts.protection == "custom_image":
            metrics.update(details)
            if self.opts.opacity and (layer is None or not np.any((np.asarray(layer.getchannel("A")) > 0) & (content > 0))):
                raise ValueError("カスタム画像が図形と重なりません。画像を選び直してください")
        return layer, metrics

    def _protect_each_region(self, base: Image.Image, seed: int):
        """UV pages with several layouts: every tile gets its own motif, sized to the UV drawn in
        that tile. (One motif for the whole page lands on one tile and leaves the others bare.)"""
        layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        per = []
        for i, r in enumerate(self.protect_regions):
            x0, y0, x1, y1 = self.pbox(r)
            if not (self.mask[max(0, y0):y1, max(0, x0):x1] > 40).any():
                per.append({"applied": False, "reason": "nothing drawn in this tile", "tile": i})
                continue
            lay, m = self._render_protection(r, seed + 7919 * (i + 1), hide=r)
            m = dict(m, tile=i)
            if lay is None and self.opts.protection != "custom_image":  # artwork could not be placed (e.g. file missing): still protect with the frame artwork
                lay, m2 = self._render_protection_frame(r, seed + 7919 * (i + 1))
                if lay is not None:
                    m = dict(m2, tile=i, fallback_from=m.get("design"))
            if lay is not None:
                layer.alpha_composite(lay)
            per.append(m)
        done = [m for m in per if m.get("applied")]
        if not done:
            self.protection = {"design": self.opts.protection, "applied": False, "reason": "no placement in any tile",
                               "regions": per}
            return
        base.alpha_composite(layer)
        self.protection_layer = layer
        agg = dict(done[0])
        agg.pop("tile", None)
        for key, fn in (("on_content", min), ("opaque_on_content", min), ("placement_tier", min),
                        ("content_covered", max), ("opaque_area_of_content", max), ("opaque_over_lines", min)):
            vals = [m[key] for m in done if key in m]
            if vals:
                agg[key] = fn(vals)
        A = np.asarray(layer.getchannel("A"))
        agg.update(design=self.opts.protection, applied=True, area="each_tile", regions=per,
                   tiles_protected=len(done), tiles_with_uv=sum(1 for m in per if m.get("reason") != "nothing drawn in this tile"),
                   opaque_px=int((A == 255).sum()), translucent_px=int(((A > 0) & (A < 255)).sum()))
        self.protection = agg

    def _render_protection_frame(self, area: Rect, seed: int):
        fb = self.pbox(area)
        content = np.zeros_like(self.mask)
        content[max(0, fb[1]):fb[3], max(0, fb[0]):fb[2]] = self.mask[max(0, fb[1]):fb[3], max(0, fb[0]):fb[2]]
        inp = P.Inputs(size=self.res, figure_box=fb, content=content, lines=np.asarray(self.lines.getchannel("A")),
                       forbidden=list(self.text_boxes), seed=seed)
        return P.render("image_frame", inp, self.k, target=self._hide_target(fb), opacity=self.opts.opacity, size_share=self.opts.protection_size / 100)

    # -- final assembly: transparent master, white = master over #FFFFFF
    def finalize(self, seed: int):
        """Transparent master + white version. The protection motif is composited on top of the
        drawing (lines are never weakened), below the text it never touches."""
        if self.dim_under_text:
            self._dim_background()
        base = self.under.copy()
        if not self.structure_above_motif:
            base.alpha_composite(self.lines)
            base.alpha_composite(self.top)
        self.protection = {"design": self.opts.protection, "applied": False, "reason": "no figure on this page"}
        if getattr(self, "no_protection", False):  # 04: a text list - readability first, no motif
            self.protection["reason"] = "text-only page (names list)"
        elif self.opts.protection == "none":  # customise: watermark switched off
            self.protection["reason"] = "turned off in customise"
        elif len(self.protect_regions) > 1:
            self._protect_each_region(base, seed)
        else:
            areas = [a for a in (self.protect_area, self.figures[0] if self.figures else None) if a is not None]
            for i, area in enumerate(areas):  # preferred area first (03: the free channel), then the figure
                if i and area == areas[0]:
                    continue
                layer, m = self._render_protection(area, seed, regions=self.protect_regions,
                                                   hide=self.hide_area or area)
                self.protection = m
                if layer is not None:
                    base.alpha_composite(layer)
                    self.protection_layer = layer
                    self.protection["area"] = "preferred" if i == 0 else "figure"
                    break
        if self.structure_above_motif:  # bone structure stays on top of the motif (only the silhouette is under it)
            base.alpha_composite(self.lines)
            base.alpha_composite(self.top)
        h = self.halo.getchannel("A").filter(ImageFilter.GaussianBlur(max(0.8, 2.0 * self.k)))
        hl = Image.new("RGBA", base.size, (*HALO, 0))
        hl.putalpha(h.point(lambda v: min(255, int(v * 1.1))))
        base.alpha_composite(hl)
        base.alpha_composite(self.textl)
        # fully transparent pixels: neutral RGB (no dark fringe in editors that ignore alpha)
        arr = np.asarray(base).copy()
        arr[arr[..., 3] == 0, :3] = 255
        transparent = Image.fromarray(arr, "RGBA")
        white = Image.new("RGBA", transparent.size, (255, 255, 255, 255))
        white.alpha_composite(transparent)
        return transparent, white


# ----------------------------------------------------------------------------- figure helpers


def _sliding_max(a: np.ndarray, r: int, axis: int) -> np.ndarray:
    """Max over [i - r, i + r] along axis (zero outside), in O(log r) numpy passes."""
    k = 2 * r + 1
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r, r)
    m = np.pad(a, pad)
    n = a.shape[axis]
    w = 1
    while w * 2 <= k:  # m[i] = max over [i, i + 2w)
        sl = m.shape[axis] - w
        m = np.maximum(np.take(m, range(0, sl), axis=axis), np.take(m, range(w, w + sl), axis=axis))
        w *= 2
    return np.maximum(np.take(m, range(0, n), axis=axis), np.take(m, range(k - w, k - w + n), axis=axis))


def max_filter(a: np.ndarray, r: int) -> np.ndarray:
    """Same result as PIL ImageFilter.MaxFilter(2r + 1) on a uint8 channel, many times faster
    (separable square window, doubling instead of a per-pixel rank search)."""
    if r <= 0:
        return a.copy()
    return _sliding_max(_sliding_max(np.asarray(a), r, 0), r, 1)


def content_bbox(im: Image.Image, margin: float = 0.02):
    b = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if b is None:
        return None
    m = int(max(b[2] - b[0], b[3] - b[1]) * margin)
    return (max(b[0] - m, 0), max(b[1] - m, 0), min(b[2] + m, im.width), min(b[3] + m, im.height))


def fit(iw, ih, area: Rect, crop=None):
    cx0, cy0, cx1, cy1 = crop or (0, 0, iw, ih)
    cw, ch = cx1 - cx0, cy1 - cy0
    s = min(area.w / cw, area.h / ch)
    ox = area.x + (area.w - cw * s) / 2 - cx0 * s
    oy = area.y + (area.h - ch * s) / 2 - cy0 * s
    return s, ox, oy


def placed_rect(tr, crop) -> Rect:
    s, ox, oy = tr
    return Rect(ox + crop[0] * s, oy + crop[1] * s, (crop[2] - crop[0]) * s, (crop[3] - crop[1]) * s)


def silhouette(sh: Sheet, img: Image.Image, tr, clip: Rect, alpha: float = 0.72, color=FILL, keep_rgb=False):
    s, ox, oy = tr
    W, H = max(1, sh.px(img.width * s)), max(1, sh.px(img.height * s))
    src = img.resize((W, H), Image.LANCZOS)
    a = src.getchannel("A").point(lambda v: int(v * alpha))
    lay = src.copy() if keep_rgb else Image.new("RGBA", (W, H), (*color, 0))
    lay.putalpha(a)
    full = Image.new("RGBA", sh.under.size, (0, 0, 0, 0))
    full.paste(lay, (sh.px(ox), sh.px(oy)))
    cb = sh.pbox(clip)
    cm = Image.new("L", full.size, 0)
    ImageDraw.Draw(cm).rectangle(cb, fill=255)
    full.putalpha(Image.fromarray(np.minimum(np.asarray(full.getchannel("A")), np.asarray(cm))))
    sh.under.alpha_composite(full)
    sh.add_mask(full)


def wire(sh: Sheet, segs: np.ndarray, iw: int, ih: int, tr, clip: Rect, color=WIRE, alpha=None, width=None):
    s, ox, oy = tr
    if not len(segs):
        return
    P = np.empty_like(segs, dtype=np.float64)
    P[:, 0] = ox + segs[:, 0] * iw * s
    P[:, 1] = oy + segs[:, 1] * ih * s
    P[:, 2] = ox + segs[:, 2] * iw * s
    P[:, 3] = oy + segs[:, 3] * ih * s
    # adapt to density: many short edges -> slightly lighter/thinner so dense areas don't turn solid
    L = float(np.median(np.hypot(P[:, 2] - P[:, 0], P[:, 3] - P[:, 1])))
    if alpha is None:
        alpha = int(np.clip(130 + L * 9, 150, 235))
    if width is None:
        width = float(np.clip(0.75 + L * 0.03, 0.85, 1.6))

    def fn(d, X, Y, W):
        Q = P.copy()
        Q[:, 0], Q[:, 2] = X(Q[:, 0]), X(Q[:, 2])
        Q[:, 1], Q[:, 3] = Y(Q[:, 1]), Y(Q[:, 3])
        w = W(width)
        col = (*color, alpha)
        for x0, y0, x1, y1 in Q.tolist():
            d.line((x0, y0, x1, y1), fill=col, width=w)

    sh.vector("lines", clip, fn)


def model_label(sh: Sheet) -> float:
    if sh.opts.label:
        h = sh.text_block(M, M - 10, sh.opts.label, T_MODEL, DESIGN - 2 * M, INK, "SemiBold")
        return M + h + 24
    return M


def stat_block(sh: Sheet, x: float, y: float, w: float, items: list) -> float:
    """Label left / value right, one per row. Returns height."""
    row = max(T_VALUE, T_ITEM) * sh.ts * 1.5
    for i, (label, value) in enumerate(items):
        base = y + row * i + T_VALUE * sh.ts
        sh.text(x, base, label, T_ITEM, INK2)
        sh.text(x + w, base, value, T_VALUE, INK, "SemiBold", anchor="rs")
    return row * len(items)


def stat_band(sh: Sheet, y: float, items: list, cols: Optional[int] = None) -> float:
    """Counts side by side in one band (label then value). Returns height."""
    cw = 640 if cols else (DESIGN - 2 * M) / len(items)  # cols: compact fixed spacing
    base = y + T_VALUE * sh.ts
    for i, (label, value) in enumerate(items):
        x = M + i * cw
        lw = sh.text(x, base, label, T_ITEM, INK2)
        sh.text(x + lw + 24, base, value, T_VALUE, INK, "SemiBold")
    return T_VALUE * sh.ts * 1.5


def heading(sh: Sheet, x: float, y: float, s: str, w: float) -> float:
    return sh.text_block(x, y, s, T_HEAD, w, INK, "SemiBold") + 18


# ----------------------------------------------------------------------------- trees


@dataclass
class Row:
    depth: int
    name: str
    kind: str  # mesh | armature | empty | other | bone | bone_nd | more
    right: str = ""
    parent: int = -1
    swatch: Optional[tuple] = None
    link: bool = False  # right value is a skin (Armature modifier) reference


def hierarchy_rows(an: Analysis) -> list:
    nodes = (an.raw.get("hierarchy") or {}).get("nodes") or []
    by = {n["name"]: n for n in nodes}
    kids, roots = {}, []
    for n in nodes:
        p = n.get("parent")
        if p and p in by:
            kids.setdefault(p, []).append(n)
        else:
            roots.append(n)
    order = {"ARMATURE": 0, "EMPTY": 1, "MESH": 2}
    rows: list = []

    def walk(n, depth, parent_idx):
        t = n["type"]
        kind = {"MESH": "mesh", "ARMATURE": "armature", "EMPTY": "empty"}.get(t, "other")
        name = n["name"] + (f"  (bone: {n['parent_bone']})" if n.get("parent_bone") else "")
        rows.append(Row(depth, name, kind, "", parent_idx))
        rows[-1].node = n  # type: ignore[attr-defined]
        me = len(rows) - 1
        for ch in sorted(kids.get(n["name"], []), key=lambda c: (order.get(c["type"], 3), c["name"].lower())):
            walk(ch, depth + 1, me)

    for r in sorted(roots, key=lambda c: (order.get(c["type"], 3), c["name"].lower())):
        walk(r, 0, -1)
    return rows


def bone_rows(arm) -> list:
    bl = arm.bone_list
    kids = {}
    for i, b in enumerate(bl):
        kids.setdefault(b.parent, []).append(i)
    rows: list = []

    def walk(i, depth, parent_row):
        b = bl[i]
        rows.append(Row(depth, b.name, "bone" if b.deform else "bone_nd", b.humanoid or "", parent_row))
        me = len(rows) - 1
        for c in kids.get(i, []):
            walk(c, depth + 1, me)

    for i in kids.get(None, []):
        walk(i, 0, -1)
    return rows


@dataclass
class Placed:
    row: Row
    lines: list
    h: float
    idx: int  # index in the full row list
    size: float = T_ITEM
    too_long: bool = False


TREE_MAX = 60  # largest tree font (px at 2400)
TREE_MIN = 28  # smallest tree font used for a one-page tree (readable at full size / zoomed)


def geom(size: float) -> dict:
    """Tree geometry derived from the font size (everything scales together)."""
    f = size / 52.0
    return {"indent": 26 * f, "gx": 18 * f, "text": 30 * f, "glyph": 11 * f, "elbow": 12 * f, "line": max(1.4, 2.4 * f),
            "under": max(3.0, 6.0 * f), "swatch": 42 * f, "link": 56 * f, "lh": size * 1.26, "gap": size * 0.3}


def measure_rows(sh: Sheet, rows: list, col_w: float, size: float = T_ITEM, max_lines: int = 3) -> list:
    """Measure every row at `size` (names wrap, never cut). Rows needing more than max_lines => None marker."""
    g = geom(size)
    out = []
    for i, r in enumerate(rows):
        lvl = min(r.depth, MAX_LEVELS)
        x_name = g["gx"] + lvl * g["indent"] + g["text"] + (g["swatch"] if r.swatch else 0)
        rw = (sh.width(r.right, size) + (g["link"] if r.link else 0) + size * 0.5) if r.right else 0
        avail = max(size * 3, col_w - x_name - rw)
        lines = sh.wrap(r.name, size, avail)
        pl = Placed(r, lines, g["lh"] * len(lines) + g["gap"], i)
        pl.size = size
        pl.too_long = len(lines) > max_lines
        out.append(pl)
    return out


def split_columns(placed: list, col_h: float) -> list:
    cols, cur, h = [], [], 0.0
    for p in placed:
        if cur and h + p.h > col_h:
            cols.append(cur)
            cur, h = [], 0.0
        cur.append(p)
        h += p.h
    if cur:
        cols.append(cur)
    return cols


def split_branchwise(placed: list, col_h: float) -> list:
    """Fill columns top to bottom, but break before the shallowest row near the end of a column so
    that branches stay together (a column is at least ~60 % full before it may break early)."""
    cols, cur, h = [], [], 0.0
    i = 0
    while i < len(placed):
        p = placed[i]
        if cur and h + p.h > col_h:
            lo = int(len(cur) * 0.6)
            best = None
            for j in range(len(cur) - 1, max(0, lo) - 1, -1):
                if j == 0:
                    break
                if best is None or cur[j].row.depth < cur[best].row.depth:
                    best = j
            if best is not None and cur[best].row.depth < p.row.depth:
                moved = cur[best:]
                cur = cur[:best]
                cols.append(cur)
                cur = list(moved)
                h = sum(q.h for q in cur)
                continue
            cols.append(cur)
            cur, h = [], 0.0
            continue
        cur.append(p)
        h += p.h
        i += 1
    if cur:
        cols.append(cur)
    return cols


def balanced_columns(placed: list, col_h: float, cols: int) -> list:
    """Contiguous split into <= cols columns, each <= col_h, breaking at the shallowest rows
    (branches stay together); ties go to the most even column heights. Dynamic programming."""
    n = len(placed)
    pre = [0.0]
    for p in placed:
        pre.append(pre[-1] + p.h)
    INF = (10 ** 9, 10 ** 9)
    # best[k][i] = (break_cost, max_height) for the first i rows in k columns
    best = [[INF] * (n + 1) for _ in range(cols + 1)]
    back = [[-1] * (n + 1) for _ in range(cols + 1)]
    best[0][0] = (0, 0.0)
    for k in range(1, cols + 1):
        for i in range(1, n + 1):
            for j in range(i - 1, -1, -1):
                hgt = pre[i] - pre[j]
                if hgt > col_h:
                    break
                prev = best[k - 1][j]
                if prev == INF:
                    continue
                cost = prev[0] + (placed[j].row.depth + 1 if j > 0 else 0)
                cand = (cost, max(prev[1], hgt))
                if cand < best[k][i]:
                    best[k][i] = cand
                    back[k][i] = j
    k = min(range(1, cols + 1), key=lambda kk: best[kk][n])
    if best[k][n] == INF:
        return split_columns(placed, col_h)
    out, i = [], n
    while k > 0 and i > 0:
        j = back[k][i]
        out.append(placed[j:i])
        i, k = j, k - 1
    return out[::-1]


def fit_tree(sh: Sheet, rows: list, rect: Rect, cols_range=(2, 3, 4, 5), max_size=TREE_MAX, min_size=TREE_MIN):
    """Largest font (then fewest columns) at which the whole tree fits in rect without overlap or cuts.
    Names on one line are preferred; wrapping (never cutting) is used only if no one-line layout fits."""
    for max_lines in (1, 2):
        found = []
        top_size = None
        for size in range(int(max_size), int(min_size) - 1, -2):
            if top_size is not None and size < top_size * 0.86:
                break
            for cols in cols_range:
                gap = size * 1.4 if cols > 1 else 0
                col_w = (rect.w - (cols - 1) * gap) / cols
                placed = measure_rows(sh, rows, col_w, size, max_lines=max_lines)
                if any(p.too_long for p in placed):
                    continue
                if len(split_columns(placed, rect.h)) <= cols:  # feasible (greedy fill is optimal for this)
                    columns = balanced_columns(placed, rect.h, cols)
                    cost = sum(c[0].row.depth for c in columns[1:])
                    found.append((cost, -size, cols, {"size": size, "cols": cols, "col_w": col_w, "gap": gap,
                                                      "columns": columns, "wrapped": max_lines > 1}))
                    top_size = top_size or size
                    break  # fewest columns for this size
        if found:
            # shallow breaks keep branches together; among those prefer the larger font
            min_cost = min(f[0] for f in found)
            ok = [f for f in found if f[0] <= min_cost + 1]
            return sorted(ok, key=lambda f: (f[1], f[0]))[0][3]
    return None


def draw_fitted(sh: Sheet, rect: Rect, fit: dict):
    for ci, c in enumerate(fit["columns"]):
        draw_tree(sh, Rect(rect.x + ci * (fit["col_w"] + fit["gap"]), rect.y, fit["col_w"], rect.h), c)


def glyph(d, kind, cx, cy, r, Wd, swatch=None):
    hal = (*HALO, 255)
    if swatch:
        d.rounded_rectangle((cx - r, cy - r, cx + r, cy + r), r * 0.3, fill=(*swatch, 255), outline=hal, width=Wd(2))
        return
    if kind == "mesh":
        d.polygon([(cx, cy - r), (cx + r, cy + r * 0.85), (cx - r, cy + r * 0.85)], fill=(*INK2, 255), outline=hal)
    elif kind == "armature":
        d.polygon([(cx, cy - r * 1.15), (cx + r * 1.15, cy), (cx, cy + r * 1.15), (cx - r * 1.15, cy)], fill=(*ACCENT, 255),
                  outline=hal)
    elif kind == "bone":
        d.ellipse((cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8), fill=(*ACCENT, 255), outline=hal, width=Wd(1.5))
    elif kind == "bone_nd":
        d.ellipse((cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8), fill=(*HALO, 255), outline=(*INK2, 255), width=Wd(3))
    elif kind == "more":
        return
    else:
        d.ellipse((cx - r * 0.7, cy - r * 0.7, cx + r * 0.7, cy + r * 0.7), outline=(*INK2, 255), width=Wd(3))


def link_icon(d, x, cy, Wd, X, Y, f: float = 1.0):
    """Skin reference marker: two linked rings (accent)."""
    r = 11 * f
    for dx in (0, 16 * f):
        d.ellipse((X(x + dx - r), Y(cy - r), X(x + dx + r), Y(cy + r)), outline=(*ACCENT, 255), width=Wd(4 * f))


def draw_tree(sh: Sheet, rect: Rect, col: list, size: Optional[float] = None, base: int = 0):
    """Inspector-style tree (indent, elbow connectors, node icons). Parent links only inside the column."""
    if not col:
        return
    size = size or getattr(col[0], "size", T_ITEM)
    g = geom(size)
    f = size / 52.0
    sh.forbid_rects.append(Rect(rect.x, rect.y, rect.w, sum(p.h for p in col)))  # used extent only
    sh.min_tree_px = min(getattr(sh, "min_tree_px", 10 ** 9), sh.px(size))
    pos = {}
    y = rect.y
    for p in col:
        pos[p.idx] = y
        y += p.h
    first_line = size * 0.65

    def cy(p):
        return pos[p.idx] + first_line

    def gx(depth):  # base: the column's indentation starts at this depth (continued branches)
        return rect.x + min(max(0, depth - base), MAX_LEVELS) * g["indent"] + g["gx"]

    def fn(d, X, Y, Wd):
        by_idx = {p.idx: p for p in col}
        for col_, w in (((*HALO, 170), Wd(g["under"])), ((*INK2, 210), Wd(g["line"]))):  # light underlay: readable on dark
            for p in col:
                par = by_idx.get(p.row.parent)
                if par is None or p.row.kind == "more":
                    continue
                px_, x_ = gx(par.row.depth), gx(p.row.depth)
                d.line((X(px_), Y(cy(par) + g["elbow"]), X(px_), Y(cy(p))), fill=col_, width=w)
                d.line((X(px_), Y(cy(p)), X(x_ - g["elbow"]), Y(cy(p))), fill=col_, width=w)
            for p in col:  # parent is in an earlier column/page: the branch continues from the top
                if p.row.parent < 0 or p.row.parent in by_idx or p.row.kind == "more" or p.row.depth == 0:
                    continue
                px_, x_ = gx(p.row.depth - 1), gx(p.row.depth)
                d.line((X(px_), Y(rect.y - g["elbow"]), X(px_), Y(cy(p))), fill=col_, width=w)
                d.line((X(px_), Y(cy(p)), X(x_ - g["elbow"]), Y(cy(p))), fill=col_, width=w)
        for p in col:
            glyph(d, p.row.kind, X(gx(p.row.depth)), Y(cy(p)), Wd(g["glyph"]), Wd, p.row.swatch)
            if p.row.link and p.row.right:
                rw = sh.width(p.row.right, size)
                link_icon(d, rect.r - rw - g["link"] + 4 * f, cy(p), Wd, X, Y, f)

    sh.vector("top", Rect(rect.x - 30, rect.y - 30, rect.w + 60, rect.h + 60), fn)
    for p in col:
        x = gx(p.row.depth) + g["text"] - g["gx"] + g["gx"] * 0.6
        if p.row.kind == "more":
            x = rect.x
        for i, ln in enumerate(p.lines):
            sh.text(x, pos[p.idx] + size * 0.98 + i * g["lh"], ln, size,
                    INK2 if p.row.kind in ("bone_nd", "more", "ref") else INK,
                    "SemiBold" if p.row.kind == "armature" else "Medium")
        if p.row.right:
            sh.text(rect.r, pos[p.idx] + size * 0.98, p.row.right, size,
                    ACCENT if (p.row.kind.startswith("bone") or p.row.link) else INK2, anchor="rs")


def tree_page(new_sheet, kind: str, title: str, rows: list, cols_range=(2, 3, 4, 5)) -> list:
    """The whole tree on ONE page at the largest font that fits (2-5 columns, branch-aware).
    Only if it cannot fit at TREE_MIN does it continue on further pages (reason kept in notes)."""
    sh = new_sheet(kind)
    top = model_label(sh)
    head_h = heading(sh, M, top, title, DESIGN - 2 * M) + 14
    rect = Rect(M, top + head_h, DESIGN - 2 * M, BOTTOM - top - head_h)
    fit = fit_tree(sh, rows, rect, cols_range)
    if fit:
        draw_fitted(sh, rect, fit)
        sh.tree_layout = {"title": title, "rows": len(rows), "font_px_at_2400": fit["size"], "columns": fit["cols"],
                          "pages": 1}
        return [sh]
    # does not fit even at the minimum size in 5 columns: continue on more pages, never smaller
    reason = f"{len(rows)} rows do not fit on one page at >= {TREE_MIN}px in up to 5 columns"
    cols = max(cols_range)
    gap = TREE_MIN * 1.4
    col_w = (rect.w - (cols - 1) * gap) / cols
    columns = split_branchwise(measure_rows(sh, rows, col_w, TREE_MIN, max_lines=4), rect.h)
    pages = [columns[i:i + cols] for i in range(0, len(columns), cols)]
    out = []
    for pi, pcols in enumerate(pages):
        page = sh if pi == 0 else new_sheet(kind)
        if pi > 0:
            t = model_label(page)
            heading(page, M, t, f"{title} ({pi + 1}/{len(pages)})", DESIGN - 2 * M)
        draw_fitted(page, rect, {"columns": pcols, "col_w": col_w, "gap": gap})
        page.tree_layout = {"title": title, "rows": len(rows), "font_px_at_2400": TREE_MIN, "columns": cols,
                            "pages": len(pages), "split_reason": reason}
        page.notes.append("TREE_SPLIT: " + reason)
        out.append(page)
    return out


def tree_in_area(sh: Sheet, new_sheet, kind: str, rect: Rect, rows: list, cont_title: str) -> list:
    """Whole tree inside rect at the largest size that fits (1-2 columns, >= 34px); otherwise the
    upper levels stay here and the complete tree gets its own page."""
    fit = fit_tree(sh, rows, rect, cols_range=(1, 2), max_size=T_ITEM, min_size=34)
    if fit:
        draw_fitted(sh, rect, fit)
        sh.tree_layout = {"title": cont_title, "rows": len(rows), "font_px_at_2400": fit["size"], "columns": fit["cols"],
                          "pages": 1}
        return []
    size = 34
    placed = measure_rows(sh, rows, rect.w, size)
    g = geom(size)
    more_h = g["lh"] + g["gap"]
    keep = []
    for maxd in range(MAX_LEVELS + 4, -1, -1):
        keep = [p for p in placed if p.row.depth <= maxd]
        if sum(p.h for p in keep) + more_h <= rect.h:
            break
    while keep and sum(p.h for p in keep) + more_h > rect.h:
        keep.pop()
    hidden = len(placed) - len(keep)
    more = Placed(Row(0, f"+{hidden} → 続きのページ", "more"), [f"+{hidden} → 続きのページ"], more_h, -1)
    more.size = size
    draw_tree(sh, rect, keep + [more], size)
    return tree_page(new_sheet, kind, cont_title, rows)


# ----------------------------------------------------------------------------- 01 topology


def topology_stats(an: Analysis, opts: Optional[ComposeOptions] = None) -> list:
    """Counts of 01. Materials = distinct materials really assigned to faces ("—" if not measured)."""
    o = opts or ComposeOptions()
    t = an.totals
    items = []
    if o.show_topology_stats:
        items += [("Triangles", fmt_int(t.triangles if t else None)), ("Vertices", fmt_int(t.vertices if t else None)),
                  ("Mesh Objects", fmt_int(t.objects if t else None))]
    if o.show_material_count:
        items.append(("Materials", fmt_int(an.materials_used)))
    return items


STAT_W = 760  # width of the counts block (label left, value right)


def page_topology(an: Analysis, opts: ComposeOptions, new_sheet) -> list:
    """01. Elements that are switched off free their space: without the tree the wireframe grows,
    without the wireframe the counts and the tree use the whole page."""
    show_wire, show_tree = opts.show_wireframe, opts.show_mesh_tree
    stats = topology_stats(an, opts)
    if not (show_wire or show_tree or stats):
        return []
    sh = new_sheet("01_topology")
    top = model_label(sh)
    rows = hierarchy_rows(an)
    stat_h = len(stats) * max(T_VALUE, T_ITEM) * sh.ts * 1.5
    tree_rect = None
    if not show_wire:
        y = top
        if stats:
            y += stat_block(sh, M, y, STAT_W, stats) + 56
        if show_tree:
            y += heading(sh, M, y, "メッシュ階層", DESIGN - 2 * M)
            tree_rect = Rect(M, y, DESIGN - 2 * M, BOTTOM - y)
        extra = tree_in_area(sh, new_sheet, "01_topology", tree_rect, rows, "メッシュ階層") if tree_rect else []
        return [sh] + extra
    clay = load_rgba(an.view_file("main", "clay"))
    mv = an.view("main") or {}
    crop = content_bbox(clay) if clay is not None else None
    aspect = ((crop[2] - crop[0]) / max(1, crop[3] - crop[1])) if crop else 1.0
    if not show_tree and not stats:  # wireframe only: the whole page
        main = Rect(M, top, DESIGN - 2 * M, BOTTOM - top)
    elif aspect <= 1.15:  # tall or square: wireframe left, tree + counts right
        side_w = DESIGN - 2 * M - 1440 - 72
        if not show_tree:  # counts only: as narrow as their text, the wireframe takes the rest
            need = max(sh.width(lb, T_ITEM) + 48 + sh.width(v, T_VALUE, "SemiBold") for lb, v in stats)
            side_w = min(side_w, need)
        main = Rect(M, top, DESIGN - 2 * M - side_w - 72, BOTTOM - top)
        cx = main.r + 72
        col = Rect(cx, top, DESIGN - M - cx, BOTTOM - top)
        y = col.y
        if stats:
            y += stat_block(sh, col.x, col.y, col.w, stats) + 56
        if show_tree:
            y += heading(sh, col.x, y, "メッシュ階層", col.w)
            tree_rect = Rect(col.x, y, col.w, BOTTOM - y)
    else:  # wide: wireframe on top, tree left + counts right below
        below = (760 if show_tree else stat_h + 64)
        h_main = min(BOTTOM - top - below, (DESIGN - 2 * M) / aspect * 1.04) if show_tree else BOTTOM - top - below
        main = Rect(M, top, DESIGN - 2 * M, max(900, h_main))
        y0 = main.b + 64
        if stats:
            stat_block(sh, DESIGN - M - STAT_W, y0, STAT_W, stats)
        if show_tree:
            tw = DESIGN - 2 * M - (STAT_W + 96 if stats else 0)
            y = y0 + heading(sh, M, y0, "メッシュ階層", tw)
            tree_rect = Rect(M, y, tw, BOTTOM - y)
    sh.figures.append(main)
    if clay is not None:
        tr = fit(clay.width, clay.height, main, crop)
        silhouette(sh, clay, tr, main)
        wf = mv.get("wire_file")
        if wf and (an.base_dir / wf).exists():
            wire(sh, load_npy(an.base_dir / wf), clay.width, clay.height, tr, main)
        else:
            sh.text_block(main.x + 40, main.y + main.h / 2, "エッジ数が上限を超えたため、ワイヤーフレームは描画していません", T_ITEM,
                          main.w - 80)
        sh.figures[0] = placed_rect(tr, crop)
    extra = tree_in_area(sh, new_sheet, "01_topology", tree_rect, rows, "メッシュ階層") if tree_rect else []
    return [sh] + extra


# ----------------------------------------------------------------------------- 02 uv


UV_PER_PAGE = 4  # 2 x 2: at most four UV layouts per page
T_UV_NAME = 54
T_UV_META = 44


def uv_pages_plan(groups: list) -> list:
    """Every UV group, four per page (2 x 2), in a stable order (largest first). Nothing is dropped."""
    return [groups[i:i + UV_PER_PAGE] for i in range(0, len(groups), UV_PER_PAGE)]


def texture_res(an: Analysis, group) -> str:
    if not group.base_image:
        return ""
    t = next((t for t in an.textures if t.name == group.base_image), None)
    if t and t.width and t.height:
        return f"{t.width}×{t.height}"
    return ""


def uv_caption(sh: Sheet, an: Analysis, g, x, y, w, draw=True) -> float:
    """Compact cell caption. Line 1: group name | islands. Line 2: UV map | texture size.
    Then the meshes (wrapped, never cut). Returns the height."""
    n = fmt_int(g.islands)
    isl = f"{n} island" if g.islands == 1 else f"{n} islands"
    iw = sh.width(isl, T_UV_META, "SemiBold") + 28
    h = sh.text_block(x, y, g.material, T_UV_NAME, max(200, w - iw), INK, "SemiBold", draw=draw)
    if draw:
        sh.text(x + w, y + T_UV_NAME * sh.ts * 0.98, isl, T_UV_META, ACCENT, "SemiBold", anchor="rs")
    y2 = y + h + 2
    right = ""
    tres = texture_res(an, g)
    if tres:
        right = f"Texture {tres}"
    if g.oob_faces:
        right = (right + "  ·  " if right else "") + f"0–1 範囲外 {fmt_int(g.oob_faces)}"
    rw = sh.width(right, T_UV_META) + 28 if right else 0
    h2 = sh.text_block(x, y2, "UV: " + ", ".join(g.uv_maps), T_UV_META, max(200, w - rw), INK2, draw=draw)
    if draw and right:
        sh.text(x + w, y2 + T_UV_META * sh.ts * 0.98, right, T_UV_META, INK2, anchor="rs")
    h += 2 + h2
    h += sh.text_block(x, y + h, "Mesh: " + ", ".join(g.objects), T_UV_META, w, INK2, draw=draw)
    return h + 18


def uv_texture_preview(an: Analysis, group) -> Optional[Image.Image]:
    """The base-colour preview the worker saved for this UV group (RGBA, top row = v 1), or None."""
    f = getattr(group, "texture_preview", None)
    if not f:
        return None
    p = an.base_dir / f
    try:
        rgba = load_npz(p)["rgba"]
        if rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.dtype != np.uint8 or not rgba.size:
            return None
        return Image.fromarray(rgba, "RGBA")
    except Exception:
        return None


def paint_uv_texture(sh: Sheet, tex: Image.Image, coverage: Image.Image, pos) -> None:
    """Customise "UVの奥にテクスチャの色": the texture colour, clipped to the UV islands (coverage =
    the island fill drawn into the under layer), below the UV lines. Transparent texels keep the plain fill."""
    pw, ph = coverage.size
    under = Image.new("RGBA", (pw, ph), (*UVFILL, 255))
    under.alpha_composite(tex.resize((pw, ph), Image.LANCZOS))
    a = np.asarray(coverage.getchannel("A"), np.float32)
    a = np.clip(a * (255.0 / 170.0), 0, 255).astype(np.uint8)  # island fill is drawn at alpha 170
    under.putalpha(Image.fromarray(a))
    sh.under.alpha_composite(under, pos)


def draw_uv_tile(sh: Sheet, an: Analysis, group, tile: Rect, show_overlap: bool = True, show_texture: bool = False) -> bool:
    p = an.base_dir / group.file
    sh.figures.append(tile)
    if not p.exists():
        sh.text_block(tile.x, tile.y + tile.h / 2, "UVデータを読み込めませんでした", T_ITEM, tile.w)
        return False
    data = load_npz(p)
    tile_id = 1001 if (not group.udim_tiles or 1001 in group.udim_tiles) else group.udim_tiles[0]
    du, dv = (tile_id - 1001) % 10, (tile_id - 1001) // 10
    S = tile.w

    def U(u):
        return tile.x + (u - du) * S

    def V(v):
        return tile.y + (1 - (v - dv)) * S

    tris = data["tris"]

    def fill(d, X, Y, W):
        col = (*UVFILL, 170)
        for t in tris.tolist():
            d.polygon([(X(U(a)), Y(V(b))) for a, b in t], fill=col)

    small, pos = sh.vector("under", tile, fill)
    sh.add_mask(small, pos)
    tex = uv_texture_preview(an, group) if show_texture and du == 0 and dv == 0 else None
    if tex is not None:
        paint_uv_texture(sh, tex, small, pos)
        sh.uv_textured.append(group.material)

    def grid(d, X, Y, W):
        for i in range(1, 4):
            d.line((X(tile.x + i * S / 4), Y(tile.y), X(tile.x + i * S / 4), Y(tile.b)), fill=(*INK2, 40), width=W(1.4))
            d.line((X(tile.x), Y(tile.y + i * S / 4), X(tile.r), Y(tile.y + i * S / 4)), fill=(*INK2, 40), width=W(1.4))
        d.rectangle((X(tile.x), Y(tile.y), X(tile.r), Y(tile.b)), outline=(*INK2, 170), width=W(2.2))

    sh.vector("top", tile, grid)
    drew = False
    ov, shp = data.get("overlap"), data.get("overlap_shape")
    if show_overlap and ov is not None and shp is not None and int(np.prod(shp)) > 1 and (group.overlap_ratio or 0) > 0 \
            and du == 0 and dv == 0:
        m = np.unpackbits(ov)[: int(np.prod(shp))].reshape(tuple(int(x) for x in shp))
        if m.any():
            mimg = Image.fromarray((m * 255).astype(np.uint8)).transpose(Image.FLIP_TOP_BOTTOM)
            x0, y0, x1, y1 = sh.pbox(tile)
            mm = np.asarray(mimg.resize((x1 - x0, y1 - y0), Image.NEAREST)) > 0
            yy, xx = np.mgrid[0:y1 - y0, 0:x1 - x0]
            hatch = ((xx + yy) // max(1, sh.px(7))) % 3 == 0
            lay = Image.new("RGBA", (x1 - x0, y1 - y0), (*OVER, 0))
            lay.putalpha(Image.fromarray(((mm & hatch) * 110).astype(np.uint8)))
            sh.top.alpha_composite(lay, (x0, y0))
            if sh.avoid is None:
                sh.avoid = np.zeros((sh.res, sh.res), bool)
            sh.avoid[y0:y0 + mm.shape[0], x0:x0 + mm.shape[1]] |= mm
            drew = True

    n_faces = max(1, group.faces)
    dense = n_faces / max(1.0, (S / 1000.0) ** 2)

    def edges(d, X, Y, W):
        inner_a = int(np.clip(170 - dense / 120, 90, 170))
        for key, col, w in (("inn", (*INK2, inner_a), 1.0), ("bnd", (*INK, 250), 2.2)):
            a = data[key]
            if not len(a):
                continue
            ww = W(w)
            for x0, y0, x1, y1 in a.tolist():
                d.line((X(U(x0)), Y(V(y0)), X(U(x1)), Y(V(y1))), fill=col, width=ww)

    sh.vector("lines", tile, edges)
    return drew


def uv_grid(sh: Sheet, an: Analysis, page: list, top: float, bottom: float):
    """Tiles for 1-4 groups, as large as the page allows (equal size).
    1: one large tile / 2: side by side / 3-4: 2 x 2 (a lone 3rd tile is centred).
    Captions of the upper row sit above it, captions of the lower row below it, so the four
    UV squares meet around the page centre (one continuous drawing area)."""
    n = len(page)
    W = DESIGN - 2 * M
    gx, gy = 72, 40
    cols = 1 if n == 1 else 2
    rows = 1 if n <= 2 else 2
    cell_w = (W - (cols - 1) * gx) / cols
    # largest equal tile size whose captions (measured at that width) still fit the height
    s = 200.0
    for cand in range(int(cell_w), 199, -8):
        caps = [uv_caption(sh, an, g, 0, 0, cand, draw=False) for g in page]
        ct = max(caps[:cols])
        cb = max(caps[cols:]) if rows == 2 else 0
        if rows * cand + (rows - 1) * gy + ct + cb <= bottom - top:
            s, cap_top, cap_bot = float(cand), ct, cb
            break
    else:
        caps = [uv_caption(sh, an, g, 0, 0, s, draw=False) for g in page]
        cap_top, cap_bot = max(caps[:cols]), (max(caps[cols:]) if rows == 2 else 0)
    block_w = cols * s + (cols - 1) * gx
    block_h = cap_top + rows * s + (rows - 1) * gy + cap_bot
    x0 = M + (W - block_w) / 2
    y0 = top + max(0.0, (bottom - top - block_h) / 2)
    cells = []
    for i, g in enumerate(page):
        r, c = divmod(i, cols)
        x = x0 + c * (s + gx)
        if rows == 2 and r == 1 and n == 3:
            x = x0 + (block_w - s) / 2
        ty = y0 + cap_top + r * (s + gy)
        cy = y0 if r == 0 else ty + s + 16
        cells.append((g, Rect(x, ty, s, s), cy))
    return cells


def page_uv(an: Analysis, opts: ComposeOptions, new_sheet) -> list:
    """02. Overlap candidates are shown as red hatching on the UV drawing only (v8: no legend / note line;
    the space goes to the UV tiles). Customise "UVの重なり表示" off: no hatching."""
    if not opts.show_uv_layout:
        return []
    show_ov = opts.show_uv_overlap_note
    groups = sorted(an.uv_groups, key=lambda g: (-g.faces, g.material.lower()))
    if not groups:
        sh = new_sheet("02_uv")
        top = model_label(sh)
        heading(sh, M, top, "UVマップなし", DESIGN - 2 * M)
        if an.objects_without_uv:
            sh.text_block(M, top + 110, ", ".join(an.objects_without_uv), T_ITEM, DESIGN - 2 * M)
        return [sh]
    sheets = []
    for page in uv_pages_plan(groups):
        sh = new_sheet("02_uv")
        top = model_label(sh)
        cells = uv_grid(sh, an, page, top, BOTTOM)
        for g, tile, cy in cells:
            uv_caption(sh, an, g, tile.x, cy, tile.w)
            draw_uv_tile(sh, an, g, tile, show_ov, opts.show_uv_texture)
        # protection: one motif per tile (Sheet._protect_each_region), so no UV layout is left bare
        xs = [t.x for _, t, _ in cells] + [t.r for _, t, _ in cells]
        ys = [t.y for _, t, _ in cells] + [t.b for _, t, _ in cells]
        sh.protect_area = Rect(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        sh.protect_regions = [t for _, t, _ in cells]
        sh.uv_layout = {"groups": [g.material for g, _, _ in cells], "tile_px_at_2400": round(cells[0][1].w),
                        "texture_colour": list(sh.uv_textured)}
        sheets.append(sh)
    if an.objects_without_uv:
        sheets[-1].notes.append("objects_without_uv")
    return sheets


# ----------------------------------------------------------------------------- 03 rig / structure


# Background bone layout: lighter than the text, but every bone and connection stays legible.
BONE_BG = (112, 160, 204)  # deform bones
BONE_BG_ND = (150, 164, 180)  # non-deform bones
BONE_LINK = (130, 146, 164)  # dashed parent links of unconnected bones
CHANNEL = 0.15  # share of the width kept free of tree columns (bone layout + protection motif)


def bone_layout(sh: Sheet, an: Analysis, arm, rect: Rect) -> Optional[Rect]:
    """Large bone layout used as the page background (faint silhouette/wire as context)."""
    clay = load_rgba(an.view_file("rig", "clay"))
    if clay is None:
        return None
    crop = content_bbox(clay, 0.03)
    if arm is not None and len(an.armatures) > 1 and arm.bone_list and crop:
        # several rigs in one view: frame this armature's own bones (the others stay out of the page)
        xs = [v for b in arm.bone_list for v in (b.head[0], b.tail[0])]
        ys = [v for b in arm.bone_list for v in (b.head[1], b.tail[1])]
        bx0, bx1 = min(xs) * clay.width, max(xs) * clay.width
        by0, by1 = min(ys) * clay.height, max(ys) * clay.height
        pad = max(bx1 - bx0, by1 - by0) * 0.16
        own = (max(crop[0], int(bx0 - pad)), max(crop[1], int(by0 - pad)),
               min(crop[2], int(bx1 + pad)), min(crop[3], int(by1 + pad)))
        if own[2] - own[0] > 8 and own[3] - own[1] > 8:
            crop = own
    tr = fit(clay.width, clay.height, rect, crop)
    placed = placed_rect(tr, crop)
    sh.figures.append(placed)
    silhouette(sh, clay, tr, placed, alpha=0.5)
    rv = an.view("rig") or {}
    wf = rv.get("wire_file")
    if wf and (an.base_dir / wf).exists():
        wire(sh, load_npy(an.base_dir / wf), clay.width, clay.height, tr, placed, alpha=34, width=0.8)
    if arm is None:
        return placed
    s, ox, oy = tr
    iw, ih = clay.width, clay.height
    bl = arm.bone_list

    def P(p):
        return ox + p[0] * iw * s, oy + p[1] * ih * s

    for b in bl:
        sh.keep_points += [P(b.head), P(b.tail)]

    def fn(d, X, Y, W):
        for b in bl:  # unconnected child -> parent: dashed link
            if b.parent is None or b.connected:
                continue
            (x0, y0), (x1, y1) = P(bl[b.parent].tail), P(b.head)
            n = max(2, int(math.hypot(x1 - x0, y1 - y0) / 12))
            for k in range(0, n, 2):
                a, c = k / n, min((k + 1) / n, 1)
                d.line((X(x0 + (x1 - x0) * a), Y(y0 + (y1 - y0) * a), X(x0 + (x1 - x0) * c), Y(y0 + (y1 - y0) * c)),
                       fill=(*BONE_LINK, 170), width=W(1.8))
        for b in bl:
            (x0, y0), (x1, y1) = P(b.head), P(b.tail)
            d.line((X(x0), Y(y0), X(x1), Y(y1)), fill=(*HALO, 210), width=W(8.0 if b.deform else 6.0))
        for b in bl:
            (x0, y0), (x1, y1) = P(b.head), P(b.tail)
            d.line((X(x0), Y(y0), X(x1), Y(y1)), fill=(*(BONE_BG if b.deform else BONE_BG_ND), 255),
                   width=W(4.4 if b.deform else 3.0))
        for b in bl:
            x0, y0 = P(b.head)
            r = 6.0 if b.deform else 5.0
            d.ellipse((X(x0 - r), Y(y0 - r), X(x0 + r), Y(y0 + r)), fill=(*HALO, 255),
                      outline=(*(BONE_BG if b.deform else BONE_BG_ND), 255), width=W(2.4))
        for b in bl:
            if b.parent is None:
                x0, y0 = P(b.head)
                q = 10
                d.rectangle((X(x0 - q), Y(y0 - q), X(x0 + q), Y(y0 + q)), fill=(*BONE_BG, 255), outline=(*HALO, 255),
                            width=W(2))

    small, pos = sh.vector("lines", rect, fn)
    # the skeleton region counts as drawing for the motif placement (bones are thin lines)
    env = Image.fromarray(max_filter(np.asarray(small.getchannel("A")), max(1, sh.px(14))))
    lay = Image.new("RGBA", small.size, (0, 0, 0, 0))
    lay.putalpha(env)
    sh.add_mask(lay, pos)
    return placed


def channel_rects(rect: Rect, cols: int, gap: float, channel: float, cx: float) -> list:
    """Equal-width columns left and right of a free vertical channel centred on cx (fallback layout)."""
    ln = (cols + 1) // 2
    rn = cols - ln
    WL = cx - channel / 2 - rect.x
    WR = rect.r - (cx + channel / 2)
    col_w = min((WL - (ln - 1) * gap) / ln, (WR - (rn - 1) * gap) / max(1, rn))
    out = [Rect(rect.x + i * (col_w + gap), rect.y, col_w, rect.h) for i in range(ln)]
    out += [Rect(cx + channel / 2 + i * (col_w + gap), rect.y, col_w, rect.h) for i in range(rn)]
    return out


def with_parent_ref(col: list, rows: list, placed: list, size: float) -> list:
    """A column that continues a branch starts with its parent repeated as a muted reference row,
    so the parent-child link stays explicit across columns."""
    first = col[0]
    if first.row.parent < 0:
        return col
    par = rows[first.row.parent]
    ref = Placed(Row(par.depth, par.name, "ref"), [par.name], first.h if len(first.lines) == 1 else placed[0].h,
                 first.row.parent)
    ref.size = size
    return [ref] + col


def col_base(col: list) -> int:
    """Indentation base of a column: its shallowest row (continued branches are not pushed right)."""
    return min(p.row.depth for p in col)


def row_need(sh: Sheet, p: Placed, size: float, base: int = 0) -> float:
    """Real drawn width of a one-line tree row (indent + icon + name + right value)."""
    g = geom(size)
    r = p.row
    x_name = g["gx"] + min(max(0, r.depth - base), MAX_LEVELS) * g["indent"] + g["text"]
    rw = (sh.width(r.right, size) + size * 0.5) if r.right else 0
    return x_name + sh.width(r.name, size) + rw + size * 0.2


def fit_tree_channel(sh: Sheet, rows: list, rect: Rect, cx: float, channel: float, cols_range=(2, 3, 4, 5),
                     max_size=TREE_MAX, min_size=TREE_MIN):
    """Whole tree, one line per name, at the largest font that fits, in 2-5 columns placed left and
    right of a free vertical channel centred on cx (the bone layout shows through there and the
    protection motif lives there). Column widths come from the real drawn widths of their rows."""
    WL = cx - channel / 2 - rect.x
    WR = rect.r - (cx + channel / 2)
    for size in range(int(max_size), int(min_size) - 1, -2):
        placed = measure_rows(sh, rows, 10 ** 6, size, max_lines=1)
        gap = size * 0.9
        row_h = placed[0].h if placed else size
        for cols in cols_range:
            if len(split_columns(placed, rect.h - row_h)) > cols:
                continue
            columns = [with_parent_ref(c, rows, placed, size) for c in balanced_columns(placed, rect.h - row_h, cols)]
            bases = [col_base(c) for c in columns]
            widths = [max(row_need(sh, p, size, b) for p in c) for c, b in zip(columns, bases)]
            k = len(columns)
            for ln in sorted(range(0, k + 1), key=lambda v: abs(v - k / 2)):
                lw = sum(widths[:ln]) + max(0, ln - 1) * gap
                rw = sum(widths[ln:]) + max(0, k - ln - 1) * gap
                if lw <= WL and rw <= WR:
                    rects = []
                    # left group spreads from the margin to the channel, right group from the channel out
                    if ln:
                        extra = (WL - lw) / max(1, ln)
                        x = rect.x
                        for w in widths[:ln]:
                            rects.append(Rect(x, rect.y, w + extra * 0.5, rect.h))
                            x += w + gap + extra
                    if k - ln:
                        extra = (WR - rw) / max(1, k - ln)
                        x = cx + channel / 2 + extra * 0.5
                        for w in widths[ln:]:
                            rects.append(Rect(x, rect.y, w + extra * 0.5, rect.h))
                            x += w + gap + extra
                    return {"size": size, "cols": k, "columns": columns, "rects": rects, "gap": gap, "bases": bases}
    return None


def rig_header(sh: Sheet, title: str) -> float:
    """Model label, optional armature name, then the two counts in one line. Returns next y."""
    y = model_label(sh)
    if title:
        y += heading(sh, M, y, title, DESIGN - 2 * M)
    return y


def rig_counts(sh: Sheet, y: float, bones, deform) -> float:
    return y + stat_band(sh, y, [("Bones", fmt_int(bones)), ("Deform Bones", fmt_int(deform))], cols=2) + 28


def _tree_on_text_page(sh: Sheet, new_sheet, rect: Rect, rows: list, title: str, header) -> list:
    """Bone tree without the bone layout (customise): the whole tree at the largest font in 2-5 columns;
    only if it cannot fit at TREE_MIN, further pages (same header). Returns the extra pages."""
    ft = fit_tree(sh, rows, rect, (1, 2, 3, 4, 5))
    if ft:
        draw_fitted(sh, rect, ft)
        sh.tree_layout = {"title": title, "rows": len(rows), "font_px_at_2400": ft["size"], "columns": ft["cols"],
                          "pages": 1}
        return []
    cols = 5
    gap = TREE_MIN * 1.4
    col_w = (rect.w - (cols - 1) * gap) / cols
    columns = split_branchwise(measure_rows(sh, rows, col_w, TREE_MIN, max_lines=4), rect.h)
    chunks = [columns[i:i + cols] for i in range(0, len(columns), cols)]
    reason = f"{len(rows)} bones do not fit on one page at >= {TREE_MIN}px in up to 5 columns"
    out = []
    for pi, chunk in enumerate(chunks):
        page, r = (sh, rect) if pi == 0 else header(f"{title} ({pi + 1}/{len(chunks)})")
        draw_fitted(page, r, {"columns": chunk, "col_w": col_w, "gap": gap})
        page.tree_layout = {"title": title, "rows": len(rows), "font_px_at_2400": TREE_MIN, "columns": cols,
                            "pages": len(chunks), "split_reason": reason}
        page.notes.append("TREE_SPLIT: " + reason)
        if pi:
            out.append(page)
    return out


def page_rig(an: Analysis, opts: ComposeOptions, new_sheet) -> list:
    """03: the bone layout fills the page as background; the bone hierarchy is drawn over it.
    Only bone information (layout, hierarchy, Bones / Deform Bones). Mesh information lives on 01.
    Customise: without the layout the tree uses the page; without the tree the layout stands alone."""
    show_diag, show_tree, show_stats = opts.show_bone_diagram, opts.show_bone_tree, opts.show_rig_stats
    if not (show_diag or show_tree or show_stats):
        return []
    if not an.armatures:
        sh = new_sheet("03_rig_structure")
        y = rig_header(sh, "")
        if show_stats:
            y = rig_counts(sh, y, 0, 0)
        if show_tree:
            y += heading(sh, M, y, "ボーンなし（アーマチュアは含まれていません）", DESIGN - 2 * M) + 20
        if show_diag:
            bone_layout(sh, an, None, Rect(M, y, DESIGN - 2 * M, BOTTOM - y))
        sh.rig_layout = {"bones": 0}
        return [sh]
    sheets = []
    multi = len(an.armatures) > 1
    for arm in an.armatures:
        rows = bone_rows(arm)
        title = f"ボーン階層 · {arm.name}" if multi else ""
        if an.raw.get("scope", {}).get("mode") == "custom":
            title = f"参照アーマチュア · {arm.name}（全ボーン）"

        def start(page_title):
            sh = new_sheet("03_rig_structure")
            y = rig_header(sh, page_title)
            if show_stats:
                y = rig_counts(sh, y, arm.bones, arm.deform_bones)
            rect = Rect(M, y, DESIGN - 2 * M, BOTTOM - y)
            if not show_diag:
                return sh, rect, None, None
            placed = bone_layout(sh, an, arm, rect)
            sh.dim_under_text = show_tree
            sh.structure_above_motif = True
            channel = rect.w * CHANNEL
            cx = placed.x + placed.w / 2 if placed else rect.x + rect.w / 2
            cx = min(max(cx, rect.x + rect.w * 0.3), rect.r - rect.w * 0.3)
            if placed is not None:  # vector motifs live in the free channel over the bone layout
                sh.protect_area = Rect(cx - channel / 2, placed.y, channel, placed.h)
                sh.hide_area = placed  # the frame artwork is sized to the whole bone layout
            return sh, rect, cx, channel

        sh, rect, cx, channel = start(title)
        if not show_tree:
            sheets.append(sh)
            continue
        if not show_diag:
            sheets.append(sh)
            sheets += _tree_on_text_page(sh, new_sheet, rect, rows, "ボーン階層",
                                         lambda t: start(t)[:2])
            continue
        ft = fit_tree_channel(sh, rows, rect, cx, channel)
        if ft:
            for r, c, b in zip(ft["rects"], ft["columns"], ft["bases"]):
                draw_tree(sh, r, c, ft["size"], b)
            sh.tree_layout = {"title": "ボーン階層", "rows": len(rows), "font_px_at_2400": ft["size"],
                              "columns": ft["cols"], "pages": 1}
            sheets.append(sh)
            continue
        # cannot fit even at TREE_MIN in 5 columns: continue on further pages (same background), never smaller
        cols = 5
        gap = TREE_MIN * 1.1
        rects = channel_rects(rect, cols, gap, channel, cx)
        columns = split_branchwise(measure_rows(sh, rows, rects[0].w, TREE_MIN, max_lines=4), rect.h)
        chunks = [columns[i:i + cols] for i in range(0, len(columns), cols)]
        reason = f"{len(rows)} bones do not fit on one page at >= {TREE_MIN}px in up to 5 columns"
        for pi, chunk in enumerate(chunks):
            if pi > 0:
                sh, rect, cx, channel = start(f"{title or 'ボーン階層'} ({pi + 1}/{len(chunks)})")
            for r, c in zip(channel_rects(rect, cols, gap, channel, cx), chunk):
                draw_tree(sh, r, c, TREE_MIN)
            sh.tree_layout = {"title": "ボーン階層", "rows": len(rows), "font_px_at_2400": TREE_MIN, "columns": cols,
                              "pages": len(chunks), "split_reason": reason}
            sh.notes.append("TREE_SPLIT: " + reason)
            sheets.append(sh)
    return sheets


# ----------------------------------------------------------------------------- 04 shape keys & animations


FEAT_MAX = 56  # largest name font (px at 2400)
FEAT_MIN = TREE_MIN  # 28: same readable minimum as the one-page bone tree (below it: a further page)
FEAT_ONE_LINE_MIN = 40  # names stay on one line down to this size; only below it they may wrap (never cut)
FEAT_MAX_COLS = 8
FEAT_TITLE = "04_shape_keys_animations"


@dataclass
class FItem:
    kind: str  # group | name | cont (continued group label)
    text: str
    group: int = -1  # index of the group header this name belongs to
    lines: list = field(default_factory=list)
    h: float = 0.0


def feature_sections(an: Analysis, opts: ComposeOptions) -> list:
    """[(title, items, grouped)] for the sections that have names (empty sections are not shown)."""
    out = []
    groups = an.shape_key_groups if opts.show_shape_keys else None
    if groups:
        items = []
        grouped = True
        for g in groups:
            gi = len(items)
            items.append(FItem("group", g["mesh"]))
            items += [FItem("name", n, gi) for n in g["names"]]
        out.append(("SHAPE KEYS", items, grouped))
    anims = an.animation_names if opts.show_animations else None
    if anims:
        out.append(("ANIMATIONS", [FItem("name", n) for n in anims], False))
    return out


class _FeatMeasure:
    """Measures names once per font size (glyph widths cached); wrapping is computed only for names
    that do not fit on one line. Continuation lines get a hanging indent (the start of each name stays
    obvious)."""

    def __init__(self, sh: Sheet):
        self.sh = sh
        self.wcache = {}
        self.lcache = {}

    def geom(self, size):
        return {"lh": size * 1.24, "gap": size * 0.26, "pre": size * 0.7, "indent": size * 0.9, "hang": size * 0.8}

    def _adv(self, text, size, weight):
        """Glyph advances of text in the face Sheet.text would use for it (cached per glyph)."""
        f = self.sh.font(text, size, weight)
        out = []
        for ch in text:
            key = (id(f), ch)
            v = self.wcache.get(key)
            if v is None:
                v = f.getlength(ch) / self.sh.k
                self.wcache[key] = v
            out.append(v)
        return out

    def width(self, text, size, weight):
        return sum(self._adv(text, size, weight))

    def fits(self, text, size, avail, weight):
        est = self.width(text, size, weight)
        if est <= avail * 0.97:
            return True
        if est > avail * 1.03:
            return False
        return self.sh.width(text, size, weight) <= avail  # close call: exact measure

    def lines(self, text, size, avail, weight):
        if self.fits(text, size, avail, weight):
            return [text]
        key = (text, size, round(avail, 1), weight)
        v = self.lcache.get(key)
        if v is None:
            v = self._wrap(text, size, avail, weight)
            self.lcache[key] = v
        return v

    def _wrap(self, text, size, avail, weight):
        """Greedy break on glyph advances: prefer the last _ . - space / in the second half of the line,
        otherwise break between characters (CJK). Every line is checked with the exact width.
        Lines after the first are narrower by the hanging indent. Nothing is ever dropped."""
        adv = self._adv(text, size, weight)
        hang = self.geom(size)["hang"]
        out, start, n = [], 0, len(text)
        while start < n:
            lim = avail if not out else max(size * 3, avail - hang)
            acc, end = 0.0, start
            while end < n and acc + adv[end] <= lim * 0.985:
                acc += adv[end]
                end += 1
            if end >= n:
                cut = n
            else:
                end = max(end, start + 1)
                cut = end
                for j in range(end, start + (end - start) // 2, -1):
                    if text[j - 1] in "_.- /" or text[j] in "（(":
                        cut = j
                        break
            while cut > start + 1 and self.sh.width(text[start:cut], size, weight) > lim:
                cut -= 1
            out.append(text[start:cut])
            start = cut
        return out

    def max_width(self, items, size):
        return max((self.width(it.text, size, "Medium" if it.kind == "name" else "SemiBold") for it in items),
                   default=0.0)

    def measure(self, items, grouped, size, cw, max_lines):
        """Copies of the items with wrapped lines and heights at this size / column width; None if a
        name would need more than max_lines lines."""
        g = self.geom(size)
        out = []
        for it in items:
            if it.kind == "name":
                avail = cw - (g["indent"] if grouped else 0)
                ln = self.lines(it.text, size, avail, "Medium")
            else:
                ln = self.lines(it.text + ("（続き）" if it.kind == "cont" else ""), size, cw, "SemiBold")
            if len(ln) > max_lines:
                return None
            out.append(FItem(it.kind, it.text, it.group, ln, g["lh"] * len(ln) + g["gap"]))
        return out


def _lower_bound_cols(sections, size, col_h, m) -> int:
    """Columns needed at least if every name stayed on one line (cheap pruning)."""
    g = m.geom(size)
    n = sum(len(items) for _, items, _ in sections)
    return int(math.ceil(n * (g["lh"] + g["gap"]) / max(1.0, col_h)))


def _flow(items, ncols, col_h, size, m: "_FeatMeasure", cw):
    """Fill up to ncols columns of height col_h top to bottom. A group label never ends a column
    without its first name; a column that continues a group starts with the group label again
    (muted, "（続き）"). Returns the columns or None."""
    g = m.geom(size)
    cols, cur, h = [], [], 0.0
    cur_group = None
    i = 0
    while i < len(items):
        it = items[i]
        pre = g["pre"] if (it.kind == "group" and cur) else 0.0
        need = pre + it.h
        if it.kind == "group" and i + 1 < len(items) and items[i + 1].kind == "name":
            need += items[i + 1].h
        if h + need > col_h + 1e-6:
            if not cur or all(c.kind == "cont" for c in cur):
                return None  # does not fit even in an empty column
            cols.append(cur)
            if len(cols) >= ncols:
                return None
            cur, h = [], 0.0
            if it.kind == "name" and cur_group is not None:
                c = m.measure([FItem("cont", cur_group.text)], False, size, cw, 99)[0]
                cur.append(c)
                h += c.h
            continue
        if it.kind == "group":
            cur_group = it
            it = FItem(it.kind, it.text, it.group, it.lines, it.h)
            it.pre = pre  # type: ignore[attr-defined]
        cur.append(it)
        h += pre + it.h
        i += 1
    if cur:
        cols.append(cur)
    return cols if len(cols) <= ncols else None


def _min_cols(items, col_h, size, m, cw, limit):
    for k in range(1, limit + 1):
        c = _flow(items, k, col_h, size, m, cw)
        if c is not None:
            return k, c
    return None, None


def _balanced(items, k, col_h, size, m, cw):
    """Same number of columns, but the lowest column height that still fits (even columns)."""
    lo, hi = max(it.h for it in items), col_h
    best = _flow(items, k, col_h, size, m, cw)
    for _ in range(18):
        mid = (lo + hi) / 2
        c = _flow(items, k, mid, size, m, cw)
        if c is not None:
            best, hi = c, mid
        else:
            lo = mid
    return best


def fit_features(sh: Sheet, sections: list, width: float, col_h: float):
    """One page: largest font, then fewest columns; every name kept (wrapped only if needed).
    Returns {"size", "cols", "cw", "gap", "split": [cols per section], "columns": [[col, ...] per section]}."""
    m = _FeatMeasure(sh)
    n_sec = len(sections)
    for max_lines, lo_size in ((1, FEAT_ONE_LINE_MIN), (4, FEAT_MIN)):
        for size in range(FEAT_MAX, lo_size - 1, -2):
            gap = size * 1.3
            lb = max(n_sec, _lower_bound_cols(sections, size, col_h, m))
            if lb > FEAT_MAX_COLS:
                continue
            for C in range(lb, FEAT_MAX_COLS + 1):
                cw = (width - (C - 1) * gap) / C
                if max_lines == 1 and any(m.max_width(items, size) > cw - (m.geom(size)["indent"] if grouped else 0)
                                          for _, items, grouped in sections):
                    continue
                meas = [m.measure(items, grouped, size, cw, max_lines) for _, items, grouped in sections]
                if any(x is None for x in meas):
                    continue
                need = []
                for x in meas:
                    k, _ = _min_cols(x, col_h, size, m, cw, C)
                    need.append(k)
                if any(k is None for k in need) or sum(need) > C:
                    continue
                # spare columns go to the section with the most text (it gets the larger share)
                split = list(need)
                load = [sum(it.h for it in x) for x in meas]
                for _ in range(C - sum(split)):
                    j = max(range(n_sec), key=lambda q: load[q] / split[q])
                    split[j] += 1
                columns = [_balanced(x, k, col_h, size, m, cw) for x, k in zip(meas, split)]
                return {"size": size, "cols": C, "cw": cw, "gap": gap, "split": split, "columns": columns,
                        "wrapped": max_lines > 1}
    return None


def paginate_features(sh: Sheet, sections: list, width: float, col_h: float):
    """Fewest pages at FEAT_MIN, then the largest font with that page count. Sections start in a new
    column; columns are filled top to bottom. Returns {"size", "cols", "cw", "gap", "pages": [[(sec, col)]]}."""
    m = _FeatMeasure(sh)

    def layout(size, max_pages=None):
        best = None
        gap = size * 1.3
        lb = _lower_bound_cols(sections, size, col_h, m)
        for C in range(2, FEAT_MAX_COLS + 1):
            if max_pages is not None and lb > C * max_pages:
                continue
            cw = (width - (C - 1) * gap) / C
            slots = []
            ok = True
            for si, (_, items, grouped) in enumerate(sections):
                x = m.measure(items, grouped, size, cw, 6)
                cols = _flow(x, 10 ** 6, col_h, size, m, cw) if x else None
                if cols is None:
                    ok = False
                    break
                slots += [(si, c) for c in cols]
            if not ok:
                continue
            pages = [slots[i:i + C] for i in range(0, len(slots), C)]
            cand = {"size": size, "cols": C, "cw": cw, "gap": gap, "pages": pages}
            if best is None or len(pages) < len(best["pages"]):
                best = cand
        return best

    base = layout(FEAT_MIN)
    if base is None:
        return None
    for size in range(FEAT_MAX, FEAT_MIN - 1, -2):
        lay = layout(size, len(base["pages"]))
        if lay is not None and len(lay["pages"]) <= len(base["pages"]):
            return lay
    return base


def draw_feature_column(sh: Sheet, x: float, y: float, col: list, size: float, grouped: bool):
    g = {"lh": size * 1.24, "indent": size * 0.9, "hang": size * 0.8}
    for it in col:
        y += getattr(it, "pre", 0.0)
        if it.kind == "name":
            xx = x + (g["indent"] if grouped else 0)
            for i, ln in enumerate(it.lines):  # continuation lines: hanging indent
                sh.text(xx + (g["hang"] if i else 0), y + size * 0.98 + i * g["lh"], ln, size, INK)
        else:
            for i, ln in enumerate(it.lines):
                sh.text(x, y + size * 0.98 + i * g["lh"], ln, size, ACCENT if it.kind == "group" else INK2,
                        "SemiBold" if it.kind == "group" else "Medium")
        y += it.h


def page_features(an: Analysis, opts: ComposeOptions, new_sheet) -> list:
    """04 SHAPE KEYS & ANIMATIONS: names only. Nothing is written when neither exists (or both are
    switched off). Left: shape keys (grouped by mesh), right: animations; the share of the width
    follows the amount of names. No protection motif: the page is a text list."""
    sections = feature_sections(an, opts)
    if not sections:
        return []
    sh = new_sheet(FEAT_TITLE)
    top = model_label(sh)
    head_h = T_HEAD * 1.32 + 30
    y0 = top + head_h
    width = DESIGN - 2 * M
    col_h = BOTTOM - y0

    def headings(page, spans, cw, gap):
        """Section titles over their columns, all in one size: a title wider than its columns sets the
        size for every title on the page (never cut, never over the next section)."""
        size = T_HEAD
        texts = [(title + ("（続き）" if cont else ""), x, ncols * cw + (ncols - 1) * gap) for title, x, cont, ncols in spans]
        while size > 36 and any(page.width(t, size, "SemiBold") > span for t, _, span in texts):
            size -= 2
        for t, x, _ in texts:
            page.text(x, top + T_HEAD * 0.98, t, size, INK, "SemiBold")

    fit_ = fit_features(sh, sections, width, col_h)
    if fit_:
        x = M
        spans = []
        for (title, _, grouped), k, cols in zip(sections, fit_["split"], fit_["columns"]):
            spans.append((title, x, False, k))
            for ci in range(k):
                if ci < len(cols):
                    draw_feature_column(sh, x, y0, cols[ci], fit_["size"], grouped)
                x += fit_["cw"] + fit_["gap"]
        headings(sh, spans, fit_["cw"], fit_["gap"])
        sh.no_protection = True
        sh.feature_layout = {"sections": [t for t, _, _ in sections], "font_px_at_2400": fit_["size"],
                             "columns": fit_["cols"], "split": fit_["split"], "pages": 1, "wrapped": fit_["wrapped"]}
        return [sh]
    pag = paginate_features(sh, sections, width, col_h)
    if pag is None:  # a single name taller than a whole column: impossible in practice
        sh.notes.append("FEATURES_UNPLACEABLE")
        return [sh]
    out = []
    seen = set()
    for pi, slots in enumerate(pag["pages"]):
        page = sh if pi == 0 else new_sheet(FEAT_TITLE)
        if pi:
            model_label(page)
        spans = []
        for ci, (si, col) in enumerate(slots):
            x = M + ci * (pag["cw"] + pag["gap"])
            if not spans or spans[-1][3] != si:
                spans.append([sections[si][0], x, si in seen, si, 0])
                seen.add(si)
            spans[-1][4] += 1
            draw_feature_column(page, x, y0, col, pag["size"], sections[si][2])
        headings(page, [(t, x, c, k) for t, x, c, _, k in spans], pag["cw"], pag["gap"])
        page.no_protection = True
        page.feature_layout = {"sections": [t for t, _, _ in sections], "font_px_at_2400": pag["size"],
                               "columns": pag["cols"], "pages": len(pag["pages"]),
                               "split_reason": f"names do not fit on one page at >= {FEAT_MIN}px in up to "
                                               f"{FEAT_MAX_COLS} columns"}
        out.append(page)
    return out


# ----------------------------------------------------------------------------- assembly


TRANSPARENT_DIR = "transparent"  # transparent RGBA pages only
WHITE_DIR = "white"  # white-background pages only (same file names / page numbers)


def page_names(kind: str, n: int) -> list:
    return [kind if i == 0 else f"{kind}_{i + 1:02d}" for i in range(n)]


def seed_from(*parts) -> int:
    import hashlib
    h = hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(h[:8], "little")


def compose_pages(an: Analysis, opts: ComposeOptions, seed_key: str = ""):
    """Return ([(relative_file_name, RGBA image)], meta). Every page is written twice with the same
    file name: 'transparent/<page>.png' (RGBA) and 'white/<page>.png' (the finished RGBA over #FFFFFF).
    meta records the protection metrics and tree layouts per page."""
    opts = opts.normalized()

    def new_sheet(kind):
        return Sheet(kind, an, opts)

    custom = P.load_custom(opts.custom_path) if opts.protection == "custom_image" else None
    out, meta = [], {"pages": {}, "min_text_px": 10 ** 9}
    seed = seed_from(seed_key or an.input_file)  # deterministic: same model + page + settings => same motif
    plan = (("export_topology", page_topology), ("export_uv", page_uv), ("export_rig", page_rig),
            ("export_features", page_features))
    for key, fn in plan:
        if not opts.page_enabled(key):  # switched off in customise: the page is not written at all
            continue
        sheets = fn(an, opts, new_sheet)
        if not sheets:
            continue
        for nm, sh in zip(page_names(sheets[0].kind, len(sheets)), sheets):
            page_seed = seed_from(seed, nm, opts.protection)
            if opts.protection == "custom_image":
                sh.custom_art = P.custom_artwork(opts, page_seed, custom)
            t, w = sh.finalize(page_seed)
            out.append((f"{TRANSPARENT_DIR}/{nm}.png", t))
            out.append((f"{WHITE_DIR}/{nm}.png", w))
            meta["pages"][nm] = {"protection": sh.protection, "tree": getattr(sh, "tree_layout", None),
                                 "notes": sh.notes}
            if getattr(sh, "feature_layout", None):
                meta["pages"][nm]["features"] = sh.feature_layout
            meta["min_text_px"] = min(meta["min_text_px"], sh.min_text_px)
    return out, meta


def compose_all(an: Analysis, opts: ComposeOptions, seed_key: str = "") -> list:
    out, meta = compose_pages(an, opts, seed_key)
    compose_all.last_meta = meta
    compose_all.last_min_text_px = min(getattr(compose_all, "last_min_text_px", 10 ** 9), meta["min_text_px"])
    return out


def png_bytes(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=False, compress_level=6)
    return buf.getvalue()
