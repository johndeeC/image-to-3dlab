"""Tests for scripts/bootstrap_moves.py: what it says before a byte moves, consent, the gated
text reader, and what it leaves alone because it is already here.

The installs (the environment, the clone, the weights, the question put to Hugging Face) are
always replaced here, so no test can reach uv, git, the network or the real vendor/ folder.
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

import backend_catalog
import bootstrap_moves as boot
import moves_api

REAL_FETCH = boot.fetch_weights
REAL_ENVIRONMENT = boot.install_environment
REAL_CODE = boot.install_code
REAL_ACCESS = boot.check_access
REAL_ASK = boot.ask_hugging_face
LLAMA = "meta-llama/Meta-Llama-3-8B-Instruct"


class GatedRepoError(Exception):
    """Named as Hugging Face names its own refusal."""


@pytest.fixture(autouse=True)
def nothing_real(monkeypatch, tmp_path):
    monkeypatch.setattr(boot, "install_environment", lambda: pytest.fail("reached the real package install"))
    monkeypatch.setattr(boot, "install_code", lambda: pytest.fail("reached the real clone"))
    monkeypatch.setattr(boot, "install_weights", lambda: pytest.fail("reached the real download"))
    monkeypatch.setattr(boot, "ask_hugging_face", lambda: pytest.fail("reached Hugging Face"))
    monkeypatch.setattr(boot.host, "host_platform", lambda: boot.host.APPLE)
    # an empty machine: no environment, no clone, an empty Hugging Face cache
    monkeypatch.setattr(boot, "ENGINE", dataclasses.replace(moves_api.KIMODO, environment=tmp_path / "moves"))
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

def test_the_announcement_names_engine_route_every_download_its_size_and_its_licence():
    text = boot.announcement()
    assert "Move maker" in text and "NVIDIA Kimodo" in text and "a description to a move" in text
    assert "PyTorch on Metal" in text and "Apple Silicon only" in text
    assert "17.5 GB total" in text and boot.PACKAGES_SIZE in text and boot.CODE_SIZE in text
    assert "vendor/moves/.venv" in text and "vendor/moves/kimodo" in text
    assert boot.ENGINE.code_repo in text and boot.ENGINE.code_commit[:12] in text and "Apache-2.0" in text
    for label, size, licence in (("move model", "1.13 GB", "NVIDIA Open Model License"),
                                 ("text reader (Meta Llama 3)", "16.06 GB", "Meta Llama 3 Community License"),
                                 ("reader add-on 1", "0.18 GB", "MIT"), ("reader add-on 2", "0.17 GB", "MIT")):
        assert any(label in line and size in line and licence in line for line in text.splitlines()), label
    for part in boot.ENGINE.parts:
        assert part.repo in text and part.revision[:12] in text
    assert "already here" not in text and "still to fetch" not in text          # an empty machine


def test_the_announcement_says_the_reader_is_gated_and_what_the_licence_asks():
    text = boot.announcement()
    assert "The text reader is gated" in text and f"https://huggingface.co/{LLAMA}" in text
    assert "asks for the reader first" in text and "before anything\n  else is fetched" in text
    assert "Built with Meta Llama 3" in text and "700 million" in text and "commercial-conditional" in text
    assert "claims no ownership" in text and "We have\n  not checked that" in text
    assert "not installed" in text and "foot-slide fixer" in text and "No GPL package" in text


def test_the_announcement_marks_what_is_already_on_this_disk(tmp_path):
    fill_part(boot.ENGINE.parts[1], tmp_path / "hub")
    text = boot.announcement()
    reader = next(line for line in text.splitlines() if "text reader" in line and "GB" in line)
    model = next(line for line in text.splitlines() if "move model" in line)
    assert "(already here)" in reader and "(already here)" not in model
    assert "(1.5 GB still to fetch)" in text and "17.5 GB total" in text


def test_the_sizes_said_are_the_sizes_of_the_files_fetched():
    assert round(boot.total_bytes() / 1e9, 1) == 17.5
    for part in boot.ENGINE.parts:
        assert boot.part_bytes(part) == part.size, part.label
        # every file the runner insists on is one this fetches, and the other way round
        assert set(part.needs) == {name for name, _, _ in boot.FILES[part.key]}, part.label
    assert set(boot.FILES) == {part.key for part in boot.ENGINE.parts}
    every = [item for files in boot.FILES.values() for item in files]
    assert all(sha is None or len(sha) == 64 for _, _, sha in every)
    # every file too big to eyeball carries a hash, and so does every file numpy unpacks
    assert all(sha for name, size, sha in every if size > 5_000_000 or name.endswith(".npy"))
    assert not any(name.startswith("original/") or name.endswith(".py") for name, _, _ in every)
    assert boot.FILES["text-reader"][0][0] == "config.json"       # the cheapest file is asked for first


def test_the_catalogue_card_quotes_the_same_downloads():
    card = backend_catalog.BY_ID["move-maker"]
    assert card.label.startswith("Move maker") and card.kind == "tool"
    assert [w.source for w in card.weights] == [part.repo for part in boot.ENGINE.parts]
    assert [w.bytes_expected for w in card.weights] == [part.size for part in boot.ENGINE.parts]
    assert card.install == "scripts/bootstrap_moves.py" and card.runs_on == (backend_catalog.APPLE,)
    assert card.build_probes == (moves_api.KIMODO.python,
                                 moves_api.KIMODO.code / "kimodo" / "model" / "load_model.py")
    assert moves_api.KIMODO.setup_id == card.id
    assert card.gated_repo == LLAMA and "gated" in card.caveat and "Hugging Face sign-in" in card.caveat
    assert "NVIDIA Open Model License" in card.license_name and "Llama 3" in card.license_name
    assert "commercial-conditional" in card.tradeoff and "Built with Meta Llama 3" in card.tradeoff
    for weight, part in zip(card.weights, boot.ENGINE.parts, strict=True):
        assert part.licence in weight.note and part.does in weight.note
    listed = {b["id"]: b for b in backend_catalog.catalog_status()["backends"]}
    assert listed["move-maker"]["kind"] == "tool" and listed["move-maker"]["gated_repo"] == LLAMA


def test_the_sign_in_check_asks_about_the_reader():
    import hf_api
    assert LLAMA in {repo for repo, _ in hf_api.GATED}
    assert "Move maker" in dict(hf_api.GATED)[LLAMA]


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


def test_a_yes_asks_about_the_gated_reader_before_anything_is_fetched(monkeypatch, capsys):
    done = []
    monkeypatch.setattr(boot, "ask_hugging_face", lambda: done.append("ask"))
    monkeypatch.setattr(boot, "install_environment", lambda: done.append("environment"))
    monkeypatch.setattr(boot, "install_code", lambda: done.append("code"))
    monkeypatch.setattr(boot, "install_weights", lambda: done.append("weights"))
    assert boot.main(["--yes"]) == 0 and done == ["ask", "environment", "code", "weights"]
    assert "Describe a move" in capsys.readouterr().out


def test_a_no_from_hugging_face_stops_everything_and_says_what_to_do(monkeypatch, capsys):
    def refused():
        raise boot.Refused(LLAMA)

    monkeypatch.setattr(boot, "ask_hugging_face", refused)
    assert boot.main(["--yes"]) == 1                  # the installs would have failed the test
    said = capsys.readouterr().out
    assert f"Hugging Face refused {LLAMA}: it is gated." in said
    assert f"https://huggingface.co/{LLAMA}" in said and "Hugging Face sign-in" in said and "hf auth login" in said
    assert "Run this again" in said and "Traceback" not in said
    # the Setup page reads the same words as a sign-in problem, not a crash
    import download_api
    assert "Hugging Face login" in download_api._explain(1, said.splitlines())


def test_a_machine_that_is_not_a_mac_is_told_so_and_downloads_nothing(monkeypatch, capsys):
    monkeypatch.setattr(boot.host, "host_platform", lambda: boot.host.NVIDIA)
    assert boot.main(["--yes"]) == 1
    assert "Apple Silicon" in capsys.readouterr().out


def test_check_only_looks(monkeypatch, capsys):
    assert boot.main(["--check"]) == 1
    said = capsys.readouterr().out
    assert "Move maker is not installed" in said and "the move model (1.13 GB)" in said
    monkeypatch.setattr(boot.moves_api, "missing", lambda engine: [])
    assert boot.main(["--check"]) == 0
    assert "Move maker is installed" in capsys.readouterr().out


def test_the_studio_setup_button_runs_it_with_yes():
    import download_api
    command = download_api.COMMANDS["move-maker"]      # the Setup page's own dialog is the asking
    assert command[-1] == "--yes" and command[1].endswith("bootstrap_moves.py")


def test_the_code_and_packages_are_named_before_the_yes_until_they_are_here(monkeypatch):
    import download_api
    code, packages = download_api.also_fetches("move-maker")
    assert code["from"] == boot.ENGINE.code_repo and code["size"] == boot.CODE_SIZE and code["licence"] == "Apache-2.0"
    assert "not installed" in code["what"]
    assert packages["size"] == boot.PACKAGES_SIZE and "PyTorch" in packages["what"] and "no GPL" in packages["what"]
    engine = boot.ENGINE
    engine.python.parent.mkdir(parents=True)
    engine.python.write_text("")
    (engine.code / "kimodo" / "model").mkdir(parents=True)
    (engine.code / "kimodo" / "model" / "load_model.py").write_text("")
    (engine.code / ".git").mkdir()
    (engine.code / ".git" / "HEAD").write_text(engine.code_commit)
    assert download_api.also_fetches("move-maker") == []


# ----------------------------------------------------------------- the environment

def test_the_environment_is_its_own_and_everything_in_it_is_pinned(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(boot.host, "find_uv", lambda: "/bin/uv")
    REAL_ENVIRONMENT(runner=ran.append, root=tmp_path / "moves")
    venv, packages = ran
    assert venv == ["/bin/uv", "venv", str(tmp_path / "moves" / ".venv"), "--python", "3.11"]
    assert packages[:4] == ["/bin/uv", "pip", "install", "--python"]
    assert str(tmp_path / "moves") in packages[4]                   # never the main environment
    assert packages[5:] == boot.PACKAGES
    assert all(spec.count("==") == 1 and "git+" not in spec and " " not in spec for spec in boot.PACKAGES)
    names = {spec.split("==")[0] for spec in boot.PACKAGES}
    assert len(names) == len(boot.PACKAGES)
    assert {"torch", "hydra-core", "omegaconf", "numpy", "scipy", "transformers", "peft", "einops", "tqdm",
            "packaging", "pydantic", "filelock", "trimesh", "pillow", "bvhio", "huggingface-hub",
            "safetensors"} <= names
    assert "transformers==5.1.0" in boot.PACKAGES                   # the one version Kimodo asks for
    # Kimodo itself is never installed, and nor is what only its web page and viewers use
    assert not names & set(boot.LEFT_OUT) and "kimodo" in boot.LEFT_OUT and "av" in boot.LEFT_OUT


def test_an_environment_that_already_holds_every_pin_is_left_alone(monkeypatch, tmp_path, capsys):
    root = tmp_path / "moves"
    site = root / ".venv" / "lib" / "python3.11" / "site-packages"
    for spec in boot.PACKAGES:
        write_package(site, *spec.split("=="))
    boot.host.venv_python(root).parent.mkdir(parents=True, exist_ok=True)
    boot.host.venv_python(root).write_text("")
    monkeypatch.setattr(boot.host, "find_uv", lambda: pytest.fail("looked for uv with nothing to install"))
    REAL_ENVIRONMENT(runner=lambda command: pytest.fail(f"ran {command}"), root=root)
    assert "already here" in capsys.readouterr().out
    # one pin off: only then is the installer run again
    have = boot.installed_packages(site)
    assert boot.packages_to_install(have) == []
    have["numpy"]["version"] = "1.0"
    assert boot.packages_to_install(have) == ["numpy==2.4.6"]
    assert len(boot.packages_to_install({})) == len(boot.PACKAGES)


def test_packages_are_read_from_their_own_records(tmp_path):
    site = tmp_path / "site-packages"
    write_package(site, "huggingface_hub", "1.33.0", "License: Apache-2.0")
    write_package(site, "Typing.Extensions", "4.16.0", "License-Expression: PSF-2.0")
    write_package(site, "bvhio", "1.5.4", "Classifier: License :: OSI Approved :: MIT License",
                  "Classifier: Programming Language :: Python")
    have = boot.installed_packages(site)
    assert have == {"huggingface-hub": {"version": "1.33.0", "licence": "Apache-2.0"},
                    "typing-extensions": {"version": "4.16.0", "licence": "PSF-2.0"},
                    "bvhio": {"version": "1.5.4", "licence": "License :: OSI Approved :: MIT License"}}
    assert boot.installed_packages(None) == {} and boot.site_packages(tmp_path / "nowhere") is None


def test_a_gpl_package_stops_the_install_and_a_lesser_or_excepted_one_does_not(tmp_path):
    root = tmp_path / "moves"
    site = root / ".venv" / "lib" / "python3.11" / "site-packages"
    write_package(site, "numpy", "2.4.6", "License-Expression: BSD-3-Clause AND MIT")
    write_package(site, "num2words", "0.5", "License: LGPL-2.1")
    write_package(site, "scipy", "1.17.1", "License-Expression: BSD-3-Clause AND GPL-3.0-or-later WITH GCC-exception-3.1")
    write_package(site, "certifi", "2026.11.20", "License: MPL-2.0")
    have = boot.installed_packages(site)
    assert boot.gpl_packages(have) == [] and boot.site_packages(root) == site
    boot.check_environment(root)                       # a long description that says GPL is not a licence
    write_package(site, "phonemizer", "3.2", "License: GPL-3.0")
    write_package(site, "readline", "1.0", "Classifier: License :: OSI Approved :: GNU General Public License v3 (GPLv3)")
    write_package(site, "agpl-thing", "1.0", "License-Expression: AGPL-3.0-only")
    assert [item.split(" ")[0] for item in boot.gpl_packages(boot.installed_packages(site))] \
        == ["agpl-thing", "phonemizer", "readline"]
    with pytest.raises(SystemExit, match="A GPL package is in the move maker's environment: agpl-thing"):
        boot.check_environment(root)


def test_kimodo_as_an_installed_package_is_refused(tmp_path):
    root = tmp_path / "moves"
    site = root / ".venv" / "lib" / "python3.11" / "site-packages"
    write_package(site, "kimodo", "1.0.0", "License: Apache-2.0")
    write_package(site, "gradio_client", "1.0", "License: Apache-2.0")
    with pytest.raises(SystemExit, match="does not use is in its environment: gradio-client, kimodo"):
        boot.check_environment(root)


# ----------------------------------------------------------------- the code

def test_the_code_is_one_pinned_commit_cloned_and_never_installed(tmp_path):
    ran = []
    REAL_CODE(runner=ran.append, root=tmp_path / "moves")
    clone = str(tmp_path / "moves" / "kimodo")
    assert ran == [["git", "-C", clone, "init", "--quiet"],
                   ["git", "-C", clone, "remote", "add", "origin", "https://github.com/nv-tlabs/kimodo"],
                   ["git", "-C", clone, "fetch", "--quiet", "--depth", "1", "origin", boot.ENGINE.code_commit],
                   ["git", "-C", clone, "checkout", "--quiet", "--detach", boot.ENGINE.code_commit]]
    assert not any("pip" in part for command in ran for part in command)


def test_a_clone_already_at_the_pinned_commit_is_left_alone(tmp_path, capsys):
    clone = tmp_path / "moves" / "kimodo"
    (clone / "kimodo" / "model").mkdir(parents=True)
    (clone / "kimodo" / "model" / "load_model.py").write_text("")
    (clone / ".git").mkdir()
    (clone / ".git" / "HEAD").write_text(boot.ENGINE.code_commit + "\n")
    REAL_CODE(runner=lambda command: pytest.fail(f"ran {command}"), root=tmp_path / "moves")
    assert "already here" in capsys.readouterr().out
    # at another commit it is moved to ours, without a second clone
    (clone / ".git" / "HEAD").write_text("0" * 40)
    ran = []
    REAL_CODE(runner=ran.append, root=tmp_path / "moves")
    assert [command[3] for command in ran] == ["fetch", "checkout"]


# ----------------------------------------------------------------- the weights

def test_hugging_face_is_asked_only_for_the_gated_parts_first_small_file(tmp_path):
    asked = []

    def ask(repo_id, filename, revision=None):
        asked.append((repo_id, filename, revision))
        return str(tmp_path / filename)

    REAL_ACCESS(ask)
    reader = boot.ENGINE.parts[1]
    assert asked == [(LLAMA, "config.json", reader.revision)]          # 654 bytes, at the pinned revision
    assert {name: size for name, size, _ in boot.FILES["text-reader"]}["config.json"] < 1000
    # with that file here already, the next missing one is asked for
    folder = moves_api.part_folder(reader, tmp_path / "hub")
    folder.mkdir(parents=True)
    (folder / "config.json").write_text("{}")
    asked.clear()
    REAL_ACCESS(ask)
    assert asked == [(LLAMA, "model-00001-of-00004.safetensors", reader.revision)]
    fill_part(reader, tmp_path / "hub")
    asked.clear()
    REAL_ACCESS(ask)                                   # on this disk already: no question, no network
    assert asked == []


def test_the_question_needs_nothing_newer_than_a_plain_download():
    """An older huggingface_hub has no `auth_check` (0.23 on the machine this was written on),
    and the setup stopped there. The question is put with `hf_hub_download`, which every version has."""
    import inspect

    source = inspect.getsource(REAL_ASK)
    assert "hf_hub_download" in source and "auth_check" not in source


def test_a_refusal_is_told_apart_from_a_dropped_connection():
    def gated(repo_id, filename, revision=None):
        raise GatedRepoError("403 Client Error")

    with pytest.raises(boot.Refused, match=LLAMA):
        REAL_ACCESS(gated)

    def offline(repo_id, filename, revision=None):
        raise ConnectionError("no route to host")

    with pytest.raises(ConnectionError):
        REAL_ACCESS(offline)
    response = type("Response", (), {"status_code": 401})()
    assert boot.is_refusal(type("HfHubHTTPError", (Exception,), {"response": response})())
    assert boot.is_refusal(type("RepositoryNotFoundError", (Exception,), {})())
    assert not boot.is_refusal(type("HfHubHTTPError", (Exception,), {"response": type("R", (), {"status_code": 500})()})())
    assert not boot.is_refusal(TimeoutError())


def test_weights_come_from_the_pinned_revisions_and_are_checked(tmp_path):
    """Pin each file and check it, whatever the repository serves later."""
    asked = []

    def fake_download(repo_id, filename, revision=None):
        asked.append((repo_id, filename, revision))
        path = tmp_path / Path(filename).name
        path.write_bytes(b"swapped")
        return str(path)

    with pytest.raises(SystemExit, match="not the file we tested"):
        REAL_FETCH(fake_download)
    model = boot.ENGINE.parts[0]
    assert asked == [(model.repo, "model.safetensors", model.revision)]            # stopped at the first


def test_a_refusal_halfway_is_a_refusal_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(boot, "check_file", lambda name, path, expected: None)
    asked = []

    def fake_download(repo_id, filename, revision=None):
        asked.append(repo_id)
        if repo_id == LLAMA:
            raise GatedRepoError("Access to model is restricted")
        path = tmp_path / Path(filename).name
        path.write_bytes(b"x")
        return str(path)

    with pytest.raises(boot.Refused, match=LLAMA):
        REAL_FETCH(fake_download)
    assert asked.count(LLAMA) == 1                     # its smallest file, and no further


def test_files_already_on_this_disk_are_not_fetched_again_but_are_still_checked(tmp_path, monkeypatch, capsys):
    body = b"the real thing"
    sha = hashlib.sha256(body).hexdigest()
    monkeypatch.setattr(boot, "FILES", {part.key: [("big.safetensors", 2_000_000, sha), ("config.json", 2, None)]
                                        for part in boot.ENGINE.parts})
    hub = tmp_path / "hub"
    for part in boot.ENGINE.parts[:3]:
        fill_part(part, hub, body)
    fetched = []

    def fake_download(repo_id, filename, revision=None):
        fetched.append((repo_id, filename, revision))
        path = tmp_path / Path(filename).name
        path.write_bytes(body)
        return str(path)

    REAL_FETCH(fake_download)
    last = boot.ENGINE.parts[3]
    assert fetched == [(last.repo, "big.safetensors", last.revision), (last.repo, "config.json", last.revision)]
    said = capsys.readouterr().out
    assert said.count("Already here: big.safetensors") == 3 and said.count("Fetching big.safetensors") == 1
    # a file that is here but is not the one we tested is said, never fetched over
    (moves_api.part_folder(boot.ENGINE.parts[0], hub) / "big.safetensors").write_bytes(b"other")
    with pytest.raises(SystemExit, match="not the file we tested"):
        REAL_FETCH(lambda **kwargs: pytest.fail("fetched over a file that was there"))


def test_verify_reads_what_is_on_disk_and_says_what_is_wrong(tmp_path, monkeypatch):
    body = b"weights"
    monkeypatch.setattr(boot, "FILES", {part.key: [("model.safetensors", len(body), hashlib.sha256(body).hexdigest()),
                                                   ("config.json", 2, None)] for part in boot.ENGINE.parts})
    hub, root = tmp_path / "hub", tmp_path / "moves"
    wrong = boot.verify(hub, root)
    assert wrong[:4] == ["the move model (1.13 GB) is missing", "the text reader (Meta Llama 3) (16.06 GB) is missing",
                         "the reader add-on 1 (0.18 GB) is missing", "the reader add-on 2 (0.17 GB) is missing"]
    assert wrong[4:] == ["NVIDIA's kimodo code is missing", "its own Python environment is missing"]
    for part in boot.ENGINE.parts:
        fill_part(part, hub, body)
    folder = moves_api.part_folder(boot.ENGINE.parts[0], hub)
    (folder / "model.safetensors").write_bytes(b"other")
    (folder / "config.json").unlink()
    clone = root / "kimodo"
    (clone / "kimodo" / "model").mkdir(parents=True)
    (clone / "kimodo" / "model" / "load_model.py").write_text("")
    (clone / ".git").mkdir()
    (clone / ".git" / "HEAD").write_text("0" * 40)
    site = root / ".venv" / "lib" / "python3.11" / "site-packages"
    for spec in boot.PACKAGES[1:]:
        write_package(site, *spec.split("=="))
    write_package(site, "av", "16.1.0", "License: BSD-3-Clause")
    assert boot.verify(hub, root) == [
        "move model: model.safetensors is not the file we tested", "move model: config.json is missing",
        f"NVIDIA's kimodo code is not the version we tested (expected commit {boot.ENGINE.code_commit[:12]})",
        "torch==2.15.0 is not installed at that version", "a package it does not use is installed: av"]
    (folder / "model.safetensors").write_bytes(body)
    (folder / "config.json").write_text("{}")
    (clone / ".git" / "HEAD").write_text(boot.ENGINE.code_commit)
    write_package(site, "torch", "2.15.0")
    (site / "av-16.1.0.dist-info" / "METADATA").unlink()
    assert boot.verify(hub, root) == []
