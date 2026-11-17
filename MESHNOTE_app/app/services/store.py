"""Local-only settings and recent-work history (JSON under %LOCALAPPDATA%\\MESHNOTE)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from app.paths import default_output_dir, user_data_dir

DEFAULTS = {
    "shop": "",
    "theme": "porcelain",
    "resolution": 2400,
    "output_dir": "",
    "blender_path": "",
    "pages": "auto",
}


class JsonStore:
    def __init__(self, name: str, default):
        self.path = user_data_dir() / name
        self.default = default

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return json.loads(json.dumps(self.default))

    def save(self, data):
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)


class Settings:
    def __init__(self):
        self._s = JsonStore("settings.json", DEFAULTS)
        self.data = {**DEFAULTS, **self._s.load()}

    def get(self, k):
        v = self.data.get(k, DEFAULTS.get(k))
        if k == "output_dir" and not v:
            return str(default_output_dir())
        return v

    def set(self, k, v):
        self.data[k] = v
        self._s.save(self.data)


class History:
    MAX = 8

    def __init__(self):
        self._s = JsonStore("recent.json", [])

    def items(self) -> list:
        out = []
        for it in self._s.load():
            if isinstance(it, dict) and it.get("path") and Path(it["path"]).exists():
                out.append(it)
        return out[: self.MAX]

    def add(self, path: str, title: str, thumb: str = "", model: str = ""):
        """One entry per (folder, model file) so several models of one folder each keep their entry."""
        key = (path, model)
        items = [i for i in self._s.load() if isinstance(i, dict) and (i.get("path"), i.get("model", "")) != key]
        items.insert(0, {"path": path, "model": model, "title": title, "when": time.strftime("%Y-%m-%d %H:%M"),
                         "thumb": thumb})
        self._s.save(items[: self.MAX])

    def thumbs_dir(self) -> Path:
        d = user_data_dir() / "thumbs"
        d.mkdir(exist_ok=True)
        return d
