"""viewer/actionmesh_api.py: Copy a video. The limits, the early refusals, the estimate, the job
and the record, with a stand-in for the engine (tests/copy_video_stand_in.py): no weights."""

from __future__ import annotations

import dataclasses
import json
import sys
import threading
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer")]

import actionmesh_api as api
import autorig_api
import copy_video_stand_in
from glb_fixtures import copied_video_glb, plain_model_glb
from video_fixtures import (
    ORANGE,
    PALE,
    blob_video,
    bright_cut,
    colour_finder,
    drawn_joints,
    hands_video,
    two_people_video,
)

from image_to_3dlab import provenance, video_frames
from image_to_3dlab.glb_turn import parse_glb

ENGINE = api.ACTIONMESH


def studio_in(tmp_path, *, model=None, seconds=3.0, record=True, **video):
    """An output folder with one finished model (and its licence record) and one uploaded video."""
    output = tmp_path / "output"
    finished = output / "finish" / "knight__finish__20261230-100000"
    finished.mkdir(parents=True)
    glb = finished / "knight_20k.glb"
    glb.write_bytes(model if model is not None else plain_model_glb(required=("EXT_texture_webp",)))
    if record:
        glb.with_suffix(".provenance.json").write_text(json.dumps({
            "license": {"name": "MIT (Pixal3D)", "conditions": ["Pixal3D code and flow weights are MIT licensed."]},
            "output": {"classification": "commercial-clear"}}))
    (output / api.VIDEO_FOLDER).mkdir(parents=True)
    (two_people_video if video.pop("two", False) else blob_video)(
        output / api.VIDEO_FOLDER / "Kangaroo hop__1a2b3c4d.mp4", seconds=seconds, **video)
    manager = autorig_api.AnimateJobManager(output / "animate", activity_root=output)
    ask = {"model": "finish/knight__finish__20261230-100000/knight_20k.glb",
           "video": f"{api.VIDEO_FOLDER}/Kangaroo hop__1a2b3c4d.mp4"}
    return output, manager, ask


# ----------------------------------------------------------------------------- the engine

def test_the_engine_is_pinned_and_named_by_what_it_does():
    assert api.NAME == "Copy a video" and api.ENGINE_NAME == "ActionMesh V2"
    assert ENGINE.setup_id == "copy-video" and ENGINE.licence_key == "actionmesh-v2"
    assert ENGINE.licence.classification == "research-only"
    assert ENGINE.environment == REPO / "vendor" / "actionmesh" and ENGINE.python.parts[-3:-1] != ()
    assert ENGINE.code == REPO / "vendor" / "actionmesh" / "mlx-actionmesh-v2"
    assert len(ENGINE.code_commit) == 40 and len(ENGINE.upstream_commit) == 40 and len(ENGINE.revision) == 40
    assert "MLX on Metal" in ENGINE.route
    assert (ENGINE.fps, ENGINE.min_frames, ENGINE.window, ENGINE.steps) == (12.0, 16, 16, 15)
    assert (ENGINE.min_seconds, ENGINE.max_seconds, ENGINE.default_seconds) == (1.5, 10.0, 4.0)
    assert video_frames.frame_count(ENGINE.min_seconds, ENGINE.fps) >= ENGINE.min_frames


def test_only_what_animating_a_mesh_loads_is_listed_and_the_size_adds_up():
    needs = [name for part in ENGINE.parts for name in part.needs]
    assert len(needs) == len(set(needs)) == 12
    assert not any("gaussians" in name or "coupler/" in name.replace("decoupler/", "") for name in needs)
    total = sum(part.size for part in ENGINE.parts)
    assert total == 5_346_497_184 and ENGINE.size == f"{total / 1e9:.2f} GB"
    assert [part.classification for part in ENGINE.parts] == ["research-only", "commercial-clear", "commercial-clear"]
    assert {part.repo for part in ENGINE.parts} == {"vanch007/ActionMeshV2-MLX-bf16"}
    assert all(part.repo in ENGINE.licence.models for part in ENGINE.parts) and not any(p.gated for p in ENGINE.parts)


def test_missing_says_what_is_absent_and_downloads_nothing(tmp_path, monkeypatch):
    engine = dataclasses.replace(ENGINE, environment=tmp_path / "none")
    absent = api.missing(engine, hub=tmp_path / "hub")
    assert absent[0] == "its own Python environment" and "the code that runs it (mlx-actionmesh-v2)" in absent
    assert "the motion model (ActionMesh V2) (4.25 GB)" in absent and len(absent) == 5
    with pytest.raises(api.MissingEngine, match=r"Copy a video is not set up yet.*Open Setup to download it \(5.35 GB"):
        api.check_ready(engine, hub=tmp_path / "hub")
    folder = api.weights_folder(engine, tmp_path / "hub")
    assert folder.parts[-3:] == ("models--vanch007--ActionMeshV2-MLX-bf16", "snapshots", ENGINE.revision)
    (engine.package).mkdir(parents=True)
    (engine.package / "pipeline.py").write_text("")
    assert api.code_missing(engine) == ["the code that runs it is not the version we tested"]
    (engine.code / ".git").mkdir()
    (engine.code / ".git" / "HEAD").write_text(ENGINE.code_commit)
    assert api.code_missing(engine) == []


# ----------------------------------------------------------------------------- limits and words

def test_a_request_outside_the_limits_is_refused_never_clipped():
    ask = {"model": "finish/a/b.glb", "video": "videos/uploads/a.mp4"}
    clean = api.clean_request({**ask, "start": "1.5", "seconds": 4, "seed": 7})
    assert (clean["start"], clean["seconds"], clean["seed"]) == (1.5, 4.0, 7)
    assert api.clean_request(ask)["seconds"] is None and 0 <= api.clean_request(ask)["seed"] <= ENGINE.max_seed
    for bad, words in (({"seconds": 1.4}, "copies from 1.5 to 10 seconds"), ({"seconds": 10.1}, "copies from 1.5 to 10"),
                       ({"seconds": "long"}, "the length must be a number"), ({"start": -1}, "the start is how many"),
                       ({"seed": -1}, "the seed must be between"), ({"seed": 1.5}, "whole number"),
                       ({"seconds": True}, "must be a number"), ({"seconds": float("nan")}, "must be a number"),
                       ({"model": "../x.glb"}, "pick the 3D model"), ({"model": "a.fbx"}, "pick the 3D model"),
                       ({"model": ""}, "pick the 3D model"), ({"video": "/etc/passwd"}, "pick a video"),
                       ({"video": "a.gif"}, "pick a video"), ({"video": ".hidden/a.mp4"}, "pick a video"),
                       ({"video": "a\\b.mp4"}, "pick a video")):
        with pytest.raises(ValueError, match=words):
            api.clean_request({**ask, **bad})
    with pytest.raises(ValueError, match="send the model and the video"):
        api.clean_request("a string")


def test_the_part_follows_the_video_and_a_part_that_does_not_fit_says_how_long_the_video_is():
    ask = api.clean_request({"model": "a.glb", "video": "a.mp4"})
    long, short, tiny = {"seconds": 30.0}, {"seconds": 2.34}, {"seconds": 1.2}
    assert api.fit_part(ask, long)["seconds"] == 4.0 and api.fit_part(ask, long)["frames"] == 49
    assert api.fit_part(ask, short)["seconds"] == 2.3           # what is there, never rounded up past the end
    with pytest.raises(video_frames.VideoProblem, match=r"The video is 1\.2 s long, so from 0 s there is 1\.2 s left. "
                                                         r"The shortest part Copy a video takes is 1\.5 s"):
        api.fit_part(ask, tiny)
    asked = api.clean_request({"model": "a.glb", "video": "a.mp4", "start": 1, "seconds": 3})
    with pytest.raises(video_frames.VideoProblem, match=r"from 1 s there is 1\.3 s left"):
        api.fit_part(asked, short)
    with pytest.raises(video_frames.VideoProblem, match=r"there is 2\.0 s left, and 3 s was asked for"):
        api.fit_part(asked, {"seconds": 3.0})
    assert api.fit_part(asked, {"seconds": 4.0}) == {
        "start": 1.0, "seconds": 3.0, "frames": 37, "pose_at": None, "estimate_seconds": api.estimate_seconds(37),
        "estimate": api.estimate_words(37)}


def test_the_estimate_comes_from_two_timed_macs_and_says_whose():
    assert [api.windows(n) for n in (16, 17, 31, 32, 46, 121)] == [1, 2, 2, 3, 3, 8]
    ours, author = api.TIMINGS
    assert (ours.mac, author.mac) == ("an M5 Max", "an M3 Max")
    assert 65 <= api.estimate_seconds(48) <= 75                    # our run: 48 frames, 70 s in all
    # the author's: 46 frames, 3 stretches of 15 passes, 93 s of them; ours adds the cut-out
    assert 93 <= author.step * ENGINE.steps * api.windows(46) <= 94
    assert 140 <= api.estimate_seconds(46, on=author) <= 160
    assert api.estimate_words(49) == ("About 1 minute on an M5 Max, about 3 minutes on an M3 Max. "
                                      "It uses about 11 GB of memory.")
    assert api.estimate_words(19).startswith("About 30 seconds on an M5 Max, about 2 minutes on")
    assert api.estimate_seconds(121, on=author) < 7 * 60           # the longest part: about six minutes there


def test_a_copied_move_is_named_from_its_video_with_dashes_only():
    assert api.clip_name("videos/uploads/Kangaroo hop__1a2b3c4d.mp4") == "kangaroo-hop"
    assert api.clip_name("videos/uploads/take_b__1a2b3c4d.mov") == "take-b"     # never "_b": that reads as a second take
    assert api.clip_name("videos/uploads/__x.mp4") == "video" and api.clip_name("v/rigged.mp4") == "video"
    assert api.clip_name("v/a.mp4", "My Dance!") == "my-dance" and len(api.clip_name("v/" + "x" * 80 + ".mp4")) == 30


def test_the_form_is_told_the_words_the_limits_and_the_licence(monkeypatch):
    monkeypatch.setattr(api, "missing", lambda engine=ENGINE, hub=None: ["the motion model (ActionMesh V2) (4.25 GB)"])
    monkeypatch.setattr(api, "supported", lambda: False)
    told = api.defaults_payload()
    assert told["name"] == "Copy a video" and told["installed"] is False and told["setup_id"] == "copy-video"
    assert told["hint"] == "Makes a 3D model move the way the subject in a video moves."
    assert told["model_hint"] == ("The model should be standing like the subject in the first frame of the part you pick. "
                                  "One made here from the same video is fine as it is.")
    assert told["use_limit"] == provenance.ACTIONMESH_USE_LIMIT and told["use_limit"] in told["not_installed"]
    assert told["not_here"] == "Copy a video runs on Apple Silicon Macs only for now." and told["supported"] is False
    assert told["limits"] == {"min_seconds": 1.5, "max_seconds": 10.0, "default_seconds": 4.0, "fps": 12.0,
                              "min_frames": 16, "upload_mb": 200, "max_seed": 2**31 - 1}
    assert told["kinds"] == ["MP4", "MOV", "WEBM"] and ".webm" in told["accept"]
    assert told["license"]["classification"] == "research-only" and "5.35 GB" in told["not_installed"]
    assert "ready-made moves cannot be played on it" in told["not_a_skeleton"]
    for words in (told["hint"], told["model_hint"], told["from_video_hint"], told["not_a_skeleton"], told["use_limit"]):
        assert "ActionMesh" not in words and "MLX" not in words and "skinn" not in words      # the user's words, not ours


# ----------------------------------------------------------------------------- uploads and the plan

def test_an_uploaded_video_is_kept_only_once_it_has_passed_every_check(tmp_path):
    output = tmp_path / "output"
    video = blob_video(tmp_path / "Hop Hop.mp4", seconds=2).read_bytes()
    kept = api.keep_video_upload(output, "Hop Hop.mp4", video)
    assert kept["video"].startswith("videos/uploads/hop-hop__") and kept["video"].endswith(".mp4")
    assert kept["seconds"] == 2.0 and kept["frames"] == 49 and (output / kept["video"]).read_bytes() == video
    with pytest.raises(video_frames.VideoProblem, match="not a video we can read"):
        api.keep_video_upload(output, "x.mp4", b"\x89PNG\r\n\x1a\n" + b"\0" * 64)
    with pytest.raises(video_frames.VideoProblem):                       # it says MP4 and starts like one, but will not open
        api.keep_video_upload(output, "broken.mp4", b"\x00\x00\x00\x18ftypmp42" + b"\0" * 300)
    assert len(list((output / "videos" / "uploads").iterdir())) == 1     # the two refused ones were not kept


def test_the_plan_says_everything_before_the_run(tmp_path):
    output, _, ask = studio_in(tmp_path, seconds=3.0)
    told = api.plan(output, {**ask, "start": 0.5})
    assert told["video"]["seconds"] == 3.0 and told["start"] == 0.5 and told["seconds"] == 2.5 and told["frames"] == 31
    assert told["estimate"].startswith("About ") and told["use_limit"] == provenance.ACTIONMESH_USE_LIMIT
    assert api.plan(output, {"video": ask["video"]})["seconds"] == 3.0            # "From a video": no model yet
    with pytest.raises(ValueError, match="not a video in output/"):
        api.plan(output, {**ask, "video": "videos/uploads/gone.mp4"})
    with pytest.raises(ValueError, match="not a 3D model in output/"):
        api.plan(output, {**ask, "model": "finish/gone.glb"})


def test_the_first_frame_becomes_a_cut_out_picture_with_a_record(tmp_path):
    import tool_jobs

    output, _, ask = studio_in(tmp_path)
    job = tool_jobs.ToolJob("frame")
    made = api.frame_work(output, ask["video"], 0.5, cut=bright_cut)(job)
    picture = output / made["picture"]
    assert made["picture"].startswith("images/kangaroo-hop__frame__") and picture.suffix == ".png"
    from PIL import Image
    with Image.open(picture) as opened:
        assert opened.mode == "RGBA" and opened.size == (160, 120)
        assert 0.05 < video_frames.subject_facts(opened)["cover"] < 0.3
    record = json.loads(picture.with_suffix(".provenance.json").read_text())
    assert record["operation"] == "video-frame" and record["input"]["path"] == ask["video"] and record["video"]["at"] == 0.5
    with pytest.raises(ValueError, match="not a video in output/"):
        api.frame_work(output, "videos/uploads/none.mp4")
    with pytest.raises(ValueError, match="the start is"):
        api.frame_work(output, ask["video"], -2)
    empty, _, ask2 = studio_in(tmp_path / "b", empty_at=0.0)
    with pytest.raises(video_frames.VideoProblem, match="No subject was found"):
        api.frame_work(empty, ask2["video"], 0, cut=bright_cut)(tool_jobs.ToolJob("frame"))


# ----------------------------------------------------------------------------- the job

def test_the_command_hands_the_runner_folders_never_a_video(tmp_path):
    request = api.clean_request({"model": "a.glb", "video": "v.mp4", "seed": 9})
    command = api.build_command(tmp_path, tmp_path / "in.glb", tmp_path / "frames", tmp_path / "work", request)
    assert command[:2] == [str(ENGINE.python), str(REPO / "scripts" / "actionmesh_generate.py")]
    assert command[2:] == ["--engine", "actionmesh-v2", "--model", str(tmp_path / "in.glb"),
                           "--frames", str(tmp_path / "frames"), "--out", str(tmp_path / "work"), "--fps", "12",
                           "--seed", "9", "--tool", "studio: Copy a video"]
    assert not any(part.endswith((".mp4", ".mov", ".webm")) for part in command)


def test_runner_lines_become_progress_in_plain_words():
    seen = [api.progress_of(event) for event in (
        {"event": "loading"}, {"event": "reading"}, {"event": "step", "window": 1, "windows": 3, "step": 15, "total": 15},
        {"event": "step", "window": 3, "windows": 3, "step": 15, "total": 15}, {"event": "saving"})]
    assert [s["message"] for s in seen] == ["Loading the engine", "Reading the model's shape",
                                             "Copying the movement: part 1 of 3", "Copying the movement: part 3 of 3",
                                             "Fitting the skin and saving"]
    percents = [s["overall_pct"] for s in seen]
    assert percents == sorted(percents) and percents[0] > api.FRAMES_PCT and percents[-1] == api.SAVING_PCT < 100
    assert api.progress_of({"event": "step", "window": 1, "windows": 1, "step": 3, "total": 15})["message"] == "Copying the movement"
    assert api.progress_of({"event": "problem", "error": "no"}) == {"phase": "problem", "message": "no"}
    assert api.progress_of({"event": "done"}) is None and api.read_event("chatter") is None


def test_a_bad_model_or_video_is_refused_before_anything_is_written_or_claimed(tmp_path):
    moving = copied_video_glb(tmp_path / "m.glb", joints=8, frames=16)["path"].read_bytes()
    output, manager, ask = studio_in(tmp_path / "a", model=moving)
    with pytest.raises(ValueError, match="already has a skeleton or a move"):
        api.create_job(ask, manager=manager)
    output, manager, ask = studio_in(tmp_path / "b", seconds=1.0)
    with pytest.raises(video_frames.VideoProblem, match="The shortest part Copy a video takes is 1.5 s"):
        api.create_job(ask, manager=manager)
    with pytest.raises(ValueError, match="copies from 1.5 to 10"):
        api.create_job({**ask, "seconds": 60}, manager=manager)
    assert not manager.busy() and not (output / "animate").exists()


def run(tmp_path, monkeypatch, *extra, raw=None, **studio):
    copy_video_stand_in.install(monkeypatch, *extra)
    output, manager, ask = studio_in(tmp_path, **studio)
    job = api.create_job({**ask, "seed": 5, **(raw or {})}, manager=manager)
    api.run_job(job, manager)
    return output, manager, job


def test_a_copy_lands_as_a_new_rigged_version_with_its_move_and_both_records(tmp_path, monkeypatch):
    output, manager, job = run(tmp_path, monkeypatch, raw={"seconds": 2})
    assert job.status == "done" and not manager.busy(), job.events[-1]
    phases = [event["phase"] for event in job.events]
    assert phases[0] == "queued" and phases[-1] == "done" and "frames" in phases and "copying" in phases
    assert [e["message"] for e in job.events if e["phase"] == "frames"][-1] == "Cutting out frame 25 of 25"
    percents = [e["overall_pct"] for e in job.events if "overall_pct" in e]
    assert percents == sorted(percents) and percents[-1] == 100
    done = job.events[-1]
    run_dir = job.directory
    assert run_dir.parent == output / "animate" and autorig_api.RUN_DIRECTORY.fullmatch(run_dir.name)
    assert done["path"] == f"animate/{run_dir.name}/knight_20k_kangaroo-hop.glb" and done["clip"] == "kangaroo-hop"
    assert done["rigged"] == f"animate/{run_dir.name}/knight_20k_rigged.glb"
    assert done["use_limit"] == provenance.ACTIONMESH_USE_LIMIT and done["kind"] == "copy-video"
    assert "new version" in done["message"] and done["humanoid"] is False
    moving, still = output / done["path"], output / done["rigged"]
    document, _ = parse_glb(moving.read_bytes())
    # what was taken out for the engine is back, and the file says who made it
    assert document["extensionsRequired"] == ["EXT_texture_webp"] and "AssetFurnace" in document["asset"]["generator"]
    assert len(document["animations"]) == 1 and "animations" not in parse_glb(still.read_bytes())[0]
    # the folder holds what a rigged asset's folder holds, and nothing left over from the run
    assert (run_dir / "input" / "source.glb").is_file() and (run_dir / "input" / "first-frame.png").is_file()
    assert not (run_dir / "input" / "frames").exists() and not (run_dir / "input" / "prepared.glb").exists()
    assert not (run_dir / "steps" / "copy").exists() and not (run_dir / "pid").exists()
    for file, has_move in ((moving, True), (still, False)):
        record = json.loads(file.with_suffix(".provenance.json").read_text())
        assert record["classification"] == "research-only" and provenance.record_use_limit(record) == api.USE_LIMIT
        assert record["license"]["name"] == "FAIR Noncommercial Research License v1 (Meta) + MIT (Pixal3D)"
        assert provenance.ACTIONMESH_OUTPUT_LIMIT in record["license"]["conditions"]
        assert "Pixal3D code and flow weights are MIT licensed." in record["license"]["conditions"]
        assert record["license"].get("verified") is not False
        assert record["input"]["sha256"] == provenance.sha256_file(run_dir / "input" / "source.glb")
        assert record["input"]["path"].startswith("finish/") and record["video"]["path"].startswith("videos/uploads/")
        assert record["video"]["seconds"] == 2.0 and record["video"]["frames"] == 25 and record["video"]["fps"] == 12.0
        assert record["rig"]["tool"] == "ActionMesh V2" and record["rig"]["kind"] == "copied-video" and record["rig"]["joints"] == 9
        assert record["making"]["seed"] == 5 and record["making"]["code_commit"] == ENGINE.code_commit
        assert [p["part"] for p in record["parts"]][:3] == [p.label for p in ENGINE.parts]
        assert record["parts"][-1]["part"] == "background remover" and record["tool"] == "studio: Copy a video"
        assert record["source_record"]["output"]["classification"] == "commercial-clear"
        assert ("motion" in record) is has_move
        assert str(tmp_path) not in json.dumps(record)                      # files are named from the output folder
    motion = json.loads(moving.with_suffix(".provenance.json").read_text())["motion"]
    assert motion["preset"] == "kangaroo-hop" and motion["seconds"] == 2.0 and motion["frames"] == 25
    told = api.status_payload(job)
    assert told["status"] == "done" and told["made"]["path"] == done["path"] and told["use_limit"] == api.USE_LIMIT
    assert "library chatter" in told["log_tail"] and '"event"' not in told["log_tail"]
    started = api.started_payload(job)
    assert started["estimate"].startswith("About ") and started["use_limit"] == api.USE_LIMIT and started["frames"] == 25


def test_the_library_lists_it_as_a_new_animated_version_of_the_same_asset(tmp_path, monkeypatch):
    import assets_api

    output, _, job = run(tmp_path, monkeypatch, raw={"seconds": 2})
    assets = assets_api.list_assets(output)
    assert len(assets) == 1
    asset = assets[0]
    assert asset["stage"] == "animated" and asset["finished"].endswith("knight_20k.glb")
    assert asset["rigged"].endswith("knight_20k_rigged.glb")
    assert asset["clips"] == [{"name": "kangaroo-hop", "file": job.made["path"]}]
    assert asset["fits_moves"] is False                                      # ready-made moves are not offered on it


def test_a_model_with_no_record_is_still_research_only_and_says_its_own_part_is_unchecked(tmp_path, monkeypatch):
    output, _, job = run(tmp_path, monkeypatch, record=False, raw={"seconds": 2})
    record = json.loads((output / job.made["path"]).with_suffix(".provenance.json").read_text())
    assert record["classification"] == "research-only" and record["license"]["verified"] is False
    assert record["license"]["name"].endswith("+ the model: licence not checked") and record["input"]["source"] == "uploaded"


def test_saving_the_copy_as_another_file_type_keeps_it_research_only(tmp_path, monkeypatch):
    import tool_jobs

    output, _, job = run(tmp_path, monkeypatch, raw={"seconds": 2})
    saved = output / "exports" / "knight.fbx"
    saved.parent.mkdir(parents=True)
    saved.write_bytes(b"fbx")
    record = json.loads(tool_jobs.carry_provenance(output, output / job.made["path"], saved, "export").read_text())
    assert record["output"]["classification"] == "research-only"
    assert provenance.record_use_limit(record) == api.USE_LIMIT


def test_a_video_the_engine_could_not_follow_ends_the_job_in_words_and_leaves_no_version(tmp_path, monkeypatch):
    output, manager, job = run(tmp_path, monkeypatch, leaves_at=1.0, raw={"seconds": 2})
    assert job.status == "error" and not manager.busy() and job.process is None
    assert "leaves the picture 1." in job.events[-1]["message"]
    assert not job.directory.exists()
    history = [json.loads(line) for line in (output / ".activity.jsonl").read_text().splitlines()]
    assert history[-1]["result"] == "error" and "leaves the picture" in history[-1]["note"]


def test_a_run_the_engine_gave_up_on_ends_with_its_own_reason(tmp_path, monkeypatch):
    _, manager, job = run(tmp_path, monkeypatch, "--fail", "It could not copy that video onto that model: boom",
                          raw={"seconds": 2})
    assert job.status == "error" and job.events[-1]["message"].endswith("boom") and not manager.busy()
    assert "log_tail" in job.events[-1] and not job.directory.exists()


def test_a_note_about_the_video_is_passed_on_and_recorded(tmp_path, monkeypatch):
    output, _, job = run(tmp_path, monkeypatch, leaves_at=0.0, raw={"seconds": 2})
    assert job.status == "done" and "cut off by the right" in job.events[-1]["note"]
    record = json.loads((output / job.made["path"]).with_suffix(".provenance.json").read_text())
    assert "cut off by the right" in record["making"]["notes"][0]


def test_a_missing_engine_ends_the_job_pointing_at_setup_and_starts_nothing(tmp_path, monkeypatch):
    _, manager, ask = studio_in(tmp_path)
    engine = dataclasses.replace(ENGINE, environment=tmp_path / "none")
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    job = api.create_job(ask, engine, manager=manager)
    api.run_job(job, manager, cut=bright_cut)
    assert job.status == "error" and job.process is None and not manager.busy()
    last = job.events[-1]
    assert last["needs_setup"] is True and last["setup_id"] == "copy-video" and "5.35 GB" in last["message"]


def test_one_at_a_time_and_a_copy_can_be_cancelled(tmp_path, monkeypatch):
    copy_video_stand_in.install(monkeypatch, "--wait")
    _, manager, ask = studio_in(tmp_path)
    job = api.create_job({**ask, "seconds": 2}, manager=manager)
    with pytest.raises(RuntimeError, match="already running"):
        api.create_job(ask, manager=manager)
    with pytest.raises(RuntimeError, match="already running"):
        manager.create_rig("knight.glb", b"glb", None, "uploaded")
    worker = threading.Thread(target=api.run_job, args=(job, manager))
    worker.start()
    for _ in range(1000):
        if job.process is not None and any(e["phase"] == "loading" for e in job.events):
            break
        threading.Event().wait(0.01)
    autorig_api.cancel_job(job)
    worker.join(timeout=30)
    assert job.status == "cancelled" and not manager.busy() and not job.directory.exists()
    assert job.events[-1]["message"] == "Cancelled"


# ----------------------------------------------------------------------------- more than one person

def colour_at(picture, x, y):
    return picture.convert("RGBA").getpixel((x, y))


def test_the_person_is_a_whole_number_from_one_and_is_left_out_when_not_asked_for():
    ask = {"model": "a.glb", "video": "v.mp4"}
    assert api.clean_request(ask)["person"] is None and api.clean_request({**ask, "person": "2"})["person"] == 2
    for bad in (0, 5, -1):
        with pytest.raises(ValueError, match="the person is a number from 1 to 4, counting from the left"):
            api.clean_request({**ask, "person": bad})
    with pytest.raises(ValueError, match="the person must be a whole number"):
        api.clean_request({**ask, "person": 1.5})


def test_the_check_says_who_is_in_the_first_frame_and_asks_for_a_pick(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "find_people", colour_finder)
    output, _, ask = studio_in(tmp_path, two=True)
    told = api.plan(output, ask)
    assert [(one["number"], one["where"]) for one in told["people"]] == [(1, "on the left"), (2, "on the right")]
    assert all(one["picture"].startswith("data:image/jpeg;base64,") and len(one["box"]) == 4 for one in told["people"])
    assert told["person"] is None and told["choose_person"] == (
        "There are 2 people in the picture: 1 on the left, 2 on the right. Pick which one to copy: it can only follow one.")
    picked = api.plan(output, {**ask, "person": 2})
    assert picked["person"] == 2 and picked["choose_person"] is None and len(picked["people"]) == 2
    with pytest.raises(video_frames.VideoProblem, match="Person 3 was picked"):
        api.plan(output, {**ask, "person": 3})
    one, _, ask1 = studio_in(tmp_path / "one")                                  # one subject: nothing changes
    alone = api.plan(one, ask1)
    assert len(alone["people"]) == 1 and alone["person"] is None and alone["choose_person"] is None


def test_without_the_people_finder_it_works_as_before_and_a_pick_is_refused_in_words(tmp_path):
    output, manager, ask = studio_in(tmp_path, two=True)                        # the suite has the finder switched off
    told = api.plan(output, ask)
    assert told["people"] == [] and told["person"] is None and told["choose_person"] is None
    with pytest.raises(video_frames.VideoProblem, match="needs the Mac's own people finder"):
        api.plan(output, {**ask, "person": 1})
    assert api.create_job(ask, manager=manager).request["person"] is None


def test_starting_is_refused_until_someone_is_picked_and_nothing_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "find_people", colour_finder)
    output, manager, ask = studio_in(tmp_path, two=True)
    with pytest.raises(video_frames.VideoProblem, match="There are 2 people in the picture: 1 on the left, 2 on the right"):
        api.create_job(ask, manager=manager)
    assert not manager.busy() and not (output / "animate").exists()
    with pytest.raises(video_frames.VideoProblem, match="1 on the left"):
        api.need_person(output, ask["video"])
    assert api.need_person(output, ask["video"], 0, 2) == 2


def test_a_copy_of_one_person_hands_the_engine_only_that_person_and_records_who(tmp_path, monkeypatch):
    copy_video_stand_in.install(monkeypatch)
    monkeypatch.setattr(api, "find_people", colour_finder)
    _, manager, ask = studio_in(tmp_path, two=True)
    job = api.create_job({**ask, "seconds": 2, "person": 2}, manager=manager)
    kept = {}
    real = api.video_frames.save_frames
    monkeypatch.setattr(api.video_frames, "save_frames", lambda frames, folder: kept.update(frames=frames) or real(frames, folder))
    api.run_job(job, manager)
    assert job.status == "done", job.events[-1]
    assert "Following the person you picked" in [event.get("message") for event in job.events]
    assert len(kept["frames"]) == 25
    for frame in (kept["frames"][0], kept["frames"][12], kept["frames"][-1]):
        solid = [x for x in range(frame.width) if frame.getpixel((x, 120))[3] > 127]
        assert 40 <= len(solid) <= 56 and min(solid) > 200                      # the one on the right, and nobody else
        assert colour_at(frame, solid[len(solid) // 2], 120)[:3] != PALE
    from PIL import Image
    with Image.open(job.directory / "input" / "first-frame.png") as first:
        assert first.getpixel((245, 120))[3] == 255 and first.getpixel((75, 120))[3] == 0
    record = json.loads(job.rigged.with_suffix(".provenance.json").read_text())
    assert record["video"]["person"] == {"number": 2, "counted": "from the left, in the first frame of the part",
                                         "found_with": api.video_people.FINDER}
    finder = record["parts"][-1]
    assert finder["part"] == "people finder" and "Apple Vision" in finder["model"] and "nothing is sent" in finder["licence"]
    assert api.status_payload(job)["person"] == 2 and api.started_payload(job)["person"] == 2
    assert ORANGE != PALE


def test_a_copy_with_nobody_picked_names_no_people_finder_in_its_record(tmp_path, monkeypatch):
    _, _, job = run(tmp_path, monkeypatch, raw={"seconds": 2})
    record = json.loads(job.rigged.with_suffix(".provenance.json").read_text())
    assert "person" not in record["video"] and all(part["part"] != "people finder" for part in record["parts"])


@pytest.fixture
def walks_in(tmp_path, monkeypatch):
    """A copy with nobody picked, of a part where the one on the right is only found from 0.5 s on."""
    copy_video_stand_in.install(monkeypatch)

    def from_half_a_second(frames):
        found = colour_finder(frames)
        return [[m for m in one if number >= 6 or not (m > 0.5)[:, 200:].any()] for number, one in enumerate(found)]
    monkeypatch.setattr(api, "find_people", from_half_a_second)
    kept = {}
    real = api.video_frames.save_frames
    monkeypatch.setattr(api.video_frames, "save_frames", lambda frames, folder: kept.update(frames=frames) or real(frames, folder))
    _, manager, ask = studio_in(tmp_path, two=True)

    def go():
        job = api.create_job({**ask, "seconds": 2}, manager=manager)
        assert job.request["person"] is None
        api.run_job(job, manager)
        assert job.status == "done", job.events[-1]
        return job, kept["frames"][-1]
    return go


def test_when_someone_walks_in_later_only_the_one_who_was_there_first_is_copied(walks_in):
    job, last = walks_in()
    assert last.getpixel((245, 120))[3] == 0 and any(last.getpixel((x, 120))[3] == 255 for x in range(160))
    note = "Someone else comes into the picture 0.5 s into the part. Only the person who was there from the start is copied."
    assert job.notes == [note] and job.events[-1]["note"] == note
    record = json.loads(job.rigged.with_suffix(".provenance.json").read_text())
    assert record["video"]["person"]["number"] == 1 and record["parts"][-1]["part"] == "people finder"


def test_when_the_one_who_walks_in_cannot_be_told_apart_both_stay_and_it_says_so(walks_in, monkeypatch):
    def cannot(*_, **__):
        raise video_frames.VideoProblem("too close")
    monkeypatch.setattr(api.video_people, "follow", cannot)
    job, last = walks_in()
    assert last.getpixel((245, 120))[3] == 255
    assert "could not be told apart, so both were left in" in job.notes[0] and job.request["person"] is None


def test_a_person_who_cannot_be_followed_is_refused_before_the_background_remover_runs(tmp_path, monkeypatch):
    copy_video_stand_in.install(monkeypatch)
    calls = []

    def loses_them(frames):
        found = colour_finder(frames)
        if len(frames) > 1:                                                     # the whole part: the pale one is gone after 0.5 s
            found = [one if number < 6 else [m for m in one if (m > 0.5)[:, 200:].any()] for number, one in enumerate(found)]
        return found
    monkeypatch.setattr(api, "find_people", loses_them)
    monkeypatch.setattr(api, "studio_cutter", lambda: (lambda picture: calls.append(1) or bright_cut(picture), "stand-in"))
    _, manager, ask = studio_in(tmp_path, two=True)
    job = api.create_job({**ask, "seconds": 2, "person": 1}, manager=manager)
    api.run_job(job, manager)
    assert job.status == "error" and not calls
    assert job.events[-1]["message"].startswith("The person you picked could not be found from 0.5 s into the part.")


def test_the_first_frame_shows_only_the_person_picked(tmp_path, monkeypatch):
    import tool_jobs
    from PIL import Image

    monkeypatch.setattr(api, "find_people", colour_finder)
    output, _, ask = studio_in(tmp_path, two=True)
    with pytest.raises(video_frames.VideoProblem, match="Pick which one to copy"):
        api.frame_work(output, ask["video"], 0, cut=bright_cut)(tool_jobs.ToolJob("frame"))
    made = api.frame_work(output, ask["video"], 0, cut=bright_cut, person=1)(tool_jobs.ToolJob("frame"))
    with Image.open(output / made["picture"]) as picture:
        assert picture.getpixel((75, 120))[3] == 255 and picture.getpixel((245, 120))[3] == 0
    with pytest.raises(ValueError, match="the person is a number from 1 to 4"):
        api.frame_work(output, ask["video"], 0, person=7)


def test_a_big_first_frame_is_looked_at_at_the_size_the_copy_reads(tmp_path, monkeypatch):
    from PIL import Image

    seen = []
    monkeypatch.setattr(api, "find_people", lambda frames: seen.append(frames[0].size) or colour_finder(frames))
    big = Image.new("RGB", (2048, 1536))
    big.paste(Image.new("RGB", (300, 900), PALE), (300, 300))
    big.paste(Image.new("RGB", (300, 900), ORANGE), (1400, 300))
    told = api.people_at(tmp_path / "unused.mp4", 0.0, 2, frame=big)
    assert seen == [(1024, 768)] and told["person"] == 2
    assert [shape.shape for shape in told["shapes"]] == [(1536, 2048)] * 2 and told["shapes"][1][700, 1500]


# ----------------------------------------------------------------------------- a clear moment

def hands_in(tmp_path, monkeypatch, **video):
    output, _, ask = studio_in(tmp_path)
    hands_video(output / ask["video"], **video)
    monkeypatch.setattr(api, "find_people", colour_finder)
    monkeypatch.setattr(api, "find_joints", drawn_joints)
    return output, {"video": ask["video"]}


def test_a_hand_on_the_body_at_the_start_is_told_only_when_the_model_comes_from_there(tmp_path, monkeypatch):
    output, ask = hands_in(tmp_path, monkeypatch)
    assert api.plan(output, ask)["hands_over_body"] == [1]
    assert api.plan(output, {**ask, "start": 3})["hands_over_body"] == []
    assert api.plan(output, {**ask, "pose_at": 0})["hands_over_body"] == [1]      # the start, said out loud: the same

    def never(frames):
        raise AssertionError("nobody looks when it does not matter")
    monkeypatch.setattr(api, "find_joints", never)
    assert api.plan(output, {**ask, "pose_at": 2.1})["hands_over_body"] == []     # built from a moment they chose
    model = "finish/knight__finish__20261230-100000/knight_20k.glb"
    assert api.plan(output, {**ask, "model": model})["hands_over_body"] == []     # it keeps its own hands
    assert api.need_person(output, ask["video"]) is None                          # nor do the checks a run makes


def test_the_nearest_moment_with_both_hands_clear_is_offered_and_nothing_is_skipped(tmp_path, monkeypatch):
    output, ask = hands_in(tmp_path, monkeypatch, clear=((2.0, 3.0), (4.0, 6.0)))
    told = api.clear_moment(output, ask)
    # 2.1, not 2.0: at 2.0 the hands are still on their way out, and a hand on the move is a blur
    assert told == {"start": 0.0, "hands_over_body": True, "pose_at": 2.1, "words": (
        "A hand overlaps the body at the start, so it may stretch when it moves away. Both hands are clear at 2.1 s. "
        "The 3D model can be built from there, and the whole part is still copied.")}
    part = api.plan(output, {**ask, "pose_at": told["pose_at"]})
    assert (part["start"], part["seconds"], part["frames"], part["pose_at"]) == (0.0, 4.0, 49, 2.1)
    earlier = api.clear_moment(output, {**ask, "start": 3.4})["pose_at"]           # 2.9 is nearer than 4.0
    assert 2.0 <= earlier <= 2.9 and api.plan(output, {**ask, "start": earlier})["hands_over_body"] == []
    clear = api.clear_moment(output, {**ask, "start": 4.5})
    assert clear == {"start": 4.5, "hands_over_body": False, "pose_at": None, "words": None}


def test_the_whole_part_is_searched_and_past_it_nothing_is_offered(tmp_path, monkeypatch):
    output, ask = hands_in(tmp_path, monkeypatch, clear=((5.0, 6.0),))
    told = api.clear_moment(output, ask)                                           # 4 s of it, and they are clear only later
    assert told["pose_at"] is None and told["words"].endswith("when it moves away. No better moment was found close by.")
    assert api.clear_moment(output, {**ask, "seconds": 6})["pose_at"] == 5.1       # a longer part reaches it


def test_the_same_person_is_built_when_the_two_have_swapped_sides(tmp_path, monkeypatch):
    import tool_jobs
    from PIL import Image

    output, ask = hands_in(tmp_path, monkeypatch, other="swaps")
    with pytest.raises(video_frames.VideoProblem, match="Pick which one to copy"):
        api.clear_moment(output, ask)
    assert api.plan(output, ask)["hands_over_body"] == [1]                         # the pale one, on the left at the start
    assert api.clear_moment(output, {**ask, "person": 1})["pose_at"] == 2.1
    source = output / ask["video"]
    assert api.person_at(source, 0.0, 1, 2.1, 6.0) == 2 and api.person_at(source, 3.0, 2, 0.5, 6.0) == 1    # both ways
    made = api.frame_work(output, ask["video"], 0, cut=bright_cut, person=1, pose_at=2.1)(tool_jobs.ToolJob("frame"))
    with Image.open(output / made["picture"]) as picture:                          # the pale one, not the one now on the left
        assert picture.getpixel((160, 120))[:3] != ORANGE and picture.getpixel((160, 120))[3] == 255
        assert picture.getpixel((20, 120))[3] == 0


def test_without_the_mac_s_finders_nothing_is_said_about_hands(tmp_path):
    output, _, ask = studio_in(tmp_path)
    hands_video(output / ask["video"])
    assert api.plan(output, {"video": ask["video"]})["hands_over_body"] == []
    assert api.clear_moment(output, {"video": ask["video"]})["words"] is None


def test_what_to_set_on_a_canvas_is_one_thing():
    assert api.canvas_clear_words({"pose_at": 2.0}) == "To do that, set Build model from to 2 on the Video box."
    assert api.canvas_clear_words({"pose_at": None}) == ""


# ----------------------------------------------------------------------------- built from another moment

@pytest.mark.parametrize(("start", "frames", "pose_at", "begin", "route"), [
    (0.0, 49, None, 0.0, api.Route(49)),                                              # the start: as it always was
    (0.0, 49, 2.0, 0.0, api.Route(49, pose=24, first=0, last=48)),                    # inside the part: nothing more to read
    (2.0, 25, 1.0, 1.0, api.Route(37, pose=0, first=12, last=36)),                    # before it: read from there
    (0.0, 25, 4.0, 0.0, api.Route(49, pose=48, first=0, last=24)),                    # after it: read up to there
    (0.5, 25, 0.0, 0.0, api.Route(31, pose=0, first=6, last=30)),
    (7.0, 13, 8.0, 7.0, api.Route(13, pose=12, first=0, last=12))])                   # the video's very last picture
def test_which_pictures_are_read_for_a_model_built_from_another_moment(start, frames, pose_at, begin, route):
    assert api.reading(start, frames, pose_at, 8.0, 12.0) == (pytest.approx(begin), route)


def test_the_moment_must_be_in_the_video_and_near_the_part():
    ask = {"model": "a.glb", "video": "a.mp4", "start": 10, "seconds": 2}
    fit = lambda pose_at: api.fit_part(api.clean_request({**ask, "pose_at": pose_at}), {"seconds": 20.0})
    assert fit(None)["pose_at"] is None and fit("11.5")["pose_at"] == 11.5 and fit(5)["pose_at"] == 5 and fit(17)["pose_at"] == 17
    assert fit(None)["estimate_seconds"] == fit(11)["estimate_seconds"] < fit(16)["estimate_seconds"]     # more to cut out and copy
    with pytest.raises(video_frames.VideoProblem, match=r"built from 4 s, too far from the part to copy \(10 to 12 s\)\. Pick a moment inside"):
        fit(4)
    with pytest.raises(video_frames.VideoProblem, match=r"The video is 20\.0 s long, so the model cannot be built from 21 s"):
        fit(21)
    for bad in (-1, "soon", float("nan"), 4000):
        with pytest.raises(ValueError, match="the moment the model is built from"):
            fit(bad)


def test_the_command_says_the_way_only_when_there_is_one_to_say(tmp_path):
    request = api.clean_request({"model": "a.glb", "video": "v.mp4", "seed": 9})
    build = lambda *route: api.build_command(tmp_path, tmp_path / "in.glb", tmp_path / "f", tmp_path / "w", request, ENGINE, "t", *route)
    assert build() == build(api.Route(49)) and "--pose" not in build()                # nothing changes for a plain copy
    assert build(api.Route(49, pose=24, first=0, last=48))[-5:] == ["--pose", "24", "--keep", "0", "48"]


@pytest.mark.parametrize(("start", "pose_at", "read", "drawn"), [(0.5, 1.5, 25, 12), (1.0, 0.5, 31, 0), (0.5, 2.8, 29, 28)])
def test_the_whole_part_is_copied_from_a_model_built_at_another_moment(tmp_path, monkeypatch, start, pose_at, read, drawn):
    kept, real = {}, api.video_frames.save_frames
    monkeypatch.setattr(api.video_frames, "save_frames", lambda frames, folder: kept.update(frames=frames) or real(frames, folder))
    _, _, job = run(tmp_path, monkeypatch, raw={"start": start, "seconds": 2, "pose_at": pose_at})
    assert job.status == "done", job.events[-1]
    assert len(kept["frames"]) == read and (job.part["start"], job.part["seconds"]) == (start, 2.0)
    moving, _ = parse_glb(job.result.read_bytes())
    assert moving["accessors"][moving["animations"][0]["samplers"][0]["input"]]["count"] == 25       # two seconds, all of it
    from PIL import Image
    with Image.open(job.directory / "input" / "first-frame.png") as shown:            # the one the model stands like
        assert shown.tobytes() == kept["frames"][drawn].tobytes()
    record = json.loads(job.rigged.with_suffix(".provenance.json").read_text())
    assert record["video"]["pose_at"] == pose_at and record["video"]["start"] == start
    assert api.status_payload(job)["pose_at"] == pose_at and api.started_payload(job)["pose_at"] == pose_at


def test_the_person_picked_at_the_start_is_followed_back_to_an_earlier_moment(tmp_path, monkeypatch):
    kept, real = {}, api.video_frames.save_frames
    copy_video_stand_in.install(monkeypatch)
    monkeypatch.setattr(api, "find_people", colour_finder)
    monkeypatch.setattr(api.video_frames, "save_frames", lambda frames, folder: kept.update(frames=frames) or real(frames, folder))
    output, manager, ask = studio_in(tmp_path)
    hands_video(output / ask["video"], other="swaps")                                 # they swap at 1 s: the pale one is 2 from then on
    job = api.create_job({**ask, "start": 1.5, "seconds": 2, "person": 2, "pose_at": 0.5}, manager=manager)
    api.run_job(job, manager)
    assert job.status == "done", job.events[-1]
    assert len(kept["frames"]) == 37
    for frame in (kept["frames"][0], kept["frames"][12], kept["frames"][-1]):         # the pale one all along, nobody else
        assert frame.getpixel((160, 120))[3] == 255 and frame.getpixel((20, 120))[3] == frame.getpixel((295, 120))[3] == 0


def test_a_person_lost_before_the_part_is_said_in_the_part_s_own_time(tmp_path, monkeypatch):
    copy_video_stand_in.install(monkeypatch)

    def gone_early(frames):                                                           # nobody at all in the first half second
        return [one if len(frames) == 1 or number >= 6 else [] for number, one in enumerate(colour_finder(frames))]
    monkeypatch.setattr(api, "find_people", gone_early)
    output, manager, ask = studio_in(tmp_path)
    hands_video(output / ask["video"], other="stays")
    job = api.create_job({**ask, "start": 1, "seconds": 2, "person": 1, "pose_at": 0}, manager=manager)
    api.run_job(job, manager)
    assert job.status == "error"
    assert job.events[-1]["message"].startswith("The person you picked could not be found from 0.6 s before the part.")


def test_a_model_built_from_this_video_knows_its_moment_through_every_step_between(tmp_path):
    """The picture, then a 3D engine's own record, then Finish's: only the checksums join them up."""
    import tool_jobs

    output, _, ask = studio_in(tmp_path, seconds=4.0)
    made = api.frame_work(output, ask["video"], 0, cut=bright_cut, pose_at=1.5)(tool_jobs.ToolJob("frame"))
    picture = output / made["picture"]
    note = json.loads(picture.with_suffix(".provenance.json").read_text())
    assert note["video"] == {"sha256": provenance.sha256_file(output / ask["video"]), "at": 1.5}
    built = output / "knight__pixal3d" / "knight.glb"
    built.parent.mkdir()
    built.write_bytes(plain_model_glb())
    built.with_suffix(".provenance.json").write_text(json.dumps({
        "license": {"name": "MIT"}, "input": {"path": "input.png", "sha256": provenance.sha256_file(picture)}}))
    finished = output / ask["model"]
    provenance.write_derived_sidecar(built, finished, operation="finish", output_root=output)
    told = api.plan(output, ask)
    assert told["pose_at"] == 1.5 and told["pose_words"] == (
        "This model was built from this video at 1.5 s, so the copy works back and on from there.")
    assert api.plan(output, {**ask, "pose_at": 0.5})["pose_at"] == 0.5                # what they say wins
    assert api.plan(output, {**ask, "pose_at": 0})["pose_words"] is None              # the start too
    assert api.plan(output, {**ask, "start": 1.55})["pose_at"] is None                # less than a picture apart
    same = api.plan(output, {**ask, "start": 1.5})
    assert same["pose_at"] is None and same["pose_words"] is None                     # it is the start: nothing to say
    other = output / api.VIDEO_FOLDER / "Other__00000000.mp4"
    blob_video(other, seconds=5.0)
    assert api.plan(output, {**ask, "video": f"{api.VIDEO_FOLDER}/{other.name}"})["pose_at"] is None


def test_a_model_from_anywhere_else_has_no_moment_and_a_broken_note_is_passed_over(tmp_path):
    output, _, ask = studio_in(tmp_path)
    assert api.plan(output, ask)["pose_words"] is None
    broken = output / "images" / "x__frame__1" / "x__frame__1.provenance.json"
    broken.parent.mkdir(parents=True)
    broken.write_text("{")
    assert api.built_at(output, output / ask["model"], output / ask["video"]) is None
