"""Save as (scripts/blender_convert.py) and Put together (scripts/blender_combine_parts.py): the parts
that run without Blender."""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import blender_combine_parts as combine
import blender_convert as convert


def test_save_as_reads_in_and_out_and_refuses_an_unknown_type():
    assert convert.parse_args(["blender", "--", "a.glb", "b.fbx"]) == (Path("a.glb"), Path("b.fbx"))
    with pytest.raises(SystemExit, match="must end in"):
        convert.parse_args(["--", "a.glb", "b.stl"])
    with pytest.raises(SystemExit, match="usage"):
        convert.parse_args(["--", "a.glb"])


def test_parts_are_laid_out_in_a_centred_row_with_a_gap():
    assert combine.row_offsets([1.0, 1.0], gap=0.5) == [-0.75, 0.75]
    assert combine.row_offsets([2.0, 1.0, 1.0], gap=0.0) == [-1.0, 0.5, 1.5]
    assert combine.row_offsets([]) == []


def test_put_together_takes_an_out_and_two_or_more_parts_named_by_their_files():
    out, ins = combine.parse_args(["--", "all.glb", "a.glb", "b.glb"])
    assert out == Path("all.glb") and ins == [Path("a.glb"), Path("b.glb")]
    with pytest.raises(SystemExit, match="usage"):
        combine.parse_args(["--", "all.glb", "a.glb"])
    assert combine.object_name(Path("left-hand__part__20261116__sf3d__x.glb")) == "left-hand"
    assert combine.object_name(Path("props/x/finished/sword/sword_LOD0.glb")) == "sword"


def _glb(times: list[float] | None, *, offset: int = 0, stride: int | None = None) -> bytes:
    """The smallest GLB with one move whose keys fall at `times` (None: no move at all)."""
    document: dict = {"asset": {"version": "2.0"}}
    binary = b""
    if times is not None:
        step = stride or 4
        binary = b"\0" * offset + b"".join(struct.pack("<f", t).ljust(step, b"\0") for t in times)
        view = {"buffer": 0, "byteOffset": offset, "byteLength": len(binary) - offset}
        if stride:
            view["byteStride"] = stride
        document |= {"buffers": [{"byteLength": len(binary)}], "bufferViews": [view],
                     "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(times), "type": "SCALAR"}],
                     "animations": [{"samplers": [{"input": 0, "output": 0}], "channels": []}]}
    text = json.dumps(document).encode()
    text += b" " * (-len(text) % 4)
    binary += b"\0" * (-len(binary) % 4)
    chunks = struct.pack("<II", len(text), 0x4E4F534A) + text
    if binary:
        chunks += struct.pack("<II", len(binary), 0x004E4942) + binary
    return struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)) + chunks


@pytest.mark.parametrize("fps", [24, 30, 60])
def test_save_as_reads_a_moves_own_frame_rate(fps):
    assert convert.clip_fps(_glb([i / fps for i in range(40)])) == fps


def test_frame_rate_is_read_past_an_offset_and_a_stride_and_one_odd_gap():
    times = [i / 30 for i in range(20)] + [5.0]           # a held last key must not change the answer
    assert convert.clip_fps(_glb(times, offset=8, stride=8)) == 30


@pytest.mark.parametrize("data", [b"", b"not a glb at all", _glb(None), _glb([0.5]), _glb([1.0, 1.0, 1.0])])
def test_no_frame_rate_without_a_readable_move(data):
    assert convert.clip_fps(data) is None


def test_bone_spheres_are_left_out_where_blender_can_be_told():
    assert convert.import_options({"filepath", "disable_bone_shape"}) == {"disable_bone_shape": True}
    assert convert.import_options({"filepath"}) == {}
