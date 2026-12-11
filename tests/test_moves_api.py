"""Tests for viewer/moves_api.py: the move maker's facts, limits, names and records. No model.

Everything here is the real module, imported. The weights it looks for are folders built in a
temp directory, shaped like the Hugging Face cache.
"""

from __future__ import annotations

import dataclasses
import json
import sys
import textwrap
import threading
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "viewer"), str(REPO / "scripts")]

import autorig_api
import moves_api as api

from image_to_3dlab import moves
from image_to_3dlab.provenance import LICENSES

ENGINE = api.KIMODO
WAVE = "a person waves hello with the right hand"


def fake_install(tmp_path: Path, *, skip: str | None = None) -> tuple[api.MoveEngine, Path]:
    """A move maker that looks installed: a venv, a clone at the pinned commit, every weight."""
    engine = dataclasses.replace(ENGINE, environment=tmp_path / "moves")
    engine.python.parent.mkdir(parents=True)
    engine.python.write_text("")
    (engine.code / "kimodo" / "model").mkdir(parents=True)
    (engine.code / "kimodo" / "model" / "load_model.py").write_text("")
    (engine.code / ".git").mkdir()
    (engine.code / ".git" / "HEAD").write_text(engine.code_commit + "\n")
    hub = tmp_path / "hub"
    for part in engine.parts:
        for name in part.needs:
            if name == skip:
                continue
            target = api.part_folder(part, hub) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x")
    return engine, hub


# ----------------------------------------------------------------- the engine, as documented

def test_the_engine_is_what_we_ran():
    assert ENGINE.repo == "nvidia/Kimodo-SOMA-RP-v1.2" and len(ENGINE.revision) == 40
    assert ENGINE.model_name == "Kimodo-SOMA-RP-v1.2" and ENGINE.fps == moves.FPS == 30
    assert ENGINE.code_repo == "https://github.com/nv-tlabs/kimodo" and len(ENGINE.code_commit) == 40
    assert (ENGINE.min_seconds, ENGINE.max_seconds, ENGINE.default_seconds) == (1.0, 10.0, 4.0)
    assert ENGINE.environment == REPO / "vendor" / "moves" and ENGINE.code == REPO / "vendor" / "moves" / "kimodo"
    assert ENGINE.python == REPO / "vendor" / "moves" / ".venv" / "bin" / "python" or sys.platform == "win32"
    assert "Metal" in ENGINE.route and ENGINE.setup_id == "move-maker"


def test_the_parts_are_the_four_downloads_and_add_up_to_the_size_said():
    assert [part.label for part in ENGINE.parts] == ["move model", "text reader (Meta Llama 3)",
                                                     "reader add-on 1", "reader add-on 2"]
    assert [part.gated for part in ENGINE.parts] == [False, True, False, False]
    assert all(len(part.revision) == 40 and part.needs for part in ENGINE.parts)
    assert [f"{part.gb:.2f}" for part in ENGINE.parts] == ["1.13", "16.06", "0.18", "0.17"]
    assert f"{sum(part.size for part in ENGINE.parts) / 1e9:.1f} GB" == ENGINE.size == "17.5 GB"
    # every model the reviewed licence profile names is one of the downloads, and the other way round
    assert set(LICENSES[ENGINE.licence_key].models) == {part.repo for part in ENGINE.parts}
    # the licence texts travel with the weights
    assert "LICENSE" in ENGINE.parts[0].needs and {"LICENSE", "USE_POLICY.md"} <= set(ENGINE.parts[1].needs)
    # nothing from Meta's `original/` folder (the same weights again, 16 GB)
    assert not any(name.startswith("original/") for name in ENGINE.parts[1].needs)


def test_each_part_keeps_the_class_it_would_have_alone_and_the_strictest_one_wins():
    classes = {part.label: part.classification for part in ENGINE.parts}
    assert classes == {"move model": "commercial-clear", "text reader (Meta Llama 3)": "commercial-conditional",
                       "reader add-on 1": "commercial-clear", "reader add-on 2": "commercial-clear"}
    assert ENGINE.licence.classification == "commercial-conditional"


# ----------------------------------------------------------------- what is on disk

def test_nothing_is_missing_from_a_whole_install(tmp_path):
    engine, hub = fake_install(tmp_path)
    assert api.missing(engine, hub) == [] and api.is_installed(engine, hub)
    api.check_ready(engine, hub)


def test_each_missing_thing_is_named_in_plain_words(tmp_path):
    engine = dataclasses.replace(ENGINE, environment=tmp_path / "none")
    absent = api.missing(engine, tmp_path / "hub")
    assert absent == ["its own Python environment", "NVIDIA's kimodo code", "the move model (1.13 GB)",
                      "the text reader (Meta Llama 3) (16.06 GB)", "the reader add-on 1 (0.18 GB)",
                      "the reader add-on 2 (0.17 GB)"]
    with pytest.raises(api.MissingMoveMaker, match=r"not set up yet.*Open Setup to download it \(17.5 GB in all\)") as told:
        api.check_ready(engine, tmp_path / "hub")
    assert told.value.missing == absent


def test_a_half_finished_download_names_the_file(tmp_path):
    engine, hub = fake_install(tmp_path, skip="model-00003-of-00004.safetensors")
    assert api.missing(engine, hub) == ["text reader (Meta Llama 3): model-00003-of-00004.safetensors"]


def test_only_the_pinned_revision_counts(tmp_path):
    engine, hub = fake_install(tmp_path)
    part = engine.parts[0]
    api.part_folder(part, hub).rename(api.part_folder(part, hub).with_name("f" * 40))
    assert api.missing(engine, hub) == ["the move model (1.13 GB)"]


def test_code_at_another_commit_is_not_the_code_we_tested(tmp_path):
    engine, hub = fake_install(tmp_path)
    (engine.code / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    assert api.missing(engine, hub) == ["NVIDIA's kimodo code is not the version we tested"]   # no such ref
    (engine.code / ".git" / "packed-refs").write_text(f"# pack-refs\n{engine.code_commit} refs/heads/main\n")
    assert api.clone_commit(engine.code) == engine.code_commit and api.missing(engine, hub) == []
    (engine.code / ".git" / "refs" / "heads").mkdir(parents=True)
    (engine.code / ".git" / "refs" / "heads" / "main").write_text("0" * 40 + "\n")            # a loose ref wins
    assert api.missing(engine, hub) == ["NVIDIA's kimodo code is not the version we tested"]
    assert api.clone_commit(tmp_path / "not-a-clone") is None


# ----------------------------------------------------------------- what was asked

def test_a_plain_request_gets_the_defaults():
    request = api.clean_request({"description": f"  {WAVE}  "})
    assert request["prompt"] == WAVE and request["kind"] == "move" and request["engine"] == "kimodo"
    assert request["seconds"] == 4.0 and request["frames"] == 120 and request["steps"] == 100
    assert request["tries"] == 1 and request["repeats"] is False and request["in_place"] is False
    assert request["label"] == "Waves hello with the right hand"
    assert 0 <= request["seed"] <= ENGINE.max_seed


def test_what_was_asked_is_kept_as_asked():
    request = api.clean_request({"prompt": WAVE, "seconds": "3.26", "tries": 3, "seed": 7, "steps": 50,
                                 "repeats": True, "in_place": True, "name": "  Big   wave "})
    assert (request["seconds"], request["frames"], request["tries"], request["seed"], request["steps"]) \
        == (3.3, 99, 3, 7, 50)
    assert request["repeats"] is True and request["in_place"] is True and request["label"] == "Big wave"


@pytest.mark.parametrize("raw, why", [
    ("walk", "expected a description"),
    ({"description": "   "}, "describe the move first"),
    ({"description": "x" * 301}, "longer than 300 characters"),
    ({"description": WAVE, "seconds": 0.5}, "from 1 to 10 seconds long"),
    ({"description": WAVE, "seconds": 10.5}, "from 1 to 10 seconds long"),
    ({"description": WAVE, "seconds": float("nan")}, "from 1 to 10 seconds long"),
    ({"description": WAVE, "seconds": "long"}, "the length must be a number"),
    ({"description": WAVE, "seconds": True}, "the length must be a number"),
    ({"description": WAVE, "tries": 0}, "between 1 and 4 tries"),
    ({"description": WAVE, "tries": 5}, "between 1 and 4 tries"),
    ({"description": WAVE, "tries": 1.5}, "how many tries must be a whole number"),
    ({"description": WAVE, "steps": 5}, "between 10 and 200"),
    ({"description": WAVE, "steps": 500}, "between 10 and 200"),
    ({"description": WAVE, "seed": -1}, "the seed must be between 0 and"),
    ({"description": WAVE, "seed": 2**31}, "the seed must be between 0 and"),
    ({"description": WAVE, "repeats": "yes"}, "repeats is on or off"),
    ({"description": WAVE, "in_place": 1}, "in place is on or off"),
])
def test_a_request_outside_the_limits_is_refused_with_the_limit_named(raw, why):
    with pytest.raises(ValueError, match=why):
        api.clean_request(raw)


def test_no_engine_is_made_up():
    assert api.pick_engine() is ENGINE and api.pick_engine("kimodo") is ENGINE
    with pytest.raises(ValueError, match="no move engine 'mixamo'"):
        api.pick_engine("mixamo")


@pytest.mark.parametrize("seconds, frames", [(1.0, 30), (3.0, 90), (3.3, 99), (4.0, 120), (10.0, 300)])
def test_a_length_is_whole_frames_at_thirty_a_second(seconds, frames):
    assert api.frames_for(seconds) == frames
    assert frames >= moves.MIN_FRAMES and frames <= moves.MAX_SECONDS * moves.FPS       # the library takes it


@pytest.mark.parametrize("description, label", [
    (WAVE, "Waves hello with the right hand"),
    ("A person jumps up and lands.", "Jumps up and lands"),
    ("the character swings a sword with both hands and then steps back", "Swings a sword with both hands"),
    ("sneaking", "Sneaking"),
    ("a person", "A person"),
    ("supercalifragilisticexpialidociousandthensome", "Supercalifragilisticexpialidocio"),
])
def test_a_move_is_named_after_its_description(description, label):
    assert api.label_from(description) == label
    assert len(label) <= api.LABEL_WORDS


def test_tries_get_names_nothing_else_has():
    assert api.try_labels("Wave", 1) == ["Wave"]
    assert api.try_labels("Wave", 3) == ["Wave", "Wave 2", "Wave 3"]
    assert api.try_labels("Wave", 2, taken={"wave", "wave-3"}) == ["Wave 2", "Wave 4"]
    long = api.try_labels("A very long name for a move that goes on and on", 2, taken={"other"})
    slugs = [moves.safe_name(name) for name in long]
    assert len(set(slugs)) == 2 and all(len(slug) <= moves.MAX_NAME for slug in slugs)
    assert long[1].endswith(" 2")
    assert api.try_labels("", 1) == ["Move"]
    assert [api.try_seed(40, number) for number in (1, 2, 3)] == [40, 41, 42]


# ----------------------------------------------------------------- where it runs

def test_metal_when_the_mac_has_it_and_the_processor_with_a_plain_word_when_not():
    assert api.pick_device(True) == ("mps", None) and api.pick_device(True, "mps") == ("mps", None)
    assert api.pick_device(True, "cpu") == ("cpu", None) and api.pick_device(False, "cpu") == ("cpu", None)
    for asked in (None, "auto", "mps"):
        device, note = api.pick_device(False, asked)
        assert device == "cpu" and "Metal" in note and "slower" in note and "processor" in note
    with pytest.raises(ValueError, match="auto, mps, cpu"):
        api.pick_device(True, "cuda")
    assert "on Metal" in api.route_on(ENGINE, "mps") and "on the processor" in api.route_on(ENGINE, "cpu")


# ----------------------------------------------------------------- the record

def test_a_made_move_carries_one_reviewed_licence_and_is_never_not_checked():
    licence = api.move_licence()
    profile = LICENSES["kimodo-soma-rp"]
    assert licence == {"name": profile.license_name, "url": profile.license_url,
                       "classification": "commercial-conditional", "conditions": list(profile.conditions)}
    combined = moves.combined_licence([licence])            # what the picker and Animate read
    assert combined["classification"] == "commercial-conditional" and combined.get("verified") is not False


def test_every_part_is_recorded_with_its_own_licence():
    parts = api.parts_used()
    assert [p["part"] for p in parts] == ["move model", "text reader (Meta Llama 3)", "reader add-on 1",
                                          "reader add-on 2", "code"]
    assert [p["licence"] for p in parts] == ["NVIDIA Open Model License", "Meta Llama 3 Community License",
                                             "MIT", "MIT", "Apache-2.0 (the LLM2Vec code inside it is MIT)"]
    assert all(p["model"] and len(p["revision"]) == 40 and p["licence_url"].startswith("https://") for p in parts)
    assert parts[-1]["model"] == ENGINE.code_repo and parts[-1]["revision"] == ENGINE.code_commit
    assert parts[1]["classification"] == "commercial-conditional"


def test_the_engine_block_names_what_really_ran_it():
    block = api.engine_block(ENGINE, "cpu")
    assert block == {"label": ENGINE.label, "route": "PyTorch on the processor, through NVIDIA's own kimodo code",
                     "repo": ENGINE.repo, "revision": ENGINE.revision, "code_commit": ENGINE.code_commit}
    assert moves.clean_engine(block) == block                # the five facts the library keeps
    request = api.clean_request({"description": WAVE, "seed": 9, "tries": 2})
    extra = api.record_extra(ENGINE, request, 2, "mps", elapsed=4.26)
    assert extra["made_from"] == "words only" and extra["elapsed_seconds"] == 4.3
    assert extra["making"] == {"engine": "kimodo", "device": "mps", "steps": 100, "seconds_asked": 4.0,
                               "batch_seed": 9, "try": 2, "of": 2, "foot_slide_fixer": False}
    assert "made_with" not in extra                          # that name is the app's own stamp on every record
    assert extra["parts"] == api.parts_used()


# ----------------------------------------------------------------- the studio

def test_the_form_is_told_its_limits_its_words_and_whether_the_engine_is_here(monkeypatch):
    monkeypatch.setattr(api, "missing", lambda engine=ENGINE, hub=None: [])
    told = api.defaults_payload()
    assert told["installed"] is True and told["name"] == "Move maker" and told["setup_id"] == "move-maker"
    assert told["download_size"] == "17.5 GB"
    assert told["limits"] == {"min_seconds": 1.0, "max_seconds": 10.0, "default_seconds": 4.0, "max_prompt": 300,
                              "tries": 1, "max_tries": 4, "steps": 100, "min_steps": 10, "max_steps": 200}
    assert told["repeats"] == {"default": False, "label": "Repeats",
                               "hint": "Loops round and round, like a walk. Leave off for a one-off like a jump."}
    assert told["in_place"]["label"] == "In place" and "on the spot" in told["in_place"]["hint"]
    assert [(p["label"], p["gb"], p["gated"]) for p in told["parts"]] == [
        ("move model", 1.13, False), ("text reader (Meta Llama 3)", 16.06, True),
        ("reader add-on 1", 0.18, False), ("reader add-on 2", 0.17, False)]
    assert told["license"]["classification"] == "commercial-conditional"


def test_a_missing_engine_is_said_with_its_sizes_and_points_at_setup(monkeypatch):
    monkeypatch.setattr(api, "missing", lambda engine=ENGINE, hub=None: ["the move model (1.13 GB)"])
    told = api.defaults_payload()
    assert told["installed"] is False and told["missing"] == ["the move model (1.13 GB)"]
    words = told["not_installed"]
    assert "not installed" in words and "Setup" in words and "17.5 GB" in words
    assert "Meta Llama 3, 16.1 GB" in words and "Hugging Face" in words


# ----------------------------------------------------------------- the job

def manager_in(tmp_path: Path) -> autorig_api.AnimateJobManager:
    return autorig_api.AnimateJobManager(tmp_path / "output" / "animate", activity_root=tmp_path / "output")


def runner_that_prints(tmp_path: Path, lines: list[str], code: int = 0, wait: bool = False) -> list[str]:
    """A command that stands in for the runner: prints these lines, then ends (or waits to be stopped)."""
    script = tmp_path / "stand_in.py"
    script.write_text(textwrap.dedent(f"""
        import sys, time
        for line in {lines!r}:
            print(line, flush=True)
        {"time.sleep(60)" if wait else ""}
        sys.exit({code})
    """))
    return [sys.executable, str(script)]


def test_the_command_runs_the_runner_in_the_engines_own_environment(tmp_path):
    request = api.clean_request({"description": WAVE, "seconds": 3, "tries": 2, "seed": 7, "repeats": True})
    command = api.build_command(request, tmp_path / "moves")
    assert command[0] == str(ENGINE.python) and command[1] == str(REPO / "scripts" / "moves_generate.py")
    assert command[2:] == ["--engine", "kimodo", "--description", WAVE, "--seconds", "3.0", "--tries", "2",
                           "--seed", "7", "--steps", "100", "--name", "Waves hello with the right hand",
                           "--out", str(tmp_path / "moves"), "--tool", "studio: Describe a move", "--repeats"]
    stays = api.build_command({**request, "repeats": False, "in_place": True}, tmp_path, tool=api.AGENT_TOOL)
    assert stays[-3:] == ["--tool", "agent: make_move", "--in-place"]


def test_the_runner_itself_takes_every_argument_the_command_passes(tmp_path, monkeypatch):
    """The real runner, parsing the real command: a flag one side renamed fails here, not minutes in."""
    import moves_generate

    request = api.clean_request({"description": WAVE, "seconds": 3, "tries": 2, "seed": 7, "repeats": True,
                                 "in_place": True, "steps": 40, "name": "Big wave"})
    seen = {}

    def stop_here(raw, engine):
        seen.update(raw)
        raise ValueError("stop here")

    monkeypatch.setattr(moves_generate.moves_api, "clean_request", stop_here)
    with pytest.raises(SystemExit, match="stop here"):
        moves_generate.main(api.build_command(request, tmp_path)[2:])
    assert seen == {"description": WAVE, "seconds": 3.0, "tries": 2, "seed": 7, "repeats": True, "in_place": True,
                    "steps": 40, "name": "Big wave"}


def test_only_the_runners_own_lines_are_events():
    assert api.read_event('{"event":"step","number":1,"step":3,"total":100}') == {"event": "step", "number": 1,
                                                                                  "step": 3, "total": 100}
    for chatter in ("Loading weights", "{not json", '{"no":"event"}', "[1, 2]", ""):
        assert api.read_event(chatter) is None


def test_progress_reads_as_how_far_along_and_what_is_happening():
    assert api.progress_of({"event": "loading"}, 1) == {"phase": "loading", "overall_pct": 2,
                                                        "message": "Loading the move maker"}
    assert api.progress_of({"event": "note", "note": api.NO_METAL}, 1)["message"] == api.NO_METAL
    one = api.progress_of({"event": "step", "number": 1, "step": 50, "total": 100}, 1)
    assert one == {"phase": "making", "overall_pct": 54.5, "message": "Making the move"}
    second = api.progress_of({"event": "step", "number": 2, "step": 100, "total": 100}, 2)
    assert second == {"phase": "making", "overall_pct": 99.0, "message": "Making try 2 of 2"}
    saved = api.progress_of({"event": "move", "number": 1, "label": "Wave"}, 2)
    assert saved == {"phase": "saved", "overall_pct": 54.5, "message": "Saved: Wave"}
    assert api.progress_of({"event": "problem", "number": 2, "error": "Try 2: dropped."}, 2) \
        == {"phase": "problem", "message": "Try 2: dropped."}
    assert api.progress_of({"event": "done", "moves": 2}, 2) is None
    assert api.made_words([{"label": "Wave"}]) == 'Made "Wave". It is in Your moves.'
    assert api.made_words([{}, {}]) == "Made 2 moves. They are in Your moves."


def test_a_job_is_an_animate_job_so_only_one_heavy_thing_runs(tmp_path):
    manager = manager_in(tmp_path)
    job = api.create_job({"description": WAVE, "seed": 3}, manager=manager, by_agent=True)
    assert job.kind == "make-move" and manager.busy() and manager.get(job.id) is job
    assert job.directory == tmp_path / "output" / "moves" / ".jobs" / job.id and job.directory.is_dir()
    (command, cwd), = job.commands
    assert cwd == REPO and command[-2:] == ["--tool", "agent: make_move"]
    assert command[command.index("--out") + 1] == str(tmp_path / "output" / "moves")
    told = api.status_payload(job)
    assert told["status"] == "queued" and told["kind"] == "make-move" and told["moves"] == []
    assert told["description"] == WAVE and told["seed"] == 3 and told["tries"] == 1
    with pytest.raises(RuntimeError, match="already running"):
        api.create_job({"description": WAVE}, manager=manager)
    with pytest.raises(RuntimeError, match="already running"):          # ...and a rig or a retarget waits too
        manager.create_rig("knight.glb", b"glb", None, "uploaded")
    with pytest.raises(ValueError, match="describe the move first"):
        api.create_job({}, manager=manager)
    # a job's folder is never listed as a move
    assert moves.list_moves(tmp_path / "output" / "moves") == []


def test_a_job_passes_on_progress_and_each_move_as_it_lands(tmp_path):
    manager = manager_in(tmp_path)
    job = api.create_job({"description": WAVE, "tries": 2, "seed": 3}, manager=manager)
    move = {"event": "move", "number": 1, "seed": 3, "id": "wave__20261211-120000", "label": "Wave", "seconds": 4.0,
            "frames": 120, "licence": "NVIDIA", "checked": True, "took": 4.1}
    lines = ['{"event":"loading","engine":"kimodo","device":"mps"}', "some library chatter",
             '{"event":"step","number":1,"step":100,"total":100}', json.dumps(move),
             json.dumps({**move, "number": 2, "seed": 4, "id": "wave-2__20261211-120005", "label": "Wave 2"}),
             '{"event":"done","moves":2}']
    api.run_job(job, manager, runner_that_prints(tmp_path, lines))
    assert job.status == "done" and not manager.busy()
    assert [m["id"] for m in job.moves] == ["wave__20261211-120000", "wave-2__20261211-120005"]
    phases = [event["phase"] for event in job.events]
    assert phases == ["queued", "loading", "making", "saved", "saved", "done"]
    done = job.events[-1]
    assert done["overall_pct"] == 100 and done["message"] == "Made 2 moves. They are in Your moves."
    assert [m["label"] for m in done["moves"]] == ["Wave", "Wave 2"] and done["kind"] == "make-move"
    told = api.status_payload(job)
    assert told["status"] == "done" and told["last_event"] is done and len(told["moves"]) == 2
    assert "some library chatter" in told["log_tail"] and '"event"' not in told["log_tail"]
    assert not (job.directory / "pid").exists()
    # the next job clears this one's folder
    after = api.create_job({"description": WAVE}, manager=manager)
    assert not job.directory.exists() and after.directory.is_dir()


def test_a_job_that_made_nothing_ends_with_the_runners_own_reason(tmp_path):
    manager = manager_in(tmp_path)
    job = api.create_job({"description": WAVE}, manager=manager)
    lines = ['{"event":"loading"}', '{"event":"problem","number":1,"error":"Try 1: it came out the wrong shape."}',
             "No try came out as a move. Try other words, or another length."]
    api.run_job(job, manager, runner_that_prints(tmp_path, lines, code=1))
    assert job.status == "error" and not manager.busy()
    assert job.events[-1]["phase"] == "error" and job.events[-1]["message"] == "Try 1: it came out the wrong shape."
    crashed = api.create_job({"description": WAVE}, manager=manager)
    api.run_job(crashed, manager, runner_that_prints(tmp_path, ["Traceback", "RuntimeError: MPS backend out of memory"],
                                                    code=1))
    assert crashed.events[-1]["message"] == "RuntimeError: MPS backend out of memory"
    assert "Traceback" in crashed.events[-1]["log_tail"]


def test_a_missing_engine_ends_the_job_pointing_at_setup_and_starts_nothing(tmp_path, monkeypatch):
    manager = manager_in(tmp_path)
    engine = dataclasses.replace(ENGINE, environment=tmp_path / "none")
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    job = api.create_job({"description": WAVE}, engine, manager=manager)
    api.run_job(job, manager)
    assert job.status == "error" and job.process is None and not manager.busy()
    last = job.events[-1]
    assert last["needs_setup"] is True and last["setup_id"] == "move-maker" and "17.5 GB" in last["message"]


def test_a_job_can_be_cancelled_and_keeps_what_it_made(tmp_path):
    manager = manager_in(tmp_path)
    job = api.create_job({"description": WAVE, "tries": 2}, manager=manager)
    move = {"event": "move", "number": 1, "id": "wave__20261211-120000", "label": "Wave"}
    worker = threading.Thread(target=api.run_job,
                              args=(job, manager, runner_that_prints(tmp_path, [json.dumps(move)], wait=True)))
    worker.start()
    for _ in range(500):
        if job.moves:
            break
        threading.Event().wait(0.01)
    autorig_api.cancel_job(job)
    worker.join(timeout=20)
    assert not worker.is_alive() and job.status == "cancelled" and not manager.busy()
    assert job.events[-1]["message"] == "Cancelled" and [m["id"] for m in job.events[-1]["moves"]] == [move["id"]]
