# PyInstaller spec — Windows one-folder build (see build.ps1)
# -*- mode: python ; coding: utf-8 -*-
from importlib.metadata import distribution
from pathlib import Path

root = Path(SPECPATH)
datas = [
    (str(root / "app" / "ui"), "app/ui"),
    (str(root / "app" / "i18n" / "ja.json"), "app/i18n"),
    (str(root / "app" / "assets"), "app/assets"),
    (str(root / "blender_worker" / "analyze.py"), "blender_worker"),
    (str(root / "licenses"), "licenses"),
    (str(root.parent / "LICENSE"), "licenses"),
    (str(root / "README.md"), "."),
    (str(root / "CONTRIBUTING.md"), "."),
    (str(root / "docs" / "USER_GUIDE.md"), "docs"),
    (str(root / "docs" / "ARCHITECTURE.md"), "docs"),
    (str(root / "docs" / "TEST_REPORT.md"), "docs"),
]

# Keep notices (including vendored libraries) in sync with the installed wheels.
for package in ("numpy", "Pillow", "PyInstaller"):
    dist = distribution(package)
    notices = [p for p in dist.files or () if ".dist-info/licenses/" in str(p)]
    if not notices:
        # Older wheels install the notice directly under .dist-info.
        notices = [p for p in dist.files or () if p.parent.name.endswith(".dist-info")
                   and p.name.upper().startswith(("LICENSE", "COPYING"))]
    if not notices:
        raise RuntimeError(f"Missing license files for {package} {dist.version}")
    for notice in notices:
        offset = 2 if notice.parts[1] == "licenses" else 1
        target = Path("licenses", package, *notice.parts[offset:-1])
        datas.append((str(dist.locate_file(notice)), str(target)))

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
