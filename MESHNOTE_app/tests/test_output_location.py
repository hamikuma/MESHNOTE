"""v8: images are written next to MESHNOTE.exe by default (MESHNOTE_Output\\<input name>)."""
import sys
from pathlib import Path

from app import paths
from app.paths import app_output_root as real_app_output_root  # imported before the conftest patch
from app.services import batch


def test_default_is_next_to_meshnote_exe(tmp_path, monkeypatch):
    app_dir = tmp_path / "MESHNOTE"
    app_dir.mkdir()
    monkeypatch.setattr(paths, "app_output_root", lambda: app_dir)
    src = tmp_path / "Downloads" / "作品セット"
    src.mkdir(parents=True)
    d, loc = batch.session_dir(src)
    assert loc == "app" and d == app_dir / "MESHNOTE_Output" / "作品セット"
    assert not (src.parent / "MESHNOTE_Output").exists()  # nothing next to the input
    d.mkdir()
    d2, _ = batch.session_dir(src)
    assert d2 == app_dir / "MESHNOTE_Output" / "作品セット_002"


def test_custom_folder_beats_the_app_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "app_output_root", lambda: tmp_path / "app")
    src = tmp_path / "in"
    src.mkdir()
    d, loc = batch.session_dir(src, override_root=tmp_path / "custom")
    assert loc == "custom" and d.parent == tmp_path / "custom" / "MESHNOTE_Output"


def test_unwritable_app_folder_falls_back_next_to_the_input(tmp_path, monkeypatch):
    app_dir = tmp_path / "Program Files" / "MESHNOTE"
    monkeypatch.setattr(paths, "app_output_root", lambda: app_dir)
    real = batch._writable
    monkeypatch.setattr(batch, "_writable", lambda d: False if str(d).startswith(str(app_dir)) else real(d))
    src = tmp_path / "in"
    src.mkdir()
    d, loc = batch.session_dir(src)
    assert loc == "sibling" and d == tmp_path / "MESHNOTE_Output" / "in"


def test_app_output_root_is_the_exe_folder_when_frozen(tmp_path, monkeypatch):
    monkeypatch.delenv("MESHNOTE_OUTPUT_ROOT", raising=False)
    exe = tmp_path / "dist" / "MESHNOTE" / "MESHNOTE.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert real_app_output_root() == exe.parent.resolve()
    monkeypatch.setattr(sys, "frozen", False)
    assert real_app_output_root() == paths.resource_root()  # from source: the MESHNOTE_app folder
    monkeypatch.setenv("MESHNOTE_OUTPUT_ROOT", str(tmp_path / "portable"))
    assert real_app_output_root() == tmp_path / "portable"


def test_run_batch_writes_next_to_the_exe(tmp_path, monkeypatch):
    """A whole (stubbed) batch run lands in <exe folder>/MESHNOTE_Output, not beside the dropped folder."""
    app_dir = tmp_path / "exe_dir"
    monkeypatch.setattr(paths, "app_output_root", lambda: app_dir)
    src = tmp_path / "drop" / "Avatar"
    src.mkdir(parents=True)
    (src / "a.fbx").write_bytes(b"x")

    def fake(path, rel, mid, root, out_dir, *a, **k):
        (out_dir / mid).mkdir(parents=True, exist_ok=True)
        return batch.ModelResult(model_id=mid, rel=rel, status="ok", folder=out_dir / mid)

    monkeypatch.setattr(batch, "_process_model", fake)
    res = batch.run_batch([str(src)], "blender")
    inp = res.inputs[0]
    assert inp.location == "app" and inp.out_dir == app_dir / "MESHNOTE_Output" / "Avatar"
    assert not (tmp_path / "drop" / "MESHNOTE_Output").exists()
