"""Tool jobs the canvas runs (viewer/tool_jobs.py): cut out, remesh, unwrap, save as, put together.
Blender itself is not run here; a stand-in command takes its place."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import tool_jobs as tj

from image_to_3dlab import provenance


def _picture(path: Path) -> Path:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), (200, 30, 30)).save(path)
    return path


def test_a_tool_reads_only_files_inside_output_of_the_right_kind(tmp_path):
    _picture(tmp_path / "images" / "a" / "a.png")
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "m.glb").write_bytes(b"glb")
    assert tj.inside(tmp_path, "images/a/a.png", tj.PICTURES).name == "a.png"
    for relative, kinds in (("m/m.glb", tj.PICTURES), ("images/a/a.png", tj.MODELS), ("../x.png", tj.PICTURES), ("", tj.MODELS)):
        with pytest.raises(ValueError, match="in output/"):
            tj.inside(tmp_path, relative, kinds)


def test_what_a_tool_makes_lands_in_a_folder_of_its_own_named_by_its_source(tmp_path):
    first = tj.made_path(tmp_path, "tools", "knight", "remesh", ".glb", "20261116-220000")
    assert first == tmp_path / "tools" / "knight__remesh__20261116-220000" / "knight__remesh__20261116-220000.glb"
    first.parent.mkdir(parents=True)
    assert tj.made_path(tmp_path, "tools", "knight", "remesh", ".glb", "20261116-220000").parent.name.endswith("-2")
    assert tj.stem_of(Path("helmet__part__2026/helmet__part__2026__sf3d__x.glb")) == "helmet"


def test_a_cut_out_writes_a_clear_backed_picture_and_keeps_the_licence_record(tmp_path):
    from PIL import Image

    source = _picture(tmp_path / "images" / "k" / "k.png")
    source.with_suffix(".provenance.json").write_text(json.dumps({"license": {"name": "Apache-2.0"}}))
    clear = lambda image: (Image.new("RGBA", image.size, (0, 0, 0, 0)), "stub")
    jobs = tj.ToolJobs()
    job = jobs.start("cutout", tj.cutout_work(tmp_path, "images/k/k.png", cut=clear), background=False)
    assert job.status == "done" and job.payload()["picture"].startswith("images/k__cutout__")
    made = tmp_path / job.result["picture"]
    with Image.open(made) as image:
        assert image.mode == "RGBA"
    record = json.loads(made.with_suffix(".provenance.json").read_text())
    assert record["operation"] == "cutout" and record["license"]["name"] == "Apache-2.0"
    assert record["input"]["path"] == "images/k/k.png" and record["output"]["path"] == job.result["picture"]
    assert str(tmp_path) not in made.with_suffix(".provenance.json").read_text()


def test_a_blender_tool_runs_its_script_on_the_model_and_records_what_it_made(tmp_path, monkeypatch):
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "m.glb").write_bytes(b"glb")
    seen = []

    def fake_run(job, command):
        seen.append(command)
        Path(command[command.index("--") + 2]).write_bytes(b"remeshed")   # OUT follows IN
    monkeypatch.setattr(tj, "run_command", fake_run)
    job = tj.ToolJobs().start("remesh", tj.remesh_work(tmp_path, "m/m.glb", 8000, 1024, Path("/bin/blender")), background=False)
    assert job.status == "done", job.error
    assert job.result["model"].startswith("tools/m__remesh__") and job.result["model"].endswith(".glb")
    command = seen[0]
    assert command[0] == "/bin/blender" and command[command.index("--python") + 1].endswith("blender_retopo_bake.py")
    assert command[-2:] == ["8000", "1024"]
    assert json.loads((tmp_path / job.result["model"]).with_suffix(".provenance.json").read_text())["operation"] == "remesh"


def test_put_together_passes_out_first_and_save_as_lands_in_exports(tmp_path, monkeypatch):
    for n in ("a", "b"):
        (tmp_path / n).mkdir()
        (tmp_path / n / f"{n}.glb").write_bytes(b"glb")
    seen = []

    def fake_run(job, command):
        seen.append(command)
        after = command[command.index("--") + 1:]
        out = after[0] if job.kind == "combine" else after[1]
        Path(out).write_bytes(b"x")
    monkeypatch.setattr(tj, "run_command", fake_run)
    jobs = tj.ToolJobs()
    together = jobs.start("combine", tj.combine_work(tmp_path, ["a/a.glb", "b/b.glb"], Path("blender")), background=False)
    saved = jobs.start("export", tj.export_work(tmp_path, "a/a.glb", "FBX", Path("blender")), background=False)
    assert together.result["model"].startswith("tools/a__combine__")
    assert seen[0][seen[0].index("--") + 2:] == [str((tmp_path / "a" / "a.glb").resolve()), str((tmp_path / "b" / "b.glb").resolve())]
    assert saved.result["file"].startswith("exports/a__export__") and saved.result["file"].endswith(".fbx")
    record = json.loads((tmp_path / together.result["model"]).with_suffix(".provenance.json").read_text())
    # files are named from the output folder, never by where that folder is on this machine
    assert record["operation"] == "combine" and record["input"]["path"] == "a/a.glb"
    assert record["output"]["path"] == together.result["model"]
    assert record["component_records"] == [{"source": "b/b.glb"}]   # no record of its own: said so
    for made in (together.result["model"], saved.result["file"]):
        text = (tmp_path / made).with_suffix(".provenance.json").read_text()
        assert str(tmp_path) not in text and str(tmp_path.resolve()) not in text and str(Path.home()) not in text
        named = json.loads(text)
        assert provenance.resolve_path(named["output"]["path"], tmp_path) == tmp_path / made   # and a reader finds them again
        assert provenance.resolve_path(named["input"]["path"], tmp_path) == tmp_path / "a" / "a.glb"


def test_fbx_for_unreal_is_still_an_fbx_named_apart_from_the_plain_one(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "a.glb").write_bytes(b"glb")
    seen = []

    def fake_run(job, command):
        seen.append(command[command.index("--") + 1:])
        Path(seen[-1][1]).write_bytes(b"x")
    monkeypatch.setattr(tj, "run_command", fake_run)
    jobs = tj.ToolJobs()
    plain = jobs.start("export", tj.export_work(tmp_path, "a/a.glb", "fbx", Path("blender")), background=False)
    unreal = jobs.start("export", tj.export_work(tmp_path, "a/a.glb", "fbx_unreal", Path("blender")), background=False)
    again = jobs.start("export", tj.export_work(tmp_path, "a/a.glb", "FBX_UNREAL", Path("blender")), background=False)
    assert plain.status == unreal.status == again.status == "done", (plain.error, unreal.error)
    assert plain.result["file"].startswith("exports/a__export__") and plain.result["file"].endswith(".fbx")
    assert unreal.result["file"].startswith("exports/a_unreal__export__") and unreal.result["file"].endswith(".fbx")
    assert len({plain.result["file"], unreal.result["file"], again.result["file"]}) == 3     # none overwrites another
    assert all((tmp_path / j.result["file"]).is_file() for j in (plain, unreal, again))
    assert len(seen[0]) == 2 and seen[1][2:] == ["--unreal"]                    # only the Unreal one asks for it
    assert json.loads((tmp_path / unreal.result["file"]).with_suffix(".provenance.json").read_text())["operation"] == "export"


MTL = "newmtl Steel\nKs 0.5 0.5 0.5\nmap_Kd Coat.png\nmap_Pr Shine_roughness.png\nmap_Bump -bm 1.000000 Dents.jpg\n"


def _fake_obj(job, command):
    """What the script leaves for an OBJ: the .obj, its .mtl and the pictures the .mtl names."""
    out = Path(command[command.index("--") + 2])
    out.write_text("mtllib " + out.with_suffix(".mtl").name + "\nv 0 0 0\n" * 400)
    out.with_suffix(".mtl").write_text(MTL)
    for name in ("Coat.png", "Shine_roughness.png", "Dents.jpg"):
        (out.parent / name).write_bytes(name.encode() * 50)


def test_an_obj_comes_as_one_zip_of_everything_it_needs(tmp_path, monkeypatch):
    import zipfile

    import blender_convert as convert

    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "a.glb").write_bytes(b"glb")
    (tmp_path / "a" / "a.provenance.json").write_text(json.dumps({"license": {"name": "Apache-2.0"}}))
    monkeypatch.setattr(tj, "run_command", _fake_obj)
    job = tj.ToolJobs().start("export", tj.export_work(tmp_path, "a/a.glb", "obj", Path("blender")), background=False)
    assert job.status == "done", job.error
    assert set(job.result) == {"file"}                       # one file to hand over, as for every other type
    made = tmp_path / job.result["file"]
    stem = made.parent.name
    assert made.parent.parent.name == "exports" and stem.startswith("a__export__") and made.name == f"{stem}_obj.zip"
    loose = {f"{stem}.obj", f"{stem}.mtl", "Coat.png", "Shine_roughness.png", "Dents.jpg", f"{stem}.provenance.json"}
    with zipfile.ZipFile(made) as packed:
        assert packed.testzip() is None and set(packed.namelist()) == loose and len(packed.namelist()) == len(loose)
        named = convert.mtl_pictures(packed.read(f"{stem}.mtl").decode())
        assert named == ["Coat.png", "Shine_roughness.png", "Dents.jpg"] and set(named) < set(packed.namelist())   # found wherever it is unzipped
        assert all("/" not in name and "\\" not in name for name in packed.namelist())      # flat: no folders, no paths
        for name in loose - {f"{stem}.provenance.json"}:     # each as it lies in the folder
            assert packed.read(name) == (made.parent / name).read_bytes()
        inside = json.loads(packed.read(f"{stem}.provenance.json"))
        assert str(tmp_path) not in packed.read(f"{stem}.provenance.json").decode()     # where it sat on this machine stays here
        packed_obj = packed.getinfo(f"{stem}.obj")
        assert packed_obj.compress_size < packed_obj.file_size                  # the shape is text: it packs well
        assert packed.getinfo("Coat.png").compress_size == packed.getinfo("Coat.png").file_size   # a picture is packed already
    # the loose files stay, and the zip has a licence record of its own beside it
    assert {p.name for p in made.parent.iterdir()} == loose | {made.name, f"{stem}_obj.provenance.json"}
    beside = json.loads(made.with_suffix(".provenance.json").read_text())
    on_disk = json.loads(made.with_name(f"{stem}.provenance.json").read_text())
    for record, file in ((on_disk, made.with_name(f"{stem}.obj")), (beside, made)):
        assert record["operation"] == "export" and record["license"]["name"] == "Apache-2.0"
        assert record["output"]["path"] == f"exports/{stem}/{file.name}" and record["input"]["path"] == "a/a.glb"
    for loose_record in (made.with_suffix(".provenance.json"), made.with_name(f"{stem}.provenance.json")):
        assert str(tmp_path) not in loose_record.read_text() and str(tmp_path.resolve()) not in loose_record.read_text()
    # the copy that travels in the zip names its files without their folders, and is the same record otherwise
    assert inside["output"]["path"] == f"{stem}.obj" and inside["input"]["path"] == "a.glb"
    assert inside == tj.for_handing_over(on_disk) and inside["license"] == on_disk["license"]
    assert inside["output"]["sha256"] == on_disk["output"]["sha256"] and inside["input"]["sha256"] == on_disk["input"]["sha256"]
    import hashlib

    assert beside["output"]["sha256"] == hashlib.sha256(made.read_bytes()).hexdigest()


def test_only_an_obj_is_zipped(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "a.glb").write_bytes(b"glb")
    monkeypatch.setattr(tj, "run_command", lambda job, command: Path(command[command.index("--") + 2]).write_bytes(b"x"))
    jobs = tj.ToolJobs()
    for choice, ending in (("fbx", ".fbx"), ("fbx_unreal", ".fbx"), ("usdz", ".usdz")):
        job = jobs.start("export", tj.export_work(tmp_path, "a/a.glb", choice, Path("blender")), background=False)
        made = tmp_path / job.result["file"]
        assert made.suffix == ending and {p.name for p in made.parent.iterdir()} == {made.name, made.with_suffix(".provenance.json").name}
    assert tj.ZIPPED == {".obj": "_obj"} and tj.zip_name(Path("x/knight.obj")) == Path("x/knight_obj.zip")


def test_a_job_that_fails_leaves_no_folder_behind(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "a.glb").write_bytes(b"glb")
    jobs = tj.ToolJobs()

    def half(job, command):                                  # Blender fell over with the pictures half written
        _fake_obj(job, command)
        raise RuntimeError("Save as stopped (exit code 1). The log has the details.")
    monkeypatch.setattr(tj, "run_command", half)
    failed = jobs.start("export", tj.export_work(tmp_path, "a/a.glb", "obj", Path("blender")), background=False)
    assert failed.status == "error" and "stopped" in failed.error and not list((tmp_path / "exports").iterdir())

    monkeypatch.setattr(tj, "run_command", lambda job, command: None)          # it ran, and wrote nothing
    empty = jobs.start("export", tj.export_work(tmp_path, "a/a.glb", "obj", Path("blender")), background=False)
    assert empty.status == "error" and "did not write" in empty.error and not list((tmp_path / "exports").iterdir())

    monkeypatch.setattr(tj, "run_command", _fake_obj)                          # the OBJ is there, and the zip cannot be made
    monkeypatch.setattr(tj, "zip_beside", lambda made: (_ for _ in ()).throw(OSError("No space left on device")))
    full = jobs.start("export", tj.export_work(tmp_path, "a/a.glb", "obj", Path("blender")), background=False)
    assert full.status == "error" and "No space left" in full.error and not list((tmp_path / "exports").iterdir())


def test_save_as_choices_are_the_ones_the_script_takes():
    import blender_convert as convert

    assert list(tj.FORMATS) == ["fbx", "fbx_unreal", "obj", "usdz"]
    for name, (suffix, extra, tag) in tj.FORMATS.items():
        _source, _out, unreal = convert.parse_args(["--", "in.glb", f"out{suffix}", *extra])
        assert unreal is (name == "fbx_unreal") and bool(tag) is unreal
        assert tj.FORMAT_NAMES[name] == convert.kind_name(suffix, unreal=unreal)   # one name everywhere


def test_tools_refuse_what_they_cannot_do_before_starting(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "a.glb").write_bytes(b"glb")
    with pytest.raises(ValueError, match="needs Blender"):
        tj.remesh_work(tmp_path, "a/a.glb", 8000, 1024, None)
    with pytest.raises(ValueError, match="faces is 500"):
        tj.remesh_work(tmp_path, "a/a.glb", 5, 1024, Path("blender"))
    with pytest.raises(ValueError, match="save as one of FBX, FBX for Unreal, OBJ, USDZ"):
        tj.export_work(tmp_path, "a/a.glb", "stl", Path("blender"))
    with pytest.raises(ValueError, match="put together 2"):
        tj.combine_work(tmp_path, ["a/a.glb"], Path("blender"))


def test_one_tool_job_at_a_time_a_failure_ends_it_and_cancel_stops_it(tmp_path):
    import threading

    jobs = tj.ToolJobs()
    gate = threading.Event()
    slow = jobs.start("remesh", lambda job: (gate.wait(5), {"model": "x"})[1])
    with pytest.raises(RuntimeError, match="another tool job"):
        jobs.start("unwrap", lambda job: {})
    mirrored = jobs.start("mirror", lambda job: {"picture": "x"}, background=False)   # a flip never waits
    assert mirrored.status == "done"
    assert jobs.cancel(slow.id) is True
    gate.set()
    for _ in range(100):
        if slow.status != "running":
            break
        threading.Event().wait(0.01)
    assert slow.status == "cancelled"
    broken = jobs.start("unwrap", lambda job: (_ for _ in ()).throw(RuntimeError("Blender fell over")), background=False)
    assert broken.status == "error" and broken.payload()["error"] == "Blender fell over"
    assert jobs.cancel(broken.id) is False


def test_a_command_writes_its_output_to_the_log_and_a_failure_raises(tmp_path):
    job = tj.ToolJob("unwrap")
    tj.run_command(job, [sys.executable, "-c", "print('BAKE:: 50%')"])
    assert list(job.log) == ["BAKE:: 50%"]
    with pytest.raises(RuntimeError, match="exit code 3"):
        tj.run_command(job, [sys.executable, "-c", "raise SystemExit(3)"])


def test_a_right_view_is_the_left_one_mirrored_beside_it(tmp_path):
    from PIL import Image

    left = tmp_path / "images" / "k" / "k__left.png"
    left.parent.mkdir(parents=True)
    picture = Image.new("RGB", (4, 2), (0, 0, 0))
    picture.putpixel((0, 0), (255, 0, 0))
    picture.save(left)
    job = tj.ToolJobs().start("mirror", tj.mirror_work(tmp_path, "images/k/k__left.png"), background=False)
    assert job.status == "done" and job.result["picture"] == "images/k/k__right.png"
    with Image.open(tmp_path / job.result["picture"]) as right:
        assert right.getpixel((3, 0)) == (255, 0, 0)          # what was on the left is on the right
    text = (tmp_path / "images" / "k" / "k__right.provenance.json").read_text()
    assert str(tmp_path) not in text and json.loads(text)["input"]["path"] == "images/k/k__left.png"
    assert tj.mirrored_name(Path("a/b.png")).name == "b__mirrored.png"


def test_a_record_handed_over_names_files_without_their_folders():
    record = {"input": {"path": "/Users/someone/output/a/a.glb", "sha256": "ab"}, "license": {"name": "MIT", "url": "https://x.test/a/b"},
              "component_records": [{"output": {"path": "C:\\Users\\someone\\b.glb"}}, "plain"], "path": 3}
    assert tj.for_handing_over(record) == {
        "input": {"path": "a.glb", "sha256": "ab"}, "license": {"name": "MIT", "url": "https://x.test/a/b"},
        "component_records": [{"output": {"path": "b.glb"}}, "plain"], "path": 3}
    assert record["input"]["path"] == "/Users/someone/output/a/a.glb"            # the record it was given is not changed
