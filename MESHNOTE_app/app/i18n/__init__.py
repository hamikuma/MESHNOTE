"""Text catalogue. All user-facing strings live in <lang>.json (Japanese by default)."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_LANG = "ja"


@lru_cache(maxsize=4)
def _catalog(lang: str) -> dict:
    p = Path(__file__).with_name(f"{lang}.json")
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def set_language(lang: str) -> None:
    global _LANG
    _LANG = lang


def t(key: str, **params) -> str:
    s = _catalog(_LANG).get(key)
    if s is None:
        s = _catalog("ja").get(key, key)
    if params:
        try:
            return s.format(**params)
        except (KeyError, IndexError, ValueError):
            return s
    return s


def catalog() -> dict:
    return dict(_catalog(_LANG))
