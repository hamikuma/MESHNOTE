"""Bundled fonts (see licenses/THIRD_PARTY.md). Japanese: Noto Sans CJK JP, Latin: Inter / Lora."""
from __future__ import annotations

from functools import lru_cache

from PIL import ImageFont

from app.paths import fonts_dir

FILES = {
    "Inter-Light": "Inter-Light.otf",
    "Inter-Regular": "Inter-Regular.otf",
    "Inter-Medium": "Inter-Medium.otf",
    "Inter-SemiBold": "Inter-SemiBold.otf",
    "Lora-Regular": "Lora-Variable.ttf",
    "JP-Regular": "NotoSansCJKjp-Regular.otf",
    "JP-Medium": "NotoSansCJKjp-Medium.otf",
    "JP-Bold": "NotoSansCJKjp-Bold.otf",
}

# Japanese companion for each Latin face
JP_FOR = {
    "Inter-Light": "JP-Regular",
    "Inter-Regular": "JP-Regular",
    "Inter-Medium": "JP-Medium",
    "Inter-SemiBold": "JP-Bold",
    "Lora-Regular": "JP-Regular",
}


@lru_cache(maxsize=256)
def font(key: str, size: int) -> ImageFont.FreeTypeFont:
    path = fonts_dir() / FILES[key]
    f = ImageFont.truetype(str(path), max(int(round(size)), 1), layout_engine=ImageFont.Layout.BASIC)
    if key.startswith("Lora"):
        try:
            f.set_variation_by_axes([400])
        except Exception:
            pass
    return f


LATIN_EXTRA = set("×–—·…‘’“”²³°±→←©®™€")


def is_ascii(text: str) -> bool:
    """True when every glyph exists in the Latin faces (ASCII + a few typographic symbols)."""
    return all(ord(ch) < 128 or ch in LATIN_EXTRA for ch in text)


def font_for(text: str, latin_key: str, size: int) -> ImageFont.FreeTypeFont:
    """Latin face for pure-ASCII strings, Noto Sans CJK JP for anything else."""
    if is_ascii(text):
        return font(latin_key, size)
    return font(JP_FOR.get(latin_key, "JP-Regular") if not latin_key.startswith("JP") else latin_key, size)
