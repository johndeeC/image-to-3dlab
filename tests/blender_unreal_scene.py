"""Runs inside Blender for tests/test_blender_convert_and_combine.py: builds a small scene with
everything Save as can meet, makes an FBX for Unreal from it with the real script, and prints
what came out as one `RESULT::{json}` line.

    blender --background --factory-startup --python tests/blender_unreal_scene.py -- SCRIPTS_DIR WORK_DIR

The scene: a walking three-bone skeleton with a size, a place and a turn of its own; a skinned
body with a size and an offset; a hat riding a bone; a crate with a shape key (under two sized
empties when nested); a squashed box; a box whose place and size are keyed; two boxes sharing
one shape at two sizes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy
from mathutils import Matrix

SCRIPTS, WORK = sys.argv[sys.argv.index("--") + 1:][:2]
sys.path.insert(0, SCRIPTS)
import blender_convert as convert
from io_scene_fbx import parse_fbx

FRAMES = (1, 5, 10, 15, 20)                  # the keyed ones, and two between: where thinned keys show
BONES = ("root", "mid", "tip")


def box(name, size=(1.0, 1.0, 1.0), rings=1):
    """A box standing on the ground, with `rings` loops up its height."""
    x, y, z = size
    verts = [(sx * x / 2, sy * y / 2, z * k / rings) for k in range(rings + 1) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    faces = [(0, 3, 2, 1), tuple(range(4 * rings, 4 * rings + 4))]
    faces += [(4 * k + i, 4 * k + (i + 1) % 4, 4 * k + 4 + (i + 1) % 4, 4 * k + 4 + i) for k in range(rings) for i in range(4)]
    data = bpy.data.meshes.new(name)
    data.from_pydata(verts, [], faces)
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def build(nested):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps, scene.frame_start, scene.frame_end = 30, FRAMES[0], FRAMES[-1]
    arm = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
    scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    last = None
    for i, name in enumerate(BONES):
        bone = arm.data.edit_bones.new(name)
        bone.head, bone.tail = (0, 0, 0.5 * i), (0, 0, 0.5 * (i + 1))
        bone.parent, last = last, bone
    bpy.ops.object.mode_set(mode="OBJECT")
    arm.location, arm.rotation_euler, arm.scale = (0.5, 0.2, 0.0), (0, 0, 0.3), (2, 2, 2)
    body = box("Body", (0.3, 0.3, 1.5), rings=6)
    for name in BONES:
        body.vertex_groups.new(name=name)
    for v in body.data.vertices:                 # each point follows the bone at its height, and a little the next
        h = min(v.co.z / 0.5, 2.999)
        body.vertex_groups[int(h)].add([v.index], 1.0 - (h - int(h)) * 0.5, "REPLACE")
        if int(h) < 2:
            body.vertex_groups[int(h) + 1].add([v.index], (h - int(h)) * 0.5, "REPLACE")
    body.parent = arm
    body.matrix_parent_inverse = Matrix.Translation((0.1, 0, 0)) @ Matrix.Scale(2.0, 4)
    body.scale, body.location = (0.5, 0.5, 0.5), (-0.1, 0, 0)
    body.modifiers.new("Armature", "ARMATURE").object = arm
    hat = box("Hat", (0.6, 0.6, 0.2))
    hat.parent, hat.parent_type, hat.parent_bone = arm, "BONE", "tip"
    hat.scale, hat.location = (0.3, 0.3, 0.3), (0, 0.1, 0)
    for frame, travel, bend in ((1, 0.0, 0.0), (10, 1.5, 0.9), (20, 3.0, -0.4)):    # 3 of its own units: 6 m
        arm.pose.bones["root"].location = (0, travel, 0)
        arm.pose.bones["root"].keyframe_insert("location", frame=frame)
        arm.pose.bones["mid"].rotation_mode = "XYZ"
        arm.pose.bones["mid"].rotation_euler = (bend, 0, 0)
        arm.pose.bones["mid"].keyframe_insert("rotation_euler", frame=frame)
    for frame, lean in ((1, 1.0), (20, 1.03)):   # a slow lean: steps small enough for Blender's FBX writer to thin
        arm.pose.bones["tip"].rotation_mode = "XYZ"
        arm.pose.bones["tip"].rotation_euler = (lean, 0, 0)
        arm.pose.bones["tip"].keyframe_insert("rotation_euler", frame=frame)
    crate = box("Crate")
    crate.location, crate.rotation_euler, crate.scale = (0.3, 0, 0), (0, 0.5, 0), (2, 2, 2)
    crate.shape_key_add(name="Basis")
    bulge = crate.shape_key_add(name="Bulge")
    for point in bulge.data:
        point.co = point.co * 1.5
    bulge.value = 0.5
    group = bpy.data.objects.new("Group", None)
    scene.collection.objects.link(group)
    group.location, group.rotation_euler, group.scale = (1, 2, 0.5), (0.2, 0, 0.7), (0.5, 0.5, 0.5)
    crate.parent = group
    if nested:                                   # the three ways a node hangs two deep
        inner = bpy.data.objects.new("Inner", None)
        scene.collection.objects.link(inner)
        inner.parent, inner.location, inner.scale = group, (0.4, 0, 0), (3, 3, 3)
        crate.parent = inner
        buckle = box("Buckle", (0.2, 0.2, 0.2))
        buckle.parent, buckle.location, buckle.rotation_euler = body, (0.3, 0.1, 0.8), (0.4, 0, 0.2)
        tag = box("Tag", (0.1, 0.1, 0.1))
        tag.parent, tag.location, tag.rotation_euler = hat, (0.2, 0, 0.3), (0.3, 0.2, 0)
    flat = box("Flat")
    flat.location, flat.scale = (-2, 0, 0), (1, 2, 1)
    slider = box("Slider")
    for frame, x in ((1, 0.0), (20, 2.0)):
        slider.location, slider.scale = (x, -3, 0), (1.5, 1.5, 1.5)
        slider.keyframe_insert("location", frame=frame)
        slider.keyframe_insert("scale", frame=frame)
    twin = box("TwinA")
    twin.location = (0, 4, 0)
    other = bpy.data.objects.new("TwinB", twin.data)
    scene.collection.objects.link(other)
    other.location, other.scale = (2, 4, 0), (3, 3, 3)
    bpy.context.view_layer.update()


def measure():
    """Every mesh's points as they are drawn (skinned, shape keys on) and every bone's head, in
    the world, at five frames."""
    scene, out = bpy.context.scene, {}
    for frame in FRAMES:
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        for obj in bpy.data.objects:
            seen = obj.evaluated_get(graph)
            if obj.type == "MESH":
                mesh = seen.to_mesh()
                out[f"{obj.name}@{frame}"] = [seen.matrix_world @ v.co for v in mesh.vertices]
                seen.to_mesh_clear()
            elif obj.type == "ARMATURE":
                out[f"bones@{frame}"] = [seen.matrix_world @ seen.pose.bones[n].head for n in BONES]
    return out


def worst(a, b, times=1.0):
    """The biggest gap between two measures, the first made `times` bigger."""
    assert a.keys() == b.keys(), (sorted(a), sorted(b))
    return max((p * times - q).length for k in a for p, q in zip(a[k], b[k], strict=True))


def read(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.endswith(".glb"):
        bpy.context.scene.render.fps = convert.clip_fps(Path(path).read_bytes())
        known = set(bpy.ops.import_scene.gltf.get_rna_type().properties.keys())
        bpy.ops.import_scene.gltf(filepath=path, **convert.import_options(known))
        for obj in bpy.data.objects:             # a move read in may be parked, not playing
            parked = obj.animation_data.nla_tracks if obj.animation_data and not obj.animation_data.action else []
            if parked:
                obj.animation_data.action = parked[0].strips[0].action
    else:
        bpy.ops.import_scene.fbx(filepath=path)
    return measure()


def in_the_scene():
    """Sized in place: everything 100 times bigger, and only what cannot be folded keeps a size."""
    build(nested=True)
    before = measure()
    kept = convert.size_for_unreal(bpy)
    bpy.context.view_layer.update()
    sizes = {o.name: max(abs(s - 1.0) for s in (o.matrix_parent_inverse @ o.matrix_basis).to_scale()) for o in bpy.data.objects}
    return {"kept": sorted(kept), "grown_gap_cm": worst(before, measure(), convert.CM),
            "sized": sorted(n for n, off in sizes.items() if off > 1e-4),
            "unit": round(bpy.context.scene.unit_settings.scale_length, 6),
            "travel_m": round((before["bones@20"][0] - before["bones@1"][0]).length, 3)}


def straight_out(nested):
    """The scene as built, saved as FBX for Unreal with no GLB between, so every node still hangs
    where it was put (a GLB re-hangs what hangs on a skinned mesh)."""
    build(nested)
    source = measure()
    fbx = Path(WORK) / f"straight{nested:d}.fbx"
    convert.save_scene(bpy, fbx, unreal=True)
    return facts(str(fbx), source)


def through_the_script(nested, unreal=True):
    """The real script, GLB in and FBX out (for Unreal, or plain), then the FBX read back beside the GLB."""
    build(nested)
    glb, fbx = str(Path(WORK) / f"scene{nested:d}.glb"), str(Path(WORK) / f"scene{nested:d}{unreal:d}.fbx")
    bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB", export_animations=True, export_animation_mode="SCENE",
                              export_optimize_animation_size=True)        # a still channel keeps two keys: the crate's comes first
    source = read(glb)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sys.argv = ["blender", "--", glb, fbx, *(["--unreal"] if unreal else [])]
    assert convert.main() == 0
    return {"fps": bpy.context.scene.render.fps, "first_track_keys": len(convert.key_times(Path(glb).read_bytes())[0])} | facts(fbx, source)


def facts(fbx, source):
    """What the FBX says of itself, and how far its picture is from `source`."""
    root, _ = parse_fbx.parse(fbx)
    scales, turned = {}, {}
    for model in (e for e in next(e for e in root.elems if e.id == b"Objects").elems if e.id == b"Model"):
        name = model.props[1].split(b"\x00")[0].decode()
        found = {p.props[0]: list(p.props[4:]) for block in model.elems if block.id == b"Properties70" for p in block.elems}
        scales[name] = found.get(b"Lcl Scaling", [1.0, 1.0, 1.0])
        turned[name] = b"Lcl Rotation" in found
    settings = next(e for e in root.elems if e.id == b"GlobalSettings")
    unit = next(p.props[4] for block in settings.elems for p in block.elems if p.props[0] == b"UnitScaleFactor")
    return {"sized": sorted(n for n, s in scales.items() if max(abs(v - 1.0) for v in s) > 1e-4), "nodes": len(scales),
            "unit": unit, "armature": "Armature" in scales, "twin_turned": turned["TwinA"],
            "picture_gap_mm": worst(source, read(fbx)) * 1000}


if __name__ == "__main__":
    print("RESULT::" + json.dumps({"scene": in_the_scene(), "nested": through_the_script(True), "flat": through_the_script(False),
                                   "nested straight": straight_out(True), "flat straight": straight_out(False),
                                   "plain": through_the_script(False, unreal=False)}))
