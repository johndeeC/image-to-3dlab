"""The stand-in for what "Copy a video" makes (tests/glb_fixtures.copied_video_glb): one mesh, a
skin of many loose joints, one move. Checked here as a file, with no Blender."""

from __future__ import annotations

import numpy as np
import pytest
from glb_fixtures import copied_video_glb, read_glb

FLOAT, SHORT = 5126, 5123
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
KINDS = {FLOAT: "<f4", SHORT: "<u2", 5125: "<u4"}


def numbers(document: dict, binary: bytes, index: int) -> np.ndarray:
    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    width = WIDTH[accessor["type"]]
    flat = np.frombuffer(binary, KINDS[accessor["componentType"]], accessor["count"] * width, view.get("byteOffset", 0))
    return flat.reshape(accessor["count"], width) if width > 1 else flat


@pytest.fixture(scope="module", params=[(8, 16), (1024, 20)], ids=["small", "full"])
def made(request, tmp_path_factory):
    joints, frames = request.param
    truth = copied_video_glb(tmp_path_factory.mktemp("copied") / "copied.glb", joints=joints, frames=frames)
    data = truth["path"].read_bytes()
    return truth, data, *read_glb(data)


def test_it_is_a_whole_glb_with_one_mesh_of_one_primitive_and_no_node_transform(made):
    _, data, document, binary = made
    assert data[:4] == b"glTF" and int.from_bytes(data[8:12], "little") == len(data)
    assert document["buffers"][0]["byteLength"] == len(binary)
    assert len(document["meshes"]) == 1 and len(document["meshes"][0]["primitives"]) == 1
    holder = next(node for node in document["nodes"] if node.get("mesh") == 0)
    assert not {"matrix", "translation", "rotation", "scale"} & set(holder)
    primitive = document["meshes"][0]["primitives"][0]
    assert {"POSITION", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0"} <= set(primitive["attributes"]) and "targets" not in primitive
    assert document["images"][0]["mimeType"] == "image/png"
    assert all(view["byteOffset"] + view["byteLength"] <= len(binary) for view in document["bufferViews"])


def test_the_skin_is_a_top_node_and_its_loose_joints(made):
    truth, _, document, binary = made
    skin, nodes = document["skins"][0], document["nodes"]
    assert len(skin["joints"]) == truth["joints"] + 1 == len(truth["names"])
    top = nodes[skin["joints"][0]]
    assert top["name"] == "joints" and top["children"] == skin["joints"][1:] and skin["skeleton"] == skin["joints"][0]
    assert [nodes[i]["name"] for i in skin["joints"][1:3]] == ["joint_0", "joint_1"][:truth["joints"]]
    assert all("children" not in nodes[i] for i in skin["joints"][1:])
    binds = numbers(document, binary, skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
    assert len(binds) == truth["joints"] + 1
    assert np.allclose(binds[:, :3, :3], np.eye(3)) and np.allclose(binds[1:, :3, 3], -truth["rest"])
    assert np.allclose([nodes[i]["translation"] for i in skin["joints"][1:]], truth["rest"])


def test_every_vertex_has_four_joints_whose_weights_add_to_one(made):
    truth, _, document, binary = made
    attributes = document["meshes"][0]["primitives"][0]["attributes"]
    count = document["accessors"][attributes["POSITION"]]["count"]
    joints, weights = numbers(document, binary, attributes["JOINTS_0"]), numbers(document, binary, attributes["WEIGHTS_0"])
    assert document["accessors"][attributes["JOINTS_0"]]["componentType"] == SHORT
    assert joints.shape == weights.shape == (count, 4) == truth["weights"].shape
    assert joints.max() <= truth["joints"] and np.allclose(weights.sum(axis=1), 1.0, atol=1e-6)
    assert (np.diff(weights, axis=1) <= 1e-7).all()                  # heaviest first
    assert (joints == 0).any(axis=1).all()                           # the top node holds what is left over
    assert len(np.unique(joints)) > min(truth["joints"], 8) * 0.9     # the joints are all in use


def test_the_move_keys_every_joint_on_every_frame(made):
    truth, _, document, binary = made
    move = document["animations"][0]
    assert move["name"] == "deformation" and len(move["channels"]) == 2 * truth["joints"]
    assert {s["interpolation"] for s in move["samplers"]} == {"LINEAR"}
    assert {c["target"]["path"] for c in move["channels"]} == {"translation", "rotation"}
    keys = numbers(document, binary, move["samplers"][0]["input"])
    assert len(keys) == truth["frames"] and keys[-1] == pytest.approx((truth["frames"] - 1) / truth["fps"])
    by_target = {(c["target"]["node"], c["target"]["path"]): move["samplers"][c["sampler"]]["output"] for c in move["channels"]}
    last = document["skins"][0]["joints"][-1]
    assert np.array_equal(numbers(document, binary, by_target[(last, "translation")]), truth["translations"][:, -1])
    assert np.array_equal(numbers(document, binary, by_target[(last, "rotation")]), truth["rotations"][:, -1])
    assert np.allclose(np.linalg.norm(truth["rotations"], axis=-1), 1.0, atol=1e-6)


def test_the_truth_moves_and_starts_at_rest(made):
    truth = made[0]
    assert truth["expected"].shape == (truth["frames"], len(truth["vertices"]), 3)
    assert np.allclose(truth["expected"][0], truth["vertices"], atol=1e-5)     # frame 0 is the pose it was given in
    assert np.abs(truth["expected"] - truth["vertices"]).max() > 0.3          # and it plainly moves
    assert np.ptp(truth["vertices"][:, 1]) == pytest.approx(1.7)
