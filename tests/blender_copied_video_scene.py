"""Runs inside Blender for tests/test_copy_video_save_as.py: reads the GLB "Copy a video" makes
(a skin of up to 1,024 loose joints, tests/glb_fixtures.copied_video_glb) and a file Save as made
from it, and prints how far apart they are as one `RESULT::{json}` line.

    blender --background --factory-startup --python tests/blender_copied_video_scene.py -- SCRIPTS_DIR SOURCE.glb SAVED TRUTH.npz

Measured at the first frame, the last, the middle and one between: every bone's head and every
drawn vertex of the mesh, in the world. The source GLB is also held against TRUTH.npz, what the
file's own numbers say (`joints` [frames, joints, 3] and `vertices` [frames, V, 3], Y up).
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import bpy
import numpy as np

SCRIPTS, SOURCE, SAVED, TRUTH = sys.argv[sys.argv.index("--") + 1:][:4]
sys.path.insert(0, SCRIPTS)
import blender_convert as convert


def play(obj) -> None:
    """A move read in may be parked on a track, not playing: play it."""
    data = obj.animation_data
    if data is not None and data.action is None and data.nla_tracks:
        data.action = data.nla_tracks[0].strips[0].action


def read(path: str) -> dict:
    """Open `path` alone in an empty scene and say what is in it."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene, facts = bpy.context.scene, {}
    if path.endswith(".glb"):
        scene.render.fps = convert.clip_fps(Path(path).read_bytes())
        known = set(bpy.ops.import_scene.gltf.get_rna_type().properties.keys())
        bpy.ops.import_scene.gltf(filepath=path, **convert.import_options(known))
    elif path.endswith(".fbx"):
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        from pxr import Usd, UsdSkel

        stage = Usd.Stage.Open(path)
        skeletons = [UsdSkel.Skeleton(p) for p in stage.Traverse() if p.IsA(UsdSkel.Skeleton)]
        facts["usd"] = {"fps": stage.GetTimeCodesPerSecond(), "start": stage.GetStartTimeCode(), "end": stage.GetEndTimeCode(),
                        "skeletons": len(skeletons), "joints": [len(s.GetJointsAttr().Get() or []) for s in skeletons]}
        with zipfile.ZipFile(path) as packed:
            facts["usd"]["inside"] = packed.namelist()
        scene.render.fps = round(stage.GetTimeCodesPerSecond())
        bpy.ops.wm.usd_import(filepath=path)
    skeleton = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    for obj in bpy.data.objects:
        play(obj)
    action = skeleton.animation_data.action if skeleton.animation_data else None
    first, last = (round(v) for v in action.frame_range) if action else (scene.frame_start, scene.frame_start)
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    body = max(meshes, key=lambda o: len(o.data.vertices))
    facts |= {"fps": scene.render.fps / scene.render.fps_base, "bones": len(skeleton.data.bones), "first": first,
              "frames": last - first + 1, "meshes": len(meshes), "vertices": len(body.data.vertices),
              "groups": len(body.vertex_groups), "most_groups_on_a_vertex": max(len(v.groups) for v in body.data.vertices),
              "pictures": sorted(i.name for i in bpy.data.images if i.size[0]),
              "skeleton_scale": [round(v, 6) for v in skeleton.matrix_world.to_scale()]}
    return {"facts": facts, "skeleton": skeleton, "body": body}


def measure(held: dict, offsets: list[int]) -> dict:
    """Bones' heads by name and the mesh's drawn vertices, in the world, `offsets` frames in."""
    scene, skeleton, body, out = bpy.context.scene, held["skeleton"], held["body"], {}
    for offset in offsets:
        scene.frame_set(held["facts"]["first"] + offset)
        graph = bpy.context.evaluated_depsgraph_get()
        seen = skeleton.evaluated_get(graph)
        world = np.array(seen.matrix_world)
        bones = {b.name: (world @ np.array([*b.head, 1.0]))[:3] for b in seen.pose.bones}
        drawn = body.evaluated_get(graph)
        mesh = drawn.to_mesh()
        flat = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", flat)
        points = flat.reshape(-1, 3).astype(np.float64) @ np.array(drawn.matrix_world)[:3, :3].T + np.array(drawn.matrix_world)[:3, 3]
        drawn.to_mesh_clear()
        out[offset] = (bones, points)
    return out


def nearest_gap(a: np.ndarray, b: np.ndarray) -> float:
    """How far the farthest point of `a` is from any point of `b`: for when the order changed."""
    from mathutils import kdtree

    tree = kdtree.KDTree(len(b))
    for i, p in enumerate(b):
        tree.insert(p, i)
    tree.balance()
    return max(tree.find(p)[2] for p in a)


def gaps(ours: dict, theirs: dict) -> dict:
    bone, mesh, how, unmatched = 0.0, 0.0, "in order", set()
    for offset, (a_bones, a_points) in ours.items():
        b_bones, b_points = theirs[offset]
        unmatched |= set(a_bones) ^ set(b_bones)
        bone = max([bone, *(float(np.linalg.norm(a_bones[n] - b_bones[n])) for n in a_bones if n in b_bones)])
        if a_points.shape == b_points.shape and np.linalg.norm(a_points - b_points, axis=1).max() < 0.01:
            mesh = max(mesh, float(np.linalg.norm(a_points - b_points, axis=1).max()))
        else:                                    # the writer or reader put the vertices in another order, or split some
            how = "nearest"
            mesh = max(mesh, nearest_gap(a_points, b_points), nearest_gap(b_points, a_points))
    return {"bone_gap_mm": bone * 1000, "mesh_gap_mm": mesh * 1000, "matched": how, "unmatched_bones": sorted(unmatched)[:8],
            "unmatched_count": len(unmatched)}


def to_blender(points: np.ndarray) -> np.ndarray:
    """The file's Y-up places as Blender holds them, Z up."""
    return np.stack([points[..., 0], -points[..., 2], points[..., 1]], axis=-1)


if __name__ == "__main__":
    truth = np.load(TRUTH)
    count = len(truth["vertices"])
    offsets = sorted({0, count // 4, count // 2, (3 * count) // 4, count - 1})
    source = read(SOURCE)
    source_facts = source["facts"]
    source_seen = measure(source, offsets)
    names = ["joints", *(f"joint_{m}" for m in range(truth["joints"].shape[1]))]
    told = {o: ({n: p for n, p in zip(names, np.concatenate([np.zeros((1, 3)), to_blender(truth["joints"][o])]), strict=True)},
                to_blender(truth["vertices"][o].astype(np.float64))) for o in offsets}
    against_truth = gaps(source_seen, told)
    saved = read(SAVED)
    moved = float(np.linalg.norm(source_seen[offsets[2]][1] - source_seen[0][1], axis=1).max())
    print("RESULT::" + json.dumps({"offsets": offsets, "source": source_facts, "source_against_truth": against_truth,
                                   "saved": saved["facts"], "saved_against_source": gaps(measure(saved, offsets), source_seen),
                                   "moved_m": moved, "bytes": Path(SAVED).stat().st_size}))
