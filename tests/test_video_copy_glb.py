"""image_to_3dlab/video_copy_glb.py: which models the engine can animate, said in words, and the
two small edits made to the file around the run."""

from __future__ import annotations

import pytest
from glb_fixtures import copied_video_glb, plain_model_glb

from image_to_3dlab import video_copy_glb as vg
from image_to_3dlab.glb_turn import parse_glb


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
