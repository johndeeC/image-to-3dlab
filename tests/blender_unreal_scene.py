"""Runs inside Blender for tests/test_blender_convert_and_combine.py: builds a small scene with
everything Save as can meet, makes an FBX from it with the real script (for Unreal, and plain),
then a USDZ and an OBJ, and prints what came out as one `RESULT::{json}` line.

    blender --background --factory-startup --python tests/blender_unreal_scene.py -- SCRIPTS_DIR WORK_DIR

The scene: a walking three-bone skeleton with a size, a place and a turn of its own; a skinned
body with a size and an offset; a hat riding a bone; a crate with a shape key (under two sized
empties when nested); a squashed box; a box whose place and size are keyed; two boxes sharing
one shape at two sizes. Their materials keep roughness and metallic the way a GLB does, as the
green and blue of one picture: two share a picture, one has it at half strength with a flat
blue, one has numbers and no picture, and one (when asked for) a picture with no pixels.
For OBJ one also wears a colour picture and a bumps picture, and (with no GLB between) two more
wear a colour picture each: a WEBP with see-through, and a PNG kept as a file on disk.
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
SOCKETS = ("Roughness", "Metallic")
SHINE = {}                                   # material -> socket -> the bytes its picture should hold, bottom row first
COLOUR = {}                                  # material -> its colour picture's bytes, four a pixel, bottom row first
WORN = ("Base Color", "Normal", *SOCKETS)    # where a material may wear a picture


def box(name, size=(1.0, 1.0, 1.0), rings=1):
    """A box standing on the ground, with `rings` loops up its height."""
    x, y, z = size
    verts = [(sx * x / 2, sy * y / 2, z * k / rings) for k in range(rings + 1) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    faces = [(0, 3, 2, 1), tuple(range(4 * rings, 4 * rings + 4))]
    faces += [(4 * k + i, 4 * k + (i + 1) % 4, 4 * k + 4 + (i + 1) % 4, 4 * k + 4 + i) for k in range(rings) for i in range(4)]
    data = bpy.data.meshes.new(name)
    data.from_pydata(verts, [], faces)
    data.uv_layers.new()
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def picture(name, width, height, green, blue):
    """A picture kept as numbers, not colour: its green and blue worked out from each pixel's place."""
    image = bpy.data.images.new(name, width, height, alpha=False, is_data=True)
    places = [(x, y) for y in range(height) for x in range(width)]
    image.pixels.foreach_set([c for x, y in places for c in (0.5, green(x, y) / 255, blue(x, y) / 255, 1.0)])
    image.pack()
    return image, [green(x, y) for x, y in places], [blue(x, y) for x, y in places]


def shiny(obj, name, image=None, rough=1.0):
    """A material on `obj`, wired the way Blender's GLB reader wires one: one picture, its green
    feeding roughness (`rough` times as strong) and its blue metallic. No picture: two numbers."""
    material = bpy.data.materials.new(name)
    if material.node_tree is None:
        material.use_nodes = True
    tree = material.node_tree
    shader = next(n for n in tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    obj.data.materials.append(material)
    if image is None:
        shader.inputs["Roughness"].default_value, shader.inputs["Metallic"].default_value = 0.3, 0.9
        return
    held, split = tree.nodes.new("ShaderNodeTexImage"), tree.nodes.new("ShaderNodeSeparateColor")
    held.image = image
    tree.links.new(held.outputs["Color"], split.inputs[0])
    tree.links.new(split.outputs["Blue"], shader.inputs["Metallic"])
    if rough == 1.0:
        tree.links.new(split.outputs["Green"], shader.inputs["Roughness"])
    else:
        times = tree.nodes.new("ShaderNodeMath")
        times.operation, times.inputs[1].default_value = "MULTIPLY", rough
        tree.links.new(split.outputs["Green"], times.inputs[0])
        tree.links.new(times.outputs[0], shader.inputs["Roughness"])


def rgba(image):
    """A picture's bytes, four to a pixel (red, green, blue, see-through), bottom row first."""
    flat, step = [round(v * 255) for v in image.pixels[:]], image.channels
    return [(flat[i:i + step] * 3)[:3] + [255] if step < 4 else flat[i:i + 4] for i in range(0, len(flat), step)]


def drawn(name, width, height, pixel, numbers=False):
    """A picture kept in the scene, each pixel `pixel(x, y)`: four bytes."""
    image = bpy.data.images.new(name, width, height, alpha=True, is_data=numbers)
    image.pixels.foreach_set([c / 255 for y in range(height) for x in range(width) for c in pixel(x, y)])
    return image


def wear(name, colour, bumps=None):
    """Wire a colour picture, and a bumps one, into a material, the way Blender's GLB reader does."""
    tree = bpy.data.materials[name].node_tree
    shader = next(n for n in tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    held = tree.nodes.new("ShaderNodeTexImage")
    held.image = colour
    tree.links.new(held.outputs["Color"], shader.inputs["Base Color"])
    COLOUR[name] = rgba(colour)
    if bumps is not None:
        under, tilt = tree.nodes.new("ShaderNodeTexImage"), tree.nodes.new("ShaderNodeNormalMap")
        under.image = bumps
        tree.links.new(under.outputs["Color"], tilt.inputs["Color"])
        tree.links.new(tilt.outputs["Normal"], shader.inputs["Normal"])


def build(nested, lost=False, painted=False, loose=False):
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
    shared, green, blue = picture("Shared", 8, 4, lambda x, y: 16 * x + 2 * y, lambda x, y: 255 - 30 * y - x)
    shiny(body, "Steel", shared)
    shiny(crate, "Brass", shared)
    SHINE["Steel"] = SHINE["Brass"] = dict(zip(SOCKETS, (green, blue), strict=True))
    halved, green, blue = picture("Halved", 4, 4, lambda x, y: 40 * x + 20 * y, lambda x, y: 0)
    shiny(hat, "Felt", halved, rough=0.5)
    SHINE["Felt"] = dict(zip(SOCKETS, ([g // 2 for g in green], blue), strict=True))
    shiny(flat, "Paint")
    if lost:                                     # a GLB cannot be written with it, so only where there is none between
        gone = bpy.data.images.new("Gone", 4, 4)
        gone.source, gone.filepath = "FILE", "//gone.png"
        shiny(slider, "Lost", gone)
    if painted:                                  # a colour picture and a bumps one, packed as a GLB's are
        coat = drawn("Coat", 16, 8, lambda x, y: (10 * x + y, 200 - 5 * x, 30 * y, 255))
        dents = drawn("Dents", 8, 8, lambda x, y: (120 + x, 120 + y, 255, 255), numbers=True)
        coat.pack()
        dents.pack()
        wear("Steel", coat, dents)
    if loose:                                    # what a GLB of ours never holds, and a scene may
        stripe = drawn("Stripe", 8, 8, lambda x, y: (30 * x, 30 * y, 90, 128 + 16 * x))
        stripe.file_format = "WEBP"
        stripe.filepath_raw = str(Path(WORK) / "stripe.webp")
        stripe.save()
        webp = bpy.data.images.load(stripe.filepath_raw)
        webp.name = "Stripe (see-through).webp"
        webp.pack()
        assert bytes(webp.packed_file.data[:4]) == b"RIFF", "the scene's WEBP is not one"
        bpy.data.images.remove(stripe)
        wear("Felt", webp)
        tile = drawn("Tile", 4, 4, lambda x, y: (60 * x, 60 * y, 7, 255))
        tile.file_format = "PNG"
        tile.filepath_raw = str(Path(WORK) / "tile.png")
        tile.save()                              # now a file on disk, and nothing packed in the scene
        assert tile.packed_file is None and tile.source == "FILE", "the scene's file picture is packed"
        wear("Paint", tile)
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


def shine():
    """What each material of the open scene has on its two shine sockets: a number, or a picture
    and how far its pixels are, in 255ths, from the ones it should hold."""
    out = {}
    for material in bpy.data.materials:
        shader = next(n for n in material.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
        for socket in SOCKETS:
            fed = shader.inputs[socket]
            image = fed.links[0].from_node.image if fed.is_linked and fed.links[0].from_node.bl_idname == "ShaderNodeTexImage" else None
            if not fed.is_linked:
                out[f"{material.name} {socket}"] = round(fed.default_value, 4)
            elif image is None or not image.size[0]:
                out[f"{material.name} {socket}"] = "not a picture"
            else:
                got = [round(v * 255) for v in image.pixels[:][0::image.channels]]
                want = SHINE[material.name][socket]
                out[f"{material.name} {socket}"] = {"gap": max(abs(a - b) for a, b in zip(got, want, strict=True)),
                                                    "numbers": image.colorspace_settings.name == "Non-Color"}
    return out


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
    build(nested, lost=True)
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


def as_usdz():
    """The scene saved as USDZ, and what is in the file."""
    import zipfile

    build(False)
    usdz = Path(WORK) / "scene.usdz"
    convert.save_scene(bpy, usdz)
    with zipfile.ZipFile(usdz) as packed:
        return {"inside": packed.namelist(), "bytes": usdz.stat().st_size}


def box_round():
    """The box round every mesh as it is drawn now: its low corner and its high one."""
    graph = bpy.context.evaluated_depsgraph_get()
    points = []
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            seen = obj.evaluated_get(graph)
            mesh = seen.to_mesh()
            points += [seen.matrix_world @ v.co for v in mesh.vertices]
            seen.to_mesh_clear()
    return [[min(p[i] for p in points) for i in range(3)], [max(p[i] for p in points) for i in range(3)]]


def worn(material, socket):
    """The picture a material wears on a socket: wired straight in, or through a bumps node."""
    shader = next(n for n in material.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    fed = shader.inputs[socket]
    node = fed.links[0].from_node if fed.is_linked else None
    if node is not None and node.bl_idname == "ShaderNodeNormalMap":
        node = node.inputs["Color"].links[0].from_node if node.inputs["Color"].is_linked else None
    return node.image if node is not None and node.bl_idname == "ShaderNodeTexImage" else None


def obj_facts(obj, source_box):
    """What the OBJ's .mtl says, what lies beside it, and how far the OBJ read back is from the source."""
    text = obj.with_suffix(".mtl").read_text(encoding="utf-8")
    maps, last = {}, None
    for words in (line.split() for line in text.splitlines()):
        if words[:1] == ["newmtl"]:
            last = maps.setdefault(words[1], [])
        elif words and words[0].startswith("map_"):
            last.append(words[0])
    named = convert.mtl_pictures(text)
    heads = {n: convert.picture_ending((obj.parent / n).read_bytes()[:16]) if (obj.parent / n).is_file() else "missing" for n in named}
    folder = sorted(p.name for p in obj.parent.iterdir())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=str(obj))
    back = box_round()
    sizes, gaps = {}, {}
    for material in bpy.data.materials:
        sizes[material.name] = {s: list(worn(material, s).size) for s in WORN if worn(material, s) is not None}
        colour = worn(material, "Base Color")
        if colour is not None:
            gaps[material.name] = max(abs(a - b) for p, q in zip(rgba(colour), COLOUR[material.name], strict=True)
                                      for a, b in zip(p, q, strict=True))
    return {"maps": {k: sorted(v) for k, v in maps.items()}, "named": named, "heads": heads, "folder": folder,
            "box_gap_mm": max(abs(a - b) for low, high in zip(source_box, back, strict=True) for a, b in zip(low, high, strict=True)) * 1000,
            "sizes": sizes, "colour_gap": gaps, "shine": shine()}


def as_obj():
    """The real script, GLB in and OBJ out, then the OBJ read back beside the scene the script saved."""
    build(False, painted=True)
    glb, obj = str(Path(WORK) / "painted.glb"), Path(WORK) / "obj" / "painted.obj"
    bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sys.argv = ["blender", "--", glb, str(obj)]
    assert convert.main() == 0
    return obj_facts(obj, box_round())


def obj_straight():
    """Saved as OBJ with no GLB between, with the pictures a GLB of ours never holds: a WEBP, a
    PNG kept as a file on disk, and one with no pixels."""
    build(False, lost=True, painted=True, loose=True)
    obj = Path(WORK) / "obj straight" / "loose.obj"
    obj.parent.mkdir()
    convert.save_scene(bpy, obj)
    made = obj_facts(obj, box_round())
    return made | {"tile_copied": (obj.parent / "Tile.png").read_bytes() == (Path(WORK) / "tile.png").read_bytes()}


def facts(fbx, source):
    """What the FBX says of itself, and how far its picture and its shine are from `source`."""
    root, _ = parse_fbx.parse(fbx)
    scales, turned = {}, {}
    objects = next(e for e in root.elems if e.id == b"Objects").elems
    inside = sorted(e.props[1].split(b"\x00")[0].decode() for e in objects
                    if e.id == b"Video" and any(c.id == b"Content" and c.props and len(c.props[0]) for c in e.elems))
    for model in (e for e in objects if e.id == b"Model"):
        name = model.props[1].split(b"\x00")[0].decode()
        found = {p.props[0]: list(p.props[4:]) for block in model.elems if block.id == b"Properties70" for p in block.elems}
        scales[name] = found.get(b"Lcl Scaling", [1.0, 1.0, 1.0])
        turned[name] = b"Lcl Rotation" in found
    settings = next(e for e in root.elems if e.id == b"GlobalSettings")
    unit = next(p.props[4] for block in settings.elems for p in block.elems if p.props[0] == b"UnitScaleFactor")
    gap = worst(source, read(fbx)) * 1000            # and leaves the FBX open, for shine() to look at
    return {"sized": sorted(n for n, s in scales.items() if max(abs(v - 1.0) for v in s) > 1e-4), "nodes": len(scales),
            "unit": unit, "armature": "Armature" in scales, "twin_turned": turned["TwinA"],
            "picture_gap_mm": gap, "shine": shine(), "shine_pictures": [n for n in inside if n.endswith(("_roughness", "_metallic"))]}


if __name__ == "__main__":
    print("RESULT::" + json.dumps({"scene": in_the_scene(), "nested": through_the_script(True), "flat": through_the_script(False),
                                   "nested straight": straight_out(True), "flat straight": straight_out(False),
                                   "plain": through_the_script(False, unreal=False), "usdz": as_usdz(),
                                   "obj": as_obj(), "obj straight": obj_straight()}))
