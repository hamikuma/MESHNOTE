"""One-time analysis-engine setup (only when no usable Blender is installed).

Downloads the official portable Blender LTS build from download.blender.org,
verifies size + SHA-256 against values pinned in this file (published by the
Blender Foundation next to the archive), and extracts it to a MESHNOTE-private
folder (%LOCALAPPDATA%\\MESHNOTE\\engine).  Runs only after the user explicitly
presses the setup button; afterwards everything works offline.

Blender is GPL software distributed unmodified from its official source; MESHNOTE
does not bundle it in its own installer (size ~400 MB, independent update cycle).
"""
from __future__ import annotations

import hashlib
import os
import shutil
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from app.paths import user_data_dir


@dataclass(frozen=True)
class EngineRelease:
    version: str
    url: str
    sha256: str
    size: int
    folder: str  # top-level folder inside the zip


# Values copied from https://download.blender.org/release/Blender4.5/ (blender-4.5.9.sha256)
PINNED = EngineRelease(
    version="4.5.9",
    url="https://download.blender.org/release/Blender4.5/blender-4.5.9-windows-x64.zip",
    sha256="41da973b9bf95bb312cbeff4d1982feb13259b43c821686b9bafea4dfe5477cf",
    size=399051129,
    folder="blender-4.5.9-windows-x64",
)
ALLOWED_HOSTS = ("download.blender.org", "mirror.clarkson.edu", "ftp.halifax.rwth-aachen.de", "ftp.nluug.nl")


class SetupError(Exception):
    pass


class Cancelled(SetupError):
    pass


def engine_root() -> Path:
    p = user_data_dir() / "engine"
    p.mkdir(parents=True, exist_ok=True)
    return p


def installed_engine() -> Optional[Path]:
    for exe in sorted(engine_root().glob("*/blender.exe"), reverse=True):
        return exe
    for exe in sorted(engine_root().glob("*/blender"), reverse=True):
        if exe.is_file():
            return exe
    return None


def _safe_extract(zf: zipfile.ZipFile, dest: Path, on_progress=None, cancel=None):
    dest = dest.resolve()
    members = zf.infolist()
    for i, m in enumerate(members):
        if cancel and cancel():
            raise Cancelled()
        target = (dest / m.filename).resolve()
        if os.path.commonpath([str(target), str(dest)]) != str(dest):
            raise SetupError(f"unsafe path in archive: {m.filename}")
        if m.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(m) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
        if on_progress and i % 200 == 0:
            on_progress(i / max(len(members), 1))


def install(release: EngineRelease = PINNED, on_progress: Optional[Callable[[str, float], None]] = None,
            cancel: Optional[Callable[[], bool]] = None, opener=urllib.request.urlopen) -> Path:
    """Download → verify → extract. Returns the path to blender(.exe). Leaves nothing half-installed."""
    prog = on_progress or (lambda s, f: None)
    root = engine_root()
    part = root / (release.folder + ".zip.part")
    staging = root / (release.folder + ".staging")
    final = root / release.folder
    try:
        prog("ダウンロードしています", 0.0)
        h = hashlib.sha256()
        got = 0
        with opener(release.url, timeout=60) as resp:
            host = urllib.request.urlparse(resp.geturl()).hostname or ""
            if not any(host == a or host.endswith("." + a) for a in ALLOWED_HOSTS + ("localhost", "127.0.0.1")):
                raise SetupError(f"unexpected download host: {host}")
            with open(part, "wb") as f:
                while True:
                    if cancel and cancel():
                        raise Cancelled()
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    prog(f"ダウンロードしています（{got / 1e6:.0f} / {release.size / 1e6:.0f} MB）", 0.8 * got / max(release.size, 1))
        if got != release.size or h.hexdigest() != release.sha256:
            raise SetupError("ダウンロードしたファイルが公式の SHA-256 と一致しません。もう一度お試しください。")
        prog("展開しています", 0.8)
        if staging.exists():
            shutil.rmtree(staging)
        with zipfile.ZipFile(part) as zf:
            _safe_extract(zf, staging, lambda f: prog("展開しています", 0.8 + 0.19 * f), cancel)
        inner = staging / release.folder
        src = inner if inner.exists() else staging
        if final.exists():
            shutil.rmtree(final)
        os.replace(src, final)
        exe = final / ("blender.exe" if os.name == "nt" else "blender")
        if not exe.exists():
            cands = list(final.rglob("blender.exe")) or list(final.rglob("blender"))
            if not cands:
                raise SetupError("展開したフォルダに blender 実行ファイルが見つかりません。")
            exe = cands[0]
        prog("完了しました", 1.0)
        return exe
    finally:
        if part.exists():
            part.unlink()
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
