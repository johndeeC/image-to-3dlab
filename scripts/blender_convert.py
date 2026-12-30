"""Save a 3D model in another file type (FBX, OBJ or USDZ), headless, textures inside.

Run (headless): blender --background --python-exit-code 1 --factory-startup --python scripts/blender_convert.py -- IN.glb OUT.fbx [--unreal]

The type follows OUT's extension. FBX keeps a rig and its moves, with the textures packed
into the file; OBJ is shape and pictures only; USDZ is for Apple's Quick Look and Reality
Composer, and keeps a rig and its move too. The canvas's Save as box runs this.

An OBJ is several files: OUT.obj, OUT.mtl, and the pictures the .mtl names, written beside it
as PNG or JPEG (any other kind is written again as PNG). Keep them in one folder. The .mtl
names each picture by its file name alone, so the folder can be moved anywhere.

A GLB keeps roughness and metallic as two channels of one picture, which Blender's FBX and OBJ
writers do not follow. So for those each gets a grey picture of its own first, an exact copy.

A move keeps its own frame rate: Blender starts at 24 frames a second and would otherwise
re-time a 30-a-second move onto 24. And the little spheres Blender draws bones with on import
are left out, so they do not end up in the saved file as an extra mesh.

`--unreal` after OUT.fbx makes "FBX for Unreal": sized and turned for Unreal Engine, so moves
play at the right size. Pick it if the model goes into Unreal. Blender counts in metres and
Unreal in centimetres. A plain FBX bridges that with a x100 on its top node, which Unreal puts
into the skeleton but not into a move's keys, so the move plays 100 times too small. This one
writes centimetres into the shapes, the bones and the keys themselves, leaves every node at
size 1, and turns the model to face the way Unreal's own characters do. The plain FBX keeps
its x100, for everything else that reads one. Both keep every frame of a move.
"""

from __future__ import annotations

import itertools
import json
import math
import re
import struct
import sys
import zlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

FORMATS = {".fbx": "FBX", ".obj": "OBJ", ".usdz": "USDZ"}
UNREAL = "--unreal"
UNREAL_NAME = "FBX for Unreal"
CM = 100.0                      # Unreal counts in centimetres, Blender in metres
PLACES = ("location", "delta_location")        # a node's keyed place; its turn and size never grow
NODE_KEYS = (*PLACES, "rotation_quaternion", "rotation_euler", "rotation_axis_angle", "scale",
             "delta_rotation_quaternion", "delta_rotation_euler", "delta_scale")
TURNED = ("MESH", "CURVE", "SURFACE", "FONT", "META", "EMPTY")     # what Blender's FBX writer bakes a turn into
GLB_MAGIC, JSON_CHUNK, BIN_CHUNK = 0x46546C67, 0x4E4F534A, 0x004E4942
FLOAT = 5126                    # glTF's number for 32-bit floats, the only type key times come in
RATES = range(1, 241)           # frames a second a move may be keyed at
ON_FRAME = 0.01                 # how near a whole frame a key must fall to count as on it
SHINE = {"Roughness": "roughness", "Metallic": "metallic"}     # the shader's two shine sockets, and what a picture for each is called
CHANNELS = {"Red": 0, "Green": 1, "Blue": 2}
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_KINDS = {1: 0, 3: 2, 4: 6}  # bytes a pixel -> PNG's number for grey, colour, colour with see-through
WHOLE_PICTURE_EFFORT = 6        # a 4096 colour picture packs in 2.5 s; at 9 it takes 13 s to come out 2% smaller
OLD_ENDINGS = {"png", "jpg", "jpeg", "webp", "tga", "bmp", "tif", "tiff"}       # what a picture's name may end in
MTL_PICTURE_LINES = ("bump", "disp", "decal", "refl", "norm")                   # and every line that starts map_


def key_times(glb: bytes) -> list[list[float]]:
    """The key times of every move in a GLB, one list per track. Tracks that share their times,
    as most do, are read once. Raises when the file is not one this can read."""
    magic, _, total = struct.unpack_from("<III", glb, 0)
    if magic != GLB_MAGIC:
        raise ValueError("not a GLB")
    document, binary, at = {}, b"", 12
    while at + 8 <= min(total, len(glb)):
        size, kind = struct.unpack_from("<II", glb, at)
        chunk = glb[at + 8:at + 8 + size]
        if kind == JSON_CHUNK:
            document = json.loads(chunk)
        elif kind == BIN_CHUNK:
            binary = chunk
        at += 8 + size
    tracks = []
    for index in dict.fromkeys(sampler["input"] for move in document.get("animations", []) for sampler in move["samplers"]):
        accessor = document["accessors"][index]
        view = document["bufferViews"][accessor["bufferView"]]
        if accessor["componentType"] != FLOAT:
            raise ValueError("key times are not floats")
        start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        step = view.get("byteStride") or 4
        tracks.append([struct.unpack_from("<f", binary, start + i * step)[0] for i in range(accessor["count"])])
    return tracks


def keyed_rate(tracks: list[list[float]]) -> int | None:
    """Frames a second a move was keyed at, from its tracks' key times: the slowest rate that
    puts every key on a whole frame, so a bake at that rate misses none. When no rate does (a
    key off the beat, a rate that is not a whole number), the usual gap of the busiest track.
    None when the keys cannot tell."""
    tracks = [[t for t in track if math.isfinite(t)] for track in tracks]
    times = sorted({t for track in tracks for t in track})
    if len(times) < 2:
        return None
    for fps in RATES:
        if all(abs(t * fps - round(t * fps)) <= ON_FRAME for t in times):
            return fps
    gaps = sorted(b - a for a, b in itertools.pairwise(max(tracks, key=len)) if b > a)
    if not gaps or gaps[len(gaps) // 2] * RATES[-1] < 0.5:
        return None
    fps = round(1.0 / gaps[len(gaps) // 2])        # the usual gap, not one odd one
    return fps if fps in RATES else None


def clip_fps(glb: bytes) -> int | None:
    """Frames a second a GLB's moves were keyed at, read from every track: the first may be a
    still one with two keys. None when there is no move, or the file is not one this can read."""
    try:
        return keyed_rate(key_times(glb))
    except (KeyError, IndexError, TypeError, ValueError, struct.error):
        return None


def import_options(known: set[str]) -> dict[str, bool]:
    """What to ask Blender's GLB reader for, out of what this Blender knows (`known`): no
    bone spheres, where it can be told (older ones cannot, and are left as they were)."""
    return {"disable_bone_shape": True} if "disable_bone_shape" in known else {}


def parse_args(argv: list[str]) -> tuple[Path, Path, bool]:
    """IN, OUT and whether it is for Unreal, from Blender's command line (everything after `--`)."""
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    unreal = argv[2:] == [UNREAL]
    if len(argv) != (3 if unreal else 2):
        raise SystemExit(f"usage: ... -- IN.glb OUT.(fbx|obj|usdz) [{UNREAL}]")
    source, destination = Path(argv[0]), Path(argv[1])
    if destination.suffix.lower() not in FORMATS:
        raise SystemExit(f"OUT must end in one of {', '.join(FORMATS)}")
    if unreal and destination.suffix.lower() != ".fbx":
        raise SystemExit(f"{UNREAL} goes with an .fbx OUT")
    return source, destination, unreal


def kind_name(kind: str, unreal: bool = False) -> str:
    """What a file type is called, everywhere it is named."""
    return UNREAL_NAME if unreal else FORMATS[kind]


def export_options(kind: str, unreal: bool = False, *, bake_turn: bool = True) -> dict[str, Any]:
    """What Blender's writer for `kind` is asked for. Either FBX keeps every frame of a move as
    it is: left to thin them, Blender lets the bones drift from the source by millimetres. For
    Unreal: centimetres with no size left on a node, turned to face Unreal's way (the turn baked
    into the shapes when `bake_turn`, else left on the top nodes)."""
    if kind == ".obj":              # pictures named by file name alone; roughness and metal in the words made for them
        return {"path_mode": "STRIP", "export_materials": True, "export_pbr_extensions": True}
    if kind == ".usdz":
        return {}                   # depends on the Blender: usd_options
    options: dict[str, Any] = {"path_mode": "COPY", "embed_textures": True, "add_leaf_bones": False, "bake_anim": True,
                               "bake_anim_simplify_factor": 0.0}
    if unreal:
        options |= {"apply_scale_options": "FBX_SCALE_NONE", "apply_unit_scale": True, "bake_space_transform": bake_turn,
                    "axis_forward": "Z", "axis_up": "Y"}
    return options


def usd_options(known: set[str], moving: bool = False) -> dict[str, Any]:
    """Ask Blender's USD writer to put the pictures in the file, in the words this Blender knows.
    Blender 5 dropped `export_textures` for `export_textures_mode`; asked for the old one, it
    stops before writing anything. `moving`: the scene has a move, so ask for it too. Left
    unasked, the writer keeps the first pose only."""
    options: dict[str, Any] = {}
    if "export_textures_mode" in known:
        options["export_textures_mode"] = "NEW"
    elif "export_textures" in known:
        options["export_textures"] = True
    if moving and "export_animation" in known:
        options["export_animation"] = True
    return options


def move_span(ranges: Sequence[Sequence[float]]) -> tuple[int, int] | None:
    """The frames every move fits in, first to last, from each move's own (first, last). None
    when nothing moves: no move, or one that is a single pose."""
    spans = [(math.floor(first), math.ceil(last)) for first, last in ranges if last > first]
    return (min(first for first, _ in spans), max(last for _, last in spans)) if spans else None


def only_known(options: dict[str, Any], known: set[str]) -> dict[str, Any]:
    """`options` without what this Blender's writer does not know (`known`): asked for one of
    those, it stops before writing anything."""
    return {name: value for name, value in options.items() if name in known}


def picture_ending(data: bytes) -> str | None:
    """The file ending of a picture that goes into an OBJ's folder as it is, told by its first
    bytes: PNG or JPEG. None for any other kind (WEBP, say, which OBJ readers rarely take)."""
    if data.startswith(PNG_MAGIC):
        return ".png"
    return ".jpg" if data.startswith(JPEG_MAGIC) else None


def picture_file(name: str, ending: str, taken: set[str]) -> str:
    """A file name for the picture called `name`: plain letters only (an .mtl cannot name a file
    with a space in it), `ending` in place of any it had, and unlike every name in `taken`
    (lower case: some disks cannot tell A from a)."""
    stem, _, old = name.rpartition(".")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem if old.lower() in OLD_ENDINGS else name).strip("_") or "picture"
    file, n = f"{stem}{ending}", 2
    while file.lower() in taken:
        file, n = f"{stem}_{n}{ending}", n + 1
    return file


def mtl_pictures(text: str) -> list[str]:
    """The picture files an .mtl names, each once, in the order met. A picture line reads
    `map_Kd [options] FILE`: the file comes last."""
    lines = [line.split() for line in text.splitlines()]
    return list(dict.fromkeys(words[-1] for words in lines if len(words) > 1
                              and (words[0].lower().startswith("map_") or words[0].lower() in MTL_PICTURE_LINES)))


def turn_bakes(nodes: dict[str, tuple[str, str | None]]) -> bool:
    """Whether Blender's FBX writer can bake the turn into the shapes. `nodes` is name ->
    (type, parent's name). It bakes into meshes and empties, never skeletons, and gets a node
    wrong when its parent takes the turn too and has a parent of its own: that node comes out
    turned twice. Seen in Blender 5.3 on a prop under two empties, a mesh hung on a skinned
    mesh, and a mesh hung on one that rides a bone."""
    def takes(name: str | None) -> bool:
        return name in nodes and nodes[name][0] in TURNED

    return not any(takes(name) and takes(parent) and nodes[parent][1] is not None
                   for name, (_, parent) in nodes.items() if parent in nodes)


def curve_factor(data_path: str, *, here: float, bones: float) -> float:
    """How much a keyed curve's values grow: a node's place by what grew around it (`here`), a
    bone's place by what its skeleton grew (`bones`). Turns, sizes and all else stay."""
    if data_path in PLACES:
        return here
    if data_path.startswith("pose.bones[") and data_path.endswith("].location"):
        return bones
    return 1.0


def even_scale(scale: Sequence[float], tolerance: float = 1e-4) -> float | None:
    """The one number a size is when it is the same all round, which can be folded into the
    shape. None for a squash, a mirror or nothing at all: those stay on the node."""
    low, high = min(scale), max(scale)
    if low <= 0.0 or high - low > tolerance * high:
        return None
    return 1.0 if high - 1.0 <= tolerance and 1.0 - low <= tolerance else sum(scale) / len(scale)


def action_curves(action, objects) -> list[tuple[list, list]]:
    """An action's curves beside the things they move: [(users, curves)]. Blender 4.4 on keeps
    them by slot; before that an action had one list, moving whatever wore it."""
    if not hasattr(action, "layers"):
        return [([o for o in objects if o.animation_data and o.animation_data.action == action], list(action.fcurves))]
    slots = {slot.handle: slot for slot in action.slots}
    return [(list(slots[bag.slot_handle].users()) if bag.slot_handle in slots else [], list(bag.fcurves))
            for layer in action.layers for strip in layer.strips for bag in strip.channelbags]


def size_for_unreal(bpy, factor: float = CM) -> list[str]:
    """Make every length `factor` times bigger, in the data rather than on the nodes: shapes,
    bones, places and keyed places grow, and a node's own size is folded in, so each node is
    left at size 1 and the picture is the same. Returns the nodes that keep a size (a squash, a
    mirror or a keyed one cannot be folded). The scene's unit becomes 1/factor of a metre."""
    from mathutils import Matrix

    objects = list(bpy.data.objects)
    curves = [pair for action in bpy.data.actions for pair in action_curves(action, objects)]
    keyed = {user.name for users, found in curves if any(c.data_path in NODE_KEYS for c in found)
             for user in users if isinstance(user, bpy.types.Object)}
    grown: dict[str, tuple[float, float]] = {}        # node -> (what grew around it, what grew inside it)
    kept: list[str] = []

    def grow(obj, here: float) -> None:
        local = obj.matrix_parent_inverse @ obj.matrix_basis
        place, turn, size = local.decompose()
        even = even_scale(tuple(size))
        plain = Matrix.LocRotScale(place, turn, size)       # the same again unless it is sheared
        sheared = max(abs(a - b) for row, other in zip(local, plain, strict=True) for a, b in zip(row[:3], other[:3], strict=True))
        inside = here
        if obj.name not in keyed and even is not None and sheared <= 1e-5 * max(size):
            obj.matrix_parent_inverse = Matrix.Identity(4)
            obj.matrix_basis = Matrix.LocRotScale(place * here, turn, None)
            inside = here * even
        else:                                   # keep its size and its keys; only its place grows
            offset = obj.matrix_parent_inverse.copy()
            offset.translation *= here
            obj.matrix_parent_inverse = offset
            obj.location = obj.location * here
            obj.delta_location = obj.delta_location * here
            if even != 1.0:
                kept.append(obj.name)
        data = obj.data
        if data is not None and hasattr(data, "transform"):
            if data.users > 1:                  # shared with another node, which may grow by another amount
                data = obj.data = data.copy()
            if obj.type == "ARMATURE":
                data.transform(Matrix.Scale(inside, 4))
                for bone in obj.pose.bones:
                    bone.location = bone.location * inside
            else:
                data.transform(Matrix.Scale(inside, 4), shape_keys=True)
        grown[obj.name] = (here, inside)
        for child in obj.children:
            grow(child, inside)

    for obj in objects:
        if obj.parent is None:
            grow(obj, factor)
    for users, found in curves:                 # scaling a skeleton grows its bones, not how far they travel
        here, bones = next((grown[u.name] for u in users if isinstance(u, bpy.types.Object) and u.name in grown),
                           (factor, factor))
        for curve in found:
            by = curve_factor(curve.data_path, here=here, bones=bones)
            if by != 1.0:
                for key in curve.keyframe_points:
                    key.co.y *= by
                    key.handle_left.y *= by
                    key.handle_right.y *= by
                curve.update()
    units = bpy.context.scene.unit_settings
    units.system, units.scale_length = "METRIC", 1.0 / factor
    return kept


def grey_rows(pixels, width: int, height: int, channel: int, strength: float = 1.0):
    """One channel of a picture as bytes, [height, width] with the top row first, made `strength`
    times as bright. `pixels` is a picture the way Blender hands it over: floats, a pixel's
    channels in turn, the bottom row first."""
    import numpy as np

    grid = np.asarray(pixels, dtype=np.float32).reshape(height, width, -1)
    grey = grid[::-1, :, min(channel, grid.shape[2] - 1)] * strength
    return np.rint(np.clip(grey, 0.0, 1.0) * 255.0).astype(np.uint8)


def colour_rows(pixels, width: int, height: int):
    """A whole picture as bytes, top row first: [height, width, 3] for colour, a fourth for
    see-through only where some pixel is see-through, and [height, width] for one number a
    pixel. `pixels` is a picture the way Blender hands it over: floats, a pixel's channels in
    turn, the bottom row first."""
    import numpy as np

    grid = np.asarray(pixels, dtype=np.float32).reshape(height, width, -1)[::-1]
    rows = np.rint(np.clip(grid, 0.0, 1.0) * 255.0).astype(np.uint8)
    if rows.shape[2] == 2:                      # grey with see-through: PNG keeps that as colour
        rows = np.concatenate([rows[:, :, :1]] * 3 + [rows[:, :, 1:]], axis=2)
    if rows.shape[2] == 4 and bool((rows[:, :, 3] == 255).all()):
        rows = rows[:, :, :3]
    return rows[:, :, 0] if rows.shape[2] == 1 else rows


def png_bytes(rows, effort: int = 9) -> bytes:
    """An 8-bit PNG of `rows` (bytes, top row first), nothing lost: [height, width] is grey, a
    third axis of 3 is colour, and of 4 colour with see-through. Each row is stored as its
    change from the row above, which packs smaller. `effort` is how hard it is packed, 1 to 9:
    less is quicker and a little bigger, and the picture is the same."""
    import numpy as np

    height, width = rows.shape[:2]
    lines = rows.reshape(height, -1)
    if lines.shape[1] // width not in PNG_KINDS or rows.ndim > 3:
        raise ValueError("a PNG is grey, colour or colour with see-through")
    change = np.diff(lines, axis=0, prepend=np.zeros((1, lines.shape[1]), np.uint8))
    packed = np.concatenate([np.full((height, 1), 2, np.uint8), change], axis=1).tobytes()    # 2: PNG's name for that

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", width, height, 8, PNG_KINDS[lines.shape[1] // width], 0, 0, 0)     # 8 bits a channel
    return PNG_MAGIC + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(packed, effort)) + chunk(b"IEND", b"")


def shine_source(socket):
    """Where a shine socket gets its values when they are one channel of a shared picture, the
    way Blender's GLB reader wires it: (the picture's node, which channel, how strong). None
    when it is fed any other way: a plain number, or a picture of its own."""
    strength, link = 1.0, socket.links[0] if socket.is_linked else None
    if link and link.from_node.bl_idname == "ShaderNodeMath" and link.from_node.operation == "MULTIPLY":     # a GLB's strength
        fed = [s for s in link.from_node.inputs[:2] if s.is_linked]
        if len(fed) != 1:
            return None
        strength = next(s.default_value for s in link.from_node.inputs[:2] if not s.is_linked)
        link = fed[0].links[0]
    if link is None or link.from_node.bl_idname != "ShaderNodeSeparateColor" or link.from_node.mode != "RGB":
        return None
    feed = link.from_node.inputs[0]
    node = feed.links[0].from_node if feed.is_linked else None
    if node is None or node.bl_idname != "ShaderNodeTexImage" or node.image is None or link.from_socket.name not in CHANNELS:
        return None
    return node, CHANNELS[link.from_socket.name], strength


def split_shine(bpy) -> list[str]:
    """Give roughness and metallic a grey picture each, wired straight into the shader. A GLB
    keeps the two in one picture (green and blue), and Blender's FBX writer only follows a
    picture wired straight in, so both were left out of the file. Each grey picture is an exact
    copy of its channel, made once however many materials share it, and packed in the scene
    as a PNG for the writer to put in the file. A number with no picture is left alone, and so
    is one flat value across a picture: that is still a picture. Returns the materials whose
    picture has no pixels to copy."""
    import numpy as np

    made: dict[tuple, Any] = {}
    unread = []
    for material in bpy.data.materials:
        tree = material.node_tree
        for shader in [n for n in tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"] if tree else []:
            for socket_name, word in SHINE.items():
                found = shine_source(shader.inputs[socket_name])
                if found is None:
                    continue
                node, channel, strength = found
                image = node.image
                width, height = image.size
                if not width or not height:
                    unread.append(material.name)
                    continue
                if (image.name, channel, strength) not in made:
                    pixels = np.empty(width * height * image.channels, dtype=np.float32)
                    image.pixels.foreach_get(pixels)
                    data = png_bytes(grey_rows(pixels, width, height, channel, strength))
                    picture = bpy.data.images.new(f"{image.name}_{word}", width, height, alpha=False, is_data=True)
                    picture.pack(data=data, data_len=len(data))
                    picture.source, picture.filepath = "FILE", f"//{bpy.path.clean_name(picture.name)}.png"
                    picture.colorspace_settings.name = "Non-Color"
                    made[image.name, channel, strength] = picture
                own = tree.nodes.new("ShaderNodeTexImage")
                own.image, own.interpolation, own.extension = made[image.name, channel, strength], node.interpolation, node.extension
                if node.inputs["Vector"].is_linked:             # laid on the model the way the shared picture is
                    tree.links.new(node.inputs["Vector"].links[0].from_socket, own.inputs["Vector"])
                tree.links.new(own.outputs["Color"], shader.inputs[socket_name])
    return sorted(set(unread))


def name_pictures(bpy) -> dict[str, Any]:
    """Give every picture a material wears a file name of its own: {file name: picture}.
    Blender's OBJ writer leaves out a picture with no file name, and the pictures of a GLB have
    none: they are kept in the scene, not on disk. One kept on disk is taken into the scene
    first, so the new name cannot lose it. One with no pixels gets no name, and is left out."""
    worn = {node.image.name: node.image for material in bpy.data.materials if material.node_tree
            for node in material.node_tree.nodes if node.bl_idname == "ShaderNodeTexImage" and node.image is not None}
    named: dict[str, Any] = {}
    for image in worn.values():
        if not image.size[0] or not image.size[1]:
            continue
        if image.packed_file is None:
            try:
                image.pack()
            except RuntimeError:                # nothing to take in: it is written from its pixels
                pass
        ending = picture_ending(bytes(image.packed_file.data[:len(PNG_MAGIC)])) if image.packed_file else None
        name = picture_file(image.name, ending or ".png", {taken.lower() for taken in named})
        image.filepath_raw = f"//{name}"
        named[name] = image
    return named


def write_pictures(named: dict[str, Any], wanted: list[str], folder: Path) -> list[str]:
    """Write the pictures an .mtl names (`wanted`, out of name_pictures' `named`) into `folder`.
    A PNG or JPEG goes as the bytes it came in. Any other kind is written again as a PNG,
    nothing lost. Returns the names there is no picture for."""
    import numpy as np

    missing = []
    for name in wanted:
        image = named.get(name)
        if image is None:
            missing.append(name)
            continue
        data = bytes(image.packed_file.data) if image.packed_file else b""
        if picture_ending(data) is None:
            width, height = image.size
            pixels = np.empty(width * height * image.channels, dtype=np.float32)
            image.pixels.foreach_get(pixels)
            data = png_bytes(colour_rows(pixels, width, height), WHOLE_PICTURE_EFFORT)
        (folder / name).write_bytes(data)
    return missing


def name_armature(bpy) -> None:
    """Call the skeleton exactly "Armature": Unreal drops a top node of that name, and keeps any
    other as an extra bone above the root."""
    skeleton = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if skeleton is None or skeleton.name == "Armature":
        return
    taken = bpy.data.objects.get("Armature")
    if taken is not None:
        taken.name = f"Armature_{taken.type.lower()}"
    skeleton.name = "Armature"


def save_scene(bpy, destination: Path, unreal: bool = False) -> None:
    """Write the open scene to `destination`, in the type its ending names."""
    kind = destination.suffix.lower()
    options = export_options(kind)
    if unreal:
        kept = size_for_unreal(bpy)
        name_armature(bpy)
        if kept:
            print(f"UNREAL:: these keep a size of their own, which Unreal may show wrong: {', '.join(kept)}")
        nodes = {o.name: (o.type, o.parent.name if o.parent else None) for o in bpy.data.objects}
        options = export_options(kind, unreal, bake_turn=turn_bakes(nodes))
    if kind in (".fbx", ".obj"):
        unread = split_shine(bpy)
        if unread:
            print(f"SHINE:: no pixels to read in the shine picture of: {', '.join(unread)}")
    if kind == ".fbx":
        bpy.ops.export_scene.fbx(filepath=str(destination), **options)
    elif kind == ".obj":
        named = name_pictures(bpy)
        known = set(bpy.ops.wm.obj_export.get_rna_type().properties.keys())
        bpy.ops.wm.obj_export(filepath=str(destination), **only_known(options, known))
        mtl = destination.with_suffix(".mtl")
        wanted = mtl_pictures(mtl.read_text(encoding="utf-8", errors="replace")) if mtl.is_file() else []
        missing = write_pictures(named, wanted, destination.parent)
        if missing:
            raise SystemExit(f"{mtl.name} names pictures that were not written: {', '.join(missing)}")
        print(f"PICTURES:: {len(wanted)} beside {destination.name}: {', '.join(wanted) or 'none'}")
    else:
        # The USD writer saves the scene's own frames, which a GLB read in leaves at 1 to 250:
        # set them to the move's, or its first frame is cut off and it ends on a long stillness.
        span = move_span([tuple(action.frame_range) for action in bpy.data.actions])
        if span:
            bpy.context.scene.frame_start, bpy.context.scene.frame_end = span
        known = set(bpy.ops.wm.usd_export.get_rna_type().properties.keys())
        bpy.ops.wm.usd_export(filepath=str(destination), **usd_options(known, moving=span is not None))


def main() -> int:
    import bpy

    source, destination, unreal = parse_args(list(sys.argv))
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    fps = clip_fps(source.read_bytes())
    if fps:                         # before the import: it is what turns key times into frames
        bpy.context.scene.render.fps, bpy.context.scene.render.fps_base = fps, 1.0
    known = set(bpy.ops.import_scene.gltf.get_rna_type().properties.keys())
    bpy.ops.import_scene.gltf(filepath=str(source), **import_options(known))
    destination.parent.mkdir(parents=True, exist_ok=True)
    save_scene(bpy, destination, unreal)
    if not destination.is_file():
        raise SystemExit(f"Blender did not write {destination}")
    print(f"CONVERT:: {source.name} -> {destination.name} ({kind_name(destination.suffix.lower(), unreal)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
