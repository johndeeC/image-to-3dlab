"""image_to_3dlab/video_copy_glb.py: which models the engine can animate, said in words, and the
small edits made to the file around the run."""

from __future__ import annotations

import numpy as np
import pytest
from glb_fixtures import (
    copied_video_glb,
    plain_model_glb,
    with_buttons,
    with_inner_skin,
)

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


# ----------------------------------------------------------------------------- hollow models

@pytest.fixture
def pipe(tmp_path):
    """A bending tube fine enough to be a wall: 41 rings of 32."""
    return copied_video_glb(tmp_path / "pipe.glb", joints=48, frames=8, rings=41, around=32)


def between_the_skins(data: bytes, count: int) -> np.ndarray:
    """How far each inner point gets from the outer point it lies against, beyond the wall's own 12 mm, at its worst."""
    model = vg._Skinned(data)
    return model.apart(np.arange(count, 2 * count), np.arange(count))


@pytest.mark.parametrize("joined", [True, False], ids=["open at the ends", "sealed"])
def test_the_inside_of_a_hollow_model_goes_with_its_outside(pipe, joined):
    """The figure with four hands: the engine moved the arms and left their inner skin behind."""
    count = len(pipe["vertices"])
    made = with_inner_skin(pipe, around=32, joined=joined)
    assert between_the_skins(made, count).max() > 0.5                 # half a metre behind
    fixed, share = vg.hold_inner_skin(made)
    assert between_the_skins(fixed, count).max() < 0.03 and 0.4 < share <= 0.5
    before, after = skin_of(made), skin_of(fixed)
    assert np.array_equal(before[0], after[0])                        # the shape is not touched
    assert np.array_equal(before[1][:count], after[1][:count]) and np.array_equal(before[2][:count], after[2][:count])   # nor what you see
    assert vg.hold_inner_skin(fixed) == (fixed, 0.0)                  # and once is enough


def test_an_inner_skin_that_keeps_up_is_left_as_the_engine_made_it(pipe):
    still = with_inner_skin(pipe, around=32)
    document, binary = parse_glb(still)
    document["nodes"].append({"name": "elsewhere"})
    for channel in document["animations"][0]["channels"]:
        channel["target"]["node"] = len(document["nodes"]) - 1        # nothing moves, so nothing comes apart
    together = build_glb(document, binary)
    assert vg.hold_inner_skin(together) == (together, 0.0)


def test_a_model_that_is_not_hollow_is_handed_back_as_it_was(pipe, tube):
    solid = pipe["path"].read_bytes()
    thick = with_inner_skin(pipe, around=32, wall=0.05)               # too far apart to be one wall: a body in a loose coat
    for data in (solid, thick, vg.standing_still(solid), plain_model_glb(), with_buttons(tube[0], [tube[1]])):
        assert vg.hold_inner_skin(data) == (data, 0.0)


def test_only_what_lies_through_the_material_is_the_far_side_of_a_wall():
    """Two slabs a hair apart: each side's partner is the other face of its own slab, never the slab next to it."""
    left, right = np.array([[0.0, 0, 0], [0.01, 0, 0]]), np.array([[0.012, 0, 0], [0.022, 0, 0]])
    points = np.concatenate([left, right])
    facing = np.array([[-1.0, 0, 0], [1, 0, 0], [-1, 0, 0], [1, 0, 0]])
    one_part, none_buried = np.zeros(4, dtype=int), np.array([False])
    find = lambda part_of, buried: vg._far_side(points, facing, part_of, buried, np.arange(4), 0.011).tolist()
    assert find(one_part, none_buried) == [1, 0, 3, 2]
    assert find(np.array([0, 1, 2, 3]), np.zeros(4, dtype=bool)) == [-1, -1, -1, -1]         # four loose sheets are nobody's wall
    assert find(np.array([0, 1, 2, 3]), np.array([True, False, False, False])) == [1, -1, -1, -1]


def test_what_can_be_seen_from_outside_tells_the_skins_apart(pipe):
    model = vg._Skinned(with_inner_skin(pipe, around=32, joined=False))
    seen = vg._seen(model.points, model.faces, vg._facing(model.points, model.faces), model.size)
    count = len(pipe["vertices"])
    assert seen[:count].min() > 0.75 and np.median(seen[count:]) == 0 and seen[count:].max() < 0.5
