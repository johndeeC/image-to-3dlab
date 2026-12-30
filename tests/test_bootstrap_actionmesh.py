"""Tests for scripts/bootstrap_actionmesh.py: what it says before a byte moves, consent, and
what it leaves alone because it is already here.

The installs (the environment, the clone, the weights) are always replaced here, so no test can
reach uv, git, the network or the real vendor/ folder.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "viewer")]

import actionmesh_api
import backend_catalog
import bootstrap_actionmesh as boot
import moves_api

from image_to_3dlab import provenance

REAL_FETCH = boot.fetch_weights
REAL_ENVIRONMENT = boot.install_environment
REAL_CODE = boot.install_code


@pytest.fixture(autouse=True)
def nothing_real(monkeypatch, tmp_path):
    monkeypatch.setattr(boot, "install_environment", lambda: pytest.fail("reached the real package install"))
    monkeypatch.setattr(boot, "install_code", lambda: pytest.fail("reached the real clone"))
    monkeypatch.setattr(boot, "install_weights", lambda: pytest.fail("reached the real download"))
    monkeypatch.setattr(boot.host, "host_platform", lambda: boot.host.APPLE)
    # an empty machine: no environment, no clone, an empty Hugging Face cache
    monkeypatch.setattr(boot, "ENGINE", dataclasses.replace(actionmesh_api.ACTIONMESH, environment=tmp_path / "actionmesh"))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))


def write_package(site: Path, name: str, version: str, *headers: str) -> None:
    folder = site / f"{name.replace('-', '_')}-{version}.dist-info"
    folder.mkdir(parents=True)
    (folder / "METADATA").write_text("\n".join(["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}",
                                                *headers, "", "A long description that says GPL in passing."]))


def fill_part(part, hub: Path, body: bytes = b"x") -> Path:
    folder = moves_api.part_folder(part, hub)
    for name, _, _ in boot.FILES[part.key]:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(body)
    return folder


# ----------------------------------------------------------------- what it says first

def test_the_announcement_names_backend_route_size_and_every_part_with_its_licence():
    text = boot.announcement()
    assert "Copy a video" in text and "Meta ActionMesh V2" in text and "a video and a 3D model to that model moving" in text
    assert "MLX on Metal" in text and "Apple Silicon only" in text
    assert "5.35 GB total" in text and boot.PACKAGES_SIZE in text and boot.CODE_SIZE in text
    assert "vendor/actionmesh/.venv" in text and "vendor/actionmesh/mlx-actionmesh-v2" in text
    assert boot.ENGINE.code_repo in text and boot.ENGINE.code_commit[:12] in text
    for label, size, licence in (("motion model (ActionMesh V2)", "4.25 GB", "FAIR Noncommercial Research License v1"),
                                 ("video reader (DINOv2-large)", "0.61 GB", "Apache-2.0"),
                                 ("shape reader (TripoSG)", "0.49 GB", "MIT")):
        assert any(label in line and size in line and licence in line for line in text.splitlines()), label
    assert boot.ENGINE.repo in text and boot.ENGINE.revision[:12] in text and "Not gated" in text
    assert "already here" not in text and "still to fetch" not in text          # an empty machine


def test_the_announcement_says_the_limit_on_what_it_makes_in_the_same_words_as_everywhere():
    text = boot.announcement()
    flat = " ".join(text.split())
    assert provenance.ACTIONMESH_USE_LIMIT in flat and actionmesh_api.USE_LIMIT is provenance.ACTIONMESH_USE_LIMIT
    assert "That covers what it makes, not only running it" in flat
    assert ("\"You will not use the Research Materials or any outputs or results of the Research Materials in "
            "connection with any commercial uses or for any uses other than Noncommercial Research Uses\"") in flat
    assert "recorded research-only" in flat and "saved as FBX or USDZ" in flat
    assert "FAIR Noncommercial Research License v1 (Meta)" in text and boot.ENGINE.licence.license_url in text
    # the code's own label is not taken at its word, and none of it is copied in
    assert "never copied into AssetFurnace" in flat and "treated as under Meta's licence" in flat
    assert "No GPL package" in flat and "imageio-ffmpeg" in flat and "The studio reads the video itself" in flat


def test_the_announcement_marks_what_is_already_on_this_disk(tmp_path):
    fill_part(boot.ENGINE.parts[0], tmp_path / "hub")
    text = boot.announcement()
    motion = next(line for line in text.splitlines() if "motion model" in line)
    reader = next(line for line in text.splitlines() if "video reader" in line)
    assert "(already here)" in motion and "(already here)" not in reader
    assert "(1.09 GB still to fetch)" in text and "5.35 GB total" in text


def test_the_sizes_said_are_the_sizes_of_the_files_fetched():
    assert boot.total_bytes() == 5_346_497_184
    for part in boot.ENGINE.parts:
        assert boot.part_bytes(part) == part.size, part.label
        # every file the runner insists on is one this fetches, and the other way round
        assert set(part.needs) == {name for name, _, _ in boot.FILES[part.key]}, part.label
    assert set(boot.FILES) == {part.key for part in boot.ENGINE.parts}
    every = [item for files in boot.FILES.values() for item in files]
    assert all(sha is None or len(sha) == 64 for _, _, sha in every)
    assert all(sha for _, size, sha in every if size > 1_000_000) and sum(1 for _, _, sha in every if sha) == 4
    # only what animating a mesh loads: never the other 3 GB in the same repository
    assert not any(name.startswith(boot.NOT_FETCHED) for name, _, _ in every)
    assert not any(name.endswith(".py") for name, _, _ in every)


def test_the_catalogue_card_quotes_the_same_download_and_the_same_words():
    card = backend_catalog.BY_ID["copy-video"]
    assert card.label == "Copy a video (Meta ActionMesh V2)" and card.kind == "tool"
    assert [w.source for w in card.weights] == [boot.ENGINE.repo]
    assert card.weights[0].bytes_expected == boot.total_bytes()
    assert card.install == "scripts/bootstrap_actionmesh.py" and card.runs_on == (backend_catalog.APPLE,)
    assert card.build_probes == (actionmesh_api.ACTIONMESH.python, actionmesh_api.ACTIONMESH.package / "pipeline.py")
    assert actionmesh_api.ACTIONMESH.setup_id == card.id and card.gated_repo is None
    assert card.license_name == actionmesh_api.ACTIONMESH.licence.license_name
    assert card.license_url == actionmesh_api.ACTIONMESH.licence.license_url
    assert card.caveat == provenance.ACTIONMESH_USE_LIMIT and provenance.ACTIONMESH_USE_LIMIT in card.tradeoff
    assert "not only running it" in card.tradeoff and "ready-made moves cannot be played on it" in card.tradeoff
    assert "smaller Macs are untested" in card.tradeoff
    listed = {b["id"]: b for b in backend_catalog.catalog_status(backend_catalog.APPLE)["backends"]}
    assert listed["copy-video"]["kind"] == "tool" and listed["copy-video"]["supported_here"] is True
    elsewhere = backend_catalog.BY_ID["copy-video"].describe(backend_catalog.NVIDIA)
    assert elsewhere["supported_here"] is False and elsewhere["action"] == "none"


# ----------------------------------------------------------------- consent

def test_nothing_downloads_without_a_yes_and_nobody_to_ask(monkeypatch, capsys):
    monkeypatch.setattr(boot.sys, "stdin", io.StringIO(""))
    assert boot.main([]) == 1
    said = capsys.readouterr().out
    assert "Refusing to download" in said and "About to install" in said


def test_a_typed_no_or_an_empty_answer_downloads_nothing(monkeypatch, capsys):
    monkeypatch.setattr(boot.sys, "stdin", type("Tty", (io.StringIO,), {"isatty": lambda self: True})(""))
    for answer in ("n", "", "maybe"):
        monkeypatch.setattr("builtins.input", lambda prompt, answer=answer: answer)
        assert boot.main([]) == 1
        assert "Nothing downloaded" in capsys.readouterr().out


def test_a_yes_installs_the_three_things_and_ends_on_the_limit(monkeypatch, capsys):
    done = []
    monkeypatch.setattr(boot, "install_environment", lambda: done.append("environment"))
    monkeypatch.setattr(boot, "install_code", lambda: done.append("code"))
    monkeypatch.setattr(boot, "install_weights", lambda: done.append("weights"))
    assert boot.main(["--yes"]) == 0 and done == ["environment", "code", "weights"]
    said = capsys.readouterr().out
    assert "press Copy a video" in said and said.rstrip().endswith(provenance.ACTIONMESH_USE_LIMIT)


def test_a_machine_that_is_not_a_mac_is_told_so_and_downloads_nothing(monkeypatch, capsys):
    monkeypatch.setattr(boot.host, "host_platform", lambda: boot.host.NVIDIA)
    assert boot.main(["--yes"]) == 1
    assert "Apple Silicon Macs only for now. Nothing downloaded." in capsys.readouterr().out


def test_check_only_looks(monkeypatch, capsys):
    assert boot.main(["--check"]) == 1
    said = capsys.readouterr().out
    assert "Copy a video is not installed" in said and "the motion model (ActionMesh V2) (4.25 GB)" in said
    monkeypatch.setattr(boot.actionmesh_api, "missing", lambda engine: [])
    assert boot.main(["--check"]) == 0
    assert "Copy a video is installed" in capsys.readouterr().out


def test_the_studio_setup_button_runs_it_with_yes():
    import download_api
    command = download_api.COMMANDS["copy-video"]      # the Setup page's own dialog is the asking
    assert command[-1] == "--yes" and command[1].endswith("bootstrap_actionmesh.py")


def test_the_code_and_packages_are_named_before_the_yes_until_they_are_here():
    import download_api
    code, packages = download_api.also_fetches("copy-video")
    assert code["from"] == boot.ENGINE.code_repo and code["size"] == boot.CODE_SIZE
    assert "FAIR Noncommercial Research License" in code["licence"] and "never copied into AssetFurnace" in code["what"]
    assert packages["size"] == boot.PACKAGES_SIZE and "MLX" in packages["what"] and "no GPL" in packages["what"]
    engine = boot.ENGINE
    engine.python.parent.mkdir(parents=True)
    engine.python.write_text("")
    engine.package.mkdir(parents=True)
    (engine.package / "pipeline.py").write_text("")
    (engine.code / ".git").mkdir()
    (engine.code / ".git" / "HEAD").write_text(engine.code_commit)
    assert download_api.also_fetches("copy-video") == []


# ----------------------------------------------------------------- the environment

def test_the_environment_is_its_own_and_everything_in_it_is_pinned(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(boot.host, "find_uv", lambda: "/bin/uv")
    REAL_ENVIRONMENT(runner=ran.append, root=tmp_path / "actionmesh")
    venv, packages = ran
    assert venv == ["/bin/uv", "venv", str(tmp_path / "actionmesh" / ".venv"), "--python", "3.11"]
    assert packages[:4] == ["/bin/uv", "pip", "install", "--python"]
    assert str(tmp_path / "actionmesh") in packages[4]              # never the main environment
    assert packages[5:] == boot.PACKAGES
    assert all(spec.count("==") == 1 and "git+" not in spec and " " not in spec for spec in boot.PACKAGES)
    names = {spec.split("==")[0] for spec in boot.PACKAGES}
    assert len(names) == len(boot.PACKAGES)
    # everything the port's own list names, but for the one that ships a GPL ffmpeg
    assert {"mlx", "numpy", "scipy", "pillow", "trimesh", "safetensors", "huggingface-hub", "tqdm", "imageio",
            "scikit-image", "psutil", "fast-simplification"} <= names
    assert not names & set(boot.LEFT_OUT)
    assert {"imageio-ffmpeg", "torch", "rembg", "mlx-actionmesh-v2", "opencv-python-headless"} <= set(boot.LEFT_OUT)


def test_the_pins_cover_the_port_s_own_list_when_the_clone_is_here():
    clone = Path.home() / "Repos" / "actionmesh-trial" / "mlx-actionmesh-v2" / "pyproject.toml"
    if not clone.is_file():
        pytest.skip("the port's code is not on this disk")
    import tomllib
    asked = {boot.shared.canonical(spec.split(">=")[0]) for spec in tomllib.loads(clone.read_text())["project"]["dependencies"]}
    pinned = {boot.shared.canonical(spec.split("==")[0]) for spec in boot.PACKAGES}
    assert asked - pinned == {"imageio-ffmpeg"}


def test_an_environment_that_already_holds_every_pin_is_left_alone(monkeypatch, tmp_path, capsys):
    root = tmp_path / "actionmesh"
    site = root / ".venv" / "lib" / "python3.11" / "site-packages"
    for spec in boot.PACKAGES:
        write_package(site, *spec.split("=="))
    boot.host.venv_python(root).parent.mkdir(parents=True, exist_ok=True)
    boot.host.venv_python(root).write_text("")
    monkeypatch.setattr(boot.host, "find_uv", lambda: pytest.fail("looked for uv with nothing to install"))
    REAL_ENVIRONMENT(runner=lambda command: pytest.fail(f"ran {command}"), root=root)
    assert "already here" in capsys.readouterr().out
    have = boot.shared.installed_packages(site)
    assert boot.packages_to_install(have) == [] and boot.unpinned_packages(have) == []
    have["numpy"]["version"] = "1.0"
    assert boot.packages_to_install(have) == ["numpy==2.4.6"]
    assert len(boot.packages_to_install({})) == len(boot.PACKAGES)


def test_a_gpl_package_or_one_it_must_not_have_stops_the_install(tmp_path):
    root = tmp_path / "actionmesh"
    site = root / ".venv" / "lib" / "python3.11" / "site-packages"
    write_package(site, "numpy", "2.4.6", "License-Expression: BSD-3-Clause")
    boot.check_environment(root)
    write_package(site, "imageio-ffmpeg", "0.6.0", "License: BSD-2-Clause")
    with pytest.raises(SystemExit, match="must not have is in its environment: imageio-ffmpeg"):
        boot.check_environment(root)
    other = tmp_path / "other"
    write_package(other / ".venv" / "lib" / "python3.11" / "site-packages", "somegpl", "1.0", "License: GPL-3.0-or-later")
    with pytest.raises(SystemExit, match="A GPL package is in the environment of Copy a video: somegpl"):
        boot.check_environment(other)


# ----------------------------------------------------------------- the code

def test_the_code_is_cloned_at_one_commit_under_vendor_and_never_installed(tmp_path):
    ran = []
    REAL_CODE(runner=ran.append, root=tmp_path / "actionmesh", repo="https://example.test/port.git")
    clone = str(tmp_path / "actionmesh" / "mlx-actionmesh-v2")
    assert ran == [["git", "-C", clone, "init", "--quiet"],
                   ["git", "-C", clone, "remote", "add", "origin", "https://example.test/port.git"],
                   ["git", "-C", clone, "fetch", "--quiet", "--depth", "1", "origin", boot.ENGINE.code_commit],
                   ["git", "-C", clone, "checkout", "--quiet", "--detach", boot.ENGINE.code_commit]]
    assert not any("pip" in part for command in ran for part in command)


def test_vendor_is_git_ignored_so_the_clone_can_never_be_committed():
    import subprocess
    answer = subprocess.run(["git", "-C", str(REPO), "check-ignore", "vendor/actionmesh/mlx-actionmesh-v2/x.py"],
                            capture_output=True, text=True)
    assert answer.returncode == 0, "vendor/actionmesh is not ignored by git"


def test_a_clone_already_at_the_commit_is_left_alone(tmp_path, capsys):
    engine = dataclasses.replace(boot.ENGINE, environment=tmp_path / "actionmesh")
    engine.package.mkdir(parents=True)
    (engine.package / "pipeline.py").write_text("")
    (engine.code / ".git").mkdir()
    (engine.code / ".git" / "HEAD").write_text(engine.code_commit)
    REAL_CODE(runner=lambda command: pytest.fail(f"ran {command}"), root=tmp_path / "actionmesh")
    assert "already here" in capsys.readouterr().out


# ----------------------------------------------------------------- the weights

def test_each_file_is_fetched_by_name_at_the_pinned_revision_and_the_big_ones_are_checked(tmp_path, monkeypatch):
    asked = []
    body = b"weights"
    digest = hashlib.sha256(body).hexdigest()
    monkeypatch.setattr(boot, "FILES", {key: [(name, size, digest if sha else None) for name, size, sha in files]
                                        for key, files in boot.FILES.items()})

    def download(repo_id, filename, revision):
        asked.append((repo_id, filename, revision))
        path = tmp_path / "got" / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return str(path)

    REAL_FETCH(download, hub=tmp_path / "hub")
    assert len(asked) == 12 and {repo for repo, _, _ in asked} == {boot.ENGINE.repo}
    assert {revision for _, _, revision in asked} == {boot.ENGINE.revision}
    assert not any(name.startswith(boot.NOT_FETCHED) for _, name, _ in asked)

    def wrong(repo_id, filename, revision):
        path = tmp_path / "bad" / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"something else")
        return str(path)

    with pytest.raises(SystemExit, match="is not the file we tested"):
        REAL_FETCH(wrong, hub=tmp_path / "hub2")


def test_files_already_here_are_not_fetched_again_but_are_still_checked(tmp_path, monkeypatch):
    digest = hashlib.sha256(b"x").hexdigest()
    monkeypatch.setattr(boot, "FILES", {key: [(name, size, digest if sha else None) for name, size, sha in files]
                                        for key, files in boot.FILES.items()})
    for part in boot.ENGINE.parts:
        fill_part(part, tmp_path / "hub")
    REAL_FETCH(lambda **asked: pytest.fail(f"asked for {asked}"), hub=tmp_path / "hub")
    big = moves_api.part_folder(boot.ENGINE.parts[0], tmp_path / "hub") / "motion_diffusion_model" / "model.safetensors"
    big.write_bytes(b"tampered")
    with pytest.raises(SystemExit, match="is not the file we tested"):
        REAL_FETCH(lambda **asked: pytest.fail("fetched"), hub=tmp_path / "hub")


def test_verify_reads_only_and_names_everything_that_is_off(tmp_path, monkeypatch):
    digest = hashlib.sha256(b"x").hexdigest()
    monkeypatch.setattr(boot, "FILES", {key: [(name, size, digest if sha else None) for name, size, sha in files]
                                        for key, files in boot.FILES.items()})
    root = tmp_path / "actionmesh"
    wrong = boot.verify(hub=tmp_path / "hub", root=root)
    assert "its own Python environment is missing" in wrong and len([w for w in wrong if "is missing" in w]) == 14
    for part in boot.ENGINE.parts:
        fill_part(part, tmp_path / "hub")
    engine = dataclasses.replace(boot.ENGINE, environment=root)
    engine.package.mkdir(parents=True)
    (engine.package / "pipeline.py").write_text("")
    (engine.code / ".git").mkdir()
    (engine.code / ".git" / "HEAD").write_text(engine.code_commit)
    site = root / ".venv" / "lib" / "python3.11" / "site-packages"
    for spec in boot.PACKAGES:
        write_package(site, *spec.split("=="))
    assert boot.verify(hub=tmp_path / "hub", root=root) == []
    write_package(site, "sniffio", "1.3.1", "License: MIT")
    (moves_api.part_folder(boot.ENGINE.parts[2], tmp_path / "hub") / "triposg" / "vae"
     / "diffusion_pytorch_model.safetensors").write_bytes(b"other")
    (engine.code / ".git" / "HEAD").write_text("0" * 40)
    wrong = boot.verify(hub=tmp_path / "hub", root=root)
    assert wrong == ["shape reader (TripoSG): triposg/vae/diffusion_pytorch_model.safetensors is not the file we pinned",
                     f"the code that runs it is not the version we tested (expected commit {engine.code_commit[:12]})",
                     "sniffio==1.3.1 is installed and not pinned in this file"]
