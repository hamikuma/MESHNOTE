# PyInstaller spec — Windows one-folder build (see build.ps1)
# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

root = Path(SPECPATH)
datas = [
    (str(root / "app" / "ui"), "app/ui"),
    (str(root / "app" / "i18n" / "ja.json"), "app/i18n"),
    (str(root / "app" / "assets"), "app/assets"),
    (str(root / "blender_worker" / "analyze.py"), "blender_worker"),
    (str(root / "licenses"), "licenses"),
    (str(root / "README.md"), "."),
    (str(root / "docs" / "USER_GUIDE.md"), "docs"),
]
hidden = [
    "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtQuickControls2", "PySide6.QtSvg",
]
excludes = ["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
            "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtPdf",
            "matplotlib", "scipy", "pytest", "IPython"]

a = Analysis(
    [str(root / "app" / "main.py")],
    pathex=[str(root)],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="MESHNOTE",
    icon=str(root / "app" / "assets" / "icons" / "meshnote.ico"),
    console=False,
    disable_windowed_traceback=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="MESHNOTE")
