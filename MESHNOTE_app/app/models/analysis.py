"""Typed view of the worker's analysis.json (schema 1.x).

The worker writes plain JSON; this module validates the schema version and gives
the layout/compositor typed, read-only access.  Unknown / unmeasured values stay
``None`` – they are never coerced to 0.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

SUPPORTED_SCHEMA_MAJOR = 1


class SchemaError(ValueError):
    pass


@dataclass(frozen=True)
class MeshTotals:
    objects: int
    vertices: int
    edges: int
    faces: int
    triangles: int
    eval_vertices: Optional[int]
    eval_triangles: Optional[int]


@dataclass(frozen=True)
class UVGroup:
    key: str
    material: str
    objects: list
    uv_maps: list
    faces: int
    islands: Optional[int]
    overlap_ratio: Optional[float]
    oob_faces: Optional[int]
    degenerate_faces: Optional[int]
    udim_tiles: list
    file: str
    base_image: Optional[str]


@dataclass(frozen=True)
class Bone:
    name: str
    parent: Optional[int]
    deform: bool
    cls: Optional[str]
    depth: int
    head: tuple
    tail: tuple
    connected: bool = False
    humanoid: Optional[str] = None


@dataclass(frozen=True)
class Armature:
    name: str
    bones: int
    deform_bones: int
    roots: list
    max_depth: int
    humanoid_like: bool
    core_bones: int
    secondary_bones: int
    bone_list: list


@dataclass(frozen=True)
class Texture:
    name: str
    file_name: str
    status: str
    width: Optional[int]
    height: Optional[int]
    is_base_color: bool
    location: Optional[str]
    rel_path: Optional[str]


@dataclass
class Analysis:
    raw: dict
    base_dir: Path
    status: str
    input_file: str
    input_format: Optional[str]
    blender_version: str
    totals: Optional[MeshTotals]
    uv_groups: list = field(default_factory=list)
    uv_map_names: list = field(default_factory=list)
    armatures: list = field(default_factory=list)
    textures: list = field(default_factory=list)
    materials: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    # ------------------------------------------------------------------ helpers
    @property
    def has_rig(self) -> bool:
        return len(self.armatures) > 0

    @property
    def bones_total(self) -> int:
        return sum(a.bones for a in self.armatures)

    @property
    def has_uv(self) -> bool:
        return len(self.uv_groups) > 0

    @property
    def weighted_vertices(self) -> Optional[int]:
        return (self.raw.get("rig") or {}).get("weighted_vertices")

    @property
    def weighted_ratio(self) -> Optional[float]:
        return (self.raw.get("rig") or {}).get("weighted_ratio")

    @property
    def shape_keys_total(self) -> Optional[int]:
        objs = (self.raw.get("mesh") or {}).get("objects")
        if objs is None:
            return None
        return sum(max(o.get("shape_keys", 0) - 1, 0) for o in objs)

    @property
    def objects_without_uv(self) -> list:
        return list((self.raw.get("uv") or {}).get("objects_without_uv") or [])

    def view(self, name: str) -> Optional[dict]:
        return (self.raw.get("views") or {}).get(name)

    def view_file(self, name: str, kind: str) -> Optional[Path]:
        v = self.view(name)
        if not v:
            return None
        f = (v.get("files") or {}).get(kind)
        if not f:
            return None
        p = self.base_dir / "views" / f
        return p if p.exists() else None

    def wire_file(self) -> Optional[Path]:
        v = self.view("main") or {}
        f = v.get("wire_file")
        if not f:
            return None
        p = self.base_dir / f
        return p if p.exists() else None

    def height_m(self) -> Optional[float]:
        b = self.raw.get("bounds") or {}
        size = b.get("size")
        units = self.raw.get("units") or {}
        if not size:
            return None
        if units.get("system") not in (None, "METRIC", "NONE"):
            return None
        scale = units.get("scale_length", 1.0) or 1.0
        return float(size[2]) * float(scale)

    def warning_codes(self) -> set:
        return {w.get("code") for w in self.warnings}

    def main_texture_resolution(self) -> Optional[tuple]:
        res = [(t.width, t.height) for t in self.textures if t.is_base_color and t.width and t.height]
        if not res:
            return None
        best = max(set(res), key=lambda r: (res.count(r), r[0] * r[1]))
        return best


def _int(v):
    return None if v is None else int(v)


def load_analysis(path: str | Path) -> Analysis:
    path = Path(path)
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return parse_analysis(raw, path.parent)


def parse_analysis(raw: dict, base_dir: Path) -> Analysis:
    ver = str(raw.get("schema_version", "0"))
    try:
        major = int(ver.split(".")[0])
    except ValueError:
        raise SchemaError(f"invalid schema_version {ver!r}")
    if major != SUPPORTED_SCHEMA_MAJOR:
        raise SchemaError(f"unsupported schema_version {ver}")
    mesh = raw.get("mesh") or {}
    tot = mesh.get("totals")
    totals = None
    if tot:
        totals = MeshTotals(
            objects=int(tot["objects"]), vertices=int(tot["vertices"]), edges=int(tot.get("edges", 0)),
            faces=int(tot["faces"]), triangles=int(tot["triangles"]),
            eval_vertices=_int(tot.get("eval_vertices")), eval_triangles=_int(tot.get("eval_triangles")),
        )
    uv = raw.get("uv") or {}
    groups = [
        UVGroup(
            key=g["key"], material=g["material"], objects=list(g.get("objects", [])), uv_maps=list(g.get("uv_maps", [])),
            faces=int(g["faces"]), islands=_int(g.get("islands")), overlap_ratio=g.get("overlap_ratio"),
            oob_faces=_int(g.get("oob_faces")), degenerate_faces=_int(g.get("degenerate_faces")),
            udim_tiles=list(g.get("udim_tiles", [])), file=g["file"], base_image=g.get("base_image"),
        )
        for g in uv.get("groups", [])
    ]
    arms = []
    for a in (raw.get("rig") or {}).get("armatures", []):
        bl = [
            Bone(name=b["name"], parent=b.get("parent"), deform=bool(b.get("deform")), cls=b.get("class"),
                 depth=int(b.get("depth", 0)), head=tuple(b["head_2d"]), tail=tuple(b["tail_2d"]),
                 connected=bool(b.get("connected")), humanoid=b.get("humanoid"))
            for b in a.get("bone_list", [])
        ]
        arms.append(Armature(name=a["name"], bones=int(a["bones"]), deform_bones=int(a.get("deform_bones", 0)),
                             roots=list(a.get("roots", [])), max_depth=int(a.get("max_depth", 0)),
                             humanoid_like=bool(a.get("humanoid_like")), core_bones=int(a.get("core_bones", 0)),
                             secondary_bones=int(a.get("secondary_bones", 0)), bone_list=bl))
    texs = [Texture(name=t["name"], file_name=t.get("file_name") or t["name"], status=t.get("status", "unknown"),
                    width=_int(t.get("width")), height=_int(t.get("height")), is_base_color=bool(t.get("is_base_color")),
                    location=t.get("location"), rel_path=t.get("rel_path"))
            for t in raw.get("textures", [])]
    inp = raw.get("input") or {}
    return Analysis(
        raw=raw, base_dir=Path(base_dir), status=raw.get("status", "failed"),
        input_file=inp.get("file_name", ""), input_format=inp.get("format"),
        blender_version=(raw.get("blender") or {}).get("version", ""),
        totals=totals, uv_groups=groups, uv_map_names=list(uv.get("uv_map_names", [])),
        armatures=arms, textures=texs, materials=list(raw.get("materials", [])),
        warnings=list(raw.get("warnings", [])),
    )
