"""Generate rights-clear synthetic test fixtures and the bundled sample.

Run with Blender:
    blender --background --factory-startup --python scripts/make_fixtures.py -- --out tests/fixtures/generated [--sample app/assets/sample]

Everything here is generated procedurally from Blender primitives (no third-party assets).
"""
import argparse
import math
import os
import shutil
import sys

import bpy
import bmesh
import numpy as np
from mathutils import Vector


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--sample", default=None)
    return p.parse_args(a)


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def activate(obj):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)


def smart_uv(obj, angle=66.0, margin=0.02):
    activate(obj)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(angle), island_margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")


def procedural_image(name, size, base, accent, stripes=8, pack=True, save_path=None):
    img = bpy.data.images.new(name, size, size, alpha=True)
    y, x = np.mgrid[0:size, 0:size] / size
    pat = ((np.floor(x * stripes) + np.floor(y * stripes)) % 2)[..., None]
    b = np.array(base + (1.0,), np.float32)
    a = np.array(accent + (1.0,), np.float32)
    px = b * (1 - pat * 0.35) + a * pat * 0.35
    img.pixels.foreach_set(px.astype(np.float32).reshape(-1))
    if save_path:
        img.filepath_raw = save_path
        img.file_format = "PNG"
        img.save()
    elif pack:
        img.pack()
    return img


def material(name, color, image=None):
    m = bpy.data.materials.new(name)
    if hasattr(m, "use_nodes") and bpy.app.version < (5, 0, 0):
        m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = color + (1.0,)
    m.diffuse_color = color + (1.0,)
    if image is not None:
        tex = m.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = image
        m.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return m


def join(objs, name):
    activate(objs[0])
    for o in objs:
        o.select_set(True)
    bpy.ops.object.join()
    o = bpy.context.view_layer.objects.active
    o.name = name
    o.data.name = name
    return o


def save(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=True)
    # Blender may leave a .blend1 when overwriting
    if os.path.exists(path + "1"):
        os.remove(path + "1")


# ------------------------------------------------------------------ fixture 1: prop, UV, no rig
def build_lantern(texture_mode="pack", tex_dir=None):
    reset()
    parts = []
    bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.12, depth=0.24, location=(0, 0, 0.16))
    parts.append(bpy.context.object)
    bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=0.15, radius2=0.04, depth=0.08, location=(0, 0, 0.32))
    parts.append(bpy.context.object)
    bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.14, depth=0.04, location=(0, 0, 0.02))
    parts.append(bpy.context.object)
    bpy.ops.mesh.primitive_torus_add(major_radius=0.05, minor_radius=0.008, location=(0, 0, 0.39), rotation=(math.pi / 2, 0, 0))
    parts.append(bpy.context.object)
    obj = join(parts, "Lantern")
    smart_uv(obj)
    save_path = os.path.join(tex_dir, "Lantern_BaseColor.png") if tex_dir else None
    img = procedural_image("Lantern_BaseColor", 512, (0.78, 0.62, 0.38), (0.25, 0.18, 0.12), 6,
                           pack=(texture_mode == "pack"), save_path=save_path)
    obj.data.materials.append(material("Lantern_Metal", (0.7, 0.6, 0.4), img))
    for p in obj.data.polygons:
        p.use_smooth = True
    return obj


# ------------------------------------------------------------------ fixture 3: humanoid with rig
BONES = [
    # name, head, tail, parent
    ("Hips", (0, 0, 0.92), (0, 0, 1.02), None),
    ("Spine", (0, 0, 1.02), (0, 0, 1.18), "Hips"),
    ("Chest", (0, 0, 1.18), (0, 0, 1.36), "Spine"),
    ("Neck", (0, 0, 1.36), (0, 0, 1.46), "Chest"),
    ("Head", (0, 0, 1.46), (0, 0, 1.72), "Neck"),
    ("Shoulder.L", (0.04, 0, 1.33), (0.16, 0, 1.33), "Chest"),
    ("UpperArm.L", (0.16, 0, 1.33), (0.42, 0, 1.33), "Shoulder.L"),
    ("LowerArm.L", (0.42, 0, 1.33), (0.66, 0, 1.33), "UpperArm.L"),
    ("Hand.L", (0.66, 0, 1.33), (0.76, 0, 1.33), "LowerArm.L"),
    ("Shoulder.R", (-0.04, 0, 1.33), (-0.16, 0, 1.33), "Chest"),
    ("UpperArm.R", (-0.16, 0, 1.33), (-0.42, 0, 1.33), "Shoulder.R"),
    ("LowerArm.R", (-0.42, 0, 1.33), (-0.66, 0, 1.33), "UpperArm.R"),
    ("Hand.R", (-0.66, 0, 1.33), (-0.76, 0, 1.33), "LowerArm.R"),
    ("UpperLeg.L", (0.1, 0, 0.92), (0.1, 0, 0.5), "Hips"),
    ("LowerLeg.L", (0.1, 0, 0.5), (0.1, 0, 0.08), "UpperLeg.L"),
    ("Foot.L", (0.1, 0, 0.08), (0.1, -0.12, 0.02), "LowerLeg.L"),
    ("UpperLeg.R", (-0.1, 0, 0.92), (-0.1, 0, 0.5), "Hips"),
    ("LowerLeg.R", (-0.1, 0, 0.5), (-0.1, 0, 0.08), "UpperLeg.R"),
    ("Foot.R", (-0.1, 0, 0.08), (-0.1, -0.12, 0.02), "LowerLeg.R"),
    ("Hair_Back", (0, 0.06, 1.66), (0, 0.12, 1.45), "Head"),
    ("Hair_Back.001", (0, 0.12, 1.45), (0, 0.14, 1.28), "Hair_Back"),
    ("Skirt_F", (0, -0.12, 0.98), (0, -0.16, 0.78), "Hips"),
    ("Skirt_B", (0, 0.12, 0.98), (0, 0.16, 0.78), "Hips"),
]


def capsule(a, b, r, segs=16, rings=10, overlap=0.9):
    a, b = Vector(a), Vector(b)
    u = (b - a).normalized()
    a, b = a - u * r * overlap, b + u * r * overlap  # extend so neighbouring parts overlap
    d = b - a
    ln = d.length
    bpy.ops.mesh.primitive_cylinder_add(vertices=segs, radius=r, depth=ln, location=(a + b) / 2)
    o = bpy.context.object
    o.rotation_euler = Vector((0, 0, 1)).rotation_difference(d.normalized()).to_euler()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    mod = o.modifiers.new("sub", "SUBSURF")
    mod.levels = 1
    activate(o)
    bpy.ops.object.modifier_apply(modifier=mod.name)
    return o


def build_mannequin(with_rig=True):
    reset()
    parts = []
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.13, location=(0, 0, 1.58))
    parts.append(bpy.context.object)
    parts.append(capsule((0, 0, 0.94), (0, 0, 1.36), 0.15, 24))
    parts.append(capsule((0, 0, 1.36), (0, 0, 1.48), 0.05, 12))
    for s in (1, -1):
        parts.append(capsule((0.14 * s, 0, 1.33), (0.42 * s, 0, 1.33), 0.05))
        parts.append(capsule((0.42 * s, 0, 1.33), (0.68 * s, 0, 1.33), 0.04))
        parts.append(capsule((0.1 * s, 0, 0.92), (0.1 * s, 0, 0.5), 0.07))
        parts.append(capsule((0.1 * s, 0, 0.5), (0.1 * s, 0, 0.08), 0.055))
        bpy.ops.mesh.primitive_cube_add(size=1, location=(0.1 * s, -0.05, 0.04), scale=(0.08, 0.2, 0.06))
        parts.append(bpy.context.object)
    body = join(parts, "Body")
    smart_uv(body)
    skin = procedural_image("Body_BaseColor", 1024, (0.88, 0.80, 0.74), (0.80, 0.70, 0.64), 16)
    body.data.materials.append(material("Body", (0.86, 0.8, 0.74), skin))
    # skirt (separate object, second material, open border is intentional)
    bpy.ops.mesh.primitive_cone_add(vertices=32, radius1=0.26, radius2=0.16, depth=0.26, location=(0, 0, 0.86), end_fill_type="NOTHING")
    skirt = bpy.context.object
    skirt.name = skirt.data.name = "Skirt"
    smart_uv(skirt)
    cloth = procedural_image("Cloth_BaseColor", 1024, (0.32, 0.42, 0.55), (0.9, 0.9, 0.92), 10)
    skirt.data.materials.append(material("Cloth", (0.32, 0.42, 0.55), cloth))
    # hair cap (third material)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.145, location=(0, 0.012, 1.6))
    hair = bpy.context.object
    hair.name = hair.data.name = "Hair"
    bm = bmesh.new()
    bm.from_mesh(hair.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_center_median().z < -0.02 and f.calc_center_median().y < 0.0], context="FACES")
    bm.to_mesh(hair.data)
    bm.free()
    smart_uv(hair)
    hair.data.materials.append(material("Hair", (0.25, 0.18, 0.14),
                                        procedural_image("Hair_BaseColor", 512, (0.3, 0.22, 0.17), (0.18, 0.12, 0.1), 24)))
    for o in (body, skirt, hair):
        for p in o.data.polygons:
            p.use_smooth = True
    if not with_rig:
        return [body, skirt, hair], None
    arm_data = bpy.data.armatures.new("Armature")
    arm = bpy.data.objects.new("Armature", arm_data)
    bpy.context.scene.collection.objects.link(arm)
    activate(arm)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = {}
    for name, h, t, par in BONES:
        b = arm_data.edit_bones.new(name)
        b.head, b.tail = h, t
        if par:
            b.parent = eb[par]
            b.use_connect = (Vector(eb[par].tail) - Vector(h)).length < 1e-6
        eb[name] = b
    bpy.ops.object.mode_set(mode="OBJECT")
    segs = [(n, np.array(h), np.array(t)) for n, h, t, _ in BONES]
    for o in (body, skirt, hair):
        mwo = o.matrix_world.copy()
        o.parent = arm
        o.matrix_world = mwo
        mod = o.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
        groups = {n: o.vertex_groups.new(name=n) for n, _, _ in segs}
        mw = o.matrix_world.copy()
        co = np.array([(mw @ v.co)[:] for v in o.data.vertices])
        dist = []
        for n, h, t in segs:
            d = t - h
            tt = np.clip(((co - h) @ d) / max(d @ d, 1e-9), 0, 1)
            p = h + tt[:, None] * d
            dist.append(np.linalg.norm(co - p, axis=1))
        dist = np.stack(dist, 1)
        if o is skirt:
            allowed = [i for i, s in enumerate(segs) if s[0] in ("Skirt_F", "Skirt_B", "Hips", "UpperLeg.L", "UpperLeg.R")]
        elif o is hair:
            allowed = [i for i, s in enumerate(segs) if s[0] in ("Head", "Hair_Back", "Hair_Back.001")]
        else:
            allowed = [i for i, s in enumerate(segs) if not s[0].startswith(("Hair", "Skirt"))]
        sub = dist[:, allowed]
        best = np.argsort(sub, 1)[:, :2]
        for vi in range(len(co)):
            i0, i1 = best[vi]
            d0, d1 = sub[vi, i0], sub[vi, i1]
            w0 = 1.0 if d1 - d0 > 0.04 else 0.5 + (d1 - d0) / 0.08
            groups[segs[allowed[i0]][0]].add([vi], float(w0), "REPLACE")
            if w0 < 1.0:
                groups[segs[allowed[i1]][0]].add([vi], float(1 - w0), "REPLACE")
    return [body, skirt, hair], arm


def build_edge_uv():
    """UV edge cases: no UV, mirrored overlap, degenerate UV face, UDIM, multiple UV maps."""
    reset()
    bpy.ops.mesh.primitive_cube_add(location=(-2.5, 0, 0))
    nouv = bpy.context.object
    nouv.name = "NoUV"
    while nouv.data.uv_layers:
        nouv.data.uv_layers.remove(nouv.data.uv_layers[0])
    bpy.ops.mesh.primitive_plane_add(location=(0, 0, 0))
    mir = bpy.context.object
    mir.name = "MirroredUV"
    activate(mir)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=3)
    bpy.ops.object.mode_set(mode="OBJECT")
    uv = mir.data.uv_layers.active.data
    for l in uv:  # fold right half onto left half => intentional mirror overlap
        u, v = l.uv
        l.uv = (1 - u if u > 0.5 else u, v)
    # degenerate face
    uv[0].uv = uv[1].uv = uv[2].uv = uv[3].uv = (0.1, 0.1)
    mir.data.uv_layers.new(name="Lightmap")
    bpy.ops.mesh.primitive_plane_add(location=(2.5, 0, 0))
    ud = bpy.context.object
    ud.name = "UDIM"
    for i, l in enumerate(ud.data.uv_layers.active.data):
        u, v = l.uv
        l.uv = (u + 1.0, v)  # tile 1002
    for o, c in ((nouv, (0.6, 0.6, 0.6)), (mir, (0.5, 0.6, 0.7)), (ud, (0.7, 0.6, 0.5))):
        o.data.materials.append(material(o.name + "_Mat", c))


def build_broken_refs(tex_dir):
    """Missing texture reference, flipped normals, non-manifold edge, open border."""
    reset()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=0.5)
    s = bpy.context.object
    s.name = "FlippedHalf"
    bm = bmesh.new()
    bm.from_mesh(s.data)
    flip = [f for f in bm.faces if f.calc_center_median().x > 0]
    bmesh.ops.reverse_faces(bm, faces=flip)
    bm.to_mesh(s.data)
    bm.free()
    img = bpy.data.images.new("Missing_Tex", 8, 8)
    img.source = "FILE"
    img.filepath = "//textures/this_file_does_not_exist.png"
    s.data.materials.append(material("WithMissingTexture", (0.6, 0.5, 0.5), img))
    # non-manifold: three faces sharing one edge
    me = bpy.data.meshes.new("NonManifold")
    verts = [(0, 0, 0), (0, 0, 1), (1, 0, 0.5), (-1, 0, 0.5), (0, 1, 0.5)]
    me.from_pydata(verts, [], [(0, 1, 2), (0, 1, 3), (0, 1, 4)])
    me.update()
    nm = bpy.data.objects.new("NonManifold", me)
    nm.location = (2, 0, 0)
    bpy.context.scene.collection.objects.link(nm)
    nm.data.materials.append(material("Plain", (0.5, 0.5, 0.5)))
    # reference-like object that should be excluded by default
    bpy.ops.mesh.primitive_cube_add(location=(-2, 0, 0))
    bpy.context.object.name = "ref_scale_guide"


def export_fbx(path, objs=None):
    bpy.ops.export_scene.fbx(filepath=path, use_selection=False, path_mode="COPY", embed_textures=False)


def export_fbx_anim(path):
    """One take per NLA strip of the analysed rig (like a DCC export of several clips)."""
    bpy.ops.export_scene.fbx(filepath=path, use_selection=False, path_mode="COPY", embed_textures=False,
                             bake_anim=True, bake_anim_use_nla_strips=True, bake_anim_use_all_actions=False)


def export_glb_anim(path):
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_animation_mode="ACTIONS")


def export_glb(path):
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB")


VRM_MAP = {"Hips": "hips", "Spine": "spine", "Chest": "chest", "Neck": "neck", "Head": "head",
           "Shoulder.L": "leftShoulder", "UpperArm.L": "leftUpperArm", "LowerArm.L": "leftLowerArm", "Hand.L": "leftHand",
           "Shoulder.R": "rightShoulder", "UpperArm.R": "rightUpperArm", "LowerArm.R": "rightLowerArm", "Hand.R": "rightHand",
           "UpperLeg.L": "leftUpperLeg", "LowerLeg.L": "leftLowerLeg", "Foot.L": "leftFoot",
           "UpperLeg.R": "rightUpperLeg", "LowerLeg.R": "rightLowerLeg", "Foot.R": "rightFoot"}


def glb_to_vrm(glb_path, vrm_path, spec):
    """Synthetic VRM: our own GLB + a VRM humanoid extension written by this script (no third-party data)."""
    import json as _json, struct
    with open(glb_path, "rb") as f:
        data = f.read()
    ln, typ = struct.unpack("<I4s", data[12:20])
    gj = _json.loads(data[20:20 + ln])
    rest = data[20 + ln:]
    idx = {n.get("name"): i for i, n in enumerate(gj.get("nodes", []))}
    if spec == "1.0":
        gj.setdefault("extensions", {})["VRMC_vrm"] = {
            "specVersion": "1.0",
            "meta": {"name": "MESHNOTE Synthetic Doll", "version": "1", "authors": ["MESHNOTE test"],
                     "licenseUrl": "https://vrm.dev/licenses/1.0/"},
            "humanoid": {"humanBones": {v: {"node": idx[k]} for k, v in VRM_MAP.items() if k in idx}}}
        used = "VRMC_vrm"
    else:
        gj.setdefault("extensions", {})["VRM"] = {
            "exporterVersion": "MESHNOTE fixture", "specVersion": "0.0",
            "meta": {"title": "MESHNOTE Synthetic Doll", "version": "1", "author": "MESHNOTE test", "licenseName": "CC0"},
            "humanoid": {"humanBones": [{"bone": v, "node": idx[k]} for k, v in VRM_MAP.items() if k in idx]}}
        used = "VRM"
    gj.setdefault("extensionsUsed", []).append(used)
    js = _json.dumps(gj, separators=(",", ":")).encode("utf-8")
    js += b" " * ((4 - len(js) % 4) % 4)
    body = struct.pack("<I4s", len(js), b"JSON") + js + rest
    with open(vrm_path, "wb") as f:
        f.write(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)


# --------------------------------------------------------------------------------------------- v7 features


SK_BODY = ["目_閉じ_左", "Mouth_A", "笑顔★(強)", "brow-up.L"]


def keyframe_bone(arm, action_name, bone, values, slot_frames=(1, 12)):
    arm.animation_data_create()
    act = bpy.data.actions.new(action_name)
    arm.animation_data.action = act
    pb = arm.pose.bones[bone]
    for f, v in zip(slot_frames, values):
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (v, 0, 0)
        pb.keyframe_insert("rotation_euler", frame=f)
    pb.rotation_euler = (0, 0, 0)
    return act


def build_features(with_hidden=True):
    """Mannequin + shape keys (Basis + Japanese / symbol names, a Basis-only mesh, a shared mesh),
    materials (shared across objects, an unused slot, an empty slot, a data-block no face uses),
    actions (active, NLA, the same action twice, an unassigned bone action, a shape key action,
    an action of an excluded object, an unrelated fake-user action)."""
    (body, skirt, hair), arm = build_mannequin(True)
    # materials: second material on part of the body, an unused slot, an empty slot
    accent = material("Accent", (0.8, 0.2, 0.3))
    body.data.materials.append(accent)
    body.data.materials.append(material("Unused_Slot", (0.1, 0.9, 0.1)))
    body.data.materials.append(None)
    mw = body.matrix_world
    for p in body.data.polygons:
        if (mw @ p.center).z > 1.5:  # the head
            p.material_index = 1
    orphan = bpy.data.materials.new("Orphan_Data")
    orphan.use_fake_user = True
    # shape keys
    body.shape_key_add(name="Basis")
    for n in SK_BODY:
        kb = body.shape_key_add(name=n)
        kb.data[0].co.z += 0.01
    skirt.shape_key_add(name="Basis")  # Basis only: no deform key
    # two objects sharing one mesh (with its own keys) - listed once
    bpy.ops.mesh.primitive_plane_add(size=0.12, location=(0.12, 0.05, 1.7))
    rl = bpy.context.object
    rl.name, rl.data.name = "Ribbon_L", "RibbonMesh"
    rl.data.materials.append(bpy.data.materials["Cloth"])
    rl.shape_key_add(name="Basis")
    rl.shape_key_add(name="Ribbon_Wave").data[0].co.z += 0.02
    smart_uv(rl)
    rr = bpy.data.objects.new("Ribbon_R", rl.data)
    bpy.context.scene.collection.objects.link(rr)
    rr.location = (-0.12, 0.05, 1.7)
    for o in (rl, rr):
        o.parent = arm
        o.matrix_parent_inverse = arm.matrix_world.inverted()
    # actions
    idle = keyframe_bone(arm, "Idle", "Spine", (0.0, 0.1))
    walk = keyframe_bone(arm, "Walk", "UpperLeg.L", (0.0, 0.6))
    run = keyframe_bone(arm, "Run", "UpperLeg.R", (0.0, 0.9))
    wave = keyframe_bone(arm, "Wave_Fake", "LowerArm.L", (0.0, 1.2))
    wave.use_fake_user = True
    arm.animation_data.action = idle
    t1 = arm.animation_data.nla_tracks.new()
    t1.strips.new("Walk_strip", 1, walk)
    t2 = arm.animation_data.nla_tracks.new()
    t2.strips.new("Run_strip", 1, run)
    t2.strips.new("Idle_again", 40, idle)  # same action twice
    unrelated = bpy.data.actions.new("Unrelated_Bones")
    unrelated.use_fake_user = True
    fc_owner = bpy.data.objects.new("_tmp_unrelated", bpy.data.armatures.new("_tmp_arm"))
    bpy.context.scene.collection.objects.link(fc_owner)
    fc_owner.animation_data_create()
    fc_owner.animation_data.action = unrelated
    fc_owner.keyframe_insert("location", frame=1)  # object-level channel only (no bone / key)
    fc_owner.animation_data.action = None
    bpy.data.objects.remove(fc_owner)
    key = body.data.shape_keys
    key.animation_data_create()
    blink = bpy.data.actions.new("Blink")
    key.animation_data.action = blink
    kb = key.key_blocks["目_閉じ_左"]
    kb.value = 0.0
    kb.keyframe_insert("value", frame=1)
    kb.value = 1.0
    kb.keyframe_insert("value", frame=6)
    kb.value = 0.0
    if with_hidden:  # excluded object with its own animation: must not be listed
        bpy.ops.mesh.primitive_cube_add(size=0.2, location=(1.0, 0, 0.1))
        px = bpy.context.object
        px.name = "Proxy_Ref"
        px.animation_data_create()
        spin = bpy.data.actions.new("Proxy_Spin")
        px.animation_data.action = spin
        px.keyframe_insert("rotation_euler", frame=1)
        px.rotation_euler.z = 1.0
        px.keyframe_insert("rotation_euler", frame=10)
        px.hide_set(True)
        px.hide_render = True
    bpy.context.scene.frame_end = 40
    return body, arm


def build_single_material():
    reset()
    bpy.ops.mesh.primitive_cube_add()
    c = bpy.context.object
    c.name = "Box"
    smart_uv(c)
    c.data.materials.append(material("Only", (0.5, 0.5, 0.5)))
    c.data.materials.append(material("Never_Used", (0.9, 0.1, 0.1)))  # slot no face uses
    return c


def build_two_rigs_animated():
    build_features(with_hidden=False)
    for o in list(bpy.data.objects):
        if o.name.startswith("Ribbon"):
            bpy.data.objects.remove(o)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.duplicate(linked=False)
    for o in bpy.context.selected_objects:
        o.location.x += 2.0
        if o.type == "ARMATURE":
            o.name = "Rig_B"
            o.animation_data.action = keyframe_bone(o, "B_Dance", "Spine", (0.0, 0.4))
            for t in list(o.animation_data.nla_tracks):
                o.animation_data.nla_tracks.remove(t)
        elif o.type == "MESH" and o.data.shape_keys is not None and len(o.data.shape_keys.key_blocks) > 1:
            o.data.shape_keys.key_blocks[1].name = "B_only_key"
            o.data.shape_keys.animation_data_clear()
    for o in bpy.data.objects:
        if o.type == "ARMATURE" and o.name != "Rig_B":
            o.name = "Rig_A"


def main():
    a = args()
    out = os.path.abspath(a.out)
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)

    # 1 prop (UV, no rig) — textures on disk
    d1 = os.path.join(out, "f1_prop_uv_norig")
    os.makedirs(os.path.join(d1, "Texture"))
    build_lantern("file", os.path.join(d1, "Texture"))
    for img in bpy.data.images:
        if img.filepath:
            img.filepath = bpy.path.relpath(img.filepath_raw, start=d1)
    save(os.path.join(d1, "Lantern.blend"))

    # 2 + 3 humanoid with rig, multiple meshes/materials
    d3 = os.path.join(out, "f3_humanoid_rig")
    build_mannequin(True)
    save(os.path.join(d3, "Mannequin.blend"))

    # 6 multi-format + backup in one folder
    d6 = os.path.join(out, "f6_multiformat")
    os.makedirs(d6)
    build_mannequin(True)
    save(os.path.join(d6, "Doll_v1.2.blend"))
    export_fbx(os.path.join(d6, "Doll.fbx"))
    export_glb(os.path.join(d6, "Doll.glb"))
    shutil.copy(os.path.join(d6, "Doll_v1.2.blend"), os.path.join(d6, "Doll_backup.blend"))
    os.makedirs(os.path.join(d6, "Quest"))
    build_mannequin(False)
    save(os.path.join(d6, "Quest", "Doll_Quest.blend"))

    # 4 UV edge cases
    build_edge_uv()
    save(os.path.join(out, "f4_uv_edgecases", "UVCases.blend"))

    # 5 broken refs / topology issues
    d5 = os.path.join(out, "f5_broken_refs")
    build_broken_refs(d5)
    save(os.path.join(d5, "Broken.blend"))

    # 7 Japanese / spaces / emoji path
    d7 = os.path.join(out, "f7_日本語 フォルダ 🎀", "長い名前のサブフォルダ（テスト用） と 空白")
    build_lantern("pack")
    save(os.path.join(d7, "ランタン 作品.blend"))

    # 8 broken files
    d8 = os.path.join(out, "f8_broken_files")
    os.makedirs(d8)
    with open(os.path.join(d8, "corrupt.blend"), "wb") as f:
        f.write(b"BLENDER-v300" + os.urandom(2048))
    with open(os.path.join(d8, "corrupt.fbx"), "wb") as f:
        f.write(b"Kaydara FBX Binary  \x00" + os.urandom(1024))

    # 9 OBJ (mesh + UV only)
    d9 = os.path.join(out, "f9_obj")
    os.makedirs(d9)
    build_lantern("pack")
    bpy.ops.wm.obj_export(filepath=os.path.join(d9, "Lantern.obj"), export_materials=False)

    # 10 VRM 1.0 / 0.x (synthetic) + .vroid placeholder (unsupported, must be explained)
    d10 = os.path.join(out, "f10_vrm")
    os.makedirs(d10)
    build_mannequin(True)
    tmp_glb = os.path.join(d10, "_tmp.glb")
    export_glb(tmp_glb)
    glb_to_vrm(tmp_glb, os.path.join(d10, "Doll_vrm1.vrm"), "1.0")
    glb_to_vrm(tmp_glb, os.path.join(d10, "Doll_vrm0.vrm"), "0.x")
    os.remove(tmp_glb)
    d11 = os.path.join(out, "f11_vroid")
    os.makedirs(d11)
    with open(os.path.join(d11, "MyAvatar.vroid"), "wb") as f:
        f.write(b"PK\x03\x04 vroid placeholder")

    # 12 two independent rigs in one .blend (armature + skinned meshes each)
    d12 = os.path.join(out, "f12_two_rigs")
    build_mannequin(True)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.duplicate(linked=False)
    for o in bpy.context.selected_objects:
        o.location.x += 2.0
        if o.type == "ARMATURE":
            o.name = "Rig_B"
    for o in bpy.data.objects:
        if o.type == "ARMATURE" and o.name != "Rig_B":
            o.name = "Rig_A"
    save(os.path.join(d12, "TwoAvatars.blend"))

    # 13 shape keys / animations / materials (v7)
    d13 = os.path.join(out, "f13_features")
    build_features()
    save(os.path.join(d13, "Features.blend"))
    bpy.data.objects["Proxy_Ref"].hide_set(False)
    export_fbx_anim(os.path.join(d13, "Features.fbx"))
    export_glb_anim(os.path.join(d13, "Features.glb"))
    glb_to_vrm(os.path.join(d13, "Features.glb"), os.path.join(d13, "Features.vrm"), "1.0")
    build_single_material()
    save(os.path.join(out, "f13_single_material", "Single.blend"))
    build_two_rigs_animated()
    save(os.path.join(out, "f14_two_rigs_anim", "TwoAnimated.blend"))

    if a.sample:
        sd = os.path.abspath(a.sample)
        os.makedirs(sd, exist_ok=True)
        build_mannequin(True)
        save(os.path.join(sd, "MESHNOTE_Sample_Mannequin.blend"))
    print("FIXTURES_OK", out)


main()
