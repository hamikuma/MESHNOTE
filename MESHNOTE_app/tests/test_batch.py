"""Batch pipeline: discovery of all models, ids, output folders, ZIP safety, and real runs."""
import os
import shutil
import stat
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.services import batch, safe_zip
from conftest import GEN, needs_blender


# ----------------------------------------------------------------------------- Blender-free


def touch(p: Path, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_find_models_returns_every_model_and_explains_skips(tmp_path):
    for rel in ["A/Model.blend", "A/Model.fbx", "B/Model.fbx", "C/x.glb", "C/x.gltf", "C/x.bin", "D/a.vrm",
                "D/a.vroid", "E/old.blend1", "E/pack.unitypackage", "MESHNOTE_Output/foo/y.fbx", "obj/z.obj"]:
        touch(tmp_path / rel)
    models, skipped = batch.find_models(tmp_path)
    rels = [r for _, r in models]
    assert rels == ["A/Model.blend", "A/Model.fbx", "B/Model.fbx", "C/x.glb", "C/x.gltf", "D/a.vrm", "obj/z.obj"]
    sk = dict(skipped)
    assert "VRM" in sk["D/a.vroid"] and "MESHNOTE_Output" in sk
    assert "E/old.blend1" in sk and "E/pack.unitypackage" in sk


def test_model_ids_never_collide():
    ids = batch.model_ids(["A/Model.blend", "A/Model.fbx", "B/Model.fbx", "x/y/Model.fbx", "Model.fbx"])
    assert len(set(v.lower() for v in ids.values())) == 5
    assert ids["A/Model.blend"] == "Model_blend"


def test_exclude_patterns(tmp_path):
    touch(tmp_path / "PC/a.fbx")
    touch(tmp_path / "Mobile/a.fbx")
    models, skipped = batch.find_models(tmp_path, "Mobile/*")
    assert [r for _, r in models] == ["PC/a.fbx"]


def test_session_dir_sibling_and_collision(tmp_path):
    src = tmp_path / "作品 (テスト)"
    src.mkdir()
    d1, loc = batch.session_dir(src)
    assert loc == "sibling" and d1 == tmp_path / "MESHNOTE_Output" / "作品 (テスト)"
    d1.mkdir(parents=True)
    d2, _ = batch.session_dir(src)
    assert d2.name == "作品 (テスト)_002"


def test_session_dir_fallback_when_not_writable(tmp_path, monkeypatch):
    src = tmp_path / "in"
    src.mkdir()
    real = batch._writable
    monkeypatch.setattr(batch, "_writable", lambda d: False if str(d).startswith(str(tmp_path / "MESHNOTE_Output")) else real(d))
    d, loc = batch.session_dir(src, fallback_root=tmp_path / "pics")
    assert loc == "fallback" and str(d).startswith(str(tmp_path / "pics"))


def test_paths_from_argv_keeps_existing_and_order(tmp_path):
    a = touch(tmp_path / "a b (1).fbx")
    b = tmp_path / "日本語 フォルダ"
    b.mkdir()
    out = batch.paths_from_argv(["--x", str(a), f'"{b}"', str(tmp_path / "missing"), str(a)])
    assert out == [str(a), str(b)]


# --- ZIP


def make_zip(path, entries, **kw):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            z.writestr(name, data)
    return path


@pytest.mark.parametrize("bad", ["../evil.txt", "/abs.txt", "C:/win.txt", "a/../../b.txt", "a/b:stream"])
def test_zip_slip_rejected(tmp_path, bad):
    z = make_zip(tmp_path / "x.zip", [("ok.fbx", b"1"), (bad, b"2")])
    with pytest.raises(safe_zip.ZipRejected) as e:
        safe_zip.extract(z)
    assert e.value.code == "ZIP_UNSAFE_PATH"
    assert not (tmp_path / "evil.txt").exists()


def test_zip_bomb_rejected(tmp_path):
    z = make_zip(tmp_path / "bomb.zip", [("big.bin", b"\0" * (30 * 1024 * 1024))])
    with pytest.raises(safe_zip.ZipRejected) as e:
        safe_zip.extract(z)
    assert e.value.code == "ZIP_BOMB"


def test_zip_corrupt_and_encrypted(tmp_path):
    (tmp_path / "c.zip").write_bytes(b"PK\x03\x04garbage")
    with pytest.raises(safe_zip.ZipRejected) as e:
        safe_zip.extract(tmp_path / "c.zip")
    assert e.value.code == "ZIP_CORRUPT"
    z = make_zip(tmp_path / "e.zip", [("a.fbx", b"1")])
    raw = bytearray(z.read_bytes())
    # set the "encrypted" flag in the local and central headers
    for sig in (b"PK\x03\x04", b"PK\x01\x02"):
        i = raw.find(sig)
        off = 6 if sig == b"PK\x03\x04" else 8
        raw[i + off] |= 0x1
    z.write_bytes(bytes(raw))
    with pytest.raises(safe_zip.ZipRejected) as e:
        safe_zip.extract(z)
    assert e.value.code == "ZIP_ENCRYPTED"


def test_zip_japanese_names_cp932_and_symlink_skipped(tmp_path, monkeypatch):
    """Japanese Windows ZIPs store CP932 bytes without the UTF-8 flag."""
    z = tmp_path / "jp.zip"
    orig = zipfile.ZipInfo._encodeFilenameFlags

    def cp932_names(self):
        try:
            return self.filename.encode("ascii"), self.flag_bits
        except UnicodeEncodeError:
            return self.filename.encode("cp932"), self.flag_bits & ~0x800

    monkeypatch.setattr(zipfile.ZipInfo, "_encodeFilenameFlags", cp932_names)
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("モデル/まめ.fbx", b"1")
        li = zipfile.ZipInfo("link")
        li.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(li, "/etc/passwd")
    monkeypatch.setattr(zipfile.ZipInfo, "_encodeFilenameFlags", orig)
    ex = safe_zip.extract(z)
    try:
        assert (ex.root / "モデル" / "まめ.fbx").exists()
        assert ("link", "symlink") in ex.skipped
    finally:
        shutil.rmtree(ex.temp)


# ----------------------------------------------------------------------------- with Blender


def alpha_ok(png: Path):
    im = Image.open(png)
    assert im.mode == "RGBA" and im.size == (2400, 2400)
    a = np.asarray(im.getchannel("A"))
    assert (a == 0).mean() > 0.2


@needs_blender
def test_zip_with_several_models_all_processed_others_continue(blender, fixtures_dir, tmp_path):
    z = tmp_path / "作品セット.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(fixtures_dir / "f1_prop_uv_norig" / "Lantern.blend", "set/Lantern.blend")
        zf.write(fixtures_dir / "f1_prop_uv_norig" / "Texture" / "Lantern_BaseColor.png", "set/Texture/Lantern_BaseColor.png")
        zf.write(fixtures_dir / "f9_obj" / "Lantern.obj", "set/obj/Lantern.obj")
        zf.write(fixtures_dir / "f8_broken_files" / "corrupt.fbx", "set/broken/corrupt.fbx")
        zf.writestr("set/avatar.vroid", b"vroid")
    before = z.read_bytes()
    res = batch.run_batch([str(z)], blender.path)
    inp = res.inputs[0]
    assert z.read_bytes() == before
    assert inp.out_dir == tmp_path / "MESHNOTE_Output" / "作品セット"
    st = {m.rel: m.status for m in inp.models}
    assert st == {"set/Lantern.blend": "ok", "set/obj/Lantern.obj": st["set/obj/Lantern.obj"], "set/broken/corrupt.fbx": "failed"}
    assert st["set/obj/Lantern.obj"] in ("ok", "partial")
    assert inp.status == "partial"
    lantern = inp.out_dir / "Lantern_blend"
    assert sorted(p.name for p in lantern.iterdir()) == ["analysis.json", "transparent", "white"]
    assert sorted(p.name for p in (lantern / "transparent").iterdir()) == ["01_topology.png", "02_uv.png", "03_rig_structure.png"]
    assert sorted(p.name for p in (lantern / "white").iterdir()) == ["01_topology.png", "02_uv.png", "03_rig_structure.png"]
    for p in (lantern / "transparent").glob("*.png"):
        alpha_ok(p)
    for p in (lantern / "white").glob("*.png"):
        assert np.asarray(Image.open(p).getchannel("A")).min() == 255
    assert (inp.out_dir / "Lantern_obj").is_dir()
    assert not (inp.out_dir / "corrupt_fbx").exists()  # no empty success folder for a broken file
    log = (inp.out_dir / "analysis.log").read_text(encoding="utf-8")
    assert "avatar.vroid" in log and str(tmp_path) not in log and str(Path.home()) not in log
    assert not list(inp.out_dir.glob(".*partial*"))


@needs_blender
def test_folder_twice_gets_002_and_never_overwrites(blender, fixtures_dir, tmp_path):
    src = tmp_path / "ランタン (1)"
    shutil.copytree(fixtures_dir / "f1_prop_uv_norig", src)
    r1 = batch.run_batch([str(src)], blender.path)
    r2 = batch.run_batch([str(src)], blender.path)
    assert r1.inputs[0].out_dir.name == "ランタン (1)"
    assert r2.inputs[0].out_dir.name == "ランタン (1)_002"
    assert (r1.inputs[0].out_dir / "Lantern_blend" / "white" / "01_topology.png").exists()


@needs_blender
def test_two_rigs_in_one_file_also_split_by_armature(blender, fixtures_dir, tmp_path):
    src = tmp_path / "two"
    shutil.copytree(fixtures_dir / "f12_two_rigs", src)
    res = batch.run_batch([str(src / "TwoAvatars.blend")], blender.path)
    m = res.inputs[0].models[0]
    assert m.status == "ok", m.notes
    assert (m.folder / "transparent" / "03_rig_structure.png").exists()
    assert (m.folder / "Rig_A" / "transparent" / "03_rig_structure.png").exists()
    assert (m.folder / "Rig_B" / "transparent" / "03_rig_structure.png").exists()


@needs_blender
def test_vroid_alone_explains_and_writes_nothing(blender, fixtures_dir, tmp_path):
    src = tmp_path / "v"
    shutil.copytree(fixtures_dir / "f11_vroid", src)
    res = batch.run_batch([str(src / "MyAvatar.vroid")], blender.path)
    assert res.inputs[0].error == "VROID"
    res = batch.run_batch([str(src)], blender.path)
    assert res.inputs[0].error == "VROID"
    assert not (tmp_path / "MESHNOTE_Output").exists()


def test_log_redacts_user_and_temp_paths(tmp_path):
    import tempfile
    home = str(Path.home())
    msg = f"Couldn't open '{tempfile.gettempdir()}{os.sep}meshnote_zip_x{os.sep}a.fbx' and '{home}{os.sep}x' and C:\\Users\\someone\\y"
    out = batch.redact(msg, tmp_path)
    assert home not in out and tempfile.gettempdir() not in out and "someone" not in out
