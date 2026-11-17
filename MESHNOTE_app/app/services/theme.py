"""Design tokens shared by the compositor and the QML UI."""
from __future__ import annotations

import json
from functools import lru_cache

from app.paths import tokens_path


@lru_cache(maxsize=1)
def all_tokens() -> dict:
    with open(tokens_path(), "r", encoding="utf-8") as f:
        return json.load(f)


def theme_tokens(name: str) -> dict:
    th = all_tokens()["themes"]
    return th.get(name) or th["porcelain"]


def hex_rgb(h: str) -> tuple:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
