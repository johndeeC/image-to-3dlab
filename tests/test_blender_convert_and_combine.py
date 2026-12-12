"""Save as (scripts/blender_convert.py) and Put together (scripts/blender_combine_parts.py): the parts
that run without Blender, and one run of FBX for Unreal in the real Blender where there is one."""

from __future__ import annotations

import io
import json
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from image_to_3dlab.blender import find_blender

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import blender_combine_parts as combine
import blender_convert as convert


def test_save_as_reads_in_and_out_and_refuses_an_unknown_type():
    assert convert.parse_args(["blender", "--", "a.glb", "b.fbx"]) == (Path("a.glb"), Path("b.fbx"), False)
    with pytest.raises(SystemExit, match="must end in"):
        convert.parse_args(["--", "a.glb", "b.stl"])
    with pytest.raises(SystemExit, match="usage"):
        convert.parse_args(["--", "a.glb"])


def test_fbx_for_unreal_is_asked_for_after_out_and_only_goes_with_fbx():
    assert convert.parse_args(["blender", "--", "a.glb", "b.fbx", "--unreal"]) == (Path("a.glb"), Path("b.fbx"), True)
    assert convert.parse_args(["--", "a.glb", "B.FBX", "--unreal"])[2] is True
    with pytest.raises(SystemExit, match="--unreal goes with an .fbx"):
        convert.parse_args(["--", "a.glb", "b.obj", "--unreal"])
    with pytest.raises(SystemExit, match="usage"):
        convert.parse_args(["--", "a.glb", "b.fbx", "--unity"])
    assert convert.kind_name(".fbx", unreal=True) == "FBX for Unreal"
    assert [convert.kind_name(k) for k in (".fbx", ".obj", ".usdz")] == ["FBX", "OBJ", "USDZ"]


def test_fbx_keeps_every_frame_and_obj_names_its_pictures_by_file_name_alone():
    # 0.0: Blender's own 1.0 drops keys it can guess back, and the bones drift from the source by millimetres
    assert convert.export_options(".fbx") == {"path_mode": "COPY", "embed_textures": True, "add_leaf_bones": False,
                                              "bake_anim": True, "bake_anim_simplify_factor": 0.0}
    # STRIP: a bare file name in the .mtl, never a path; the script writes the pictures itself.
    # The last one makes the .mtl say roughness and metal in the words made for them (map_Pr, map_Pm)
    assert convert.export_options(".obj") == {"path_mode": "STRIP", "export_materials": True, "export_pbr_extensions": True}
    assert convert.export_options(".usdz") == {}          # what USDZ is asked for depends on the Blender: usd_options


def test_a_writer_is_only_asked_for_what_this_blender_knows():
    asked = convert.export_options(".obj")
    assert convert.only_known(asked, {"filepath", "path_mode", "export_materials", "export_pbr_extensions"}) == asked
    assert convert.only_known(asked, {"filepath", "path_mode", "export_materials"}) == {"path_mode": "STRIP", "export_materials": True}


def test_a_picture_keeps_its_ending_only_when_it_is_png_or_jpeg():
    assert convert.picture_ending(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") == ".png"
    assert convert.picture_ending(b"\xff\xd8\xff\xe0\x00\x10JFIF") == ".jpg"
    for other in (b"RIFF\xacP\x04\x00WEBPVP8 ", b"", b"\x89PN", b"not a picture"):     # WEBP and the rest: written again as PNG
        assert convert.picture_ending(other) is None


def test_a_picture_file_is_named_in_plain_letters_with_its_real_ending_and_no_two_alike():
    taken: set[str] = set()
    assert convert.picture_file("Image_0", ".png", taken) == "Image_0.png"
    assert convert.picture_file("detail normal (2k)", ".jpg", taken) == "detail_normal_2k.jpg"     # an .mtl cannot name a file with a space
    assert convert.picture_file("wood.webp", ".png", taken) == "wood.png"           # the ending it had goes, the real one comes
    assert convert.picture_file("Image_0.001", ".png", taken) == "Image_0_001.png"
    assert convert.picture_file("../../etc/passwd", ".png", taken) == "etc_passwd.png"     # a name, never a path
    assert convert.picture_file("图", ".png", taken) == "picture.png" and convert.picture_file("", ".jpg", taken) == "picture.jpg"
    assert taken == set()                                   # the caller says what is taken
    taken = {"image_0.png", "image_0_2.png"}                # some disks cannot tell IMAGE_0 from image_0
    assert convert.picture_file("IMAGE_0", ".png", taken) == "IMAGE_0_3.png"
    assert convert.picture_file("IMAGE_0", ".jpg", taken) == "IMAGE_0.jpg"


def test_the_pictures_an_mtl_names_are_read_each_once_past_their_options():
    mtl = """# Blender 5.3.0 MTL File: 'None'
newmtl Steel
Ks 0.500000 0.500000 0.500000
Pcr 0.030000
map_Kd Coat.png
map_Pm Shared_metallic.png
map_Pr Shared_roughness.png
map_Bump -bm 1.000000 Dents.jpg

newmtl Brass
Kd 0.800000 0.800000 0.800000
map_Pm Shared_metallic.png
map_Pr -s 1 1 1 -o 0 0 0 Shared_roughness.png
bump Dents.jpg
"""
    assert convert.mtl_pictures(mtl) == ["Coat.png", "Shared_metallic.png", "Shared_roughness.png", "Dents.jpg"]
    assert convert.mtl_pictures("newmtl Plain\nKd 0.8 0.8 0.8\nmap_Kd\n") == []        # a picture line with no file names none


def test_colour_rows_are_bytes_top_row_first_and_lose_see_through_only_when_there_is_none():
    # 2 wide, 2 high, bottom row first, as Blender hands it over
    solid = [c for value in (10, 20, 30, 40) for c in (value / 255, (value + 1) / 255, (value + 2) / 255, 1.0)]
    assert convert.colour_rows(solid, 2, 2).tolist() == [[[30, 31, 32], [40, 41, 42]], [[10, 11, 12], [20, 21, 22]]]
    clear = [*solid[:3], 0.5, *solid[4:]]
    rows = convert.colour_rows(clear, 2, 2)
    assert rows.shape == (2, 2, 4) and rows[1, 0].tolist() == [10, 11, 12, 128] and rows.dtype == np.uint8
    assert convert.colour_rows([0.25, 0.5, 0.75, 1.0], 2, 2).tolist() == [[191, 255], [64, 128]]       # one number a pixel: grey


def test_usdz_asks_for_its_pictures_in_the_words_this_blender_knows():
    # Blender 5 dropped `export_textures`; asked for it, Save as USDZ stopped before writing a file
    assert convert.usd_options({"filepath", "export_textures_mode", "overwrite_textures"}) == {"export_textures_mode": "NEW"}
    assert convert.usd_options({"filepath", "export_textures"}) == {"export_textures": True}
    assert convert.usd_options({"filepath"}) == {}


def test_fbx_for_unreal_is_plain_fbx_plus_centimetres_and_a_turn():
    extra = {"apply_scale_options": "FBX_SCALE_NONE", "apply_unit_scale": True, "bake_space_transform": True,
             "axis_forward": "Z", "axis_up": "Y"}
    assert convert.export_options(".fbx", unreal=True) == convert.export_options(".fbx") | extra
    assert convert.CM == 100.0
    # the turn stays on the nodes when Blender's writer cannot be trusted to bake it; all else is the same
    assert convert.export_options(".fbx", unreal=True, bake_turn=False) == (
        convert.export_options(".fbx", unreal=True) | {"bake_space_transform": False})
    assert convert.export_options(".fbx", bake_turn=False) == convert.export_options(".fbx")


def test_the_turn_is_baked_unless_a_turned_node_hangs_two_deep():
    rig = {"Armature": ("ARMATURE", None), "Body": ("MESH", "Armature"), "Hat": ("MESH", "Armature")}
    assert convert.turn_bakes(rig) is True                                 # a skeleton never takes the turn
    assert convert.turn_bakes({"world": ("EMPTY", None), "geometry_0": ("MESH", "world")}) is True
    assert convert.turn_bakes({"chest": ("MESH", None)}) is True and convert.turn_bakes({}) is True
    props = {"helmet": ("EMPTY", None), "world": ("EMPTY", "helmet"), "geometry_0": ("MESH", "world")}
    assert convert.turn_bakes(props) is False                              # Blender's writer turns the third one twice
    assert convert.turn_bakes(rig | {"Buckle": ("MESH", "Body")}) is False   # so it does a mesh hung on a skinned one
    assert convert.turn_bakes(rig | {"Lens": ("CAMERA", "Hat")}) is True     # a camera takes no turn to get wrong


def test_only_places_grow_and_a_bone_grows_with_its_skeleton():
    grow = lambda path: convert.curve_factor(path, here=100.0, bones=250.0)
    assert grow("location") == 100.0 and grow("delta_location") == 100.0
    assert grow('pose.bones["bone_0"].location') == 250.0
    assert grow('pose.bones["hips.location"].location') == 250.0        # a dot in a bone's name is still a bone
    for still in ("rotation_quaternion", "rotation_euler", "scale", "delta_scale", 'pose.bones["bone_0"].scale',
                  'pose.bones["bone_0"].rotation_quaternion', 'pose.bones["location"].scale',
                  'key_blocks["Smile"].value', 'modifiers["x"].strength'):
        assert grow(still) == 1.0, still


def test_a_size_is_folded_in_only_when_it_is_the_same_all_round():
    assert convert.even_scale((1.0, 1.0, 1.0)) == 1.0
    assert convert.even_scale((0.01, 0.0100001, 0.0099999)) == pytest.approx(0.01)
    assert convert.even_scale((2.0, 2.0, 1.0)) is None                  # squashed: stays on the node
    assert convert.even_scale((-1.0, 1.0, 1.0)) is None                 # mirrored: stays on the node
    assert convert.even_scale((0.0, 0.0, 0.0)) is None


@pytest.mark.skipif(find_blender() is None, reason="needs Blender")
def test_fbx_for_unreal_leaves_no_size_on_a_node_and_the_picture_as_it_was(tmp_path):
    """The real script in the real Blender, on a scene built by tests/blender_unreal_scene.py."""
    done = subprocess.run([str(find_blender()), "--background", "--factory-startup", "--python-exit-code", "1",
                           "--python", str(REPO / "tests" / "blender_unreal_scene.py"), "--", str(REPO / "scripts"), str(tmp_path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    result = json.loads(next(line for line in done.stdout.splitlines() if line.startswith("RESULT::"))[len("RESULT::"):])
    unfolded = ["Flat", "Slider"]                       # a squash and a keyed size cannot be folded into the shape
    scene = result["scene"]
    assert scene["kept"] == scene["sized"] == unfolded and scene["unit"] == 0.01
    assert scene["travel_m"] == 6.0 and scene["grown_gap_cm"] < 0.01          # the walk grew with the walker
    # nested: nodes hang two deep, where Blender cannot bake the turn. straight: saved with no GLB between
    for name, turn_on_nodes in (("nested", True), ("flat", False), ("nested straight", True), ("flat straight", False)):
        made = result[name]
        assert made["sized"] == unfolded and made["unit"] == 1.0 and made["armature"] is True, (name, made)
        assert made["twin_turned"] is turn_on_nodes, (name, made)
        assert made["picture_gap_mm"] < 0.05, (name, made)
    for name in ("nested", "flat"):                     # the GLB's first track is a still one with two keys: it read as 2
        assert result[name]["first_track_keys"] == 2 and result[name]["fps"] == 30, (name, result[name])
    assert "UNREAL:: these keep a size of their own" in done.stdout and "(FBX for Unreal)" in done.stdout
    # plain FBX keeps every frame too: thinned, this scene's slow lean sat 0.15 mm off between its keys
    assert result["plain"]["picture_gap_mm"] < 0.05 and result["plain"]["unit"] == 1.0 and "(FBX)" in done.stdout, result["plain"]
    # roughness and metallic, kept as the green and blue of one picture, each reach the FBX as a grey picture of their own
    for name in ("nested", "flat", "nested straight", "flat straight", "plain"):
        shine, inside = result[name]["shine"], result[name]["shine_pictures"]
        for material in ("Steel", "Brass", "Felt"):     # two that share a picture; one at half strength, its blue flat
            for socket in ("Roughness", "Metallic"):
                assert shine[f"{material} {socket}"] == {"gap": 0, "numbers": True}, (name, material, socket, shine)
        assert [n.rsplit("_", 1)[1] for n in inside] == ["metallic", "roughness"] * 2, (name, inside)     # the shared one made once
        assert (shine["Paint Roughness"], shine["Paint Metallic"]) == pytest.approx((0.3, 0.9), abs=1e-3)   # numbers stay numbers
        if name.endswith("straight"):                   # a picture with no pixels is left as it was, and said
            assert isinstance(shine["Lost Roughness"], float) and isinstance(shine["Lost Metallic"], float), (name, shine)
    assert "SHINE:: no pixels to read in the shine picture of: Lost" in done.stdout
    # USDZ is one zipped file: the scene first, as the format asks, and this Blender's writer took what it was asked
    assert result["usdz"]["inside"][:1] == ["scene.usdc"] and result["usdz"]["bytes"] > 1000, result["usdz"]
    # OBJ: its pictures lie beside it as files, the .mtl names each by its bare file name, and it reads back.
    # obj: the real script on a GLB. obj straight: no GLB between, with pictures a GLB of ours never holds
    for name, stem in (("obj", "painted"), ("obj straight", "loose")):
        made = result[name]
        assert made["maps"]["Steel"] == ["map_Bump", "map_Kd", "map_Pm", "map_Pr"], (name, made["maps"])   # bumps, colour, metal, roughness
        assert made["maps"]["Brass"] == ["map_Pm", "map_Pr"] and made["maps"]["Felt"][-2:] == ["map_Pm", "map_Pr"], (name, made["maps"])
        for picture, head in made["heads"].items():     # a real ending that is what the file is, and a name with no folder in it
            assert head in (".png", ".jpg") and picture.endswith(head) and "/" not in picture and "\\" not in picture, (name, made["heads"])
        # nothing else beside it: the picture the two shine ones were cut from is not written
        assert made["folder"] == sorted([f"{stem}.obj", f"{stem}.mtl", *made["named"]]), (name, made["folder"])
        assert made["box_gap_mm"] < 0.01, (name, made)
        assert made["sizes"]["Steel"] == {"Base Color": [16, 8], "Normal": [8, 8], "Roughness": [8, 4], "Metallic": [8, 4]}, (name, made["sizes"])
        assert made["colour_gap"]["Steel"] == 0, (name, made["colour_gap"])
        for material in ("Steel", "Brass", "Felt"):     # the pixels are the source's. An .mtl cannot say a picture holds
            for socket in ("Roughness", "Metallic"):    # numbers, not colour, and Blender's OBJ reader takes these two as colour
                assert made["shine"][f"{material} {socket}"]["gap"] == 0, (name, material, socket, made["shine"])
        assert (made["shine"]["Paint Roughness"], made["shine"]["Paint Metallic"]) == pytest.approx((0.3, 0.9), abs=1e-3)
    loose = result["obj straight"]
    assert loose["maps"]["Felt"] == ["map_Kd", "map_Pm", "map_Pr"] and loose["maps"]["Paint"] == ["map_Kd"], loose["maps"]
    assert loose["heads"]["Stripe_see-through.png"] == ".png" and loose["sizes"]["Felt"]["Base Color"] == [8, 8], loose   # the WEBP, written again as PNG
    assert loose["colour_gap"] == {"Steel": 0, "Felt": 0, "Paint": 0} and loose["tile_copied"] is True, loose
    assert "(OBJ)" in done.stdout


def test_a_grey_picture_is_one_channel_top_row_first_as_bytes():
    # Blender hands pixels over as floats, bottom row first: here 2 wide, 3 high, green = 10 * row + column
    pixels = [c for row in range(3) for column in range(2) for c in (0.9, (10 * row + column) / 255, 0.2, 1.0)]
    assert convert.grey_rows(pixels, 2, 3, 1).tolist() == [[20, 21], [10, 11], [0, 1]]
    assert convert.grey_rows(pixels, 2, 3, 2).tolist() == [[51, 51]] * 3
    assert convert.grey_rows(pixels, 2, 3, 1, strength=2.0).tolist() == [[40, 42], [20, 22], [0, 2]]
    assert convert.grey_rows(pixels, 2, 3, 0, strength=4.0).tolist() == [[255, 255]] * 3              # never past white
    assert convert.grey_rows([0.25, 0.5, 0.75, 1.0], 2, 2, 2).tolist() == [[191, 255], [64, 128]]       # one number a pixel
    assert convert.grey_rows(pixels, 2, 3, 1).dtype == np.uint8


@pytest.mark.parametrize("width, height", [(1, 1), (5, 3), (64, 48)])
def test_a_grey_png_reads_back_as_the_bytes_it_was_made_from(width, height):
    rows = np.random.default_rng(width).integers(0, 256, (height, width), dtype=np.uint8)
    rows[0, 0], rows[-1, -1] = 0, 255
    with Image.open(io.BytesIO(convert.png_bytes(rows))) as picture:
        assert (picture.mode, picture.size) == ("L", (width, height))
        assert np.array_equal(np.asarray(picture), rows)


def test_a_flat_grey_png_is_small():
    assert len(convert.png_bytes(np.full((512, 512), 77, np.uint8))) < 1000


@pytest.mark.parametrize("depth, mode", [(3, "RGB"), (4, "RGBA")])
def test_a_colour_png_reads_back_as_the_bytes_it_was_made_from(depth, mode):
    rows = np.random.default_rng(depth).integers(0, 256, (7, 5, depth), dtype=np.uint8)
    with Image.open(io.BytesIO(convert.png_bytes(rows))) as picture:
        assert (picture.mode, picture.size) == (mode, (5, 7))
        assert np.array_equal(np.asarray(picture), rows)
    with pytest.raises(ValueError, match="grey, colour or colour with see-through"):
        convert.png_bytes(np.zeros((2, 2, 2), np.uint8))


def test_a_png_packed_with_less_effort_is_bigger_and_still_exact():
    rows = (np.add.outer(np.arange(256), np.arange(256)) % 251).astype(np.uint8)
    rows = np.stack([rows, rows[::-1], rows.T], axis=2)
    quick, small = convert.png_bytes(rows, effort=1), convert.png_bytes(rows)
    assert len(quick) > len(small) and convert.WHOLE_PICTURE_EFFORT < 9
    with Image.open(io.BytesIO(quick)) as picture:
        assert np.array_equal(np.asarray(picture), rows)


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


def _glb(*tracks: list[float] | None, offset: int = 0, stride: int | None = None, moves: list[list[int]] | None = None) -> bytes:
    """The smallest GLB whose keys fall at `tracks`, one list of times each (None: no move at all).
    `moves` lists, per move, which track each of its channels reads; left out, it is one move
    that reads every track once."""
    document: dict = {"asset": {"version": "2.0"}}
    binary = b""
    if tracks != (None,):
        step = stride or 4
        views = []
        for times in tracks:
            binary += b"\0" * offset
            views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(times) * step} | ({"byteStride": stride} if stride else {}))
            binary += b"".join(struct.pack("<f", t).ljust(step, b"\0") for t in times)
        document |= {"buffers": [{"byteLength": len(binary)}], "bufferViews": views,
                     "accessors": [{"bufferView": i, "componentType": 5126, "count": len(times), "type": "SCALAR"}
                                   for i, times in enumerate(tracks)],
                     "animations": [{"samplers": [{"input": track, "output": 0} for track in move], "channels": []}
                                    for move in (moves or [list(range(len(tracks)))])]}
    text = json.dumps(document).encode()
    text += b" " * (-len(text) % 4)
    binary += b"\0" * (-len(binary) % 4)
    chunks = struct.pack("<II", len(text), 0x4E4F534A) + text
    if binary:
        chunks += struct.pack("<II", len(binary), 0x004E4942) + binary
    return struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)) + chunks


def _keyed(fps: float, frames: int = 40, first: int = 0) -> list[float]:
    """Key times of a track keyed on every frame."""
    return [i / fps for i in range(first, first + frames)]


@pytest.mark.parametrize("fps", [24, 30, 60])
def test_save_as_reads_a_moves_own_frame_rate(fps):
    assert convert.clip_fps(_glb(_keyed(fps))) == fps
    assert convert.clip_fps(_glb(_keyed(fps, first=1))) == fps            # ours start on frame 1


def test_frame_rate_is_read_past_an_offset_and_a_stride_and_one_odd_gap():
    times = [i / 30 for i in range(20)] + [5.0]           # a held last key must not change the answer
    assert convert.clip_fps(_glb(times, offset=8, stride=8)) == 30
    assert convert.clip_fps(_glb([0.0, 2.0], times, offset=8, stride=8)) == 30


def test_frame_rate_comes_from_every_track_not_only_the_first():
    held = [1 / 30, 20 / 30]                              # a still channel: Blender keeps its first and last key
    assert convert.clip_fps(_glb(held, _keyed(30, 20, first=1))) == 30     # read 2 when only the first was looked at
    assert convert.clip_fps(_glb(held, _keyed(30, 20, first=1), moves=[[0], [1, 1, 1]])) == 30   # the busy track is in a later move
    assert convert.clip_fps(_glb([0.5], _keyed(60))) == 60                 # a track with one key changes nothing
    assert convert.clip_fps(_glb(_keyed(24), [0.0, 1.0], moves=[[0] * 150 + [1] * 6])) == 24     # as ours are: two tracks, shared


def test_tracks_that_share_their_key_times_are_read_once():
    glb = _glb(_keyed(30), [0.0, 1.0], moves=[[0, 0, 1, 0], [1, 0]])
    assert convert.key_times(glb) == [pytest.approx(_keyed(30)), [0.0, 1.0]]


def test_frame_rate_puts_every_key_on_a_whole_frame_when_no_track_has_them_all():
    assert convert.keyed_rate([[1 / 30, 10 / 30, 20 / 30]]) == 30          # frames 1, 10 and 20: the gaps alone say 3
    assert convert.keyed_rate([[0.0, 0.5], [0.0, 1 / 3, 2 / 3]]) == 6      # two thin tracks that never share a frame
    assert convert.keyed_rate([held := [1 / 30, 20 / 30]]) == 30 and convert.clip_fps(_glb(held)) == 30


def test_frame_rate_falls_back_to_the_busiest_tracks_usual_gap():
    odd = [*_keyed(30), 0.0171]                           # one key off every frame: no rate fits them all
    assert convert.keyed_rate([[0.0, 2.0], [0.0, 3.0], odd]) == 30
    assert convert.keyed_rate([_keyed(29.97, 120)]) == 30                  # a rate that is not a whole number
    assert convert.keyed_rate([_keyed(1400)]) is None and convert.keyed_rate([[0.0, 5.1234, 11.4321, 17.7777, 23.1415]]) is None    # too fast, too slow
    assert convert.keyed_rate([[0.0, float("inf"), float("nan")]]) is None
    assert convert.keyed_rate([]) is None and convert.keyed_rate([[], [2.0]]) is None


@pytest.mark.parametrize("data", [b"", b"not a glb at all", _glb(None), _glb([0.5]), _glb([1.0, 1.0, 1.0]),
                                  _glb(_keyed(30))[:-40], _glb(_keyed(30), moves=[[0, 7]])])
def test_no_frame_rate_without_a_readable_move(data):
    assert convert.clip_fps(data) is None


def test_bone_spheres_are_left_out_where_blender_can_be_told():
    assert convert.import_options({"filepath", "disable_bone_shape"}) == {"disable_bone_shape": True}
    assert convert.import_options({"filepath"}) == {}
