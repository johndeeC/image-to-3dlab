"""scripts/import_move.py: a clip brought in from the command line lands in the library the
studio reads, with the licence that was stated, and a bad clip leaves nothing behind."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "scripts")]

import import_move as script
import kimodo_retarget as kr

from image_to_3dlab import moves


@pytest.fixture
def clip(tmp_path) -> Path:
    """A clip as Kimodo writes it, on disk."""
    rng = np.random.default_rng(4)
    path = tmp_path / "Shield Bash.npz"
    np.savez(path, global_rot_mats=kr.quaternions_to_matrices(rng.normal(size=(24, 77, 4))).astype(np.float32),
             posed_joints=rng.normal(size=(24, 77, 3)).astype(np.float32))
    return path


def test_a_clip_lands_in_the_library_with_the_licence_that_was_stated(tmp_path, clip, capsys):
    library = tmp_path / "moves"
    code = script.main([str(clip), "--library", str(library), "--licence", "cc-by",
                        "--from", "https://example.org/clips/7", "--repeats", "--in-place",
                        "--description", "a bash with the shield"])
    assert code == 0
    move, = moves.list_moves(library)                                   # what the studio's picker reads
    assert move["label"] == "Shield Bash" and move["id"].startswith("shield-bash__")
    assert (move["licence"], move["checked"], move["loop"], move["in_place"]) == ("CC-BY", True, True, True)
    record = json.loads((library / move["id"] / moves.SIDECAR_FILE).read_text())
    assert record["tool"] == "scripts/import_move.py" and record["source"] == "imported"
    assert record["imported_from"]["link"] == "https://example.org/clips/7"
    assert record["description"] == "a bash with the shield" and record["seconds"] == 0.8
    said = capsys.readouterr().out
    assert str(library / move["id"]) in said and "CC-BY" in said and "not checked" not in said
    turns, _, _ = kr.load_motion(library / move["id"] / moves.MOVE_FILE)   # the retarget can read it
    assert turns.shape == (24, 77, 3, 3)


def test_no_licence_stated_is_recorded_as_not_checked_and_said_out_loud(tmp_path, clip, capsys):
    library = tmp_path / "moves"
    assert script.main([str(clip), "--library", str(library), "--name", "Bash"]) == 0
    move, = moves.list_moves(library)
    assert move["label"] == "Bash" and move["licence"] == "Not checked" and move["checked"] is False
    assert "The licence is not checked" in capsys.readouterr().out
    assert script.main([str(clip), "--library", str(library), "--name", "Bash two", "--licence", "cc0"]) == 0
    assert "The licence is not checked" in capsys.readouterr().out     # CC0 with no --from: nobody can check it


def test_a_clip_that_is_not_a_move_is_refused_and_nothing_is_written(tmp_path, capsys):
    library = tmp_path / "moves"
    bad = tmp_path / "bad.npz"
    np.savez(bad, global_rot_mats=np.zeros((10, 22, 3, 3), np.float32), posed_joints=np.zeros((10, 22, 3), np.float32))
    assert script.main([str(bad), "--library", str(library)]) == 1
    assert "not imported" in capsys.readouterr().err
    assert script.main([str(tmp_path / "nowhere.npz"), "--library", str(library)]) == 1
    assert "could not read" in capsys.readouterr().err
    assert moves.list_moves(library) == []
    with pytest.raises(SystemExit):
        script.main(["--library", str(library)])                       # no clip and no --list
    with pytest.raises(SystemExit):
        script.main([str(bad), "--library", str(library), "--licence", "probably fine"])


def test_list_shows_your_moves_and_says_which_are_not_checked(tmp_path, clip, capsys):
    library = tmp_path / "moves"
    script.main([str(clip), "--library", str(library), "--name", "Mine", "--licence", "mine"])
    script.main([str(clip), "--library", str(library), "--name", "Found"])
    capsys.readouterr()
    assert script.main(["--list", "--library", str(library)]) == 0
    lines = sorted(capsys.readouterr().out.splitlines())
    assert len(lines) == 2
    assert lines[0].startswith("found__") and "Found  0.8 s  Not checked  (licence not checked)" in lines[0]
    assert lines[1].startswith("mine__") and lines[1].endswith("Mine  0.8 s  Your own work")


def test_the_default_library_is_the_one_the_studio_reads():
    sys.path.insert(0, str(REPO / "viewer"))
    import autorig_api
    assert script.LIBRARY == autorig_api.MOVES_ROOT == REPO / "output" / "moves"
