""".unitypackage support: safe extraction + batch routing (no Blender needed)."""
import io
import tarfile
from pathlib import Path

import pytest

from app.services import batch, safe_unitypackage


def make_pkg(path: Path, assets: list, order: str = "pathname_first") -> Path:
    """assets: [(guid, pathname, bytes | None)] -> gzip tar laid out like Unity exports it."""
    with tarfile.open(path, "w:gz") as tf:
        def add(name, data):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        for guid, pn, data in assets:
            d = tarfile.TarInfo(guid)
            d.type = tarfile.DIRTYPE
            tf.addfile(d)
            items = [(f"{guid}/pathname", (pn + "\n00").encode("utf-8"))]
            if data is not None:
                items.append((f"{guid}/asset", data))
                items.append((f"{guid}/asset.meta", b"fileFormatVersion: 2\n"))
            if order != "pathname_first":
                items.reverse()
            for n, b in items:
                add(n, b)
    return path


ASSETS = [
    ("a1", "Assets/作者/Avatar/FBX/Avatar.fbx", b"FBX-A"),
    ("a2", "Assets/作者/Avatar/Texture/Body.png", b"PNG"),
    ("a3", "Assets/作者/Avatar/Avatar.prefab", b"%YAML"),
    ("a4", "Assets/作者/Avatar", None),  # folder entry
    ("a5", "Assets/作者/Props/Hat.blend", b"BLENDER"),
]


@pytest.mark.parametrize("order", ["pathname_first", "asset_first"])
def test_extract_rebuilds_models_and_images_only(tmp_path, order):
    pkg = make_pkg(tmp_path / "Avatar.unitypackage", ASSETS, order)
    ex = safe_unitypackage.extract(pkg)
    try:
        files = sorted(p.relative_to(ex.root).as_posix() for p in ex.root.rglob("*") if p.is_file())
        assert files == ["Assets/作者/Avatar/FBX/Avatar.fbx", "Assets/作者/Avatar/Texture/Body.png",
                         "Assets/作者/Props/Hat.blend"]
        assert (ex.root / "Assets/作者/Avatar/FBX/Avatar.fbx").read_bytes() == b"FBX-A"
        assert ex.kept == 3 and ex.assets == 4
        assert not (ex.temp / ".stage").exists()
    finally:
        import shutil
        shutil.rmtree(ex.temp, ignore_errors=True)
    assert pkg.exists()


@pytest.mark.parametrize("bad", ["../evil.fbx", "/abs/evil.fbx", "C:/evil.fbx", "Assets/../../evil.fbx"])
def test_unsafe_pathname_rejected(tmp_path, bad):
    pkg = make_pkg(tmp_path / "x.unitypackage", [("g1", "Assets/ok.fbx", b"1"), ("g2", bad, b"2")])
    with pytest.raises(safe_unitypackage.PackageRejected) as e:
        safe_unitypackage.extract(pkg)
    assert e.value.code == "UPKG_UNSAFE_PATH"


def test_corrupt_rejected(tmp_path):
    (tmp_path / "c.unitypackage").write_bytes(b"not a gzip at all")
    with pytest.raises(safe_unitypackage.PackageRejected) as e:
        safe_unitypackage.extract(tmp_path / "c.unitypackage")
    assert e.value.code == "UPKG_CORRUPT"


def test_links_in_tar_ignored(tmp_path):
    pkg = tmp_path / "l.unitypackage"
    with tarfile.open(pkg, "w:gz") as tf:
        for n, d in [("g/pathname", b"Assets/a.fbx"), ]:
            ti = tarfile.TarInfo(n); ti.size = len(d); tf.addfile(ti, io.BytesIO(d))
        li = tarfile.TarInfo("g/asset"); li.type = tarfile.SYMTYPE; li.linkname = "/etc/passwd"; tf.addfile(li)
    ex = safe_unitypackage.extract(pkg)
    assert not any(ex.root.rglob("*.fbx"))


class _Spy:
    def __init__(self):
        self.calls = []

    def __call__(self, path, rel, mid, root, out_dir, *a, **k):
        assert Path(path).is_file() and Path(path).is_relative_to(root)
        self.calls.append(rel)
        return batch.ModelResult(mid, rel, "ok")


def test_batch_direct_unitypackage(tmp_path, monkeypatch):
    spy = _Spy()
    monkeypatch.setattr(batch, "_process_model", spy)
    pkg = make_pkg(tmp_path / "Avatar.unitypackage", ASSETS)
    res = batch.run_batch([str(pkg)], "blender")
    inp = res.inputs[0]
    assert inp.kind == "unitypackage" and inp.status == "ok", inp.error
    assert spy.calls == ["Assets/作者/Avatar/FBX/Avatar.fbx", "Assets/作者/Props/Hat.blend"]
    assert inp.out_dir == tmp_path / "MESHNOTE_Output" / "Avatar"


def test_batch_nested_package_only_when_no_loose_models(tmp_path, monkeypatch):
    spy = _Spy()
    monkeypatch.setattr(batch, "_process_model", spy)
    only = tmp_path / "only"
    make_pkg((only / "set").mkdir(parents=True) or only / "set" / "Avatar.unitypackage", ASSETS)
    res = batch.run_batch([str(only)], "blender")
    assert res.inputs[0].status == "ok"
    assert spy.calls == ["set/Avatar.unitypackage/Assets/作者/Avatar/FBX/Avatar.fbx",
                         "set/Avatar.unitypackage/Assets/作者/Props/Hat.blend"]
    spy.calls.clear()
    both = tmp_path / "both"
    (both / "FBX").mkdir(parents=True)
    (both / "FBX" / "Avatar.fbx").write_bytes(b"FBX-A")
    make_pkg(both / "Avatar.unitypackage", ASSETS)
    res = batch.run_batch([str(both)], "blender")
    assert spy.calls == ["FBX/Avatar.fbx"]
    assert batch.UPKG_NOT_EXPANDED in dict(res.inputs[0].skipped)["Avatar.unitypackage"]


def test_batch_broken_package_reports_error(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "_process_model", _Spy())
    (tmp_path / "b.unitypackage").write_bytes(b"\x1f\x8bbroken")
    res = batch.run_batch([str(tmp_path / "b.unitypackage")], "blender")
    assert res.inputs[0].status == "failed" and res.inputs[0].error == "UPKG_CORRUPT"
    d = tmp_path / "d"
    d.mkdir()
    (d / "b.unitypackage").write_bytes(b"junk")
    res = batch.run_batch([str(d)], "blender")
    assert res.inputs[0].error == "UPKG_CORRUPT"
