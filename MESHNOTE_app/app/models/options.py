"""Output options.

Every drop writes both a transparent and a white version of every page.  Basic mode
always uses ``ComposeOptions()``: the supplied frame artwork as protection, 2400 px.  The other values
exist only in detail mode and are not persisted, so the next launch is drop-only again.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

RESOLUTIONS = (2400, 3000)
PROTECTIONS = ("image_frame", "ribbon", "frame")  # frame artwork (default) / Signature Ribbon / Prism Frame
CAMERAS = ("auto", "front", "three_quarter")  # camera change => re-analysis


@dataclass
class ComposeOptions:
    resolution: int = 2400
    protection: str = "image_frame"
    label: str = ""  # model identifier, shown when one input holds several models
    camera: str = "auto"
    exclude_patterns: str = ""

    def normalized(self) -> "ComposeOptions":
        o = ComposeOptions(**{k: v for k, v in asdict(self).items()})
        o.resolution = o.resolution if o.resolution in RESOLUTIONS else 2400
        o.protection = o.protection if o.protection in PROTECTIONS else "image_frame"
        o.camera = o.camera if o.camera in CAMERAS else "auto"
        o.label = (o.label or "").strip()
        return o

    def to_dict(self) -> dict:
        return asdict(self)
