"""Scoped re-export and user artwork regressions."""
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.models.options import ComposeOptions
from app.services import batch, protect
from app.services.blender_runner import CancelToken, WorkerError, run_worker
from test_unitypackage import make_pkg


@pytest.mark.parametrize("suffix", ["png", "webp", "jpg"])
def test_artwork_decoding(tmp_path, suffix):
    path = tmp_path / ("mark." + suffix)
    Image.new("RGB", (80, 40), "teal").save(path)
    art, digest = protect.load_custom(path)
    assert art.size == (80, 40) and len(digest) == 64
    path.rename(tmp_path / "mark.gif")
    with pytest.raises(ValueError):
        protect.load_custom(tmp_path / "mark.gif")


def test_invalid_artwork(tmp_path):
    path = tmp_path / "mark.png"
    for data in (None, b"not a PNG", b""):
        if data is not None:
            path.write_bytes(data)
        with pytest.raises(ValueError):
            protect.load_custom(path)
    Image.new("RGBA", (20, 20)).save(path)
    with pytest.raises(ValueError, match="透明"):
        protect.load_custom(path)


@pytest.mark.parametrize(("strength", "limit"), [("weak",20),("medium",60),("strong",180)])
def test_hue_rotation(tmp_path, strength, limit):
    path = tmp_path / "mark.png"
    source = Image.new("RGBA", (5, 1))
    source.putdata([(30,90,180,128), (180,30,90,255), (180,180,180,77), (0,0,0,33), (255,255,255,255)])
    source.save(path)
    opts = ComposeOptions(custom_path=str(path), hue_strength=strength)
    unchanged, _ = protect.custom_artwork(opts, 123)
    assert unchanged.tobytes() == source.tobytes()
    opts.hue_randomize = True
    art, meta = protect.custom_artwork(opts, 123)
    assert 0 < abs(meta["hue_offset_degrees"]) <= limit
    assert meta == protect.custom_artwork(opts, 123)[1]
    assert meta != protect.custom_artwork(opts, 124)[1]
    assert np.array_equal(np.asarray(art)[:, 2:], np.asarray(source)[:, 2:])
    expected = np.asarray(source.convert("HSV")).astype(int)
    actual = np.asarray(art.convert("HSV")).astype(int)
    assert np.max(abs(actual[:,:,1:] - expected[:,:,1:])) <= 2
    shifts = (actual[0,:2,0] - expected[0,:2,0]) % 255
    assert abs(shifts[0] - shifts[1]) <= 2
    opts.opacity = 50
    assert np.asarray(protect.custom_artwork(opts, 123)[0])[:, :, 3].ravel().tolist() == [64,128,38,16,128]


@pytest.mark.parametrize("kind", ["zip", "unitypackage"])
def test_archive_parts(tmp_path, fixtures_dir, blender, kind):
    src = fixtures_dir / "f3_humanoid_rig" / "Mannequin.blend"
    path = tmp_path / ("models." + kind)
    if kind == "zip":
        with zipfile.ZipFile(path, "w") as archive:
            archive.write(src, "source/Mannequin.blend")
    else:
        make_pkg(path, [("a1", "Assets/source/Mannequin.blend", src.read_bytes())])
    opts = ComposeOptions(export_uv=False, export_rig=False, export_features=False)
    model = batch.run_batch([path], blender.path, options=opts).inputs[0].models[0]
    original = (model.folder / "analysis.json").read_bytes()
    def export(names, individual=False):
        return batch.export_parts(path, kind, model, blender.path, opts, names, individual,
                                  "CON", CancelToken(), lambda event: None)
    names = [m["name"] for m in model.meshes][:2]
    assert len(names) == 2
    for bad in ([], [names[0], "missing"]):
        with pytest.raises(ValueError):
            export(bad)
    for requested, separate in [(names,False),(names,True),(names[:1],False)]:
        rows = export(requested, separate)
        assert len(rows) == (len(requested) if separate else 1)
        for i, row in enumerate(rows):
            assert not row["error"], row
            dst = Path(row["folder"])
            assert dst.parent == model.folder / "parts" and not dst.is_reserved()
            raw = json.loads((dst / "analysis.json").read_text("utf8"))
            expected = requested[i:i+1] if separate else requested
            assert set(raw["scope"]["objects"]) == set(expected) == set(raw["meshnote"]["meshes"])
    assert len(list((model.folder / "parts").iterdir())) == 4
    assert original == (model.folder / "analysis.json").read_bytes()
    model.digest = "changed"
    with pytest.raises(ValueError, match="再解析"):
        export(names)


@pytest.mark.parametrize("names", [[], ["Body", "absent"]])
def test_explicit_invalid_scope_fails(blender, fixtures_dir, names, tmp_path):
    root = fixtures_dir / "f3_humanoid_rig"
    with pytest.raises(WorkerError):
        run_worker(blender.path, str(root / "Mannequin.blend"), str(root), scope=names, work_dir=tmp_path)


@pytest.mark.parametrize("fmt", ["fbx", "glb", "gltf", "vrm"])
def test_scoped_model_formats(tmp_path, fixtures_dir, blender, fmt):
    from app.services.blender_runner import cleanup

    path = fixtures_dir / "f13_features" / ("Features." + fmt)
    if fmt == "gltf":
        # Use exactly the same measured geometry in the separate-buffer form of glTF.
        import struct
        blob = path.with_suffix(".glb").read_bytes()
        length = struct.unpack_from("<I", blob, 12)[0]
        doc = json.loads(blob[20:20+length])
        doc["buffers"][0]["uri"] = "Features.bin"
        (tmp_path / "Features.bin").write_bytes(blob[28+length:])
        path = tmp_path / "Features.gltf"
        path.write_text(json.dumps(doc), encoding="utf8")
    probe = run_worker(blender.path, str(path), str(path.parent), mode="probe")
    try:
        raw = json.loads(probe.analysis_path.read_text("utf8"))
        target = next(m for m in raw["inventory"] if m.get("in_scope"))
    finally:
        cleanup(probe)
    run = run_worker(blender.path, str(path), str(path.parent), scope=[target["name"]])
    try:
        raw = json.loads(run.analysis_path.read_text("utf8"))
        assert raw["scope"]["objects"] == [target["name"]]
        assert raw["mesh"]["totals"]["vertices"] == target["vertices"]
    finally:
        cleanup(run)


def test_part_failure_cancel_and_name_collisions(tmp_path, fixtures_dir, blender, monkeypatch):
    src = fixtures_dir / "f3_humanoid_rig" / "Mannequin.blend"
    opts = ComposeOptions(export_uv=False, export_features=False, export_rig=False)
    model = batch.run_batch([src], blender.path, options=opts, override_root=tmp_path).inputs[0].models[0]
    real_worker = batch.run_worker
    names = [m["name"] for m in model.meshes][:2]
    def fail_one(*args, **kwargs):
        if kwargs["scope"] == names[:1]:
            raise WorkerError("IMPORT_FAILED")
        return real_worker(*args, **kwargs)
    monkeypatch.setattr(batch, "run_worker", fail_one)
    token = CancelToken()
    rows = batch.export_parts(src, "file", model, blender.path, opts, names, True, "", token, lambda ev: None)
    assert rows[0]["error"] and Path(rows[1]["folder"]).is_dir()
    monkeypatch.setattr(batch, "run_worker", real_worker)
    def cancel_second(ev):
        if ev["model_index"] == 1:
            token.cancel()
    rows = batch.export_parts(src, "file", model, blender.path, opts, names, True, "", token, cancel_second)
    assert len(rows) == 1 and Path(rows[0]["folder"]).is_dir()
    for label in ("長" * 130 + ":a", "長" * 130 + "?a"):
        rows = batch.export_parts(src, "file", model, blender.path, opts, names, False, label, CancelToken(), lambda ev: None)
        assert not rows[0]["error"]
    assert len(list((model.folder / "parts").iterdir())) == 4


def test_part_clip_does_not_match_names_of_other_objects():
    from app.services.unity_anim import model_names
    raw = {"scope": {"mode": "custom", "objects": ["Shoe.001"], "armatures": ["Rig"]},
           "inventory": [{"name": n} for n in ["Shoe", "Shoe.001", "Rig", "OtherRig", "Empty"]]}
    assert model_names(raw)["objects"] == {"Shoe.001", "Rig"}


def test_custom_mark_moves_onto_offcentre_content():
    content = np.zeros((200, 200), np.uint8)
    content[25:35, 15:25] = 255
    inp = protect.Inputs(200, (0,0,200,200), content, content, [])
    art = Image.new("RGBA", (90, 15), (10, 70, 130, 128))
    layer, metrics = protect.render_image_frame(inp, (0,0,200,200), "custom_image", art)
    assert np.any((np.asarray(layer)[:,:,3] > 0) & (content > 0))
    x, y, right, bottom = metrics["frame_box"]
    assert (right-x)/(bottom-y) == pytest.approx(6, rel=0.05)


def test_shared_mesh_instances_and_exclusions(tmp_path, blender):
    import subprocess
    from app.services.blender_runner import cleanup
    scene = tmp_path / "parts.blend"
    script = tmp_path / "make.py"
    script.write_text(
        "import bpy, sys\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        "bpy.ops.mesh.primitive_cube_add()\n"
        "left = bpy.context.object\n"
        "left.name = '左の靴'\n"
        "for name in ('右の靴', 'Hidden', 'Reference', 'NoFaces'):\n"
        "    other = left.copy()\n"
        "    bpy.context.collection.objects.link(other)\n"
        "    other.name = name\n"
        "    other.location.x = 5\n"
        "    other.hide_render = name == 'Hidden'\n"
        "    if name == 'NoFaces': other.data = bpy.data.meshes.new('Empty')\n"
        "bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])\n", encoding="utf8")
    subprocess.run([blender.path, "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(script),
                    "--", str(scene)], check=True, capture_output=True, timeout=90)
    for names in (["左の靴"], ["右の靴"], ["左の靴", "右の靴"]):
        run = run_worker(blender.path, str(scene), str(tmp_path), scope=names)
        try:
            raw = json.loads(run.analysis_path.read_text("utf8"))
            assert raw["scope"]["objects"] == names and not raw["scope"]["armatures"]
            assert raw["mesh"]["totals"]["vertices"] == 8 * len(names)
            assert raw["bounds"]["size"][0] == (7 if len(names) == 2 else 2)
        finally:
            cleanup(run)
    for name in ["Hidden", "Reference", "NoFaces"]:
        with pytest.raises(WorkerError):
            run_worker(blender.path, str(scene), str(tmp_path), scope=[name], work_dir=tmp_path/name)
