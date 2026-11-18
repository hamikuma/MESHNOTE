"""v7: Materials count, shape key / animation names, page 04, customise switches, Unity clips.

Blender-free: recorded worker output of the bundled sample, with the new analysis fields injected.
"""
import copy
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.models.analysis import parse_analysis
from app.models.options import OUTPUT_FLAGS, PAGE_ELEMENTS, ComposeOptions
from app.services import batch, sheets, unity_anim
from conftest import RECORDED

SAMPLE = RECORDED / "sample"


def raw_sample():
    return json.loads((SAMPLE / "analysis.json").read_text(encoding="utf-8"))


def with_features(sk=None, anims=None, raw=None):
    raw = copy.deepcopy(raw or raw_sample())
    if sk is not None:
        raw["shape_keys"] = {"status": "ok", "objects": sk}
    if anims is not None:
        raw["animations"] = {"status": "ok", "names": anims}
    return raw


def an_from(raw):
    return parse_analysis(raw, SAMPLE)


def compose(raw, **opts):
    pages, meta = sheets.compose_pages(an_from(raw), ComposeOptions(**opts), seed_key="t")
    return dict(pages), meta


def features_only(raw, **opts):
    """Only page 04 (fast)."""
    o = ComposeOptions(**opts).normalized()
    an = an_from(raw)
    return sheets.page_features(an, o, lambda k: sheets.Sheet(k, an, o))


def boxes_overlap(boxes):
    for i in range(len(boxes)):
        a = boxes[i]
        for b in boxes[i + 1:]:
            if a[0] < b[2] - 1 and b[0] < a[2] - 1 and a[1] < b[3] - 1 and b[1] < a[3] - 1:
                return (a, b)
    return None


def drawn_names(sh):
    """Names as drawn (wrapped lines of one name are consecutive strings)."""
    return list(sh.strings)


JP = ["まばたき", "笑い", "ω", "ω上", "目_閉じ_左", "口角上げ（強）", "照れ★", "Eye_Close_L", "Mouth_A"]
SK = [{"mesh": "Body", "objects": ["Body"], "names": JP}, {"mesh": "Hair", "objects": ["Hair"], "names": ["Hair_Short"]}]
AN = ["Idle", "Walk", "Run"]


# ----------------------------------------------------------------------------- options


def test_options_defaults_everything_on_and_normalized_types():
    o = ComposeOptions()
    assert all(getattr(o, k) is True for k in OUTPUT_FLAGS)
    assert o.any_page_enabled() and all(o.page_enabled(p) for p in PAGE_ELEMENTS)
    n = ComposeOptions(export_uv="false", show_wireframe=0, show_animations="1", resolution="3000").normalized()
    assert n.export_uv is False and n.show_wireframe is False and n.show_animations is True and n.resolution == 3000
    assert ComposeOptions(resolution="x", protection="?", camera="?").normalized().to_dict()["resolution"] == 2400
    f = ComposeOptions.from_dict({"export_rig": False, "unknown_key": 1})
    assert f.export_rig is False and f.page_enabled("export_rig") is False


def test_page_enabled_needs_page_and_one_element():
    o = ComposeOptions(show_wireframe=False, show_mesh_tree=False, show_topology_stats=False, show_material_count=False)
    assert not o.page_enabled("export_topology")
    assert not ComposeOptions(show_uv_layout=False).page_enabled("export_uv")  # the note alone means nothing
    assert not ComposeOptions(show_shape_keys=False, show_animations=False).page_enabled("export_features")
    off = ComposeOptions().with_outputs(False)
    assert not off.any_page_enabled()
    assert off.with_outputs(True).any_page_enabled()


# ----------------------------------------------------------------------------- analysis model


def test_material_count_uses_measured_usage_or_schema10_faces():
    raw = raw_sample()
    raw.pop("material_usage", None)
    an = an_from(raw)  # schema 1.0: derived from the measured face counts per material
    assert an.materials_used == sum(1 for m in raw["materials"] if m["faces"] > 0)
    raw["material_usage"] = {"count": 2}
    assert an_from(raw).materials_used == 2
    raw["material_usage"] = {"count": None, "error": "X"}
    assert an_from(raw).materials_used is None  # unmeasured: never a guess
    raw.pop("material_usage")
    raw.pop("materials")
    assert an_from(raw).materials_used is None


def test_unmeasured_and_empty_are_different():
    raw = raw_sample()
    for k in ("shape_keys", "animations"):
        raw.pop(k, None)
    an = an_from(raw)  # old analysis.json: still loads
    assert an.shape_key_groups is None and an.animation_names is None
    an = an_from(with_features([], [], raw))
    assert an.shape_key_groups == [] and an.animation_names == []
    raw["animations"] = {"status": "error", "names": []}
    assert an_from(raw).animation_names is None
    raw["shape_keys"] = {"status": "error", "objects": []}
    assert an_from(raw).shape_key_groups is None


def test_shape_key_groups_labels_and_shared_meshes():
    sk = [{"mesh": "Body.001", "label": "Body", "objects": ["Body.001"], "names": ["A"]},
          {"mesh": "Ribbon_L", "objects": ["Ribbon_L", "Ribbon_R"], "names": ["Wave"]},
          {"mesh": "Skirt", "objects": ["Skirt"], "names": []}]
    g = an_from(with_features(sk, [])).shape_key_groups
    assert g == [{"mesh": "Body", "names": ["A"]}, {"mesh": "Ribbon_L, Ribbon_R", "names": ["Wave"]}]
    clash = [{"mesh": "Body.001", "label": "Body", "objects": ["Body.001"], "names": ["A"]},
             {"mesh": "Body", "objects": ["Body"], "names": ["B"]}]
    g = an_from(with_features(clash, [])).shape_key_groups
    assert [x["mesh"] for x in g] == ["Body.001", "Body"]  # a short label never merges two meshes


def test_animation_names_deduplicated_in_order():
    assert an_from(with_features([], ["Idle", "Walk", "Idle", ""])).animation_names == ["Idle", "Walk"]


# ----------------------------------------------------------------------------- 01 materials


def test_topology_shows_materials_with_the_three_counts():
    raw = raw_sample()
    raw["material_usage"] = {"count": 7}
    an = an_from(raw)
    o = ComposeOptions()
    sh = sheets.page_topology(an, o, lambda k: sheets.Sheet(k, an, o))[0]
    for label in ("Triangles", "Vertices", "Mesh Objects", "Materials"):
        assert label in sh.strings
    assert "7" in sh.strings
    assert boxes_overlap(sh.text_boxes[:8]) is None
    raw["material_usage"] = {"count": None}
    an = an_from(raw)
    sh = sheets.page_topology(an, o, lambda k: sheets.Sheet(k, an, o))[0]
    i = sh.strings.index("Materials")
    assert sh.strings[i + 1] == "—"


# ----------------------------------------------------------------------------- 04 page


def test_page4_both_sections_one_page_names_only():
    pages = features_only(with_features(SK, AN))
    assert len(pages) == 1
    sh = pages[0]
    s = drawn_names(sh)
    assert s[0] != "" and "SHAPE KEYS" in s and "ANIMATIONS" in s
    for n in JP + ["Hair_Short"] + AN:
        assert n in s
    assert "Body" in s and "Hair" in s  # grouped by mesh
    assert boxes_overlap(sh.text_boxes) is None
    lay = sh.feature_layout
    assert lay["pages"] == 1 and lay["split"][0] >= lay["split"][1]
    assert sh.min_text_px >= sheets.FEAT_MIN
    # no protection motif on the text page; transparent / white consistent
    t, w = sh.finalize(1)
    assert sh.protection["applied"] is False and "text-only" in sh.protection["reason"]
    wt = Image.new("RGBA", t.size, (255, 255, 255, 255))
    wt.alpha_composite(t)
    assert np.abs(np.asarray(wt, int) - np.asarray(w, int)).max() <= 1


def test_page4_only_shape_keys_or_only_animations_use_the_whole_page():
    sk = features_only(with_features(SK, []))[0]
    assert "SHAPE KEYS" in sk.strings and "ANIMATIONS" not in sk.strings
    an = features_only(with_features([], AN + ["ジャンプ"]))[0]
    assert "ANIMATIONS" in an.strings and "SHAPE KEYS" not in an.strings
    assert an.feature_layout["split"] == [1]


def test_page4_not_written_without_names():
    assert features_only(with_features([], [])) == []
    raw = raw_sample()
    raw.pop("shape_keys", None)
    raw.pop("animations", None)
    assert features_only(raw) == []  # old analysis.json: nothing measured -> no page (never "なし")
    p, _ = compose(with_features([], []))
    assert not any("04_" in n for n in p)


def test_page4_many_names_one_page_multi_column_no_overlap_no_cut():
    names = [f"{p}_{i:02d}" for i, p in enumerate(["eye_close", "mouth_a", "まばたき", "brow_up", "cheek_puff",
                                                    "tongue_out"] * 20)]
    sh = features_only(with_features([{"mesh": "Body", "objects": ["Body"], "names": names}], AN))
    assert len(sh) == 1
    lay = sh[0].feature_layout
    assert lay["columns"] >= 3 and lay["font_px_at_2400"] >= 36
    for n in names:
        assert n in sh[0].strings  # one line each, never shortened
    assert boxes_overlap(sh[0].text_boxes) is None
    for bb in sh[0].text_boxes:
        assert 0 <= bb[0] and bb[2] <= 2400 and bb[3] <= 2400


def test_page4_long_japanese_names_wrap_without_losing_characters():
    long = ["とても長い日本語のシェイプキー名_口角を上げて目を細める_左右対称バージョン_" + str(i) for i in range(12)]
    sh = features_only(with_features([{"mesh": "顔", "objects": ["顔"], "names": long}], []))[0]
    joined = "".join(sh.strings)
    for n in long:
        assert n in joined.replace("\n", "")
    assert boxes_overlap(sh.text_boxes) is None
    assert max(bb[2] for bb in sh.text_boxes) <= 2400 - 40


def test_page4_continues_on_extra_pages_only_when_needed():
    huge = [f"vrc.v_{i:04d}_ShapeKey" for i in range(700)]
    pages = features_only(with_features([{"mesh": "Body", "objects": ["Body"], "names": huge}], ["Idle"]))
    assert len(pages) >= 2
    allstr = [s for p in pages for s in p.strings]
    for n in huge + ["Idle"]:
        assert n in allstr
    for p in pages:
        assert boxes_overlap(p.text_boxes) is None
        assert p.min_text_px >= sheets.FEAT_MIN
        assert p.feature_layout["pages"] == len(pages)
    p, _ = compose(with_features([{"mesh": "Body", "objects": ["Body"], "names": huge}], ["Idle"]),
                   export_topology=False, export_uv=False, export_rig=False)
    assert sorted(p) == sorted(f"{f}/{n}.png" for f in ("transparent", "white")
                               for n in sheets.page_names("04_shape_keys_animations", len(pages)))


# ----------------------------------------------------------------------------- customise switches


@pytest.fixture(scope="module")
def full_pages():
    return compose(with_features(SK, AN))


def test_basic_mode_writes_all_four_pages(full_pages):
    p, meta = full_pages
    for n in ("01_topology", "02_uv", "03_rig_structure", "04_shape_keys_animations"):
        assert f"transparent/{n}.png" in p and f"white/{n}.png" in p
    assert meta["pages"]["01_topology"]["protection"]["applied"]  # protection unchanged on 01-03
    assert meta["pages"]["04_shape_keys_animations"]["protection"]["applied"] is False


@pytest.mark.parametrize("page,prefix", [("export_topology", "01_"), ("export_uv", "02_"), ("export_rig", "03_"),
                                         ("export_features", "04_")])
def test_each_page_switch_removes_only_that_page(page, prefix):
    p, meta = compose(with_features(SK, AN), **{page: False})
    names = {n.split("/")[1] for n in p}
    assert not any(n.startswith(prefix) for n in names)
    others = {"01_": "01_topology.png", "02_": "02_uv.png", "03_": "03_rig_structure.png",
              "04_": "04_shape_keys_animations.png"}
    for k, v in others.items():
        if k != prefix:
            assert v in names
    assert all(not n.startswith(prefix) for n in meta["pages"])


def test_all_pages_off_writes_nothing():
    p, meta = compose(with_features(SK, AN), export_topology=False, export_uv=False, export_rig=False,
                      export_features=False)
    assert p == {} and meta["pages"] == {}


def _topo(raw, **o):
    an = an_from(raw)
    opts = ComposeOptions(**o)
    return sheets.page_topology(an, opts, lambda k: sheets.Sheet(k, an, opts))


def test_topology_elements():
    raw = raw_sample()
    full = _topo(raw)[0]
    no_mat = _topo(raw, show_material_count=False)[0]
    assert "Materials" in full.strings and "Materials" not in no_mat.strings and "Triangles" in no_mat.strings
    no_stats = _topo(raw, show_topology_stats=False)[0]
    assert "Triangles" not in no_stats.strings and "Materials" in no_stats.strings
    no_tree = _topo(raw, show_mesh_tree=False)[0]
    assert "メッシュ階層" not in no_tree.strings
    assert no_tree.figures[0].w * no_tree.figures[0].h >= full.figures[0].w * full.figures[0].h  # wireframe grows
    only_wire = _topo(raw, show_mesh_tree=False, show_topology_stats=False, show_material_count=False)[0]
    assert only_wire.strings == [] and only_wire.figures
    no_wire = _topo(raw, show_wireframe=False)[0]
    assert not no_wire.figures and "メッシュ階層" in no_wire.strings and "Triangles" in no_wire.strings
    assert _topo(raw, show_wireframe=False, show_mesh_tree=False, show_topology_stats=False,
                 show_material_count=False) == []


def test_uv_overlap_note_switch():
    raw = raw_sample()
    an = an_from(raw)
    if not any((g.overlap_ratio or 0) > 0 for g in an.uv_groups):
        an.uv_groups[0] = an.uv_groups[0].__class__(**{**an.uv_groups[0].__dict__, "overlap_ratio": 0.2})

    def page(**o):
        opts = ComposeOptions(**o)
        return sheets.page_uv(an, opts, lambda k: sheets.Sheet(k, an, opts))

    on, off = page(), page(show_uv_overlap_note=False)
    assert [s.strings for s in on] == [s.strings for s in off]  # v8: no note text either way
    assert not any("重なり" in t for s in on for t in s.strings)
    assert not any(s.avoid is not None and s.avoid.any() for s in off)  # hatching switched off
    assert sheets.page_uv(an, ComposeOptions(show_uv_layout=False), None) == []


def _rig(raw, **o):
    an = an_from(raw)
    opts = ComposeOptions(**o)
    return sheets.page_rig(an, opts, lambda k: sheets.Sheet(k, an, opts))


def test_rig_elements():
    raw = raw_sample()
    an = an_from(raw)
    bone = an.armatures[0].bone_list[0].name
    full = _rig(raw)[0]
    assert full.figures and bone in full.strings and "Bones" in full.strings
    no_diag = _rig(raw, show_bone_diagram=False)
    assert not no_diag[0].figures and bone in [s for p in no_diag for s in p.strings]
    assert boxes_overlap(no_diag[0].text_boxes) is None
    no_tree = _rig(raw, show_bone_tree=False)[0]
    assert no_tree.figures and bone not in no_tree.strings and "Bones" in no_tree.strings
    no_stats = _rig(raw, show_rig_stats=False)[0]
    assert "Bones" not in no_stats.strings and bone in no_stats.strings
    assert _rig(raw, show_bone_diagram=False, show_bone_tree=False, show_rig_stats=False) == []
    t, w = no_tree.finalize(3)
    assert no_tree.protection["applied"]  # the bone layout keeps its protection motif


def test_features_elements():
    raw = with_features(SK, AN)
    only_sk = features_only(raw, show_animations=False)[0]
    assert "ANIMATIONS" not in only_sk.strings and "Idle" not in only_sk.strings
    only_an = features_only(raw, show_shape_keys=False)[0]
    assert "SHAPE KEYS" not in only_an.strings and "まばたき" not in only_an.strings
    assert features_only(raw, show_shape_keys=False, show_animations=False) == []
    # shape keys switched off and the model has no animation: no page
    assert features_only(with_features(SK, []), show_shape_keys=False) == []


def test_customise_pages_match_in_both_folders():
    p, _ = compose(with_features(SK, AN), export_uv=False, show_mesh_tree=False)
    t = sorted(n.split("/")[1] for n in p if n.startswith("transparent/"))
    w = sorted(n.split("/")[1] for n in p if n.startswith("white/"))
    assert t == w and "02_uv.png" not in t and "04_shape_keys_animations.png" in t


# ----------------------------------------------------------------------------- Unity clips


CLIP = '''%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!74 &7400000
AnimationClip:
  m_ObjectHideFlags: 0
  m_Name: {name}
  serializedVersion: 7
  m_RotationCurves: []
  m_PositionCurves:
  - curve:
      serializedVersion: 2
      m_Curve: []
    path: {tpath}
  m_FloatCurves:
  - serializedVersion: 2
    curve:
      serializedVersion: 2
      m_Curve:
      - serializedVersion: 3
        time: 0
        value: 0
    attribute: "blendShape.\\u7B11\\u3044"
    path: Body
    classID: 137
    script: {{fileID: 0}}
  m_PPtrCurves: []
  m_ClipBindingConstant:
    genericBindings:
    - serializedVersion: 2
      path: 43856421
'''

RAW_MODEL = {
    "scope": {"objects": ["Body"], "armatures": ["Armature"], "excluded": []},
    "inventory": [{"name": "Body"}, {"name": "Armature"}, {"name": "Item_Bag"}],
    "rig": {"armatures": [{"bone_list": [{"name": "Hips"}, {"name": "Head"}]}]},
    "shape_keys": {"status": "ok", "objects": [{"mesh": "Body", "objects": ["Body"], "names": ["笑い", "まばたき"],
                                                "reference": "Basis"}]},
    "animations": {"status": "ok", "names": ["Idle"], "clips": []},
}


def test_parse_clip_text_and_escapes():
    c = unity_anim.parse_clip(CLIP.format(name='"F_\\u7B11\\u9854"', tpath="Armature/Hips").encode(), "a/F.anim")
    assert c.name == "F_笑顔" and c.readable
    assert ("float", "Body", "blendShape.笑い", "137") in c.bindings
    assert ("transform", "Armature/Hips", "", "4") in c.bindings
    assert len(c.bindings) == 2  # genericBindings are not curves
    assert unity_anim.parse_clip(b"\x00\x01binary AnimationClip", "x.anim").readable is False
    assert unity_anim.parse_clip(b"%YAML 1.1\n--- !u!21 &1\nMaterial:\n  m_Name: M\n", "m.mat") is None


def test_clip_listed_only_when_every_binding_exists():
    names = unity_anim.model_names(RAW_MODEL)
    ok = unity_anim.parse_clip(CLIP.format(name="Smile", tpath="Armature/Hips").encode(), "Smile.anim")
    assert unity_anim.check_clip(ok, names)[0]
    bad_bone = unity_anim.parse_clip(CLIP.format(name="Smile", tpath="Armature/Tail").encode(), "Smile.anim")
    assert not unity_anim.check_clip(bad_bone, names)[0]
    missing_key = CLIP.format(name="X", tpath="Armature/Head").replace("\\u7B11\\u3044", "\\u6012")
    assert not unity_anim.check_clip(unity_anim.parse_clip(missing_key.encode(), "X.anim"), names)[0]
    humanoid = '''%YAML 1.1
--- !u!74 &7400000
AnimationClip:
  m_Name: Wave
  m_FloatCurves:
  - curve:
      m_Curve: []
    attribute: LeftHandQ.x
    path:
    classID: 95
  m_PPtrCurves: []
'''
    c = unity_anim.parse_clip(humanoid.encode(), "Wave.anim")
    assert c.name == "Wave" and not unity_anim.check_clip(c, names)[0]  # nothing checkable: not listed


def test_clip_file_name_never_decides():
    names = unity_anim.model_names(RAW_MODEL)
    c = unity_anim.parse_clip(CLIP.format(name="Body_Smile", tpath="Armature/Tail").encode(), "Body/Body_Smile.anim")
    assert not unity_anim.check_clip(c, names)[0]


def test_associate_merges_names_and_records_rejections():
    raw = copy.deepcopy(RAW_MODEL)
    good = unity_anim.parse_clip(CLIP.format(name="Smile", tpath="Armature/Hips").encode(), "A/Smile.anim")
    bad = unity_anim.parse_clip(CLIP.format(name="Other", tpath="Rig/Spine9").encode(), "A/Other.anim")
    unity_anim.associate(raw, [good, bad])
    assert raw["animations"]["names"] == ["Idle", "Smile"]
    assert raw["animations"]["unity"]["listed"] == 1
    assert raw["animations"]["unity"]["not_listed"][0]["name"] == "Other"
    old = copy.deepcopy(RAW_MODEL)
    old.pop("animations")
    assert unity_anim.associate(old, [good])["listed"] == 0 and "animations" not in old


def test_other_rig_objects_are_not_model_names():
    raw = copy.deepcopy(RAW_MODEL)
    raw["scope"]["excluded"] = [{"name": "Item_Bag", "reason": "user_excluded"}]
    assert "Item_Bag" not in unity_anim.model_names(raw)["objects"]
    assert "Item_Bag" in unity_anim.model_names(RAW_MODEL)["objects"]  # hidden part of the same model


def test_batch_reads_clips_from_package_when_models_are_loose(tmp_path, monkeypatch):
    from test_unitypackage import make_pkg
    seen = {}

    def spy(path, rel, mid, root, out_dir, blender, opts, cancel, log, on_stage, label, clips=None):
        seen[rel] = [c.name for c in clips or []]
        return batch.ModelResult(mid, rel, "ok")

    monkeypatch.setattr(batch, "_process_model", spy)
    d = tmp_path / "set"
    (d / "FBX").mkdir(parents=True)
    (d / "FBX" / "Avatar.fbx").write_bytes(b"FBX")
    (d / "Loose.anim").write_text(CLIP.format(name="Loose", tpath="Armature/Hips"), encoding="utf-8")
    make_pkg(d / "Avatar.unitypackage", [
        ("g1", "Assets/A/FBX/Avatar.fbx", b"FBX-A"),
        ("g2", "Assets/A/Anim/F_smile.anim", CLIP.format(name="F_smile", tpath="Armature/Hips").encode()),
        ("g3", "Assets/A/Anim/Ctrl.controller", b"%YAML"),
    ])
    res = batch.run_batch([str(d)], "blender")
    assert seen == {"FBX/Avatar.fbx": ["Loose", "F_smile"]}  # package not expanded for models, clips read
    assert batch.UPKG_NOT_EXPANDED in dict(res.inputs[0].skipped)["Avatar.unitypackage"]
