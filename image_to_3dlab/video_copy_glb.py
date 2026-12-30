"""The 3D model side of "Copy a video": is this model one the engine can animate, and the small
edits made to the file before and after (`viewer/actionmesh_api.py`).

The engine (ActionMesh V2) adds a skin and a move to a GLB without touching its shape, UVs or
pictures. It takes one mesh in one piece, with no skeleton or move of its own and nothing
moved by a setting in the file. `model_problem` says so in words, before the long run.

Two edits, both on the file's JSON only (the shape and picture bytes are never rewritten):

* Our own models store their pictures as WebP and say a reader must understand that
  (`EXT_texture_webp` under `extensionsRequired`). The engine never reads the pictures, but it
  refuses any file that requires an extension. `without_required` hands it a copy that does
  not say so; `with_required` puts the line back on what it made.
* `standing_still` is the animated file without its move: the model with its new skin, at rest.

No model code here, and nothing from the engine's own source.
"""

from __future__ import annotations

from typing import Any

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
