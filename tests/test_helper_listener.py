"""The helper machine's door on the Mac (viewer/helper_api.py), over real HTTP in this process.

Two servers run side by side, as in the studio: the helper door and the studio itself. The
tests check that neither opens for the other's key, that the helper door serves no file and
no studio route, and that a signed call that is wrong in any way is refused.
"""

from __future__ import annotations

import functools
import hashlib
import http.client
import inspect
import io
import json
import re
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import generate_api
import helper_api
import pytest
from PIL import Image

from image_to_3dlab import helper_auth as auth
from image_to_3dlab.helper_jobs import Board

REPO = Path(__file__).resolve().parents[1]
STUDIO_KEY = "s3cret-studio-key-for-tests"
OPTIONS = {"prompt": "a red barrel", "negative_prompt": "", "width": 1024, "height": 1024, "steps": 4,
           "cfg_scale": 1.0, "sampler": "euler", "seed": 42}


class Clock:
    def __init__(self):
        self.at = 1_800_000_000.0

    def __call__(self) -> float:
        return self.at


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 10, 10)).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def board(tmp_path, clock):
    return Board(tmp_path / ".helpers.json", now=clock)


@pytest.fixture
def notes():
    return []


@pytest.fixture
def door(board, clock, notes):
    server = helper_api.HelperServer(("127.0.0.1", 0), board, poll_seconds=0, now=clock, note=notes.append,
                                     loopback_ok=True)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join()


def start_studio(tmp_path, monkeypatch, token):
    (tmp_path / "viewer").mkdir(exist_ok=True)
    (tmp_path / "viewer" / "page.html").write_text("<p>studio</p>", encoding="utf-8")
    monkeypatch.setattr(generate_api.Handler, "studio_token", token)
    monkeypatch.setattr(generate_api.usage_api, "note_request", lambda *a, **k: None)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(generate_api.Handler, directory=str(tmp_path)))
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    return httpd, thread


@pytest.fixture
def studio(tmp_path, monkeypatch):
    httpd, thread = start_studio(tmp_path, monkeypatch, None)
    yield httpd
    httpd.shutdown()
    httpd.server_close()
    thread.join()


@pytest.fixture
def keyed_studio(tmp_path, monkeypatch):
    httpd, thread = start_studio(tmp_path, monkeypatch, STUDIO_KEY)
    yield httpd
    httpd.shutdown()
    httpd.server_close()
    thread.join()


def raw(port: int, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


class Helper:
    """A helper as the wire sees it, signing with the real functions."""

    def __init__(self, door, key: str, clock):
        self.port, self.key, self.clock = door.server_port, key, clock
        self.session, self.counter = auth.NO_SESSION, 0

    def headers(self, method: str, path: str, body: bytes = b"", **change) -> dict[str, str]:
        given = {"session": self.session, "counter": self.counter, "now": self.clock(), **change}
        key = given.pop("key", self.key)
        return auth.sign_request(key, method=method, path=path, body=body, **given)

    def send(self, method: str, path: str, body: bytes = b"", headers: dict | None = None):
        """One signed call. Returns (status, value); a signed answer is checked like the worker would."""
        if headers is None:
            if self.session != auth.NO_SESSION:
                self.counter += 1
            headers = self.headers(method, path, body)
        status, answered, data = raw(self.port, method, path, body if method == "POST" else None, headers)
        if "X-Helper-Signature" in answered:
            auth.check_answer(self.key, session=headers[auth.H_SESSION], counter=int(headers[auth.H_COUNTER]),
                              nonce=headers[auth.H_NONCE], status=status, headers=answered, body=data,
                              now=self.clock())
            signed = True
        else:
            signed = False
        value = json.loads(data) if data[:1] in (b"{", b"[") else data
        return status, value, signed

    def post(self, path: str, said: dict | bytes | None = None):
        body = said if isinstance(said, bytes) else json.dumps(said or {}).encode()
        return self.send("POST", f"/helper/v1/{path}", body)

    def hello(self, pair: bool = True, engines=("flux", "test"), name: str = "Den PC"):
        self.session, self.counter = auth.NO_SESSION, 0
        status, value, signed = self.post("hello", {"pair": pair, "name": name, "platform": "nvidia",
                                                    "system": "windows", "engines": list(engines)})
        if status == 200:
            self.session = value["session"]
        return status, value, signed


@pytest.fixture
def helper(door, board, clock):
    _public, key = board.add()
    one = Helper(door, key, clock)
    assert one.hello()[0] == 200
    return one


def helper_id(helper: Helper) -> str:
    return auth.helper_id(helper.key)


def running(board, helper):
    job = board.offer(helper_id(helper), "flux", OPTIONS)
    status, value, _ = helper.post("work", {"engines": ["flux", "test"]})
    assert status == 200 and value["job"]["id"] == job.id
    assert helper.post(f"jobs/{job.id}/progress", {"step": 0, "total": 0})[0] == 200
    return job


# --------------------------------------------------------------------------- nothing but its own routes
def test_the_helper_door_is_not_a_file_server_at_all():
    assert not issubclass(helper_api.HelperHandler, SimpleHTTPRequestHandler)
    assert not issubclass(helper_api.HelperHandler, generate_api.Handler)
    source = inspect.getsource(helper_api.HelperHandler) + inspect.getsource(helper_api.HelperServer)
    for word in ("read_bytes", "read_text", "Path(", "translate_path", "send_head(", "directory", "os."):
        assert word not in source, word
    assert not re.search(r"(?<![.\w])open\(", source), "no file is opened anywhere in the door"


@pytest.mark.parametrize("path", [
    "/", "/CLAUDE.md", "/README.md", "/lab", "/viewer/studio.html", "/viewer/serve.py", "/viewer/studio/setup.js",
    "/pyproject.toml", "/.git/config", "/.env", "/output/.helpers.json", "/output/.studio-token",
    "/api/catalog", "/api/helpers", "/api/image", "/api/chains", "/api/setup/run",
    "/helper", "/helper/v1", "/helper/v1/", "/helper/v2/hello", "/helper/v1/hello/", "/helper/v1/hello?x=1",
    "/helper/v1/../../CLAUDE.md", "/helper/v1/%2e%2e/%2e%2e/CLAUDE.md", "/helper/v1/hello/../../../CLAUDE.md",
    "/helper/v1/jobs/" + "a" * 32 + "/in/file/extra", "/helper/v1/jobs/" + "a" * 32 + "/in/..",
    "/helper/v1/jobs/../hello", "/helper/v1/jobs/" + "A" * 32 + "/progress", "/helper/v1//hello",
])
def test_any_repo_file_or_studio_route_answers_404_on_the_helper_port(door, path):
    assert (REPO / "CLAUDE.md").is_file() and (REPO / "viewer" / "studio.html").is_file()   # they are real files
    for method in ("GET", "POST", "HEAD", "PUT", "DELETE", "OPTIONS", "PATCH"):
        status, _, body = raw(door.server_port, method, path, b"{}" if method in ("POST", "PUT", "PATCH") else None)
        assert status == 404 and body == b"", (method, path)


def test_a_route_asked_for_with_the_wrong_method_is_not_there(door):
    for method, path in (("GET", "/helper/v1/hello"), ("GET", "/helper/v1/work"),
                         ("POST", "/helper/v1/jobs/" + "a" * 32 + "/in/file"),
                         ("GET", "/helper/v1/jobs/" + "a" * 32 + "/out/picture")):
        assert raw(door.server_port, method, path, b"{}" if method == "POST" else None)[0] == 404


def test_the_helper_door_has_six_routes_and_no_more():
    def there(method, path):
        route = helper_api.ROUTE.fullmatch(path)
        return route is not None and (method == "GET") == (route["way"] == "in")

    job = "a" * 32
    routes = [("POST", "/helper/v1/hello"), ("POST", "/helper/v1/work"), ("POST", f"/helper/v1/jobs/{job}/progress"),
              ("POST", f"/helper/v1/jobs/{job}/done"), ("GET", f"/helper/v1/jobs/{job}/in/file"),
              ("POST", f"/helper/v1/jobs/{job}/out/picture")]
    assert all(there(*route) for route in routes)
    assert helper_api.ROUTE.groups == 6
    assert all(auth.PATH.fullmatch(path) for _, path in routes), "every route is one the signing accepts"


# --------------------------------------------------------------------------- two doors, two keys
def test_helper_routes_answer_404_on_the_studio_port_and_its_guard_still_stands(studio):
    port = studio.server_port
    marker = {"X-AssetFurnace-Request": "studio", "Origin": f"http://127.0.0.1:{port}"}
    assert raw(port, "GET", "/viewer/page.html")[0] == 200                  # it is the studio
    for path in ("/helper/v1/hello", "/helper/v1/work", "/helper/v1/jobs/" + "a" * 32 + "/progress"):
        assert raw(port, "GET", path)[0] == 404
        assert raw(port, "POST", path, b"{}", marker)[0] == 404
        # the guard was not loosened to let a helper in: a write without the studio's header is refused
        assert raw(port, "POST", path, b"{}")[0] == 403
        assert raw(port, "POST", path, b"{}", {**marker, "Origin": "http://evil.example"})[0] == 403
    assert raw(port, "POST", "/api/chains", b"{}")[0] == 403                # as it always was


def test_a_helper_key_never_opens_the_studio(keyed_studio):
    port = keyed_studio.server_port
    key = auth.new_key()
    for path in ("/viewer/page.html", "/api/catalog", "/helper/v1/hello"):
        for method in ("GET", "POST"):
            signed = auth.sign_request(key, session=auth.NO_SESSION, counter=0, method=method, path=path, body=b"{}")
            sent = {**signed, "X-AssetFurnace-Request": "studio", "Authorization": f"Bearer {key}",
                    "Cookie": f"af_studio={key}"}
            status, _, body = raw(port, method, path, b"{}" if method == "POST" else None, sent)
            assert status == 401 and b"key" in body, (method, path)
    # and with the studio's own key, the helper routes are still not there
    ok = {"Authorization": f"Bearer {STUDIO_KEY}", "X-AssetFurnace-Request": "studio"}
    assert raw(port, "GET", "/viewer/page.html", None, ok)[0] == 200
    assert raw(port, "POST", "/helper/v1/hello", b"{}", ok)[0] == 404


def test_the_studio_key_never_opens_the_helper_door(door, board):
    port = door.server_port
    for headers in ({"Authorization": f"Bearer {STUDIO_KEY}"}, {"X-AssetFurnace-Request": "studio"},
                    {"X-AssetFurnace-Client": "agent", "Authorization": f"Bearer {STUDIO_KEY}"}):
        for path in ("/helper/v1/hello", "/helper/v1/work"):
            status, answered, body = raw(port, "POST", path, b"{}", headers)
            assert status == 401 and body == b"" and "X-Helper-Signature" not in answered
    assert raw(port, "POST", "/helper/v1/hello", b"{}", {"Cookie": f"af_studio={STUDIO_KEY}"})[0] == 403
    assert raw(port, "POST", f"/helper/v1/hello?token={STUDIO_KEY}", b"{}")[0] == 404
    assert board.listing() == []


def test_a_web_page_in_a_browser_is_turned_away(door, helper):
    path, body = "/helper/v1/work", b"{}"
    for extra in ({"Origin": "http://evil.example"}, {"Origin": f"http://127.0.0.1:{door.server_port}"},
                  {"Sec-Fetch-Site": "same-origin"}, {"Cookie": "a=b"}):
        helper.counter += 1
        status, _, data = raw(door.server_port, "POST", path, body, {**helper.headers("POST", path, body), **extra})
        assert status == 403 and data == b""


def test_a_caller_from_outside_the_home_network_is_turned_away(door, helper, monkeypatch):
    monkeypatch.setattr(helper_api, "loopback", lambda address: False)     # as if this call came from elsewhere
    helper.counter += 1
    status, _, data = raw(door.server_port, "POST", "/helper/v1/work", b"{}", helper.headers("POST", "/helper/v1/work", b"{}"))
    assert status == 403 and data == b""


# --------------------------------------------------------------------------- where it may listen
@pytest.mark.parametrize("address", ["0.0.0.0", "", "::", "::1", "127.0.0.1", "localhost", "8.8.8.8", "100.86.134.111",
                                     "169.254.10.10", "224.0.0.1", "255.255.255.255", "example.com", "192.168.1.20.evil.com",
                                     "fe80::1", "fd00::1", "2001:4860:4860::8888"])
def test_it_refuses_to_listen_anywhere_but_a_home_network_address(address, board):
    with pytest.raises(ValueError, match="home Wi-Fi address"):
        helper_api.check_bind(address)
    with pytest.raises(ValueError, match="home Wi-Fi address"):
        helper_api.HelperServer((address, 0), board)            # the server itself refuses, not only its caller


def test_home_network_addresses_are_the_three_private_ranges():
    for address in ("192.168.1.84", "10.0.0.7", "172.16.5.5", "172.31.255.254"):
        assert helper_api.check_bind(address) == address
    for address in ("172.32.0.1", "172.15.0.1", "192.169.0.1", "11.0.0.1"):
        with pytest.raises(ValueError):
            helper_api.check_bind(address)
    assert helper_api.check_bind("127.0.0.1", loopback_ok=True) == "127.0.0.1"
    with pytest.raises(ValueError):
        helper_api.check_bind("0.0.0.0", loopback_ok=True)      # asking nicely does not open every interface
    with pytest.raises(ValueError):
        helper_api.check_bind("8.8.8.8", loopback_ok=True)


@pytest.mark.parametrize("found", ["8.8.8.8", "100.86.134.111", None, "0.0.0.0"])
def test_the_switch_stays_off_when_this_mac_is_not_on_a_home_network(board, monkeypatch, found):
    monkeypatch.setattr(helper_api, "wifi_address", lambda: found)
    the = helper_api.HelperListener(board, port=0, environ={})
    with pytest.raises(ValueError, match="home Wi-Fi address"):
        the.switch(True)
    assert the.status()["listening"] is False and "home Wi-Fi address" in the.status()["error"]
    assert board.listen is False, "a switch that could not turn on is not remembered as on"


def test_only_a_named_address_may_be_this_same_machine(board, monkeypatch):
    monkeypatch.setattr(helper_api, "wifi_address", lambda: "127.0.0.1")
    with pytest.raises(ValueError):
        helper_api.HelperListener(board, port=0, environ={}).start()    # found, not named: refused
    for bad in ("0.0.0.0", "8.8.8.8", "::"):
        with pytest.raises(ValueError):
            helper_api.HelperListener(board, port=0, environ={"I3D_HELPER_HOST": bad}).start()


def test_the_switch_opens_and_closes_the_door_and_remembers(board, clock):
    the = helper_api.HelperListener(board, port=0, poll_seconds=30, environ={"I3D_HELPER_HOST": "127.0.0.1"})
    assert the.status() == {"listening": False, "address": None, "port": 0, "error": None}
    assert the.switch(True)["listening"] is True and board.listen is True
    port = the.server.server_port
    assert the.server.server_address[0] == "127.0.0.1"
    assert raw(port, "GET", "/")[0] == 404
    _public, key = board.add()
    one = Helper(the.server, key, clock.__class__())            # the real clock's stand-in is not needed here
    one.clock = lambda: __import__("time").time()
    assert one.hello()[0] == 200
    held = []
    asking = threading.Thread(target=lambda: held.append(one.post("work", {"engines": []})[1]))
    asking.start()
    while not board.cond._waiters:                              # until the call is really being held
        pass
    assert the.switch(False)["listening"] is False and board.listen is False
    asking.join(10)
    assert held == [{"job": None}], "a held call is sent home at once, not after its 30 seconds"
    with pytest.raises(OSError):
        raw(port, "GET", "/")                                   # off: nothing listens
    assert helper_api.payload(the)["switched_on"] is False


def test_what_the_studio_is_told_never_holds_a_key(board):
    the = helper_api.HelperListener(board, port=0, environ={})
    _public, key = board.add("Den PC")
    told = json.dumps(helper_api.payload(the))
    assert key not in told and "key" not in told
    assert helper_api.payload(the)["helpers"][0]["name"] == "Den PC"


# --------------------------------------------------------------------------- signed calls
def test_pairing_then_asking_for_work(door, board, clock):
    public, key = board.add()
    one = Helper(door, key, clock)
    status, value, signed = one.hello(name="Den PC")
    assert (status, signed) == (200, True) and len(value["session"]) == 32 and set(value) == {"session", "studio"}
    listed = board.listing()[0]
    assert listed["paired"] and listed["name"] == "Den PC" and listed["state"] == "connected"
    assert listed["engines"] == ["flux", "test"] and listed["platform"] == "nvidia" and listed["system"] == "windows"
    assert one.post("work", {"engines": ["flux"]}) == (200, {"job": None}, True)
    job = board.offer(public["id"], "flux", OPTIONS)
    status, value, signed = one.post("work", {"engines": ["flux"]})
    assert status == 200 and signed and value["job"] == {"id": job.id, "engine": "flux", "options": OPTIONS, "inputs": {}}


def test_the_key_is_never_sent_or_logged(door, board, clock, notes):
    _public, key = board.add()
    one = Helper(door, key, clock)
    sent = []
    real = one.headers
    one.headers = lambda *a, **k: sent.append(real(*a, **k)) or sent[-1]
    one.hello()
    one.post("work", {"engines": ["flux"]})
    raw(door.server_port, "POST", "/helper/v1/work", b"{}", {**one.headers("POST", "/helper/v1/work", b"{}"),
                                                             auth.H_SIGNATURE: "0" * 64})
    assert len(sent) == 3 and notes, "a refusal was noted"
    for text in (json.dumps(sent), "\n".join(notes)):
        assert key not in text and key.lower() not in text.lower()


def test_a_key_pairs_once_over_the_wire(door, board, clock, helper):
    second = Helper(door, helper.key, clock)                    # another computer that got hold of the key
    status, value, signed = second.hello(pair=True, name="Someone else")
    assert (status, value, signed) == (409, {"error": "already paired"}, True)
    assert board.listing()[0]["name"] == "Den PC"
    assert helper.post("work", {"engines": []})[0] == 200, "the first helper's session is untouched"


def test_a_helper_that_was_never_paired_cannot_just_start(door, board, clock):
    _public, key = board.add()
    one = Helper(door, key, clock)
    assert one.hello(pair=False)[:2] == (409, {"error": "not paired"})
    assert board.listing()[0]["state"] == "waiting"


def test_the_wrong_key_is_refused_and_told_nothing(door, board, helper, notes):
    stranger = Helper(door, auth.new_key(), helper.clock)
    status, value, signed = stranger.hello()
    assert (status, value, signed) == (401, b"", False)
    # a stranger using the real helper's id, signing with its own key
    forged = {**stranger.headers("POST", "/helper/v1/work", b"{}"), auth.H_HELPER: helper_id(helper),
              auth.H_SESSION: helper.session, auth.H_COUNTER: "99"}
    status, answered, body = raw(door.server_port, "POST", "/helper/v1/work", b"{}", forged)
    assert status == 401 and body == b"" and "X-Helper-Signature" not in answered
    assert any("wrong signature" in line for line in notes)
    assert helper.post("work", {"engines": []})[0] == 200


def test_an_altered_body_is_refused(door, board, helper):
    job = running(board, helper)
    path = f"/helper/v1/jobs/{job.id}/progress"
    helper.counter += 1
    headers = helper.headers("POST", path, b'{"step": 1, "total": 4}')
    status, answered, body = raw(door.server_port, "POST", path, b'{"step": 4, "total": 4}', headers)
    assert status == 401 and body == b"" and "X-Helper-Signature" not in answered
    assert (job.step, job.total) == (0, 0)


def test_a_replayed_request_is_refused(door, board, helper):
    job = running(board, helper)
    path, body = f"/helper/v1/jobs/{job.id}/progress", b'{"step": 1, "total": 4}'
    helper.counter += 1
    headers = helper.headers("POST", path, body)
    assert raw(door.server_port, "POST", path, body, headers)[0] == 200
    assert job.step == 1
    board.progress(helper_id(helper), job.id, 3, 4)
    assert raw(door.server_port, "POST", path, body, headers)[0] == 401     # the same bytes, sent again
    assert job.step == 3, "the copy changed nothing"


def test_a_replayed_hello_is_refused_and_the_live_session_goes_on(door, board, clock):
    _public, key = board.add()
    one = Helper(door, key, clock)
    body = json.dumps({"pair": True, "name": "Den PC", "platform": "nvidia", "system": "windows", "engines": []}).encode()
    headers = one.headers("POST", "/helper/v1/hello", body)
    status, _, data = raw(door.server_port, "POST", "/helper/v1/hello", body, headers)
    assert status == 200
    one.session = json.loads(data)["session"]
    assert raw(door.server_port, "POST", "/helper/v1/hello", body, headers)[0] == 401
    assert one.post("work", {"engines": []})[0] == 200


def test_a_stale_request_gets_a_signed_word_about_the_clock(door, board, helper, clock):
    helper.counter += 1
    old = helper.headers("POST", "/helper/v1/work", b"{}", now=clock() - 500)
    status, answered, body = raw(door.server_port, "POST", "/helper/v1/work", b"{}", old)
    assert status == 409 and json.loads(body) == {"error": "clock"} and "X-Helper-Signature" in answered
    # from a stranger, late or not, the answer is a bare refusal
    stranger = auth.sign_request(auth.new_key(), session=helper.session, counter=7, method="POST",
                                 path="/helper/v1/work", body=b"{}", now=clock() - 500)
    assert raw(door.server_port, "POST", "/helper/v1/work", b"{}", stranger)[::2] == (401, b"")


def test_after_a_restart_the_helper_is_told_to_say_hello_again(board, clock, notes, helper, door):
    again = helper_api.HelperServer(("127.0.0.1", 0), board, poll_seconds=0, now=clock, note=notes.append,
                                    loopback_ok=True)
    thread = threading.Thread(target=again.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        helper.port = again.server_port                         # the same helper, a studio that forgot its sessions
        status, value, signed = helper.post("work", {"engines": []})
        assert (status, value, signed) == (409, {"error": "session"}, True)
        assert helper.hello(pair=False)[0] == 200
        assert helper.post("work", {"engines": []})[0] == 200
    finally:
        again.shutdown()
        again.server_close()
        thread.join()


def test_ten_refused_tries_lock_the_address_out_even_for_a_good_request(door, board, helper, clock):
    bad = {**helper.headers("POST", "/helper/v1/work", b"{}"), auth.H_SIGNATURE: "0" * 64}
    for _ in range(10):
        assert raw(door.server_port, "POST", "/helper/v1/work", b"{}", bad)[0] == 401
    assert raw(door.server_port, "POST", "/helper/v1/work", b"{}", bad)[0] == 429
    helper.counter += 1
    good = helper.headers("POST", "/helper/v1/work", b"{}")
    assert raw(door.server_port, "POST", "/helper/v1/work", b"{}", good)[0] == 429
    clock.at += 301
    assert helper.post("work", {"engines": []})[0] == 200


def test_forgetting_a_helper_closes_the_door_on_it_at_once(door, board, helper):
    assert helper.post("work", {"engines": []})[0] == 200
    board.forget(helper_id(helper))
    assert helper.post("work", {"engines": []}) == (401, b"", False)
    assert helper.hello(pair=False) == (401, b"", False)


# --------------------------------------------------------------------------- files, both ways
def test_an_input_file_goes_out_signed_and_only_from_its_own_slot(door, board, helper):
    data = b"hello helper" * 100
    job = board.offer(helper_id(helper), "test", {}, {"file": data})
    assert helper.post("work", {"engines": ["test"]})[1]["job"]["inputs"] == {
        "file": {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}}
    status, got, signed = helper.send("GET", f"/helper/v1/jobs/{job.id}/in/file")
    assert (status, got, signed) == (200, data, True)
    for slot in ("picture", "helpers", "env"):
        status, value, signed = helper.send("GET", f"/helper/v1/jobs/{job.id}/in/{slot}")
        assert status == 422 and signed and "has no input" in value["error"]
    assert helper.send("GET", f"/helper/v1/jobs/{'f' * 32}/in/file")[:2] == (410, {"gone": "unknown"})


def test_a_whole_picture_job_over_the_wire(door, board, helper):
    job = running(board, helper)
    picture, record = png(), json.dumps({"kind": "generated-image"}).encode()
    assert helper.post(f"jobs/{job.id}/progress", {"step": 3, "total": 4}) == (200, {}, True)
    assert board.words(job) == "On Den PC: step 3 of 4"
    assert helper.post(f"jobs/{job.id}/out/picture", picture) == (200, {}, True)
    assert board.words(job) == "Bringing the files back"
    assert helper.post(f"jobs/{job.id}/out/record", record) == (200, {}, True)
    report = {"ok": True, "seconds": 3.2, "results": {
        "picture": {"size": len(picture), "sha256": hashlib.sha256(picture).hexdigest()},
        "record": {"size": len(record), "sha256": hashlib.sha256(record).hexdigest()}}}
    assert helper.post(f"jobs/{job.id}/done", report) == (200, {}, True)
    assert job.state == "done" and job.results == {"picture": picture, "record": record}


def test_an_upload_over_its_slots_limit_is_refused_before_it_is_read(door, board, helper):
    job = running(board, helper)
    path = f"/helper/v1/jobs/{job.id}/out/record"
    big = b'{"a": "' + b"x" * (256 * 1024) + b'"}'
    helper.counter += 1
    headers = helper.headers("POST", path, big)
    conn = http.client.HTTPConnection("127.0.0.1", door.server_port, timeout=10)
    try:
        # only the headers go out: the refusal comes back without the body ever being sent
        conn.putrequest("POST", path)
        for name, text in {**headers, "Content-Length": str(len(big))}.items():
            conn.putheader(name, text)
        conn.endheaders()
        response = conn.getresponse()
        status, answered, body = response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()
    assert status == 413 and "too large" in json.loads(body)["error"] and "X-Helper-Signature" in answered
    assert job.results == {}
    # every other body has one small limit
    huge = b'{"engines": ["' + b"x" * 70_000 + b'"]}'
    assert helper.post("work", huge)[0] == 413


def test_an_upload_whose_hash_does_not_match_is_refused(door, board, helper):
    job = running(board, helper)
    path = f"/helper/v1/jobs/{job.id}/out/picture"
    real, other = png(), png()[:-1] + b"\x00"                   # the same length, one byte changed
    helper.counter += 1
    headers = helper.headers("POST", path, real)
    status, answered, body = raw(door.server_port, "POST", path, other, headers)
    assert status == 401 and body == b"" and "X-Helper-Signature" not in answered
    assert job.results == {} and job.state == "running"


def test_an_upload_that_is_not_what_its_slot_says_is_refused(door, board, helper):
    job = running(board, helper)
    status, value, signed = helper.post(f"jobs/{job.id}/out/picture", b"MZ\x90\x00 this is a program, not a picture")
    assert status == 422 and signed and "not a picture that opens" in value["error"]
    status, value, _ = helper.post(f"jobs/{job.id}/out/record", b"[1, 2, 3]")
    assert status == 422 and "record" in value["error"]
    for slot in ("file", "glb", "helpers"):
        status, value, _ = helper.post(f"jobs/{job.id}/out/{slot}", png())
        assert status == 422 and "has no result" in value["error"]
    assert job.results == {}


@pytest.mark.parametrize("ending", ["cancelled", "lost"])
def test_a_late_upload_for_a_cancelled_or_lost_job_is_refused(door, board, helper, clock, ending):
    job = running(board, helper)
    if ending == "cancelled":
        board.cancel(job.id)
    else:
        clock.at += 180
        board.tick()
        clock.at += 1                                           # the helper's own next call is on time
    gone = (410, {"gone": ending}, True)
    assert helper.post(f"jobs/{job.id}/out/picture", png()) == gone
    assert helper.post(f"jobs/{job.id}/progress", {"step": 4, "total": 4}) == gone     # how it learns to stop
    assert helper.post(f"jobs/{job.id}/done", {"ok": True, "results": {}}) == gone
    assert job.state == ending and job.results == {}


def test_one_helper_cannot_reach_into_anothers_job(door, board, helper, clock):
    job = running(board, helper)
    _public, key = board.add()
    other = Helper(door, key, clock)
    assert other.hello(name="Loft PC")[0] == 200
    assert other.post(f"jobs/{job.id}/out/picture", png())[:2] == (410, {"gone": "unknown"})
    assert other.post(f"jobs/{job.id}/done", {"ok": False, "error": "mine now"})[:2] == (410, {"gone": "unknown"})
    assert job.state == "running" and job.results == {}


def test_a_body_that_is_not_json_is_a_signed_refusal_not_a_crash(door, board, helper):
    assert helper.post("work", b"not json")[0] == 422
    assert helper.post("work", b"[1]")[0] == 422
    assert helper.post("work", {"engines": "all of them"}) == (200, {"job": None}, True)


def test_the_studio_is_named_by_the_first_part_of_its_host_name(monkeypatch):
    for host, name in (("Mac.attlocal.net", "Mac"), ("Studio.local", "Studio"), ("render-box", "render-box"), ("", "the studio")):
        monkeypatch.setattr(helper_api.socket, "gethostname", lambda host=host: host)
        assert helper_api.studio_name() == name
