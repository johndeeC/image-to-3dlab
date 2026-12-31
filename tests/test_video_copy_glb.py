"""image_to_3dlab/video_copy_glb.py: which models the engine can animate, said in words, and the
two small edits made to the file around the run."""

from __future__ import annotations

import numpy as np
import pytest
from glb_fixtures import copied_video_glb, plain_model_glb, with_buttons

from image_to_3dlab import video_copy_glb as vg
from image_to_3dlab.glb_turn import build_glb, parse_glb


def test_a_model_as_the_studio_makes_it_is_taken():
    for data in (plain_model_glb(), plain_model_glb(required=("EXT_texture_webp",)),
                 plain_model_glb(node={"translation": [0, 0, 0], "scale": [1, 1, 1]})):
        assert vg.check_model(data)["meshes"]


def test_a_model_the_engine_cannot_animate_is_refused_in_words(tmp_path):
    moving = copied_video_glb(tmp_path / "moving.glb", joints=8, frames=16)["path"].read_bytes()
    with pytest.raises(ValueError, match="already has a skeleton or a move. Pick it as it was before Rig"):
        vg.check_model(moving)
    with pytest.raises(ValueError, match="in several pieces. Copy a video takes one piece: Finish it first"):
        vg.check_model(plain_model_glb(pieces=2))
    for setting in ({"translation": [0, 1, 0]}, {"rotation": [0, 0.7071, 0, 0.7071]}, {"scale": [2, 2, 2]},
                    {"matrix": [2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 1]}):
        with pytest.raises(ValueError, match="moved, turned or sized by a setting in its file"):
            vg.check_model(plain_model_glb(node=setting))
    with pytest.raises(ValueError, match=r"cannot read \(KHR_draco_mesh_compression\)"):
        vg.check_model(plain_model_glb(required=("KHR_draco_mesh_compression", "EXT_texture_webp")))
    with pytest.raises(ValueError, match="not a GLB model we can read"):
        vg.check_model(b"not a glb at all")
    assert vg.model_problem({"asset": {}}) == vg.NO_SHAPE
    assert vg.model_problem({"meshes": [{"primitives": [{}]}], "nodes": [{}]}) == vg.NO_SHAPE


def test_a_setting_on_a_parent_node_counts_too():
    document = {"meshes": [{"primitives": [{}]}], "nodes": [{"children": [1], "scale": [0.01, 0.01, 0.01]}, {"mesh": 0}]}
    assert vg.model_problem(document) == vg.MOVED


def test_the_picture_line_is_taken_out_for_the_engine_and_put_back_after():
    ours = plain_model_glb(required=("EXT_texture_webp",))
    handed, taken = vg.without_required(ours)
    assert taken == ["EXT_texture_webp"]
    document, binary = parse_glb(handed)
    assert "extensionsRequired" not in document and document["extensionsUsed"] == ["EXT_texture_webp"]
    assert binary == parse_glb(ours)[1]                              # the shape and pictures are not touched
    back, _ = parse_glb(vg.with_required(handed, taken))
    assert back["extensionsRequired"] == ["EXT_texture_webp"] and back["extensionsUsed"] == ["EXT_texture_webp"]
    plain = plain_model_glb()
    assert vg.without_required(plain) == (plain, []) and vg.with_required(plain, []) is plain


def test_what_the_engine_made_is_read_back_and_stood_still(tmp_path):
    made = copied_video_glb(tmp_path / "moving.glb", joints=8, frames=16, fps=12.0)["path"].read_bytes()
    facts = vg.move_facts(made)
    assert facts == {"joints": 9, "frames": 16, "seconds": 1.25, "fps": 12.0, "meshes": 1}
    still = vg.standing_still(made)
    document, binary = parse_glb(still)
    assert "animations" not in document and len(document["skins"][0]["joints"]) == 9
    assert binary.rstrip(b"\0") == parse_glb(made)[1].rstrip(b"\0")
    with pytest.raises(ValueError, match="no skin or no move"):
        vg.move_facts(still)
    with pytest.raises(ValueError, match="no skin or no move"):
        vg.move_facts(plain_model_glb())


def skin_of(data: bytes) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    document, binary = parse_glb(data)
    names = document["meshes"][0]["primitives"][0]["attributes"]
    return tuple(np.array(vg._rows(document, bytearray(binary), names[name]))
                 for name in ("POSITION", "JOINTS_0", "WEIGHTS_0"))


@pytest.fixture
def tube(tmp_path):
    """A bending tube, 8 frames, and a place on its side (point 180) where a button can sit."""
    truth = copied_video_glb(tmp_path / "moving.glb", joints=48, frames=8, rings=21, around=16)
    return truth, truth["vertices"][180] + [.005, 0, 0]


@pytest.mark.parametrize("seam", [False, True])
@pytest.mark.parametrize("path", [None, np.zeros((8, 3))], ids=["no joint", "a joint that never moves"])
def test_a_part_that_hangs_in_the_air_is_tied_to_the_nearest_point(tube, seam, path):
    truth, spot = tube
    body = truth["vertices"]
    made = with_buttons(truth, [spot, body[300] + [.005, 0, 0]], seam=seam, path=path)
    fixed, parts = vg.hold_loose_parts(made)
    assert parts == 2                                                 # a paint seam does not make a part two
    points, joints, weights = skin_of(fixed)
    before, own = skin_of(made), len(body)
    assert np.array_equal(points, before[0])                          # the shape is not touched, nor the body's skin
    assert np.array_equal(joints[:own], before[1][:own]) and np.array_equal(weights[:own], before[2][:own])
    each = (len(points) - own) // 2
    for number in range(2):
        mine = slice(own + number * each, own + (number + 1) * each)
        gaps = np.linalg.norm(points[mine][:, None] - body[None], axis=-1)
        near = np.unravel_index(gaps.argmin(), gaps.shape)[1]
        assert (joints[mine] == joints[near]).all() and (weights[mine] == weights[near]).all()
    again = vg.hold_loose_parts(fixed)
    assert again[1] == 0 and again[0] is fixed                        # nothing left to do


def test_a_small_part_that_slides_off_what_it_touched_is_tied_back(tube):
    truth, spot = tube
    body = truth["expected"][:, 180] - truth["expected"][:1, 180]     # how the tube itself goes there
    away = np.linspace(0, 1, 8)[:, None] * [0.2, 0, 0]
    assert vg.hold_loose_parts(with_buttons(truth, [spot], path=body + away))[1] == 1
    follows = with_buttons(truth, [spot], path=body)
    assert vg.hold_loose_parts(follows)[0] is follows                 # it keeps up: left as the engine made it


def test_a_part_that_never_touched_may_move_by_itself(tube):
    truth, spot = tube
    bird = with_buttons(truth, [spot + [.5, 0, 0]], path=np.linspace(0, 1, 8)[:, None] * [1.0, 0, 0])
    assert vg.hold_loose_parts(bird)[0] is bird


def test_a_model_with_no_loose_parts_is_handed_back_as_it_was(tube):
    made = tube[0]["path"].read_bytes()
    still = vg.standing_still(made)
    plain = plain_model_glb()
    for data in (made, still, plain):
        assert vg.hold_loose_parts(data) == (data, 0)


def test_when_nothing_moves_there_is_nothing_to_tie_a_part_to(tube):
    document, binary = parse_glb(tube[0]["path"].read_bytes())
    document["nodes"].append({"name": "elsewhere"})
    for channel in document["animations"][0]["channels"]:
        channel["target"]["node"] = len(document["nodes"]) - 1        # the move turns something else
    frozen = build_glb(document, binary)
    assert vg.hold_loose_parts(frozen) == (frozen, 0)
