"""The move maker's endpoints (viewer/generate_api.py), over real HTTP against the real handler.

No engine is started: the runner's command is replaced by a stand-in that saves each try through
the shipped library code and prints what the real runner prints. Everything else is real: the
request guard, the refusals, the Animate job that carries it, and Your moves afterwards.
"""

from __future__ import annotations

import functools
import http.client
import json
import sys
import textwrap
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "viewer")]

import autorig_api
import generate_api
import moves_api

from image_to_3dlab import moves

ASK = {"description": "a person waves hello with the right hand", "seconds": 3, "seed": 5, "tries": 2}

# What scripts/moves_generate.py does, without a model: the same arguments, the same library
# call, the same lines on standard output.
STAND_IN = textwrap.dedent('''
    import argparse, json, sys, time
    sys.path[:0] = [{repo!r}, {viewer!r}]
    import numpy as np
    import moves_api
    from image_to_3dlab import moves
    p = argparse.ArgumentParser()
    for name in ("engine", "description", "seconds", "tries", "seed", "steps", "name", "out", "tool"):
        p.add_argument("--" + name)
    p.add_argument("--repeats", action="store_true")
    p.add_argument("--in-place", action="store_true")
    a = p.parse_args()
    engine = moves_api.KIMODO
    request = moves_api.clean_request({{"description": a.description, "seconds": float(a.seconds), "tries": int(a.tries),
                                       "seed": int(a.seed), "steps": int(a.steps), "name": a.name,
                                       "repeats": a.repeats, "in_place": a.in_place}}, engine)
    print(json.dumps({{"event": "loading"}}), flush=True)
    if {wait!r}:
        time.sleep(60)
    frames = request["frames"]
    for number, label in enumerate(moves_api.try_labels(request["label"], request["tries"]), start=1):
        turns = np.tile(np.eye(3, dtype=np.float32), (frames, 77, 1, 1))
        joints = np.zeros((frames, 77, 3), np.float32)
        print(json.dumps({{"event": "step", "number": number, "step": 100, "total": 100}}), flush=True)
        made = moves.write_move(a.out, moves.pack_clip(turns, joints), label=label, description=request["prompt"],
                                loop=request["repeats"], in_place=request["in_place"],
                                seed=moves_api.try_seed(request["seed"], number),
                                licences=[moves_api.move_licence(engine)], source=moves_api.SOURCE, tool=a.tool,
                                engine=moves_api.engine_block(engine), extra=moves_api.record_extra(engine, request, number, "mps"))
        print(json.dumps({{"event": "move", "number": number, "seed": request["seed"] + number - 1, **{{k: made[k] for k in
              ("id", "label", "seconds", "frames", "licence", "checked")}}}}), flush=True)
    print(json.dumps({{"event": "done", "moves": request["tries"]}}), flush=True)
''')


@pytest.fixture
def studio(tmp_path, monkeypatch):
    output = tmp_path / "output"
    manager = autorig_api.AnimateJobManager(output / "animate", activity_root=output)
    monkeypatch.setattr(generate_api, "ANIMATE_JOBS", manager)
    monkeypatch.setattr(autorig_api, "ANIMATE_JOBS", manager)
    monkeypatch.setattr(moves_api, "missing", lambda engine=moves_api.KIMODO, hub=None: [])
    monkeypatch.setattr(generate_api, "OUTPUT_ROOT", output)
    monkeypatch.setattr(generate_api.usage_api, "note_request", lambda *a, **k: None)
    monkeypatch.setattr(generate_api, "busy_reason", lambda starting: None)
    script = tmp_path / "stand_in.py"

    def stand_in(request, out, engine=moves_api.KIMODO, tool=moves_api.STUDIO_TOOL, wait=False):
        script.write_text(STAND_IN.format(repo=str(REPO), viewer=str(REPO / "viewer"), wait=wait))
        return [sys.executable, str(script), *REAL_COMMAND(request, out, engine, tool)[2:]]

    monkeypatch.setattr(moves_api, "build_command", stand_in)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(generate_api.Handler, directory=str(tmp_path)))
    httpd.manager, httpd.stand_in = manager, stand_in
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()
    thread.join()


REAL_COMMAND = moves_api.build_command


def call(httpd, method, path, body=None, headers=None):
    sent = {"Origin": f"http://127.0.0.1:{httpd.server_port}", "X-AssetFurnace-Request": "studio",
            "Content-Type": "application/json", **(headers or {})}
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=10)
    try:
        conn.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=sent)
        response = conn.getresponse()
        raw = response.read()
        kind = response.getheader("Content-Type") or ""
        return response.status, (json.loads(raw) if "json" in kind and raw else raw), kind
    finally:
        conn.close()


def wait_done(httpd, job_id):
    for _ in range(500):
        _, told, _ = call(httpd, "GET", f"/api/animate/{job_id}/status")
        if told["status"] in {"done", "error", "cancelled"}:
            return told
        threading.Event().wait(0.02)
    raise AssertionError("the job never ended")


def test_the_form_is_told_the_limits_and_the_words(studio):
    status, told, _ = call(studio, "GET", "/api/moves/defaults")
    assert status == 200 and told["installed"] is True and told["name"] == "Move maker"
    assert told["limits"]["min_seconds"] == 1 and told["limits"]["max_seconds"] == 10 and told["limits"]["tries"] == 1
    assert told["repeats"]["hint"] == "Loops round and round, like a walk. Leave off for a one-off like a jump."
    # the Animate step reads the same thing in its one answer
    assert call(studio, "GET", "/api/animate/models")[1]["move_maker"] == told


def test_describe_a_move_and_find_it_in_your_moves(studio, tmp_path):
    status, started, _ = call(studio, "POST", "/api/moves", {**ASK, "repeats": True})
    assert status == 202 and started["kind"] == "make-move" and started["tries"] == 2 and started["seed"] == 5
    assert started["seconds"] == 3.0 and started["repeats"] is True and started["in_place"] is False
    assert started["status_url"] == f"/api/animate/{started['job_id']}/status"     # it is an Animate job
    told = wait_done(studio, started["job_id"])
    assert told["status"] == "done" and told["kind"] == "make-move" and told["description"] == ASK["description"]
    assert [m["label"] for m in told["moves"]] == ["Waves hello with the right hand",
                                                   "Waves hello with the right hand 2"]
    assert told["last_event"]["phase"] == "done" and told["last_event"]["overall_pct"] == 100
    assert told["last_event"]["message"] == "Made 2 moves. They are in Your moves."

    yours = call(studio, "GET", "/api/animate/models")[1]["your_moves"]
    assert {m["id"] for m in yours} == {m["id"] for m in told["moves"]}
    for move in yours:
        assert move["list"] == "yours" and move["checked"] is True and move["loop"] is True
        assert move["source"] == "made here" and "NVIDIA Open Model License" in move["licence"]
    record = moves.read_move(tmp_path / "output" / "moves", told["moves"][0]["id"])
    assert record["tool"] == "studio: Describe a move" and record["seed"] == 5
    assert record["licences"][0]["classification"] == "commercial-conditional"
    # Animate can play it, and a character it is played on is mixed by the repo's rule
    found = autorig_api.find_move(record["id"], library=tmp_path / "output" / "moves")
    assert found["list"] == "yours" and found["loop"] is True and found["made_with"] == moves_api.KIMODO.label
    same = autorig_api.animation_record({"classification": "commercial-conditional", "license": {"name": "X"}},
                                        found, 0.0)
    clear = autorig_api.animation_record({"classification": "commercial-clear", "license": {"name": "MIT"}},
                                         found, 0.0)
    assert same["classification"] == "commercial-conditional" and same["license"] == {"name": "X"}
    assert clear["classification"] == "unverified" and clear["license"]["verified"] is False
    assert clear["motion"]["license"]["classification"] == "commercial-conditional"


def test_an_agents_move_says_an_agent_asked(studio, tmp_path):
    _, started, _ = call(studio, "POST", "/api/moves", {**ASK, "tries": 1}, {"X-AssetFurnace-Client": "agent"})
    told = wait_done(studio, started["job_id"])
    assert moves.read_move(tmp_path / "output" / "moves", told["moves"][0]["id"])["tool"] == "agent: make_move"


@pytest.mark.parametrize("body, why", [
    ({**ASK, "description": ""}, "describe the move first"),
    ({**ASK, "engine": "mixamo"}, "no move engine"),
    ({**ASK, "seconds": 60}, "from 1 to 10 seconds long"),
    ({**ASK, "tries": 9}, "between 1 and 4 tries"),
    ({**ASK, "steps": 1000}, "between 10 and 200"),
    ({**ASK, "repeats": "yes"}, "repeats is on or off"),
])
def test_a_request_past_the_limits_is_refused_and_nothing_starts(studio, body, why):
    status, told, _ = call(studio, "POST", "/api/moves", body)
    assert status == 422 and why in told["error"]
    assert studio.manager.jobs == {}


def test_with_the_engine_missing_it_points_at_setup_names_the_size_and_downloads_nothing(studio, monkeypatch):
    absent = ["the text reader (Meta Llama 3) (16.06 GB)"]
    monkeypatch.setattr(moves_api, "missing", lambda engine=moves_api.KIMODO, hub=None: absent)
    monkeypatch.setattr(moves_api.subprocess, "Popen", lambda *a, **k: pytest.fail("started something"))
    status, told, _ = call(studio, "POST", "/api/moves", ASK)
    assert status == 503 and told["needs_setup"] is True and told["setup_id"] == "move-maker"
    assert "Open Setup" in told["error"] and told["missing"] == absent and told["download_size"] == "17.5 GB"
    assert studio.manager.jobs == {} and generate_api.SETUP_ACTIVE is None and generate_api.DOWNLOADS == {}
    told = call(studio, "GET", "/api/moves/defaults")[1]
    assert told["installed"] is False and "17.5 GB" in told["not_installed"] and "Setup" in told["not_installed"]


def test_it_waits_while_another_heavy_job_runs(studio, monkeypatch):
    monkeypatch.setattr(generate_api, "busy_reason", lambda starting: "a picture is being made; wait for it to finish"
                        if starting == "animate" else None)
    status, told, _ = call(studio, "POST", "/api/moves", ASK)
    assert status == 409 and "a picture is being made" in told["error"] and studio.manager.jobs == {}


def test_other_heavy_jobs_wait_while_a_move_is_made(studio, monkeypatch):
    monkeypatch.undo()                                       # the real busy rule, the real manager's name
    assert "move maker" in generate_api.BUSY_WORDS["animate"]
    manager = autorig_api.AnimateJobManager(Path(studio.manager.output_root))
    monkeypatch.setattr(generate_api, "ANIMATE_JOBS", manager)
    monkeypatch.setattr(autorig_api, "ANIMATE_JOBS", manager)
    job = moves_api.create_job(ASK, manager=manager)
    try:
        assert generate_api.busy_reason("generate") == "an auto-rig, an animation, the move maker or Copy a video is running; " \
                                                      "wait for it to finish"
        assert generate_api.busy_reason("sound") is not None and generate_api.busy_reason("animate") is None
    finally:
        manager.finish(job)
    assert generate_api.busy_reason("generate") is None


def test_a_second_move_waits_for_the_first_and_cancel_stops_it(studio, monkeypatch):
    monkeypatch.setattr(moves_api, "build_command", functools.partial(studio.stand_in, wait=True))
    _, started, _ = call(studio, "POST", "/api/moves", ASK)
    status, told, _ = call(studio, "POST", "/api/moves", ASK)
    assert status == 409 and "already running" in told["error"]
    for _ in range(500):                                    # until the runner is really going
        if (call(studio, "GET", f"/api/animate/{started['job_id']}/status")[1]["last_event"] or {}).get("phase") == "loading":
            break
        threading.Event().wait(0.02)
    status, told, _ = call(studio, "POST", f"/api/animate/{started['job_id']}/cancel")
    assert status == 202
    assert wait_done(studio, started["job_id"])["status"] == "cancelled"
    assert moves.list_moves(Path(studio.manager.moves_root)) == []


def test_a_page_on_another_site_cannot_start_the_move_maker(studio):
    status, _, _ = call(studio, "POST", "/api/moves", ASK, {"Origin": "https://evil.example"})
    assert status == 403 and studio.manager.jobs == {}
