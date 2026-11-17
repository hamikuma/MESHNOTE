"""Find a locally installed Blender and check its version (no download, no bundling)."""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

MIN_VERSION = (4, 2, 0)
DOWNLOAD_URL = "https://www.blender.org/download/"
VERIFIED_VERSIONS = ["5.3.0"]  # versions exercised by the automated test-suite (see docs/TEST_REPORT.md)


@dataclass
class BlenderInfo:
    path: str
    version: tuple
    version_string: str

    @property
    def ok(self) -> bool:
        return self.version >= MIN_VERSION


def _no_window_flags() -> int:
    if os.name == "nt":
        return 0x08000000  # CREATE_NO_WINDOW
    return 0


def candidate_paths(extra: Optional[str] = None) -> list:
    out = []

    def add(p):
        if p and p not in out:
            out.append(p)

    add(extra)
    add(os.environ.get("MESHNOTE_BLENDER"))
    try:  # engine installed by MESHNOTE's one-time setup
        from app.services.engine_setup import installed_engine
        e = installed_engine()
        if e:
            add(str(e))
    except Exception:
        pass
    if os.name == "nt":
        roots = [os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.environ.get("ProgramW6432", r"C:\Program Files")]
        found = []
        for r in roots:
            if not r:
                continue
            found += glob.glob(os.path.join(r, "Blender Foundation", "Blender*", "blender.exe"))
            found += glob.glob(os.path.join(r, "Steam", "steamapps", "common", "Blender", "blender.exe"))
        la = os.environ.get("LOCALAPPDATA")
        if la:
            found += glob.glob(os.path.join(la, "Programs", "Blender Foundation", "Blender*", "blender.exe"))

        def verkey(p):
            m = re.search(r"Blender\s*(\d+)\.(\d+)", p)
            return (int(m.group(1)), int(m.group(2))) if m else (0, 0)

        for p in sorted(found, key=verkey, reverse=True):
            add(p)
        for p in _registry_paths():
            add(p)
    else:
        for p in ("/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender",
                  "/Applications/Blender.app/Contents/MacOS/Blender"):
            add(p)
    add(shutil.which("blender"))
    return [p for p in out if p]


def _registry_paths() -> list:
    """Blender's installer registers the .blend file association; read it (Windows only)."""
    paths = []
    try:
        import winreg  # type: ignore
    except ImportError:
        return paths
    keys = [
        (winreg.HKEY_CLASSES_ROOT, r"blendfile\shell\open\command"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Classes\blendfile\shell\open\command"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Classes\blendfile\shell\open\command"),
    ]
    for hive, sub in keys:
        try:
            with winreg.OpenKey(hive, sub) as k:
                val, _ = winreg.QueryValueEx(k, "")
        except OSError:
            continue
        m = re.match(r'\s*"([^"]+)"', val) or re.match(r"\s*(\S+)", val)
        if m:
            exe = m.group(1)
            # blender-launcher.exe sits next to blender.exe
            cand = os.path.join(os.path.dirname(exe), "blender.exe")
            paths.append(cand if os.path.exists(cand) else exe)
    return paths


def probe_version(path: str, timeout: float = 60.0) -> Optional[BlenderInfo]:
    if not path or not os.path.isfile(path):
        return None
    try:
        r = subprocess.run([path, "--factory-startup", "--version"], capture_output=True, text=True,
                           timeout=timeout, creationflags=_no_window_flags(), encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"Blender\s+(\d+)\.(\d+)(?:\.(\d+))?", r.stdout or "")
    if not m:
        return None
    v = (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
    return BlenderInfo(path=str(Path(path)), version=v, version_string=".".join(map(str, v)))


def locate(preferred: Optional[str] = None) -> Optional[BlenderInfo]:
    """First usable Blender (version >= MIN_VERSION); falls back to the newest found even if old."""
    old = None
    for p in candidate_paths(preferred):
        info = probe_version(p)
        if info is None:
            continue
        if info.ok:
            return info
        old = old or info
    return old
