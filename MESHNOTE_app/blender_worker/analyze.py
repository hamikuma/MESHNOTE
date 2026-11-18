"""MESHNOTE Blender worker.

Runs *inside* Blender (``blender --background --factory-startup --disable-autoexec
--python-exit-code 1 --python analyze.py -- --input ... --out ...``).

Design rules (see docs/ARCHITECTURE.md):
  * The input file is opened read-only.  Nothing is ever saved.  In-memory edits
    (rest pose, texture relink, hiding out-of-scope objects) are discarded when
    the process exits.
  * Every number written to analysis.json is measured from Blender data.  When
    something cannot be measured it is written as ``null`` (never 0).
  * Progress is written to stdout as JSON lines prefixed with ``@@MESHNOTE ``.
  * Full local paths are never written to analysis.json; only paths relative to
    the input root folder, or a "outside" marker.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
import traceback

import bpy  # noqa: E402  (only available inside Blender)
import bmesh  # noqa: E402
import mathutils  # noqa: E402
from mathutils.bvhtree import BVHTree  # noqa: E402

try:
    import numpy as np
except Exception:  # pragma: no cover - Blender always ships numpy
    np = None

SCHEMA_VERSION = "1.1"  # 1.1: material_usage, shape_keys, animations (additive)
WORKER_VERSION = "1.2.0"
PREFIX = "@@MESHNOTE "

# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------


def emit(kind: str, **payload):
    payload["type"] = kind
    sys.stdout.write(PREFIX + json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def progress(stage: str, message: str, **extra):
    emit("progress", stage=stage, message=message, **extra)


class Warnings:
    def __init__(self):
        self.items = []

    def add(self, code: str, severity: str = "warn", **params):
        for it in self.items:
            if it["code"] == code and it["params"] == params:
                return
        self.items.append({"code": code, "severity": severity, "params": params})


def bl_version():
    return tuple(bpy.app.version)


def parse_args():
    argv = sys.argv
    argv = argv[argv.index("--") + 1:] if "--" in argv else []
    p = argparse.ArgumentParser(prog="meshnote-worker")
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--root", default=None, help="input root folder (for texture relink & relative paths)")
    p.add_argument("--mode", default="analyze", choices=["analyze", "probe", "inventory"])
    p.add_argument("--scope", default=None, help="JSON file: {\"objects\": [names]}")
    p.add_argument("--camera", default="auto", choices=["auto", "front", "three_quarter", "back", "side"])
    p.add_argument("--main-size", default="1800x1800")
    p.add_argument("--aux-size", default="1000x1300")
    p.add_argument("--rig-size", default="1400x1800")
    p.add_argument("--probe-size", default="384x384")
    p.add_argument("--max-check-faces", type=int, default=2_000_000)
    p.add_argument("--max-wire-edges", type=int, default=1_500_000)
    return p.parse_args(argv)


def wh(s: str):
    w, h = s.lower().split("x")
    return int(w), int(h)


def rel_to_root(path: str, root: str | None):
    if not path:
        return None, "none"
    try:
        ap = os.path.normcase(os.path.realpath(path))
    except Exception:
        return None, "invalid"
    if root:
        rr = os.path.normcase(os.path.realpath(root))
        try:
            common = os.path.commonpath([ap, rr])
        except ValueError:
            common = ""
        if common == rr:
            rel = os.path.relpath(os.path.realpath(path), os.path.realpath(root))
            return rel.replace("\\", "/"), "inside"
    return None, "outside"


# --------------------------------------------------------------------------------------
# loading
# --------------------------------------------------------------------------------------

SUPPORTED = {".blend": "blend", ".fbx": "fbx", ".glb": "gltf", ".gltf": "gltf", ".obj": "obj", ".vrm": "vrm"}


def load_input(path: str, warns: Warnings):
    ext = os.path.splitext(path)[1].lower()
    fmt = SUPPORTED.get(ext)
    if fmt is None:
        raise RuntimeError(f"UNSUPPORTED_FORMAT:{ext}")
    if fmt == "blend":
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if fmt == "fbx":
            res = bpy.ops.import_scene.fbx(filepath=path, use_image_search=False)
        elif fmt == "gltf":
            res = bpy.ops.import_scene.gltf(filepath=path)
        elif fmt == "vrm":
            # VRM 0.x / 1.0 are glTF 2.0 binaries: Blender's own importer reads mesh/UV/skin/armature.
            try:
                res = bpy.ops.import_scene.gltf(filepath=path)
            except RuntimeError:
                tmpdir = os.environ.get("MESHNOTE_TMP") or os.path.dirname(os.path.abspath(sys.argv[-1]))
                res = bpy.ops.import_scene.gltf(filepath=sanitized_glb_copy(path, tmpdir))
                warns.add("VRM_REQUIRED_EXT_IGNORED", "info")
        elif fmt == "obj":
            if bl_version() >= (3, 2, 0):
                res = bpy.ops.wm.obj_import(filepath=path)
            else:  # pragma: no cover
                res = bpy.ops.import_scene.obj(filepath=path)
        if "FINISHED" not in res:
            raise RuntimeError("IMPORT_FAILED")
    return fmt


# --------------------------------------------------------------------------------------
# textures
# --------------------------------------------------------------------------------------

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".tif", ".tiff", ".exr", ".hdr", ".webp", ".psd"}


def index_root_images(root: str | None, limit: int = 20000):
    idx = {}
    if not root or not os.path.isdir(root):
        return idx
    n = 0
    for dp, dns, fns in os.walk(root, followlinks=False):
        # skip symlinked/junction dirs
        dns[:] = [d for d in dns if not os.path.islink(os.path.join(dp, d))]
        for fn in fns:
            if os.path.splitext(fn)[1].lower() in IMAGE_EXT:
                idx.setdefault(fn.lower(), []).append(os.path.join(dp, fn))
                n += 1
                if n > limit:
                    return idx
    return idx


def resolve_textures(root, warns: Warnings):
    """Make sure images resolve inside the input root. Never load images from outside it."""
    idx = index_root_images(root)
    report = {}
    for img in bpy.data.images:
        if img.source not in {"FILE", "SEQUENCE", "TILED"}:
            report[img.name] = {"location": "generated", "status": "found"}
            continue
        if img.packed_file is not None:
            report[img.name] = {"location": "packed", "status": "found"}
            continue
        raw = img.filepath_raw or img.filepath
        abspath = bpy.path.abspath(raw, library=img.library) if raw else ""
        rel, where = rel_to_root(abspath, root) if abspath else (None, "none")
        base = os.path.basename(raw.replace("\\", "/")) if raw else ""
        entry = {"location": where, "file_name": base, "rel_path": rel}
        exists = bool(abspath) and os.path.isfile(abspath)
        if where == "inside" and exists:
            entry["status"] = "found"
        else:
            cands = idx.get(base.lower(), []) if base else []
            if cands:
                cands.sort(key=lambda c: (len(c), c))
                img.filepath = cands[0]
                entry["status"] = "relinked"
                entry["rel_path"] = rel_to_root(cands[0], root)[0]
                entry["location"] = "inside"
            else:
                entry["status"] = "outside_ignored" if (where == "outside" and exists) else "missing"
                # never read from outside of the given folder
                img.filepath = ""
        report[img.name] = entry
    for img in bpy.data.images:
        e = report.get(img.name)
        if e and e.get("status") in ("found", "relinked") and e.get("location") not in ("generated",):
            try:
                img.reload()
            except Exception:
                pass
    return report


def image_size(img):
    try:
        if img.has_data or img.size[0] > 0:
            w, h = img.size[:]
            return (int(w), int(h)) if w and h else (None, None)
        w, h = img.size[:]
        return (int(w), int(h)) if w and h else (None, None)
    except Exception:
        return (None, None)


# --------------------------------------------------------------------------------------
# scope / inventory
# --------------------------------------------------------------------------------------

REFERENCE_PAT = re.compile(r"(^|[_\-. ])(ref|reference|guide|backup|bak|old|proxy|collider|dummy|temp|tmp)([_\-. 0-9]|$)|参考|旧|下書き|ガイド", re.I)


def object_collection_path(obj):
    for c in obj.users_collection:
        return c.name
    return None


def layer_collection_lookup(view_layer):
    out = {}

    def walk(lc):
        out[lc.collection.name] = lc
        for ch in lc.children:
            walk(ch)

    walk(view_layer.layer_collection)
    return out


def build_inventory(scene, view_layer):
    inv = []
    for obj in scene.objects:
        visible = False
        try:
            visible = bool(obj.visible_get(view_layer=view_layer))
        except Exception:
            visible = not obj.hide_get()
        item = {
            "name": obj.name,
            "type": obj.type,
            "collection": object_collection_path(obj),
            "visible": visible,
            "hide_render": bool(obj.hide_render),
            "parent": obj.parent.name if obj.parent else None,
        }
        if obj.type == "MESH":
            me = obj.data
            item["vertices"] = len(me.vertices)
            item["faces"] = len(me.polygons)
        inv.append(item)
    return inv


def default_scope(inventory):
    chosen, excluded = [], {}
    for it in inventory:
        if it["type"] != "MESH":
            continue
        if not it["visible"]:
            excluded[it["name"]] = "hidden"
        elif it["hide_render"]:
            excluded[it["name"]] = "render_disabled"
        elif REFERENCE_PAT.search(it["name"]):
            excluded[it["name"]] = "reference_like_name"
        elif it.get("faces", 0) == 0:
            excluded[it["name"]] = "no_faces"
        else:
            chosen.append(it["name"])
    return chosen, excluded


def related_armatures(mesh_objs):
    arms = []
    for o in mesh_objs:
        for m in o.modifiers:
            if m.type == "ARMATURE" and m.object is not None and m.object.type == "ARMATURE":
                if m.object not in arms:
                    arms.append(m.object)
        p = o.parent
        while p is not None:
            if p.type == "ARMATURE" and p not in arms:
                arms.append(p)
            p = p.parent
    return arms


def apply_scope_visibility(scene, view_layer, mesh_objs, arm_objs):
    keep = set(o.name for o in mesh_objs)
    lcs = layer_collection_lookup(view_layer)
    for obj in scene.objects:
        if obj.name in keep:
            obj.hide_render = False
            obj.hide_viewport = False
            try:
                obj.hide_set(False, view_layer=view_layer)
            except Exception:
                pass
            for c in obj.users_collection:
                c.hide_render = False
                lc = lcs.get(c.name)
                if lc is not None:
                    lc.exclude = False
                    lc.hide_viewport = False
        else:
            obj.hide_render = True
    for a in arm_objs:
        a.data.pose_position = "REST"
    # Workbench samples textures through the *active* UV layer, while materials (and Unity)
    # use the render UV.  Align them in memory so the SHADED view shows the real mapping.
    for o in mesh_objs:
        uvl = o.data.uv_layers
        rend = next((i for i, l in enumerate(uvl) if l.active_render), None)
        if rend is not None and uvl.active_index != rend:
            uvl.active_index = rend


# --------------------------------------------------------------------------------------
# materials actually used / shape key names / animation names (schema 1.1)
# --------------------------------------------------------------------------------------


def material_usage(mesh_objs):
    """Distinct materials that are really assigned to at least one face of the analysed meshes.

    Blender clamps an out-of-range polygon material_index to the last slot, so it is clamped here
    too.  Empty slots, slots no face uses and materials that only exist in bpy.data are not counted.
    Returns None for the whole block only if it cannot be measured."""
    used = {}
    slots_total = 0
    empty_slots = 0
    unused_slots = []
    for o in mesh_objs:
        me = o.data
        slots = [s.material.name if s.material else None for s in o.material_slots]
        slots_total += len(slots)
        empty_slots += sum(1 for n in slots if n is None)
        nf = len(me.polygons)
        if not slots or nf == 0:
            continue
        mi = np.clip(foreach(me.polygons, "material_index", nf, np.int64), 0, len(slots) - 1)
        counts = np.bincount(mi, minlength=len(slots))
        for si, name in enumerate(slots):
            if name is None:
                continue
            if counts[si] > 0:
                u = used.setdefault(name, {"name": name, "objects": [], "faces": 0})
                if o.name not in u["objects"]:
                    u["objects"].append(o.name)
                u["faces"] += int(counts[si])
            else:
                unused_slots.append({"object": o.name, "slot": si, "material": name})
    names = sorted(used, key=lambda n: (-used[n]["faces"], n.lower()))
    return {
        "count": len(names),
        "names": names,
        "slots_total": slots_total,
        "empty_slots": empty_slots,
        "unused_slots": unused_slots,
        "definition": "distinct materials assigned to at least one face of the analysed meshes "
                      "(empty slots, slots no face uses and unused data-blocks are not counted)",
    }


def shape_key_info(mesh_objs):
    """Shape key names per mesh data-block (objects sharing one mesh are listed once).

    The reference (Basis) key is identified by Key.reference_key - not by its name - and is not
    listed.  Names are kept exactly as stored (Unicode, symbols)."""
    by_key = {}
    order = []
    for o in mesh_objs:
        me = o.data
        key = me.shape_keys
        if key is None or len(key.key_blocks) == 0:
            continue
        ident = key.as_pointer()
        if ident in by_key:
            by_key[ident]["objects"].append(o.name)
            continue
        ref = key.reference_key
        ref_name = ref.name if ref is not None else None
        names = [kb.name for kb in key.key_blocks if not (ref is not None and kb.name == ref_name)]
        by_key[ident] = {"mesh": o.name, "data": me.name, "objects": [o.name], "names": names,
                         "reference": ref_name, "relative": bool(key.use_relative)}
        # importers sometimes rename the object ("Body.001" next to an empty "Body") but keep the mesh name
        if re.search(r"\.\d{3}$", o.name) and me.name == _strip_suffix(o.name):
            by_key[ident]["label"] = me.name
        order.append(ident)
    objs = [by_key[i] for i in order if by_key[i]["names"]]
    basis_only = [by_key[i]["mesh"] for i in order if not by_key[i]["names"]]
    return {"status": "ok", "objects": objs, "basis_only": basis_only,
            "total": sum(len(g["names"]) for g in objs)}


def _strip_suffix(name: str) -> str:
    return re.sub(r"\.\d{3}$", "", name or "")


def action_fcurves(action):
    """Every F-Curve of an action, for layered (Blender 4.4+: layers / strips / channel bags) and
    legacy actions (Action.fcurves, removed in 5.0)."""
    out = []
    layers = getattr(action, "layers", None)
    if layers is not None and len(layers):
        for layer in layers:
            for strip in layer.strips:
                for cb in getattr(strip, "channelbags", []):
                    out += list(cb.fcurves)
        return out
    fcs = getattr(action, "fcurves", None)
    if fcs is not None:
        out += list(fcs)
    return out


def action_fcurve_paths(action):
    return [fc.data_path for fc in action_fcurves(action)]


def action_moves(action, eps: float = 1e-5) -> bool:
    """True when at least one channel changes over time (not a constant / baked-static curve)."""
    for fc in action_fcurves(action):
        kp = fc.keyframe_points
        if len(kp) < 2:
            continue
        vals = [k.co[1] for k in kp]
        if max(vals) - min(vals) > eps:
            return True
    return False


def nla_actions(ad):
    """Actions an AnimData uses: the active action and every NLA strip (meta strips included)."""
    out = []
    if ad is None:
        return out
    if ad.action is not None:
        out.append((ad.action, None))

    def walk(strips):
        for st in strips:
            if getattr(st, "action", None) is not None:
                out.append((st.action, st.name))
            if len(getattr(st, "strips", [])):
                walk(st.strips)

    for tr in ad.nla_tracks:
        walk(tr.strips)
    return out


def _scope_ids(mesh_objs, arm_objs):
    ids = []
    for o in list(mesh_objs) + list(arm_objs):
        ids.append(o)
        if o.data is not None:
            ids.append(o.data)
        if o.type == "MESH" and o.data.shape_keys is not None:
            ids.append(o.data.shape_keys)
    return ids


def _blend_animations(mesh_objs, arm_objs):
    """.blend: actions referenced by the analysed objects (active action, NLA strips) plus unassigned
    (fake-user) actions whose channels all resolve to bones / shape keys of exactly the analysed data."""
    ids = _scope_ids(mesh_objs, arm_objs)
    id_ptrs = {i.as_pointer() for i in ids}
    found = {}
    for idb in ids:
        for act, strip in nla_actions(getattr(idb, "animation_data", None)):
            e = found.setdefault(act.name, {"name": act.name, "source": "action", "via": [], "nla_strips": []})
            via = f"{type(idb).__name__}:{idb.name}"
            if via not in e["via"]:
                e["via"].append(via)
            if strip and strip not in e["nla_strips"]:
                e["nla_strips"].append(strip)
    # who uses each action (anything outside the analysed objects means it belongs elsewhere)
    used_outside = set()
    for coll in (bpy.data.objects, bpy.data.meshes, bpy.data.armatures, bpy.data.shape_keys, bpy.data.materials,
                 bpy.data.cameras, bpy.data.lights, bpy.data.scenes, bpy.data.worlds):
        for idb in coll:
            if idb.as_pointer() in id_ptrs:
                continue
            for act, _ in nla_actions(getattr(idb, "animation_data", None)):
                used_outside.add(act.name)
    in_bones = {}
    for a in arm_objs:
        in_bones[a.name] = {b.name for b in a.data.bones}
    out_bones = {o.name: {b.name for b in o.data.bones} for o in bpy.data.objects
                 if o.type == "ARMATURE" and o.name not in in_bones}
    in_keys = {}
    for o in mesh_objs:
        k = o.data.shape_keys
        if k is not None:
            in_keys[o.name] = {kb.name for kb in k.key_blocks}
    out_keys = {k.name: {kb.name for kb in k.key_blocks} for k in bpy.data.shape_keys
                if k.user is None or k.user.name not in {o.data.name for o in mesh_objs}}
    unassociated = []
    for act in bpy.data.actions:
        if act.name in found or act.name in used_outside:
            continue
        bones, keys, other = set(), set(), 0
        for dp in action_fcurve_paths(act):
            m = re.match(r'pose\.bones\["((?:[^"\\]|\\.)*)"\]', dp)
            k = re.match(r'key_blocks\["((?:[^"\\]|\\.)*)"\]', dp)
            if m:
                bones.add(m.group(1).replace('\\"', '"'))
            elif k:
                keys.add(k.group(1).replace('\\"', '"'))
            else:
                other += 1
        if not bones and not keys:
            unassociated.append({"name": act.name, "reason": "no bone or shape key channels"})
            continue
        ok_in = (not bones or any(bones <= s for s in in_bones.values())) and \
                (not keys or any(keys <= s for s in in_keys.values()))
        ok_out = (bones and any(bones <= s for s in out_bones.values())) or \
                 (keys and any(keys <= s for s in out_keys.values()))
        if ok_in and not ok_out:
            found[act.name] = {"name": act.name, "source": "action", "via": [], "nla_strips": [],
                               "association": "channels_match"}
        else:
            unassociated.append({"name": act.name,
                                 "reason": "channels also match objects outside the analysis" if ok_in else
                                 "channels do not match the analysed bones / shape keys"})
    return list(found.values()), unassociated


def _gltf_animations(path, mesh_objs, arm_objs, strict=False):
    """.glb / .gltf / .vrm: animation names from the file itself; an animation is listed when one of its
    channels targets a node that became an analysed object or bone."""
    try:
        if path.lower().endswith(".gltf"):
            with open(path, "r", encoding="utf-8") as f:
                j = json.load(f)
        else:
            j, _ = read_glb_json(path)
        if not isinstance(j, dict):
            return None, [], "unreadable: not a glTF binary"
    except Exception as e:
        return None, [], f"unreadable: {type(e).__name__}"
    anims = j.get("animations") or []
    nodes = j.get("nodes") or []
    meshes = j.get("meshes") or []
    names = set()
    for o in list(mesh_objs) + list(arm_objs):
        names.add(_strip_suffix(o.name))
        if o.data is not None:
            names.add(_strip_suffix(o.data.name))
        if o.type == "ARMATURE":
            names |= {_strip_suffix(b.name) for b in o.data.bones}
    if strict:
        from collections import Counter
        node_counts = Counter(n.get("name") for n in nodes)
        names = {obj.name for obj in list(mesh_objs) + list(arm_objs)}
        names.update(b.name for arm in arm_objs for b in arm.data.bones)
    found, unassoc = [], []
    for i, a in enumerate(anims):
        nm = a.get("name")
        label = nm if nm else f"Animation {i + 1}"
        tgt = [((c.get("target") or {}).get("node")) for c in a.get("channels") or []]
        tnames = set()
        for t in tgt:
            if isinstance(t, int) and 0 <= t < len(nodes):
                nd = nodes[t]
                if strict:
                    name = nd.get("name")
                    if name and node_counts[name] == 1:
                        tnames.add(name)
                    continue
                tnames.add(_strip_suffix(nd.get("name") or ""))
                mi = nd.get("mesh")  # morph-target weights: the importer may name the object after the mesh
                if isinstance(mi, int) and 0 <= mi < len(meshes):
                    tnames.add(_strip_suffix(meshes[mi].get("name") or ""))
        tnames.discard("")
        if tnames & names:
            found.append({"name": label, "source": "gltf_animation", "index": i, **({} if nm else {"unnamed": True})})
        else:
            unassoc.append({"name": label, "reason": "targets no analysed object or bone"})
    return found, unassoc, None


def _fbx_stack_names(path):
    try:
        try:
            from io_scene_fbx import parse_fbx
        except ImportError:  # extension layout (newer Blender)
            import importlib
            parse_fbx = importlib.import_module("bl_ext.system_addons.io_scene_fbx.parse_fbx")
        root, _ = parse_fbx.parse(path)
    except Exception:
        return None
    out = []
    for e in root.elems:
        if e.id == b"Objects":
            for c in e.elems:
                if c.id == b"AnimationStack" and len(c.props) > 1:
                    nm = c.props[1]
                    nm = nm.split(b"\x00\x01")[0] if isinstance(nm, bytes) else str(nm)
                    out.append(nm.decode("utf-8", "replace") if isinstance(nm, bytes) else nm)
    return out


def _fbx_animations(path, mesh_objs, arm_objs):
    """.fbx: Blender's importer makes one action per animated object and take, named '<object>|<take>'.
    A take is listed when one of those actions belongs to an analysed object / its shape keys."""
    ids = [i.name for i in _scope_ids(mesh_objs, arm_objs)]
    stacks = _fbx_stack_names(path)
    found, unassoc = {}, []
    acts = [a.name for a in bpy.data.actions]
    if stacks is None:  # file could not be parsed for take names: fall back to the action names
        for an in acts:
            for idn in ids:
                if an.startswith(idn + "|") and len(an) > len(idn) + 1:
                    take = an[len(idn) + 1:]
                    found.setdefault(take, {"name": take, "source": "fbx_take", "actions": []})["actions"].append(an)
        return list(found.values()), unassoc, "take names from action names"
    idset = set(ids)
    for st in stacks:
        mine, others = [], []
        for an in acts:
            idn = an.split("|", 1)[0]
            if an[len(idn) + 1:] != st and not an[len(idn) + 1:].startswith(st + "|"):
                continue
            (mine if idn in idset else others).append(an)
        if not mine and not others:
            unassoc.append({"name": st, "reason": "no curves imported"})
            continue
        # a take that moves only objects outside the analysis is theirs; a static pose take counts
        moves_mine = any(action_moves(bpy.data.actions[a]) for a in mine)
        moves_other = any(action_moves(bpy.data.actions[a]) for a in others)
        if mine and (moves_mine or not moves_other):
            found[st] = {"name": st, "source": "fbx_take", "actions": sorted(set(mine))}
        else:
            unassoc.append({"name": st, "reason": "animates no analysed object"})
    return list(found.values()), unassoc, None


def animation_info(fmt, path, mesh_objs, arm_objs, strict=False):
    """Names of the animations stored for the analysed objects.  status:
    ok (measured; names may be empty), not_supported (the format has no animation: OBJ),
    unverified (the file has animations that could not be tied to the analysed objects),
    error (could not be read)."""
    if fmt == "obj":
        return {"status": "not_supported", "names": [], "clips": []}
    try:
        note = None
        if fmt in ("gltf", "vrm"):
            clips, unassoc, note = _gltf_animations(path, mesh_objs, arm_objs, strict)
            if clips is None:
                return {"status": "error", "names": [], "clips": [], "note": note}
        elif fmt == "fbx":
            clips, unassoc, note = _fbx_animations(path, mesh_objs, arm_objs)
        else:
            clips, unassoc = _blend_animations(mesh_objs, arm_objs)
        names = []
        for c in clips:
            if c["name"] not in names:
                names.append(c["name"])
        status = "ok"
        if unassoc and any(u["reason"] == "no curves imported" for u in unassoc):
            status = "unverified"
        res = {"status": status, "names": names, "clips": clips, "unassociated": unassoc}
        if note:
            res["note"] = note
        return res
    except Exception as e:
        return {"status": "error", "names": [], "clips": [], "note": f"{type(e).__name__}: {str(e)[:200]}"}


# --------------------------------------------------------------------------------------
# mesh statistics & checks
# --------------------------------------------------------------------------------------


def foreach(coll, attr, n, dtype, width=1):
    arr = np.empty(n * width, dtype=dtype)
    if n:
        coll.foreach_get(attr, arr)
    return arr.reshape(n, width) if width > 1 else arr


def mesh_counts(me):
    nv, ne, nf = len(me.vertices), len(me.edges), len(me.polygons)
    lt = foreach(me.polygons, "loop_total", nf, np.int64)
    tris = int(np.maximum(lt - 2, 0).sum()) if nf else 0
    return {"vertices": nv, "edges": ne, "faces": nf, "triangles": tris}


def mesh_checks(me, scale_diag: float, max_faces: int):
    if len(me.polygons) > max_faces:
        return {"checked": False, "reason": "too_large"}
    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        bm.edges.ensure_lookup_table()
        loose_v = sum(1 for v in bm.verts if not v.link_edges)
        loose_e = sum(1 for e in bm.edges if not e.link_faces)
        nonman = sum(1 for e in bm.edges if len(e.link_faces) > 2)
        boundary = sum(1 for e in bm.edges if len(e.link_faces) == 1)
        flip = sum(1 for e in bm.edges if len(e.link_faces) == 2 and not e.is_contiguous)
        eps = (scale_diag * 1e-6) ** 2 if scale_diag > 0 else 1e-14
        zero = sum(1 for f in bm.faces if f.calc_area() <= eps)
        area = float(sum(f.calc_area() for f in bm.faces))
        return {
            "checked": True,
            "loose_vertices": loose_v,
            "loose_edges": loose_e,
            "non_manifold_edges": nonman,
            "boundary_edges": boundary,
            "inconsistent_normal_edges": flip,
            "zero_area_faces": zero,
            "surface_area_local": area,
        }
    finally:
        bm.free()


# --------------------------------------------------------------------------------------
# UV analysis
# --------------------------------------------------------------------------------------


def uv_array(me, layer):
    n = len(me.loops)
    arr = np.empty(n * 2, dtype=np.float64)
    try:
        attr = me.attributes.get(layer.name)
        if attr is not None and attr.domain == "CORNER" and attr.data_type == "FLOAT2":
            attr.data.foreach_get("vector", arr)
            return arr.reshape(n, 2)
    except Exception:
        pass
    layer.data.foreach_get("uv", arr)
    return arr.reshape(n, 2)


class DSU:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        p = self.p
        while p[a] != a:
            p[a] = p[p[a]]
            a = p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def uv_topology(me, uv, poly_mask=None):
    """Return (island_id_per_poly, boundary_segments, interior_segments, n_islands)."""
    nf = len(me.polygons)
    ls = foreach(me.polygons, "loop_start", nf, np.int64)
    lt = foreach(me.polygons, "loop_total", nf, np.int64)
    lv = foreach(me.loops, "vertex_index", len(me.loops), np.int64)
    q = np.round(uv * 1e5).astype(np.int64)
    keys = np.stack([lv, q[:, 0], q[:, 1]], axis=1)
    _, node = np.unique(keys, axis=0, return_inverse=True)
    node = node.reshape(-1)
    polys = np.arange(nf) if poly_mask is None else np.nonzero(poly_mask)[0]
    dsu = DSU(int(node.max()) + 1 if len(node) else 0)
    edge_count = {}
    for pi in polys:
        s, t = int(ls[pi]), int(lt[pi])
        if t < 2:
            continue
        first = node[s]
        for k in range(t):
            a = node[s + k]
            b = node[s + (k + 1) % t]
            if k:
                dsu.union(first, a)
            key = (a, b) if a < b else (b, a)
            rec = edge_count.get(key)
            if rec is None:
                edge_count[key] = [1, s + k, s + (k + 1) % t]
            else:
                rec[0] += 1
    island_of_poly = {}
    roots = {}
    for pi in polys:
        r = dsu.find(node[int(ls[pi])])
        island_of_poly[int(pi)] = roots.setdefault(r, len(roots))
    bnd, inn = [], []
    for key, (cnt, la, lb) in edge_count.items():
        seg = (uv[la, 0], uv[la, 1], uv[lb, 0], uv[lb, 1])
        (bnd if cnt == 1 else inn).append(seg)
    return island_of_poly, np.array(bnd, dtype=np.float32).reshape(-1, 4), np.array(inn, dtype=np.float32).reshape(-1, 4), len(roots)


def poly_uv_area(me, uv):
    nf = len(me.polygons)
    ls = foreach(me.polygons, "loop_start", nf, np.int64)
    lt = foreach(me.polygons, "loop_total", nf, np.int64)
    if nf == 0:
        return np.zeros(0)
    nxt = np.arange(len(uv)) + 1
    ends = ls + lt
    nxt[ends - 1] = ls  # wrap per polygon
    cross = uv[:, 0] * uv[nxt, 1] - uv[nxt, 0] * uv[:, 1]
    sums = np.add.reduceat(cross, ls) if len(ls) else np.zeros(0)
    return 0.5 * sums


def triangles_uv(me, uv, poly_mask):
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    tl = foreach(me.loop_triangles, "loops", nt, np.int64, 3)
    tp = foreach(me.loop_triangles, "polygon_index", nt, np.int64)
    if poly_mask is not None:
        sel = poly_mask[tp]
        tl = tl[sel]
    return uv[tl].astype(np.float32)  # (T,3,2)


def raster_overlap(tris: np.ndarray, res: int = 512):
    """Coverage-count rasterisation of UV triangles inside the 0..1 tile.

    Returns (overlap_ratio, covered_ratio). Pixel centres are tested with a strict
    inside rule so triangles that only share an edge are not counted as overlap."""
    cov = np.zeros((res, res), dtype=np.uint16)
    raster_overlap.last_mask = None
    if len(tris) == 0:
        return 0.0, 0.0
    t = tris * res
    xs, ys = t[:, :, 0], t[:, :, 1]
    x0 = np.clip(np.floor(xs.min(1)).astype(int), 0, res - 1)
    x1 = np.clip(np.ceil(xs.max(1)).astype(int), 0, res)
    y0 = np.clip(np.floor(ys.min(1)).astype(int), 0, res - 1)
    y1 = np.clip(np.ceil(ys.max(1)).astype(int), 0, res)
    for i in range(len(t)):
        if x1[i] <= x0[i] or y1[i] <= y0[i]:
            continue
        (ax, ay), (bx, by), (cx, cy) = t[i]
        den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0[i], x1[i]) + 0.5, np.arange(y0[i], y1[i]) + 0.5)
        w0 = ((by - cy) * (gx - cx) + (cx - bx) * (gy - cy)) / den
        w1 = ((cy - ay) * (gx - cx) + (ax - cx) * (gy - cy)) / den
        w2 = 1 - w0 - w1
        e = 1e-6
        m = (w0 > e) & (w1 > e) & (w2 > e)
        cov[y0[i]:y1[i], x0[i]:x1[i]] += m.astype(np.uint16)
    covered = cov > 0
    n = int(covered.sum())
    raster_overlap.last_mask = cov > 1
    if n == 0:
        return 0.0, 0.0
    return float((cov > 1).sum()) / n, n / float(res * res)


def analyze_uv_layers(obj, me):
    out = []
    nf = len(me.polygons)
    areas3d = foreach(me.polygons, "area", nf, np.float64)
    for li, layer in enumerate(me.uv_layers):
        uv = uv_array(me, layer)
        finite = bool(np.isfinite(uv).all())
        res = {
            "object": obj.name,
            "name": layer.name,
            "active_render": bool(layer.active_render),
            "finite": finite,
            "loops": int(len(uv)),
        }
        if not finite or nf == 0:
            res.update({"oob_faces": None, "degenerate_faces": None, "udim_tiles": None, "islands": None})
            out.append(res)
            continue
        a = np.abs(poly_uv_area(me, uv))
        res["degenerate_faces"] = int((a < 1e-10).sum())
        ls = foreach(me.polygons, "loop_start", nf, np.int64)
        lo = np.minimum.reduceat(uv, ls, axis=0)
        hi = np.maximum.reduceat(uv, ls, axis=0)
        tol = 1e-4
        oob = (lo < -tol).any(1) | (hi > 1 + tol).any(1)
        res["oob_faces"] = int(oob.sum())
        cen = (lo + hi) / 2
        tu = np.floor(cen[:, 0]).astype(int)
        tv = np.floor(cen[:, 1]).astype(int)
        tiles = sorted(set(int(1001 + u + 10 * v) for u, v in zip(tu, tv) if 0 <= u < 10 and v >= 0))
        res["udim_tiles"] = tiles
        res["outside_udim_range_faces"] = int(sum(1 for u, v in zip(tu, tv) if not (0 <= u < 10 and v >= 0)))
        # texel density spread (relative, informative only)
        valid = (a > 1e-12) & (areas3d > 1e-12)
        if valid.sum() > 8:
            ratio = a[valid] / areas3d[valid]
            med = float(np.median(ratio))
            res["density_extreme_faces"] = int(((ratio > med * 10) | (ratio < med / 10)).sum())
        else:
            res["density_extreme_faces"] = None
        out.append(res)
    return out


def material_poly_mask(me, slot_index):
    nf = len(me.polygons)
    mi = foreach(me.polygons, "material_index", nf, np.int64)
    return mi == slot_index


# --------------------------------------------------------------------------------------
# materials
# --------------------------------------------------------------------------------------


def material_images(mat):
    imgs, base = [], None
    if mat is None or mat.node_tree is None or not getattr(mat, "use_nodes", True):
        return imgs, base

    def walk(tree, depth=0):
        nonlocal base
        if depth > 3:
            return
        for n in tree.nodes:
            if n.type == "TEX_IMAGE" and n.image is not None:
                if n.image not in imgs:
                    imgs.append(n.image)
                for out in n.outputs:
                    for l in out.links:
                        if l.to_node.type == "BSDF_PRINCIPLED" and l.to_socket.name in ("Base Color", "Color"):
                            base = base or n.image
            elif n.type == "GROUP" and n.node_tree is not None:
                walk(n.node_tree, depth + 1)

    walk(mat.node_tree)
    if base is None and imgs:
        base = imgs[0]
    return imgs, base


UV_TEXTURE_MAX = 1024  # longest side of the base-colour preview used behind the UV layout (customise option)


def save_texture_preview(img, path, tex_report, limit=UV_TEXTURE_MAX):
    """Small sRGB RGBA copy (uint8, top row = v 1) of a base-colour image, for the optional
    "UVの奥にテクスチャの色" view. Works on an in-memory copy; the original image is untouched.
    Returns True when written. Never raises (no preview is simply drawn without colour)."""
    if img is None or img.source not in {"FILE", "GENERATED"}:
        return False  # UDIM / movie / sequence: no single image to show
    if (tex_report.get(img.name) or {}).get("status") not in ("found", "relinked"):
        return False
    w, h = image_size(img)
    if not w or not h:
        return False
    s = min(1.0, limit / max(w, h))
    tw, th = max(1, int(round(w * s))), max(1, int(round(h * s)))
    cp = None
    try:
        cp = img.copy()
        if (tw, th) != (w, h):
            cp.scale(tw, th)
        px = np.empty(tw * th * 4, np.float32)
        cp.pixels.foreach_get(px)
        px = px.reshape(th, tw, 4)
        if cp.is_float:  # float buffers are scene-linear: to sRGB for display
            c = np.clip(px[..., :3], 0.0, 1.0)
            px[..., :3] = np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)
        rgba = (np.clip(px, 0.0, 1.0) * 255 + 0.5).astype(np.uint8)[::-1]
        np.savez_compressed(path, rgba=rgba)
        return True
    except Exception:
        return False
    finally:
        if cp is not None:
            try:
                bpy.data.images.remove(cp)
            except Exception:
                pass


def neutralize_missing_images(tex_report):
    """Workbench draws magenta for missing images: detach them in memory only."""
    missing = {n for n, e in tex_report.items() if e.get("status") in ("missing", "outside_ignored")}
    if not missing:
        return 0
    n = 0
    for mat in bpy.data.materials:
        if mat.node_tree is None or not getattr(mat, "use_nodes", True):
            continue
        for node in mat.node_tree.nodes:
            if node.type == "TEX_IMAGE" and node.image is not None and node.image.name in missing:
                node.image = None
                n += 1
    return n


# --------------------------------------------------------------------------------------
# rig
# --------------------------------------------------------------------------------------

CORE_PATTERNS = [
    ("hips", r"hips?|pelvis"),
    ("spine", r"spine|chest|upper_?chest|torso"),
    ("neck", r"neck"),
    ("head", r"^head$|[._ ]head$|^head[._ ]"),
    ("shoulder", r"shoulder|clavicle"),
    ("lower_arm", r"lower_?arm|fore_?arm|elbow"),
    ("upper_arm", r"upper_?arm|^arm[._ ]?(l|r)?$|^(l|r)[._ ]?arm$|[._ ]arm[._ ](l|r)$"),
    ("hand", r"^hand|[._ ]hand|wrist"),
    ("upper_leg", r"upper_?leg|thigh"),
    ("lower_leg", r"lower_?leg|knee|shin|calf"),
    ("foot", r"foot|ankle"),
    ("toe", r"toe"),
    ("finger", r"thumb|index|middle|^ring|[._ ]ring|little|pinky|finger"),
    ("eye", r"^eye|[._ ]eye"),
]
SECONDARY_PATTERNS = r"hair|skirt|tail|ear|breast|bust|ribbon|hood|sleeve|cloth|phys|bone_?\d|acc|item|tip|end$"


def classify_bone(name: str):
    n = name.lower()
    if re.search(SECONDARY_PATTERNS, n) and not re.search(r"upper_?arm|lower_?arm", n):
        # e.g. "Hair_Front" ; but keep humanoid names that just contain 'ear' (e.g. 'forearm')
        if not re.search(r"forearm|shoulder", n):
            return None
    for key, pat in CORE_PATTERNS:
        if re.search(pat, n):
            return key
    return None


def analyze_armature(arm_obj, cam, scene, mesh_objs, res, class_override=None, humanoid_names=None):
    from bpy_extras.object_utils import world_to_camera_view

    bones = arm_obj.data.bones
    names = [b.name for b in bones]
    index = {n: i for i, n in enumerate(names)}
    mw = arm_obj.matrix_world
    out_bones = []
    depth_max = 0
    for b in bones:
        d, p = 0, b.parent
        while p is not None:
            d += 1
            p = p.parent
        depth_max = max(depth_max, d)
        h = mw @ b.head_local
        t = mw @ b.tail_local
        h2 = world_to_camera_view(scene, cam, h)
        t2 = world_to_camera_view(scene, cam, t)
        out_bones.append({
            "name": b.name,
            "parent": index.get(b.parent.name) if b.parent else None,
            "deform": bool(b.use_deform),
            "class": (class_override or {}).get(b.name) or classify_bone(b.name),
            "depth": d,
            "head_2d": [round(h2.x, 5), round(1 - h2.y, 5)],
            "tail_2d": [round(t2.x, 5), round(1 - t2.y, 5)],
            "head_3d": [round(h.x, 5), round(h.y, 5), round(h.z, 5)],
            "connected": bool(b.use_connect),
            "humanoid": (humanoid_names or {}).get(b.name),
        })
    roots = [b.name for b in bones if b.parent is None]
    core = {}
    for ob in out_bones:
        if ob["class"]:
            core.setdefault(ob["class"], 0)
            core[ob["class"]] += 1
    # humanoid when the main chain exists
    humanoid = all(k in core for k in ("hips", "spine", "head", "upper_arm", "upper_leg"))
    # chains = children of root... count leaf chains for secondary bones
    child_count = [0] * len(bones)
    for ob in out_bones:
        if ob["parent"] is not None:
            child_count[ob["parent"]] += 1
    leaves = sum(1 for c in child_count if c == 0)
    return {
        "name": arm_obj.name,
        "bones": len(bones),
        "deform_bones": sum(1 for b in bones if b.use_deform),
        "roots": roots,
        "max_depth": depth_max,
        "leaf_bones": leaves,
        "humanoid_like": humanoid,
        "core_groups": core,
        "core_bones": sum(1 for b in out_bones if b["class"]),
        "secondary_bones": sum(1 for b in out_bones if not b["class"]),
        "bone_list": out_bones,
    }


def weight_stats(mesh_objs, arm_objs):
    deform_names = set()
    for a in arm_objs:
        deform_names.update(b.name for b in a.data.bones if b.use_deform)
    total_v = 0
    weighted = 0
    groups_total = 0
    per_obj = []
    for o in mesh_objs:
        me = o.data
        groups_total += len(o.vertex_groups)
        valid = {g.index for g in o.vertex_groups if g.name in deform_names}
        cnt = 0
        if valid:
            for v in me.vertices:
                for g in v.groups:
                    if g.group in valid and g.weight > 0.0:
                        cnt += 1
                        break
        total_v += len(me.vertices)
        weighted += cnt
        per_obj.append({"object": o.name, "weighted_vertices": cnt, "vertices": len(me.vertices)})
    return {
        "weighted_vertices": weighted if arm_objs else None,
        "total_vertices": total_v,
        "weighted_ratio": (weighted / total_v) if (arm_objs and total_v) else None,
        "vertex_groups_total": groups_total,
        "per_object": per_obj,
    }


# --------------------------------------------------------------------------------------
# camera / views
# --------------------------------------------------------------------------------------


def forward_vector(arm_objs):
    """Front direction used for every model (no shape/name guessing: works for any object).

    Blender's convention is that assets face -Y; the three-quarter view is a fixed orthographic
    rotation of it, framed on the whole bounding box."""
    return mathutils.Vector((0.0, -1.0, 0.0)), "blender_convention_-Y"


def view_direction(fwd, view):
    # direction from model towards camera
    az = {"front": 0.0, "three_quarter": 32.0, "back": 180.0, "side": 90.0}[view]
    elev = {"front": 4.0, "three_quarter": 10.0, "back": 4.0, "side": 4.0}[view]
    rot = mathutils.Matrix.Rotation(math.radians(az), 3, "Z")
    d = rot @ fwd
    d.z = 0
    d.normalize()
    e = math.radians(elev)
    return mathutils.Vector((d.x * math.cos(e), d.y * math.cos(e), math.sin(e))).normalized()


def eval_world_points(mesh_objs, depsgraph):
    pts = []
    for o in mesh_objs:
        oe = o.evaluated_get(depsgraph)
        me = oe.to_mesh()
        try:
            n = len(me.vertices)
            if n:
                co = foreach(me.vertices, "co", n, np.float64, 3)
                m = np.array(oe.matrix_world)
                w = co @ m[:3, :3].T + m[:3, 3]
                pts.append(w)
        finally:
            oe.to_mesh_clear()
    return np.concatenate(pts) if pts else np.zeros((0, 3))


def setup_camera(scene, pts, direction, size, margin=1.08):
    cam_data = bpy.data.cameras.get("MESHNOTE_CAM") or bpy.data.cameras.new("MESHNOTE_CAM")
    cam = bpy.data.objects.get("MESHNOTE_CAM") or bpy.data.objects.new("MESHNOTE_CAM", cam_data)
    if cam.name not in scene.collection.objects:
        scene.collection.objects.link(cam)
    cam_data.type = "ORTHO"
    q = (-direction).to_track_quat("-Z", "Y")
    rot = q.to_matrix()
    right = rot @ mathutils.Vector((1, 0, 0))
    up = rot @ mathutils.Vector((0, 1, 0))
    R = np.array([right[:], up[:], direction[:]])
    proj = pts @ R.T
    lo, hi = proj.min(0), proj.max(0)
    cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
    w, h = hi[0] - lo[0], hi[1] - lo[1]
    W, H = size
    # Blender's ortho_scale spans the larger render dimension (sensor fit AUTO)
    if W >= H:
        scale = max(w, h * W / H) * margin
    else:
        scale = max(h, w * H / W) * margin
    cam_data.ortho_scale = max(scale, 1e-4)
    center = mathutils.Vector(right) * cx + mathutils.Vector(up) * cy
    depth = hi[2] - lo[2]
    dist = float(hi[2]) + max(depth, w, h) + 1.0
    cam.location = center + direction * dist
    cam.rotation_euler = q.to_euler()
    cam_data.clip_start = 0.001
    cam_data.clip_end = dist + depth + max(w, h) * 2 + 10
    scene.camera = cam
    scene.render.resolution_x = W
    scene.render.resolution_y = H
    scene.render.resolution_percentage = 100
    return cam


def setup_workbench(scene):
    r = scene.render
    r.engine = "BLENDER_WORKBENCH"
    r.film_transparent = True
    r.use_freestyle = False
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    r.image_settings.color_depth = "8"
    try:
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"
        scene.view_settings.exposure = 0
        scene.view_settings.gamma = 1
    except Exception:
        pass
    scene.display.render_aa = "16"
    sh = scene.display.shading
    sh.show_specular_highlight = False
    sh.show_shadows = False
    sh.show_backface_culling = False
    sh.show_xray = False
    return sh


def render_to(scene, path):
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return path


def render_pair(scene, name, outdir, want_shaded=True, clay_color=(0.86, 0.86, 0.85)):
    sh = scene.display.shading
    files = {}
    # clay (studio)
    sh.light = "STUDIO"
    sh.color_type = "SINGLE"
    sh.single_color = clay_color
    sh.show_cavity = True
    sh.cavity_type = "WORLD"
    try:
        sh.cavity_ridge_factor = 0.6
        sh.cavity_valley_factor = 0.8
    except Exception:
        pass
    clay = os.path.join(outdir, f"{name}_clay.png")
    render_to(scene, clay)
    files["clay"] = os.path.basename(clay)
    if want_shaded:
        sh.light = "FLAT"
        sh.color_type = "TEXTURE"
        sh.show_cavity = False
        flat = os.path.join(outdir, f"{name}_flat.png")
        render_to(scene, flat)
        shaded = os.path.join(outdir, f"{name}_shaded.png")
        combine_shaded(flat, clay, shaded)
        files["shaded"] = os.path.basename(shaded)
        files["flat"] = os.path.basename(flat)
    return files


def load_png(path):
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    return px.reshape(h, w, 4), img


def combine_shaded(flat_path, clay_path, out_path):
    """Texture colours (flat) modulated by soft studio light from the clay pass."""
    a = bpy.data.images.load(flat_path, check_existing=False)
    b = bpy.data.images.load(clay_path, check_existing=False)
    w, h = a.size
    fa = np.empty(w * h * 4, dtype=np.float32)
    fb = np.empty(w * h * 4, dtype=np.float32)
    a.pixels.foreach_get(fa)
    b.pixels.foreach_get(fb)
    fa = fa.reshape(-1, 4)
    fb = fb.reshape(-1, 4)
    lum = fb[:, 0] * 0.2126 + fb[:, 1] * 0.7152 + fb[:, 2] * 0.0722
    mask = fb[:, 3] > 0.5
    ref = float(np.percentile(lum[mask], 92)) if mask.any() else 1.0
    light = np.clip(lum / max(ref, 1e-3), 0, 1.15)
    k = 0.42
    f = (1 - k) + k * light
    out = fa.copy()
    out[:, :3] = np.clip(fa[:, :3] * f[:, None], 0, 1)
    o = bpy.data.images.new("MN_tmp", w, h, alpha=True)
    o.pixels.foreach_set(out.reshape(-1))
    o.filepath_raw = out_path
    o.file_format = "PNG"
    o.save()
    for im in (a, b, o):
        bpy.data.images.remove(im)


def wire_edges(scene, cam, mesh_objs, depsgraph, max_edges, diag):
    """Visible edges of the evaluated meshes, projected into the camera frame [0..1]."""
    from bpy_extras.object_utils import world_to_camera_view  # noqa: F401

    all_v, all_p, edges = [], [], []
    off = 0
    for o in mesh_objs:
        oe = o.evaluated_get(depsgraph)
        me = oe.to_mesh()
        try:
            n = len(me.vertices)
            co = foreach(me.vertices, "co", n, np.float64, 3)
            m = np.array(oe.matrix_world)
            w = co @ m[:3, :3].T + m[:3, 3]
            all_v.append(w)
            ne = len(me.edges)
            ev = foreach(me.edges, "vertices", ne, np.int64, 2)
            edges.append(ev + off)
            nf = len(me.polygons)
            ls = foreach(me.polygons, "loop_start", nf, np.int64)
            lt = foreach(me.polygons, "loop_total", nf, np.int64)
            lv = foreach(me.loops, "vertex_index", len(me.loops), np.int64)
            for s, t in zip(ls.tolist(), lt.tolist()):
                all_p.append([int(x) + off for x in lv[s:s + t]])
            off += n
        finally:
            oe.to_mesh_clear()
    if not all_v:
        return np.zeros((0, 4), np.float32), 0, 0
    V = np.concatenate(all_v)
    E = np.concatenate(edges) if edges else np.zeros((0, 2), np.int64)
    total = int(len(E))
    if total > max_edges:
        return None, total, 0
    bvh = BVHTree.FromPolygons([tuple(v) for v in V.tolist()], all_p, all_triangles=False, epsilon=0.0)
    cmw = cam.matrix_world
    view = -(cmw.to_3x3() @ mathutils.Vector((0, 0, -1)))  # towards camera
    view.normalize()
    eps = max(diag * 6e-4, 1e-5)
    far = diag * 4 + 10
    # projection (ortho): use camera axes
    rot = np.array(cmw.to_3x3())
    right, up = rot[:, 0], rot[:, 1]
    loc = np.array(cmw.translation)
    sc = scene.camera.data.ortho_scale
    W, H = scene.render.resolution_x, scene.render.resolution_y
    if W >= H:
        sx, sy = sc, sc * H / W
    else:
        sx, sy = sc * W / H, sc
    rel = V - loc
    px = (rel @ right) / sx + 0.5
    py = 0.5 - (rel @ up) / sy
    P = np.stack([px, py], 1)
    vt = (view.x, view.y, view.z)
    samples = (0.17, 0.5, 0.83)
    segs = []
    ray = bvh.ray_cast
    Vec = mathutils.Vector
    for a, b in E.tolist():
        pa, pb = V[a], V[b]
        vis = []
        for s in samples:
            p = pa + (pb - pa) * s
            org = Vec((p[0] + vt[0] * eps, p[1] + vt[1] * eps, p[2] + vt[2] * eps))
            hit = ray(org, view, far)[0]
            vis.append(hit is None)
        if all(vis):
            segs.append((P[a][0], P[a][1], P[b][0], P[b][1]))
        elif any(vis):
            cuts = (0.0, 1 / 3, 2 / 3, 1.0)
            for k, v in enumerate(vis):
                if v:
                    q0 = P[a] + (P[b] - P[a]) * cuts[k]
                    q1 = P[a] + (P[b] - P[a]) * cuts[k + 1]
                    segs.append((q0[0], q0[1], q1[0], q1[1]))
    arr = np.array(segs, dtype=np.float32).reshape(-1, 4)
    return arr, total, int(len(arr))


# --------------------------------------------------------------------------------------
# v2: VRM (glTF 2.0 container) — parsed with our own reader, imported with Blender's glTF importer
# --------------------------------------------------------------------------------------

VRM_CLASS = {
    "hips": "hips", "spine": "spine", "chest": "spine", "upperChest": "spine", "neck": "neck", "head": "head",
    "jaw": "head", "leftEye": "eye", "rightEye": "eye",
    "leftShoulder": "shoulder", "rightShoulder": "shoulder", "leftUpperArm": "upper_arm", "rightUpperArm": "upper_arm",
    "leftLowerArm": "lower_arm", "rightLowerArm": "lower_arm", "leftHand": "hand", "rightHand": "hand",
    "leftUpperLeg": "upper_leg", "rightUpperLeg": "upper_leg", "leftLowerLeg": "lower_leg", "rightLowerLeg": "lower_leg",
    "leftFoot": "foot", "rightFoot": "foot", "leftToes": "toe", "rightToes": "toe",
}


def read_glb_json(path):
    import struct
    with open(path, "rb") as f:
        head = f.read(12)
        if len(head) < 12 or head[:4] != b"glTF":
            return None, None
        ln, typ = struct.unpack("<I4s", f.read(8))
        if typ != b"JSON":
            return None, None
        raw = f.read(ln)
        rest = f.read()
    return json.loads(raw.decode("utf-8")), rest


def parse_vrm(path):
    """Return {'spec': '0.x'|'1.0'|None, 'humanoid': {humanBone: nodeName}, 'meta': {...}} without third-party code."""
    try:
        gj, _ = read_glb_json(path)
    except Exception:
        return {"spec": None, "error": "unreadable"}
    if gj is None:
        return {"spec": None, "error": "not_glb"}
    nodes = gj.get("nodes", [])
    ext = gj.get("extensions", {}) or {}
    out = {"spec": None, "humanoid": {}, "meta": {}, "extensions_required": gj.get("extensionsRequired", [])}
    if "VRMC_vrm" in ext:
        v = ext["VRMC_vrm"]
        out["spec"] = "1.0"
        for key, b in (v.get("humanoid", {}).get("humanBones", {}) or {}).items():
            idx = b.get("node")
            if isinstance(idx, int) and idx < len(nodes):
                out["humanoid"][key] = nodes[idx].get("name", f"node{idx}")
        m = v.get("meta", {}) or {}
        out["meta"] = {"name": m.get("name"), "version": m.get("version"), "authors": m.get("authors"),
                       "license": m.get("licenseUrl")}
    elif "VRM" in ext:
        v = ext["VRM"]
        out["spec"] = "0.x"
        for b in (v.get("humanoid", {}).get("humanBones", []) or []):
            idx = b.get("node")
            if isinstance(idx, int) and idx < len(nodes):
                out["humanoid"][b.get("bone")] = nodes[idx].get("name", f"node{idx}")
        m = v.get("meta", {}) or {}
        out["meta"] = {"name": m.get("title"), "version": m.get("version"), "authors": [m.get("author")] if m.get("author") else [],
                       "license": m.get("licenseName")}
    return out


def sanitized_glb_copy(path, out_dir):
    """Copy with 'extensionsRequired' removed (temp dir only) when the importer refuses unknown required extensions."""
    import struct
    gj, rest = read_glb_json(path)
    gj.pop("extensionsRequired", None)
    js = json.dumps(gj, separators=(",", ":")).encode("utf-8")
    js += b" " * ((4 - len(js) % 4) % 4)
    body = struct.pack("<I4s", len(js), b"JSON") + js + rest
    dst = os.path.join(out_dir, "_vrm_import_copy.glb")
    with open(dst, "wb") as f:
        f.write(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)
    return dst


def vrm_bone_classes(vrm_info):
    out = {}
    for key, name in (vrm_info or {}).get("humanoid", {}).items():
        if key in VRM_CLASS:
            out[name] = VRM_CLASS[key]
        elif key and any(f in key for f in ("Thumb", "Index", "Middle", "Ring", "Little")):
            out[name] = "finger"
    return out


# --------------------------------------------------------------------------------------
# v2: wireframe visibility for several views (BVH built once)
# --------------------------------------------------------------------------------------


class WireScene:
    def __init__(self, mesh_objs, depsgraph, max_edges):
        all_v, polys, edges, off = [], [], [], 0
        quads = tris = ngons = 0
        for o in mesh_objs:
            oe = o.evaluated_get(depsgraph)
            me = oe.to_mesh()
            try:
                n = len(me.vertices)
                co = foreach(me.vertices, "co", n, np.float64, 3)
                m = np.array(oe.matrix_world)
                all_v.append(co @ m[:3, :3].T + m[:3, 3])
                ne = len(me.edges)
                edges.append(foreach(me.edges, "vertices", ne, np.int64, 2) + off)
                nf = len(me.polygons)
                ls = foreach(me.polygons, "loop_start", nf, np.int64)
                lt = foreach(me.polygons, "loop_total", nf, np.int64)
                lv = foreach(me.loops, "vertex_index", len(me.loops), np.int64)
                for s, t in zip(ls.tolist(), lt.tolist()):
                    polys.append([int(x) + off for x in lv[s:s + t]])
                off += n
            finally:
                oe.to_mesh_clear()
        self.V = np.concatenate(all_v) if all_v else np.zeros((0, 3))
        self.E = np.concatenate(edges) if edges else np.zeros((0, 2), np.int64)
        self.total = int(len(self.E))
        self.too_dense = self.total > max_edges
        self.bvh = None
        if len(self.V) and not self.too_dense:
            self.bvh = BVHTree.FromPolygons([tuple(v) for v in self.V.tolist()], polys, all_triangles=False, epsilon=0.0)

    def project(self, scene, cam):
        cmw = cam.matrix_world
        rot = np.array(cmw.to_3x3())
        right, up = rot[:, 0], rot[:, 1]
        loc = np.array(cmw.translation)
        sc = cam.data.ortho_scale
        W, H = scene.render.resolution_x, scene.render.resolution_y
        sx, sy = (sc, sc * H / W) if W >= H else (sc * W / H, sc)
        rel = self.V - loc
        return np.stack([(rel @ right) / sx + 0.5, 0.5 - (rel @ up) / sy], 1)

    def visible_segments(self, scene, cam, diag, clip=None):
        if self.bvh is None:
            return None
        view = -(cam.matrix_world.to_3x3() @ mathutils.Vector((0, 0, -1)))
        view.normalize()
        P = self.project(scene, cam)
        eps = max(diag * 6e-4, 1e-5)
        far = diag * 4 + 10
        V, E = self.V, self.E
        if clip is not None:  # only edges touching the frame (+ margin)
            pa, pb = P[E[:, 0]], P[E[:, 1]]
            lo = np.minimum(pa, pb)
            hi = np.maximum(pa, pb)
            keep = (hi[:, 0] > -0.05) & (lo[:, 0] < 1.05) & (hi[:, 1] > -0.05) & (lo[:, 1] < 1.05)
            E = E[keep]
        vt = (view.x, view.y, view.z)
        ray = self.bvh.ray_cast
        Vec = mathutils.Vector
        segs = []
        cuts = (0.0, 1 / 3, 2 / 3, 1.0)
        for a, b in E.tolist():
            pa, pb = V[a], V[b]
            vis = []
            for s in (0.17, 0.5, 0.83):
                p = pa + (pb - pa) * s
                vis.append(ray(Vec((p[0] + vt[0] * eps, p[1] + vt[1] * eps, p[2] + vt[2] * eps)), view, far)[0] is None)
            if all(vis):
                segs.append((P[a][0], P[a][1], P[b][0], P[b][1]))
            elif any(vis):
                for k, v in enumerate(vis):
                    if v:
                        q0 = P[a] + (P[b] - P[a]) * cuts[k]
                        q1 = P[a] + (P[b] - P[a]) * cuts[k + 1]
                        segs.append((q0[0], q0[1], q1[0], q1[1]))
        return np.array(segs, dtype=np.float32).reshape(-1, 4)


def camera_axes(direction):
    q = (-direction).to_track_quat("-Z", "Y")
    rot = q.to_matrix()
    return q, rot @ mathutils.Vector((1, 0, 0)), rot @ mathutils.Vector((0, 1, 0))


def setup_camera_region(scene, pts, direction, center, ortho, size):
    """Ortho camera looking along -direction, centred on `center`, spanning `ortho` (larger render side)."""
    cam = setup_camera(scene, pts, direction, size)  # creates/positions with correct clipping
    q, right, up = camera_axes(direction)
    R = np.array([right[:], up[:], direction[:]])
    proj = pts @ R.T
    depth_hi = float(proj[:, 2].max())
    c = mathutils.Vector(center)
    c_on_plane = c - direction * (c.dot(direction))
    span = float(np.ptp(proj[:, 2])) + 1.0
    cam.location = c_on_plane + direction * (depth_hi + span)
    cam.data.ortho_scale = max(ortho, 1e-4)
    return cam


def frame_in_view(scene, cam_main, cam_sub):
    """Rectangle (u0,v0,u1,v1) of cam_sub's frame in cam_main's normalized image coords (same direction)."""
    W, H = scene.render.resolution_x, scene.render.resolution_y
    return None  # filled by caller with explicit sizes


def project_point(cam, size, p):
    W, H = size
    cmw = cam.matrix_world
    rot = np.array(cmw.to_3x3())
    sc = cam.data.ortho_scale
    sx, sy = (sc, sc * H / W) if W >= H else (sc * W / H, sc)
    rel = np.array(p) - np.array(cmw.translation)
    return float(rel @ rot[:, 0] / sx + 0.5), float(0.5 - rel @ rot[:, 1] / sy)


def densest_window(segs, frac=0.32):
    if segs is None or len(segs) < 50:
        return None
    mid = np.stack([(segs[:, 0] + segs[:, 2]) / 2, (segs[:, 1] + segs[:, 3]) / 2], 1)
    n = 24
    h, _, _ = np.histogram2d(mid[:, 1], mid[:, 0], bins=n, range=[[0, 1], [0, 1]])
    k = max(int(n * frac), 2)
    best, pos = -1, None
    for i in range(0, n - k + 1):
        for j in range(0, n - k + 1):
            s = h[i:i + k, j:j + k].sum()
            if s > best:
                best, pos = s, (i, j)
    if best <= 0 or best > 0.8 * len(segs):
        return None
    i, j = pos
    return ((j + k / 2) / n, (i + k / 2) / n, k / n)  # u, v, size (normalized)


REGION_ORDER = ["head", "torso", "arm_L", "arm_R", "leg_L", "leg_R", "other"]
REGION_COLORS = {
    "head": (0.86, 0.55, 0.42), "torso": (0.42, 0.56, 0.72), "arm_L": (0.47, 0.70, 0.58), "arm_R": (0.70, 0.78, 0.43),
    "leg_L": (0.62, 0.50, 0.75), "leg_R": (0.86, 0.68, 0.40), "other": (0.62, 0.64, 0.67),
}
UNWEIGHTED = (0.93, 0.93, 0.93)


def bone_region(cls, x_rel, parent_region=None):
    if cls in ("head", "neck", "eye"):
        return "head"
    if cls in ("hips", "spine"):
        return "torso"
    side = "L" if x_rel > 0 else "R"
    if cls in ("shoulder", "upper_arm", "lower_arm", "hand", "finger"):
        return "arm_" + side
    if cls in ("upper_leg", "lower_leg", "foot", "toe"):
        return "leg_" + side
    return "other"


def skin_binding(mesh_objs, arm_objs, class_override):
    """Colour each vertex by the body region of its dominant deform bone (in memory only)."""
    regions = {}
    for a in arm_objs:
        mw = a.matrix_world
        root_x = (mw @ a.data.bones[0].head_local).x if len(a.data.bones) else 0.0
        hips = [b for b in a.data.bones if (class_override.get(b.name) or classify_bone(b.name)) == "hips"]
        if hips:
            root_x = (mw @ hips[0].head_local).x
        for b in a.data.bones:
            if not b.use_deform:
                continue
            cls = class_override.get(b.name) or classify_bone(b.name)
            regions[b.name] = bone_region(cls, (mw @ b.head_local).x - root_x)
    counts = {r: 0 for r in REGION_ORDER}
    unweighted = 0
    for o in mesh_objs:
        me = o.data
        gname = {g.index: g.name for g in o.vertex_groups}
        cols = np.empty((len(me.vertices), 4), np.float32)
        for v in me.vertices:
            best, bw = None, 0.0
            for g in v.groups:
                nm = gname.get(g.group)
                if nm in regions and g.weight > bw:
                    best, bw = nm, g.weight
            if best is None:
                c = UNWEIGHTED
                unweighted += 1
            else:
                r = regions[best]
                counts[r] += 1
                c = REGION_COLORS[r]
            cols[v.index] = (c[0], c[1], c[2], 1.0)
        attr = me.color_attributes.get("MN_SKIN") or me.color_attributes.new("MN_SKIN", "FLOAT_COLOR", "POINT")
        attr.data.foreach_set("color", cols.reshape(-1))
        try:
            me.color_attributes.active_color = attr
            me.color_attributes.render_color_index = me.color_attributes.find("MN_SKIN")
        except Exception:
            pass
    return {"regions": {r: counts[r] for r in REGION_ORDER if counts[r]}, "unweighted_vertices": unweighted,
            "colors": {r: list(REGION_COLORS[r]) for r in REGION_ORDER}}


def render_clay(scene, name, outdir, clay_color=(0.88, 0.88, 0.87)):
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = "SINGLE"
    sh.single_color = clay_color
    sh.show_cavity = True
    sh.cavity_type = "WORLD"
    p = os.path.join(outdir, f"{name}_clay.png")
    render_to(scene, p)
    return os.path.basename(p)


def render_vertex_colors(scene, name, outdir):
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = "VERTEX"
    sh.show_cavity = False
    p = os.path.join(outdir, f"{name}_skin.png")
    render_to(scene, p)
    return os.path.basename(p)


def face_composition(mesh_objs):
    tri = quad = ngon = 0
    for o in mesh_objs:
        me = o.data
        lt = foreach(me.polygons, "loop_total", len(me.polygons), np.int64)
        tri += int((lt == 3).sum())
        quad += int((lt == 4).sum())
        ngon += int((lt > 4).sum())
    return {"tris": tri, "quads": quad, "ngons": ngon}


# --------------------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------------------


OBJECT_COLORS = [(126, 178, 221), (240, 160, 120), (140, 200, 160), (200, 160, 220), (236, 200, 110), (120, 196, 200),
                 (230, 140, 170), (170, 180, 120), (150, 150, 230), (210, 170, 140)]


def object_hierarchy(scene, mesh_objs, arm_objs, ws):
    """Real parent/child tree of the analysed objects (+ their ancestors), and skinning references.

    Parenting (obj.parent) and skinning (Armature modifier) are recorded separately."""
    weighted = {r["object"]: r for r in ws.get("per_object", [])}
    keep = set()
    for o in list(mesh_objs) + list(arm_objs):
        p = o
        while p is not None:
            keep.add(p.name)
            p = p.parent
    nodes = []
    for o in scene.objects:
        if o.name not in keep:
            continue
        n = {
            "name": o.name,
            "type": o.type,
            "parent": o.parent.name if o.parent and o.parent.name in keep else None,
            "parent_type": o.parent_type if o.parent else None,
            "parent_bone": (o.parent_bone or None) if o.parent_type == "BONE" else None,
            "analysed": o in mesh_objs or o in arm_objs,
        }
        if o.type == "MESH":
            me = o.data
            n["triangles"] = int(sum(len(p_.vertices) - 2 for p_ in me.polygons))
            n["vertices"] = len(me.vertices)
            n["skin_armatures"] = [m.object.name for m in o.modifiers
                                   if m.type == "ARMATURE" and m.object is not None and m.object.type == "ARMATURE"]
            w = weighted.get(o.name)
            n["weighted_vertices"] = w["weighted_vertices"] if (w and arm_objs) else None
            n["vertex_groups"] = len(o.vertex_groups)
            n["shared_data_users"] = int(me.users)
        elif o.type == "ARMATURE":
            n["bones"] = len(o.data.bones)
            n["deform_bones"] = sum(1 for b in o.data.bones if b.use_deform)
        if o.instance_type == "COLLECTION" and o.instance_collection is not None:
            n["instances_collection"] = o.instance_collection.name
        nodes.append(n)
    return {"nodes": nodes, "relation_note": "parent = object parenting; skin_armatures = Armature modifier targets"}


def model_groups(mesh_objs, arm_objs):
    """Independent rigged groups inside one file (an armature + the meshes skinned/parented to it).

    Only reports a split when it is unambiguous: every rigged mesh belongs to exactly one armature."""
    owner = {}
    ambiguous = []
    for o in mesh_objs:
        arms = set()
        for m in o.modifiers:
            if m.type == "ARMATURE" and m.object is not None and m.object.type == "ARMATURE":
                arms.add(m.object.name)
        p = o.parent
        while p is not None:
            if p.type == "ARMATURE":
                arms.add(p.name)
            p = p.parent
        if len(arms) == 1:
            owner[o.name] = next(iter(arms))
        elif len(arms) > 1:
            ambiguous.append(o.name)
    groups = {}
    for m, a in owner.items():
        groups.setdefault(a, []).append(m)
    unrigged = [o.name for o in mesh_objs if o.name not in owner and o.name not in ambiguous]
    separable = len(groups) >= 2 and not ambiguous
    return {
        "armature_groups": [{"armature": a, "objects": sorted(ms)} for a, ms in sorted(groups.items())],
        "unrigged_objects": unrigged,
        "ambiguous_objects": ambiguous,
        "separable": separable,
        "decision": ("split_by_armature" if separable else
                     ("whole_scene_ambiguous" if ambiguous else "whole_scene")),
    }


def run(args):
    t0 = time.time()
    warns = Warnings()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    views_dir = os.path.join(out, "views")
    geo_dir = os.path.join(out, "geo")
    os.makedirs(views_dir, exist_ok=True)
    os.makedirs(geo_dir, exist_ok=True)
    root = os.path.abspath(args.root) if args.root else os.path.dirname(os.path.abspath(args.input))
    result = {
        "schema_version": SCHEMA_VERSION,
        "worker_version": WORKER_VERSION,
        "status": "failed",
        "blender": {"version": bpy.app.version_string, "version_tuple": list(bl_version())},
    }
    rel_in, _ = rel_to_root(args.input, root)
    result["input"] = {
        "file_name": os.path.basename(args.input),
        "rel_path": rel_in,
        "format": SUPPORTED.get(os.path.splitext(args.input)[1].lower()),
        "size_bytes": os.path.getsize(args.input),
    }

    progress("load", "モデルを読み込んでいます")
    os.environ["MESHNOTE_TMP"] = out
    try:
        fmt = load_input(args.input, warns)
    except RuntimeError as e:
        msg = str(e)
        if msg.startswith(("UNSUPPORTED_FORMAT", "IMPORT_FAILED")):
            raise
        raise RuntimeError("IMPORT_FAILED:" + msg[:300])
    scene = bpy.context.scene
    view_layer = bpy.context.view_layer
    class_override = {}
    if fmt == "vrm":
        vinfo = parse_vrm(args.input)
        result["vrm"] = vinfo
        class_override = vrm_bone_classes(vinfo)
        if vinfo.get("spec") is None:
            warns.add("VRM_NO_EXTENSION", "warn")
    result["scene"] = {"name": scene.name, "scene_count": len(bpy.data.scenes)}
    us = scene.unit_settings
    result["units"] = {"system": us.system, "scale_length": float(us.scale_length), "length_unit": getattr(us, "length_unit", None)}
    if len(bpy.data.scenes) > 1:
        warns.add("MULTIPLE_SCENES", "info", count=len(bpy.data.scenes), used=scene.name)


    inventory = build_inventory(scene, view_layer)
    auto_objs, excluded = default_scope(inventory)
    scope_mode = "auto"
    chosen = auto_objs
    if args.scope:
        with open(args.scope, "r", encoding="utf-8") as f:
            sc = json.load(f)
        req = sc.get("objects")
        if not isinstance(req, list) or not req or any(n not in auto_objs for n in req) or len(set(req)) != len(req):
            raise ValueError("選択したメッシュを確認できません。元の入力を再解析してください。")
        if req:
            chosen = req
            scope_mode = "custom"
            excluded = {it["name"]: "user_excluded" for it in inventory if it["type"] == "MESH" and it["name"] not in req}
    for it in inventory:
        it["in_scope"] = it["name"] in chosen
        if it["name"] in excluded:
            it["excluded_reason"] = excluded[it["name"]]
    mesh_objs = [scene.objects[n] for n in chosen]
    if not mesh_objs:
        result["inventory"] = inventory
        warns.add("NO_MESH_IN_SCOPE", "error")
        result["warnings"] = warns.items
        result["status"] = "failed"
        return result
    arm_objs = related_armatures(mesh_objs)
    result["inventory"] = inventory
    result["scope"] = {
        "mode": scope_mode,
        "objects": [o.name for o in mesh_objs],
        "armatures": [a.name for a in arm_objs],
        "excluded": [{"name": k, "reason": v} for k, v in excluded.items()],
        "pose": "rest",
    }
    other_types = sorted({it["type"] for it in inventory if it["type"] not in ("MESH", "ARMATURE")})
    if other_types:
        warns.add("NON_MESH_OBJECTS_EXCLUDED", "info", types=other_types)

    if args.mode == "inventory":
        result["status"] = "ok"
        result["warnings"] = warns.items
        return result
    progress("load", "テクスチャ参照を確認しています")
    tex_report = resolve_textures(root, warns)
    apply_scope_visibility(scene, view_layer, mesh_objs, arm_objs)
    if args.mode == "probe":
        return run_probe(args, scene, mesh_objs, arm_objs, result, warns, views_dir, tex_report)

    progress("analyze", "メッシュを解析しています")
    depsgraph = bpy.context.evaluated_depsgraph_get()
    pts = eval_world_points(mesh_objs, depsgraph)
    if len(pts) == 0:
        warns.add("NO_GEOMETRY", "error")
        result["warnings"] = warns.items
        return result
    bb_lo, bb_hi = pts.min(0), pts.max(0)
    diag = float(np.linalg.norm(bb_hi - bb_lo))
    result["bounds"] = {"min": bb_lo.round(5).tolist(), "max": bb_hi.round(5).tolist(), "size": (bb_hi - bb_lo).round(5).tolist(), "unit": "blender_unit"}

    mesh_rows = []
    totals = {"objects": 0, "vertices": 0, "edges": 0, "faces": 0, "triangles": 0, "eval_vertices": 0, "eval_triangles": 0}
    check_tot = {}
    unchecked = 0
    mats_usage = {}
    shared_data = {}
    for o in mesh_objs:
        me = o.data
        c = mesh_counts(me)
        oe = o.evaluated_get(depsgraph)
        em = oe.to_mesh()
        try:
            em.calc_loop_triangles()
            ev, et = len(em.vertices), len(em.loop_triangles)
        finally:
            oe.to_mesh_clear()
        scale_diag = diag / max(max(o.matrix_world.to_scale()), 1e-6)
        chk = mesh_checks(me, scale_diag, args.max_check_faces)
        if chk.get("checked"):
            for k, v in chk.items():
                if isinstance(v, int) and not isinstance(v, bool):
                    check_tot[k] = check_tot.get(k, 0) + v
        else:
            unchecked += 1
        slots = [s.material.name if s.material else None for s in o.material_slots]
        mi = foreach(me.polygons, "material_index", len(me.polygons), np.int64)
        for si, mname in enumerate(slots):
            if mname is None:
                continue
            u = mats_usage.setdefault(mname, {"objects": [], "faces": 0})
            if o.name not in u["objects"]:
                u["objects"].append(o.name)
            u["faces"] += int((mi == si).sum())
        if any(s is None for s in slots) or not slots:
            warns.add("EMPTY_MATERIAL_SLOT", "info", object=o.name)
        shared_data.setdefault(me.name, []).append(o.name)
        row = {
            "name": o.name,
            **c,
            "eval_vertices": ev,
            "eval_triangles": et,
            "material_slots": slots,
            "uv_maps": [l.name for l in me.uv_layers],
            "active_render_uv": next((l.name for l in me.uv_layers if l.active_render), None),
            "modifiers": [m.type for m in o.modifiers],
            "shape_keys": len(me.shape_keys.key_blocks) if me.shape_keys else 0,
            "vertex_groups": len(o.vertex_groups),
            "checks": chk,
        }
        mesh_rows.append(row)
        totals["objects"] += 1
        for k in ("vertices", "edges", "faces", "triangles", "eval_vertices", "eval_triangles"):
            totals[k] += row[k]
    for dn, users in shared_data.items():
        if len(users) > 1:
            warns.add("SHARED_MESH_DATA", "info", objects=users)
    result["mesh"] = {
        "objects": mesh_rows,
        "totals": totals,
        "checks_total": check_tot,
        "unchecked_objects": unchecked,
        "definitions": {
            "triangles": "sum over original polygons of (corners - 2), before modifiers",
            "eval_triangles": "loop triangles of the evaluated mesh (modifiers applied, rest pose)",
        },
    }
    if check_tot.get("non_manifold_edges"):
        warns.add("NON_MANIFOLD", "info", edges=check_tot["non_manifold_edges"])
    if check_tot.get("zero_area_faces"):
        warns.add("ZERO_AREA_FACES", "info", faces=check_tot["zero_area_faces"])
    if check_tot.get("inconsistent_normal_edges"):
        warns.add("NORMAL_INCONSISTENT", "info", edges=check_tot["inconsistent_normal_edges"])
    if check_tot.get("loose_vertices"):
        warns.add("LOOSE_VERTICES", "info", vertices=check_tot["loose_vertices"])

    # materials & textures
    progress("analyze", "マテリアルとテクスチャを確認しています")
    materials = []
    used_images = {}
    for mname, u in sorted(mats_usage.items(), key=lambda kv: -kv[1]["faces"]):
        mat = bpy.data.materials.get(mname)
        imgs, base = material_images(mat)
        for im in imgs:
            used_images.setdefault(im.name, im)
        materials.append({
            "name": mname,
            "objects": u["objects"],
            "faces": u["faces"],
            "images": [im.name for im in imgs],
            "base_image": base.name if base else None,
        })
    textures = []
    for name, im in used_images.items():
        rep = tex_report.get(name, {})
        w, h = image_size(im) if rep.get("status") in ("found", "relinked") else (None, None)
        if rep.get("status") in ("found", "relinked") and (w is None):
            rep = dict(rep, status="unreadable")
        textures.append({
            "name": name,
            "file_name": rep.get("file_name") or name,
            "rel_path": rep.get("rel_path"),
            "location": rep.get("location"),
            "status": rep.get("status", "unknown"),
            "width": w,
            "height": h,
            "is_base_color": any(m["base_image"] == name for m in materials),
        })
    missing = [t for t in textures if t["status"] in ("missing", "outside_ignored", "unreadable")]
    if missing:
        warns.add("TEXTURE_MISSING", "warn", count=len(missing), files=[t["file_name"] for t in missing][:8])
    relinked = [t for t in textures if t["status"] == "relinked"]
    if relinked:
        warns.add("TEXTURE_RELINKED", "info", count=len(relinked))
    result["materials"] = materials
    result["textures"] = textures
    try:
        result["material_usage"] = material_usage(mesh_objs)
    except Exception as e:  # unmeasured: never a guessed number
        result["material_usage"] = {"count": None, "error": type(e).__name__}

    progress("analyze", "シェイプキーとアニメーションを確認しています")
    try:
        result["shape_keys"] = shape_key_info(mesh_objs)
    except Exception as e:
        result["shape_keys"] = {"status": "error", "objects": [], "note": type(e).__name__}
    result["animations"] = animation_info(fmt, args.input, mesh_objs, arm_objs, strict=scope_mode == "custom")

    # UV
    progress("analyze", "UVを解析しています")
    uv_layers = []
    for o in mesh_objs:
        uv_layers.extend(analyze_uv_layers(o, o.data))
    no_uv = [o.name for o in mesh_objs if len(o.data.uv_layers) == 0]
    if no_uv:
        warns.add("UV_MISSING", "warn", objects=no_uv)
    nonfinite = [l["object"] for l in uv_layers if not l["finite"]]
    if nonfinite:
        warns.add("UV_NONFINITE", "warn", objects=nonfinite)
    groups = []
    NO_MAT = "(No material)"
    group_defs = [(m["name"], m) for m in materials]
    if any((not o.material_slots) or any(s.material is None for s in o.material_slots) for o in mesh_objs):
        group_defs.append((NO_MAT, {"name": NO_MAT, "objects": [], "base_image": None}))
    for mi_, (gname, m) in enumerate(group_defs):
        tri_list, bnd_list, inn_list = [], [], []
        islands, faces, oob, degenerate = 0, 0, 0, 0
        uvnames = set()
        tiles = set()
        gobjs = []
        for o in mesh_objs:
            me = o.data
            if not me.uv_layers or len(me.polygons) == 0:
                continue
            layer = next((l for l in me.uv_layers if l.active_render), me.uv_layers[0])
            uv = uv_array(me, layer)
            if not np.isfinite(uv).all():
                continue
            mi_arr = foreach(me.polygons, "material_index", len(me.polygons), np.int64)
            slots = [s.material.name if s.material else None for s in o.material_slots]
            if gname == NO_MAT:
                bad = [i for i, n in enumerate(slots) if n is None]
                masks = [(mi_arr >= len(slots)) | np.isin(mi_arr, bad)] if slots else [np.ones(len(me.polygons), bool)]
            else:
                masks = [mi_arr == si for si, n in enumerate(slots) if n == gname]
            for mask in masks:
                if not mask.any():
                    continue
                if o.name not in gobjs:
                    gobjs.append(o.name)
                uvnames.add(layer.name)
                isl, bnd, inn, nis = uv_topology(me, uv, mask)
                islands += nis
                faces += int(mask.sum())
                tri_list.append(triangles_uv(me, uv, mask))
                bnd_list.append(bnd)
                inn_list.append(inn)
                ls = foreach(me.polygons, "loop_start", len(me.polygons), np.int64)
                lo = np.minimum.reduceat(uv, ls, axis=0)[mask]
                hi = np.maximum.reduceat(uv, ls, axis=0)[mask]
                oob += int(((lo < -1e-4).any(1) | (hi > 1 + 1e-4).any(1)).sum())
                degenerate += int((np.abs(poly_uv_area(me, uv))[mask] < 1e-10).sum())
                cen = (lo + hi) / 2
                for u_, v_ in np.floor(cen).astype(int).tolist():
                    if 0 <= u_ < 10 and v_ >= 0:
                        tiles.add(1001 + u_ + 10 * v_)
        if faces == 0:
            continue
        tris = np.concatenate(tri_list) if tri_list else np.zeros((0, 3, 2), np.float32)
        bnd = np.concatenate(bnd_list) if bnd_list else np.zeros((0, 4), np.float32)
        inn = np.concatenate(inn_list) if inn_list else np.zeros((0, 4), np.float32)
        ov, cov = raster_overlap(tris)
        key = f"uv_{mi_:02d}"
        ovm = getattr(raster_overlap, "last_mask", None)
        if ovm is None:
            ovm = np.zeros((1, 1), bool)
        np.savez_compressed(os.path.join(geo_dir, key + ".npz"), tris=tris, bnd=bnd, inn=inn, overlap=np.packbits(ovm, axis=None),
                            overlap_shape=np.array(ovm.shape, np.int32))
        tex_file = None
        if m["base_image"] and save_texture_preview(bpy.data.images.get(m["base_image"]),
                                                    os.path.join(geo_dir, key + "_tex.npz"), tex_report):
            tex_file = f"geo/{key}_tex.npz"
        groups.append({
            "key": key,
            "material": gname,
            "objects": gobjs,
            "uv_maps": sorted(uvnames),
            "faces": faces,
            "islands": islands,
            "overlap_ratio": round(ov, 4),
            "coverage_ratio": round(cov, 4),
            "oob_faces": oob,
            "degenerate_faces": degenerate,
            "udim_tiles": sorted(tiles),
            "file": f"geo/{key}.npz",
            "base_image": m["base_image"],
            "texture_preview": tex_file,
        })
    ov_groups = [g["material"] for g in groups if g["overlap_ratio"] > 0.02]
    if ov_groups:
        warns.add("UV_OVERLAP_CANDIDATE", "info", materials=ov_groups)
    if any(g["degenerate_faces"] for g in groups):
        warns.add("UV_DEGENERATE", "info", faces=sum(g["degenerate_faces"] for g in groups))
    if any(len(g["udim_tiles"]) > 1 for g in groups):
        warns.add("UV_UDIM", "info", materials=[g["material"] for g in groups if len(g["udim_tiles"]) > 1])
    all_uv_names = sorted({l["name"] for l in uv_layers})
    result["uv"] = {"layers": uv_layers, "groups": groups, "uv_map_names": all_uv_names,
                    "objects_without_uv": no_uv}

    # rig
    progress("analyze", "リグ構造を解析しています")
    ws = weight_stats(mesh_objs, arm_objs)
    rig = {"armatures": [], **ws}
    result["hierarchy"] = object_hierarchy(scene, mesh_objs, arm_objs, ws)
    result["model_groups"] = model_groups(mesh_objs, arm_objs)

    # views (v2: topology only — no beauty render in the publishable sheet)
    progress("render", "トポロジー図を描画しています")
    neutralize_missing_images(tex_report)
    setup_workbench(scene)
    fwd, fwd_src = forward_vector(arm_objs)
    main_view = args.camera if args.camera != "auto" else "three_quarter"
    views = {}
    ws_wire = WireScene(mesh_objs, depsgraph, args.max_wire_edges)
    if ws_wire.too_dense:
        warns.add("WIRE_TOO_DENSE", "warn", edges=ws_wire.total)
    result["mesh"]["face_composition"] = face_composition(mesh_objs)

    def topo_view(name, direction, size, cam=None, margin=1.08):
        cam = cam or setup_camera(scene, pts, direction, size, margin=margin)
        clay = render_clay(scene, name, views_dir)
        segs = ws_wire.visible_segments(scene, cam, diag, clip=True)
        wf = None
        if segs is not None:
            np.save(os.path.join(geo_dir, f"wire_{name}.npy"), segs)
            wf = f"geo/wire_{name}.npy"
        return cam, {"files": {"clay": clay}, "wire_file": wf, "edges_total": ws_wire.total,
                     "segments_visible": None if segs is None else int(len(segs)), "size": list(size),
                     "ortho_scale": cam.data.ortho_scale}

    msize = wh(args.main_size)
    d_main = view_direction(fwd, main_view)
    cam_main, v = topo_view("main", d_main, msize)
    main_loc = mathutils.Vector(cam_main.location)  # the camera object is reused: keep main params
    main_scale = cam_main.data.ortho_scale
    v["view"] = main_view
    views["main"] = v

    if arm_objs:
        progress("render", "ボーンとメッシュの重ね図を描画しています")
        rsize = wh(args.rig_size)
        d = view_direction(fwd, "front")
        cam = setup_camera(scene, pts, d, rsize, margin=1.06)
        clay = render_clay(scene, "rig", views_dir, clay_color=(0.92, 0.92, 0.92))
        segs = ws_wire.visible_segments(scene, cam, diag)
        wf = None
        if segs is not None:
            np.save(os.path.join(geo_dir, "wire_rig.npy"), segs)
            wf = "geo/wire_rig.npy"
        hum_names = {v: k for k, v in ((result.get("vrm") or {}).get("humanoid") or {}).items()}
        for a in arm_objs:
            rig["armatures"].append(analyze_armature(a, cam, scene, mesh_objs, rsize, class_override, hum_names))
        views["rig"] = {"view": "front", "files": {"clay": clay}, "wire_file": wf, "size": list(rsize)}
    else:
        # no armature: front view with one flat colour per mesh object (which part is which object)
        progress("render", "メッシュ構成図を描画しています")
        rsize = wh(args.rig_size)
        d = view_direction(fwd, "front")
        cam = setup_camera(scene, pts, d, rsize, margin=1.06)
        clay = render_clay(scene, "rig", views_dir, clay_color=(0.92, 0.92, 0.92))
        cols = {}
        for i, o in enumerate(mesh_objs):
            c = OBJECT_COLORS[i % len(OBJECT_COLORS)]
            o.color = (c[0] / 255, c[1] / 255, c[2] / 255, 1.0)
            cols[o.name] = "#%02x%02x%02x" % c
        sh = scene.display.shading
        sh.light = "FLAT"
        sh.color_type = "OBJECT"
        sh.show_cavity = False
        objs_png = os.path.join(views_dir, "rig_objects.png")
        render_to(scene, objs_png)
        segs = ws_wire.visible_segments(scene, cam, diag)
        wf = None
        if segs is not None:
            np.save(os.path.join(geo_dir, "wire_rig.npy"), segs)
            wf = "geo/wire_rig.npy"
        views["rig"] = {"view": "front", "files": {"clay": clay, "objects": "rig_objects.png"}, "wire_file": wf,
                        "size": list(rsize), "object_colors": cols}
    rig["class_source"] = "vrm_humanoid" if class_override else "bone_names"
    result["views"] = views
    result["view_meta"] = {"forward_source": fwd_src, "projection": "orthographic", "pose": "rest"}
    rig["bones_total"] = sum(a["bones"] for a in rig["armatures"]) if arm_objs else 0
    result["rig"] = rig
    if arm_objs and ws["weighted_vertices"] == 0:
        warns.add("RIG_NO_WEIGHTS", "warn")
    result["warnings"] = warns.items
    result["status"] = "partial" if any(w["severity"] in ("warn", "error") for w in warns.items) else "ok"
    result["timings"] = {"total_sec": round(time.time() - t0, 2)}
    progress("done", "解析が完了しました")
    return result


def run_probe(args, scene, mesh_objs, arm_objs, result, warns, views_dir, tex_report):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    pts = eval_world_points(mesh_objs, depsgraph)
    neutralize_missing_images(tex_report)
    setup_workbench(scene)
    scene.display.render_aa = "8"
    totals = {"objects": len(mesh_objs), "triangles": 0, "vertices": 0, "edges": 0, "faces": 0}
    for o in mesh_objs:
        c = mesh_counts(o.data)
        for k in ("triangles", "vertices", "edges", "faces"):
            totals[k] += c[k]
    result["mesh"] = {"totals": totals}
    if len(pts):
        fwd, _ = forward_vector(arm_objs)
        setup_camera(scene, pts, view_direction(fwd, "three_quarter"), wh(args.probe_size))
        sh = scene.display.shading
        sh.light = "STUDIO"
        sh.color_type = "TEXTURE"
        sh.show_cavity = False
        render_to(scene, os.path.join(views_dir, "probe.png"))
        result["views"] = {"probe": {"files": {"shaded": "probe.png"}}}
    result["warnings"] = warns.items
    result["status"] = "ok"
    return result


def main():
    args = parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    try:
        res = run(args)
    except Exception as e:  # report but never leak locals
        head = str(e).split(":")[0]
        code = head if head in ("UNSUPPORTED_FORMAT", "IMPORT_FAILED") else "WORKER_EXCEPTION"
        res = {"schema_version": SCHEMA_VERSION, "status": "failed",
               "error": {"code": code, "message": str(e)[:500]},
               "blender": {"version": bpy.app.version_string}}
        emit("log", level="error", text=traceback.format_exc()[-4000:])
    path = os.path.join(out, "analysis.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    emit("result", path="analysis.json", status=res.get("status"))


if __name__ == "__main__":
    main()
