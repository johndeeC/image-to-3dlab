"""The 3D model side of "Copy a video": is this model one the engine can animate, and the small
edits made to the file before and after (`viewer/actionmesh_api.py`).

The engine (ActionMesh V2) adds a skin and a move to a GLB without touching its shape, UVs or
pictures. It takes one mesh in one piece, with no skeleton or move of its own and nothing
moved by a setting in the file. `model_problem` says so in words, before the long run.

Four edits. None of them touches the shape or the picture bytes:

* Our own models store their pictures as WebP and say a reader must understand that
  (`EXT_texture_webp` under `extensionsRequired`). The engine never reads the pictures, but it
  refuses any file that requires an extension. `without_required` hands it a copy that does
  not say so; `with_required` puts the line back on what it made.
* `hold_loose_parts` fixes the skin of small separate parts (a button, a buckle). The engine
  guides a model by points spread over its surface. A part too small to get one stays hanging
  in the air while the model walks away. Each one is tied to the nearest point of the rest.
* `hold_inner_skin` fixes hollow models. A 3D engine often builds a body as a thin shell, with a second
  skin inside facing the hollow. The engine here does not know the two belong together: the arms
  moved, their inner skin stayed behind, and the figure had four hands. The inner side of a wall
  that comes apart is tied to its outer side.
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
# What is inside (`hold_inner_skin`): seen this much less than the other side of its wall, or, where a point
# has no wall of its own, seen from less than half the sides it faces. Not simply "never seen": light gets in at a cuff.
WALL, VIEWS, INSIDE, LESS = 0.012, 48, 0.5, 0.1        # the thickest wall, against the model's longest side; how many sides
# A hollow model: this share of all its points is the inside of a wall. It was 0.45 to 0.49 on figures a
# 3D engine built as shells, 0.18 on a character in layered clothes (better left alone), 0.02 or less on solid ones.
HOLLOW = 1 / 3
BESIDE = 0.03           # along the surface: how far an inside point with no wall of its own looks for one that has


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


class _Skinned:
    """The animated model opened up: its points, faces and skin, looking into a copy of the file's
    bytes (writing to `joints` or `weights` changes `saved()`), and where its joints carry them."""

    def __init__(self, data: bytes):
        self.document, binary = parse_glb(data)
        self.buffer = buffer = bytearray(binary)
        document = self.document
        primitive = document["meshes"][0]["primitives"][0]
        names = primitive["attributes"]
        self.joints, self.weights = _rows(document, buffer, names["JOINTS_0"]), _rows(document, buffer, names["WEIGHTS_0"])
        self.points = np.array(_rows(document, buffer, names["POSITION"]), dtype=np.float64)
        corners = (_rows(document, buffer, primitive["indices"]).reshape(-1) if "indices" in primitive
                   else np.arange(len(self.points) // 3 * 3))
        self.faces = corners.astype(np.int64).reshape(-1, 3)
        self.size = float(np.ptp(self.points, axis=0).max())
        # where each joint takes a point resting on the model, moment by moment
        bind = _rows(document, buffer, document["skins"][0]["inverseBindMatrices"])
        self.carry = joint_transforms(document, binary, fps=move_facts(data)["fps"] or 1) \
            @ bind.astype(np.float64).reshape(-1, 4, 4).transpose(0, 2, 1)

    def share(self, which: Any = slice(None)) -> np.ndarray:
        """How much each of a point's joints pulls it, adding up to 1."""
        weights = self.weights[which].astype(np.float64)
        return weights / np.maximum(weights.sum(axis=1, keepdims=True), 1e-9)

    def played(self, which: np.ndarray) -> np.ndarray:
        """Where these points are at every moment: (moments, points, 3)."""
        at = np.concatenate([self.points[which], np.ones((len(which), 1))], axis=1)
        return np.einsum("nk,tnkij,nj->tni", self.share(which), self.carry[:, self.joints[which], :3], at)

    def apart(self, one: np.ndarray, other: np.ndarray) -> np.ndarray:
        """How much further apart than at rest each pair of points gets, at its worst."""
        out = np.zeros(len(one))
        for begin in range(0, len(one), 4000):            # a few at a time: a long move on a big model is a lot of numbers
            a, b = one[begin:begin + 4000], other[begin:begin + 4000]
            gap = np.linalg.norm(self.played(a) - self.played(b), axis=-1).max(axis=0)
            out[begin:begin + 4000] = gap - np.linalg.norm(self.points[a] - self.points[b], axis=1)
        return out

    def follow(self, which: np.ndarray, holder: Any) -> None:
        """Give these points the joints of another, whole."""
        self.joints[which], self.weights[which] = self.joints[holder].copy(), self.weights[holder].copy()

    def saved(self) -> bytes:
        return build_glb(self.document, bytes(self.buffer))


def _moves(data: bytes) -> bool:
    document, _ = parse_glb(data)
    return bool(document.get("skins") and document.get("animations"))


def hold_loose_parts(data: bytes) -> tuple[bytes, int]:
    """The animated model with its stray parts tied to the nearest point of the rest, and how
    many that was. The same bytes when there were none.

    A part is stray when it stays frozen through the whole move (the engine gave it no joint, or
    one it never moves), or when it is very small, starts out touching the rest, and drifts away
    from it. Each takes one point's joints whole, so it keeps its shape. A bigger part, or one
    that was never touching, may well move by itself: those are left as the engine made them."""
    from scipy.spatial import cKDTree

    if not _moves(data):
        return data, 0
    model = _Skinned(data)
    points, size, carry, share = model.points, model.size, model.carry, model.share()
    part_of = _parts(points, model.faces)
    reach = np.array([1.0, 1.0, 1.0, size])             # a turn counts as it is, a shift against the model's size
    still = (np.ptp(carry[:, :, :3], axis=0) <= FROZEN * reach).all(axis=(1, 2))

    count = int(part_of.max()) + 1
    frozen = np.bincount(part_of, (share * still[model.joints]).sum(axis=1) <= 0.5, count) == 0
    used = np.unique((part_of[:, None] * len(still) + model.joints)[share > 0.01])
    small = np.bincount(used // len(still), minlength=count) <= FEW_JOINTS
    solid = np.flatnonzero(~(frozen | small)[part_of])
    if not len(solid) or len(solid) == len(points):
        return data, 0

    tree, tied = cKDTree(points[solid]), []
    for part in np.flatnonzero(frozen | small):
        mine = np.flatnonzero(part_of == part)
        gap, nearest = tree.query(points[mine])
        if not frozen[part]:
            if gap.min() > TOUCHING * size:
                continue
            close = np.argsort(gap)[:max(1, len(gap) // 4)]          # the side that touches
            apart = np.linalg.norm(model.played(mine[close]) - model.played(solid[nearest[close]]), axis=-1)
            if (np.median(apart, axis=1) - np.median(gap[close])).max() <= DRIFTED * size:
                continue
        tied.append((mine, solid[nearest[gap.argmin()]]))
    for mine, holder in tied:
        model.follow(mine, holder)
    return (model.saved(), len(tied)) if tied else (data, 0)


def _facing(points: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Which way the surface faces at each point. Points in the same place share one answer."""
    places, place = np.unique(points, axis=0, return_inverse=True)
    corners = place.reshape(-1)[faces]
    across = np.cross(places[corners[:, 1]] - places[corners[:, 0]], places[corners[:, 2]] - places[corners[:, 0]])
    total = np.stack([np.bincount(corners.reshape(-1), np.repeat(across[:, axis], 3), len(places)) for axis in range(3)], axis=1)
    return (total / np.maximum(np.linalg.norm(total, axis=1, keepdims=True), 1e-12))[place.reshape(-1)]


def _spread(points: np.ndarray, faces: np.ndarray, step: float) -> np.ndarray:
    """Points all over the surface, none further than about `step` from the next."""
    corners = points[faces]
    longest = np.linalg.norm(corners - np.roll(corners, 1, axis=1), axis=2).max(axis=1)
    cuts, out = np.maximum(1, np.ceil(longest / step)).astype(int), [points]
    for cut in np.unique(cuts[cuts > 1]):
        one, two = (grid.reshape(-1) for grid in np.meshgrid(np.arange(cut + 1), np.arange(cut + 1), indexing="ij"))
        inside = one + two <= cut
        mix = np.stack([one, two, cut - one - two], axis=1)[inside] / cut
        out.append(np.einsum("kj,njd->nkd", mix, corners[cuts == cut]).reshape(-1, 3))
    return np.concatenate(out)


def _seen(points: np.ndarray, faces: np.ndarray, facing: np.ndarray, size: float, grid: int = 400) -> np.ndarray:
    """How much of each point can be seen from outside, 0 to 1: of the sides it faces, the share
    from which nothing stands in front of it. Looked at from `VIEWS` sides, evenly round the model."""
    pixel, middle = size * 1.75 / grid, points.mean(axis=0)
    surface = _spread(points, faces, pixel)
    number = np.arange(VIEWS) + 0.5
    up, turn = 1 - 2 * number / VIEWS, np.pi * (1 + 5 ** 0.5) * number
    sides = np.stack([np.sqrt(1 - up * up) * np.cos(turn), np.sqrt(1 - up * up) * np.sin(turn), up], axis=1)
    faced, free = np.zeros(len(points)), np.zeros(len(points))
    for side in sides:
        right = np.cross(side, (0.0, 1.0, 0.0) if abs(side[1]) < 0.9 else (1.0, 0.0, 0.0))
        right /= np.linalg.norm(right)
        above = np.cross(side, right)

        def cell(of: np.ndarray, right: np.ndarray = right, above: np.ndarray = above) -> np.ndarray:
            across, down = (np.floor((of - middle) @ way / pixel).astype(np.int64) + grid for way in (right, above))
            return across * 2 * grid + down
        front = np.full(4 * grid * grid, -np.inf)
        np.maximum.at(front, cell(surface), surface @ side)
        turned = facing @ side > 0.4                      # seen edge-on, a point and its neighbour blur together
        faced += turned
        free += turned & (points @ side >= front[cell(points)] - WALL / 2 * size)
    return free / np.maximum(faced, 1)


def _surface(points: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, Any]:
    """The surface as places joined by edges: which place each point is in, and how long each edge is."""
    from scipy.sparse import coo_matrix

    places, place = np.unique(points, axis=0, return_inverse=True)
    place = place.reshape(-1)
    ends = np.unique(np.sort(place[np.concatenate([faces[:, :2], faces[:, 1:], faces[:, [2, 0]]])], axis=1), axis=0)
    ends = ends[ends[:, 0] != ends[:, 1]]
    long = np.linalg.norm(places[ends[:, 0]] - places[ends[:, 1]], axis=1)
    edges = coo_matrix((long, (ends[:, 0], ends[:, 1])), shape=(len(places), len(places))).tocsr()
    return place, edges + edges.T


def _around(surface: tuple[np.ndarray, Any], value: np.ndarray, rounds: int = 8) -> np.ndarray:
    """`value` evened out along the surface: each round, every point takes the average of itself and its neighbours."""
    from scipy.sparse import identity

    place, edges = surface
    near = (edges > 0).astype(np.float64) + identity(edges.shape[0])
    share, total = np.bincount(place, value) / np.bincount(place), np.asarray(near.sum(axis=1)).reshape(-1)
    for _ in range(rounds):
        share = near @ share / total
    return share[place]


def _beside(surface: tuple[np.ndarray, Any], which: np.ndarray, of: np.ndarray, reach: float) -> np.ndarray:
    """For each point in `which`, the nearest point in `of` along the surface, or -1 when that is further than `reach`."""
    from scipy.sparse.csgraph import dijkstra

    place, edges = surface
    stands = np.full(edges.shape[0], -1)
    stands[place[of]] = of
    _, _, source = dijkstra(edges, directed=False, indices=np.unique(place[of]), min_only=True, limit=reach,
                            return_predecessors=True)
    found = source[place[which]]
    return np.where(found >= 0, stands[np.maximum(found, 0)], -1)


def _far_side(points: np.ndarray, facing: np.ndarray, part_of: np.ndarray, buried: np.ndarray, which: np.ndarray,
              wall: float) -> np.ndarray:
    """For each point in `which`, the nearest point on the other side of its own wall, or -1. Not simply
    the nearest: it is looked for through the material, and must face away and be of the same part,
    unless its own part is `buried` whole inside the model (a hollow with no way in)."""
    from scipy.spatial import cKDTree

    tree, here, out = cKDTree(points), points[which], []
    for depth in (0.25, 0.5, 0.75, 1.0):
        out.append(tree.query(here - facing[which] * wall * depth, k=min(8, len(points)))[1].reshape(len(which), min(8, len(points))))
    other = np.concatenate(out, axis=1)
    between = points[other] - here[:, None]
    gap = np.linalg.norm(between, axis=2)
    kin = (part_of[other] == part_of[which][:, None]) | buried[part_of[which]][:, None]
    good = kin & (gap <= wall) & (np.einsum("nkd,nd->nk", between, facing[which]) <= 0) \
        & (np.einsum("nkd,nd->nk", facing[other], facing[which]) < -0.3)
    nearest = np.where(good, gap, np.inf).argmin(axis=1)
    return np.where(good.any(axis=1), other[np.arange(len(which)), nearest], -1)


def hold_inner_skin(data: bytes) -> tuple[bytes, float]:
    """The animated model with the inside of its walls tied to the outside, and what share of its
    points that was. The same bytes when the model is not hollow, or nothing came apart.

    A wall is two points of one part close together, facing away from each other, with the material
    between them (an arm that only touches the body has air there, and is left alone). When one side
    is inside the model and the other is not, and the move pulls them apart, the inside one takes
    the joints of the outside one."""
    if not _moves(data):
        return data, 0.0
    model = _Skinned(data)
    points, size = model.points, model.size
    facing = _facing(points, model.faces)
    seen = _seen(points, model.faces, facing, size)
    part_of, surface = _parts(points, model.faces), _surface(points, model.faces)
    buried = np.bincount(part_of, seen >= INSIDE) == 0
    every = np.arange(len(points))
    holder = _far_side(points, facing, part_of, buried, every, WALL * size)
    # which side is which: how well a point is seen, and what lies round it. A fist held to the chest hides the
    # chest's outside too, but not what is beside it; at a cuff the two sides meet, but are seen differently
    clear = seen + _around(surface, seen)
    pairs = (holder >= 0) & (clear[holder] > clear + LESS)
    if pairs.sum() < HOLLOW * len(points):
        return data, 0.0
    rest, mine, holder = every[~pairs & (seen < INSIDE)], every[pairs], holder[pairs]
    torn = model.apart(mine, holder) > DRIFTED * size
    if not torn.any():
        return data, 0.0
    tied = np.zeros(len(points), dtype=bool)
    tied[mine[torn]] = True
    model.follow(mine[torn], holder[torn])
    # the few inside points with no wall of their own (the middle of a fist) go with one beside them that was tied
    beside = _beside(surface, rest, np.concatenate([np.flatnonzero(seen >= INSIDE), mine[seen[mine] < INSIDE]]), BESIDE * size)
    lost = (beside >= 0) & tied[beside]
    rest, beside = rest[lost], beside[lost]
    late = model.apart(rest, beside) > DRIFTED * size
    model.follow(rest[late], beside[late])
    return model.saved(), float(torn.sum() + late.sum()) / len(points)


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
