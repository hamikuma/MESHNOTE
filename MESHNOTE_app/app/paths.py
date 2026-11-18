"""Resource and user-data locations (works from source and from a PyInstaller bundle)."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional


def resource_root() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base)
    return Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    return resource_root() / "app"


def assets_dir() -> Path:
    return app_dir() / "assets"


def fonts_dir() -> Path:
    return assets_dir() / "fonts"


def worker_script() -> Path:
    return resource_root() / "blender_worker" / "analyze.py"


def tokens_path() -> Path:
    return app_dir() / "ui" / "theme" / "tokens.json"


def user_data_dir() -> Path:
    """Local-only settings/history folder (never synced anywhere by the app)."""
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
        p = Path(root) / "MESHNOTE"
    else:
        p = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "meshnote"
    override = os.environ.get("MESHNOTE_DATA_DIR")
    if override:
        p = Path(override)
    p.mkdir(parents=True, exist_ok=True)
    return p


def app_output_root() -> Optional[Path]:
    """Default output root (v8): the folder of MESHNOTE.exe (from source: the MESHNOTE_app folder).
    MESHNOTE_OUTPUT_ROOT overrides it (tests, portable setups)."""
    override = os.environ.get("MESHNOTE_OUTPUT_ROOT")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return resource_root()


def default_output_dir() -> Path:
    pics = Path.home() / "Pictures"
    return (pics if pics.is_dir() else Path.home()) / "MESHNOTE"
