"""End-to-end tests that run the real Blender worker on synthetic fixtures."""
import json
import re
import shutil
import threading
import time
from pathlib import Path

import pytest

from app.models import ComposeOptions, load_analysis
from app.services.blender_runner import CancelToken, WorkerError, run_worker
from app.services.sheets import compose_all
from conftest import needs_blender

pytestmark = needs_blender


def run(blender, path, root, **kw):
    res = run_worker(blender.path, str(path), str(root), **kw)
    return res, load_analysis(res.analysis_path)


def all_files(root):
    return [p for p in Path(root).rglob("*") if p.is_file()]


def fingerprint_sources(root, files):
    import hashlib
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def names(pages):
    return [n for n, _ in pages]


def test_rigged_humanoid(blender, fixtures_dir):
    root = fixtures_dir / "f3_humanoid_rig"
    before = fingerprint_sources(root, all_files(root))
    res, a = run(blender, root / "Mannequin.blend", root)
    after = fingerprint_sources(root, all_files(root))
    assert before == after, "source files must not change"
    assert sorted(p.name for p in root.iterdir()) == ["Mannequin.blend"], "no .blend1 / temp files written next to source"
    assert a.status == "ok"
    assert a.totals.objects == 3
    assert a.has_rig and a.bones_total == 23
    assert a.armatures[0].humanoid_like
    assert a.weighted_ratio == pytest.approx(1.0)
    assert {g.material for g in a.uv_groups} == {"Body", "Cloth", "Hair"}
    assert a.wire_file() is not None
    assert set(a.raw["views"]) == {"main", "rig"}  # no close-up / back / side / shaded views
    fc = a.raw["mesh"]["face_composition"]
    assert fc["tris"] + fc["quads"] + fc["ngons"] == a.totals.faces
    h = {n["name"]: n for n in a.raw["hierarchy"]["nodes"]}
    arm = a.armatures[0].name
    meshes = [n for n in h.values() if n["type"] == "MESH"]
    assert len(meshes) == 3 and all(n["skin_armatures"] == [arm] for n in meshes)
    assert all(n["weighted_vertices"] == n["vertices"] for n in meshes)
    assert sum(n["triangles"] for n in meshes) == a.totals.triangles  # same definition everywhere
    assert a.raw["model_groups"]["decision"] == "whole_scene"
    bl = a.armatures[0].bone_list
    assert all(b.parent is None or 0 <= b.parent < len(bl) for b in bl)
    n = names(compose_all(a, ComposeOptions()))
    assert {"transparent/01_topology.png", "white/01_topology.png", "white/02_uv.png", "white/03_rig_structure.png"} <= set(n)
    shutil.rmtree(res.out_dir.parent)


def test_prop_without_rig_has_no_skeleton(blender, fixtures_dir):
    root = fixtures_dir / "f1_prop_uv_norig"
    res, a = run(blender, root / "Lantern.blend", root)
    assert not a.has_rig and a.bones_total == 0
    assert set((a.view("rig") or {}).get("object_colors", {})) == {"Lantern"}  # per-object front view instead of bones
    assert a.textures and a.textures[0].status == "found" and a.textures[0].width == 512
    pages = compose_all(a, ComposeOptions())
    assert sorted(names(pages)) == ["transparent/01_topology.png", "transparent/02_uv.png", "transparent/03_rig_structure.png", "white/01_topology.png", "white/02_uv.png", "white/03_rig_structure.png"]  # 3rd page even without bones


def test_obj_counts_match_independent_parser(blender, fixtures_dir):
    """Cross-check worker numbers against a plain-text OBJ parse (independent of Blender)."""
    root = fixtures_dir / "f9_obj"
    obj = root / "Lantern.obj"
    verts, tris, faces = 0, 0, 0
    for line in obj.read_text().splitlines():
        if line.startswith("v "):
            verts += 1
        elif line.startswith("f "):
            n = len(line.split()) - 1
            faces += 1
            tris += n - 2
    res, a = run(blender, obj, root)
    assert a.totals.vertices == verts
    assert a.totals.faces == faces
    assert a.totals.triangles == tris
    assert a.uv_groups and a.uv_groups[0].material == "(No material)"


def test_uv_edge_cases(blender, fixtures_dir):
    root = fixtures_dir / "f4_uv_edgecases"
    res, a = run(blender, root / "UVCases.blend", root)
    codes = a.warning_codes()
    assert "UV_MISSING" in codes and a.objects_without_uv == ["NoUV"]
    mirrored = next(g for g in a.uv_groups if g.material == "MirroredUV_Mat")
    assert mirrored.overlap_ratio > 0.5 and mirrored.degenerate_faces == 1
    udim = next(g for g in a.uv_groups if g.material == "UDIM_Mat")
    assert udim.udim_tiles == [1002]
    assert set(a.uv_map_names) == {"UVMap", "Lightmap"}
    # no fake UV for the mesh without UV
    assert all("NoUV" not in g.objects for g in a.uv_groups)


def test_broken_references_and_topology(blender, fixtures_dir):
    root = fixtures_dir / "f5_broken_refs"
    res, a = run(blender, root / "Broken.blend", root)
    codes = a.warning_codes()
    assert {"TEXTURE_MISSING", "NON_MANIFOLD", "NORMAL_INCONSISTENT"} <= codes
    assert a.status == "partial"
    assert a.raw["mesh"]["checks_total"]["non_manifold_edges"] == 1
    excluded = {e["name"]: e["reason"] for e in a.raw["scope"]["excluded"]}
    assert excluded.get("ref_scale_guide") == "reference_like_name"
    compose_all(a, ComposeOptions())  # still renders


def test_multiformat_same_counts_no_double_counting(blender, fixtures_dir):
    root = fixtures_dir / "f6_multiformat"
    tris = {}
    for f in ("Doll_v1.2.blend", "Doll.fbx", "Doll.glb"):
        res, a = run(blender, root / f, root)
        tris[f] = a.totals.triangles
        assert a.totals.objects == 3
    assert len(set(tris.values())) == 1, tris


def test_japanese_path(blender, fixtures_dir):
    d = next(fixtures_dir.glob("f7_*"))
    blend = next(d.rglob("*.blend"))
    res, a = run(blender, blend, d)
    assert a.status == "ok" and a.input_file == blend.name


@pytest.mark.parametrize("name", ["corrupt.blend", "corrupt.fbx"])
def test_corrupt_files_fail_cleanly(blender, fixtures_dir, name):
    root = fixtures_dir / "f8_broken_files"
    with pytest.raises(WorkerError) as ei:
        run_worker(blender.path, str(root / name), str(root))
    assert ei.value.code == "IMPORT_FAILED"


def test_cancel(blender, fixtures_dir):
    root = fixtures_dir / "f3_humanoid_rig"
    tok = CancelToken()
    threading.Timer(1.0, tok.cancel).start()
    t0 = time.time()
    with pytest.raises(WorkerError) as ei:
        run_worker(blender.path, str(root / "Mannequin.blend"), str(root), cancel=tok)
    assert ei.value.code == "CANCELLED"
    assert time.time() - t0 < 20


def test_custom_scope(blender, fixtures_dir):
    root = fixtures_dir / "f3_humanoid_rig"
    res, a = run(blender, root / "Mannequin.blend", root, scope=["Body"])
    assert a.raw["scope"]["mode"] == "custom"
    assert a.totals.objects == 1
    assert {g.material for g in a.uv_groups} == {"Body"}


def test_analysis_json_has_no_absolute_paths(blender, fixtures_dir):
    root = fixtures_dir / "f1_prop_uv_norig"
    res, a = run(blender, root / "Lantern.blend", root)
    txt = res.analysis_path.read_text(encoding="utf-8")
    assert str(root) not in txt and str(Path.home()) not in txt


@pytest.mark.parametrize("name,spec", [("Doll_vrm1.vrm", "1.0"), ("Doll_vrm0.vrm", "0.x")])
def test_vrm_imports_with_humanoid_map(blender, fixtures_dir, name, spec):
    root = fixtures_dir / "f10_vrm"
    before = fingerprint_sources(root, all_files(root))
    res, a = run(blender, root / name, root)
    assert fingerprint_sources(root, all_files(root)) == before
    assert a.raw["vrm"]["spec"] == spec
    assert len(a.raw["vrm"]["humanoid"]) == 19
    assert a.raw["rig"]["class_source"] == "vrm_humanoid"
    assert a.armatures[0].humanoid_like
    assert a.totals.triangles == 3768  # same mesh as the .blend source
    assert "closeup" not in a.raw["views"]
    assert any(b.humanoid == "hips" for b in a.armatures[0].bone_list)  # VRM humanoid name kept beside the real name
