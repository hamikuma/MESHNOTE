"""Defensive ZIP extraction into a private temporary folder.

Rejects (for that input only): encrypted archives, corrupt archives, Zip Slip paths
(``..``, absolute paths, drive letters, UNC), symlink entries, zip bombs (total size,
per-entry ratio), extreme entry counts and depth.  Japanese names stored without the
UTF-8 flag are decoded as CP932 when that round-trips.  The archive itself is only read.
"""
from __future__ import annotations

import os
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MAX_ENTRIES = 20000
MAX_TOTAL = 8 * 1024 ** 3  # uncompressed bytes
MAX_ENTRY = 4 * 1024 ** 3
MAX_RATIO = 200  # per entry, only checked for entries > 1 MB
MAX_DEPTH = 24


class ZipRejected(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass
class Extracted:
    root: Path  # folder holding the extracted tree
    temp: Path  # temp dir to remove afterwards
    skipped: list  # [(name, reason)]


def decode_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    try:
        raw = name.encode("cp437")
    except UnicodeEncodeError:
        return name
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return name


def safe_member_path(name: str) -> PurePosixPath:
    n = name.replace("\\", "/")
    if n.startswith("/") or n.startswith("//") or (len(n) > 1 and n[1] == ":"):
        raise ZipRejected("ZIP_UNSAFE_PATH", name)
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ZipRejected("ZIP_UNSAFE_PATH", name)
    if any(":" in p for p in parts):  # alternate data streams / drive tricks
        raise ZipRejected("ZIP_UNSAFE_PATH", name)
    if len(parts) > MAX_DEPTH:
        raise ZipRejected("ZIP_TOO_DEEP", name)
    return PurePosixPath(*parts) if parts else PurePosixPath(".")


def extract(zip_path: str | Path, temp_parent: str | Path | None = None) -> Extracted:
    zp = Path(zip_path)
    try:
        zf = zipfile.ZipFile(zp)
    except (zipfile.BadZipFile, OSError) as e:
        raise ZipRejected("ZIP_CORRUPT", str(e)[:200])
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ZipRejected("ZIP_TOO_MANY_FILES", str(len(infos)))
        total = 0
        plan = []
        skipped = []
        for info in infos:
            if info.flag_bits & 0x1:
                raise ZipRejected("ZIP_ENCRYPTED", "")
            name = decode_name(info)
            rel = safe_member_path(name)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                skipped.append((name, "symlink"))
                continue
            if info.is_dir():
                plan.append((info, rel, True))
                continue
            if info.file_size > MAX_ENTRY:
                raise ZipRejected("ZIP_TOO_LARGE", name)
            if info.file_size > 1024 * 1024 and info.compress_size > 0 and info.file_size / info.compress_size > MAX_RATIO:
                raise ZipRejected("ZIP_BOMB", name)
            total += info.file_size
            if total > MAX_TOTAL:
                raise ZipRejected("ZIP_TOO_LARGE", "total")
            plan.append((info, rel, False))
        tmp = Path(tempfile.mkdtemp(prefix="meshnote_zip_", dir=str(temp_parent) if temp_parent else None))
        root = tmp / (zp.stem or "archive")
        root.mkdir()
        base = os.path.realpath(root)
        try:
            for info, rel, is_dir in plan:
                dst = root / Path(*rel.parts) if rel.parts else root
                if not os.path.realpath(dst).startswith(base):
                    raise ZipRejected("ZIP_UNSAFE_PATH", str(rel))
                if is_dir:
                    dst.mkdir(parents=True, exist_ok=True)
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with zf.open(info) as src, open(dst, "wb") as out:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > info.file_size + 1024:  # lying header
                            raise ZipRejected("ZIP_BOMB", str(rel))
                        out.write(chunk)
        except ZipRejected:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        except (zipfile.BadZipFile, OSError, RuntimeError, EOFError) as e:
            shutil.rmtree(tmp, ignore_errors=True)
            msg = str(e)
            if "password" in msg.lower() or "encrypted" in msg.lower():
                raise ZipRejected("ZIP_ENCRYPTED", "")
            raise ZipRejected("ZIP_CORRUPT", msg[:200])
    return Extracted(root=root, temp=tmp, skipped=skipped)
