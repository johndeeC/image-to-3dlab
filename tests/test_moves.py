"""Your moves (image_to_3dlab/moves.py): what a clip must be to come in, the folder and record
it gets, the licence it carries, and that an id can never point outside the library or stand in
for a ready-made move. Every check runs the shipped functions on real arrays."""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer"), str(REPO / "scripts")]

import kimodo_retarget as kr

from image_to_3dlab import moves

PRESETS = REPO / "image_to_3dlab" / "motions" / "presets.json"


def kimodo_clip(frames=30, seed=0, samples=None) -> dict[str, np.ndarray]:
    """A clip as Kimodo writes it: turns for 77 joints, and where each joint is."""
    rng = np.random.default_rng(seed)
    shape = (frames, 77) if samples is None else (samples, frames, 77)
    return {"global_rot_mats": kr.quaternions_to_matrices(rng.normal(size=(*shape, 4))).astype(np.float32),
            "posed_joints": rng.normal(size=(*shape, 3)).astype(np.float32),
            "foot_contacts": np.zeros((frames, 6), dtype=np.float32)}


def npz(arrays: dict) -> bytes:
    held = io.BytesIO()
    np.savez(held, **arrays)
    return held.getvalue()


def packed_clip(frames=30, seed=0) -> dict[str, np.ndarray]:
    raw = kimodo_clip(frames, seed)
    return moves.pack_clip(raw["global_rot_mats"], raw["posed_joints"])


# ------------------------------------------------------------------ what comes in

def test_a_kimodo_clip_comes_in_packed_and_reads_back_as_the_same_motion(tmp_path):
    raw = kimodo_clip()
    packed, was = moves.read_clip(npz(raw))
    assert was == "kimodo"
    assert set(packed) == {"quats", "joints0", "hips", "fps"}
    assert packed["quats"].shape == (30, 77, 4) and packed["quats"].dtype == np.float16
    assert float(packed["fps"]) == 30.0
    made = moves.import_move(tmp_path, "spin.npz", npz(raw), licence="mine")
    turns, joints0, hips = kr.load_motion(tmp_path / made["id"] / moves.MOVE_FILE)   # what the retarget reads
    assert np.allclose(joints0, raw["posed_joints"][0], atol=1e-6)
    assert np.allclose(hips, raw["posed_joints"][:, kr.SOMA_INDEX["Hips"]], atol=1e-6)
    assert np.abs(turns - raw["global_rot_mats"]).max() < 0.01


def test_an_already_packed_clip_comes_in_as_it_is():
    clip = packed_clip()
    packed, was = moves.read_clip(npz(clip))
    assert was == "packed"
    for key in ("quats", "joints0", "hips"):
        assert np.array_equal(packed[key], clip[key]) and packed[key].dtype == clip[key].dtype


def test_a_clip_with_several_takes_uses_the_first():
    raw = kimodo_clip(samples=2)
    packed, _ = moves.read_clip(npz(raw))
    assert np.allclose(packed["joints0"], raw["posed_joints"][0, 0])


def _broken(change) -> bytes:
    raw = kimodo_clip()
    change(raw)
    return npz(raw)


def _set(key, value):
    def change(raw):
        raw[key] = value
    return change


def _nan(raw):
    raw["posed_joints"][3, 5, 1] = np.nan


def _infinite(raw):
    raw["global_rot_mats"][2, 2, 0, 0] = np.inf


def _not_turns(raw):
    raw["global_rot_mats"] *= 3.0


@pytest.mark.parametrize("data, says", [
    (b"", "empty"),
    (b"not a zip at all", "not a move file"),
    (npz({"other": np.zeros(3)}), "needs global_rot_mats and posed_joints"),
    (npz({"global_rot_mats": kimodo_clip()["global_rot_mats"]}), "needs global_rot_mats and posed_joints"),
    (_broken(_set("global_rot_mats", np.zeros((30, 22, 3, 3), dtype=np.float32))), "22 joints"),
    (_broken(_set("posed_joints", np.zeros((30, 77, 2), dtype=np.float32))), "does not fit"),
    (_broken(_set("posed_joints", np.zeros((12, 77, 3), dtype=np.float32))), "does not fit"),
    (_broken(_set("posed_joints", np.zeros((30, 77, 3), dtype=np.int32))), "numbers"),
    (_broken(_nan), "not a number"),
    (_broken(_infinite), "not a number"),
    (_broken(_not_turns), "not turns"),
    (npz(kimodo_clip(frames=3)), "too short"),
    (npz({**kimodo_clip(), "fps": np.float32(60)}), "30 frames a second"),
    (npz({**kimodo_clip(), "fps": np.float32(0)}), "30 frames a second"),
])
def test_a_clip_that_is_not_a_soma_move_is_refused_in_plain_words(data, says):
    with pytest.raises(ValueError, match=says):
        moves.read_clip(data)


def test_a_clip_that_runs_too_long_is_refused():
    frames = int(moves.MAX_SECONDS * moves.FPS) + 1
    clip = {"quats": np.tile(np.array([1, 0, 0, 0], dtype=np.float16), (frames, 77, 1)),
            "joints0": np.zeros((77, 3), dtype=np.float32), "hips": np.zeros((frames, 3), dtype=np.float32),
            "fps": np.float32(30)}
    with pytest.raises(ValueError, match="longer than 60 seconds"):
        moves.read_clip(npz(clip))


def test_packed_turns_that_are_all_zero_are_refused():
    clip = packed_clip()
    clip["quats"][4, 9] = 0
    with pytest.raises(ValueError, match="not turns"):
        moves.read_clip(npz(clip))


def test_a_file_holding_python_objects_is_never_unpickled():
    with pytest.raises(ValueError, match="not a move file"):
        moves.read_clip(npz({**kimodo_clip(), "posed_joints": np.array([{"run": "me"}], dtype=object)}))


def test_a_file_past_the_size_limit_is_refused_before_it_is_opened(tmp_path):
    with pytest.raises(ValueError, match=f"larger than {moves.UPLOAD_LIMIT // (1024 * 1024)} MB"):
        moves.import_move(tmp_path, "big.npz", b"x" * (moves.UPLOAD_LIMIT + 1))
    with pytest.raises(ValueError, match="ends in .npz"):
        moves.import_move(tmp_path, "walk.bvh", npz(kimodo_clip()))
    assert not list(tmp_path.iterdir())


# ------------------------------------------------------------------ the folder and the record

def test_an_imported_move_gets_its_folder_its_clip_and_its_record(tmp_path):
    data = npz(kimodo_clip(frames=45))
    made = moves.import_move(tmp_path, "Victory Spin!.npz", data, licence="cc-by",
                             link="https://example.org/clips/7", description="  spins,  then bows ",
                             loop=False, in_place=True, tool="test")
    folder = tmp_path / made["id"]
    assert moves.MOVE_ID.fullmatch(made["id"]) and made["id"].startswith("victory-spin__")
    assert sorted(p.name for p in folder.iterdir()) == ["move.npz", "move.provenance.json"]
    record = json.loads((folder / "move.provenance.json").read_text())
    assert record["schema_version"] == 1 and record["kind"] == "move" and record["id"] == made["id"]
    assert (record["label"], record["description"]) == ("Victory Spin!", "spins, then bows")
    assert (record["frames"], record["fps"], record["seconds"]) == (45, 30.0, 1.5)
    assert record["seed"] is None and record["engine"] is None and record["skeleton"] == "SOMA77"
    assert record["loop"] is False and record["in_place"] is True
    assert record["source"] == "imported" and record["tool"] == "test" and record["made_at"]
    assert record["clip_sha256"] == hashlib.sha256((folder / "move.npz").read_bytes()).hexdigest()
    assert record["imported_from"] == {"filename": "Victory-Spin.npz", "sha256": hashlib.sha256(data).hexdigest(),
                                       "bytes": len(data), "format": "kimodo", "link": "https://example.org/clips/7"}
    licence, = record["licences"]
    assert (licence["name"], licence["classification"], licence["stated_by"]) == ("CC-BY", "commercial-conditional", "you")
    assert record["made_with"]["name"] == "AssetFurnace"          # stamped by the one sidecar writer
    assert made == {"id": made["id"], "label": "Victory Spin!", "description": "spins, then bows", "seconds": 1.5,
                    "frames": 45, "fps": 30.0, "loop": False, "in_place": True, "list": "yours",
                    "licence": "CC-BY", "checked": True, "where": "https://example.org/clips/7",
                    "source": "imported", "made_at": record["made_at"]}


def test_a_name_can_be_given_and_two_moves_cannot_share_one(tmp_path):
    made = moves.import_move(tmp_path, "clip_0031.npz", npz(kimodo_clip()), name="Shield bash")
    assert made["label"] == "Shield bash" and made["id"].startswith("shield-bash__")
    with pytest.raises(ValueError, match='already have a move called "Shield bash"'):
        moves.import_move(tmp_path, "other.npz", npz(kimodo_clip(seed=2)), name="shield BASH")
    assert len(moves.list_moves(tmp_path)) == 1


def test_nothing_is_left_behind_when_an_import_is_refused(tmp_path):
    with pytest.raises(ValueError):
        moves.import_move(tmp_path, "bad.npz", npz({"other": np.zeros(3)}))
    with pytest.raises(ValueError, match="web address"):
        moves.import_move(tmp_path, "ok.npz", npz(kimodo_clip()), licence="cc0", link="javascript:alert(1)")
    with pytest.raises(ValueError, match="true or false"):
        moves.import_move(tmp_path, "ok.npz", npz(kimodo_clip()), loop="maybe")
    assert not tmp_path.exists() or not list(tmp_path.iterdir())


def test_your_moves_are_listed_newest_first_and_only_whole_ones(tmp_path):
    first = moves.import_move(tmp_path, "a.npz", npz(kimodo_clip()), name="first", licence="mine")
    second = moves.import_move(tmp_path, "b.npz", npz(kimodo_clip(seed=1)), name="second")
    (tmp_path / first["id"] / moves.SIDECAR_FILE).write_text(
        json.dumps({**json.loads((tmp_path / first["id"] / moves.SIDECAR_FILE).read_text()),
                    "made_at": "2020-01-01T00:00:00+00:00"}))
    (tmp_path / "orphan__20261211-101010").mkdir()                      # no clip, no record
    (tmp_path / "no-record__20261211-101010").mkdir()
    (tmp_path / "no-record__20261211-101010" / moves.MOVE_FILE).write_bytes(b"x")
    (tmp_path / ".making-abc").mkdir()
    (tmp_path / "notes.txt").write_text("hello")
    assert [m["id"] for m in moves.list_moves(tmp_path)] == [second["id"], first["id"]]
    assert moves.list_moves(tmp_path / "nowhere") == []


def test_a_record_that_names_another_move_is_not_offered(tmp_path):
    made = moves.import_move(tmp_path, "a.npz", npz(kimodo_clip()), name="first")
    sidecar = tmp_path / made["id"] / moves.SIDECAR_FILE
    sidecar.write_text(json.dumps({**json.loads(sidecar.read_text()), "id": "walk"}))
    assert moves.list_moves(tmp_path) == []
    with pytest.raises(LookupError):
        moves.read_move(tmp_path, made["id"])


# ------------------------------------------------------------------ ids and paths

@pytest.mark.parametrize("bad", ["", "walk", "../walk__20261211-101010", "a/b__20261211-101010", "..",
                                 "A__20261211-101010", "a__b__20261211-101010", "a_b__20261211-101010",
                                 "a__20261211-101010/..", "a__20261211-101010\n", ".a__20261211-101010",
                                 None, 7, "x" * 41 + "__20261211-101010"])
def test_an_id_is_a_folder_name_and_nothing_else(tmp_path, bad):
    assert not moves.is_move_id(bad)
    with pytest.raises(LookupError):
        moves.move_folder(tmp_path, bad)


def test_a_link_out_of_the_library_is_not_a_move(tmp_path):
    made = moves.import_move(tmp_path / "moves", "a.npz", npz(kimodo_clip()), name="real")
    elsewhere = tmp_path / "elsewhere"
    (tmp_path / "moves" / made["id"]).rename(elsewhere)
    (tmp_path / "moves" / made["id"]).symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(LookupError):
        moves.move_folder(tmp_path / "moves", made["id"])
    assert moves.list_moves(tmp_path / "moves") == []


def test_no_ready_made_move_or_old_name_could_ever_be_a_library_id():
    index = json.loads(PRESETS.read_text(encoding="utf-8"))
    names = [p["id"] for p in index["presets"]] + list(index["aliases"]) + list(index["aliases"].values())
    assert len(names) > 30 and not any(moves.is_move_id(name) for name in names)
    # ...and no library id fits the pattern a ready-made id must match (viewer/autorig_api.PRESET_ID)
    import autorig_api
    assert not autorig_api.PRESET_ID.fullmatch("spin__20261211-101010")
    assert moves.is_move_id("spin__20261211-101010") and moves.is_move_id("spin-2__20261211-101010-3")


@pytest.mark.parametrize("typed, slug", [("Victory Spin!", "victory-spin"), ("  ", "move"), ("a__b", "a-b"),
                                         ("../../etc", "etc"), ("Ünïcode", "n-code"), ("x" * 90, "x" * 40)])
def test_a_typed_name_becomes_a_safe_folder_name(typed, slug):
    assert moves.safe_name(typed) == slug and moves.is_move_id(f"{slug}__20261211-101010")


# ------------------------------------------------------------------ the clip on play

def test_a_move_is_handed_over_to_play_only_while_its_clip_is_the_one_recorded(tmp_path):
    made = moves.import_move(tmp_path, "a.npz", npz(kimodo_clip()), name="real", licence="mine")
    move = moves.move_to_play(tmp_path, made["id"])
    assert move["clip"] == tmp_path / made["id"] / moves.MOVE_FILE
    assert move["record"]["id"] == made["id"] and move["license"]["name"] == "Your own work"
    (tmp_path / made["id"] / moves.MOVE_FILE).write_bytes(npz(packed_clip(seed=9)))
    with pytest.raises(LookupError, match="changed since it was saved"):
        moves.move_to_play(tmp_path, made["id"])
    with pytest.raises(LookupError, match="no move"):
        moves.move_to_play(tmp_path, "gone__20261211-101010")


# ------------------------------------------------------------------ licences

def test_what_you_say_about_a_clip_is_what_is_recorded_and_nothing_said_is_not_checked():
    assert moves.DEFAULT_LICENCE == "not-checked"
    nothing = moves.stated_licence(None, None)
    assert (nothing["name"], nothing["classification"], nothing["verified"]) == ("Not checked", "unverified", False)
    mine = moves.stated_licence("mine", None)
    assert (mine["name"], mine["classification"], mine["stated_by"]) == ("Your own work", "commercial-clear", "you")
    assert moves.stated_licence("cc0", "https://example.org/1")["classification"] == "commercial-clear"
    by = moves.stated_licence("CC-BY", "https://example.org/2")
    assert by["classification"] == "commercial-conditional" and by["attribution"] == "https://example.org/2"
    unlinked = moves.stated_licence("cc0", None)             # nobody can check it without the link
    assert unlinked["classification"] == "unverified" and "no link given" in unlinked["name"]
    with pytest.raises(ValueError, match="the licence is one of: Not checked, Mine, CC0"):
        moves.stated_licence("public domain probably", None)


def test_the_licence_words_match_the_ones_sound_files_use():
    import sound_layers_api
    ours = {item["id"]: (item["label"], item["needs_link"]) for item in moves.LICENCES}
    theirs = {item["id"]: (item["label"], item["needs_link"]) for item in sound_layers_api.LICENCES}
    assert ours == theirs
    for choice, link in (("mine", None), ("cc0", "https://example.org/1"), ("cc-by", "https://example.org/2"),
                         ("cc0", None), (None, None)):
        mine, sound = moves.stated_licence(choice, link), sound_layers_api.stated_licence(choice, link)
        assert [mine[k] for k in ("name", "url", "classification")] == [sound[k] for k in ("name", "url", "classification")]


def test_a_moves_licences_join_by_the_rule_sounds_use():
    import sound_api
    mine, by = moves.stated_licence("mine", None), moves.stated_licence("cc-by", "https://example.org/2")
    unknown = {"name": "Somebody's"}                                     # names no class: unverified
    for stack in ([mine], [mine, mine], [mine, by], [by, unknown], [unknown], [], ["text"]):
        ours = moves.combined_licence(stack)
        theirs = sound_api.combined_licence([{"license": item} for item in stack])
        assert (ours["name"], ours["classification"], ours.get("verified")) == \
               (theirs["name"], theirs["classification"], theirs.get("verified")), stack
    assert moves.combined_licence([mine, by])["classification"] == "unverified"


def test_every_ready_made_move_carries_the_licence_it_always_recorded():
    index = json.loads(PRESETS.read_text(encoding="utf-8"))
    always = {"name": "NVIDIA Open Model License",
              "url": "https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/",
              "model": "nvidia/Kimodo-SOMA-RP-v1.1",
              "note": "Clip pre-generated with Kimodo. NVIDIA claims no ownership of outputs."}
    assert len(index["presets"]) >= 30
    for preset in index["presets"]:
        assert moves.shipped_licence(preset, index) == always, preset["id"]
    record = moves.shipped_licence(index["presets"][0], index)
    record["name"] = "changed"                                           # a copy, never the index's own
    assert moves.shipped_licence(index["presets"][0], index) == always


def test_a_ready_made_move_with_no_record_is_not_checked():
    assert moves.shipped_licence({"id": "walk"}, {})["classification"] == "unverified"
    assert moves.shipped_licence({"id": "walk", "made_with": "Other"}, {"licences": {"Kimodo": {"name": "X"}}})["verified"] is False


@pytest.mark.parametrize("source, move, becomes", [
    ("commercial-clear", {"name": "NVIDIA Open Model License"}, "commercial-clear"),   # ready-made: as before
    (None, {"name": "NVIDIA Open Model License"}, None),
    ("commercial-clear", "mine", "commercial-clear"),
    ("commercial-clear", "cc-by", "unverified"),                     # two different classes
    ("territory-restricted", "mine", "unverified"),
    ("commercial-clear", None, "unverified"),                        # nothing stated
    (None, "mine", "unverified"),                                    # the model's own class is unknown
    ("unverified", "mine", "unverified"),
])
def test_a_character_takes_on_the_move_s_class_by_the_mixing_rule(source, move, becomes):
    licence = move if isinstance(move, dict) else moves.stated_licence(move, None)
    record = {"license": {"name": "MIT", "conditions": ["a"]}, "classification": source, "rig": {"tool": "SkinTokens"}}
    before = json.loads(json.dumps(record))
    out = moves.character_record(record, licence)
    assert record == before                                              # the rig's record is not written on
    assert out["classification"] == becomes
    assert out["rig"] == before["rig"] and out["license"]["name"] == "MIT"
    if licence.get("classification") and becomes == "unverified":
        assert out["license"] == {**before["license"], "verified": False}
    else:
        assert out["license"] == before["license"]


def test_a_plain_text_licence_on_the_model_is_kept_when_the_class_drops():
    out = moves.character_record({"license": "CC0", "classification": "commercial-clear"}, moves.stated_licence(None, None))
    assert out["license"] == {"name": "CC0", "verified": False} and out["classification"] == "unverified"
    bare = moves.character_record({}, moves.stated_licence(None, None))
    assert bare["classification"] == "unverified" and bare["license"]["verified"] is False


def test_the_form_is_told_what_an_import_allows():
    told = moves.options_payload()
    assert [item["label"] for item in told["licences"]] == ["Not checked", "Mine", "CC0", "CC-BY (credit needed)"]
    assert told["default_licence"] == "not-checked" and told["upload_mb"] == 64
    assert told["max_seconds"] == 60 and told["fps"] == 30
    assert all(item["hint"] and "sound" not in item["hint"] for item in told["licences"])
