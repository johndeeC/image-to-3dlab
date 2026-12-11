"""Save a 3D model in another file type (FBX, OBJ or USDZ), headless, textures inside.

Run (headless): blender --background --python-exit-code 1 --factory-startup --python scripts/blender_convert.py -- IN.glb OUT.fbx

The type follows OUT's extension. FBX keeps a rig and its moves, with the textures packed
into the file; OBJ is shape and texture only (an .mtl and the pictures beside it); USDZ is
for Apple's Quick Look and Reality Composer. The canvas's Save as box runs this.

A move keeps its own frame rate: Blender starts at 24 frames a second and would otherwise
re-time a 30-a-second move onto 24. And the little spheres Blender draws bones with on import
are left out, so they do not end up in the saved file as an extra mesh.
"""

from __future__ import annotations

import itertools
import json
import struct
import sys
from pathlib import Path

FORMATS = {".fbx": "FBX", ".obj": "OBJ", ".usdz": "USDZ"}
GLB_MAGIC, JSON_CHUNK, BIN_CHUNK = 0x46546C67, 0x4E4F534A, 0x004E4942
FLOAT = 5126                    # glTF's number for 32-bit floats, the only type key times come in


def clip_fps(glb: bytes) -> int | None:
    """Frames a second of the first move in a GLB, from the gaps between its key times.
    None when there is no move, or the file is not one this can read."""
    try:
        magic, _, total = struct.unpack_from("<III", glb, 0)
        if magic != GLB_MAGIC:
            return None
        document, binary, at = None, b"", 12
        while at + 8 <= min(total, len(glb)):
            size, kind = struct.unpack_from("<II", glb, at)
            chunk = glb[at + 8:at + 8 + size]
            if kind == JSON_CHUNK:
                document = json.loads(chunk)
            elif kind == BIN_CHUNK:
                binary = chunk
            at += 8 + size
        samplers = document["animations"][0]["samplers"]
        accessor = document["accessors"][samplers[0]["input"]]
        view = document["bufferViews"][accessor["bufferView"]]
        if accessor["componentType"] != FLOAT or accessor["count"] < 2:
            return None
        start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        step = view.get("byteStride") or 4
        times = [struct.unpack_from("<f", binary, start + i * step)[0] for i in range(accessor["count"])]
    except (KeyError, IndexError, TypeError, ValueError, struct.error):
        return None
    gaps = sorted(b - a for a, b in itertools.pairwise(times) if b > a)
    if not gaps:
        return None
    fps = round(1.0 / gaps[len(gaps) // 2])        # the usual gap, not one odd one
    return fps if 1 <= fps <= 240 else None


def import_options(known: set[str]) -> dict[str, bool]:
    """What to ask Blender's GLB reader for, out of what this Blender knows (`known`): no
    bone spheres, where it can be told (older ones cannot, and are left as they were)."""
    return {"disable_bone_shape": True} if "disable_bone_shape" in known else {}


def parse_args(argv: list[str]) -> tuple[Path, Path]:
    """IN and OUT from Blender's command line (everything after `--`)."""
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    if len(argv) != 2:
        raise SystemExit("usage: ... -- IN.glb OUT.(fbx|obj|usdz)")
    source, destination = Path(argv[0]), Path(argv[1])
    if destination.suffix.lower() not in FORMATS:
        raise SystemExit(f"OUT must end in one of {', '.join(FORMATS)}")
    return source, destination


def main() -> int:
    import bpy

    source, destination = parse_args(list(sys.argv))
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    fps = clip_fps(source.read_bytes())
    if fps:                         # before the import: it is what turns key times into frames
        bpy.context.scene.render.fps, bpy.context.scene.render.fps_base = fps, 1.0
    known = set(bpy.ops.import_scene.gltf.get_rna_type().properties.keys())
    bpy.ops.import_scene.gltf(filepath=str(source), **import_options(known))
    destination.parent.mkdir(parents=True, exist_ok=True)
    kind = destination.suffix.lower()
    if kind == ".fbx":
        bpy.ops.export_scene.fbx(filepath=str(destination), path_mode="COPY", embed_textures=True,
                                 add_leaf_bones=False, bake_anim=True)
    elif kind == ".obj":
        bpy.ops.wm.obj_export(filepath=str(destination), path_mode="COPY", export_materials=True)
    else:
        bpy.ops.wm.usd_export(filepath=str(destination), export_textures=True)
    if not destination.is_file():
        raise SystemExit(f"Blender did not write {destination}")
    print(f"CONVERT:: {source.name} -> {destination.name} ({FORMATS[kind]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
