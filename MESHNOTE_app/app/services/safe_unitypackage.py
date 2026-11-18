"""Defensive .unitypackage extraction into a private temporary folder.

A .unitypackage is a gzip-compressed tar.  Each asset sits in a folder named by its GUID::

    <guid>/asset        the file itself
    <guid>/pathname     its project path, e.g. "Assets/Author/Avatar/FBX/Avatar.fbx"
    <guid>/asset.meta   Unity import settings (not needed)
    <guid>/preview.png  Unity thumbnail (not needed)

Only model files, images (for texture relinking) and AnimationClips (``.anim``, names only - see
unity_anim.py) are rebuilt at their ``pathname`` inside the temp folder; everything else (prefabs,
materials, scripts, shaders...) is dropped.  ``keep`` narrows this further (e.g. clips only).
The tar is read once as a stream, nothing is executed, and the package itself is only read.

Rejects (for that input only): corrupt / non-gzip data, unsafe pathnames (``..``, absolute
paths, drive letters), too many entries, too much uncompressed data and extreme ratios.
"""
from __future__ import annotations

import os
import shutil
import tarfile
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.services import safe_zip

MAX_ENTRIES = 60000          # tar members (each asset is 2-4 members)
MAX_TOTAL = 8 * 1024 ** 3    # uncompressed bytes of the assets written
MAX_ENTRY = 4 * 1024 ** 3
MAX_RATIO = 200              # whole stream: uncompressed / package size (only past 64 MB)
MODEL_EXT = {".blend", ".fbx", ".glb", ".gltf", ".vrm", ".obj"}
KEEP_EXT = MODEL_EXT | {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".tif", ".tiff", ".psd", ".exr", ".hdr",
                        ".webp", ".dds", ".bin", ".mtl", ".anim"}  # .bin/.mtl: data next to .gltf / .obj
ANIM_ONLY = frozenset({".anim"})


class PackageRejected(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass
class Extracted:
    root: Path      # folder holding the rebuilt Assets/... tree
    temp: Path      # temp dir to remove afterwards
    skipped: list   # [(name, reason)]
    assets: int = 0       # assets listed in the package
    kept: int = 0         # files written (models + images)


def is_unitypackage(p: Path) -> bool:
    return p.suffix.lower() == ".unitypackage"


def _pathname(raw: bytes) -> str:
    # first line; Unity sometimes appends "\n00" or similar
    txt = raw.decode("utf-8", "replace").replace("\r", "\n").split("\n", 1)[0]
    return txt.strip().strip("\x00")


def _safe_rel(name: str) -> PurePosixPath:
    try:
        rel = safe_zip.safe_member_path(name)
    except safe_zip.ZipRejected as e:
        raise PackageRejected("UPKG_UNSAFE_PATH" if e.code == "ZIP_UNSAFE_PATH" else "UPKG_TOO_DEEP", name)
    if not rel.parts:
        raise PackageRejected("UPKG_UNSAFE_PATH", name)
    return rel


def extract(pkg_path: str | Path, temp_parent: str | Path | None = None, keep=None) -> Extracted:
    keep_ext = frozenset(keep) if keep else KEEP_EXT
    pp = Path(pkg_path)
    try:
        pkg_size = max(1, pp.stat().st_size)
    except OSError as e:
        raise PackageRejected("UPKG_CORRUPT", str(e)[:200])
    tmp = Path(tempfile.mkdtemp(prefix="meshnote_upkg_", dir=str(temp_parent) if temp_parent else None))
    stage = tmp / ".stage"
    stage.mkdir()
    root = tmp / (pp.stem or "package")
    root.mkdir()
    base = os.path.realpath(root)
    blobs = {}      # guid -> staged asset file
    names = {}      # guid -> pathname
    skipped = []
    total = 0
    count = 0
    try:
        try:
            tf = tarfile.open(pp, mode="r|gz")
        except (tarfile.TarError, OSError, EOFError, zlib.error) as e:
            raise PackageRejected("UPKG_CORRUPT", str(e)[:200])
        with tf:
            for m in tf:
                count += 1
                if count > MAX_ENTRIES:
                    raise PackageRejected("UPKG_TOO_MANY_FILES", str(count))
                parts = [p for p in m.name.replace("\\", "/").split("/") if p not in ("", ".")]
                if len(parts) != 2 or not m.isfile():
                    continue  # GUID folders, links, devices, anything unexpected: ignored
                guid, leaf = parts
                if ".." in guid or ":" in guid or len(guid) > 64:
                    raise PackageRejected("UPKG_UNSAFE_PATH", m.name)
                if leaf == "pathname":
                    if m.size > 64 * 1024:
                        raise PackageRejected("UPKG_CORRUPT", "pathname too long")
                    f = tf.extractfile(m)
                    names[guid] = _pathname(f.read() if f else b"")
                elif leaf == "asset":
                    if m.size > MAX_ENTRY:
                        raise PackageRejected("UPKG_TOO_LARGE", guid)
                    total += m.size
                    if total > MAX_TOTAL:
                        raise PackageRejected("UPKG_TOO_LARGE", "total")
                    if total > 64 * 1024 ** 2 and total / pkg_size > MAX_RATIO:
                        raise PackageRejected("UPKG_BOMB", guid)
                    known = names.get(guid)
                    if known is not None and Path(known).suffix.lower() not in keep_ext:
                        continue  # pathname came first and says we don't need it
                    dst = stage / guid
                    src = tf.extractfile(m)
                    written = 0
                    with open(dst, "wb") as out:
                        while src is not None:
                            chunk = src.read(1024 * 1024)
                            if not chunk:
                                break
                            written += len(chunk)
                            if written > m.size + 1024:
                                raise PackageRejected("UPKG_BOMB", guid)
                            out.write(chunk)
                    blobs[guid] = dst
        assets = 0
        kept = 0
        used = set()
        for guid, pn in names.items():
            if not pn:
                continue
            if guid not in blobs and Path(pn).suffix == "":
                continue  # folder entry
            assets += 1
            if Path(pn).suffix.lower() not in keep_ext:
                continue
            blob = blobs.get(guid)
            if blob is None:
                continue
            rel = _safe_rel(pn)
            key = str(rel).lower()
            if key in used:
                skipped.append((str(rel), "unitypackage 内でパスが重複しています"))
                continue
            used.add(key)
            dst = root.joinpath(*rel.parts)
            if not os.path.realpath(dst).startswith(base + os.sep):
                raise PackageRejected("UPKG_UNSAFE_PATH", str(rel))
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(blob, dst)
            kept += 1
        shutil.rmtree(stage, ignore_errors=True)
    except PackageRejected:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    except (tarfile.TarError, OSError, EOFError, zlib.error) as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise PackageRejected("UPKG_CORRUPT", str(e)[:200])
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return Extracted(root=root, temp=tmp, skipped=skipped, assets=assets, kept=kept)
