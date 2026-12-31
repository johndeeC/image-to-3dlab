"""The 3D model side of "Copy a video": is this model one the engine can animate, and the small
edits made to the file before and after (`viewer/actionmesh_api.py`).

The engine (ActionMesh V2) adds a skin and a move to a GLB without touching its shape, UVs or
pictures. It takes one mesh in one piece, with no skeleton or move of its own and nothing
moved by a setting in the file. `model_problem` says so in words, before the long run.

Three edits. None of them touches the shape or the picture bytes:

* Our own models store their pictures as WebP and say a reader must understand that
  (`EXT_texture_webp` under `extensionsRequired`). The engine never reads the pictures, but it
  refuses any file that requires an extension. `without_required` hands it a copy that does
  not say so; `with_required` puts the line back on what it made.
* `hold_loose_parts` fixes the skin of small separate parts (a button, a buckle). The engine
  guides a model by points spread over its surface. A part too small to get one stays hanging
  in the air while the model walks away. Each one is tied to the nearest point of the rest.
* `standing_still` is the animated file without its move: the model with its new skin, at rest.

No model code here, and nothing from the engine's own source.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from image_to_3dlab.glb_motion import joint_transforms
from image_to_3dlab.glb_turn import NODE_TRANSFORMS, build_glb, parse_glb

# Extensions that only say how a picture is stored. Safe to stop requiring for a tool that
# never opens the pictures, as long as the line goes back afterwards.
PICTURE_ONLY = ("EXT_texture_webp", "KHR_texture_basisu", "EXT_texture_avif")
IDENTITY = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
REST = {"translation": (0.0, 0.0, 0.0), "rotation": (0.0, 0.0, 0.0, 1.0), "scale": (1.0, 1.0, 1.0), "matrix": IDENTITY}

HAS_SKELETON = ("That model already has a skeleton or a move. Pick it as it was before Rig: the finished "
                "model or the raw one.")
SEVERAL_PIECES = "That model is in several pieces. Copy a video takes one piece: Finish it first."
MOVED = ("That model is moved, turned or sized by a setting in its file. Finish it first: that bakes the "
         "setting into the shape.")
NO_SHAPE = "That file has no 3D shape in it."
NUMBERS = {5121: np.uint8, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}      # glTF's names for number types
WIDTHS = {"SCALAR": 1, "VEC3": 3, "VEC4": 4, "MAT4": 16}
# When a part is stray (`hold_loose_parts`), against the model's longest side. On a 45,000-point
# character of 72 parts, parts that followed stayed within 0.003 of what they touch; strays were
# frozen, or slid 0.03 to 0.04 away.
FROZEN, TOUCHING, DRIFTED = 1e-6, 0.01, 0.015
FEW_JOINTS = 3          # of about 1,000 on a model: a buckle or a button, not a hand or a ball


def _moved(node: dict[str, Any]) -> bool:
    for key in NODE_TRANSFORMS:
        if key in node and any(abs(float(a) - b) > 1e-6 for a, b in zip(node[key], REST[key], strict=False)):
            return True
    return False


def model_problem(document: dict[str, Any]) -> str | None:
    """Why the engine cannot animate this model, in words, or None when it can."""
    meshes = document.get("meshes") or []
    if not meshes:
        return NO_SHAPE
    if document.get("skins") or document.get("animations") or any(
            "targets" in primitive for mesh in meshes for primitive in mesh.get("primitives", [])):
        return HAS_SKELETON
    if len(meshes) != 1 or len(meshes[0].get("primitives", [])) != 1:
        return SEVERAL_PIECES
    other = [name for name in document.get("extensionsRequired") or [] if name not in PICTURE_ONLY]
    if other:
        return f"That model needs something the engine cannot read ({', '.join(other)}). Finish it first."
    nodes = document.get("nodes") or []
    holder = next((index for index, node in enumerate(nodes) if node.get("mesh") == 0), None)
    if holder is None:
        return NO_SHAPE
    parents = {child: index for index, node in enumerate(nodes) for child in node.get("children", [])}
    seen: set[int] = set()
    while holder is not None and holder not in seen:
        seen.add(holder)
        if _moved(nodes[holder]):
            return MOVED
        holder = parents.get(holder)
    return None


def check_model(data: bytes) -> dict[str, Any]:
    """The model's JSON when the engine can animate it; ValueError, in words, when it cannot."""
    try:
        document, _ = parse_glb(data)
    except Exception as exc:
        raise ValueError("That file is not a GLB model we can read.") from exc
    problem = model_problem(document)
    if problem:
        raise ValueError(problem)
    return document


def without_required(data: bytes) -> tuple[bytes, list[str]]:
    """The model no longer saying a reader must understand how its pictures are stored, and the
    names taken out (to put back with `with_required`). The same bytes when there were none."""
    document, binary = parse_glb(data)
    required = list(document.get("extensionsRequired") or [])
    taken = [name for name in required if name in PICTURE_ONLY]
    if not taken:
        return data, []
    kept = [name for name in required if name not in taken]
    if kept:
        document["extensionsRequired"] = kept
    else:
        document.pop("extensionsRequired")
    return build_glb(document, binary), taken


def with_required(data: bytes, names: list[str]) -> bytes:
    """Put back what `without_required` took out."""
    if not names:
        return data
    document, binary = parse_glb(data)
    required = list(document.get("extensionsRequired") or [])
    document["extensionsRequired"] = required + [name for name in names if name not in required]
    used = list(document.get("extensionsUsed") or [])
    document["extensionsUsed"] = used + [name for name in names if name not in used]
    return build_glb(document, binary)


def _rows(document: dict[str, Any], buffer: bytearray, index: int) -> np.ndarray:
    """One of the file's lists of numbers, (count, width), looking straight into `buffer`:
    writing to it changes the file."""
    accessor = document["accessors"][index]
    if "sparse" in accessor or "bufferView" not in accessor or accessor.get("type") not in WIDTHS \
            or accessor["componentType"] not in NUMBERS:
        raise ValueError("what the engine made stores its skin in a way that cannot be read here")
    view = document["bufferViews"][accessor["bufferView"]]
    dtype, width = np.dtype(NUMBERS[accessor["componentType"]]), WIDTHS[accessor["type"]]
    return np.ndarray((accessor["count"], width), dtype, buffer,
                      view.get("byteOffset", 0) + accessor.get("byteOffset", 0),
                      (view.get("byteStride") or width * dtype.itemsize, dtype.itemsize))


def _parts(points: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Which separate part each point is in. Points in the same place count as one, so a paint
    seam does not split a part."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    places, place = np.unique(points, axis=0, return_inverse=True)
    place = place.reshape(-1)
    ends = place[np.concatenate([faces[:, :2], faces[:, 1:]])]
    joined = coo_matrix((np.ones(len(ends)), (ends[:, 0], ends[:, 1])), shape=(len(places), len(places)))
    return connected_components(joined, directed=False)[1][place]


def hold_loose_parts(data: bytes) -> tuple[bytes, int]:
    """The animated model with its stray parts tied to the nearest point of the rest, and how
    many that was. The same bytes when there were none.

    A part is stray when it stays frozen through the whole move (the engine gave it no joint, or
    one it never moves), or when it is very small, starts out touching the rest, and drifts away
    from it. Each takes one point's joints whole, so it keeps its shape. A bigger part, or one
    that was never touching, may well move by itself: those are left as the engine made them."""
    from scipy.spatial import cKDTree

    document, binary = parse_glb(data)
    if not document.get("skins") or not document.get("animations"):
        return data, 0
    buffer = bytearray(binary)
    primitive = document["meshes"][0]["primitives"][0]
    names = primitive["attributes"]
    joints, weights = _rows(document, buffer, names["JOINTS_0"]), _rows(document, buffer, names["WEIGHTS_0"])
    points = np.array(_rows(document, buffer, names["POSITION"]), dtype=np.float64)
    corners = (_rows(document, buffer, primitive["indices"]).reshape(-1) if "indices" in primitive
               else np.arange(len(points) // 3 * 3))
    part_of = _parts(points, corners.astype(np.int64).reshape(-1, 3))
    size = float(np.ptp(points, axis=0).max())
    share = weights / np.maximum(weights.sum(axis=1, keepdims=True), 1e-9)

    # where each joint takes a point resting on the model, moment by moment
    bind = _rows(document, buffer, document["skins"][0]["inverseBindMatrices"])
    carry = joint_transforms(document, binary, fps=move_facts(data)["fps"] or 1) \
        @ bind.astype(np.float64).reshape(-1, 4, 4).transpose(0, 2, 1)
    reach = np.array([1.0, 1.0, 1.0, size])             # a turn counts as it is, a shift against the model's size
    still = (np.ptp(carry[:, :, :3], axis=0) <= FROZEN * reach).all(axis=(1, 2))

    count = int(part_of.max()) + 1
    frozen = np.bincount(part_of, (share * still[joints]).sum(axis=1) <= 0.5, count) == 0
    used = np.unique((part_of[:, None] * len(still) + joints)[share > 0.01])
    small = np.bincount(used // len(still), minlength=count) <= FEW_JOINTS
    solid = np.flatnonzero(~(frozen | small)[part_of])
    if not len(solid) or len(solid) == len(points):
        return data, 0

    def played(which: np.ndarray) -> np.ndarray:
        at = np.concatenate([points[which], np.ones((len(which), 1))], axis=1)
        return np.einsum("nk,tnkij,nj->tni", share[which], carry[:, joints[which], :3], at)

    tree, tied = cKDTree(points[solid]), []
    for part in np.flatnonzero(frozen | small):
        mine = np.flatnonzero(part_of == part)
        gap, nearest = tree.query(points[mine])
        if not frozen[part]:
            if gap.min() > TOUCHING * size:
                continue
            close = np.argsort(gap)[:max(1, len(gap) // 4)]          # the side that touches
            apart = np.linalg.norm(played(mine[close]) - played(solid[nearest[close]]), axis=-1)
            if (np.median(apart, axis=1) - np.median(gap[close])).max() <= DRIFTED * size:
                continue
        tied.append((mine, solid[nearest[gap.argmin()]]))
    for mine, holder in tied:
        joints[mine], weights[mine] = joints[holder].copy(), weights[holder].copy()
    return (build_glb(document, bytes(buffer)), len(tied)) if tied else (data, 0)


def standing_still(data: bytes) -> bytes:
    """The animated model without its move: the same shape and skin, at rest."""
    document, binary = parse_glb(data)
    document.pop("animations", None)
    return build_glb(document, binary)


def move_facts(data: bytes) -> dict[str, Any]:
    """What the engine made, read back from the file: how many joints, frames and seconds.
    ValueError when it is not a model with a skin and a move (the run did not do its job)."""
    document, _ = parse_glb(data)
    skins, moves = document.get("skins") or [], document.get("animations") or []
    if not skins or not moves or not moves[0].get("samplers"):
        raise ValueError("what the engine made has no skin or no move in it")
    times = document["accessors"][moves[0]["samplers"][0]["input"]]
    frames = int(times.get("count") or 0)
    seconds = float((times.get("max") or [0.0])[0])
    return {"joints": len(skins[0].get("joints", [])), "frames": frames, "seconds": round(seconds, 3),
            "fps": round((frames - 1) / seconds, 3) if seconds > 0 and frames > 1 else None,
            "meshes": len(document.get("meshes") or [])}
