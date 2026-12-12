"""scripts/clean_record_paths.py: take this machine's folders out of the records already on disk.

It rewrites the user's own files, so what is pinned here is mostly what it must NOT do:
nothing in a dry run, nothing but path values, nothing twice, nothing to a file it cannot
read or a folder that is not an output folder, and never without a backup first.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import clean_record_paths as tool
import pytest

from image_to_3dlab import provenance

ELSEWHERE = "/home/someone/AssetFurnace/output"


def _output(tmp_path: Path) -> Path:
    """An output folder as the studio leaves one: old records, a new one, and files that are not records."""
    root = tmp_path / "output"
    run = root / "knight__pixal3d__1"
    finish = root / "finish" / "knight__finish__1"
    (finish / "input").mkdir(parents=True)
    run.mkdir()
    (root / ".activity.jsonl").write_text(json.dumps({"log": f"wrote {root}/x.glb"}) + "\n")
    (root / ".graphs.json").write_text(json.dumps({"graphs": [{"file": str(run / "knight.glb")}]}))
    for file in (run / "knight.glb", run / "input.png", finish / "knight_finished.glb", finish / "input" / "source.glb"):
        file.write_bytes(b"x")
    old = {"schema_version": 1, "backend": "pixal3d", "made_with": {"name": "AssetFurnace"},
           "license": {"name": "MIT", "url": "https://example.test/a/b", "conditions": ["Credit the author."]},
           "input": {"path": str(run / "input.png"), "sha256": "ab" * 32},
           "output": {"path": str(run / "knight.glb"), "sha256": "cd" * 32, "classification": "commercial-clear"},
           "back_input": {"path": str(tmp_path / "Downloads" / "back.png"), "sha256": "ef" * 32},
           "parameters": {"seed": 7, "prompt": "/imagine a knight"}, "sub_runs": [str(run / "body.provenance.json")]}
    # as write_provenance lays a record out
    (run / "knight.provenance.json").write_text(provenance.record_text(old))
    # the finish worker's own record: its own key order, no last line break
    (finish / "knight_finished.retopo-repaint.json").write_text(json.dumps(
        {"resumed": False, "source": str(finish / "input" / "source.glb"), "output": str(finish / "knight_finished.glb"),
         "photo": {"views": str(finish / "input" / "source.views")}, "size_bytes": 1}, indent=2))
    # a copy kept as one line, from another machine
    (finish / "input" / "source.json").write_text(json.dumps(
        {"license": {"name": "MIT"}, "output": {"path": f"{ELSEWHERE}/knight__pixal3d__1/knight.glb", "sha256": "cd" * 32}}))
    # written after the rule: nothing to do
    (finish / "knight_finished.provenance.json").write_text(provenance.record_text(
        {"license": {"name": "MIT"}, "input": {"path": "finish/knight__finish__1/input/source.glb"},
         "output": {"path": "finish/knight__finish__1/knight_finished.glb", "sha256": "12" * 32}}))
    # not records: left alone, but counted when they hold a full path
    (finish / "input" / "settings.json").write_text(json.dumps({"faces": 5000}))
    (finish / "props.json").write_text(json.dumps({"source": str(finish / "knight_finished.glb")}))
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def test_a_dry_run_changes_nothing_and_says_what_it_would_do(tmp_path, capsys):
    root = _output(tmp_path)
    before = _snapshot(root)
    assert tool.main(["--output", str(root)]) == 0
    assert _snapshot(root) == before, "a dry run writes nothing: no record, no backup"
    said = capsys.readouterr().out
    assert "Read 4 records" in said and "3 would change" in said and "8 file names" in said
    assert "3 different folders" in said, "this output folder, a folder outside it, and another machine's"
    assert f"{ELSEWHERE}/knight__pixal3d__1/knight.glb" in said and "-> knight__pixal3d__1/knight.glb" in said   # before, after
    assert "--apply" in said and "Nothing was written" in said
    assert "props.json" in said, "a file that is not a record but holds a full path is named, and left alone"


def test_apply_changes_only_the_file_names(tmp_path, capsys):
    root = _output(tmp_path)
    before = {name: json.loads(data) for name, data in _snapshot(root).items() if name.endswith(".json")}
    untouched = {name: data for name, data in _snapshot(root).items()
                 if name in ("finish/knight__finish__1/knight_finished.provenance.json", "finish/knight__finish__1/props.json",
                             "finish/knight__finish__1/input/settings.json", ".graphs.json", ".activity.jsonl")}
    assert tool.main(["--output", str(root), "--apply"]) == 0

    after = _snapshot(root)
    for name, data in untouched.items():
        assert after[name] == data, f"{name} is not an old record: left byte for byte"
    licence = json.loads(after["knight__pixal3d__1/knight.provenance.json"])
    old = before["knight__pixal3d__1/knight.provenance.json"]
    assert licence["input"]["path"] == "knight__pixal3d__1/input.png" and licence["output"]["path"] == "knight__pixal3d__1/knight.glb"
    assert licence["back_input"]["path"] == "back.png" and licence["sub_runs"] == ["knight__pixal3d__1/body.provenance.json"]
    for key in ("schema_version", "backend", "made_with", "license", "parameters"):
        assert licence[key] == old[key], key
    assert licence["input"]["sha256"] == "ab" * 32 and licence["output"]["classification"] == "commercial-clear"
    # each file keeps the layout its writer gave it
    assert after["knight__pixal3d__1/knight.provenance.json"].decode() == provenance.record_text(licence)
    own = after["finish/knight__finish__1/knight_finished.retopo-repaint.json"].decode()
    assert own == json.dumps(json.loads(own), indent=2) and list(json.loads(own)) == ["resumed", "source", "output", "photo", "size_bytes"]
    assert json.loads(own)["photo"]["views"] == "finish/knight__finish__1/input/source.views"
    copy = after["finish/knight__finish__1/input/source.json"].decode()
    assert "\n" not in copy and json.loads(copy)["output"]["path"] == "knight__pixal3d__1/knight.glb", \
        "another machine's path keeps its place when the file is here"
    for name, data in after.items():
        if name.endswith((".provenance.json", ".retopo-repaint.json", "source.json")):
            assert str(tmp_path) not in data.decode() and ELSEWHERE not in data.decode(), name
    # and a reader finds the files again
    assert provenance.resolve_path(licence["output"]["path"], root) == root / "knight__pixal3d__1" / "knight.glb"


def test_the_originals_are_backed_up_before_the_first_write(tmp_path, capsys):
    root = _output(tmp_path)
    before = _snapshot(root)
    assert tool.main(["--output", str(root), "--apply"]) == 0
    said = capsys.readouterr().out
    backups = sorted(root.glob(".record-paths-backup-*.zip"))
    assert len(backups) == 1 and str(backups[0]) in said
    with zipfile.ZipFile(backups[0]) as archive:
        assert sorted(archive.namelist()) == [
            "finish/knight__finish__1/input/source.json", "finish/knight__finish__1/knight_finished.retopo-repaint.json",
            "knight__pixal3d__1/knight.provenance.json"]
        for name in archive.namelist():
            assert archive.read(name) == before[name]


def test_a_failed_backup_stops_before_any_record_is_touched(tmp_path, monkeypatch):
    root = _output(tmp_path)
    before = _snapshot(root)

    def no_room(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(tool.zipfile, "ZipFile", no_room)
    with pytest.raises(OSError, match="disk full"):
        tool.main(["--output", str(root), "--apply"])
    assert _snapshot(root) == before


def test_a_second_apply_changes_nothing(tmp_path, capsys):
    root = _output(tmp_path)
    assert tool.main(["--output", str(root), "--apply"]) == 0
    once = _snapshot(root)
    capsys.readouterr()
    assert tool.main(["--output", str(root), "--apply"]) == 0
    assert _snapshot(root) == once, "no change, and no second backup"
    assert "Nothing to change" in capsys.readouterr().out
    assert tool.plan(root).changes == []


def test_a_record_it_cannot_read_is_skipped_and_named(tmp_path, capsys):
    root = _output(tmp_path)
    broken = root / "knight__pixal3d__1" / "broken.provenance.json"
    broken.write_text('{"output": {"path": "/Users/someone/x.glb"')
    odd = root / "knight__pixal3d__1" / "list.provenance.json"
    odd.write_text("[1, 2]")
    assert tool.main(["--output", str(root), "--apply"]) == 0
    said = capsys.readouterr().out
    assert "knight__pixal3d__1/broken.provenance.json" in said and "could not be read" in said
    assert broken.read_text() == '{"output": {"path": "/Users/someone/x.glb"' and odd.read_text() == "[1, 2]"
    assert "back.png" in (root / "knight__pixal3d__1" / "knight.provenance.json").read_text(), "the others are still done"


def test_a_record_whose_checksum_another_record_holds_is_left_alone(tmp_path, capsys):
    root = _output(tmp_path)
    hashed = root / "knight__pixal3d__1" / "knight.provenance.json"
    digest = hashlib.sha256(hashed.read_bytes()).hexdigest()
    (root / "finish" / "knight__finish__1" / "knight_finished.provenance.json").write_text(provenance.record_text(
        {"license": {"name": "MIT"}, "source_manifest": {"path": "knight.provenance.json", "sha256": digest}}))
    before = hashed.read_bytes()
    assert tool.main(["--output", str(root), "--apply"]) == 0
    assert hashed.read_bytes() == before, "rewriting it would break the checksum the other record holds"
    said = capsys.readouterr().out
    assert "knight__pixal3d__1/knight.provenance.json" in said and "checksum" in said


def test_a_file_name_that_cannot_be_swapped_cleanly_leaves_its_record_alone(tmp_path, capsys):
    """The same text as a key: swapping it would change more than a file name."""
    root = _output(tmp_path)
    path = str(root / "knight__pixal3d__1" / "knight.glb")
    odd = root / "knight__pixal3d__1" / "odd.provenance.json"
    odd.write_text(json.dumps({"license": {"name": "MIT"}, "output": {"path": path}, "notes": {path: "kept"}}))
    before = odd.read_bytes()
    assert tool.main(["--output", str(root), "--apply"]) == 0
    assert odd.read_bytes() == before
    assert "knight__pixal3d__1/odd.provenance.json" in capsys.readouterr().out


@pytest.mark.parametrize("make", ["missing", "plain", "repo", "inside"])
def test_a_folder_that_is_not_an_output_folder_is_refused(tmp_path, capsys, make):
    root = _output(tmp_path)
    target = {"missing": tmp_path / "nowhere", "plain": tmp_path / "plain", "repo": tmp_path / "repo",
              "inside": root / "finish"}[make]
    if make == "plain":
        (target / "docs").mkdir(parents=True)
        (target / "docs" / "a.provenance.json").write_text('{"output": {"path": "/Users/someone/a.glb"}}')
    if make == "repo":
        (target / "output").mkdir(parents=True)
        (target / ".git").mkdir()
        (target / ".activity.jsonl").write_text("")
    before = _snapshot(tmp_path)
    assert tool.main(["--output", str(target), "--apply"]) == 2
    assert "not an AssetFurnace output folder" in capsys.readouterr().err
    assert _snapshot(tmp_path) == before


def test_what_counts_as_a_record(tmp_path):
    root = _output(tmp_path)
    found = {path.relative_to(root).as_posix() for path in tool.find_records(root)}
    assert found == {"knight__pixal3d__1/knight.provenance.json", "finish/knight__finish__1/knight_finished.provenance.json",
                     "finish/knight__finish__1/knight_finished.retopo-repaint.json", "finish/knight__finish__1/input/source.json"}


def test_a_record_in_a_hidden_folder_is_still_a_record(tmp_path):
    """Sound tries wait in `sounds/.tries/`: their records count. The studio's own dot-files do not."""
    root = _output(tmp_path)
    tries = root / "sounds" / ".tries" / "abc"
    tries.mkdir(parents=True)
    (tries / "sound.provenance.json").write_text(json.dumps({"license": {"name": "MIT"}, "output": {"path": str(tries / "sound.wav")}}))
    (tries / ".hidden.provenance.json").write_text(json.dumps({"output": {"path": str(tries / "sound.wav")}}))
    assert tries / "sound.provenance.json" in tool.find_records(root)
    assert tries / ".hidden.provenance.json" not in tool.find_records(root)
    assert tool.main(["--output", str(root), "--apply"]) == 0
    assert json.loads((tries / "sound.provenance.json").read_text())["output"]["path"] == "sounds/.tries/abc/sound.wav"


def test_the_default_is_the_studios_own_output_folder():
    assert tool.parser().parse_args([]).output == provenance.OUTPUT_ROOT
    assert tool.parser().parse_args([]).apply is False, "nothing is written unless asked"
