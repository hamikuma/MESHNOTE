"""UI smoke test: load the real QML offscreen and drive the controller like a drop would."""
import os
import shutil
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from conftest import GEN, needs_blender  # noqa: E402


def pump(app, cond, timeout=600):
    t0 = time.time()
    while not cond():
        app.processEvents()
        time.sleep(0.02)
        if time.time() - t0 > timeout:
            return False
    return True


@pytest.fixture(scope="module")
def ui():
    from app.main import build
    app, engine, ctrl = build(["meshnote"])
    win = engine.rootObjects()[0]
    yield app, engine, ctrl, win
    ctrl.shutdown()
    for w in engine.rootObjects():
        w.close()
    engine.deleteLater()
    del engine
    app.processEvents()


def test_qml_loads_basic_mode_is_drop_only(ui):
    app, engine, ctrl, win = ui
    pump(app, lambda: ctrl.blender["state"] != "checking", 60)
    assert not ctrl.detailMode and not ctrl.busy
    assert win.grabWindow().width() > 800


def test_detail_options_do_not_leak_into_basic_mode(ui):
    app, engine, ctrl, win = ui
    ctrl.setDetailMode(True)
    ctrl.setOption("protection", "frame")
    ctrl.setOption("resolution", 3000)
    assert ctrl.options["protection"] == "frame" and ctrl.options["resolution"] == 3000
    ctrl.setDetailMode(False)
    from app.controllers.app_controller import AppController, ImageStore
    fresh = AppController(ImageStore())  # next launch: basic mode = Signature Ribbon, 2400
    assert fresh.options["protection"] == "image_frame" and fresh.options["resolution"] == 2400
    ctrl.resetOptions()


def _wait_done(app, ctrl):
    codes = []
    ctrl.autoFinished.connect(codes.append)
    assert pump(app, lambda: bool(codes), 900)
    return codes[-1]


@needs_blender
def test_drop_folder_and_vroid_zero_click(ui, tmp_path):
    app, engine, ctrl, win = ui
    pump(app, lambda: ctrl.blender["state"] == "ok", 60)
    src = tmp_path / "ランタン 作品"
    shutil.copytree(GEN / "f1_prop_uv_norig", src)
    v = tmp_path / "v"
    shutil.copytree(GEN / "f11_vroid", v)
    ctrl.openPaths([src.as_uri(), str(v / "MyAvatar.vroid")])  # GUI drop passes file:// URLs
    assert ctrl.busy
    code = _wait_done(app, ctrl)
    assert code == 1  # one input produced images, the .vroid one failed with guidance
    r = ctrl.results
    assert r[0]["status"] == "ok" and r[0]["models"][0]["files"] == 6
    assert r[0]["models"][0]["thumbs"]
    assert "VRM" in r[1]["error"]
    out = tmp_path / "MESHNOTE_Output" / "ランタン 作品" / "Lantern_blend"
    assert sorted(p.relative_to(out).as_posix() for p in out.glob("*/*.png")) == ["transparent/01_topology.png", "transparent/02_uv.png", "transparent/03_rig_structure.png", "white/01_topology.png", "white/02_uv.png", "white/03_rig_structure.png"]
    win.grabWindow().save(str(tmp_path / "ui_results.png"))


@needs_blender
def test_cancel_keeps_finished_models(ui, tmp_path):
    app, engine, ctrl, win = ui
    src = tmp_path / "multi"
    shutil.copytree(GEN / "f6_multiformat", src)
    ctrl.openPaths([str(src)])
    # cancel while the 2nd model is running
    assert pump(app, lambda: ctrl.progress.get("modelIndex", 0) >= 1, 900)
    ctrl.cancel()
    _wait_done(app, ctrl)
    models = ctrl.results[0]["models"]
    assert models[0]["status"] in ("ok", "partial")
    assert any(m["status"] == "cancelled" for m in models)
    out = tmp_path / "MESHNOTE_Output" / "multi"
    assert (out / models[0]["id"] / "white" / "01_topology.png").exists()
    assert not list(out.glob(".*partial*"))
