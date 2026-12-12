"""A licence record travels with the file, so it names files without this machine's folders.

`portable_path` is the one rule for writing a file's name into a record, `resolve_path` its
reverse for readers, and `portable_record` applies the rule to a whole record. Every record
goes through `write_provenance`, which applies it, so a writer cannot forget.
"""

import json
import os
from pathlib import Path

import pytest

from image_to_3dlab import provenance as p

HOME = str(Path.home())


def _out(tmp_path: Path) -> Path:
    root = tmp_path / "output"
    (root / "exports" / "knight__export__1").mkdir(parents=True)
    (root / "exports" / "knight__export__1" / "knight.fbx").write_bytes(b"fbx")
    return root


# ------------------------------------------------------------------ portable_path
def test_a_file_in_the_output_folder_is_named_from_that_folder(tmp_path):
    root = _out(tmp_path)
    made = root / "exports" / "knight__export__1" / "knight.fbx"
    assert p.portable_path(made, root) == "exports/knight__export__1/knight.fbx"
    assert p.portable_path(str(made), str(root)) == "exports/knight__export__1/knight.fbx"


def test_a_file_outside_the_output_folder_is_named_by_its_name_alone(tmp_path):
    root = _out(tmp_path)
    assert p.portable_path(tmp_path / "Downloads" / "cat.png", root) == "cat.png"
    assert p.portable_path(Path.home() / ".cache" / "huggingface" / "model.safetensors", root) == "model.safetensors"
    # A folder beside output/ that only starts with the same letters is outside it.
    assert p.portable_path(tmp_path / "output-old" / "a" / "a.glb", root) == "a.glb"


def test_a_name_that_is_already_portable_stays_as_it_is(tmp_path):
    root = _out(tmp_path)
    assert p.portable_path("exports/knight__export__1/knight.fbx", root) == "exports/knight__export__1/knight.fbx"
    assert p.portable_path("knight.fbx", root) == "knight.fbx"
    once = p.portable_path(root / "exports" / "knight__export__1" / "knight.fbx", root)
    assert p.portable_path(once, root) == once, "running the rule twice changes nothing"


@pytest.mark.parametrize("value, name", [
    ("C:\\Users\\bob\\AssetFurnace\\output\\exports\\knight\\knight.fbx", "knight.fbx"),
    ("D:/work/output/knight.glb", "knight.glb"),
    ("\\\\server\\share\\output\\knight.glb", "knight.glb"),
])
def test_another_systems_path_is_cut_to_its_name(tmp_path, value, name):
    if os.name == "nt":
        pytest.skip("on Windows a drive path is this system's own")
    assert p.portable_path(value, _out(tmp_path)) == name


def test_a_path_under_another_machines_home_is_cut_to_its_name(tmp_path):
    root = _out(tmp_path)
    assert p.portable_path("/home/someone/AssetFurnace/output/finish/k/k.glb", root) == "k.glb"
    assert p.portable_path("/Users/someone-else/Repos/x/output/a/a.glb", root) == "a.glb"


@pytest.mark.symlinks
def test_a_linked_output_folder_is_still_the_output_folder(tmp_path):
    real = _out(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    made = "exports/knight__export__1/knight.fbx"
    assert p.portable_path(link / made, real) == made      # the file named through the link
    assert p.portable_path(real / made, link) == made      # the folder named through the link
    assert p.portable_path(link / made, link) == made


def test_trailing_slashes_do_not_change_the_answer(tmp_path):
    root = _out(tmp_path)
    assert p.portable_path(f"{root}/exports/knight__export__1/", f"{root}/") == "exports/knight__export__1"
    assert p.portable_path(f"{tmp_path}/Downloads/pictures/", root) == "pictures"
    assert p.portable_path(root / "a" / ".." / "exports" / "x.glb", root) == "exports/x.glb"


def test_the_studio_folder_is_the_default(tmp_path):
    assert p.OUTPUT_ROOT == Path(p.__file__).resolve().parents[1] / "output"
    assert p.portable_path(p.OUTPUT_ROOT / "images" / "a.png") == "images/a.png"


# ------------------------------------------------------------------ resolve_path
def test_a_new_record_is_resolved_against_the_output_folder(tmp_path):
    root = _out(tmp_path)
    made = root / "exports" / "knight__export__1" / "knight.fbx"
    assert p.resolve_path("exports/knight__export__1/knight.fbx", root) == made
    assert p.resolve_path(p.portable_path(made, root), root) == made
    # Not there yet: still the place it would be, so a reader's own `is_file()` answers.
    assert p.resolve_path("exports/later/later.glb", root) == root / "exports" / "later" / "later.glb"


def test_an_old_record_with_a_full_path_still_resolves(tmp_path):
    root = _out(tmp_path)
    made = root / "exports" / "knight__export__1" / "knight.fbx"
    assert p.resolve_path(str(made), root) == made
    outside = tmp_path / "Downloads" / "cat.png"
    outside.parent.mkdir()
    outside.write_bytes(b"png")
    assert p.resolve_path(str(outside), root) == outside, "an old record may name a file outside output/"


@pytest.mark.parametrize("old", [
    "/home/someone/AssetFurnace/output/exports/knight__export__1/knight.fbx",        # another machine
    "/Users/me/Repos/OldName/output/exports/knight__export__1/knight.fbx",           # the repo was moved
    "C:\\Users\\bob\\AssetFurnace\\output\\exports\\knight__export__1\\knight.fbx",  # written on Windows
    "output/exports/knight__export__1/knight.fbx",                                   # named from the repo
])
def test_a_path_from_another_machine_or_layout_is_found_by_its_tail(tmp_path, old):
    root = _out(tmp_path)
    assert p.resolve_path(old, root) == root / "exports" / "knight__export__1" / "knight.fbx"


def test_a_file_that_is_nowhere_comes_back_as_it_was_named(tmp_path):
    root = _out(tmp_path)
    assert p.resolve_path("/home/someone/gone/gone.glb", root) == Path("/home/someone/gone/gone.glb")
    assert p.resolve_path("cat.png", root) == root / "cat.png"


def test_a_bare_name_can_be_looked_for_beside_the_record(tmp_path):
    root = _out(tmp_path)
    folder = root / "exports" / "knight__export__1"
    assert p.resolve_path("knight.fbx", root, beside=folder) == folder / "knight.fbx"
    assert p.resolve_path("exports/knight__export__1/knight.fbx", root, beside=tmp_path) == folder / "knight.fbx"


def test_an_old_full_path_whose_file_moved_is_looked_for_beside_the_record(tmp_path):
    """SF3D's record names the place its model was first written; the studio then moves both."""
    root = _out(tmp_path)
    folder = root / "exports" / "knight__export__1"
    stale = root / "exports" / "knight__export__1" / "conditional" / "knight.fbx"
    assert p.resolve_path(str(stale), root, beside=folder) == folder / "knight.fbx"
    assert p.resolve_path("exports/knight__export__1/conditional/knight.fbx", root, beside=folder) == folder / "knight.fbx"
    assert p.resolve_path(str(stale), root) == stale, "nothing to go on: the place it was named"


def test_a_record_cannot_point_out_of_the_output_folder_with_dots(tmp_path):
    root = _out(tmp_path)
    (tmp_path / "secret.txt").write_text("x")
    assert p.resolve_path("../secret.txt", root) == root / "secret.txt"


@pytest.mark.symlinks
def test_resolving_works_through_a_linked_output_folder(tmp_path):
    real = _out(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    named = "exports/knight__export__1/knight.fbx"
    assert p.resolve_path(named, link) == link / named
    assert p.resolve_path(str(real / named), link) == real / named
    assert p.resolve_path(f"{link}/{named}/", f"{link}/").samefile(real / named)


# ------------------------------------------------------------------ portable_record
def test_a_whole_record_loses_its_folders_and_nothing_else(tmp_path):
    root = _out(tmp_path)
    made = root / "exports" / "knight__export__1" / "knight.fbx"
    record = {
        "schema_version": 1, "operation": "export",
        "input": {"path": str(root / "a" / "a.glb"), "sha256": "ab" * 32, "picture": str(tmp_path / "Downloads" / "cat.png")},
        "output": {"path": str(made), "sha256": "cd" * 32, "classification": "commercial-clear"},
        "license": {"name": "MIT", "url": "https://example.test/licence", "conditions": ["Credit the author."]},
        "model": {"id": "microsoft/TRELLIS.2-4B", "revision": "abc123", "parameters": {"source_model": str(root / "a" / "a.glb"), "seed": 7}},
        "components": [{"component": "paint", "weights": str(Path.home() / ".cache" / "hf" / "paint.safetensors")},
                       {"component": "shape", "weights": "dgrauet/hunyuan3d-2.1-mlx"}],
        "sub_runs": [str(root / "hero" / "body_raw.provenance.json")],
        "source_record": {"input": {"path": "/home/someone/output/x/in.png"}, "output": "images/pic.png",
                          "component_records": [{"source": str(root / "b" / "b.glb")}]},
        "prompt": "/imagine a knight w/ a sword", "settings": {"negative_prompt": "/blurry/low quality", "steps": 20},
    }
    before = json.dumps(record, sort_keys=True)
    clean = p.portable_record(record, root)

    assert json.dumps(record, sort_keys=True) == before, "the record it was given is not changed"
    text = json.dumps(clean)
    assert str(tmp_path) not in text and HOME not in text and "/home/someone" not in text
    assert clean["input"] == {"path": "a/a.glb", "sha256": "ab" * 32, "picture": "cat.png"}
    assert clean["output"]["path"] == "exports/knight__export__1/knight.fbx"
    assert clean["model"]["parameters"] == {"source_model": "a/a.glb", "seed": 7}
    assert [c["weights"] for c in clean["components"]] == ["paint.safetensors", "dgrauet/hunyuan3d-2.1-mlx"]
    assert clean["sub_runs"] == ["hero/body_raw.provenance.json"]
    assert clean["source_record"] == {"input": {"path": "in.png"}, "output": "images/pic.png",
                                      "component_records": [{"source": "b/b.glb"}]}
    # What a person typed and what the licence says are never read as file names.
    for key in ("schema_version", "operation", "license", "prompt", "settings"):
        assert clean[key] == record[key]
    assert clean["output"]["sha256"] == "cd" * 32 and clean["model"]["revision"] == "abc123"
    assert p.portable_record(clean, root) == clean, "a second pass changes nothing"


def test_text_with_line_breaks_and_web_addresses_are_not_file_names(tmp_path):
    record = {"log": "/Users/x/a.glb\nsecond line", "url": "//cdn.example.test/a.png",
              "link": "https://example.test/a/b", "license_url": "hunyuan_mlx/LICENSE"}
    assert p.portable_record(record, tmp_path) == record


def test_an_old_record_from_elsewhere_keeps_its_place_when_the_file_is_here(tmp_path):
    """Only when asked (the clean-up tool asks): a writer's paths are this machine's own."""
    root = _out(tmp_path)
    old = {"output": {"path": "/home/someone/AssetFurnace/output/exports/knight__export__1/knight.fbx"},
           "input": {"path": "/home/someone/Downloads/cat.png"}}
    assert p.portable_record(old, root)["output"]["path"] == "knight.fbx"
    found = p.portable_record(old, root, find_moved=True)
    assert found == {"output": {"path": "exports/knight__export__1/knight.fbx"}, "input": {"path": "cat.png"}}


# ------------------------------------------------------------------ write_provenance
def test_every_record_written_is_portable(tmp_path):
    root = _out(tmp_path)
    made = root / "exports" / "knight__export__1" / "knight.fbx"
    record = {"schema_version": 1, "license": {"name": "MIT"},
              "input": {"path": str(tmp_path / "Downloads" / "cat.png")},
              "output": {"path": str(made), "sha256": "ab" * 32},
              "anything_a_new_writer_adds": {"cache": str(Path.home() / ".cache" / "weights.bin")}}
    for atomic in (False, True):
        path = p.write_provenance(made.with_suffix(".provenance.json"), record, atomic=atomic, output_root=root)
        text = path.read_text(encoding="utf-8")
        assert str(tmp_path) not in text and HOME not in text
        saved = json.loads(text)
        assert saved["output"]["path"] == "exports/knight__export__1/knight.fbx"
        assert saved["input"]["path"] == "cat.png"
        assert saved["anything_a_new_writer_adds"] == {"cache": "weights.bin"}
        assert saved["made_with"]["name"] == "AssetFurnace" and saved["license"] == {"name": "MIT"}
        assert p.resolve_path(saved["output"]["path"], root) == made


def test_without_a_folder_given_the_studio_folder_is_assumed(tmp_path):
    record = {"output": {"path": str(p.OUTPUT_ROOT / "images" / "a.png")}, "input": {"path": str(tmp_path / "in.png")}}
    saved = json.loads(p.write_provenance(tmp_path / "a.provenance.json", record).read_text())
    assert saved["output"]["path"] == "images/a.png" and saved["input"]["path"] == "in.png"


def test_a_copied_record_is_made_portable_on_the_way(tmp_path):
    root = _out(tmp_path)
    old = {"license": {"name": "MIT"}, "output": {"path": str(root / "a" / "a.glb"), "sha256": "ab" * 32}}
    source = tmp_path / "old.json"
    source.write_text(json.dumps(old))
    target = p.copy_record(source, root / "exports" / "source.json", output_root=root)
    saved = json.loads(target.read_text())
    assert saved == {"license": {"name": "MIT"}, "output": {"path": "a/a.glb", "sha256": "ab" * 32}}, \
        "a copy is the same record: nothing is added to it"
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert p.copy_record(broken, tmp_path / "copy.json", output_root=root).read_text() == "{not json"


def test_a_runs_own_record_beside_its_model_is_portable_too(tmp_path):
    """`<run>.json`: not the licence record, but it sits beside the model and travels with it."""
    root = _out(tmp_path)
    manifest = {"schema_version": 1, "input": str(tmp_path / "Downloads" / "cat.png"), "output": str(root / "run" / "run.glb"),
                "artifacts": {"glb": {"path": str(root / "run" / "run.glb"), "sha256": "ab" * 32, "bytes": 3}},
                "resumed_from_latents": str(root / "run" / "run_latents.pt"), "params": {"seed": 7}, "seed": 7}
    path = p.write_run_record(root / "run.json", manifest, output_root=root)
    text = path.read_text(encoding="utf-8")
    assert str(tmp_path) not in text and text == p.record_text(json.loads(text))
    assert json.loads(text) == {
        "schema_version": 1, "input": "cat.png", "output": "run/run.glb",
        "artifacts": {"glb": {"path": "run/run.glb", "sha256": "ab" * 32, "bytes": 3}},
        "resumed_from_latents": "run/run_latents.pt", "params": {"seed": 7}, "seed": 7}, "nothing is added: no made_with stamp"


def _raw_run_record_writes() -> list[str]:
    """Each place a generator writes its `<run>.json` by hand instead of through write_run_record."""
    import ast

    repo = Path(p.__file__).resolve().parents[1]
    found = []
    for folder in ("image_to_3dlab", "viewer", "scripts", "hunyuan_mlx"):
        for path in (repo / folder).rglob("*.py"):
            if {"vendor", "weights", ".venv", "site-packages"} & set(path.parts):     # other people's code, installed here
                continue
            source = path.read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "write_text":
                    segment = ast.get_source_segment(source, node) or ""
                    receiver = ast.get_source_segment(source, node.func.value) or ""
                    if "json.dumps(manifest" in segment or "manifest_path" in receiver:
                        found.append(f"{path.relative_to(repo).as_posix()}:{node.lineno}")
    return found


def test_no_generator_writes_its_run_record_by_hand():
    """A new generator copied from an old one keeps the rule, or fails here."""
    assert _raw_run_record_writes() == []


# ------------------------------------------------------------------ the writers in provenance.py
def _no_folders(path: Path, tmp_path: Path) -> dict:
    """A written record, checked: this test's folder and the home folder are nowhere in it."""
    text = Path(path).read_text(encoding="utf-8")
    assert str(tmp_path) not in text and os.path.realpath(tmp_path) not in text and HOME not in text, text
    return json.loads(text)


def test_a_run_record_names_its_files_from_the_output_folder(tmp_path):
    from glb_fixtures import valid_glb

    root = tmp_path / "output"
    (root / "job").mkdir(parents=True)
    image, generated, manifest = root / "job" / "input.png", tmp_path / "scratch.glb", tmp_path / "run.json"
    image.write_bytes(b"image")
    generated.write_bytes(valid_glb())
    manifest.write_text("{}")
    destination, sidecar = p.finalize_output(
        generated=generated, image=image, output_root=root, backend="sf3d", profile=p.LICENSES["sf3d"],
        intent={"use_case": "showcase", "distribution": "private", "commercial_intent": False},
        parameters={}, source_manifest=manifest, model_identity="stabilityai/stable-fast-3d")
    record = _no_folders(sidecar, tmp_path)
    assert record["input"]["path"] == "job/input.png"
    assert record["output"]["path"] == f"conditional/{destination.name}"
    assert record["source_manifest"] == {"path": "run.json", "sha256": p.sha256_file(manifest)}
    assert record["output"]["sha256"] == p.sha256_file(destination)
    assert record["license"]["name"] == p.LICENSES["sf3d"].license_name
    assert p.resolve_path(record["output"]["path"], root) == destination
    assert p.resolve_path(record["input"]["path"], root) == image


def test_a_hunyuan_record_names_its_files_from_the_output_folder(tmp_path):
    root = tmp_path / "output"
    (root / "run").mkdir(parents=True)
    image, output = tmp_path / "Downloads" / "in.png", root / "run" / "painted.glb"
    image.parent.mkdir()
    image.write_bytes(b"png")
    output.write_bytes(b"glb")
    weights = tmp_path / "cache" / "hunyuan3d-paint-v2-0"
    sidecar = p.write_hunyuan_sidecar(output, image, backend="hunyuan-mlx-paint", paint=True, shape=True,
                                      paint_weights=str(weights), shape_weights="dgrauet/hunyuan3d-2.1-mlx",
                                      parameters={"weights": str(weights)}, output_root=root)
    record = _no_folders(sidecar, tmp_path)
    assert record["input"]["path"] == "in.png" and record["output"]["path"] == "run/painted.glb"
    assert [c["weights"] for c in record["components"]] == ["dgrauet/hunyuan3d-2.1-mlx", "hunyuan3d-paint-v2-0"]
    assert record["model"]["parameters"] == {"weights": "hunyuan3d-paint-v2-0"}
    assert record["license"]["name"] == p.LICENSES["hunyuan-comfyui"].license_name
    assert p.resolve_path(record["output"]["path"], root) == output


def test_a_derived_record_names_its_files_and_cleans_the_records_it_keeps(tmp_path):
    root = tmp_path / "output"
    (root / "a").mkdir(parents=True)
    (root / "tools" / "a__remesh__1").mkdir(parents=True)
    source, made = root / "a" / "a.glb", root / "tools" / "a__remesh__1" / "a__remesh__1.glb"
    source.write_bytes(b"source")
    made.write_bytes(b"made")
    old = {"license": {"name": "Shape", "conditions": ["credit"]}, "output": {"path": str(source), "classification": "commercial-clear"},
           "input": {"path": str(tmp_path / "Downloads" / "cat.png"), "sha256": "ab" * 32}}
    source.with_suffix(".provenance.json").write_text(json.dumps(old))          # a record from before the rule
    part = {"license": {"name": "Part"}, "output": {"path": "/home/someone/output/b/b.glb", "classification": "commercial-clear"}}
    record = _no_folders(p.write_derived_sidecar(source, made, operation="remesh", component_records=[part],
                                                 output_root=root), tmp_path)
    assert record["input"] == {"path": "a/a.glb", "sha256": p.sha256_file(source)}
    assert record["output"]["path"] == "tools/a__remesh__1/a__remesh__1.glb"
    assert record["source_record"]["output"]["path"] == "a/a.glb" and record["source_record"]["input"]["path"] == "cat.png"
    assert record["source_record"]["license"] == old["license"] and record["source_record"]["input"]["sha256"] == "ab" * 32
    assert record["component_records"][0]["output"]["path"] == "b.glb"
    assert record["license"]["name"] == "Shape + Part" and record["output"]["classification"] == "commercial-clear"
    assert p.resolve_path(record["input"]["path"], root) == source
    assert json.loads(source.with_suffix(".provenance.json").read_text()) == old, "the old record itself is left for the clean-up tool"


def test_a_file_named_from_where_the_command_ran_is_still_named_from_the_output_folder(tmp_path, monkeypatch):
    root = tmp_path / "output"
    (root / "a").mkdir(parents=True)
    (root / "a" / "a.glb").write_bytes(b"source")
    (root / "a" / "b.glb").write_bytes(b"made")
    monkeypatch.chdir(tmp_path)
    sidecar = p.write_derived_sidecar(Path("output/a/a.glb"), Path("output/a/b.glb"), operation="keep", output_root=Path("output"))
    record = _no_folders(sidecar, tmp_path)
    assert record["input"]["path"] == "a/a.glb" and record["output"]["path"] == "a/b.glb"
