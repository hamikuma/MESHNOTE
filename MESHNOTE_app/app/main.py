"""MESHNOTE entry point."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _fix_path():
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


_fix_path()

from PySide6.QtCore import QSize, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon, QImage  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickImageProvider  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from app.controllers.app_controller import AppController, ImageStore  # noqa: E402
from app.paths import app_dir, assets_dir, fonts_dir  # noqa: E402


class Provider(QQuickImageProvider):
    def __init__(self, store: ImageStore):
        super().__init__(QQuickImageProvider.Image)
        self.store = store

    def requestImage(self, id_, size, requested):
        key = id_.split("?")[0]
        img = self.store.get(key)
        if img is None:
            img = QImage(8, 8, QImage.Format_RGB888)
            img.fill(0xEEEEEE)
        if size is not None:
            size.setWidth(img.width())
            size.setHeight(img.height())
        if requested is not None and requested.width() > 0 and requested.height() > 0:
            return img.scaled(requested, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return img


def build(argv=None, engine_only=False):
    argv = argv if argv is not None else sys.argv
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MESHNOTE.Desktop")
        except Exception:
            pass
    QQuickStyle.setStyle("Basic")
    app = QGuiApplication.instance() or QGuiApplication(argv)
    app.setApplicationName("MESHNOTE")
    app.setOrganizationName("MESHNOTE")
    icon = assets_dir() / "icons" / "meshnote.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    for f in sorted(fonts_dir().glob("*")):
        if f.suffix.lower() in (".otf", ".ttf"):
            QFontDatabase.addApplicationFont(str(f))
    f = QFont("Noto Sans CJK JP")
    f.setPixelSize(14)
    f.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(f)
    store = ImageStore()
    ctrl = AppController(store)
    engine = QQmlApplicationEngine()
    engine.addImageProvider("mn", Provider(store))
    engine.rootContext().setContextProperty("app", ctrl)
    engine.load(QUrl.fromLocalFile(str(app_dir() / "ui" / "qml" / "Main.qml")))
    if not engine.rootObjects():
        raise SystemExit("QML failed to load")
    return app, engine, ctrl


def main():
    app, engine, ctrl = build()
    if os.environ.get("MESHNOTE_SMOKE"):
        # build verification: QML loaded successfully -> exit 0
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1500, app.quit)
    # Explorer: items dropped on MESHNOTE.exe (or its shortcut) arrive as argv -> same 0-click entry as GUI drop
    from app.services.batch import paths_from_argv
    paths = paths_from_argv(sys.argv[1:])
    given = [a for a in sys.argv[1:] if a and not a.startswith("-")]
    if given and not paths:
        # every argument pointed at something that does not exist: say so instead of waiting silently
        if os.environ.get("MESHNOTE_EXIT_WHEN_DONE"):
            sys.exit(2)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(400, lambda: ctrl.toast.emit("渡されたファイル・フォルダが見つかりませんでした"))
    if os.environ.get("MESHNOTE_EXIT_WHEN_DONE") and paths:
        ctrl.autoFinished.connect(lambda code: app.exit(code))
        if os.environ.get("MESHNOTE_SCREENSHOT"):
            ctrl.autoFinished.connect(lambda code: engine.rootObjects()[0].grabWindow().save(os.environ["MESHNOTE_SCREENSHOT"]))
    if paths:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, lambda: ctrl.openPaths(paths))  # inside the event loop; waits for the Blender check, then runs without any click
    rc = app.exec()
    ctrl.shutdown()
    del engine
    sys.exit(rc)


if __name__ == "__main__":
    main()
