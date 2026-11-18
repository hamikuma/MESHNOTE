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
    ctrl.setOption("protection", "cross_lattice")
    ctrl.setOption("resolution", 3000)
    assert ctrl.options["protection"] == "cross_lattice" and ctrl.options["resolution"] == 3000
    ctrl.setDetailMode(False)
    from app.controllers.app_controller import AppController, ImageStore
    fresh = AppController(ImageStore())  # next launch: basic mode = frame (standard), 2400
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
    assert r[0]["status"] == "ok" and r[0]["models"][0]["files"] == 6  # Lantern: no shape keys / animations -> no 04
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


# ----------------------------------------------------------------------------- v7: カスタマイズ


def _find(win, name):
    """Object by objectName, including Repeater delegates (walks the visual item tree)."""
    from PySide6.QtCore import QObject
    hit = win.findChild(QObject, name)
    if hit is not None:
        return hit
    stack = [win.contentItem()]
    while stack:
        it = stack.pop()
        if it.objectName() == name:
            return it
        stack += it.childItems()
    return None


def test_customize_switch_label_and_checkboxes_are_wired(ui):
    app, engine, ctrl, win = ui
    sw = _find(win, "customizeSwitch")
    assert sw is not None and sw.property("text") == "カスタマイズ"
    ctrl.setDetailMode(True)
    app.processEvents()
    for key in ("export_topology", "show_material_count", "export_features", "show_shape_keys", "show_animations",
                "show_uv_overlap_note", "show_bone_tree"):
        cb = _find(win, "chk_" + key)
        assert cb is not None, key
        assert cb.property("checked") is True
    # a click on the page checkbox goes to Python and disables its children in QML
    page = _find(win, "chk_export_uv")
    page.toggle()
    page.toggled.emit()
    app.processEvents()
    assert ctrl.options["export_uv"] is False
    assert _find(win, "chk_show_uv_layout").property("enabled") is False
    # Python -> QML
    ctrl.setOption("show_material_count", False)
    app.processEvents()
    assert _find(win, "chk_show_material_count").property("checked") is False
    ctrl.selectAllOutputs()
    app.processEvents()
    assert ctrl.options["export_uv"] and ctrl.options["show_material_count"]
    # UV texture colour: off by default (also after "すべて選択"), wired both ways
    tex = _find(win, "chk_show_uv_texture")
    assert tex is not None and tex.property("checked") is False and ctrl.options["show_uv_texture"] is False
    tex.toggle()
    tex.toggled.emit()
    app.processEvents()
    assert ctrl.options["show_uv_texture"] is True
    ctrl.setOption("show_animations", False)
    ctrl.setOption("protection", "topology_net")
    ctrl.resetOutputs()  # checkboxes back to default, other settings kept
    app.processEvents()
    assert ctrl.options["show_animations"] is True and ctrl.options["protection"] == "topology_net"
    assert ctrl.options["show_uv_texture"] is False and tex.property("checked") is False
    ctrl.resetOptions()
    ctrl.setDetailMode(False)


def test_design_picker_shows_a_thumbnail_per_design(ui):
    """Customise: every protection design is a card with its own thumbnail; clicking one selects it."""
    from pathlib import Path
    from PySide6.QtCore import QUrl
    app, engine, ctrl, win = ui
    designs = ctrl.protectionDesigns
    assert [d["value"] for d in designs] == ["image_frame", "prism_line", "cross_lattice", "topology_net", "none", "custom_image"]
    assert [d["label"] for d in designs] == ["フレーム（標準）", "プリズムライン", "クロスラティス", "トポロジーネット", "なし", "カスタム画像"]
    for d in designs[:4]:
        assert Path(QUrl(d["thumb"]).toLocalFile()).is_file()
    assert designs[-1]["thumb"] == ""  # "なし": placeholder text instead of a thumbnail
    ctrl.setDetailMode(True)
    app.processEvents()
    assert _find(win, "designPicker") is not None
    for d in designs:
        card = _find(win, "design_" + d["value"])
        assert card is not None and card.property("visible")
    assert _find(win, "design_image_frame").property("sel") is True
    ctrl.setOption("protection", "prism_line")
    app.processEvents()
    assert _find(win, "design_prism_line").property("sel") is True
    assert _find(win, "design_image_frame").property("sel") is False
    ctrl.setOption("protection", "none")
    app.processEvents()
    assert ctrl.options["protection"] == "none" and _find(win, "design_none").property("sel") is True
    ctrl.setOption("protection", "ribbon")  # retired design: back to the standard frame
    assert ctrl.options["protection"] == "image_frame"
    ctrl.resetOptions()
    ctrl.setDetailMode(False)


def test_all_pages_off_is_explained_and_nothing_starts(ui):
    app, engine, ctrl, win = ui
    ctrl.setDetailMode(True)
    for k in ("export_topology", "export_uv", "export_rig", "export_features"):
        ctrl.setOption(k, False)
    app.processEvents()
    assert ctrl.options["no_pages"] is True
    assert _find(win, "noPagesWarning").property("visible") is True
    msgs = []
    ctrl.toast.connect(msgs.append)
    ctrl.openPaths([str(GEN)])
    assert not ctrl.busy and msgs and "カスタマイズ" in msgs[-1]
    ctrl.setDetailMode(False)  # basic mode ignores the customise values
    assert ctrl._effective_options().any_page_enabled()
    ctrl.resetOptions()


@needs_blender
def test_customise_drop_rerun_and_basic_mode(ui, tmp_path):
    """Customise settings reach the images: on a drop, on 'rerun last input'; off -> defaults again."""
    app, engine, ctrl, win = ui
    pump(app, lambda: ctrl.blender["state"] == "ok", 60)
    src = tmp_path / "feat"
    shutil.copytree(GEN / "f13_features", src)
    for f in src.glob("Features.*"):
        if f.suffix != ".blend":
            f.unlink()
    ctrl.setDetailMode(True)
    ctrl.setOption("export_uv", False)
    ctrl.setOption("show_animations", False)
    ctrl.openPaths([str(src)])
    _wait_done(app, ctrl)
    out = tmp_path / "MESHNOTE_Output" / "feat" / "Features_blend"
    names = sorted(p.name for p in (out / "white").glob("*.png"))
    assert names == ["01_topology.png", "03_rig_structure.png", "04_shape_keys_animations.png"]
    assert sorted(p.name for p in (out / "transparent").glob("*.png")) == names
    m = ctrl.results[0]["models"][0]
    assert m["files"] == 6 and [t["name"] for t in m["thumbs"]] == [n[:-4] for n in names]
    meta = __import__("json").loads((out / "analysis.json").read_text(encoding="utf-8"))["meshnote"]
    assert meta["options"]["export_uv"] is False
    assert "ANIMATIONS" not in str(meta["pages"]["04_shape_keys_animations"]["features"]["sections"])
    # rerun with another setting
    ctrl.setOption("export_uv", True)
    ctrl.setOption("export_features", False)
    _find(win, "customExport").clicked.emit()
    _wait_done(app, ctrl)
    out2 = tmp_path / "MESHNOTE_Output" / "feat_002" / "Features_blend"
    assert sorted(p.name for p in (out2 / "white").glob("*.png")) == ["01_topology.png", "02_uv.png",
                                                                      "03_rig_structure.png"]
    # customise off: basic mode = every page (04 because the model has shape keys / animations)
    ctrl.setDetailMode(False)
    ctrl.rerunLast()
    _wait_done(app, ctrl)
    out3 = tmp_path / "MESHNOTE_Output" / "feat_003" / "Features_blend"
    assert sorted(p.name for p in (out3 / "white").glob("*.png")) == ["01_topology.png", "02_uv.png",
                                                                      "03_rig_structure.png",
                                                                      "04_shape_keys_animations.png"]
    assert ctrl.results[0]["models"][0]["files"] == 8
    ctrl.resetOptions()


def _drop_file(win, target, path, start=None):
    from PySide6.QtCore import QCoreApplication, QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent

    position = target.mapToScene(QPointF(target.width() / 2, target.height() / 2))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    args = (Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    first = start.mapToScene(QPointF(start.width() / 2, start.height() / 2)) if start else position
    enter = QDragEnterEvent(first.toPoint(), *args)
    QCoreApplication.sendEvent(win, enter)
    assert enter.isAccepted()
    move = QDragMoveEvent(position.toPoint(), *args)
    QCoreApplication.sendEvent(win, move)
    drop = QDropEvent(position, *args)
    QCoreApplication.sendEvent(win, drop)
    assert drop.isAccepted()


@needs_blender
@pytest.mark.parametrize("inventory_only", [False, True])
def test_parts_from_result_panel(ui, tmp_path, fixtures_dir, inventory_only):
    import json
    from pathlib import Path
    app, engine, ctrl, win = ui
    ctrl.setDetailMode(True)
    ctrl.resetOptions()
    ctrl.setOption("output_dir", str(tmp_path))
    if inventory_only:
        ctrl.setOption("opacity", 42)
    src = fixtures_dir / "f3_humanoid_rig" / "Mannequin.blend"
    if inventory_only:
        import zipfile
        archive = tmp_path / "作品.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.write(src, "作品/Mannequin.blend")
        src = archive
        for page in ("export_topology", "export_uv", "export_rig", "export_features"):
            ctrl.setOption(page, False)
    if inventory_only:
        _drop_file(win, _find(win, "partsAnalysisDrop"), src)
    else:
        ctrl.openPaths([str(src)])
    _wait_done(app, ctrl)
    app.processEvents()
    assert _find(win, "partModels").property("currentIndex") == 0
    if inventory_only:
        assert ctrl.results[0]["models"][0]["files"] == 0
        assert not list(tmp_path.rglob("*.png"))
        assert not (tmp_path / "MESHNOTE_Output").exists() or not any((tmp_path / "MESHNOTE_Output").iterdir())  # no empty folders
        ctrl.setOption("export_topology", True)
        app.processEvents()
    export = _find(win, "customExport")
    assert export.property("text") == "この設定でカスタマイズ出力"
    if not inventory_only:
        assert export.property("enabled")
        _find(win, "exportScope").picked.emit(True)
        app.processEvents()
    ctrl.setOption("protection_size", 55)
    assert not export.property("enabled")
    _find(win, "selectAllParts").clicked.emit()
    app.processEvents()
    assert export.property("enabled")
    _find(win, "clearPartSelection").clicked.emit()
    app.processEvents()
    mesh = _find(win, "partMesh_Body")
    mesh.toggle()
    mesh.toggled.emit()
    app.processEvents()
    assert export.property("enabled")
    original = ctrl.results[0]["outDir"]
    export.clicked.emit()
    assert ctrl.busy
    assert pump(app, lambda: not ctrl.busy)
    assert ctrl.results[0]["outDir"] == original
    part = ctrl.partResults[0]
    assert not part["error"]
    raw = json.loads((Path(part["folder"]) / "analysis.json").read_text("utf8"))
    assert raw["scope"]["objects"] == ["Body"]
    assert raw["meshnote"]["pages"]["01_topology"]["protection"]["requested_size"] == 0.55
    if inventory_only:
        assert raw["meshnote"]["pages"]["01_topology"]["protection"]["opacity"] == 0.42
        assert not list(Path(original).glob("*/white/*.png"))
        # only the exported part's folders exist (nothing for models / parts not exported)
        dirs = sorted(p.relative_to(original).as_posix() for p in Path(original).rglob("*") if p.is_dir())
        assert all(d == Path(part["folder"]).relative_to(original).as_posix() or Path(part["folder"]).relative_to(original).as_posix().startswith(d + "/")
                   or d.startswith(Path(part["folder"]).relative_to(original).as_posix() + "/") for d in dirs), dirs
    ctrl.resetOptions()
    ctrl.setDetailMode(False)


def test_delayed_drop_keeps_analysis_only_setting(ui, monkeypatch):
    _, _, ctrl, _ = ui
    calls = []
    monkeypatch.setattr(ctrl, "_start", lambda paths, opts, dest: calls.append((paths, opts.analyze_only)))
    monkeypatch.setattr(ctrl, "_blender", {"state": "checking"})
    ctrl.setDetailMode(True)
    ctrl.analyzeParts(["first.blend"])
    ctrl.setDetailMode(False)
    ctrl.openPaths(["second.blend"])
    assert not calls
    ctrl._blender["state"] = "ok"
    ctrl._start_next()
    ctrl._start_next()
    assert calls == [(["first.blend"], True), (["second.blend"], False)]
    ctrl.resetOptions()


def test_drag_across_customization_panel_uses_final_target(ui, tmp_path, monkeypatch):
    app, _, ctrl, win = ui
    ctrl.setDetailMode(True)
    app.processEvents()
    dedicated = _find(win, "partsAnalysisDrop")
    assert dedicated.isVisible()
    # A point at the centre of the window lies inside the normal output area.
    normal = win.contentItem()
    calls = []
    monkeypatch.setattr(ctrl, "_start", lambda paths, opts, dest: calls.append(opts.analyze_only))
    monkeypatch.setattr(ctrl, "_blender", {"state": "ok"})
    _drop_file(win, dedicated, tmp_path / "作品.fbx", start=normal)
    _drop_file(win, normal, tmp_path / "作品.fbx", start=dedicated)
    assert calls == [True, False]
    ctrl.setDetailMode(False)
