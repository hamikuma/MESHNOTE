"""Unity AnimationClip (.anim) names, tied to a model only when the clip's bindings prove it.

Unity stores clips next to the model (often inside the .unitypackage).  A clip is listed for a
model only when *every* binding MESHNOTE can check resolves in that model's analysis:

* ``blendShape.<name>`` on ``<path>`` (SkinnedMeshRenderer, classID 137): the mesh at the end of
  the path exists and has a shape key of exactly that name;
* Transform curves (position / rotation / euler / scale): the last path element is a bone of an
  analysed armature or an object of the model;
* ``m_IsActive`` (GameObject, classID 1) and renderer properties (classID 23 / 137): the object exists.

Bindings that cannot be checked (Humanoid muscle curves on the root path, scripts / components that
only exist in Unity) are neither proof nor counter-proof; a clip with no checkable binding is not
listed.  The file name is never used to decide.  Binary-serialised clips are skipped (unreadable).
Nothing is executed; only text is read.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

MAX_CLIP_BYTES = 32 * 1024 * 1024
MAX_CLIPS = 4000
CHECKABLE = {"1", "4", "23", "137"}
TRANSFORM_KEYS = ("m_RotationCurves", "m_CompressedRotationCurves", "m_EulerCurves", "m_PositionCurves",
                  "m_ScaleCurves")
FLOAT_KEYS = ("m_FloatCurves", "m_PPtrCurves")


@dataclass
class Clip:
    name: str
    rel: str  # path inside the input (relative; for the record only)
    bindings: list = field(default_factory=list)  # [(kind, path, attribute, classID)]
    readable: bool = True


def _scalar(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        try:
            return json.loads(v)  # YAML double-quoted escapes (\\uXXXX) are JSON-compatible
        except ValueError:
            return v[1:-1]
    if len(v) >= 2 and v[0] == "'" and v[-1] == "'":
        return v[1:-1].replace("''", "'")
    return v


def parse_clip(data: bytes, rel: str = "") -> Clip | None:
    """AnimationClip from Unity's text serialisation; None if the file is not an AnimationClip."""
    if not data.startswith(b"%YAML"):
        if b"AnimationClip" in data[:4096] or rel.lower().endswith(".anim"):
            return Clip(name="", rel=rel, readable=False)
        return None
    text = data.decode("utf-8", "replace")
    if "\nAnimationClip:" not in text:
        return None
    m = re.search(r"^  m_Name: (.*)$", text, re.M)
    name = _scalar(m.group(1)) if m else ""
    clip = Clip(name=name, rel=rel)
    # top-level sections of the clip are indented by two spaces: "  m_FloatCurves:"
    sec_re = re.compile(r"^  (m_[A-Za-z]+):(.*)$", re.M)
    secs = list(sec_re.finditer(text))
    for i, sm in enumerate(secs):
        key = sm.group(1)
        if key not in TRANSFORM_KEYS + FLOAT_KEYS:
            continue
        if sm.group(2).strip() == "[]":
            continue
        body = text[sm.end():secs[i + 1].start() if i + 1 < len(secs) else len(text)]
        for entry in re.split(r"^  - ", body, flags=re.M)[1:]:
            path = attr = cls = None
            for ln in entry.splitlines():
                mm = re.match(r"^\s{2,4}(path|attribute|classID): ?(.*)$", ln)
                if not mm:
                    continue
                k, v = mm.group(1), _scalar(mm.group(2))
                if k == "path" and path is None:
                    path = v
                elif k == "attribute" and attr is None:
                    attr = v
                elif k == "classID" and cls is None:
                    cls = v
            if path is None:
                continue
            kind = "transform" if key in TRANSFORM_KEYS else "float"
            clip.bindings.append((kind, path, attr or "", cls or ("4" if kind == "transform" else "")))
    return clip


def scan_folder(root: Path, limit: int = MAX_CLIPS) -> list:
    """Every readable .anim under root (rel paths)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() != "meshnote_output"]
        for fn in sorted(filenames):
            if not fn.lower().endswith(".anim"):
                continue
            p = Path(dirpath) / fn
            try:
                if p.is_symlink() or p.stat().st_size > MAX_CLIP_BYTES:
                    continue
                c = parse_clip(p.read_bytes(), p.relative_to(root).as_posix())
            except OSError:
                continue
            if c is not None:
                out.append(c)
            if len(out) >= limit:
                return out
    return out


def _strip(n: str) -> str:
    return re.sub(r"\.\d{3}$", "", n or "")


def model_names(raw: dict) -> dict:
    """Names of the analysed model that clips may bind to (from the worker's analysis.json)."""
    objects, bones, keys = set(), set(), {}
    scope = raw.get("scope") or {}
    custom = scope.get("mode") == "custom"
    def target_name(name):
        return name if custom else _strip(name)

    other = {e.get("name") for e in scope.get("excluded") or [] if e.get("reason") == "user_excluded"}
    for it in raw.get("inventory") or []:  # hidden objects of the same model still exist in Unity
        if not custom and it.get("name") and it.get("name") not in other:
            objects.add(_strip(it["name"]))
    for n in scope.get("objects") or []:
        objects.add(target_name(n))
    for n in scope.get("armatures") or []:
        objects.add(target_name(n))
    for a in (raw.get("rig") or {}).get("armatures") or []:
        for b in a.get("bone_list") or []:
            bones.add(target_name(b.get("name", "")))
    for g in (raw.get("shape_keys") or {}).get("objects") or []:
        names = set(g.get("names") or [])
        if g.get("reference"):
            names.add(g["reference"])
        for o in g.get("objects") or [g.get("mesh")]:
            keys.setdefault(target_name(o or ""), set()).update(names)
    return {"objects": objects, "bones": bones, "keys": keys}


def check_clip(clip: Clip, names: dict) -> tuple:
    """(associated, checked, resolved, reason)."""
    if not clip.readable:
        return False, 0, 0, "binary or unreadable clip"
    checked = resolved = 0
    for kind, path, attr, cls in clip.bindings:
        leaf = path.split("/")[-1] if path else ""
        if not leaf or cls not in CHECKABLE:
            continue  # root / humanoid / Unity-only component: not checkable here
        checked += 1
        if attr.startswith("blendShape."):
            if attr[len("blendShape."):] in names["keys"].get(leaf, ()):
                resolved += 1
        elif kind == "transform":
            if leaf in names["bones"] or leaf in names["objects"]:
                resolved += 1
        elif leaf in names["objects"] or leaf in names["bones"]:
            resolved += 1
    if checked == 0:
        return False, 0, 0, "no binding that can be checked against the model"
    if resolved < checked:
        return False, checked, resolved, "some bindings do not exist in this model"
    return True, checked, resolved, ""


def associate(raw: dict, clips: list) -> dict:
    """Merge the clips proven to belong to this model into raw['animations'] (in place).
    Returns a summary for the log."""
    if not clips:
        return {"listed": 0, "candidates": 0}
    names = model_names(raw)
    an = raw.get("animations")
    if not isinstance(an, dict):  # schema 1.0 worker: nothing measured from the model file itself
        return {"listed": 0, "candidates": len(clips), "skipped": "worker without animation analysis"}
    listed, rejected = [], []
    for c in clips:
        ok, n_chk, n_res, why = check_clip(c, names)
        if ok and c.name:
            listed.append({"name": c.name, "source": "unity_anim", "file": c.rel, "bindings_checked": n_chk})
        else:
            rejected.append({"name": c.name or Path(c.rel).stem, "file": c.rel, "reason": why or "clip has no name",
                             "bindings_checked": n_chk, "bindings_resolved": n_res})
    names_list = list(an.get("names") or [])
    for l_ in sorted(listed, key=lambda e: e["file"].lower()):
        if l_["name"] not in names_list:
            names_list.append(l_["name"])
    an["names"] = names_list
    an.setdefault("clips", [])
    an["clips"] = list(an["clips"]) + listed
    an["unity"] = {"candidates": len(clips), "listed": len(listed), "not_listed": rejected,
                   "rule": "listed only when every checkable binding exists in this model"}
    if an.get("status") == "not_supported" and listed:
        an["status"] = "ok"
    return {"listed": len(listed), "candidates": len(clips)}
