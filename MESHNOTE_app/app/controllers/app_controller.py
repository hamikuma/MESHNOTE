"""Application state exposed to QML (v3: drop-only batch).

Basic mode: drop folders / ZIPs / .unitypackage / model files (GUI, onto MESHNOTE.exe, "Open with") ->
every model is analysed and its transparent PNGs are saved automatically.  No model
choice, no start button, no save dialog.

Customise ("カスタマイズ"; explicit switch, never persisted - internally still ``detailMode``): which pages
and which elements of each page are written (checkboxes), protection design (frame / prism line /
cross lattice / topology net, picked from thumbnails), resolution, camera, exclusions, output folder, re-run last input.
"""
from __future__ import annotations

import threading
from app.services.protect import load_custom
from app.services.batch import export_parts
import time
from pathlib import Path
from typing import Optional

from PIL import Image
from PySide6.QtCore import Property, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication, QImage

from app import __version__
from app.i18n import catalog
from app.models.options import OUTPUT_FLAGS, PROTECTION_LABELS, PROTECTIONS, ComposeOptions
from app.paths import assets_dir
from app.services import blender_locator
from app.services.batch import MODEL_EXT, run_batch
from app.services.blender_runner import CancelToken
from app.services.store import Settings
from app.services.theme import all_tokens

STAGE_LABEL = {"load": "読み込み", "analyze": "解析", "render": "描画", "compose": "画像作成", "save": "保存", "done": "保存"}
STATUS_LABEL = {"ok": "成功", "partial": "一部成功", "failed": "失敗", "cancelled": "中止"}
ERRORS = {
    "VROID": "VRoid Studio のプロジェクト（.vroid）は直接解析できません。VRoid Studio の「エクスポート → VRM」で書き出した .vrm をドロップしてください。",
    "UNSUPPORTED_FORMAT": "対応していない形式です（対応：.blend .fbx .glb .gltf .vrm .obj、.unitypackage、フォルダ、ZIP）。",
    "NO_MODELS": "対応するモデルファイルが見つかりませんでした（.blend .fbx .glb .gltf .vrm .obj）。",
    "NOT_FOUND": "ファイルまたはフォルダが見つかりません。",
    "ZIP_ENCRYPTED": "パスワード付き ZIP は展開できません。展開してからフォルダをドロップしてください。",
    "ZIP_CORRUPT": "ZIP が壊れているか、読み込めませんでした。",
    "ZIP_UNSAFE_PATH": "ZIP に危険なパス（.. や絶対パス）が含まれていたため、展開を中止しました。",
    "ZIP_TOO_LARGE": "ZIP の展開後のサイズが上限を超えるため、展開を中止しました。",
    "ZIP_TOO_MANY_FILES": "ZIP のファイル数が上限を超えるため、展開を中止しました。",
    "ZIP_TOO_DEEP": "ZIP の階層が深すぎるため、展開を中止しました。",
    "ZIP_BOMB": "圧縮率が極端なファイル（ZIP爆弾の疑い）があるため、展開を中止しました。",
    "UPKG_CORRUPT": "unitypackage が壊れているか、読み込めませんでした。",
    "UPKG_UNSAFE_PATH": "unitypackage に危険なパス（.. や絶対パス）が含まれていたため、展開を中止しました。",
    "UPKG_TOO_DEEP": "unitypackage の階層が深すぎるため、展開を中止しました。",
    "UPKG_TOO_LARGE": "unitypackage の展開後のサイズが上限を超えるため、展開を中止しました。",
    "UPKG_TOO_MANY_FILES": "unitypackage のファイル数が上限を超えるため、展開を中止しました。",
    "UPKG_BOMB": "圧縮率が極端な unitypackage のため、展開を中止しました。",
    "IMPORT_FAILED": "モデルを読み込めませんでした（壊れているか、Blender が対応していない内容です）。",
    "CRASHED": "解析エンジンが途中で終了しました。",
    "TIMEOUT": "解析が時間内に終わりませんでした。",
    "NO_MESH_IN_SCOPE": "表示されているメッシュがありませんでした。",
    "WORKER_EXCEPTION": "解析中にエラーが発生しました。",
    "COMPOSE_FAILED": "画像の作成中にエラーが発生しました。",
    "BLENDER_MISSING": "解析エンジン（Blender）を起動できませんでした。",
    "CANCELLED": "中止しました。",
}


def checker_thumb(path: Path, size: int = 300) -> QImage:
    """Preview on a checkerboard (preview only; the exported PNG stays transparent)."""
    with Image.open(path) as im:
        im = im.convert("RGBA")
        im.thumbnail((size, size), Image.LANCZOS)
    import numpy as np
    yy, xx = np.mgrid[0:im.height, 0:im.width]
    chk = (((xx // 10) + (yy // 10)) % 2).astype(bool)
    arr = np.full((im.height, im.width, 4), 255, np.uint8)
    arr[chk, :3] = (232, 234, 237)
    bg = Image.fromarray(arr, "RGBA")
    bg.alpha_composite(im)
    rgb = bg.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    return QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format_RGB888).copy()


class ImageStore:
    """Thread-safe QImage store for the 'image://mn/<key>' provider."""

    def __init__(self):
        self._d = {}
        self._lock = threading.Lock()

    def put(self, key: str, img: QImage):
        with self._lock:
            self._d[key] = img

    def get(self, key: str) -> Optional[QImage]:
        with self._lock:
            return self._d.get(key)

    def clear(self, prefix: str = ""):
        with self._lock:
            for k in [k for k in self._d if k.startswith(prefix)]:
                del self._d[k]


class AppController(QObject):
    changed = Signal()
    optionsChanged = Signal()
    toast = Signal(str)
    autoFinished = Signal(int)  # 0 = all saved, 1 = some failed, 2 = nothing saved (scripted checks)

    _sigBlender = Signal(object)
    _sigSetup = Signal(object)
    _sigProgress = Signal(object)
    _partsDone = Signal(object)
    partsChanged = Signal()
    partResultsChanged = Signal()
    _sigDone = Signal(object)

    def __init__(self, images: ImageStore, parent=None):
        super().__init__(parent)
        self.images = images
        self.settings = Settings()
        self._blender = {"state": "checking", "version": "", "path": ""}
        self._blender_info = None
        self._busy = False
        self._cancel: Optional[CancelToken] = None
        self._progress = {}
        self._results = []
        self._part_models = []
        self._part_results = []
        self._partsDone.connect(self._finish_parts)
        self._counts = {}
        self._queue = []
        self._last_paths = []
        self._inventory_input = False
        self._detail = False
        self._opts = ComposeOptions()  # detail-mode values; basic mode always uses ComposeOptions()
        self._out_override = ""
        self._run_id = 0
        self._sigBlender.connect(self._on_blender)
        self._sigSetup.connect(self._on_setup)
        self._sigProgress.connect(self._on_progress)
        self._sigDone.connect(self._on_done)
        QTimer.singleShot(50, self.checkBlender)

    # ------------------------------------------------------------------ static
    @Property("QVariantMap", constant=True)
    def text(self):
        return catalog()

    @Property("QVariantMap", constant=True)
    def tokens(self):
        return all_tokens()["themes"]

    @Property(str, constant=True)
    def version(self):
        return __version__

    @Property("QVariantList", constant=True)
    def protectionDesigns(self):
        """Customise: the protection designs with their thumbnail (app/assets/protection/thumbs)."""
        thumbs = assets_dir() / "protection" / "thumbs"
        return [{"value": d, "label": PROTECTION_LABELS[d],
                 "thumb": QUrl.fromLocalFile(str(thumbs / f"{d}.png")).toString() if (thumbs / f"{d}.png").exists() else ""}
                for d in PROTECTIONS]

    # ------------------------------------------------------------------ state
    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property("QVariantMap", notify=changed)
    def progress(self):
        return self._progress

    @Property("QVariantList", notify=changed)
    def results(self):
        return self._results

    @Property("QVariantMap", notify=changed)
    def counts(self):
        return self._counts

    @Property("QVariantMap", notify=changed)
    def blender(self):
        return self._blender

    @Property(str, notify=changed)
    def previewBg(self):
        return getattr(self, "_preview_bg", "white")

    @Slot(str)
    def setPreviewBg(self, v: str):
        """Display only: both versions are always saved."""
        self._preview_bg = "transparent" if v == "transparent" else "white"
        self.changed.emit()

    @Property(bool, notify=changed)
    def detailMode(self):
        return self._detail

    @Slot(bool)
    def setDetailMode(self, on: bool):
        self._detail = bool(on)
        self.changed.emit()
        self.optionsChanged.emit()

    @Property("QVariantMap", notify=optionsChanged)
    def options(self):
        d = self._opts.to_dict()
        d["custom_url"] = QUrl.fromLocalFile(self._opts.custom_path).toString() if self._opts.custom_path else ""
        d["custom_name"] = Path(self._opts.custom_path).name
        d["output_dir"] = self._out_override
        d["no_pages"] = not self._opts.any_page_enabled()  # customise: every page switched off
        return d

    @Slot(str, "QVariant")
    def setOption(self, key: str, value):
        if key == "output_dir":
            v = str(value or "")
            self._out_override = QUrl(v).toLocalFile() if v.startswith("file:") else v
        elif hasattr(self._opts, key):
            cur = getattr(self._opts, key)
            if isinstance(cur, bool):
                value = bool(value)
            elif isinstance(cur, int):
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    value = cur
            setattr(self._opts, key, value)
            self._opts = self._opts.normalized()
        self.optionsChanged.emit()

    @Slot()
    def resetOptions(self):
        self._opts = ComposeOptions()
        self._out_override = ""
        self.optionsChanged.emit()

    @Slot()
    def selectAllOutputs(self):
        """Customise: every page and every element on."""
        self._opts = self._opts.with_outputs(True)
        self.optionsChanged.emit()

    @Slot()
    def resetOutputs(self):
        """Customise: page / element checkboxes back to the defaults (other settings kept)."""
        d = ComposeOptions()
        for k in OUTPUT_FLAGS + ("show_uv_texture",):
            setattr(self._opts, k, getattr(d, k))
        self.optionsChanged.emit()

    def _effective_options(self) -> ComposeOptions:
        """Customise on: its values; off: the basic-mode defaults (every page, every element)."""
        return ComposeOptions(**self._opts.to_dict()) if self._detail else ComposeOptions()

    # ------------------------------------------------------------------ engine
    @Slot()
    def checkBlender(self):
        self._blender = {"state": "checking", "version": "", "path": ""}
        self.changed.emit()
        pref = self.settings.get("blender_path") or None

        def work():
            self._sigBlender.emit(blender_locator.locate(pref))

        threading.Thread(target=work, daemon=True).start()

    def _on_blender(self, info):
        self._blender_info = info
        if info is None:
            self._blender = {"state": "missing", "version": "", "path": ""}
        elif not info.ok:
            self._blender = {"state": "old", "version": info.version_string, "path": info.path}
        else:
            self._blender = {"state": "ok", "version": info.version_string, "path": info.path}
        self.changed.emit()
        self._start_next()

    @Slot(str)
    def setBlenderPath(self, url: str):
        p = QUrl(url).toLocalFile() if url.startswith("file:") else url
        self.settings.set("blender_path", p)
        self.checkBlender()

    @Property("QVariantMap", notify=changed)
    def setup(self):
        from app.services.engine_setup import PINNED
        d = dict(getattr(self, "_setup", {"state": "idle", "message": "", "progress": 0.0}))
        d["version"] = PINNED.version
        return d

    @Slot()
    def startEngineSetup(self):
        from app.services import engine_setup
        if getattr(self, "_setup", {}).get("state") == "running":
            return
        self._setup = {"state": "running", "message": "準備を開始しています", "progress": 0.0}
        self._setup_cancel = False
        self.changed.emit()

        def prog(msg, f):
            self._sigSetup.emit({"state": "running", "message": msg, "progress": float(f)})

        def work():
            try:
                exe = engine_setup.install(on_progress=prog, cancel=lambda: self._setup_cancel)
                self._sigSetup.emit({"state": "done", "message": "", "progress": 1.0, "exe": str(exe)})
            except engine_setup.Cancelled:
                self._sigSetup.emit({"state": "idle", "message": "", "progress": 0.0})
            except Exception as e:
                self._sigSetup.emit({"state": "error", "message": f"準備できませんでした：{e}", "progress": 0.0})

        threading.Thread(target=work, daemon=True).start()

    @Slot()
    def cancelEngineSetup(self):
        self._setup_cancel = True

    def _on_setup(self, d):
        self._setup = d
        self.changed.emit()
        if d.get("state") == "done":
            self.checkBlender()

    # ------------------------------------------------------------------ input (single entry)
    @Slot(str)
    def openPath(self, url: str):
        self.openPaths([url])

    @Slot("QVariantList")
    def openPaths(self, items):
        self._enqueue_paths(items, analyze_only=False)

    @Slot("QVariantList")
    def analyzeParts(self, items):
        if self._detail:
            self._enqueue_paths(items, analyze_only=True)

    def _enqueue_paths(self, items, analyze_only):
        paths = []
        for u in items or []:
            s = str(u)
            p = QUrl(s).toLocalFile() if s.startswith("file:") else s
            if p:
                paths.append(p)
        if not paths:
            return
        opts = self._effective_options()
        opts.analyze_only = analyze_only
        if not analyze_only and not opts.any_page_enabled():
            self.toast.emit("出力するページがありません。カスタマイズで出力するページを選んでください")
            return
        override = self._output_override()
        # A drop keeps its settings even if the user switches modes while Blender is busy.
        if self._queue and self._queue[-1][1:] == (opts, override):
            self._queue[-1][0].extend(paths)
        else:
            self._queue.append((paths, opts, override))
        if self._busy:
            self.toast.emit(f"{len(paths)} 件を順番待ちに追加しました")
        elif self._blender.get("state") not in ("ok", "checking"):
            self.toast.emit("解析エンジンの準備が終わると、自動で処理を始めます")
        self._start_next()

    def _start_next(self):
        if self._queue and not self._busy and self._blender.get("state") == "ok":
            self._start(*self._queue.pop(0))

    def _output_override(self):
        return Path(self._out_override) if self._detail and self._out_override else None

    @Slot()
    def trySample(self):
        p = assets_dir() / "sample" / "MESHNOTE_Sample_Mannequin.blend"
        if p.exists():
            self.openPaths([str(p)])

    @Slot()
    def rerunLast(self):
        if self._last_paths and not self._busy:
            opts = self._effective_options()
            if not opts.any_page_enabled():
                self.toast.emit("出力するページがありません。カスタマイズで出力するページを選んでください")
                return
            opts.analyze_only = False
            self._start(list(self._last_paths), opts, self._output_override())

    def _start(self, paths, opts, override):
        self._part_models.clear()
        self._part_results.clear()
        self._inventory_input = opts.analyze_only
        self._last_paths = list(paths)
        self.partsChanged.emit()
        self.partResultsChanged.emit()
        self._busy = True
        self._cancel = CancelToken()
        self._run_id += 1
        self._progress = {"inputIndex": 0, "inputsTotal": len(paths), "inputName": Path(paths[0]).name, "modelIndex": 0,
                          "modelsTotal": 0, "modelName": "", "stage": "", "stageLabel": "探しています", "done": 0}
        self._progress["inventoryOnly"] = opts.analyze_only
        self.changed.emit()
        blender = self._blender["path"]
        cancel = self._cancel

        def work():
            try:
                res = run_batch(paths, blender, options=opts, cancel=cancel, on_progress=self._sigProgress.emit,
                                override_root=override)
                self._sigDone.emit({"ok": True, "res": res})
            except Exception as e:  # never leave the UI stuck
                self._sigDone.emit({"ok": False, "error": f"{type(e).__name__}: {e}"})

        threading.Thread(target=work, daemon=True).start()

    def _on_progress(self, ev):
        p = dict(self._progress)
        ph = ev.get("phase")
        p["inputIndex"] = ev.get("input_index", p.get("inputIndex", 0))
        p["inputsTotal"] = ev.get("inputs_total", p.get("inputsTotal", 1))
        if ev.get("input_name"):
            p["inputName"] = ev["input_name"]
        if ph == "scan":
            p.update(modelIndex=0, modelsTotal=0, modelName="", stage="scan", stageLabel="探しています")
        elif ph == "model":
            p.update(modelIndex=ev.get("model_index", 0), modelsTotal=ev.get("models_total", 0),
                     modelName=ev.get("model_name", ""), stage=ev.get("stage", ""),
                     stageLabel=STAGE_LABEL.get(ev.get("stage", ""), "処理中"))
        elif ph == "model_done":
            p["done"] = p.get("done", 0) + 1
        self._progress = p
        self.changed.emit()

    @Slot()
    def cancel(self):
        if self._cancel:
            self._cancel.cancel()
        self._queue = []

    def _on_done(self, payload):
        self._busy = False
        self._cancel = None
        self.images.clear("r")
        if not payload.get("ok"):
            self._results = [{"name": "処理", "status": "failed", "statusLabel": "失敗", "error": payload.get("error", ""),
                              "outDir": "", "location": "", "models": [], "skipped": 0, "skippedList": []}]
            self._counts = {"ok": 0, "partial": 0, "failed": 1, "cancelled": 0}
            self.changed.emit()
            if self._queue:
                self._start_next()
            else:
                self.autoFinished.emit(2)
            return
        res = payload["res"]
        out = []
        for ii, inp in enumerate(res.inputs):
            models = []
            for mi, m in enumerate(inp.models):
                thumbs, saved = [], 0
                if m.folder and m.folder.is_dir():
                    # from the images really on disk: every page (04, continuation pages), no fixed list
                    saved = sum(1 for _ in m.folder.rglob("*.png"))
                    for wf in sorted((m.folder / "white").glob("*.png")):
                        cat = wf.stem
                        t = {"name": cat}
                        for bg in ("white", "transparent"):
                            f = m.folder / bg / wf.name
                            if not f.exists():
                                continue
                            key = f"r{self._run_id}_{ii}_{mi}_{cat}_{bg}"
                            try:
                                self.images.put(key, checker_thumb(f))
                                t[bg] = f"image://mn/{key}"
                            except Exception:
                                pass
                        if "white" in t:
                            thumbs.append(t)
                if m.meshes and m.folder and m.status in ("partial", "ok"):
                    self._part_models.append((Path(self._last_paths[ii]), inp.kind, m))
                models.append({"id": m.model_id, "rel": m.rel, "status": m.status, "statusLabel": STATUS_LABEL.get(m.status, m.status),
                               "files": saved, "thumbs": thumbs,
                               "error": ERRORS.get(m.error, m.error) if m.error else "",
                               "info": (f"メッシュ {len(m.meshes)} 件を解析しました。パーツ別出力で対象を選べます。"
                                        if "INVENTORY_ONLY" in m.notes else "カスタマイズで選んだページがこのモデルにはありません（画像は作成していません）"
                                        if "NO_PAGES_FOR_OPTIONS" in m.notes else ""),
                               "notes": ", ".join(m.notes), "folder": str(m.folder) if m.folder else "", "seconds": m.seconds})
            out.append({"name": inp.name, "status": inp.status, "statusLabel": STATUS_LABEL.get(inp.status, inp.status),
                        "error": ERRORS.get(inp.error, inp.error) if inp.error else "",
                        "outDir": str(inp.out_dir) if inp.out_dir else "", "location": inp.location,
                        "models": models, "skipped": len(inp.skipped),
                        "skippedList": [f"{r}：{why}" for r, why in inp.skipped[:40]]})
        self.partsChanged.emit()
        self._results = out
        self._counts = res.counts()
        self.changed.emit()
        c = self._counts
        produced = c.get("ok", 0) + c.get("partial", 0)
        failed = c.get("failed", 0)
        if self._queue:
            self._start_next()
            return
        self.autoFinished.emit(0 if produced and not failed else (1 if produced else 2))

    @Property("QVariantList", notify=partsChanged)
    def partModels(self):
        return [dict(label=f"{source.name} / {m.rel}", meshes=m.meshes) for source, _, m in self._part_models]

    @Property(bool, notify=partsChanged)
    def inventoryInput(self):
        return self._inventory_input

    @Property("QStringList", notify=partsChanged)
    def inputNames(self):
        return [Path(path).name for path in self._last_paths]

    @Property("QVariantList", notify=partResultsChanged)
    def partResults(self):
        return self._part_results

    @Slot(bool, int, "QVariantList", bool, str)
    def exportCustomized(self, parts, index, names, individual, label):
        if self._busy or not self._detail:
            return
        if not parts:
            self.rerunLast()
            return
        self._export_parts(index, names, individual, label)

    def _export_parts(self, index, names, individual, label):
        if self._busy or not self._detail or not 0 <= index < len(self._part_models) or not names:
            return
        opts = self._effective_options()
        if not opts.any_page_enabled():
            return
        source, kind, model = self._part_models[index]
        cancel = self._cancel = CancelToken()
        self._busy = True
        self._progress = dict(inputIndex=0, inputsTotal=1, inputName=model.rel, modelIndex=0,
                              modelsTotal=len(names) if individual else 1, modelName="", stageLabel="準備中", done=0)
        self.changed.emit()
        blender = self._blender["path"]

        def work():
            try:
                results = export_parts(source, kind, model, blender, opts, names, individual, label, cancel,
                                       self._sigProgress.emit)
            except Exception as exc:
                results = [dict(name=model.rel, error=str(exc), folder="", preview="")]
            self._partsDone.emit(results)
        threading.Thread(target=work, daemon=True).start()

    def _finish_parts(self, results):
        cancelled = self._cancel.cancelled
        self._busy = False
        self._cancel = None
        self._part_results.extend(results)
        self.partResultsChanged.emit()
        self.changed.emit()
        count = sum(bool(r["folder"]) for r in results)
        self.toast.emit(f"パーツ別出力　成功 {count} 件 / 失敗 {len(results)-count} 件" + ("（中止）" if cancelled else ""))
        if self._queue:
            self._start_next()

    @Slot(str)
    def selectArtwork(self, url):
        path = QUrl(url).toLocalFile()
        try:
            art, _ = load_custom(path)
        except ValueError as exc:
            self.toast.emit(str(exc))
            return
        self.setOption("custom_path", path)
        if art.getchannel("A").getextrema()[0] == 255:
            self.toast.emit("不透明な画像です。必要に応じて不透明度を調整してください")

    # ------------------------------------------------------------------ misc
    @Slot(str)
    def openFolder(self, path: str):
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    @Slot(str)
    def copyText(self, s: str):
        QGuiApplication.clipboard().setText(s)
        self.toast.emit("コピーしました")

    @Slot()
    def openLicenses(self):
        from app.paths import resource_root
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(resource_root() / "licenses")))

    @Property(str, constant=True)
    def supportedText(self):
        return " ".join(sorted(MODEL_EXT)) + " .unitypackage .zip"

    def shutdown(self):
        if self._cancel:
            self._cancel.cancel()
