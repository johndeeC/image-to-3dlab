"""The studio's own side of the helper machine: the Setup page's routes (/api/helpers/*),
"Run on" for a picture, and `serve.py` opening the helper door. The real studio handler and the
real helper door run in this process, with a real worker between them."""

from __future__ import annotations

import functools
import http.client
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import generate_api
import helper_api
import pytest
import serve
from PIL import Image

from image_to_3dlab import helper_auth, helper_worker
from image_to_3dlab.helper_jobs import Board

pictures = generate_api.image_api       # the very module the studio's routes use
STUDIO_KEY = "s3cret-studio-key-for-tests"
SD_CLI = r"""
import sys
from PIL import Image
args = sys.argv[1:]
steps = int(args[args.index("--steps") + 1])
for i in range(1, steps + 1):
    print(f"  |==========| {i}/{steps} - 0.01s/it", flush=True)
Image.new("RGB", (64, 64), (20, 120, 200)).save(args[args.index("-o") + 1])
"""


@pytest.fixture
def the(tmp_path, monkeypatch):
    """The studio's helper listener, on loopback, with its book in a temp folder."""
    listener = helper_api.HelperListener(Board(tmp_path / "output" / ".helpers.json"), port=0, poll_seconds=0.05,
                                         environ={"I3D_HELPER_HOST": "127.0.0.1"})
    monkeypatch.setattr(helper_api, "_LISTENER", listener)
    monkeypatch.setattr(pictures, "MANAGER", pictures.ImageJobManager(output_root=tmp_path / "output" / "images"))
    yield listener
    listener.stop()


def start_studio(tmp_path, monkeypatch, token):
    monkeypatch.setattr(generate_api.Handler, "studio_token", token)
    monkeypatch.setattr(generate_api.usage_api, "note_request", lambda *a, **k: None)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(generate_api.Handler, directory=str(tmp_path)))
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    return httpd, thread


@pytest.fixture
def studio(tmp_path, monkeypatch, the):
    httpd, thread = start_studio(tmp_path, monkeypatch, None)
    yield httpd
    httpd.shutdown()
    httpd.server_close()
    thread.join()


def call(httpd, method, path, body=None, headers=None):
    sent = {"X-AssetFurnace-Request": "studio", "Content-Type": "application/json", **(headers or {})}
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=40)
    try:
        conn.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=sent)
        response = conn.getresponse()
        data = response.read()
        return response.status, json.loads(data) if data[:1] == b"{" else data
    finally:
        conn.close()


def add_helper(studio, the, tmp_path, runners=None):
    """Switch on, add a helper in the studio, pair a real worker with the key it showed."""
    assert call(studio, "POST", "/api/helpers/listen", {"on": True})[0] == 200
    status, told = call(studio, "POST", "/api/helpers/add", {})
    assert status == 200
    added = told["added"]
    runners = runners or {"test": helper_worker.EchoRunner()}

    def make(address, key, **kw):
        return helper_worker.Worker(address, key, runners=runners, work_root=tmp_path / "pc" / "work",
                                    family="windows", platform="nvidia", beat=0.01,
                                    awake=helper_worker.contextlib.nullcontext, **kw)

    lines: list[str] = []
    state = tmp_path / "pc" / ".helper-worker.json"
    assert helper_worker.pair(ask=lambda p: added["address"] if "Address" in p else "Den PC",
                              ask_hidden=lambda p: added["key"], say=lines.append, path=state, make=make) == 0
    saved = helper_worker.load_state(state)
    return added, make(saved["address"], saved["key"], name=saved["name"], say=lines.append)


# --------------------------------------------------------------------------- the Setup page's routes
def test_nothing_listens_until_the_switch_is_on(studio, the):
    assert call(studio, "GET", "/api/helpers") == (200, {
        "listening": False, "address": None, "port": 0, "error": None, "helpers": [], "switched_on": False})
    status, told = call(studio, "POST", "/api/helpers/add", {})
    assert status == 409 and told["error"] == "Switch on Listen for helpers first." and told["helpers"] == []
    status, told = call(studio, "POST", "/api/helpers/listen", {"on": True})
    assert status == 200 and told["listening"] is True and told["switched_on"] is True
    assert told["address"] == f"http://127.0.0.1:{the.server.server_port}"
    status, told = call(studio, "POST", "/api/helpers/listen", {"on": False})
    assert status == 200 and told["listening"] is False and the.server is None and the.board.listen is False


def test_the_switch_says_why_when_this_mac_is_on_no_home_network(studio, the, monkeypatch):
    the.environ = {}
    monkeypatch.setattr(helper_api, "wifi_address", lambda: "8.8.8.8")
    status, told = call(studio, "POST", "/api/helpers/listen", {"on": True})
    assert status == 409 and "home Wi-Fi address" in told["error"] and told["listening"] is False


def test_adding_a_helper_shows_its_key_once_and_only_then(studio, the):
    call(studio, "POST", "/api/helpers/listen", {"on": True})
    status, told = call(studio, "POST", "/api/helpers/add", {})
    added = told["added"]
    key = helper_auth.clean_key(added["key"])
    assert status == 200 and added["key"] == helper_auth.show_key(key) and len(added["key"]) == 30
    assert added["address"] == the.status()["address"] and added["id"] == helper_auth.helper_id(key)
    assert told["helpers"] == [{"id": added["id"], "name": "New helper", "paired": False, "state": "waiting",
                                "platform": "other", "system": "other", "engines": [], "busy": False}]
    for later in (call(studio, "GET", "/api/helpers")[1], generate_api.helper_api.payload()):
        text = json.dumps(later)
        assert key not in text and added["key"] not in text and "key" not in text


def test_the_helper_routes_are_behind_the_studios_own_guard(studio, the, tmp_path, monkeypatch):
    for path in ("/api/helpers/listen", "/api/helpers/add", "/api/helpers/abc/test", "/api/helpers/abc/forget"):
        status, _ = call(studio, "POST", path, {"on": True}, {"X-AssetFurnace-Request": ""})
        assert status == 403, path                              # no studio header: a forged request
        status, _ = call(studio, "POST", path, {"on": True}, {"Origin": "http://evil.example"})
        assert status == 403, path
    assert the.status()["listening"] is False and the.board.listing() == []
    keyed, thread = start_studio(tmp_path, monkeypatch, STUDIO_KEY)
    try:
        assert call(keyed, "GET", "/api/helpers")[0] == 401
        assert call(keyed, "POST", "/api/helpers/listen", {"on": True})[0] == 401
        assert call(keyed, "GET", "/api/helpers", headers={"Authorization": f"Bearer {STUDIO_KEY}"})[0] == 200
    finally:
        keyed.shutdown()
        keyed.server_close()
        thread.join()
    assert the.status()["listening"] is False


def test_test_and_forget_from_the_studio(studio, the, tmp_path):
    added, worker = add_helper(studio, the, tmp_path)
    status, told = call(studio, "GET", "/api/helpers")
    assert told["helpers"][0]["name"] == "Den PC" and told["helpers"][0]["state"] == "connected"
    done = []
    working = threading.Thread(target=lambda: done.append(worker.once()))
    answer = {}
    testing = threading.Thread(target=lambda: answer.update(call(studio, "POST", f"/api/helpers/{added['id']}/test", {})[1]))
    testing.start()
    while not the.board.jobs:                                   # until the test's job is on the board
        pass
    working.start()
    working.join(30)
    testing.join(30)
    assert done == ["done"] and answer["test"]["ok"] is True
    assert answer["test"]["words"].startswith("Sent 64 KB to Den PC and back in ")
    status, told = call(studio, "POST", f"/api/helpers/{added['id']}/forget", {})
    assert status == 200 and told["helpers"] == [] and told["listening"] is True and told["address"] == added["address"]
    assert call(studio, "POST", f"/api/helpers/{added['id']}/forget", {})[0] == 404
    with pytest.raises(helper_worker.Untrusted, match="pair again"):
        worker.once()                                           # its key stopped working at once
    status, told = call(studio, "POST", f"/api/helpers/{added['id']}/test", {})
    assert status == 200 and told["test"] == {"ok": False, "words": "That helper is not paired with this Mac."}


# --------------------------------------------------------------------------- Run on, for a picture
@pytest.fixture
def sd_cli(monkeypatch):
    real_build = pictures.build_command
    monkeypatch.setattr(pictures, "build_command",
                        lambda *a, **k: [sys.executable, "-c", SD_CLI, *real_build(*a, **k)[1:]])
    monkeypatch.setattr(pictures, "resolve_weights", lambda engine=None: {
        "diffusion_model": Path("/w/dit.gguf"), "llm": Path("/w/llm.gguf"), "vae": Path("/w/vae.safetensors")})
    monkeypatch.setattr(pictures, "is_installed", lambda engine=None: engine.id == "flux")


def wait_for(job, done) -> None:
    with job.condition:
        assert job.condition.wait_for(lambda: done(job), timeout=30), job.describe()


def test_a_picture_run_on_a_helper_through_the_studio(studio, the, tmp_path, sd_cli, monkeypatch):
    runners = {"flux": helper_worker.PictureRunner("flux", lambda: pictures), "test": helper_worker.EchoRunner()}
    added, worker = add_helper(studio, the, tmp_path, runners)
    # this Mac has no sd-cli at all, and is busy with a picture of its own: neither matters
    monkeypatch.setattr(pictures, "BINARY", tmp_path / "no-such-sd-cli")
    own = pictures.MANAGER.create("this Mac's own picture", pictures.clean_settings({}))
    own.status = "running"
    assert generate_api.busy_reason("generate") == "a picture is being made; wait for it to finish"

    status, started = call(studio, "POST", "/api/image", {"prompt": "a red barrel", "run_on": added["id"],
                                                          "settings": {"steps": 3, "seed": 7}, "picture_only": True})
    assert status == 202 and started["ran_on"] == "Den PC" and started["settings"]["steps"] == 3
    job = pictures.MANAGER.jobs[started["job_id"]]
    assert job.engine is pictures.FLUX, "the engine the helper has"
    assert pictures.MANAGER.active == own.id, "the helper's job did not take this Mac's slot"
    wait_for(job, lambda j: bool(j.events))
    status, seen = call(studio, "GET", started["status_url"])
    assert seen["status"] == "running" and seen["ran_on"] == "Den PC" and seen["last_event"]["message"] == "Waiting for Den PC"

    assert worker.once() == "done"
    wait_for(job, lambda j: j.status in ("done", "error"))
    status, seen = call(studio, "GET", started["status_url"])
    assert seen["status"] == "done" and seen["picture"].startswith("images/a-red-barrel__") and seen["lost_helper"] is None
    status, data = call(studio, "GET", f"/api/image/{job.id}/result.png")
    assert status == 200 and data[:8] == b"\x89PNG\r\n\x1a\n"
    with Image.open(job.output_path) as picture:
        assert picture.size == (64, 64)
    record = json.loads(job.output_path.with_suffix(".provenance.json").read_text(encoding="utf-8"))
    assert record["ran_on"]["helper"] == "Den PC" and record["model"]["runtime"] == "stable-diffusion.cpp (CUDA)"
    assert record["license"]["classification"] == "commercial-clear" and record["settings"]["steps"] == 3
    assert job.output_path.is_relative_to(tmp_path / "output" / "images")


def test_run_on_says_plainly_why_a_helper_cannot_take_it(studio, the, tmp_path, monkeypatch):
    added, _worker = add_helper(studio, the, tmp_path)           # this helper only does Test: no picture engine
    ask = {"prompt": "a red barrel", "run_on": added["id"]}
    status, told = call(studio, "POST", "/api/image", ask)
    assert status == 409 and "Den PC does not have" in told["error"] and "installed. Install it there" in told["error"]
    assert call(studio, "POST", "/api/image", {**ask, "engine": "qwen"}) == (
        409, {"error": "That picture engine runs on this Mac only for now."})
    assert call(studio, "POST", "/api/image", {**ask, "run_on": "0" * 16}) == (
        409, {"error": "That helper is not paired with this Mac."})
    assert pictures.MANAGER.jobs == {}, "a refused job is not listed"
    # "Whichever is free" with no helper that can draw: this Mac, by its usual road (here: sd-cli is missing)
    monkeypatch.setattr(pictures, "BINARY", tmp_path / "no-such-sd-cli")
    status, told = call(studio, "POST", "/api/image", {**ask, "run_on": "any"})
    assert status == 503 and told["needs_setup"] is True
    status, told = call(studio, "POST", "/api/image", {"prompt": "a red barrel", "run_on": "mac"})
    assert status == 503, "This Mac means this Mac"


def test_the_catalogue_tells_create_about_helpers_without_a_key(the, monkeypatch):
    monkeypatch.setattr(generate_api, "catalog_status", lambda: {"backends": [], "host": {"id": "apple-silicon"}})
    monkeypatch.setattr(generate_api, "running_payload", lambda: None)
    monkeypatch.setattr(generate_api, "front_back_status", dict)
    monkeypatch.setattr(generate_api, "picture_engines_payload", list)
    _public, key = the.board.add("Den PC")
    told = generate_api.catalog_payload()["helpers"]
    assert told["helpers"][0]["name"] == "Den PC" and told["listening"] is False
    assert key not in json.dumps(told)


# --------------------------------------------------------------------------- serve.py
def test_the_studio_opens_the_helper_door_only_if_it_was_left_switched_on(tmp_path):
    said = []

    def say(line, flush=False):
        said.append(line)

    board = Board(tmp_path / ".helpers.json")
    off = helper_api.HelperListener(board, port=0, environ={"I3D_HELPER_HOST": "127.0.0.1"})
    assert serve.start_helpers(0, off, say) is off
    assert off.status()["listening"] is False and said == [], "off: no socket, and nothing to say"
    board.set_listen(True)
    on = helper_api.HelperListener(Board(tmp_path / ".helpers.json"), port=1, environ={"I3D_HELPER_HOST": "127.0.0.1"})
    try:
        serve.start_helpers(0, on, say)
        assert on.status()["listening"] is True and on.server.server_address[0] == "127.0.0.1"
        assert said == [f"listening for helpers on http://127.0.0.1:{on.server.server_port}"]
    finally:
        on.stop()


def test_a_studio_off_the_home_network_starts_without_the_helper_door(tmp_path, monkeypatch):
    said = []
    board = Board(tmp_path / ".helpers.json")
    board.set_listen(True)
    monkeypatch.setattr(helper_api, "wifi_address", lambda: "203.0.113.9")
    the = helper_api.HelperListener(board, environ={})
    serve.start_helpers(0, the, lambda line, flush=False: said.append(line))
    assert the.status()["listening"] is False
    assert len(said) == 1 and said[0].startswith("not listening for helpers: ") and "home Wi-Fi address" in said[0]


def test_the_studio_itself_never_listens_on_the_helper_port_or_the_reverse():
    """Two listeners, two handlers: serve.py gives the studio's handler to the studio's port only."""
    import inspect

    main = inspect.getsource(serve.main)
    assert "ThreadingHTTPServer((args.host, args.port), handler)" in main
    assert "helper_port" in main and "start_helpers(args.helper_port)" in main
    assert "Handler" not in inspect.getsource(serve.start_helpers)
    assert not issubclass(helper_api.HelperHandler, generate_api.Handler)
    assert serve.helper_api.PORT == 8778
