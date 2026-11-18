"""Output options.

Every drop writes both a transparent and a white version of every page.  Basic mode
always uses ``ComposeOptions()``: the supplied frame artwork as protection, 2400 px, every page and
every element (04 only when the model has shape keys or animations).  The other values exist only
while "カスタマイズ" (customise) is on and are not persisted, so the next launch is drop-only again.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields

RESOLUTIONS = (2400, 3000)
PROTECTIONS = ("image_frame", "prism_line", "cross_lattice", "topology_net", "none", "custom_image")  # フレーム（標準）/ プリズムライン / クロスラティス / トポロジーネット / なし
# (v8: the vector designs "ribbon" / "frame" were retired; old values normalise to "image_frame")
PROTECTION_LABELS = {"image_frame": "フレーム（標準）", "prism_line": "プリズムライン", "cross_lattice": "クロスラティス",
                     "topology_net": "トポロジーネット", "none": "なし", "custom_image": "カスタム画像"}
NO_PROTECTION = "none"  # customise only: images without the protection layer
CAMERAS = ("auto", "front", "three_quarter")  # camera change => re-analysis

# page switch -> its element switches (customise checkboxes; all on by default)
PAGE_ELEMENTS = {
    "export_topology": ("show_wireframe", "show_mesh_tree", "show_topology_stats", "show_material_count"),
    "export_uv": ("show_uv_layout", "show_uv_overlap_note"),
    "export_rig": ("show_bone_diagram", "show_bone_tree", "show_rig_stats"),
    "export_features": ("show_shape_keys", "show_animations"),
}
OUTPUT_FLAGS = tuple(k for page, els in PAGE_ELEMENTS.items() for k in (page,) + els)


def _bool(v, default=True) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        t = v.strip().lower()
        if t in ("1", "true", "yes", "on"):
            return True
        if t in ("0", "false", "no", "off", ""):
            return False
    return default


@dataclass
class ComposeOptions:
    resolution: int = 2400
    protection: str = "image_frame"
    label: str = ""  # model identifier, shown when one input holds several models
    camera: str = "auto"
    exclude_patterns: str = ""
    analyze_only: bool = False
    custom_path: str = ""
    protection_size: int = 80
    opacity: int = 100
    hue_randomize: bool = False
    hue_strength: str = "medium"
    # pages
    export_topology: bool = True
    export_uv: bool = True
    export_rig: bool = True
    export_features: bool = True  # 04 SHAPE KEYS & ANIMATIONS (only written when the model has either)
    # 01 TOPOLOGY
    show_wireframe: bool = True
    show_mesh_tree: bool = True
    show_topology_stats: bool = True  # Triangles / Vertices / Mesh Objects
    show_material_count: bool = True
    # 02 UV
    show_uv_layout: bool = True
    show_uv_overlap_note: bool = True  # note line + overlap hatching it explains
    show_uv_texture: bool = False  # customise: base-colour texture inside the UV islands (off = plain fill)
    # 03 RIG
    show_bone_diagram: bool = True
    show_bone_tree: bool = True
    show_rig_stats: bool = True
    # 04 SHAPE KEYS & ANIMATIONS
    show_shape_keys: bool = True
    show_animations: bool = True

    def normalized(self) -> "ComposeOptions":
        o = ComposeOptions(**{k: v for k, v in asdict(self).items()})
        try:
            o.resolution = int(o.resolution)
        except (TypeError, ValueError):
            o.resolution = 2400
        o.resolution = o.resolution if o.resolution in RESOLUTIONS else 2400
        o.protection = o.protection if o.protection in PROTECTIONS else "image_frame"
        try:
            o.opacity = max(0, min(100, int(o.opacity)))
        except (TypeError, ValueError):
            o.opacity = 100
        try:
            o.protection_size = max(10, min(100, int(o.protection_size)))
        except (TypeError, ValueError):
            o.protection_size = 80
        o.analyze_only = _bool(o.analyze_only, False)
        o.hue_randomize = _bool(o.hue_randomize, False)
        o.show_uv_texture = _bool(o.show_uv_texture, False)
        if o.hue_strength not in ("weak", "medium", "strong"):
            o.hue_strength = "medium"
        o.camera = o.camera if o.camera in CAMERAS else "auto"
        o.label = str(o.label or "").strip()
        o.exclude_patterns = str(o.exclude_patterns or "")
        for k in OUTPUT_FLAGS:
            setattr(o, k, _bool(getattr(o, k)))
        return o

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ComposeOptions":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names}).normalized()

    # -- which pages / elements are actually produced
    def page_enabled(self, page: str) -> bool:
        """A page is produced when its switch is on and at least one of its elements is on
        (02: the UV layout itself is required - the overlap note alone means nothing)."""
        if not getattr(self, page):
            return False
        if page == "export_uv":
            return self.show_uv_layout
        return any(getattr(self, e) for e in PAGE_ELEMENTS[page])

    def any_page_enabled(self) -> bool:
        return any(self.page_enabled(p) for p in PAGE_ELEMENTS)

    def with_outputs(self, value: bool = True) -> "ComposeOptions":
        o = ComposeOptions(**asdict(self))
        for k in OUTPUT_FLAGS:
            setattr(o, k, bool(value))
        return o
