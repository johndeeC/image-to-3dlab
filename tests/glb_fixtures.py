"""A minimal but valid GLB (a JSON chunk and a BIN chunk), for tests that rewrite one.

Real files come from Blender or a backend; the code that sets `asset.generator` must still
see a well-formed file, so these fixtures are parsed the same way, not faked bytes.
"""

from __future__ import annotations

import json
import struct

GLB_MAGIC = 0x46546C67
JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942


def valid_glb(*, generator: str = "test exporter", asset_extra: dict | None = None,
              binary: bytes = b"\x00\x00\x00\x00") -> bytes:
    asset = {"version": "2.0", "generator": generator}
    asset.update(asset_extra or {})
    payload = json.dumps({"asset": asset}).encode()
    payload += b" " * ((4 - len(payload) % 4) % 4)
    json_chunk = struct.pack("<II", len(payload), JSON_CHUNK) + payload
    bin_chunk = struct.pack("<II", len(binary), BIN_CHUNK) + binary
    body = json_chunk + bin_chunk
    return struct.pack("<III", GLB_MAGIC, 2, 12 + len(body)) + body


def read_glb(data: bytes) -> tuple[dict, bytes]:
    """(JSON document, BIN chunk) from a GLB."""
    magic, version, _ = struct.unpack_from("<III", data, 0)
    assert (magic, version) == (GLB_MAGIC, 2)
    offset, document, binary = 12, None, b""
    while offset < len(data):
        length, kind = struct.unpack_from("<II", data, offset)
        chunk = data[offset + 8:offset + 8 + length]
        if kind == JSON_CHUNK:
            document = json.loads(chunk)
        elif kind == BIN_CHUNK:
            binary = chunk
        offset += 8 + length
    return document, binary


def walking_glb(*, seconds: float = 1.0, lift: float = 0.1, fps: int = 30) -> bytes:
    """A two-legged skeleton with one move: each foot lifted once a loop, half a loop apart
    (the left lands at 0.25 of the loop, the right at 0.75), built with the shipped GLB writer.
    Hips with a spine and head, and two legs of thigh, shin, ankle and toe; no mesh."""
    import numpy as np

    from image_to_3dlab.glb_turn import build_glb

    nodes = [{"name": "hips", "translation": [0, 1.0, 0], "children": [1, 3, 7]},
             {"name": "spine", "translation": [0, 0.3, 0], "children": [2]},
             {"name": "head", "translation": [0, 0.4, 0]}]
    for x in (0.1, -0.1):                       # glTF's +X is the model's left
        first = len(nodes)
        nodes += [{"translation": [x, -0.05, 0], "children": [first + 1]},
                  {"translation": [0, -0.45, 0.02], "children": [first + 2]},
                  {"translation": [0, -0.42, -0.02], "children": [first + 3]},
                  {"translation": [0, -0.06, 0.12]}]
    for i, node in enumerate(nodes):
        node.setdefault("name", f"bone_{i}")
    blob, views, accessors = bytearray(), [], []

    def add(values, kind: str) -> int:
        data = np.asarray(values, dtype="<f4").tobytes()
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob.extend(data)
        accessors.append({"bufferView": len(views) - 1, "componentType": 5126, "count": len(values), "type": kind})
        return len(accessors) - 1

    count = int(round(seconds * fps)) + 1
    share = np.linspace(0.0, 1.0, count)
    keys = add(share * seconds, "SCALAR")
    samplers, channels = [], []
    for ankle, lands in ((5, 0.25), (9, 0.75)):
        swing = ((share - lands) % 1.0 - 0.6) / 0.4          # down for 0.6 of the loop, then one arc
        up = np.where(swing > 0, lift * np.sin(np.pi * np.clip(swing, 0, 1)), 0.0)
        places = np.tile(nodes[ankle]["translation"], (count, 1)) + np.stack([0 * up, up, 0 * up], axis=1)
        samplers.append({"input": keys, "output": add(places, "VEC3"), "interpolation": "LINEAR"})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": ankle, "path": "translation"}})
    document = {"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "nodes": nodes,
                "skins": [{"joints": list(range(len(nodes)))}],
                "animations": [{"name": "walk", "samplers": samplers, "channels": channels}],
                "buffers": [{"byteLength": len(blob)}], "bufferViews": views, "accessors": accessors}
    return build_glb(document, bytes(blob))


def _tiny_png(side: int = 8) -> bytes:
    """A small colour picture, written by hand: a checker of two colours."""
    import zlib

    rows = b"".join(b"\x00" + b"".join(bytes((200, 120, 60) if (x + y) % 2 else (60, 120, 200)) for x in range(side))
                    for y in range(side))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def copied_video_glb(path, *, joints: int = 1024, frames: int = 20, fps: float = 12.0, seed: int = 0,
                     rings: int = 61, around: int = 64) -> dict:
    """Write the kind of animated GLB "Copy a video" makes, and answer what it should look like moving.

    One mesh with one primitive (a standing tube about 1.7 m tall, Y up, with UVs and a small
    picture), and a skin of many loose joints instead of a skeleton: a top node "joints" with
    `joints` children "joint_<m>", each resting on the surface. The skin lists the top node
    first, so a vertex's joint 0 is the top node, which never moves and holds whatever weight
    is left over. Four joints a vertex. One move, "deformation": every child joint has a place
    and a turn keyed on every frame, `fps` frames a second. Here the tube bends and twists.

    Returns the truth to check a reader against, in the file's own axes (Y up): `rest`
    [joints, 3], `translations` [frames, joints, 3], `rotations` [frames, joints, 4] (x, y, z, w),
    `vertices` [V, 3], `expected` [frames, V, 3] (each vertex where linear-blend skinning puts
    it), `joint_index` and `weights` [V, 4], `names`, and `path`, `joints`, `frames`, `fps`."""
    import numpy as np

    if joints < 1 or frames < 2:
        raise ValueError("a copied video has at least one joint and two frames")
    rng = np.random.default_rng(seed)
    height, radius = 1.7, 0.22
    up = np.linspace(0.0, height, rings)
    turn = np.arange(around + 1) * (2 * np.pi / around)          # the seam's column is there twice, for the UVs
    wide = radius * (0.55 + 0.45 * np.sin(np.pi * up / height))  # narrow at the feet and the head
    vertices = np.stack([np.outer(wide, np.cos(turn)), np.repeat(up[:, None], around + 1, axis=1),
                         np.outer(wide, np.sin(turn))], axis=-1).reshape(-1, 3).astype("<f4")
    uvs = np.stack([np.tile(turn / (2 * np.pi), rings), 1.0 - np.repeat(up / height, around + 1)], axis=-1).astype("<f4")
    normals = np.stack([np.tile(np.cos(turn), rings), np.zeros(len(vertices)), np.tile(np.sin(turn), rings)], axis=-1).astype("<f4")
    a = (np.arange(rings - 1)[:, None] * (around + 1) + np.arange(around)[None, :]).reshape(-1)
    b, c, d = a + 1, a + around + 1, a + around + 2
    faces = np.stack([a, c, b, b, c, d], axis=-1).reshape(-1, 3).astype("<u4")

    joints = min(joints, len(vertices))
    rest = vertices[np.sort(rng.choice(len(vertices), joints, replace=False))].astype("<f4")
    near = min(3, joints)
    gaps = np.linalg.norm(vertices[:, None, :].astype(np.float64) - rest[None, :, :], axis=-1) if joints <= 64 else None
    if gaps is None:                                             # many joints: in slices, to keep it small
        gaps = np.concatenate([np.linalg.norm(part[:, None, :].astype(np.float64) - rest[None], axis=-1)
                               for part in np.array_split(vertices, 16)])
    nearest = np.argsort(gaps, axis=1, kind="stable")[:, :near]
    pull = 1.0 / (np.take_along_axis(gaps, nearest, axis=1) + 0.02)
    pull = 0.95 * pull / pull.sum(axis=1, keepdims=True)         # the last 5% stays on the still top node
    joint_index = np.zeros((len(vertices), 4), dtype="<u2")
    weights = np.zeros((len(vertices), 4), dtype=np.float64)
    joint_index[:, :near], weights[:, :near] = nearest + 1, pull
    weights[:, near] = 1.0 - weights[:, :near].sum(axis=1)       # joint 0, the top node
    order = np.argsort(-weights, axis=1, kind="stable")          # heaviest first
    joint_index = np.take_along_axis(joint_index, order, axis=1)
    weights = np.take_along_axis(weights, order, axis=1).astype("<f4")

    # the move: the tube leans over (a turn about Z that grows with height) and twists (about Y)
    beat = np.sin(2 * np.pi * np.arange(frames) / max(frames - 1, 1))
    lean = 0.9 * beat[:, None] * (rest[None, :, 1] / height)
    twist = 0.7 * (1 - np.cos(2 * np.pi * np.arange(frames) / max(frames - 1, 1)))[:, None] * (rest[None, :, 1] / height) / 2
    qz = np.stack([0 * lean, 0 * lean, np.sin(lean / 2), np.cos(lean / 2)], axis=-1)
    qy = np.stack([0 * twist, np.sin(twist / 2), 0 * twist, np.cos(twist / 2)], axis=-1)

    def times(p, q):                                             # two turns as one: q first, then p
        px, py, pz, pw = np.moveaxis(p, -1, 0)
        qx, qy_, qz_, qw = np.moveaxis(q, -1, 0)
        return np.stack([pw * qx + px * qw + py * qz_ - pz * qy_, pw * qy_ - px * qz_ + py * qw + pz * qx,
                         pw * qz_ + px * qy_ - py * qx + pz * qw, pw * qw - px * qx - py * qy_ - pz * qz_], axis=-1)

    def matrices(q):
        x, y, z, w = np.moveaxis(q.astype(np.float64), -1, 0)
        return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], axis=-1),
                         np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], axis=-1),
                         np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], axis=-1)], axis=-2)

    rotations = times(qz, qy)
    rotations = (rotations / np.linalg.norm(rotations, axis=-1, keepdims=True)).astype("<f4")
    turned = matrices(rotations)                                 # [frames, joints, 3, 3], from the numbers as stored
    sway = np.stack([0.15 * beat, 0 * beat, 0.05 * beat], axis=-1)[:, None, :]
    translations = (np.einsum("tmij,mj->tmi", matrices(qz), rest.astype(np.float64)) + sway).astype("<f4")

    held = np.concatenate([np.zeros((1, 3)), rest.astype(np.float64)])
    expected = np.empty((frames, len(vertices), 3), dtype=np.float64)
    for t in range(frames):
        turns = np.concatenate([np.eye(3)[None], turned[t]])
        places = np.concatenate([np.zeros((1, 3)), translations[t].astype(np.float64)])
        posed = np.zeros((len(vertices), 3))
        for k in range(4):
            j = joint_index[:, k]
            moved = np.einsum("vij,vj->vi", turns[j], vertices.astype(np.float64) - held[j]) + places[j]
            posed += weights[:, k:k + 1].astype(np.float64) * moved
        expected[t] = posed

    blob, views, accessors = bytearray(), [], []

    def add(values, kind: str, component: int, target: int | None = None, bounds: bool = False) -> int:
        values = np.ascontiguousarray(values)
        blob.extend(b"\x00" * ((4 - len(blob) % 4) % 4))
        view = {"buffer": 0, "byteOffset": len(blob), "byteLength": values.nbytes}
        if target:
            view["target"] = target
        views.append(view)
        blob.extend(values.tobytes())
        accessor = {"bufferView": len(views) - 1, "componentType": component, "type": kind,
                    "count": values.size if kind == "SCALAR" else len(values)}
        if bounds:
            flat = values.reshape(accessor["count"], -1)
            accessor["min"], accessor["max"] = flat.min(axis=0).tolist(), flat.max(axis=0).tolist()
        accessors.append(accessor)
        return len(accessors) - 1

    attributes = {"POSITION": add(vertices, "VEC3", 5126, 34962, bounds=True), "NORMAL": add(normals, "VEC3", 5126, 34962),
                  "TEXCOORD_0": add(uvs, "VEC2", 5126, 34962), "JOINTS_0": add(joint_index, "VEC4", 5123, 34962),
                  "WEIGHTS_0": add(weights, "VEC4", 5126, 34962)}
    indices = add(faces.reshape(-1), "SCALAR", 5125, 34963)
    binds = np.tile(np.eye(4, dtype="<f4"), (joints + 1, 1, 1))
    binds[1:, :3, 3] = -rest                                     # a pure slide back to the middle
    inverse_binds = add(binds.transpose(0, 2, 1).reshape(-1, 16), "MAT4", 5126)   # glTF keeps a matrix column by column
    keys = add((np.arange(frames, dtype="<f4") / np.float32(fps)).astype("<f4"), "SCALAR", 5126, bounds=True)
    names = ["joints", *(f"joint_{m}" for m in range(joints))]
    nodes = [{"name": "body", "mesh": 0, "skin": 0}, {"name": names[0], "children": list(range(2, joints + 2))}]
    nodes += [{"name": names[m + 1], "translation": rest[m].tolist()} for m in range(joints)]
    samplers, channels = [], []
    for path_name, values, kind in (("translation", translations, "VEC3"), ("rotation", rotations, "VEC4")):
        for m in range(joints):
            samplers.append({"input": keys, "output": add(values[:, m], kind, 5126), "interpolation": "LINEAR"})
            channels.append({"sampler": len(samplers) - 1, "target": {"node": m + 2, "path": path_name}})
    picture = _tiny_png()
    blob.extend(b"\x00" * ((4 - len(blob) % 4) % 4))
    views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(picture)})
    blob.extend(picture)
    blob.extend(b"\x00" * ((4 - len(blob) % 4) % 4))
    document = {
        "asset": {"version": "2.0", "generator": "test copied video"}, "scene": 0, "scenes": [{"nodes": [0, 1]}],
        "nodes": nodes,
        "meshes": [{"name": "body", "primitives": [{"attributes": attributes, "indices": indices, "material": 0, "mode": 4}]}],
        "materials": [{"name": "skin", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0,
                                                                "roughnessFactor": 0.8}}],
        "textures": [{"source": 0, "sampler": 0}], "samplers": [{"magFilter": 9728, "minFilter": 9728}],
        "images": [{"name": "skin", "mimeType": "image/png", "bufferView": len(views) - 1}],
        "skins": [{"joints": list(range(1, joints + 2)), "inverseBindMatrices": inverse_binds, "skeleton": 1}],
        "animations": [{"name": "deformation", "samplers": samplers, "channels": channels}],
        "buffers": [{"byteLength": len(blob)}], "bufferViews": views, "accessors": accessors,
    }
    payload = json.dumps(document, separators=(",", ":")).encode()
    payload += b" " * ((4 - len(payload) % 4) % 4)
    body = (struct.pack("<II", len(payload), JSON_CHUNK) + payload + struct.pack("<II", len(blob), BIN_CHUNK) + bytes(blob))
    from pathlib import Path

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<III", GLB_MAGIC, 2, 12 + len(body)) + body)
    return {"path": path, "joints": joints, "frames": frames, "fps": float(fps), "names": names, "rest": rest,
            "translations": translations, "rotations": rotations, "vertices": vertices, "faces": faces,
            "joint_index": joint_index, "weights": weights, "expected": expected.astype(np.float32)}


def plain_model_glb(*, required: tuple[str, ...] = (), node: dict | None = None, pieces: int = 1) -> bytes:
    """A small still model as the studio's engines write one: one mesh, one triangle, no
    skeleton. `required` are extensions it says a reader must understand (our models: WebP
    pictures); `node` adds settings to the node that holds the mesh; `pieces` how many
    primitives the mesh has."""
    import numpy as np

    from image_to_3dlab.glb_turn import build_glb

    points = np.array([[0, 0, 0], [0.5, 0, 0], [0, 1.7, 0]], dtype=np.float32)
    primitive = {"attributes": {"POSITION": 0}, "mode": 4}
    document = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
                "nodes": [{"mesh": 0, **(node or {})}],
                "meshes": [{"primitives": [dict(primitive) for _ in range(pieces)]}],
                "buffers": [{"byteLength": points.nbytes}],
                "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": points.nbytes}],
                "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                               "min": [0, 0, 0], "max": [0.5, 1.7, 0]}]}
    if required:
        document["extensionsRequired"] = list(required)
        document["extensionsUsed"] = list(required)
    return build_glb(document, points.tobytes())


def _with_more(truth: dict, points, faces, path=None) -> bytes:
    """`copied_video_glb`'s file with more points and faces in its one mesh (`faces` count from the
    file's own first point). They hang on joint 0, the top node, which never moves; with a `path`
    ([frames, 3], how far they go from where they rest) on one new joint that goes that way."""
    import numpy as np

    from image_to_3dlab import video_copy_glb as vg
    from image_to_3dlab.glb_turn import build_glb, parse_glb

    document, binary = parse_glb(truth["path"].read_bytes())
    buffer, primitive, skin = bytearray(binary), document["meshes"][0]["primitives"][0], document["skins"][0]
    def view(values) -> int:
        buffer.extend(b"\0" * (-len(buffer) % 4))
        document["bufferViews"].append({"buffer": 0, "byteOffset": len(buffer), "byteLength": values.nbytes})
        buffer.extend(values.tobytes())
        return len(document["bufferViews"]) - 1

    def longer(index: int, extra) -> None:
        old = np.array(vg._rows(document, bytearray(binary), index))
        both = np.concatenate([old, np.asarray(extra).reshape(-1, old.shape[1]).astype(old.dtype)])
        document["accessors"][index].update(bufferView=view(both), byteOffset=0, count=len(both))

    joint = 0
    if path is not None:
        joint, move = len(skin["joints"]), document["animations"][0]
        document["nodes"].append({"name": "its_own"})
        node = len(document["nodes"]) - 1
        document["nodes"][skin["joints"][0]]["children"].append(node)
        skin["joints"].append(node)
        longer(skin["inverseBindMatrices"], np.eye(4))
        keys = np.asarray(path, "<f4")
        document["accessors"].append({"bufferView": view(keys), "componentType": 5126, "count": len(keys), "type": "VEC3"})
        move["samplers"].append({"input": move["samplers"][0]["input"], "output": len(document["accessors"]) - 1})
        move["channels"].append({"sampler": len(move["samplers"]) - 1, "target": {"node": node, "path": "translation"}})
    more = {"POSITION": points, "JOINTS_0": np.tile([joint, 0, 0, 0], (len(points), 1)),
            "WEIGHTS_0": np.tile([1.0, 0, 0, 0], (len(points), 1))}
    for name, extra in more.items():
        longer(primitive["attributes"][name], extra)
    longer(primitive["indices"], faces)
    primitive["attributes"] = {name: primitive["attributes"][name] for name in more}      # no paint needed here
    document["buffers"][0]["byteLength"] = len(buffer)
    return build_glb(document, bytes(buffer))


def with_buttons(truth: dict, places, *, seam: bool = False, path=None) -> bytes:
    """`copied_video_glb`'s file with a small separate square at each of `places`.

    With no `path` they hang on joint 0, which never moves: what the engine writes for a part too
    small to get a joint. With one they get a joint of their own that goes that way (`_with_more`).
    `seam` makes each square of two triangles that share no points, as a paint seam does."""
    import numpy as np

    square = np.array([[0, 0, 0], [0, .02, 0], [0, 0, .02], [0, .02, .02]], "<f4")
    corners = np.array([0, 1, 2, 2, 1, 3], "<u4")
    if seam:
        square, corners = square[corners], np.arange(6, dtype="<u4")
    points = np.concatenate([square + np.array(place, "<f4") for place in places]).astype("<f4")
    faces = np.concatenate([corners + len(truth["vertices"]) + number * len(square) for number in range(len(places))]).astype("<u4")
    return _with_more(truth, points, faces, path)


def with_inner_skin(truth: dict, *, around: int, wall: float = 0.012, joined: bool = True, path=None) -> bytes:
    """`copied_video_glb`'s tube as a 3D engine builds one: hollow, with a second skin `wall` inside
    the first that faces the hollow and stays behind when the tube moves (or goes along `path`).
    `around` is the one the tube was made with. `joined`: the two meet in a rim at both open ends.
    Otherwise each is closed with a lid of its own: a sealed hollow, two separate parts."""
    import numpy as np

    outer = np.asarray(truth["vertices"], dtype=np.float64)
    count, ring = len(outer), around + 1
    wide = np.linalg.norm(outer[:, [0, 2]], axis=1, keepdims=True)
    inner = outer.copy()
    inner[:, [0, 2]] *= (wide - wall) / wide
    rows = count // ring
    a = (np.arange(rows - 1)[:, None] * ring + np.arange(around)[None, :]).reshape(-1)
    faces = [np.stack([a, a + 1, a + ring, a + 1, a + ring + 1, a + ring], axis=-1).reshape(-1) + count]     # the tube's own, turned round
    if joined:
        low, high = np.arange(around), np.arange(around) + (rows - 1) * ring
        faces += [np.stack([low, low + 1, low + count, low + 1, low + 1 + count, low + count], axis=-1).reshape(-1),
                  np.stack([high, high + count, high + 1, high + 1, high + count, high + 1 + count], axis=-1).reshape(-1)]
    else:
        fan, top = np.arange(1, around - 1), (rows - 1) * ring
        below, above = np.stack([0 * fan, fan, fan + 1], axis=-1), np.stack([0 * fan, fan + 1, fan], axis=-1) + top
        faces += [below.reshape(-1), above.reshape(-1), below[:, ::-1].reshape(-1) + count, above[:, ::-1].reshape(-1) + count]
    return _with_more(truth, inner.astype("<f4"), np.concatenate(faces).astype("<u4"), path)
