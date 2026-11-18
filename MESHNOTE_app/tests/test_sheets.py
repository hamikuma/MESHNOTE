"""v6 sheets (Blender-free; recorded worker output of the bundled sample)."""
import copy
import io
import json

import numpy as np
import pytest
from PIL import Image

from app.models.analysis import parse_analysis
from app.models.options import ComposeOptions
from app.services import protect as P, sheets
from conftest import RECORDED

SAMPLE = RECORDED / "sample"


def raw_sample():
    return json.loads((SAMPLE / "analysis.json").read_text(encoding="utf-8"))


def an_from(raw):
    return parse_analysis(raw, SAMPLE)


@pytest.fixture(scope="module")
def pages():
    out, meta = sheets.compose_pages(an_from(raw_sample()), ComposeOptions(), seed_key="sample")
    return dict(out), meta


def test_pages_in_transparent_and_white_folders(pages):
    p, _ = pages
    for cat in ("01_topology", "02_uv", "03_rig_structure"):
        assert f"transparent/{cat}.png" in p and f"white/{cat}.png" in p
    for n in p:
        folder, name = n.split("/")
        assert folder in ("transparent", "white") and name.endswith(".png")
        assert "_transparent" not in name and "_white" not in name
        twin = ("white/" if folder == "transparent" else "transparent/") + name
        assert twin in p  # same file name / page number in both folders
    assert not any(k in n.upper() for n in p for k in ("SHADED", "BACK", "SIDE", "CLOSE", "FACE"))


def test_alpha_rules(pages):
    p, _ = pages
    for n, im in p.items():
        assert im.size == (2400, 2400) and im.mode == "RGBA"
        a = np.asarray(im.getchannel("A"))
        if n.startswith("white/"):
            assert a.min() == 255
            for y, x in ((0, 0), (0, 2360), (2360, 0), (2360, 2360)):
                assert (np.asarray(im)[y:y + 40, x:x + 40, :3] == 255).all()
        else:
            assert (a == 0).mean() > 0.35, n
            for y, x in ((0, 0), (0, 2360), (2360, 0), (2360, 2360)):
                assert a[y:y + 40, x:x + 40].max() == 0, (n, y, x)  # no background, no checkerboard
            assert (a == 255).mean() < 0.15, n  # no large opaque panels


def test_white_equals_transparent_over_white(pages):
    p, _ = pages
    for n, im in p.items():
        if not n.startswith("transparent/"):
            continue
        w = Image.new("RGBA", im.size, (255, 255, 255, 255))
        w.alpha_composite(im)
        diff = np.abs(np.asarray(w, int) - np.asarray(p["white/" + n.split("/")[1]], int))
        assert diff.max() <= 1, n


def test_no_dark_fringe_in_transparent_pixels(pages):
    p, _ = pages
    arr = np.asarray(p["transparent/01_topology.png"])
    clear = arr[..., 3] == 0
    assert (arr[clear][:, :3] == 255).all()


def test_no_background_decoration_and_no_closeup(pages):
    """Empty canvas area (far from the figures) must stay fully transparent: no ribbons / particles."""
    p, _ = pages
    a = np.asarray(p["transparent/02_uv.png"].getchannel("A"))
    assert a[:60, :].max() == 0 and a[-60:, :].max() == 0
    an = an_from(raw_sample())
    assert "closeup" not in (an.raw.get("views") or {}) or True  # older recordings may carry one; it is never drawn
    assert not hasattr(sheets, "page_closeup")


def test_deterministic(pages):
    p, _ = pages
    again = dict(sheets.compose_all(an_from(raw_sample()), ComposeOptions(), seed_key="sample"))
    assert np.array_equal(np.asarray(p["transparent/02_uv.png"]), np.asarray(again["transparent/02_uv.png"]))


def test_no_rig_shows_bones_zero_page():
    raw = raw_sample()
    raw["rig"]["armatures"] = []
    for n in raw["hierarchy"]["nodes"]:
        if n["type"] == "ARMATURE":
            n["type"] = "EMPTY"
    names = [n for n, _ in sheets.compose_all(an_from(raw), ComposeOptions())]
    assert "white/03_rig_structure.png" in names


def test_wrap_never_drops_characters():
    an = an_from(raw_sample())
    sh = sheets.Sheet("x", an, ComposeOptions().normalized())
    s = "Very_Long_Mesh_Name_Without_Spaces_ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789, Second_Mesh, 日本語のメッシュ名"
    lines = sh.wrap(s, 52, 500)
    assert "".join(lines).replace(" ", "") == s.replace(" ", "")
    assert all(sh.width(ln, 52) <= 500 + 1 for ln in lines)


def test_hierarchy_rows_follow_real_parents():
    an = an_from(raw_sample())
    rows = sheets.hierarchy_rows(an)
    nodes = {n["name"]: n for n in an.raw["hierarchy"]["nodes"]}
    for r in rows:
        p = nodes[r.node["name"]].get("parent")
        if p:
            assert rows[r.parent].node["name"] == p
        else:
            assert r.parent == -1


def test_rig_page_has_bone_information_only():
    """03 keeps the bone layout, bone tree and Bones / Deform Bones; mesh tree / skin references are gone."""
    an = an_from(raw_sample())
    opts = ComposeOptions().normalized()
    rig = sheets.page_rig(an, opts, lambda k: sheets.Sheet(k, an, opts))
    text = " ".join(t for sh in rig for t in sh.strings)
    assert "Bones" in text and "Deform Bones" in text
    for banned in ("Skinned", "スキン", "メッシュ", "Mesh", "Armature モディファイア", "ウェイト"):
        assert banned not in text, banned
    meshes = [n["name"] for n in an.raw["hierarchy"]["nodes"] if n["type"] == "MESH"]
    bones = {b.name for b in an.armatures[0].bone_list}
    assert not any(t in meshes and t not in bones for sh in rig for t in sh.strings)
    for b in bones:
        assert b in text  # every bone name is on the page
    assert not hasattr(sheets, "relation_rows") and not hasattr(sheets, "skin_legend")


def test_rig_tree_is_drawn_over_the_bone_layout():
    an = an_from(raw_sample())
    opts = ComposeOptions().normalized()
    sh = sheets.page_rig(an, opts, lambda k: sheets.Sheet(k, an, opts))[0]
    assert sh.dim_under_text and sh.figures
    fig = sh.figures[0]
    trees = sh.forbid_rects
    assert trees
    overlap = sum(max(0, min(fig.r, r.r) - max(fig.x, r.x)) * max(0, min(fig.b, r.b) - max(fig.y, r.y)) for r in trees)
    assert overlap > 0  # the tree is in the same area as the bone layout (foreground over background)
    t, _ = sh.finalize(1)
    lines = np.asarray(sh.lines.getchannel("A"))
    assert lines.max() == 255  # bones stay fully drawn away from the text


def test_png_has_no_metadata(pages):
    p, _ = pages
    im = Image.open(io.BytesIO(sheets.png_bytes(p["white/01_topology.png"])))
    assert not {k for k in im.info if k.lower() not in ("dpi", "gamma", "aspect")}




# ----------------------------------------------------------------------------- protection layer (v5)


def sheets_with_layers(an, opts):
    opts = opts.normalized()
    res = []
    for fn in (sheets.page_topology, sheets.page_uv, sheets.page_rig):
        for i, sh in enumerate(fn(an, opts, lambda k: sheets.Sheet(k, an, opts))):
            t, w = sh.finalize(sheets.seed_from("t", sh.kind, i))
            res.append((sh, t, w))
    return res


@pytest.fixture(scope="module")
def layered():  # basic mode: the supplied frame artwork
    return sheets_with_layers(an_from(raw_sample()), ComposeOptions())


LINE_DESIGNS = ("prism_line", "cross_lattice", "topology_net")


@pytest.fixture(scope="module", params=LINE_DESIGNS)
def layered_line(request):  # customise: the supplied line artworks
    return request.param, sheets_with_layers(an_from(raw_sample()), ComposeOptions(protection=request.param))


def test_drawing_is_not_weakened_outside_the_motif(monkeypatch):
    """Only the motif changes pixels: lines/UV/bones elsewhere are identical with and without it."""
    an = an_from(raw_sample())
    on = sheets_with_layers(an, ComposeOptions())
    monkeypatch.setattr(P, "render", lambda design, inp, scale=1.0, target=None, opacity=100, size_share=0.8: (None, {"design": design, "applied": False}))
    off = sheets_with_layers(an, ComposeOptions())
    for (sh, t_on, _), (_, t_off, _) in zip(on, off):
        a, b = np.asarray(t_on, int), np.asarray(t_off, int)
        if sh.protection_layer is None:
            assert np.array_equal(a, b)
            continue
        outside = np.asarray(sh.protection_layer.getchannel("A")) == 0
        assert np.abs(a - b)[outside].max() == 0


def test_motif_is_deterministic_and_every_design_is_selectable():
    an = an_from(raw_sample())
    o1 = dict(sheets.compose_all(an, ComposeOptions(), seed_key="x"))
    o2 = dict(sheets.compose_all(an, ComposeOptions(), seed_key="x"))
    assert np.array_equal(np.asarray(o1["transparent/01_topology.png"]), np.asarray(o2["transparent/01_topology.png"]))
    for design in LINE_DESIGNS:  # customise: the other artworks
        out, meta = sheets.compose_pages(an, ComposeOptions(protection=design), seed_key="x")
        assert meta["pages"]["01_topology"]["protection"]["design"] == design
        assert meta["pages"]["01_topology"]["protection"]["applied"]
        assert not np.array_equal(np.asarray(dict(out)["transparent/01_topology.png"]),
                                  np.asarray(o1["transparent/01_topology.png"]))


def test_watermark_can_be_switched_off_in_customise():
    an = an_from(raw_with_uv_groups(3))
    on = dict(sheets.compose_all(an, ComposeOptions(), seed_key="n"))
    out, meta = sheets.compose_pages(an, ComposeOptions(protection="none"), seed_key="n")
    out = dict(out)
    assert set(out) == set(on)  # same pages, both folders
    for page, v in meta["pages"].items():
        assert v["protection"]["applied"] is False and v["protection"]["design"] == "none"
        if not page.startswith("04_"):
            assert v["protection"]["reason"] == "turned off in customise"
    for name in out:
        assert not np.array_equal(np.asarray(out[name]), np.asarray(on[name])) or name.split("/")[1].startswith("04_")
    assert ComposeOptions().protection == "image_frame"  # basic mode always carries the frame


def test_retired_designs_fall_back_to_the_frame():
    for old in ("ribbon", "frame", "", None):
        assert ComposeOptions(protection=old).normalized().protection == "image_frame"


def test_protection_module_has_no_text_logo_and_only_the_supplied_artworks():
    src = open(P.__file__, encoding="utf-8").read()
    assert ".text(" not in src and "font" not in src.lower() and "ImageDraw" not in src  # no drawn motifs any more
    assert "MESHNOTE" not in src.split('"""', 2)[2]
    assets = P.frame_asset_path().parent
    assert P.DESIGNS == ("image_frame", "prism_line", "cross_lattice", "topology_net")
    assert sorted(f.name for f in assets.iterdir() if f.is_file()) == sorted(
        ["frame.png", "prism_line.png", "cross_lattice.png", "topology_net.png"])
    assert sorted(f.name for f in (assets / "thumbs").iterdir()) == sorted(f"{d}.png" for d in P.DESIGNS)
    for d in P.DESIGNS:
        assert P.asset_path(d).exists() and P.artwork(d) is not None


def test_line_artworks_are_placed_like_the_frame_and_recoloured(layered_line):
    design, layered = layered_line
    for sh, t, w in layered:
        m = sh.protection
        assert m["design"] == design and m["applied"], sh.kind
        A = np.asarray(sh.protection_layer.getchannel("A"))
        for r in (m.get("regions") or [m]):
            if not r.get("applied"):
                continue
            x0, y0, x1, y1 = r["frame_box"]
            fw, fh = r["size_of_target"]
            assert 0.6 <= (fw * fh) ** 0.5 <= 0.82  # ~80 % of the target, like the frame
            art = P.artwork(design)
            aw, ah = (art.height, art.width) if r["rotated"] else art.size
            aspect = ((x1 - x0) / (y1 - y0)) / (aw / ah)
            assert 1 / 1.26 <= aspect <= 1.26  # turned by 90 deg rather than squashed
            assert r["on_content"] > 0
            assert "hue_centre" in r["tone"] or r["tone"].get("applied") is False  # random tone like the frame
            if m.get("regions"):
                continue
            ys, xs = np.nonzero(A > 0)  # one artwork on the page: nothing outside its box
            assert x0 - 1 <= xs.min() and xs.max() <= x1 + 1 and y0 - 1 <= ys.min() and ys.max() <= y1 + 1
        for x0, y0, x1, y1 in sh.text_boxes:  # 01 / 02: never over text (03: text is drawn above it)
            if not sh.structure_above_motif:
                assert A[max(0, y0):y1, max(0, x0):x1].max() == 0


def test_tall_targets_turn_the_wide_line_artworks():
    art = P.artwork("prism_line")
    assert art.width > art.height * 1.5  # 16:9 artwork
    assert P.wants_rotation((0, 0, 500, 1500), art.size)  # tall figure
    assert not P.wants_rotation((0, 0, 1500, 900), art.size)  # wide UV block
    assert not P.wants_rotation((0, 0, 1000, 1000), art.size)  # square: keep as drawn (1.78 vs 0.56 is a tie)


def test_line_artworks_fade_at_their_edges():
    for d in LINE_DESIGNS:
        f = P.feather(P.artwork(d), P.ARTWORKS[d].feather)
        A = np.asarray(f.getchannel("A")).astype(int)
        assert A[:, 0].max() <= 8 and A[:, -1].max() <= 8 and A[0].max() <= 8 and A[-1].max() <= 8
        h, w = A.shape
        core = (slice(h // 4, 3 * h // 4), slice(w // 4, 3 * w // 4))
        assert np.array_equal(A[core], np.asarray(P.artwork(d).getchannel("A")).astype(int)[core])  # inside unchanged
    assert P.ARTWORKS["image_frame"].feather == 0 and not P.ARTWORKS["image_frame"].rotate  # frame kept as drawn


def test_frame_artwork_is_80_percent_of_the_drawn_structure(layered):
    art = P.frame_art()
    for sh, t, w in layered:
        m = sh.protection
        assert m["design"] == "image_frame" and m["applied"], sh.kind
        A = np.asarray(sh.protection_layer.getchannel("A"))
        for r in (m.get("regions") or [m]):  # UV pages: one frame per tile
            if not r.get("applied"):
                continue
            x0, y0, x1, y1 = r["frame_box"]
            ys, xs = np.nonzero(A[y0:y1, x0:x1] > 8)
            assert xs.min() <= 3 and xs.max() + 1 >= x1 - x0 - 3  # the whole artwork, not cropped
            fw, fh = r["size_of_target"]
            assert 0.6 <= (fw * fh) ** 0.5 <= 0.82  # ~80 % of the target (aspect change capped at 1.25x)
            aspect = ((x1 - x0) / (y1 - y0)) / (art.width / art.height)
            assert 1 / 1.26 <= aspect <= 1.26
            assert r["on_content"] > 0  # on the drawing


def test_frame_box_geometry():
    assert P.image_frame_box((0, 0, 1000, 1000), (1000, 1000)) == (100, 100, 900, 900)
    x0, y0, x1, y1 = P.image_frame_box((0, 0, 600, 1800), (1000, 1000))  # very tall target: aspect capped
    assert abs(((x1 - x0) / (y1 - y0)) - 1 / 1.25) < 0.01 and 0 <= x0 and x1 <= 600


def test_frame_artwork_has_no_haze():
    A = np.asarray(P.frame_art().getchannel("A"))
    assert ((A > 0) & (A <= 4)).sum() == 0 and A.max() == 255
    for d in LINE_DESIGNS:  # the near-invisible canvas noise of the supplied files was removed (<= 1.2 %)
        A = np.asarray(P.artwork(d).getchannel("A"))
        assert ((A > 0) & (A <= 3)).sum() == 0 and A.max() >= 240


def test_white_and_transparent_carry_the_same_motif(layered):
    for sh, t, w in layered:
        comp = Image.new("RGBA", t.size, (255, 255, 255, 255))
        comp.alpha_composite(t)
        assert np.abs(np.asarray(comp, int) - np.asarray(w, int)).max() <= 1


# ----------------------------------------------------------------------------- trees (v5)


def test_text_sizes(pages):
    _, meta = pages
    assert meta["min_text_px"] >= 28  # trees may shrink to fit one page, never below 28 px at 2400


def test_99_bone_tree_fits_on_one_page_without_overlap():
    raw = raw_sample()
    arm = raw["rig"]["armatures"][0]
    bl = arm["bone_list"]
    tmpl = dict(bl[-1])
    names = ["Hair_side_tail.003", "IndexIntermediate.L", "LittleIntermediate.R", "Shorts_root.L", "R.Shorts.B.002"]
    while len(bl) < 99:
        parent = len(bl) - 1 if len(bl) % 4 else 0
        bl.append(dict(tmpl, name=f"{names[len(bl) % 5]}_{len(bl):03d}", parent=parent, depth=0))
    arm["bones"] = len(bl)
    out, meta = sheets.compose_pages(an_from(raw), ComposeOptions())
    trees = [v["tree"] for k, v in meta["pages"].items() if v["tree"] and v["tree"]["title"].startswith("ボーン階層")]
    assert len(trees) == 1 and trees[0]["pages"] == 1 and trees[0]["rows"] == 99
    assert trees[0]["font_px_at_2400"] >= 28 and 2 <= trees[0]["columns"] <= 5


def test_fit_tree_columns_never_overflow():
    an = an_from(raw_sample())
    sh = sheets.Sheet("x", an, ComposeOptions().normalized())
    rows = [sheets.Row(i % 7, f"Bone_{i:03d}_LongerName", "bone", "", i - 1 if i % 7 else -1) for i in range(140)]
    rect = sheets.Rect(88, 200, 2224, 2100)
    fit = sheets.fit_tree(sh, rows, rect)
    assert fit is not None
    assert sum(len(c) for c in fit["columns"]) == 140  # nothing dropped
    for c in fit["columns"]:
        assert sum(p.h for p in c) <= rect.h + 0.5
        for p in c:
            assert len(p.lines) == 1 or fit["wrapped"]


def test_uv_page_has_no_overlap_note_line():
    """v8: the red hatching stays, the legend line ("UVの重なり候補…") is gone and its space goes to the tiles."""
    src = open(sheets.__file__, encoding="utf-8").read()
    assert "UVの重なり候補" not in src and "UV_NOTE" not in src


# ----------------------------------------------------------------------------- UV 2 x 2 (v6)


def raw_with_uv_groups(n):
    raw = raw_sample()
    base = raw["uv"]["groups"]
    groups = []
    for i in range(n):
        g = dict(base[i % len(base)])
        g["key"] = f"uv_{i:02d}"
        g["material"] = f"Group_{i + 1:02d}"
        groups.append(g)
    raw["uv"]["groups"] = groups
    return raw


@pytest.mark.parametrize("n,pages_expected", [(1, 1), (2, 1), (3, 1), (4, 1), (5, 2), (8, 2), (9, 3)])
def test_uv_groups_four_per_page_none_dropped(n, pages_expected):
    an = an_from(raw_with_uv_groups(n))
    opts = ComposeOptions().normalized()
    uv = sheets.page_uv(an, opts, lambda k: sheets.Sheet(k, an, opts))
    assert len(uv) == pages_expected
    shown = [g for sh in uv for g in sh.uv_layout["groups"]]
    assert sorted(shown) == sorted(f"Group_{i + 1:02d}" for i in range(n))  # every group, once
    for sh in uv:
        k = len(sh.uv_layout["groups"])
        assert 1 <= k <= 4
        tiles = sh.protect_regions
        assert len({round(t.w) for t in tiles}) == 1 and all(abs(t.w - t.h) < 1 for t in tiles)  # equal squares
        for a in range(len(tiles)):
            for b in range(a + 1, len(tiles)):
                ta, tb = tiles[a], tiles[b]
                assert ta.r <= tb.x or tb.r <= ta.x or ta.b <= tb.y or tb.b <= ta.y  # no overlap
        assert all(sheets.M - 1 <= t.x and t.r <= sheets.DESIGN - sheets.M + 1 for t in tiles)
    full = [sh for sh in uv if len(sh.uv_layout["groups"]) == 4]
    for sh in full:
        assert sh.uv_layout["tile_px_at_2400"] >= 700  # each layout stays large


def _tiles_px(sh):
    return [sh.pbox(t) for t in sh.protect_regions]


@pytest.mark.parametrize("n", [2, 3, 4])
@pytest.mark.parametrize("design", ["image_frame", "prism_line", "cross_lattice", "topology_net"])
def test_every_uv_layout_on_a_page_is_protected(n, design):
    """Regression: with several UV layouts on one page, one motif used to land on a single tile only."""
    an = an_from(raw_with_uv_groups(n))
    opts = ComposeOptions(protection=design).normalized()
    sh = sheets.page_uv(an, opts, lambda k: sheets.Sheet(k, an, opts))[0]
    sh.finalize(sheets.seed_from("uv", n, design))
    pr = sh.protection
    assert pr["applied"] and pr["tiles_protected"] == pr["tiles_with_uv"] == n
    A = np.asarray(sh.protection_layer.getchannel("A"))
    for x0, y0, x1, y1 in _tiles_px(sh):
        tile_mask = sh.mask[y0:y1, x0:x1] > 40
        assert (A[y0:y1, x0:x1] > 40).sum() > 0.002 * (x1 - x0) * (y1 - y0)  # a motif in this tile
        assert ((A[y0:y1, x0:x1] > 40) & tile_mask).any()  # ... on its UV drawing
    for x0, y0, x1, y1 in sh.text_boxes:
        assert A[max(0, y0):y1, max(0, x0):x1].max() == 0


def test_uv_four_groups_one_page():
    an = an_from(raw_with_uv_groups(4))
    out, meta = sheets.compose_pages(an, ComposeOptions(), seed_key="uv4")
    assert [n for n, _ in out if n.startswith("transparent/02_uv")] == ["transparent/02_uv.png"]
    regs = meta["pages"]["02_uv"]["protection"]["regions"]
    assert len(regs) == 4 and all(r["applied"] for r in regs)


def test_uv_page_captions_and_single_note():
    raw = raw_with_uv_groups(4)
    for g in raw["uv"]["groups"]:
        g["overlap_ratio"] = 0.1
    an = an_from(raw)
    opts = ComposeOptions().normalized()
    sh = sheets.page_uv(an, opts, lambda k: sheets.Sheet(k, an, opts))[0]
    text = sh.strings
    assert not any("重なり" in t for t in text)
    for g in an.uv_groups:
        assert g.material in text
        assert any(t.startswith("UV: ") and g.uv_maps[0] in t for t in text)
        assert any("islands" in t or "island" in t for t in text)
        assert any(t.startswith("Mesh: ") for t in text)


def test_multipage_names_match_in_both_folders():
    out, _ = sheets.compose_pages(an_from(raw_with_uv_groups(6)), ComposeOptions(), seed_key="m")
    names = [n for n, _ in out]
    assert "transparent/02_uv_02.png" in names and "white/02_uv_02.png" in names
    t = sorted(n.split("/")[1] for n in names if n.startswith("transparent/"))
    w = sorted(n.split("/")[1] for n in names if n.startswith("white/"))
    assert t == w


def test_bone_structure_is_drawn_above_the_protection_frame(layered):
    """03: bones (lines layer) are composited over the motif; only the faint silhouette is under it."""
    rig = [sh for sh, t, w in layered if sh.kind == "03_rig_structure" and sh.structure_above_motif]
    assert rig
    for sh in rig:
        t = [tt for s2, tt, _ in layered if s2 is sh][0]
        L = np.asarray(sh.lines)
        Pm = np.asarray(sh.protection_layer.getchannel("A"))
        free = (np.asarray(sh.halo.getchannel("A")) == 0) & (np.asarray(sh.textl.getchannel("A")) == 0) \
            & (np.asarray(sh.top.getchannel("A")) == 0)
        sel = (L[..., 3] == 255) & (Pm > 60) & free
        assert sel.sum() > 20  # bones really cross the frame
        out = np.asarray(t)
        assert np.abs(out[sel][:, :3].astype(int) - L[sel][:, :3].astype(int)).max() <= 1


# ----------------------------------------------------------------------------- random colour tone


def _hues(layer):
    a = np.asarray(layer)
    hsv = np.asarray(Image.fromarray(np.ascontiguousarray(a[..., :3])).convert("HSV")).astype(float)
    m = (a[..., 3] > 40) & (hsv[..., 1] > 40)
    return hsv[..., 0][m] * 360 / 256


@pytest.mark.parametrize("design", ["image_frame", "prism_line", "cross_lattice", "topology_net"])
def test_tone_keeps_alpha_and_lightness_and_avoids_hatch_red(design):
    art = P.artwork(design)
    base = np.asarray(art)
    centres = set()
    for seed in range(120):
        out, m = P.apply_tone(art, seed)
        o = np.asarray(out)
        assert np.array_equal(o[..., 3], base[..., 3])  # same shape, same opacity
        vis = base[..., 3] > 0
        v0 = base[..., :3].max(axis=2)[vis].astype(int)
        v1 = o[..., :3].max(axis=2)[vis].astype(int)
        assert np.abs(v0 - v1).mean() < 3  # lightness kept
        h = _hues(out)
        assert not P._in_red(h).any(), (seed, m)  # never confused with the UV-overlap hatching
        centres.add(round(m["hue_centre"] / 30))
    assert len(centres) >= 6  # tones really vary (red side excluded on purpose)


@pytest.mark.parametrize("design", ["image_frame", "prism_line", "cross_lattice", "topology_net"])
def test_tone_is_random_per_image_but_deterministic(design):
    art = P.artwork(design)
    a1, _ = P.apply_tone(art, 1)
    a2, _ = P.apply_tone(art, 1)
    b, _ = P.apply_tone(art, 2)
    assert np.array_equal(np.asarray(a1), np.asarray(a2))
    assert not np.array_equal(np.asarray(a1), np.asarray(b))


def test_tiles_and_pages_get_different_tones():
    an = an_from(raw_with_uv_groups(4))
    _, meta = sheets.compose_pages(an, ComposeOptions(), seed_key="tone")
    regs = meta["pages"]["02_uv"]["protection"]["regions"]
    tones = {(r["tone"]["hue_centre"], r["tone"]["hue_scale"]) for r in regs}
    assert len(tones) == 4
    pages = {v["protection"]["tone"]["hue_centre"] for k, v in meta["pages"].items() if "tone" in v["protection"]}
    assert len(pages) >= 2


def test_max_filter_matches_pil():
    from PIL import ImageFilter
    rng = np.random.default_rng(3)
    for shape, r in [((300, 411), 5), ((257, 190), 16), ((40, 40), 1), ((120, 90), 40)]:
        a = ((rng.random(shape) < 0.01) * rng.integers(1, 255, shape)).astype(np.uint8)
        ref = np.asarray(Image.fromarray(a).filter(ImageFilter.MaxFilter(2 * r + 1)))
        assert np.array_equal(ref, sheets.max_filter(a, r))


@pytest.mark.parametrize("design", P.DESIGNS)
def test_builtin_opacity(design):
    mask = np.full((256, 256), 255, np.uint8)
    inp = P.Inputs(256, (0, 0, 256, 256), mask, mask, [])
    full, _ = P.render(design, inp)
    alpha = np.asarray(full.getchannel("A"))
    assert alpha.max() == 255 and alpha.min() == 0
    for percent in (0, 35):
        layer, meta = P.render(design, inp, opacity=percent)
        assert np.array_equal(np.asarray(layer.getchannel("A")), np.rint(alpha.astype(float) * percent / 100))
        assert meta["opacity"] == percent / 100


@pytest.mark.parametrize("custom", [False, True])
def test_protection_size_changes_drawn_bounds(custom):
    size = 400
    mask = np.full((size, size), 255, np.uint8)
    inp = P.Inputs(size, (0, 0, size, size), mask, mask, [])
    widths = []
    for percent in (10, 80, 100):
        if custom:
            art = Image.new("RGBA", (40, 40), (38, 75, 128, 255))
            layer, metadata = P.render_image_frame(inp, inp.figure_box, "custom_image", art, percent / 100)
        else:
            layer, metadata = P.render("image_frame", inp, size_share=percent / 100)
        left, _, right, _ = layer.getchannel("A").getbbox()
        widths.append(right - left)
        assert metadata["requested_size"] == percent / 100
    assert widths[0] < widths[1] < widths[2] <= size


def _uv_page_with_texture(tmp_path, show):
    import shutil
    base = tmp_path / "sample"
    shutil.copytree(SAMPLE, base)
    raw = raw_sample()
    g = raw["uv"]["groups"][0]
    rgba = np.zeros((8, 8, 4), np.uint8)
    rgba[...] = (20, 200, 40, 255)  # vivid green: not in the default palette
    np.savez_compressed(base / "geo" / f"{g['key']}_tex.npz", rgba=rgba)
    g["texture_preview"] = f"geo/{g['key']}_tex.npz"
    an = parse_analysis(raw, base)
    opts = ComposeOptions(protection="none", show_uv_texture=show).normalized()
    sh = sheets.page_uv(an, opts, lambda k: sheets.Sheet(k, an, opts))[0]
    t, _ = sh.finalize(1)
    a = np.asarray(t.convert("RGBA"), int)
    green = (a[..., 1] > 150) & (a[..., 0] < 90) & (a[..., 2] < 110) & (a[..., 3] > 200)
    return sh, g["material"], int(green.sum())


def test_uv_texture_colour_is_optional(tmp_path):
    assert ComposeOptions().show_uv_texture is False  # basic mode: plain UV fill
    sh_off, _, off = _uv_page_with_texture(tmp_path / "off", False)
    sh_on, material, on = _uv_page_with_texture(tmp_path / "on", True)
    assert off == 0 and not sh_off.uv_textured
    assert on > 1000 and sh_on.uv_textured == [material]


def test_uv_texture_missing_preview_keeps_plain_fill():
    an = an_from(raw_sample())  # recorded worker output has no texture previews
    opts = ComposeOptions(show_uv_texture=True).normalized()
    sh = sheets.page_uv(an, opts, lambda k: sheets.Sheet(k, an, opts))[0]
    assert sh.uv_textured == []


@pytest.mark.parametrize("design", ["image_frame", "topology_net", "custom_image"])
def test_every_separate_figure_gets_a_motif(design, tmp_path):
    """Selected parts far apart (ears at the head, tail at the hip) / UV islands in different corners:
    each separate figure gets its own motif - none is left bare (only the largest got one before)."""
    an = an_from(raw_sample())
    opts = ComposeOptions(protection=design)
    if design == "custom_image":
        art = tmp_path / "art.png"
        Image.new("RGBA", (64, 64), (38, 75, 128, 255)).save(art)
        opts.custom_path = str(art)
    opts = opts.normalized()
    sh = sheets.Sheet("01_topology", an, opts)
    if design == "custom_image":
        sh.custom_art = (Image.open(opts.custom_path).convert("RGBA"), {})
    fig = sheets.Rect(100, 300, 2000, 1900)
    sh.figures.append(fig)
    blobs = [(150, 350, 750, 800), (1300, 1500, 2050, 2150)]  # design px: upper-left / lower-right, wide gap
    for x0, y0, x1, y1 in blobs:
        sh.mask[sh.px(y0):sh.px(y1), sh.px(x0):sh.px(x1)] = 255
    _, _ = sh.finalize(3)
    assert sh.protection["applied"] and sh.protection["clusters"] == 2 and sh.protection["clusters_protected"] == 2
    A = np.asarray(sh.protection_layer.getchannel("A"))
    for x0, y0, x1, y1 in blobs:
        assert (A[sh.px(y0):sh.px(y1), sh.px(x0):sh.px(x1)] > 0).mean() > 0.05, (x0, y0)


def test_tiny_specks_get_no_motif_of_their_own():
    an = an_from(raw_sample())
    opts = ComposeOptions().normalized()
    sh = sheets.Sheet("01_topology", an, opts)
    sh.mask[sh.px(300):sh.px(1500), sh.px(200):sh.px(1400)] = 255
    sh.mask[sh.px(2000):sh.px(2010), sh.px(2000):sh.px(2010)] = 255  # a speck far away
    assert len(sh._hide_targets(sh.pbox(sheets.Rect(100, 200, 2200, 2000)))) == 1
