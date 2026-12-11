"""Tests for scripts/moves_generate.py: the move maker's runner, without a model.

The real runner is imported and run. Only `load_mover` (the one place PyTorch and Kimodo are
imported) is replaced, by a stand-in that answers arrays shaped like Kimodo's.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "viewer")]

import moves_api
import moves_generate as runner
from test_moves_api import fake_install

from image_to_3dlab import moves

ENGINE = moves_api.KIMODO
WAVE = "a person waves hello with the right hand"


def clip(frames: int, takes: int | None = 1, fill: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Arrays shaped as Kimodo answers them: every joint unturned, the body rising a little."""
    turns = np.tile(np.eye(3, dtype=np.float32), (frames, moves.JOINTS, 1, 1))
    joints = np.full((frames, moves.JOINTS, 3), fill, dtype=np.float32)
    joints[:, :, 1] += np.linspace(0, 1, frames, dtype=np.float32)[:, None]
    return (turns, joints) if takes is None else (turns[None], joints[None])


class FakeMover:
    """Stands in for Kimodo: remembers what it was asked, answers a clip of the length asked."""

    def __init__(self, bad: set[int] = frozenset()):
        self.asked, self.bad = [], set(bad)

    def make(self, request, *, seed, progress=None):
        self.asked.append((request["prompt"], request["frames"], request["steps"], seed))
        for step in runner.steps_reporter(progress)(range(3)):
            assert step in (0, 1, 2)
        if len(self.asked) in self.bad:
            turns, joints = clip(request["frames"])
            joints[0, 5, 0, 0] = np.nan
            return turns, joints
        return clip(request["frames"], fill=float(seed))


@pytest.fixture(autouse=True)
def environment_put_back():
    """The runner pins its own process offline. That must not outlive a test."""
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


def events(capsys) -> list[dict]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]


@pytest.fixture
def installed(tmp_path, monkeypatch):
    engine, hub = fake_install(tmp_path)
    monkeypatch.setattr(moves_api, "KIMODO", engine)
    monkeypatch.setattr(moves_api, "ENGINES", {engine.id: engine})
    monkeypatch.setenv("HF_HUB_CACHE", str(hub))
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "LOCAL_CACHE", "CHECKPOINT_DIR"):
        monkeypatch.delenv(name, raising=False)
    return engine, hub


# ----------------------------------------------------------------- before any model

def test_nothing_is_loaded_until_every_weight_is_on_disk(tmp_path, monkeypatch, capsys):
    engine = dataclasses.replace(ENGINE, environment=tmp_path / "moves")
    monkeypatch.setattr(moves_api, "KIMODO", engine)
    monkeypatch.setattr(moves_api, "ENGINES", {engine.id: engine})
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    with pytest.raises(SystemExit) as stopped:
        runner.main(["--description", WAVE, "--out", str(tmp_path / "out")],
                    load=lambda *a: pytest.fail("loaded a model"), metal=lambda: pytest.fail("imported PyTorch"))
    said = str(stopped.value)
    assert "Move maker (NVIDIA Kimodo" in said and "PyTorch on Metal" in said and "17.5 GB" in said
    assert "Generation does not fetch them" in said
    assert "the text reader (Meta Llama 3) (16.06 GB)" in said and "scripts/bootstrap_moves.py" in said
    assert not (tmp_path / "out").exists() and not (tmp_path / "moves").exists()


def test_a_half_finished_download_or_the_wrong_code_is_refused_by_name(tmp_path):
    engine, hub = fake_install(tmp_path, skip="model.safetensors")
    with pytest.raises(SystemExit, match="Missing: move model: model.safetensors"):
        runner.local_weights(engine, hub)
    engine, hub = fake_install(tmp_path / "second")
    assert runner.local_weights(engine, hub) == hub
    (engine.code / ".git" / "HEAD").write_text("0" * 40)
    with pytest.raises(SystemExit, match="NVIDIA's kimodo code is not the version we tested"):
        runner.local_weights(engine, hub)


def test_a_bad_request_is_refused_before_anything_is_looked_at(installed, tmp_path):
    with pytest.raises(SystemExit, match="from 1 to 10 seconds long"):
        runner.main(["--description", WAVE, "--seconds", "30"], load=lambda *a: pytest.fail("loaded a model"))
    assert not (installed[0].environment / runner.VIEW).exists()


def test_the_models_are_given_links_to_exactly_the_pinned_files(installed, tmp_path):
    engine, hub = installed
    # the real cache has moved on: a newer revision is what it now calls current
    model = hub / "models--nvidia--Kimodo-SOMA-RP-v1.2"
    (model / "snapshots" / ("9" * 40)).mkdir()
    (model / "snapshots" / ("9" * 40) / "model.safetensors").write_text("newer")
    (model / "refs").mkdir()
    (model / "refs" / "main").write_text("9" * 40)
    view = runner.weights_view(engine, hub)
    assert view == engine.environment / "hub"
    for part in engine.parts:
        folder = view / f"models--{part.repo.replace('/', '--')}"
        assert (folder / "refs" / "main").read_text() == part.revision
        assert [p.name for p in (folder / "snapshots").iterdir()] == [part.revision]
        for name in part.needs:
            link = folder / "snapshots" / part.revision / name
            assert link.is_symlink() and link.resolve() == (moves_api.part_folder(part, hub) / name).resolve()
    # the download itself is never written to, and building the view twice changes nothing
    assert (model / "refs" / "main").read_text() == "9" * 40
    before = sorted(str(p) for p in view.rglob("*"))
    assert runner.weights_view(engine, hub) == view and sorted(str(p) for p in view.rglob("*")) == before
    # a link left pointing somewhere else is put right
    stale = view / "models--nvidia--Kimodo-SOMA-RP-v1.2" / "snapshots" / engine.revision / "config.yaml"
    stale.unlink()
    stale.symlink_to(tmp_path / "elsewhere")
    runner.weights_view(engine, hub)
    assert stale.resolve() == (moves_api.part_folder(engine.parts[0], hub) / "config.yaml").resolve()


def test_the_process_is_pinned_offline_and_to_the_view_before_any_model_code(tmp_path):
    environ = {"CHECKPOINT_DIR": "/somewhere", "TEXT_ENCODERS_DIR": "/else", "TEXT_ENCODER_URL": "http://x",
               "HF_HUB_CACHE": "/real/cache", "PATH": "/bin"}
    runner.go_offline(tmp_path / "hub", environ)
    assert environ == {"PATH": "/bin", "HF_HUB_CACHE": str(tmp_path / "hub"), "HF_HUB_OFFLINE": "1",
                       "TRANSFORMERS_OFFLINE": "1", "LOCAL_CACHE": "true", "PYTORCH_ENABLE_MPS_FALLBACK": "1",
                       "TOKENIZERS_PARALLELISM": "false", "HF_HUB_DISABLE_PROGRESS_BARS": "1",
                       "TRANSFORMERS_VERBOSITY": "error"}


# ----------------------------------------------------------------- what the model answered

def test_a_clip_is_taken_as_one_take_of_the_length_asked():
    turns, joints = runner.check_clip(*clip(90), 90)
    assert turns.shape == (90, 77, 3, 3) and joints.shape == (90, 77, 3) and turns.dtype == np.float32
    assert runner.check_clip(*clip(91, takes=None), 90)[0].shape == (91, 77, 3, 3)      # a frame out is fine


@pytest.mark.parametrize("spoil, why", [
    (lambda t, j: (t[:, :, :30], j[:, :, :30]), "wrong shape"),
    (lambda t, j: (t, j[:, :50]), "wrong shape"),
    (lambda t, j: (t[:, :40], j[:, :40]), "40 frames long, not the 90 asked"),
    (lambda t, j: (t, np.where(np.arange(77)[None, None, :, None] == 3, np.inf, j)), "not numbers"),
    (lambda t, j: (t * 1.5, j), "skewed"),
])
def test_a_clip_that_is_not_a_move_is_a_problem_not_a_crash(spoil, why):
    with pytest.raises(runner.MoveProblem, match=why):
        runner.check_clip(*spoil(*clip(90)), 90)


def test_each_step_is_reported_after_it_is_done():
    seen = []
    assert list(runner.steps_reporter(lambda done, total: seen.append((done, total)))(reversed(range(3)))) == [2, 1, 0]
    assert seen == [(1, 3), (2, 3), (3, 3)]


# ----------------------------------------------------------------- the real call, with stand-ins

def test_the_model_is_called_the_way_it_was_measured():
    calls = []

    def model(texts, frames, **options):
        calls.append((texts, frames, options))
        assert list(options["progress_bar"]([4, 3])) == [4, 3]
        turns, joints = clip(frames[0])
        return {"global_rot_mats": turns, "posed_joints": joints}

    seeded, told = [], []
    request = moves_api.clean_request({"description": WAVE, "seconds": 3, "seed": 5, "steps": 60})
    turns, joints = runner.Mover(model, seeded.append).make(request, seed=11,
                                                           progress=lambda done, total: told.append((done, total)))
    (texts, frames, options), = calls
    assert texts == [WAVE] and frames == [90] and seeded == [11] and told == [(1, 2), (2, 2)]
    assert {k: v for k, v in options.items() if k != "progress_bar"} == {
        "constraint_lst": [], "num_denoising_steps": 60, "num_samples": 1, "multi_prompt": True,
        "num_transition_frames": 5, "post_processing": False, "return_numpy": True}
    assert turns.shape == (1, 90, 77, 3, 3) and joints.shape == (1, 90, 77, 3)


def test_progress_reaches_the_loop_even_though_kimodo_does_not_pass_it_on():
    """Kimodo's own call takes `progress_bar` and drops it on the way to `_generate`."""
    class Model:
        def __call__(self, texts, frames, progress_bar=None, **options):
            steps = self._generate(texts, num_denoising_steps=options["num_denoising_steps"])   # no hook passed
            turns, joints = clip(frames[0])
            return {"global_rot_mats": turns, "posed_joints": joints, "steps": steps}

        def _generate(self, texts, num_denoising_steps, progress_bar=list):
            return [step for step in progress_bar(range(num_denoising_steps))]

    model, told = Model(), []
    request = moves_api.clean_request({"description": WAVE, "steps": 10})
    runner.Mover(model, lambda seed: None).make(request, seed=1, progress=lambda done, total: told.append((done, total)))
    assert told == [(n, 10) for n in range(1, 11)]
    assert "_generate" not in vars(model)                    # Kimodo's own loop is put back afterwards
    # ...and put back when the model fails, too
    model.__class__.__call__ = lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("out of memory"))
    with pytest.raises(RuntimeError, match="out of memory"):
        runner.Mover(model, lambda seed: None).make(request, seed=1)
    assert "_generate" not in vars(model)


def test_the_real_kimodo_call_still_takes_these_arguments():
    """Against the clone itself, when it is here: the call above must still fit Kimodo's own."""
    source = ENGINE.code / "kimodo" / "model" / "kimodo_model.py"
    if not source.is_file():
        pytest.skip("the move maker is not installed on this machine")
    text = source.read_text()
    signature = text[text.index("    def __call__("):text.index('        """Generate motion from text prompts')]
    for name in ("prompts", "num_frames", "num_denoising_steps", "multi_prompt", "constraint_lst", "num_samples",
                 "return_numpy", "num_transition_frames", "post_processing", "progress_bar"):
        assert f"        {name}" in signature, name
    loop = text[text.index("    def _generate("):text.index('        """Sample full denoising loop.')]
    assert "        progress_bar=tqdm," in loop and "for i in progress_bar(indices):" in text


# ----------------------------------------------------------------- a whole run

def test_a_run_saves_each_try_into_your_moves_with_its_record(installed, tmp_path, capsys):
    engine, _ = installed
    out, mover, loaded = tmp_path / "library", FakeMover(), []

    def load(engine, device):
        loaded.append((engine.id, device, dict(HF_HUB_OFFLINE=runner.os.environ.get("HF_HUB_OFFLINE"),
                                               HF_HUB_CACHE=runner.os.environ.get("HF_HUB_CACHE"))))
        return mover

    code = runner.main(["--description", WAVE, "--seconds", "3", "--tries", "2", "--seed", "40", "--repeats",
                        "--out", str(out), "--tool", "studio: Describe a move"], load=load, metal=lambda: True)
    assert code == 0
    # the gate passed and the process was pinned before the loader ran
    assert loaded == [("kimodo", "mps", {"HF_HUB_OFFLINE": "1", "HF_HUB_CACHE": str(engine.environment / "hub")})]
    assert mover.asked == [(WAVE, 90, 100, 40), (WAVE, 90, 100, 41)]
    told = events(capsys)
    assert [e["event"] for e in told] == ["loading", "step", "step", "step", "move", "step", "step", "step", "move",
                                          "done"]
    assert told[0] == {"event": "loading", "engine": "kimodo", "device": "mps"}
    assert told[1] == {"event": "step", "number": 1, "step": 1, "total": 3}
    first, second = (e for e in told if e["event"] == "move")
    assert first["label"] == "Waves hello with the right hand" and second["label"] == "Waves hello with the right hand 2"
    assert (first["seed"], second["seed"]) == (40, 41) and first["frames"] == 90 and first["seconds"] == 3.0
    assert first["checked"] is True and "NVIDIA Open Model License" in first["licence"]
    assert told[-1] == {"event": "done", "moves": 2, "out": str(out)}

    listed = moves.list_moves(out)
    assert {m["id"] for m in listed} == {first["id"], second["id"]}
    assert all(m["list"] == "yours" and m["checked"] is True and m["loop"] is True and m["in_place"] is False
               and m["source"] == "made here" for m in listed)
    record = moves.read_move(out, first["id"])
    assert record["kind"] == "move" and record["source"] == "made here" and record["seed"] == 40
    assert record["description"] == WAVE and record["tool"] == "studio: Describe a move"
    assert record["engine"] == {"label": engine.label, "route": engine.route, "repo": engine.repo,
                                "revision": engine.revision, "code_commit": engine.code_commit}
    assert record["licences"] == [moves_api.move_licence(engine)]
    assert [p["part"] for p in record["parts"]] == ["move model", "text reader (Meta Llama 3)", "reader add-on 1",
                                                    "reader add-on 2", "code"]
    assert record["making"] == {"engine": "kimodo", "device": "mps", "steps": 100, "seconds_asked": 3.0,
                                "batch_seed": 40, "try": 1, "of": 2, "foot_slide_fixer": False}
    assert record["made_from"] == "words only" and record["made_with"]["name"] == "AssetFurnace"
    # the clip is the one the record describes, and Animate can play it
    play = moves.move_to_play(out, first["id"])
    assert hashlib.sha256(play["clip"].read_bytes()).hexdigest() == record["clip_sha256"]
    assert play["license"]["classification"] == "commercial-conditional"
    with np.load(play["clip"]) as packed:
        assert packed["quats"].shape == (90, 77, 4) and float(packed["fps"]) == 30.0


def test_a_new_move_never_takes_the_name_of_one_you_have(installed, tmp_path, capsys):
    out = tmp_path / "library"
    for _ in range(2):
        assert runner.main(["--description", WAVE, "--name", "Wave", "--out", str(out)],
                           load=lambda engine, device: FakeMover(), metal=lambda: True) == 0
    labels = sorted(m["label"] for m in moves.list_moves(out))
    assert labels == ["Wave", "Wave 2"]


def test_a_try_that_is_not_a_move_is_said_and_the_rest_still_get_made(installed, tmp_path, capsys):
    out = tmp_path / "library"
    code = runner.main(["--description", WAVE, "--tries", "3", "--seed", "1", "--out", str(out)],
                       load=lambda engine, device: FakeMover(bad={2}), metal=lambda: True)
    assert code == 0
    told = events(capsys)
    problem, = (e for e in told if e["event"] == "problem")
    assert problem == {"event": "problem", "number": 2, "error": "Try 2: it came out with values that are not "
                                                                 "numbers, so it was dropped."}
    assert [e["number"] for e in told if e["event"] == "move"] == [1, 3] and told[-1]["moves"] == 2
    assert len(moves.list_moves(out)) == 2 and not list(out.glob(".making-*"))


def test_when_no_try_is_a_move_it_says_so_and_fails(installed, tmp_path, capsys):
    out = tmp_path / "library"
    code = runner.main(["--description", WAVE, "--out", str(out)],
                       load=lambda engine, device: FakeMover(bad={1}), metal=lambda: True)
    assert code == 1 and "No try came out as a move" in capsys.readouterr().out
    assert moves.list_moves(out) == []


def test_without_metal_it_runs_on_the_processor_and_says_so(installed, tmp_path, capsys):
    out, loaded = tmp_path / "library", []

    def load(engine, device):
        loaded.append(device)
        return FakeMover()

    assert runner.main(["--description", WAVE, "--out", str(out)], load=load, metal=lambda: False) == 0
    told = events(capsys)
    assert told[0]["event"] == "note" and "Metal" in told[0]["note"] and "slower" in told[0]["note"]
    assert told[1] == {"event": "loading", "engine": "kimodo", "device": "cpu"} and loaded == ["cpu"]
    record = moves.read_move(out, next(e["id"] for e in told if e["event"] == "move"))
    assert "on the processor" in record["engine"]["route"] and record["making"]["device"] == "cpu"
    # asked for by name, the processor is not news
    assert runner.main(["--description", WAVE, "--out", str(out), "--device", "cpu"], load=load,
                       metal=lambda: True) == 0
    assert events(capsys)[0]["event"] == "loading" and loaded == ["cpu", "cpu"]
