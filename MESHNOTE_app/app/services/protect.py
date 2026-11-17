"""Public protection layer (v6): one motif per image (UV pages: one per UV layout), placed on the real content.

Default (basic mode):

* ``image_frame`` - the supplied frame artwork (app/assets/protection/frame.png: chamfered prism
  frame with a corner-to-corner diagonal). It is centred on the structure the page shows (the
  wireframe figure / each UV layout / the bone layout) and scaled to ~70 % of that
  area's width and height (aspect change limited to 1.25x so its corners and nodes keep their
  shape). Deterministic: the same model and page always give the same result.

Vector designs (detail mode; pure geometry - no text, logo, name, emblem or external asset):

* ``ribbon`` - Signature Ribbon (default). One continuous satin ribbon flowing diagonally along
  a gentle S/C curve. Its face carries a smooth prism gradient along its length (cyan -> aqua ->
  sky -> lavender -> soft purple) with a soft sheen across its width and crisp hairline edges.
  It twists twice; between the twists its reverse side shows as a fully opaque, two-tone faceted
  band (the protection part that really covers structure). Both ends are cut as clean fishtails
  with small light facets.
* ``frame`` - Prism Frame (detail mode). An asymmetric 45-degree chamfered frame whose band
  swells and tapers around the perimeter, carries the same prism gradient, opens once with
  slanted cuts, holds two translucent glass panes inside, and two fully opaque faceted corner
  gems that reach from the band into the content.

Rendering: every motif is painted like a shader - its geometry is rasterised into per-pixel
(u, v, face) maps at 2x supersampling, colours/alpha are computed from those maps (seamless
gradients, no facet seams), then hairlines are drawn on top and the result is box-filtered.
A very soft contact shadow gives depth on light backgrounds.

Placement is model independent: candidate positions / angles / sizes are generated around the
content mask, rasterised at 1/4 scale and scored (on content, no text, no bone joint under an
opaque part, limited occlusion, away from UV-overlap hatching, spread over all UV tiles).
Everything is deterministic for a given seed.

Colour tone: every placed motif is recoloured with a random tone (hue spread scaled 0.14-0.5 and moved to a
random centre hue picked evenly among those clear of red, saturation x1.0-1.32; ~12 % keep the original prism; lightness, alpha and white/grey parts unchanged), so images do not
all carry the same watermark. Tones that would reach the red of the UV-overlap hatching are rejected.
The tone follows the placement seed (model, page, UV tile), so a re-run gives the same image.

The drawing underneath is never weakened. The motif is a deterrent; it cannot prevent editing
or AI-based removal.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

DESIGNS = ("image_frame", "ribbon", "frame")
DEFAULT_DESIGN = "image_frame"
FRAME_SIZE = 0.70  # image frame: share of the target's width and height
FRAME_MAX_STRETCH = 1.25  # image frame: largest change of the artwork's aspect ratio

# low/medium saturation prism: cyan, aqua, sky, lavender, soft purple (and back to cyan)
PALETTE = np.array([(88, 186, 212), (104, 204, 198), (132, 182, 232), (168, 158, 226), (148, 126, 204),
                    (110, 160, 222)], float)
DEEP = np.array([(44, 124, 152), (50, 136, 146), (66, 106, 172), (100, 92, 174), (110, 82, 162), (58, 114, 162)], float)
SHADOW = (24, 32, 42)
Q = 4  # scoring raster: 1/4 of the output resolution
SS = 2  # paint supersampling


def _interp(table: np.ndarray, u):
    u = np.asarray(u, float) % 1.0
    x = u * (len(table) - 1)
    i = np.clip(x.astype(int), 0, len(table) - 2)
    f = (x - i)[..., None]
    return table[i] * (1 - f) + table[i + 1] * f


def grad(u, shift: float = 0.0):
    return _interp(PALETTE, np.asarray(u, float) * 0.8 + shift)


def deep(u, shift: float = 0.0):
    return _interp(DEEP, np.asarray(u, float) * 0.8 + shift)


def _smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


# ----------------------------------------------------------------------------- inputs / shape


@dataclass
class Inputs:
    size: int  # output pixels (square)
    figure_box: tuple  # pixel box the motif must stay inside
    content: np.ndarray  # uint8 HxW: where the drawing is (silhouette / UV fill / diagram)
    lines: np.ndarray  # uint8 HxW: drawn line alpha (structure detail)
    forbidden: list  # pixel boxes (text, tree, stats)
    keep_points: list = field(default_factory=list)  # pixel points never under an opaque part (bone joints)
    avoid: Optional[np.ndarray] = None  # bool HxW: UV-overlap hatching (do not confuse its colour)
    seed: int = 0
    regions: list = field(default_factory=list)  # pixel boxes the motif should spread over (UV tiles)


@dataclass
class Motif:
    body: list  # polygons covering the whole motif (scoring)
    opaque: list  # polygons that are fully opaque (scoring)
    points: np.ndarray  # every geometry point (bounds)
    paint: Callable  # paint(size, scale) -> RGBA layer (full canvas)
    angle: Optional[float] = None
    kind: str = "ribbon"
    glass: list = field(default_factory=list)  # very light planes (alpha <= 0.22): never over text, not "hiding"


# ----------------------------------------------------------------------------- painter


class Canvas:
    """Supersampled painter for one motif within its bounding box."""

    def __init__(self, size: int, pts: np.ndarray, pad: int = 24):
        x0, y0 = np.floor(pts.min(axis=0)).astype(int) - pad
        x1, y1 = np.ceil(pts.max(axis=0)).astype(int) + pad
        self.x0, self.y0 = max(0, int(x0)), max(0, int(y0))
        self.x1, self.y1 = min(size, int(x1)), min(size, int(y1))
        self.W, self.H = max(1, self.x1 - self.x0), max(1, self.y1 - self.y0)
        self.size = size
        self.out = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))

    def tr(self, p):
        return [((x - self.x0) * SS, (y - self.y0) * SS) for x, y in p]

    def maps(self, quads):
        """quads: [(poly, u, v, face)] -> cover, u, v, face arrays at SS."""
        size = (self.W * SS, self.H * SS)
        cov = Image.new("L", size, 0)
        um = Image.new("I", size, 0)
        vm = Image.new("I", size, 0)
        fm = Image.new("L", size, 0)
        dc, du, dv, df = (ImageDraw.Draw(i) for i in (cov, um, vm, fm))
        for poly, u, v, f in quads:
            q = self.tr(poly)
            dc.polygon(q, fill=255)
            du.polygon(q, fill=int(u * 65535))
            dv.polygon(q, fill=int(v * 65535))
            df.polygon(q, fill=int(f))
        return (np.asarray(cov) > 0, np.asarray(um, np.float64) / 65535.0, np.asarray(vm, np.float64) / 65535.0,
                np.asarray(fm))

    def shade(self, cov, rgb, alpha):
        """Composite a supersampled (rgb, alpha) field (premultiplied box filter)."""
        H, W = cov.shape
        a = np.where(cov, np.clip(alpha, 0, 1), 0.0)
        pre = np.zeros((H, W, 4), np.float32)
        pre[..., :3] = rgb * a[..., None]
        pre[..., 3] = a
        pre = pre.reshape(H // SS, SS, W // SS, SS, 4).mean(axis=(1, 3))
        A = pre[..., 3:4]
        rgbo = np.where(A > 1e-6, pre[..., :3] / np.maximum(A, 1e-6), 0)
        arr = np.concatenate([rgbo, A * 255], axis=-1).clip(0, 255).astype(np.uint8)
        self.out.alpha_composite(Image.fromarray(arr, "RGBA"))

    def vector(self, fn):
        big = Image.new("RGBA", (self.W * SS, self.H * SS), (0, 0, 0, 0))
        fn(ImageDraw.Draw(big))
        self.out.alpha_composite(big.resize((self.W, self.H), Image.BOX))

    def finish(self, scale: float) -> Image.Image:
        """Soft contact shadow under the motif, then the motif; returned on the full canvas."""
        a = self.out.getchannel("A")
        sh = a.filter(ImageFilter.GaussianBlur(max(1.0, 7 * scale))).point(lambda v: int(v * 0.13))
        lay = Image.new("RGBA", (self.W, self.H), (*SHADOW, 0))
        lay.putalpha(sh)
        off = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        d = max(1, int(round(4 * scale)))
        off.alpha_composite(lay, (0, d))
        off.alpha_composite(self.out)
        full = Image.new("RGBA", (self.size, self.size), (0, 0, 0, 0))
        full.alpha_composite(off, (self.x0, self.y0))
        return full


def strip_quads(L, R, U, F, nv: int = 6):
    """Quads between consecutive cross-sections, subdivided across the width (v: 0 at L, 1 at R)."""
    out = []
    for i in range(len(L) - 1):
        for k in range(nv):
            v0, v1 = k / nv, (k + 1) / nv
            a = L[i] + (R[i] - L[i]) * v0
            b = L[i + 1] + (R[i + 1] - L[i + 1]) * v0
            c = L[i + 1] + (R[i + 1] - L[i + 1]) * v1
            d = L[i] + (R[i] - L[i]) * v1
            out.append(([tuple(a), tuple(b), tuple(c), tuple(d)], (U[i] + U[i + 1]) / 2, (v0 + v1) / 2,
                        F[i] if F[i] == F[i + 1] else max(F[i], F[i + 1])))
    return out


def front_colour_on(cov, u, v, base_alpha=0.5):
    """front_colour evaluated only where cov is set (elsewhere rgb 0 / alpha 0; shade() ignores those)."""
    rgb = np.zeros(cov.shape + (3,))
    a = np.zeros(cov.shape)
    if cov.any():
        rgb[cov], a[cov] = front_colour(u[cov], v[cov], base_alpha)
    return rgb, a


def front_colour(u, v, base_alpha=0.5):
    """Translucent face: prism gradient along u, soft sheen across v, denser crisp edges."""
    c = grad(u)
    sheen = np.exp(-((v - 0.28) / 0.13) ** 2)
    edge = _smooth(0.8, 1.0, v) + _smooth(0.2, 0.0, v) * 0.6
    c = c + (255 - c) * (0.32 * sheen)[..., None]
    c = c * (1 - 0.16 * _smooth(0.5, 1.0, v))[..., None]
    a = base_alpha + 0.16 * sheen + 0.18 * edge
    return c, a


# ----------------------------------------------------------------------------- signature ribbon


def bezier(p0, p1, p2, p3, n=240):
    t = np.linspace(0, 1, n)[:, None]
    return ((1 - t) ** 3) * p0 + 3 * ((1 - t) ** 2) * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3


def resample(P, n):
    seg = np.hypot(*np.diff(P, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(seg)])
    s = np.linspace(0, cum[-1], n)
    return np.stack([np.interp(s, cum, P[:, 0]), np.interp(s, cum, P[:, 1])], axis=1), cum[-1]


def ribbon(center, angle, length, w0, bend, s_curve, twist_at, back_len, phase, n_scoring=False) -> Motif:
    d = np.array([math.cos(angle), math.sin(angle)])
    nrm = np.array([-d[1], d[0]])
    c = np.asarray(center, float)
    p0, p3 = c - d * length / 2, c + d * length / 2
    p1 = p0 + d * length / 3 + nrm * bend * length
    p2 = p3 - d * length / 3 + nrm * bend * length * (-0.8 if s_curve else 0.9)
    curve, total = resample(bezier(p0, p1, p2, p3), 400)
    n = int(np.clip(total / max(4.0, w0 * 0.1), 90, 360))
    C, total = resample(curve, n)
    T = np.gradient(C, axis=0)
    T /= np.linalg.norm(T, axis=1)[:, None]
    N = np.stack([-T[:, 1], T[:, 0]], axis=1)
    u = np.linspace(0, 1, n)
    # width: gentle swell, slight taper toward the ends
    w = w0 * (1.0 + 0.1 * np.sin(math.pi * u * 1.4 + phase) - 0.12 * _smooth(0.85, 1.0, np.abs(u - 0.5) * 2))
    # twist: the band narrows linearly to a sharp crossing, shows its reverse side, and turns back
    tw = 0.032
    a1, a2 = twist_at, twist_at + back_len
    sgn = np.where((u > a1) & (u < a2), -1.0, 1.0)
    f = np.minimum(1.0, np.minimum(np.abs(u - a1), np.abs(u - a2)) / tw)
    half = (w / 2) * f * sgn
    L = C + N * half[:, None]
    R = C - N * half[:, None]
    face = np.where((u > a1) & (u < a2), 2, 1)
    # fishtail ends: tips extend, the notch apex stays inside
    e = w0 * 0.62
    Ls, Rs, Le, Re = L[0] - T[0] * e, R[0] - T[0] * e, L[-1] + T[-1] * e, R[-1] + T[-1] * e
    apex0, apex1 = C[0] - T[0] * e * 0.08, C[-1] + T[-1] * e * 0.08
    LL = np.vstack([Ls, L, Le])
    RR = np.vstack([Rs, R, Re])
    UU = np.concatenate([[0.0], u, [1.0]])
    FF = np.concatenate([[1], face, [1]])
    notches = [[tuple(Ls), tuple(apex0), tuple(Rs)], [tuple(Le), tuple(apex1), tuple(Re)]]

    step = max(1, n // 40)  # scoring geometry (coarse)
    idx = list(range(0, len(LL), step)) + [len(LL) - 1]
    body = [[tuple(LL[i]), tuple(LL[j]), tuple(RR[j]), tuple(RR[i])] for i, j in zip(idx[:-1], idx[1:])]
    bi = [i + 1 for i in range(n) if face[i] == 2]
    opaque = []
    if bi:
        bidx = list(range(bi[0], bi[-1] + 1, max(1, step // 2))) + [bi[-1]]
        opaque = [[tuple(LL[i]), tuple(LL[j]), tuple(RR[j]), tuple(RR[i])] for i, j in zip(bidx[:-1], bidx[1:]) if i != j]
    pts = np.vstack([LL, RR])

    def paint(size, scale):
        cv = Canvas(size, pts)
        cov, um, vm, fm = cv.maps(strip_quads(LL, RR, UU, FF, nv=36))
        # cut the fishtail notches
        cut = Image.new("L", cov.shape[::-1], 0)
        dd = ImageDraw.Draw(cut)
        for tri in notches:
            dd.polygon(cv.tr(tri), fill=255)
        cov = cov & ~(np.asarray(cut) > 0)
        rgb, a = front_colour_on(cov, um, vm)  # only the painted pixels (the bbox of a diagonal is mostly empty)
        # reverse side: fully opaque, deep two-tone prism facets with a fine sheen
        back = (fm == 2) & cov
        if back.any():
            ub, vb = um[back], vm[back]
            loc = np.clip((ub - a1) / max(1e-6, a2 - a1), 0, 1)
            split = vb > 0.5 + 0.35 * (loc - 0.5)
            tone_a = deep(ub + 0.1) + (255 - deep(ub + 0.1)) * 0.18
            tone_b = deep(ub + 0.38) * 0.94
            brgb = np.where(split[..., None], tone_b, tone_a)
            brgb = brgb * (1 - 0.1 * np.abs(loc - 0.5))[..., None]  # slight depth toward the creases
            brgb = brgb + (255 - brgb) * (0.26 * np.exp(-((vb - 0.2) / 0.06) ** 2))[..., None]
            rgb[back] = brgb
            a[back] = 1.0
        cv.shade(cov, rgb, a)
        hw = max(1, int(round(1.5 * scale * SS)))
        edge_l = [tuple(p) for p in LL]
        edge_r = [tuple(p) for p in RR]
        mid_l = deep(0.55)

        k = max(2, int(n * 0.1))
        facets = [[tuple(LL[0]), tuple(LL[k]), tuple(apex0)], [tuple(RR[-1]), tuple(RR[-1 - k]), tuple(apex1)]]

        def light_facets(dr):  # two small angular light planes at the fishtail tips
            for tri in facets:
                dr.polygon(cv.tr(tri), fill=(255, 255, 255, 70))
                dr.line(cv.tr([tri[1], tri[2]]), fill=(255, 255, 255, 190), width=max(1, hw // 2))

        cv.vector(light_facets)

        def lines(dr):
            dr.line(cv.tr(edge_l), fill=(255, 255, 255, 220), width=hw, joint="curve")
            dr.line(cv.tr(edge_r), fill=(*[int(x) for x in mid_l], 200), width=hw, joint="curve")
            for tri in notches:  # crisp notch edges
                dr.line(cv.tr(tri), fill=(*[int(x) for x in deep(0.3)], 210), width=hw, joint="curve")
            if bi:  # facet split + bright edges on the reverse side
                i0, i1 = bi[0], bi[-1]
                for k in (i0, i1):
                    dr.line(cv.tr([tuple(LL[k]), tuple(RR[k])]), fill=(255, 255, 255, 120), width=max(1, hw // 2))
                spl = []
                for i in range(i0, i1 + 1):
                    loc_i = (UU[i] - a1) / max(1e-6, a2 - a1)
                    t_ = 0.5 + 0.35 * (loc_i - 0.5)
                    spl.append(tuple(LL[i] + (RR[i] - LL[i]) * t_))
                if len(spl) > 1:
                    dr.line(cv.tr(spl), fill=(255, 255, 255, 150), width=max(1, hw // 2), joint="curve")
                dr.line(cv.tr(edge_l[i0:i1 + 1]), fill=(255, 255, 255, 255), width=hw, joint="curve")
                dr.line(cv.tr(edge_r[i0:i1 + 1]), fill=(255, 255, 255, 235), width=hw, joint="curve")

        cv.vector(lines)
        return cv.finish(scale)

    return Motif(body, opaque, pts, paint, angle, "ribbon")


# ----------------------------------------------------------------------------- prism frame


def chamfer_poly(cx, cy, fw, fh, cuts):
    x0, y0, x1, y1 = cx - fw / 2, cy - fh / 2, cx + fw / 2, cy + fh / 2
    c0, c1, c2, c3 = cuts  # top-left, top-right, bottom-right, bottom-left
    return np.array([(x0 + c0, y0), (x1 - c1, y0), (x1, y0 + c1), (x1, y1 - c2), (x1 - c2, y1), (x0 + c3, y1),
                     (x0, y1 - c3), (x0, y0 + c0)], float)


def inset(poly, widths):
    """Inner polygon: each vertex moved inward along its bisector (band width varies per vertex)."""
    n = len(poly)
    out = []
    for i in range(n):
        p, a, b = poly[i], poly[i - 1], poly[(i + 1) % n]
        e1 = (p - a) / np.linalg.norm(p - a)
        e2 = (b - p) / np.linalg.norm(b - p)
        n1 = np.array([-e1[1], e1[0]])  # inward normal (vertex order with positive cross product, y down)
        n2 = np.array([-e2[1], e2[0]])
        bis = n1 + n2
        bis /= np.linalg.norm(bis)
        out.append(p + bis * widths[i] / max(0.3, float(np.dot(bis, n1))))
    return np.array(out)


def frame(center, fw, fh, base_w, rng: np.random.Generator, gem_area: float) -> Motif:
    cx, cy = center
    m = min(fw, fh)
    cuts = [m * rng.uniform(0.1, 0.15) for _ in range(4)]
    big = int(rng.integers(0, 4))
    cuts[big] = m * rng.uniform(0.26, 0.32)  # one large 45-degree cut: asymmetric
    cuts[(big + 2) % 4] = m * rng.uniform(0.05, 0.07)  # opposite corner: a small cut
    outer = chamfer_poly(cx, cy, fw, fh, cuts)
    e1, e2 = outer[1] - outer[0], outer[2] - outer[1]
    if e1[0] * e2[1] - e1[1] * e2[0] < 0:  # make the inward normal point inside
        outer = outer[::-1].copy()
    ctr = outer.mean(axis=0)
    ang = np.arctan2(outer[:, 1] - ctr[1], outer[:, 0] - ctr[0])
    phi0 = rng.uniform(-math.pi, math.pi)
    widths = base_w * (1.0 + 0.55 * np.cos(ang - phi0))  # swells on one side (~3.4x), tapers on the other
    inner = inset(outer, widths)
    # cross-sections around the perimeter
    n = len(outer)
    Ls, Rs = [], []
    for i in range(n):
        a, b = outer[i], outer[(i + 1) % n]
        ia, ib = inner[i], inner[(i + 1) % n]
        k = max(2, int(np.linalg.norm(b - a) / max(6.0, base_w * 0.5)))
        for t in np.linspace(0, 1, k, endpoint=False):
            Ls.append(a + (b - a) * t)
            Rs.append(ia + (ib - ia) * t)
    Ls.append(Ls[0])
    Rs.append(Rs[0])
    Ls, Rs = np.array(Ls), np.array(Rs)
    seg = np.hypot(*np.diff(Ls, axis=0).T)
    U = np.concatenate([[0], np.cumsum(seg)]) / max(1e-6, seg.sum())
    # one opening with slanted cuts (on a long side)
    gap_c = float(rng.uniform(0.08, 0.92))
    gap_w = 0.022
    order = np.r_[np.nonzero(U > gap_c + gap_w)[0], np.nonzero(U < gap_c - gap_w)[0]]
    Lb, Rb, Ub = Ls[order], Rs[order], U[order]
    # slanted cut: shift the outer end along the band
    tvec = (Lb[1] - Lb[0])
    tvec = tvec / max(1e-6, np.linalg.norm(tvec))
    Lb[0] = Lb[0] - tvec * base_w * 0.8
    tvec2 = (Lb[-1] - Lb[-2])
    tvec2 = tvec2 / max(1e-6, np.linalg.norm(tvec2))
    Lb[-1] = Lb[-1] + tvec2 * base_w * 0.8
    F = np.ones(len(Ub), int)
    # interior glass panes
    I = inner
    ictr = I.mean(axis=0)
    k1 = int(rng.integers(0, n))
    # glass: the interior split along one diagonal into a larger and a smaller translucent plane
    pane1 = np.array([I[(k1 + j) % n] for j in range(5)])
    pane2 = np.array([I[(k1 + 4) % n], I[(k1 + 5) % n], I[(k1 + 6) % n], ictr + (I[(k1 + 5) % n] - ictr) * 0.1])
    # opaque corner gems on two chamfer edges (odd edges are the 45-degree cuts in chamfer_poly order)
    cham = [i for i in range(n) if abs(abs(outer[(i + 1) % n][0] - outer[i][0]) - abs(outer[(i + 1) % n][1] - outer[i][1])) < 1e-3
            and np.linalg.norm(outer[(i + 1) % n] - outer[i]) > 1]
    picks = sorted(rng.choice(cham, size=min(2, len(cham)), replace=False).tolist()) if cham else []
    gems = []
    for i in picks:  # jewel: the chamfer section of the band + a short faceted point into the content
        a, b = outer[i], outer[(i + 1) % n]
        ia, ib = inner[i], inner[(i + 1) % n]
        mid_in = (ia + ib) / 2
        nin = mid_in - (a + b) / 2
        dist = max(1.0, float(np.linalg.norm(nin)))
        nin /= dist
        edge = float(np.linalg.norm(b - a))
        quad = edge * dist
        depth = float(np.clip((gem_area / max(1, len(picks)) - quad) * 2 / max(1.0, float(np.linalg.norm(ib - ia))),
                              dist * 0.9, dist * 3.2))
        tip = mid_in + nin * depth
        gems.append((a, b, ib, tip, ia))
    inner_key = inset(inner, np.full(n, base_w * 0.55))  # fine keyline inside the band
    pts = np.vstack([Lb, Rb, pane1, pane2, inner_key] + [np.array(g) for g in gems])

    step = max(1, len(Lb) // 48)
    idx = list(range(0, len(Lb), step)) + [len(Lb) - 1]
    body = [[tuple(Lb[i]), tuple(Lb[j]), tuple(Rb[j]), tuple(Rb[i])] for i, j in zip(idx[:-1], idx[1:])]
    glass = [[tuple(p) for p in pane1], [tuple(p) for p in pane2]]
    opaque = [[tuple(p) for p in g] for g in gems]
    body += opaque

    def paint(size, scale):
        cv = Canvas(size, pts)
        # glass panes (gradient across the pane, crisp light edge)
        for pane, sh, a0, a1_ in ((pane1, 0.25, 0.04, 0.2), (pane2, 0.6, 0.06, 0.22)):
            q = [(pane, 0.0, 0.0, 1)]
            cov, _, _, _ = cv.maps(q)
            H, W = cov.shape
            yy, xx = np.mgrid[0:H, 0:W]
            p0 = (pane[0] - [cv.x0, cv.y0]) * SS
            p1 = (pane[len(pane) // 2] - [cv.x0, cv.y0]) * SS
            dvec = p1 - p0
            t = ((xx - p0[0]) * dvec[0] + (yy - p0[1]) * dvec[1]) / max(1.0, float(dvec @ dvec))
            t = np.clip(t, 0, 1)
            cv.shade(cov, grad(t * 0.5 + sh), a0 + (a1_ - a0) * t)
        # the band
        cov, um, vm, fm = cv.maps(strip_quads(Lb, Rb, Ub, F, nv=24))
        rgb, a = front_colour_on(cov, um, vm, base_alpha=0.5)
        cv.shade(cov, rgb, np.minimum(a, 0.88))
        # opaque gems: two-tone facets
        hw = max(1, int(round(1.5 * scale * SS)))

        def gem_draw(dr):
            for gi, (a_, b_, ib_, tip, ia_) in enumerate(gems):
                c1 = tuple(int(x) for x in deep(0.1 + 0.45 * gi) + (255 - deep(0.1 + 0.45 * gi)) * 0.12)
                c2 = tuple(int(x) for x in deep(0.36 + 0.45 * gi) * 0.92)
                c3 = tuple(int(x) for x in deep(0.22 + 0.45 * gi) * 0.8)
                mid = tuple((np.asarray(a_) + np.asarray(b_)) / 2)
                dr.polygon(cv.tr([a_, mid, tip, ia_]), fill=(*c1, 255))
                dr.polygon(cv.tr([mid, b_, ib_, tip]), fill=(*c2, 255))
                dr.polygon(cv.tr([ia_, tip, ib_]), fill=(*c3, 255))
                dr.line(cv.tr([mid, tip]), fill=(255, 255, 255, 170), width=max(1, hw // 2))
                dr.line(cv.tr([ia_, ib_]), fill=(255, 255, 255, 140), width=max(1, hw // 2))
                dr.line(cv.tr([a_, b_, ib_, tip, ia_, a_]), fill=(255, 255, 255, 235), width=hw, joint="curve")

        def lines(dr):
            col_o = tuple(int(x) for x in deep(0.5))
            dr.line(cv.tr([tuple(p) for p in Lb]), fill=(*col_o, 205), width=hw, joint="curve")
            dr.line(cv.tr([tuple(p) for p in Rb]), fill=(255, 255, 255, 225), width=hw, joint="curve")
            for e in (0, -1):
                dr.line(cv.tr([tuple(Lb[e]), tuple(Rb[e])]), fill=(*col_o, 220), width=hw)
            kl = [tuple(p) for p in inner_key] + [tuple(inner_key[0])]
            dr.line(cv.tr(kl), fill=(*col_o, 110), width=max(1, hw // 2), joint="curve")
            # the diagonal where the two glass planes meet: one crisp light line
            dr.line(cv.tr([tuple(pane1[0]), tuple(pane1[-1])]), fill=(255, 255, 255, 200), width=hw)

        cv.vector(lines)
        cv.vector(gem_draw)
        return cv.finish(scale)

    return Motif(body, opaque, pts, paint, None, "frame", glass)


# ----------------------------------------------------------------------------- raster / scoring


def raster(polys, size, scale):
    W = H = size // scale
    im = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(im)
    for p in polys:
        d.polygon([(x / scale, y / scale) for x, y in p], fill=255)
    return np.asarray(im) > 0


def inside_box(m: Motif, box, margin=2) -> bool:
    x0, y0, x1, y1 = box
    P = m.points
    return bool((P[:, 0] >= x0 + margin).all() and (P[:, 0] <= x1 - margin).all()
                and (P[:, 1] >= y0 + margin).all() and (P[:, 1] <= y1 - margin).all())


@dataclass
class Scored:
    score: float
    motif: Motif
    metrics: dict


def evaluate(m: Motif, inp: Inputs, small: dict) -> Optional[Scored]:
    if not inside_box(m, inp.figure_box):
        return None
    B = raster(m.body, inp.size, Q)
    O = raster(m.opaque, inp.size, Q)
    if not B.any() or not O.any():
        return None
    if (B & small["text"]).any():
        return None
    if m.glass and (raster(m.glass, inp.size, Q) & small["text"]).any():
        return None
    for x, y in inp.keep_points:
        xi, yi = int(x / Q), int(y / Q)
        if 0 <= yi < O.shape[0] and 0 <= xi < O.shape[1] and O[max(0, yi - 2):yi + 3, max(0, xi - 2):xi + 3].any():
            return None
    C = small["content"]
    on = (B & C).sum() / B.sum()
    o_on = (O & C).sum() / O.sum()
    if on < 0.2 or o_on < 0.5:
        return None
    occl = (B & C).sum() / max(1, C.sum())
    if occl > 0.15:  # never hide more than ~15 % of the drawing
        return None
    opq = O.sum() / max(1, small["content_area"])
    detail_under = (B & small["lines"]).sum() / max(1, small["lines"].sum())
    o_lines = (O & small["lines"]).sum() / O.sum()
    hatch = (B & small["avoid"]).sum() / B.sum() if small["avoid"] is not None else 0.0
    ys, xs = np.nonzero(B)
    cx, cy = xs.mean(), ys.mean()
    dist = math.hypot(cx - small["cx"], cy - small["cy"]) / small["diag"]
    span = math.hypot(xs.max() - xs.min(), ys.max() - ys.min()) / small["diag"]
    tilt = 0.0 if m.angle is None else abs(abs(math.degrees(m.angle)) - small["pref_angle"]) / 40.0
    spread, touched = 1.0, 1
    if small["regions"]:
        shares = np.array([B[y0:y1, x0:x1].sum() for x0, y0, x1, y1 in small["regions"]], float)
        tot = max(1.0, shares.sum())
        spread = float(shares.max() / tot)  # 1.0 = all in one tile
        touched = int((shares / tot > 0.08).sum())
    score = (1.6 * min(o_lines, 0.8) - 0.9 * tilt + 2.5 * on + 1.0 * o_on - 9.0 * abs(occl - 0.08)
             - 2.5 * hatch - 1.4 * dist - 1.2 * abs(span - (0.62 if m.kind == "ribbon" else 0.55))
             - 1.5 * max(0.0, detail_under - 0.18))
    if small["regions"] and len(small["regions"]) > 1:
        score -= 3.0 * max(0.0, spread - 0.45) - 0.25 * min(touched, 4)
    metrics = {"on_content": round(float(on), 3), "opaque_on_content": round(float(o_on), 3),
               "content_covered": round(float(occl), 3), "opaque_area_of_content": round(float(opq), 4),
               "line_detail_under_motif": round(float(detail_under), 3),
               "opaque_over_lines": round(float(o_lines), 3), "text_overlap": 0,
               "uv_overlap_marks_under_motif": round(float(hatch), 3),
               "largest_region_share": round(spread, 3), "regions_touched": touched}
    return Scored(score, m, metrics)


def prepare(inp: Inputs) -> dict:
    S = inp.size // Q
    small = {}
    small["content"] = np.asarray(Image.fromarray(inp.content).resize((S, S), Image.BOX)) > 40
    small["lines"] = np.asarray(Image.fromarray(inp.lines).resize((S, S), Image.BOX)) > 40
    t = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(t)
    pad = 6 * Q
    for x0, y0, x1, y1 in inp.forbidden:
        d.rectangle(((x0 - pad) / Q, (y0 - pad) / Q, (x1 + pad) / Q, (y1 + pad) / Q), fill=255)
    small["text"] = np.asarray(t) > 0
    small["avoid"] = None
    if inp.avoid is not None and inp.avoid.any():
        small["avoid"] = np.asarray(Image.fromarray((inp.avoid * 255).astype(np.uint8)).resize((S, S), Image.BOX)) > 30
    small["regions"] = [tuple(int(v / Q) for v in r) for r in (inp.regions or [])]
    fx0, fy0, fx1, fy1 = inp.figure_box
    ys, xs = np.nonzero(small["content"])
    if len(xs):
        small["cx"], small["cy"] = xs.mean(), ys.mean()
        small["bbox"] = (xs.min() * Q, ys.min() * Q, xs.max() * Q, ys.max() * Q)
    else:
        small["cx"], small["cy"] = (fx0 + fx1) / 2 / Q, (fy0 + fy1) / 2 / Q
        small["bbox"] = inp.figure_box
    bx0, by0, bx1, by1 = small["bbox"]
    small["pref_angle"] = min(72.0, max(32.0, math.degrees(math.atan2(by1 - by0, bx1 - bx0)) * 0.85))
    small["content_area"] = max(1.0, (bx1 - bx0) * (by1 - by0) / (Q * Q))
    small["diag"] = max(1.0, math.hypot(bx1 - bx0, by1 - by0) / Q)
    return small


def content_centres(small: dict, bbox) -> list:
    """Centroids of the content inside the 3 x 3 cells of bbox (motifs start on real drawing,
    also when the content is several separate figures)."""
    bx0, by0, bx1, by1 = [v / Q for v in bbox]
    C = small["content"]
    out = []
    for i in range(3):
        for j in range(3):
            x0, x1 = int(bx0 + (bx1 - bx0) * i / 3), int(bx0 + (bx1 - bx0) * (i + 1) / 3) + 1
            y0, y1 = int(by0 + (by1 - by0) * j / 3), int(by0 + (by1 - by0) * (j + 1) / 3) + 1
            ys, xs = np.nonzero(C[y0:y1, x0:x1])
            if len(xs) > 30:
                out.append(((xs.mean() + x0) * Q, (ys.mean() + y0) * Q, len(xs)))
    out.sort(key=lambda c: -c[2])
    return [(x, y) for x, y, _ in out[:5]]


def candidates(design: str, inp: Inputs, small: dict, scale: float = 1.0):
    """Candidate motifs around the content region (deterministic for the seed). Width, length and
    angle follow the size and proportions of the content (tall narrow areas get steeper ribbons).
    scale < 1: smaller fallback motifs centred on the content clusters (sparse / separate figures)."""
    rng = np.random.default_rng(inp.seed + int(scale * 1000))
    target = 0.012 * small["content_area"] * Q * Q * scale ** 2  # opaque parts ~1.2 % of the content region
    bx0, by0, bx1, by1 = small["bbox"]
    bw, bh = max(1.0, bx1 - bx0), max(1.0, by1 - by0)
    diag = math.hypot(bw, bh)
    centres = [(bx0 + bw * fx, by0 + bh * fy) for fx in (0.35, 0.5, 0.65) for fy in (0.35, 0.5, 0.65)]
    if scale < 1:
        centres = content_centres(small, small["bbox"]) or centres
        bw, bh = bw * scale, bh * scale  # local scale: one cluster rather than the whole spread
        diag = math.hypot(bw, bh)
    if design == "frame":
        base_w = float(np.clip(min(math.sqrt(bw * bh) * 0.03, min(bw, bh) * 0.06), 14, 64))
        for s in (0.4, 0.5, 0.6, 0.7):
            for cx, cy in centres:
                r = np.random.default_rng(int(rng.integers(0, 1 << 30)))
                fw, fh = bw * s * r.uniform(0.9, 1.08), bh * s * r.uniform(0.9, 1.08)
                if min(fw, fh) < base_w * 6:
                    continue
                yield frame((cx, cy), fw, fh, base_w, r, target)
        return
    w0 = float(min(np.clip(math.sqrt(bw * bh) * 0.06, 40 * max(scale, 0.6), 140), bw * 0.26, bh * 0.26))
    steep = math.degrees(math.atan2(bh, bw))  # diagonal of the region
    angles = sorted({a for a in (26, 38, 52, 66, round(steep * 0.92), round(min(82, steep)))})
    angles = [s_ * a for a in angles for s_ in (-1, 1)]
    for ang in angles:
        ang = math.radians(ang) + rng.normal(0, 0.02)
        for frac in (0.45, 0.58, 0.72):
            L = diag * frac
            bend = rng.uniform(0.04, 0.09) * (1 if rng.random() < 0.5 else -1)
            s_curve = bool(rng.random() < 0.6)
            back_len = float(np.clip(target / max(1.0, L * w0 * 0.9), 0.1, 0.22))
            twist_at = float(rng.uniform(0.3, 0.42))
            phase = float(rng.uniform(0, 6.28))
            for cx, cy in centres:
                yield ribbon((cx, cy), ang, L, w0, bend, s_curve, twist_at, back_len, phase)


def choose(design: str, inp: Inputs) -> Optional[Scored]:
    """Best candidate, preferring strict placements (>= 50 % on content, opaque parts >= 70 % on content);
    sparse content (e.g. a few small UV islands) relaxes that in steps instead of dropping the motif."""
    small = prepare(inp)
    if not small["content"].any():
        return None
    for scale in (1.0, 0.65, 0.45):  # full size first; smaller motifs only if nothing fits
        scored = [sc for sc in (evaluate(m, inp, small) for m in candidates(design, inp, small, scale)) if sc]
        for on_min, o_min in ((0.5, 0.7), (0.35, 0.6), (0.2, 0.5)):
            ok = [sc for sc in scored if sc.metrics["on_content"] >= on_min and sc.metrics["opaque_on_content"] >= o_min]
            if ok:
                best = max(ok, key=lambda sc: sc.score)
                best.metrics["placement_tier"] = on_min
                best.metrics["motif_scale"] = scale
                return best
    return None


# ----------------------------------------------------------------------------- supplied frame artwork


def frame_asset_path() -> Path:
    return Path(__file__).resolve().parents[1] / "assets" / "protection" / "frame.png"


@lru_cache(maxsize=1)
def frame_art() -> Optional[Image.Image]:
    p = frame_asset_path()
    if not p.exists():
        return None
    with Image.open(p) as im:
        return im.convert("RGBA")


def image_frame_box(target, art_size, size_share: float = FRAME_SIZE, max_stretch: float = FRAME_MAX_STRETCH):
    """Pixel box of the frame: centred on target, ~size_share of its width and height; the artwork's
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


def render_image_frame(inp: Inputs, target):
    """Place the supplied frame artwork (premultiplied resampling: no dark fringes)."""
    art = frame_art()
    if art is None:
        return None, {"design": "image_frame", "applied": False, "reason": "frame artwork missing"}
    x0, y0, x1, y1 = image_frame_box(target, art.size)
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    scaled = art.convert("RGBa").resize((w, h), Image.LANCZOS).convert("RGBA")
    layer = Image.new("RGBA", (inp.size, inp.size), (0, 0, 0, 0))
    layer.alpha_composite(scaled, (max(0, x0), max(0, y0)), (max(0, -x0), max(0, -y0)))
    A = np.asarray(layer.getchannel("A"))
    small = prepare(inp)
    S = inp.size // Q
    B = np.asarray(layer.getchannel("A").resize((S, S), Image.BOX)) > 40
    C = small["content"]
    tw, th = target[2] - target[0], target[3] - target[1]
    m = {"design": "image_frame", "applied": True, "frame_box": [x0, y0, x1, y1],
         "size_of_target": [round(w / max(1, tw), 3), round(h / max(1, th), 3)],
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


def render(design: str, inp: Inputs, scale: float = 1.0, target=None):
    """Choose and paint the motif. Returns (RGBA layer or None, metrics).
    target: pixel box of the structure to hide (image frame); defaults to the figure box."""
    design = design if design in DESIGNS else DEFAULT_DESIGN
    if design == "image_frame":
        layer, m = render_image_frame(inp, target or inp.figure_box)
        if layer is not None:
            layer, m["tone"] = apply_tone(layer, inp.seed)
        return layer, m
    best = choose(design, inp)
    if best is None:
        return None, {"design": design, "applied": False, "reason": "no placement on content without covering text"}
    layer = best.motif.paint(inp.size, scale)
    layer, tone = apply_tone(layer, inp.seed)
    m = dict(best.metrics, design=design, applied=True, tone=tone)
    A = np.asarray(layer.getchannel("A"))
    m["opaque_px"] = int((A == 255).sum())
    m["translucent_px"] = int(((A > 0) & (A < 255)).sum())
    return layer, m
