"""Copy a video over real HTTP against the real handler (viewer/generate_api.py): the upload, the
check, both ways in, the canvas line and the Library afterwards.

No engine is started: the runner is tests/copy_video_stand_in.py, which takes the real runner's
arguments, prints its lines and writes a small valid skinned GLB. Everything else is real: the
request guard, the refusals, reading and cutting out a real MP4, the Animate job, the records.
"""

from __future__ import annotations

import functools
import http.client
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer")]

import actionmesh_api
import activity_api
import autorig_api
import copy_video_stand_in
import generate_api
import tool_jobs
from glb_fixtures import plain_model_glb
from video_fixtures import (
    blob_video,
    colour_finder,
    drawn_joints,
    hands_video,
    two_people_video,
)

from image_to_3dlab import provenance
from image_to_3dlab.blender import find_blender

MODEL = "finish/knight__finish__20261230-100000/knight_20k.glb"
LIMIT = provenance.ACTIONMESH_USE_LIMIT


@pytest.fixture
def studio(tmp_path, monkeypatch):
    output = tmp_path / "output"
    (output / MODEL).parent.mkdir(parents=True)
    (output / MODEL).write_bytes(plain_model_glb(required=("EXT_texture_webp",)))
    (output / MODEL).with_suffix(".provenance.json").write_text(json.dumps(
        {"license": {"name": "MIT (Pixal3D)", "conditions": []}, "output": {"classification": "commercial-clear"}}))
    manager = autorig_api.AnimateJobManager(output / "animate", activity_root=output)
    monkeypatch.setattr(generate_api, "ANIMATE_JOBS", manager)
    monkeypatch.setattr(autorig_api, "ANIMATE_JOBS", manager)
    monkeypatch.setattr(generate_api, "OUTPUT_ROOT", output)
    monkeypatch.setattr(generate_api, "TOOL_JOBS", tool_jobs.ToolJobs())
    monkeypatch.setattr(generate_api.usage_api, "note_request", lambda *a, **k: None)
    monkeypatch.setattr(generate_api, "busy_reason", lambda starting: None)
    monkeypatch.setattr(generate_api.Handler, "_chain_runner", None)
    monkeypatch.setattr(generate_api.Handler, "_graph_runner", None)
    copy_video_stand_in.install(monkeypatch)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(generate_api.Handler, directory=str(tmp_path)))
    httpd.output, httpd.manager, httpd.tmp = output, manager, tmp_path
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()
    thread.join()


def call(httpd, method, path, body=None, headers=None, raw=None, kind="application/json"):
    sent = {"Origin": f"http://127.0.0.1:{httpd.server_port}", "X-AssetFurnace-Request": "studio",
            "Content-Type": kind, **(headers or {})}
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
    try:
        conn.request(method, path, body=raw if raw is not None else json.dumps(body).encode() if body is not None else None,
                     headers=sent)
        response = conn.getresponse()
        data = response.read()
        return response.status, (json.loads(data) if "json" in (response.getheader("Content-Type") or "") and data else data)
    finally:
        conn.close()


def upload(httpd, path="/api/copy-video/upload", name="Kangaroo Hop.mp4", data=None, **video):
    data = data if data is not None else blob_video(httpd.tmp / "made.mp4", **video).read_bytes()
    body, kind = activity_api.multipart({}, {"file": (name, data)})
    return call(httpd, "POST", path, raw=body, kind=kind)


def wait(httpd, url, done=("done", "error", "cancelled")):
    for _ in range(1500):
        _, told = call(httpd, "GET", url)
        if told.get("status") in done:
            return told
        threading.Event().wait(0.02)
    raise AssertionError(f"{url} never ended")


# ---------------------------------------------------------------- before the run
def test_the_form_is_told_the_words_the_limits_and_the_licence(studio):
    status, told = call(studio, "GET", "/api/copy-video/defaults")
    assert status == 200 and told["name"] == "Copy a video" and told["installed"] is True
    assert told["use_limit"] == LIMIT and told["limits"]["upload_mb"] == 200 and told["limits"]["max_seconds"] == 10


def test_a_video_is_uploaded_checked_by_content_and_kept_in_its_own_folder(studio):
    status, kept = upload(studio, seconds=3)
    assert status == 200 and kept["video"].startswith("videos/uploads/kangaroo-hop__") and kept["seconds"] == 3.0
    assert (studio.output / kept["video"]).is_file()
    status, told = upload(studio, name="notes.mp4", data=b"\x89PNG\r\n\x1a\n" + b"\0" * 80)
    assert status == 422 and told["error"] == "That file is not a video we can read. Pick an MP4, MOV or WEBM."
    status, told = upload(studio, name="clip.avi")
    assert status == 422 and "Pick an MP4, MOV or WEBM video" in told["error"]
    assert len(list((studio.output / "videos" / "uploads").iterdir())) == 1
    # kept under output/, so it is served like any other file there; never under a hidden folder
    assert call(studio, "GET", "/output/" + kept["video"])[0] in (200, 404)
    assert not any(part.startswith(".") for part in Path(kept["video"]).parts)


def test_a_video_over_the_limit_is_refused_before_it_is_read(studio, monkeypatch):
    monkeypatch.setattr(actionmesh_api.video_frames, "UPLOAD_LIMIT", 1024)
    status, told = upload(studio, data=b"\x00\x00\x00\x18ftypmp42" + b"\0" * 200_000)
    assert status == 413 and "over 0 MB" in told["error"]
    status, told = upload(studio, seconds=2)                  # under the slack for the form's own bytes: read, then refused
    assert status == 422 and "over 0 MB" in told["error"]
    assert not (studio.output / "videos").exists()


def test_the_canvas_upload_takes_a_video_by_the_same_checks(studio):
    status, kept = upload(studio, path="/api/graphs/upload", seconds=2)
    assert status == 200 and kept["file"].startswith("videos/uploads/kangaroo-hop__")
    status, told = upload(studio, path="/api/graphs/upload", name="x.mov", data=b"not a video" * 10)
    assert status == 422 and "not a video we can read" in told["error"]


def test_the_check_says_the_part_the_estimate_and_the_limit_and_starts_nothing(studio):
    _, kept = upload(studio, seconds=3)
    status, told = call(studio, "POST", "/api/copy-video/check", {"model": MODEL, "video": kept["video"], "start": 1})
    assert status == 200 and (told["start"], told["seconds"], told["frames"]) == (1.0, 2.0, 25)
    assert told["estimate"].startswith("About ") and "M3 Max" in told["estimate"] and told["use_limit"] == LIMIT
    status, told = call(studio, "POST", "/api/copy-video/check", {"video": kept["video"]})      # no model yet: "From a video"
    assert status == 200 and told["seconds"] == 3.0
    status, told = call(studio, "POST", "/api/copy-video/check", {"model": MODEL, "video": kept["video"], "start": 2})
    assert status == 422 and "from 2 s there is 1.0 s left. The shortest part Copy a video takes is 1.5 s" in told["error"]
    assert not studio.manager.busy() and not (studio.output / "animate").exists()


@pytest.mark.parametrize("body, why", [
    ({"video": "videos/uploads/x.mp4"}, "pick the 3D model to animate"),
    ({"model": MODEL}, "pick a video"),
    ({"model": MODEL, "video": "videos/uploads/x.mp4", "seconds": 60}, "copies from 1.5 to 10 seconds"),
    ({"model": MODEL, "video": "videos/uploads/none.mp4"}, "not a video in output/"),
    ({"model": "../../etc/passwd.glb", "video": "videos/uploads/x.mp4"}, "pick the 3D model"),
])
def test_a_request_that_cannot_work_is_refused_and_nothing_starts(studio, body, why):
    status, told = call(studio, "POST", "/api/copy-video", body)
    assert status == 422 and why in told["error"]
    assert not studio.manager.busy()


def test_with_the_engine_missing_it_points_at_setup_says_the_limit_and_downloads_nothing(studio, monkeypatch):
    _, kept = upload(studio, seconds=3)
    monkeypatch.setattr(actionmesh_api, "missing", lambda engine=None, hub=None: ["the motion model (ActionMesh V2) (4.25 GB)"])
    status, told = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": kept["video"]})
    assert status == 503 and told["needs_setup"] is True and told["setup_id"] == "copy-video"
    assert told["download_size"] == "5.35 GB" and told["use_limit"] == LIMIT and "Open Setup" in told["error"]
    assert not studio.manager.busy() and not (studio.output / "animate").exists()


def test_a_machine_that_is_not_an_apple_silicon_mac_is_told_so(studio, monkeypatch):
    monkeypatch.setattr(actionmesh_api, "supported", lambda: False)
    status, told = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": "videos/uploads/x.mp4"})
    assert status == 409 and told["error"] == "Copy a video runs on Apple Silicon Macs only for now."


def test_it_waits_while_another_heavy_job_runs(studio, monkeypatch):
    _, kept = upload(studio, seconds=3)
    monkeypatch.setattr(generate_api, "busy_reason", lambda starting: "a generation is running; wait for it to finish")
    status, told = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": kept["video"]})
    assert status == 409 and "a generation is running" in told["error"]


def test_a_page_on_another_site_cannot_start_it(studio):
    status, _ = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": "v.mp4"},
                     headers={"Origin": "https://evil.example"})
    assert status == 403 and not studio.manager.busy()


# ---------------------------------------------------------------- way one: on a model you have
def test_copy_a_video_onto_a_model_and_find_it_in_the_library(studio):
    _, kept = upload(studio, seconds=3)
    status, started = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": kept["video"], "seconds": 2, "seed": 4})
    assert status == 202, started
    assert started["kind"] == "copy-video" and started["frames"] == 25 and started["seed"] == 4
    assert started["use_limit"] == LIMIT and started["estimate"].startswith("About ")     # said before the long part
    told = wait(studio, started["status_url"])
    assert told["status"] == "done", told
    done = told["last_event"]
    assert done["path"].endswith("knight_20k_kangaroo-hop.glb") and done["use_limit"] == LIMIT
    assert told["made"]["clip"] == "kangaroo-hop" and told["made"]["frames"] == 25 and told["made"]["joints"] == 9
    assets = call(studio, "GET", "/api/assets")[1]["assets"]
    assert len(assets) == 1 and assets[0]["stage"] == "animated" and assets[0]["finished"] == MODEL
    assert assets[0]["clips"] == [{"name": "kangaroo-hop", "file": done["path"]}] and assets[0]["fits_moves"] is False
    assert assets[0]["use_limit"] == LIMIT and assets[0]["copied_video"] is True          # said beside the result
    record = json.loads((studio.output / done["path"]).with_suffix(".provenance.json").read_text())
    assert record["classification"] == "research-only" and record["tool"] == "studio: Copy a video"
    # the same model again is another version, never a silent replacement
    status, again = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": kept["video"], "seconds": 2})
    assert status == 202 and wait(studio, again["status_url"])["status"] == "done"
    assert len(call(studio, "GET", "/api/assets")[1]["assets"]) == 2


def test_an_agents_copy_says_an_agent_asked(studio):
    _, kept = upload(studio, seconds=3)
    _, started = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": kept["video"], "seconds": 2},
                      headers={generate_api.usage_api.CLIENT_HEADER: generate_api.usage_api.AGENT})
    done = wait(studio, started["status_url"])["last_event"]
    record = json.loads((studio.output / done["path"]).with_suffix(".provenance.json").read_text())
    assert record["tool"] == "agent: copy_video"


def test_a_video_the_engine_could_not_follow_is_said_early_and_leaves_nothing(studio):
    _, kept = upload(studio, seconds=3, leaves_at=1.0)
    _, started = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": kept["video"], "seconds": 2})
    told = wait(studio, started["status_url"])
    assert told["status"] == "error" and "The subject leaves the picture 1." in told["last_event"]["message"]
    assert call(studio, "GET", "/api/assets")[1]["assets"][0]["stage"] == "finished"


def test_a_second_copy_waits_for_the_first_and_cancel_stops_it(studio, monkeypatch):
    copy_video_stand_in.install(monkeypatch, "--wait")
    _, kept = upload(studio, seconds=3)
    _, started = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": kept["video"], "seconds": 2})
    status, told = call(studio, "POST", "/api/copy-video", {"model": MODEL, "video": kept["video"], "seconds": 2})
    assert status == 409 and "already running" in told["error"]
    for _ in range(1000):
        if (call(studio, "GET", started["status_url"])[1].get("last_event") or {}).get("phase") == "loading":
            break
        threading.Event().wait(0.02)
    assert call(studio, "POST", f"/api/animate/{started['job_id']}/cancel")[0] == 202
    assert wait(studio, started["status_url"])["status"] == "cancelled"


# ---------------------------------------------------------------- way two, and the canvas
def test_the_first_frame_of_a_video_becomes_a_cut_out_picture(studio):
    _, kept = upload(studio, seconds=3)
    status, started = call(studio, "POST", "/api/tool/frame", {"video": kept["video"], "start": 1})
    assert status == 202
    told = wait(studio, started["status_url"])
    assert told["status"] == "done" and told["picture"].startswith("images/kangaroo-hop__frame__")
    assert (studio.output / told["picture"]).is_file()
    status, told = call(studio, "POST", "/api/tool/frame", {"video": "videos/uploads/none.mp4"})
    assert status == 422 and "not a video in output/" in told["error"]


def test_from_a_video_alone_starts_by_making_its_first_frame_the_picture(studio):
    _, kept = upload(studio, seconds=3)
    body, kind = activity_api.multipart({"title": "Hop", "steps": '["frame"]',
                                         "video_settings": json.dumps({"video": kept["video"], "start": 0.5})}, {})
    status, chain = call(studio, "POST", "/api/chains", raw=body, kind=kind)
    assert status == 202
    mine = wait(studio, f"/api/chains/{chain['id']}")
    assert mine["status"] == "done" and mine["made"]["picture"].startswith("images/kangaroo-hop__frame__")


def run_canvas(studio, graph):
    status, saved = call(studio, "POST", "/api/graphs", graph)
    assert status == 200, saved
    status, run = call(studio, "POST", f"/api/graphs/{saved['id']}/run", {})
    assert status == 202, run
    return wait(studio, f"/api/graph-runs/{run['id']}")


def test_the_canvas_check_says_when_there_is_no_video_and_the_limit_when_there_is(studio):
    _, kept = upload(studio, seconds=3)
    boxes = [{"id": "a1", "type": "asset", "x": 0, "y": 0, "settings": {"file": MODEL}},
             {"id": "c1", "type": "copyvideo", "x": 200, "y": 0, "settings": {}}]
    graph = {"name": "Hop", "nodes": boxes, "edges": [{"from": "a1", "to": "c1"}]}
    status, told = call(studio, "POST", "/api/graphs/check", graph)
    assert status == 422 and told["error"].startswith("Copy a video: there is no video to copy.")
    boxes[1]["settings"] = {"file": kept["video"]}
    status, told = call(studio, "POST", "/api/graphs/check", graph)
    assert status == 200 and told["plan"][-1] == f"Copy a video: {LIMIT}"


def test_a_canvas_line_copies_the_video_onto_your_model(studio):
    _, kept = upload(studio, seconds=3)
    graph = {"name": "Hop", "nodes": [{"id": "a1", "type": "asset", "x": 0, "y": 0, "settings": {"file": MODEL}},
                                      {"id": "c1", "type": "copyvideo", "x": 200, "y": 0,
                                       "settings": {"file": kept["video"], "seconds": 2}}],
             "edges": [{"from": "a1", "to": "c1"}]}
    run = run_canvas(studio, graph)
    assert run["status"] == "done", run
    made = run["results"]["c1"][0]
    assert made["status"] == "done" and made["file"].endswith("knight_20k_kangaroo-hop.glb")
    assert (studio.output / made["file"]).is_file()


def test_a_video_box_alone_hands_on_its_first_frame(studio):
    _, kept = upload(studio, seconds=3)
    graph = {"name": "Frame", "nodes": [{"id": "v1", "type": "video", "x": 0, "y": 0,
                                         "settings": {"file": kept["video"], "start": 1}}], "edges": []}
    run = run_canvas(studio, graph)
    assert run["status"] == "done", run
    assert run["results"]["v1"][0]["file"].startswith("images/kangaroo-hop__frame__")


@pytest.mark.skipif(find_blender() is None, reason="Save as needs Blender")
def test_the_canvas_saves_the_copy_as_fbx_and_the_file_stays_research_only(studio):
    _, kept = upload(studio, seconds=3)
    graph = {"name": "Hop", "nodes": [{"id": "a1", "type": "asset", "x": 0, "y": 0, "settings": {"file": MODEL}},
                                      {"id": "c1", "type": "copyvideo", "x": 200, "y": 0,
                                       "settings": {"file": kept["video"], "seconds": 2}},
                                      {"id": "s1", "type": "saveas", "x": 400, "y": 0, "settings": {"format": "fbx"}}],
             "edges": [{"from": "a1", "to": "c1"}, {"from": "c1", "to": "s1"}]}
    run = run_canvas(studio, graph)
    assert run["status"] == "done", run
    saved = studio.output / run["results"]["s1"][0]["file"]
    assert saved.suffix == ".fbx" and saved.stat().st_size > 1000
    record = json.loads(saved.with_suffix(".provenance.json").read_text())
    assert record["output"]["classification"] == "research-only" and provenance.record_use_limit(record) == LIMIT
    assert record["operation"] == "export" and record["input"]["path"].endswith("knight_20k_kangaroo-hop.glb")


# ----------------------------------------------------------------------------- more than one person

def two_people(studio, tmp_path):
    status, kept = upload(studio, name="Two fighters.mp4", data=two_people_video(tmp_path / "two.mp4").read_bytes())
    assert status == 200, kept
    return kept


def test_the_check_lists_the_people_and_a_start_with_nobody_picked_is_refused_in_words(studio, tmp_path, monkeypatch):
    monkeypatch.setattr(actionmesh_api, "find_people", colour_finder)
    kept = two_people(studio, tmp_path)
    status, told = call(studio, "POST", "/api/copy-video/check", {"video": kept["video"]})
    assert status == 200 and [one["where"] for one in told["people"]] == ["on the left", "on the right"]
    assert told["choose_person"].startswith("There are 2 people in the picture")
    body = {"model": MODEL, "video": kept["video"], "seconds": 2}
    status, told = call(studio, "POST", "/api/copy-video", body)
    assert status == 422 and told["error"].endswith("Pick which one to copy: it can only follow one.")
    assert not studio.manager.busy()
    status, started = call(studio, "POST", "/api/copy-video", {**body, "person": 1})
    assert status == 202 and started["person"] == 1
    assert wait(studio, started["status_url"])["person"] == 1


def test_a_canvas_with_two_people_and_nobody_picked_is_refused_before_anything_runs(studio, tmp_path, monkeypatch):
    monkeypatch.setattr(actionmesh_api, "find_people", colour_finder)
    kept = two_people(studio, tmp_path)
    boxes = [{"id": "a1", "type": "asset", "x": 0, "y": 0, "settings": {"file": MODEL}},
             {"id": "c1", "type": "copyvideo", "x": 200, "y": 0, "settings": {"file": kept["video"], "seconds": 2}}]
    graph = {"name": "Fight", "nodes": boxes, "edges": [{"from": "a1", "to": "c1"}]}
    status, told = call(studio, "POST", "/api/graphs/check", graph)
    assert status == 422 and told["error"] == (
        "There are 2 people in the picture: 1 on the left, 2 on the right. Pick which one to copy: it can only follow one. "
        "Set Who to copy on the Video or Copy a video box.")
    _, saved = call(studio, "POST", "/api/graphs", graph)
    status, told = call(studio, "POST", f"/api/graphs/{saved['id']}/run", {})
    assert status == 422 and "Pick which one to copy" in told["error"] and not studio.manager.busy()
    boxes[1]["settings"]["person"] = 2
    status, told = call(studio, "POST", "/api/graphs/check", graph)
    assert status == 200, told
    run = run_canvas(studio, graph)
    assert run["status"] == "done", run
    record = json.loads((studio.output / run["results"]["c1"][0]["file"]).with_suffix(".provenance.json").read_text())
    assert record["video"]["person"]["number"] == 2


def test_the_first_frame_tool_takes_the_person(studio, tmp_path, monkeypatch):
    monkeypatch.setattr(actionmesh_api, "find_people", colour_finder)
    kept = two_people(studio, tmp_path)
    status, job = call(studio, "POST", "/api/tool/frame", {"video": kept["video"]})
    assert status == 202, job
    assert "Pick which one to copy" in wait(studio, f"/api/tool/{job['job_id']}/status")["error"]
    status, job = call(studio, "POST", "/api/tool/frame", {"video": kept["video"], "person": 2})
    assert wait(studio, f"/api/tool/{job['job_id']}/status")["status"] == "done"


# ----------------------------------------------------------------------------- a clear moment

def hands_on_the_body(studio, tmp_path, monkeypatch, **video):
    monkeypatch.setattr(actionmesh_api, "find_people", colour_finder)
    monkeypatch.setattr(actionmesh_api, "find_joints", drawn_joints)
    status, kept = upload(studio, name="Standing.mp4", data=hands_video(tmp_path / "hands.mp4", **video).read_bytes())
    assert status == 200, kept
    return kept["video"]


def test_a_clear_moment_is_answered_and_a_bad_request_is_refused_in_words(studio, tmp_path, monkeypatch):
    video = hands_on_the_body(studio, tmp_path, monkeypatch)
    status, told = call(studio, "POST", "/api/copy-video/check", {"video": video})
    assert status == 200 and told["hands_over_body"] == [1]
    status, told = call(studio, "POST", "/api/copy-video/clear-moment", {"video": video})
    assert status == 200 and told["pose_at"] == 2.1
    assert not studio.manager.busy()
    for body, words in (({"video": "../secret.mp4"}, "video"), ({}, "pick a video"), ({"video": video, "start": 40}, "The video is")):
        status, told = call(studio, "POST", "/api/copy-video/clear-moment", body)
        assert status == 422 and words in told["error"], told


def test_checking_a_canvas_says_what_to_set_and_never_refuses_for_it(studio, tmp_path, monkeypatch):
    video = hands_on_the_body(studio, tmp_path, monkeypatch, other="swaps")

    def graph(**settings):
        boxes = [{"id": "v1", "type": "video", "x": 0, "y": 0, "settings": {"file": video, "person": 1, **settings}},
                 {"id": "m1", "type": "model", "x": 200, "y": 0, "settings": {"engine": "pixal3d"}},
                 {"id": "c1", "type": "copyvideo", "x": 400, "y": 0, "settings": {}}]
        return {"name": "Fight", "nodes": boxes, "edges": [{"from": "v1", "to": "m1"}, {"from": "m1", "to": "c1"}]}
    status, told = call(studio, "POST", "/api/graphs/check", graph(seconds=5))
    assert status == 200, told
    assert told["plan"][-1] == ("A hand overlaps the body at the start, so it may stretch when it moves away. Both hands are clear at "
                                "2.1 s. The 3D model can be built from there, and the whole part is still copied. To do that, set Build "
                                "model from to 2.1 on the Video box.")
    status, told = call(studio, "POST", "/api/graphs/check", graph(seconds=5, pose_at=40))
    assert status == 422 and told["error"] == ("The video is 6.0 s long, so the model cannot be built from 40 s. "
                                               "Set Build model from on the Video box.")
    status, told = call(studio, "POST", "/api/graphs/check", graph(seconds=5, pose_at=2.1))
    assert status == 200 and not any("hand" in line for line in told["plan"])
