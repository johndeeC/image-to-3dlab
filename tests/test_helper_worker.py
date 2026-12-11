"""`lab helper`, the second computer's side (image_to_3dlab/helper_worker.py).

First against a pretend Mac that signs properly but asks for things it should not, then the
whole loop for real: this process is both computers, talking over real HTTP on loopback,
with the real picture runner driving a stand-in for sd-cli.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import helper_api
import image_api
import pytest
from PIL import Image

from image_to_3dlab import helper_auth as auth
from image_to_3dlab import helper_engines, helper_worker
from image_to_3dlab import provenance as prov
from image_to_3dlab.helper_jobs import Board
from image_to_3dlab.helper_worker import Run, Untrusted, Worker

REPO = Path(__file__).resolve().parents[1]
KEY = "0123456789ABCDEFGHJKMNPQRS"
ADDRESS = "http://192.168.1.84:8778"
JOB = "ab" * 16
NOW = 1_800_000_000.0
OPTIONS = {"prompt": "a red barrel", "negative_prompt": "", "width": 1024, "height": 1024, "steps": 4,
           "cfg_scale": 1.0, "sampler": "euler", "seed": 42}


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 10, 10)).save(out, "PNG")
    return out.getvalue()


class FakeRunner:
    """An engine that is "installed" and finishes at once, noting what it was started with."""

    def __init__(self, results=None, installed=True, error=None, hold: threading.Event | None = None):
        self.results, self.is_installed, self.error, self.hold = results or {}, installed, error, hold
        self.started: list[tuple] = []
        self.stopped = False

    def installed(self) -> bool:
        return self.is_installed

    def start(self, options, inputs, work) -> Run:
        self.started.append((options, dict(inputs), work))

        def go(run: Run):
            if self.hold is not None:
                self.hold.wait(10)
            if self.error:
                raise RuntimeError(self.error)
            files = {}
            for slot, data in self.results.items():
                files[slot] = work / f"made-{slot}"
                files[slot].write_bytes(data)
            return files or {"file": inputs["file"]}

        def stop():
            self.stopped = True
            if self.hold is not None:
                self.hold.set()

        return Run(go, stop=stop)


class PretendMac:
    """Signs every answer with the real functions, and says whatever the test tells it to:
    what a Mac that has been taken over, or a bug in it, could send."""

    def __init__(self, key: str = KEY, jobs=(), checks: bool = True):
        self.key, self.jobs, self.checks = key, list(jobs), checks
        self.calls: list[tuple[str, str, bytes]] = []
        self.answers: dict[str, tuple[int, object]] = {}
        self.inputs: dict[str, bytes] = {}
        self.fail: list[str] = []          # path endings that raise OSError

    def __call__(self, method, path, headers, body, limit, timeout):
        self.calls.append((method, path, body))
        if any(path.endswith(end) for end in self.fail):
            raise OSError("no route to host")
        if self.checks:
            request = auth.read_request(headers, method, path, key_for=lambda _h: self.key, now=NOW)
        else:                               # an impostor: it cannot check the request, it just answers
            request = auth.Signed(headers[auth.H_HELPER], headers[auth.H_SESSION], int(headers[auth.H_COUNTER]),
                                  headers[auth.H_NONCE], int(headers[auth.H_TIME]), headers[auth.H_BODY])
        tail = path.rsplit("/", 1)[-1]
        if tail in self.answers:
            status, value = self.answers[tail]
        elif tail == "hello":
            status, value = 200, {"session": "5" * 32, "studio": "Studio Mac"}
        elif tail == "work":
            status, value = 200, {"job": self.jobs.pop(0) if self.jobs else None}
        elif "/in/" in path:
            status, value = 200, self.inputs[tail]
        else:
            status, value = 200, {}
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        assert len(data) <= limit, "the worker said how much it would read"
        return status, auth.sign_answer(self.key, request, status, data, now=NOW), data

    def said(self, ending: str) -> list[dict]:
        return [json.loads(body) for _, path, body in self.calls if path.endswith(ending)]

    def paths(self) -> list[str]:
        return [path.removeprefix("/helper/v1/") for _, path, _ in self.calls]


def worker_for(mac, tmp_path, runners=None, **more) -> Worker:
    lines: list[str] = []
    made = Worker(ADDRESS, KEY, name="Den PC", send=mac, now=lambda: NOW, sleep=lambda s: None,
                  runners={"test": FakeRunner()} if runners is None else runners, work_root=tmp_path / "work",
                  say=lines.append, family="windows", platform="nvidia", beat=0.01,
                  awake=more.pop("awake", helper_worker.contextlib.nullcontext), **more)
    made.lines = lines
    return made


def offer(**changed) -> dict:
    return {"id": JOB, "engine": "flux", "options": dict(OPTIONS), "inputs": {}, **changed}


# --------------------------------------------------------------------------- where it will talk to
def test_only_a_home_network_address_is_taken():
    assert helper_worker.check_address("192.168.1.84") == "http://192.168.1.84:8778"
    assert helper_worker.check_address(" http://192.168.1.84:9000/ ") == "http://192.168.1.84:9000"
    assert helper_worker.check_address("10.0.0.7:8778") == "http://10.0.0.7:8778"
    assert helper_worker.check_address("http://127.0.0.1:8779") == "http://127.0.0.1:8779"
    for bad in ("", "https://192.168.1.84:8778", "http://8.8.8.8:8778", "http://example.com:8778", "studio.local",
                "http://192.168.1.84:8778/helper", "http://user@192.168.1.84:8778", "http://192.168.1.84:8778?x=1",
                "http://100.86.134.111:8778", "file:///etc/passwd", "http://[::1]:8778/x", "192.168.1.84:notaport"):
        with pytest.raises(ValueError):
            helper_worker.check_address(bad)


class _Odd(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.endswith("/elsewhere"):
            self.send_response(302)
            self.send_header("Location", "http://192.168.1.99:8778/helper/v1/hello")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path.endswith("/big"):
            self.send_response(200)
            self.send_header("Content-Length", str(10_000_000))
            self.end_headers()
        elif self.path.endswith("/nolength"):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"x" * 100)
        else:
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")


@pytest.fixture
def odd_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Odd)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join()


def test_the_wire_client_follows_no_redirect_and_reads_no_more_than_it_said(odd_server):
    send = helper_worker.http_send(odd_server)
    assert send("POST", "/helper/v1/fine", {}, b"{}", 64, 5)[::2] == (200, b"{}")
    status, _, body = send("POST", "/helper/v1/elsewhere", {}, b"{}", 64, 5)
    assert (status, body) == (302, b""), "the redirect is handed back as an answer, never followed"
    with pytest.raises(Untrusted, match="too large"):
        send("POST", "/helper/v1/big", {}, b"{}", 64 * 1024, 5)      # refused on its stated size, unread
    with pytest.raises(Untrusted, match="did not say its size"):
        send("POST", "/helper/v1/nolength", {}, b"{}", 64 * 1024, 5)


def test_the_wire_client_uses_no_proxy(monkeypatch):
    built = []
    real = helper_worker.urllib.request.build_opener
    monkeypatch.setattr(helper_worker.urllib.request, "build_opener", lambda *h: built.append(h) or real(*h))
    monkeypatch.setenv("http_proxy", "http://proxy.example:3128")
    helper_worker.http_send(ADDRESS)
    proxies = [h for h in built[0] if isinstance(h, helper_worker.urllib.request.ProxyHandler)]
    assert len(proxies) == 1 and proxies[0].proxies == {}


# --------------------------------------------------------------------------- a fake Mac gets nowhere
def test_an_unsigned_answer_is_not_believed(tmp_path):
    def unsigned(method, path, headers, body, limit, timeout):
        return 200, {}, json.dumps({"session": "5" * 32, "job": offer()}).encode()

    worker = worker_for(unsigned, tmp_path)
    with pytest.raises(Untrusted):
        worker.hello()
    assert worker.session is None


def test_an_answer_signed_with_another_key_is_not_believed(tmp_path):
    runner = FakeRunner()
    worker = worker_for(PretendMac(key="ZZZZZZZZZZZZZZZZZZZZZZZZZZ", jobs=[offer(engine="test")], checks=False),
                        tmp_path, runners={"test": runner})
    with pytest.raises(Untrusted):
        worker.once()
    assert runner.started == [] and worker.session is None


def test_an_old_answer_played_back_is_not_believed(tmp_path):
    mac = PretendMac()
    kept = {}

    def replaying(method, path, headers, body, limit, timeout):
        if path.endswith("/work") and "work" in kept:
            return kept["work"]                                 # the answer to an earlier "any work?"
        answer = mac(method, path, headers, body, limit, timeout)
        if path.endswith("/work"):
            kept["work"] = answer
        return answer

    worker = worker_for(replaying, tmp_path)
    assert worker.once() == "idle"
    with pytest.raises(Untrusted):
        worker.once()


def test_its_own_request_handed_back_as_an_answer_is_not_believed(tmp_path):
    def echo(method, path, headers, body, limit, timeout):
        return 200, {auth.H_TIME: headers[auth.H_TIME], auth.H_BODY: headers[auth.H_BODY],
                     auth.H_SIGNATURE: headers[auth.H_SIGNATURE]}, body

    with pytest.raises(Untrusted):
        worker_for(echo, tmp_path).hello()


def test_an_unsigned_refusal_is_only_a_hint_to_the_person(tmp_path):
    for status, hint in ((401, "pair again: lab helper pair"), (404, "Is Listen for helpers on?"),
                         (429, "few minutes"), (403, "home network")):
        worker = worker_for(lambda *a, status=status: (status, {}, b""), tmp_path)
        with pytest.raises(Untrusted, match=hint):
            worker.hello()


def test_clocks_too_far_apart_are_said_plainly(tmp_path):
    mac = PretendMac()
    worker = worker_for(mac, tmp_path)
    worker.now = lambda: NOW + 500                              # this computer's clock is off
    mac_now = worker.now

    def late(method, path, headers, body, limit, timeout):
        request = auth.read_request(headers, method, path, key_for=lambda _h: KEY, now=mac_now())
        data = b'{"session": "' + b"5" * 32 + b'"}'
        return 200, auth.sign_answer(KEY, request, 200, data, now=NOW), data

    worker.send = late
    with pytest.raises(Untrusted, match="clocks are more than two minutes apart"):
        worker.hello()


# --------------------------------------------------------------------------- its own rules, checked again
@pytest.mark.parametrize("bad, why", [
    (offer(engine="trellis"), "unknown engine"),
    (offer(engine="qwen"), "unknown engine"),
    (offer(engine="../flux"), "unknown engine"),
    (offer(options={**OPTIONS, "output": "C:\\Windows\\x.png"}), "unknown option: output"),
    (offer(options={**OPTIONS, "binary": "/bin/sh"}), "unknown option: binary"),
    (offer(options={**OPTIONS, "width": 700}), "width"),
    (offer(options={**OPTIONS, "steps": 5000}), "steps"),
    (offer(inputs={"picture": {"size": 1, "sha256": "0" * 64}}), "takes exactly these files"),
    ({**offer(), "command": ["calc.exe"]}, "nothing else"),
    ({**offer(), "path": "..\\..\\x"}, "nothing else"),
])
def test_the_worker_refuses_what_its_own_rules_refuse(tmp_path, bad, why):
    runner = FakeRunner(results={"picture": png(), "record": b"{}"})
    mac = PretendMac(jobs=[bad])
    worker = worker_for(mac, tmp_path, runners={"flux": runner, "test": FakeRunner()})
    assert worker.once() == "refused"
    assert runner.started == [], "nothing ran"
    told = mac.said("/done")
    assert len(told) == 1 and told[0]["ok"] is False and why in told[0]["error"]
    assert not (tmp_path / "work").exists() or list((tmp_path / "work").iterdir()) == []


@pytest.mark.parametrize("job_id", ["../../etc/passwd", "..\\..\\x", "a" * 31, "A" * 32, "", None, 7, "x" * 32 + "/../y"])
def test_a_job_id_that_is_not_an_id_is_never_put_in_an_address(tmp_path, job_id):
    mac = PretendMac(jobs=[offer(id=job_id, engine="test", options={})])
    worker = worker_for(mac, tmp_path)
    assert worker.once() == "refused"
    assert mac.paths() == ["hello", "work"], "no call was made with it"


def test_an_engine_off_this_computers_own_list_is_refused_even_if_installed(tmp_path):
    runner = FakeRunner(results={"picture": png(), "record": b"{}"})
    mac = PretendMac(jobs=[offer()])
    worker = worker_for(mac, tmp_path, runners={"flux": runner, "test": FakeRunner()}, allowed={"test"})
    assert worker.installed() == ["test"]
    assert worker.once() == "refused" and runner.started == []
    assert "not allowed on this computer" in mac.said("/done")[0]["error"]


def test_an_engine_that_is_not_installed_is_refused_and_nothing_is_fetched(tmp_path, monkeypatch):
    """The real picture runner on a computer with no models: it says so. It does not go and get them."""
    import urllib.request

    def no_network(*args, **kwargs):
        raise AssertionError("the worker tried to fetch something")

    monkeypatch.setattr(image_api, "HF_HUB", tmp_path / "empty-hub")
    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    monkeypatch.setattr(subprocess, "Popen", no_network)
    monkeypatch.setattr(subprocess, "run", no_network)
    try:
        import huggingface_hub

        monkeypatch.setattr(huggingface_hub, "snapshot_download", no_network)
        monkeypatch.setattr(huggingface_hub, "hf_hub_download", no_network)
    except ImportError:
        pass
    runners = {"flux": helper_worker.PictureRunner("flux", lambda: image_api),
               "flux-light": helper_worker.PictureRunner("flux-light", lambda: image_api),
               "test": helper_worker.EchoRunner()}
    mac = PretendMac(jobs=[offer()])
    worker = worker_for(mac, tmp_path, runners=runners)
    assert worker.installed() == ["test"]
    assert mac.said("/hello") == []
    assert worker.once() == "refused"
    assert mac.said("/hello")[0]["engines"] == ["test"], "it tells the Mac what it really has"
    assert mac.said("/done")[0] == {"ok": False, "error": "Den PC does not have FLUX.2 [klein] 4B installed. "
                                    "Install it there, on that computer's own Setup page."}


def test_the_worker_has_no_download_code_and_runs_offline(tmp_path, monkeypatch):
    source = Path(helper_worker.__file__).read_text(encoding="utf-8")
    for word in ("download_api", "snapshot_download", "hf_hub_download", "bootstrap", "urlretrieve", "pip install"):
        assert word not in source, word
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    helper_worker.save_state(ADDRESS, KEY, "Den PC", tmp_path / "state.json")

    class Stops(Worker):
        def forever(self):
            raise KeyboardInterrupt

    lines = []
    assert helper_worker.main(["run"], path=tmp_path / "state.json", say=lines.append, make=Stops) == 0
    assert helper_worker.os.environ["HF_HUB_OFFLINE"] == "1" and lines[-1] == "Stopped."


def test_the_worker_is_written_for_windows_too():
    source = Path(helper_worker.__file__).read_text(encoding="utf-8")
    for unix_only in ("os.setsid", "os.killpg", "os.fork", "fcntl", "import signal", "signal.", "shell=True",
                      '"/tmp', "'/tmp", "os.getuid", "termios", "resource."):
        assert unix_only not in source, unix_only


# --------------------------------------------------------------------------- files
def test_test_sends_the_file_back_through_its_own_slots(tmp_path):
    data = b"there and back" * 500
    mac = PretendMac(jobs=[offer(engine="test", options={}, inputs={
        "file": {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}})])
    mac.inputs["file"] = data
    worker = worker_for(mac, tmp_path, runners={"test": helper_worker.EchoRunner()})
    assert worker.once() == "done"
    assert mac.paths()[:4] == ["hello", "work", f"jobs/{JOB}/progress", f"jobs/{JOB}/in/file"]
    assert [path for path in mac.paths()[4:] if not path.endswith("/progress")] == [
        f"jobs/{JOB}/out/file", f"jobs/{JOB}/done"]
    uploaded = [body for _, path, body in mac.calls if path.endswith("/out/file")]
    assert uploaded == [data]
    done = mac.said("/done")[0]
    assert done["ok"] is True and done["results"] == {"file": {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}}
    assert list((tmp_path / "work").iterdir()) == [], "its working folder is gone"


@pytest.mark.parametrize("sent", [b"changed on the way!", b"short", b""])
def test_an_input_that_does_not_match_its_size_and_hash_is_refused(tmp_path, sent):
    real = b"the file the job named"
    mac = PretendMac(jobs=[offer(engine="test", options={}, inputs={
        "file": {"size": len(real), "sha256": hashlib.sha256(real).hexdigest()}})])
    mac.inputs["file"] = sent[:len(real)]
    runner = FakeRunner()
    worker = worker_for(mac, tmp_path, runners={"test": runner})
    assert worker.once() == "refused" and runner.started == []
    assert "did not arrive whole" in mac.said("/done")[0]["error"]


def test_file_names_here_are_the_workers_own(tmp_path):
    runner = FakeRunner(results={"picture": png(), "record": b'{"kind": "generated-image"}'})
    mac = PretendMac(jobs=[offer(options={**OPTIONS, "prompt": "..\\..\\Windows\\System32\\x.png ../../etc/passwd"})])
    worker = worker_for(mac, tmp_path, runners={"flux": runner})
    assert worker.once() == "done"
    options, _inputs, work = runner.started[0]
    assert work.parent == tmp_path / "work" and work.name.startswith("job-") and JOB not in work.name
    assert options["prompt"].startswith("..\\..\\"), "the words reach the engine as words"
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == [], "and nothing was written anywhere else"


def test_a_failed_run_says_why_and_uploads_nothing(tmp_path):
    mac = PretendMac(jobs=[offer()])
    worker = worker_for(mac, tmp_path, runners={"flux": FakeRunner(error="sd-cli exited with code 1: out of memory")})
    assert worker.once() == "failed"
    assert mac.said("/done") == [{"ok": False, "error": "sd-cli exited with code 1: out of memory"}]
    assert not any("/out/" in path for path in mac.paths())


def test_an_engine_that_leaves_a_file_out_is_reported_not_a_crash(tmp_path):
    mac = PretendMac(jobs=[offer()])
    worker = worker_for(mac, tmp_path, runners={"flux": FakeRunner(results={"picture": png()})})   # no record
    assert worker.once() == "refused"
    assert mac.said("/done")[0] == {"ok": False, "error": "the engine left no record"}


def test_the_helper_keeps_going_whatever_goes_wrong(tmp_path):
    """One round fails each way; the loop says so, waits, and asks again."""
    mac = PretendMac()
    waits, rounds = [], []
    worker = worker_for(mac, tmp_path)
    worker.sleep = waits.append
    faults = [OSError("no route to host"), Untrusted("an answer failed its check"), RuntimeError("a bug of ours")]

    def once():
        rounds.append(len(rounds))
        if faults:
            raise faults.pop(0)
        if len(rounds) > 5:
            raise KeyboardInterrupt                             # the person closes the window
        return "idle"

    worker.once = once
    with pytest.raises(KeyboardInterrupt):
        worker.forever()
    assert waits == [2.0, 4.0, 8.0], "it backs off, and starts over once a round works"
    said = "\n".join(worker.lines)
    assert "Can't reach the Mac" in said and "Not believed, so ignored" in said and "Something went wrong here (RuntimeError" in said


def test_a_result_larger_than_its_slot_is_not_sent(tmp_path, monkeypatch):
    monkeypatch.setitem(helper_engines.ENGINES, "flux", helper_engines.HelperEngine(
        "flux", "FLUX.2 [klein] 4B", helper_engines.check_picture,
        results=(helper_engines.Slot("picture", "png", 16), helper_engines.Slot("record", "json", 16))))
    mac = PretendMac(jobs=[offer()])
    worker = worker_for(mac, tmp_path, runners={"flux": FakeRunner(results={"picture": png(), "record": b"{}"})})
    assert worker.once() == "refused"
    assert not any("/out/" in path for path in mac.paths())


# --------------------------------------------------------------------------- stopping, and staying in touch
def test_cancel_reaches_the_worker_in_its_next_answer_and_it_stops(tmp_path):
    hold = threading.Event()
    runner = FakeRunner(results={"picture": png(), "record": b"{}"}, hold=hold)
    mac = PretendMac(jobs=[offer()])
    worker = worker_for(mac, tmp_path, runners={"flux": runner})
    progress = []
    real = mac.__call__

    def cancelling(method, path, headers, body, limit, timeout):
        if path.endswith("/progress"):
            progress.append(path)
            if len(progress) == 3:
                mac.answers["progress"] = (410, {"gone": "cancelled"})
        return real(method, path, headers, body, limit, timeout)

    worker.send = cancelling
    assert worker.once() == "stopped"
    assert runner.stopped is True
    assert worker.lines[-1] == "Stopped: the studio no longer wants this job (cancelled)."
    assert not any("/out/" in path or path.endswith("/done") for path in mac.paths()), "nothing is sent after a cancel"
    assert list((tmp_path / "work").iterdir()) == []


def test_a_dropped_call_does_not_end_a_job_but_three_minutes_of_silence_does(tmp_path):
    hold = threading.Event()
    runner = FakeRunner(results={"picture": png(), "record": b"{}"}, hold=hold)
    mac = PretendMac(jobs=[offer()])
    ticks = [0.0]
    worker = worker_for(mac, tmp_path, runners={"flux": runner}, clock=lambda: ticks[0])
    seen = []
    real = mac.__call__

    def flaky(method, path, headers, body, limit, timeout):
        if path.endswith("/progress"):
            seen.append(ticks[0])
            if len(seen) >= 2:                                  # the first got through; then the Wi-Fi drops
                ticks[0] += 60.0
                raise OSError("network is unreachable")
        return real(method, path, headers, body, limit, timeout)

    worker.send = flaky
    with pytest.raises(OSError):
        worker.once()
    assert seen == [0.0, 0.0, 60.0, 120.0], "it kept trying for three minutes, then stopped"
    assert runner.stopped is True


def test_closing_the_helper_mid_job_stops_the_engine(tmp_path):
    """Found by the real run: Ctrl+C on `lab helper` left sd-cli drawing with nobody to take the picture."""
    hold = threading.Event()
    runner = FakeRunner(results={"picture": png(), "record": b"{}"}, hold=hold)
    mac = PretendMac(jobs=[offer()])
    worker = worker_for(mac, tmp_path, runners={"flux": runner})
    count = [0]
    real = mac.__call__

    def interrupted(method, path, headers, body, limit, timeout):
        if path.endswith("/progress"):
            count[0] += 1
            if count[0] == 3:
                raise KeyboardInterrupt
        return real(method, path, headers, body, limit, timeout)

    worker.send = interrupted
    with pytest.raises(KeyboardInterrupt):
        worker.once()
    assert runner.stopped is True
    assert list((tmp_path / "work").iterdir()) == []


def test_a_bad_answer_mid_job_cannot_stop_it(tmp_path):
    """Anyone on the Wi-Fi can send an answer that fails its check. It must not be a kill switch."""
    hold = threading.Event()
    runner = FakeRunner(results={"picture": png(), "record": b'{"k": 1}'}, hold=hold)
    mac = PretendMac(jobs=[offer()])
    worker = worker_for(mac, tmp_path, runners={"flux": runner})
    count = [0]
    real = mac.__call__

    def noisy(method, path, headers, body, limit, timeout):
        if path.endswith("/progress"):
            count[0] += 1
            if count[0] == 2:
                return 410, {}, b'{"gone": "cancelled"}'       # unsigned: a forged "stop"
            if count[0] == 3:
                hold.set()
        return real(method, path, headers, body, limit, timeout)

    worker.send = noisy
    assert worker.once() == "done" and runner.stopped is False


def test_the_computer_is_kept_awake_only_while_a_job_runs(tmp_path):
    awake = []

    class Awake:
        def __init__(self, family):
            self.family = family

        def __enter__(self):
            awake.append("on")

        def __exit__(self, *exc):
            awake.append("off")

    mac = PretendMac(jobs=[None, offer(engine="test", options={}, inputs={"file": {"size": 1, "sha256": hashlib.sha256(b"x").hexdigest()}})])
    mac.inputs["file"] = b"x"
    worker = worker_for(mac, tmp_path, runners={"test": helper_worker.EchoRunner()}, awake=Awake)
    assert worker.once() == "idle" and awake == []              # waiting for work does not hold it awake
    order = []
    real = mac.__call__
    worker.send = lambda m, p, *a: order.append((p.rsplit("/", 1)[-1], list(awake))) or real(m, p, *a)
    assert worker.once() == "done" and awake == ["on", "off"]
    assert [state for name, state in order if name == "file"][-1] == ["on", "off"], "given back before the upload"


def test_keeping_awake_on_windows_is_asked_for_and_given_back():
    class Kernel:
        calls: list[int] = []

        def SetThreadExecutionState(self, flags):
            self.calls.append(flags)

    kernel = Kernel()
    with helper_worker.keep_awake("windows", kernel32=kernel):
        assert kernel.calls == [helper_worker.ES_CONTINUOUS | helper_worker.ES_SYSTEM_REQUIRED]
    assert kernel.calls[-1] == helper_worker.ES_CONTINUOUS and len(kernel.calls) == 2
    with pytest.raises(RuntimeError), helper_worker.keep_awake("windows", kernel32=kernel):
        raise RuntimeError("the job blew up")
    assert kernel.calls[-1] == helper_worker.ES_CONTINUOUS, "given back even then"


def test_keeping_awake_on_a_mac_and_elsewhere():
    started = []

    class Child:
        ended = False

        def terminate(self):
            self.ended = True

    def popen(command, **kwargs):
        started.append(command)
        return Child()

    with helper_worker.keep_awake("macos", popen=popen):
        assert started[0][:3] == ["/usr/bin/caffeinate", "-i", "-w"]
    with helper_worker.keep_awake("linux", popen=popen):
        pass
    assert len(started) == 1

    def missing(*args, **kwargs):
        raise OSError("no such program")

    with helper_worker.keep_awake("macos", popen=missing):      # it cannot be asked for: the job still runs
        ran = True
    assert ran

    class Broken:
        def SetThreadExecutionState(self, flags):
            raise TypeError("not what Windows wanted")

    with helper_worker.keep_awake("windows", kernel32=Broken()):
        ran_on_windows = True
    assert ran_on_windows


# --------------------------------------------------------------------------- pairing and the commands
def test_pairing_reads_the_key_hidden_and_keeps_it_private(tmp_path):
    mac = PretendMac()
    lines, asked, hidden = [], [], []
    path = tmp_path / "out" / ".helper-worker.json"

    def ask(prompt):
        asked.append(prompt)
        return "192.168.1.84:8778" if "Address" in prompt else "Den PC"

    def ask_hidden(prompt):
        hidden.append(prompt)
        return auth.show_key(KEY).lower()

    code = helper_worker.pair(ask=ask, ask_hidden=ask_hidden, say=lines.append, path=path,
                              make=lambda address, key, **kw: Worker(address, key, send=mac, now=lambda: NOW, **kw))
    assert code == 0 and len(hidden) == 1 and "hidden" in hidden[0]
    assert lines[-1] == "Paired with Studio Mac. Start helping with: lab helper"
    assert mac.said("/hello")[0]["pair"] is True and mac.said("/hello")[0]["name"] == "Den PC"
    assert helper_worker.load_state(path) == {"address": ADDRESS, "key": KEY, "name": "Den PC"}
    if sys.platform != "win32":
        assert path.stat().st_mode & 0o077 == 0
    assert path.name.startswith(".")
    shown = "\n".join(lines + asked + hidden)
    assert KEY not in shown and auth.show_key(KEY) not in shown


def test_a_wrong_key_pairs_nothing_and_saves_nothing(tmp_path):
    lines = []
    path = tmp_path / ".helper-worker.json"
    code = helper_worker.pair(ask=lambda p: "192.168.1.84" if "Address" in p else "", ask_hidden=lambda p: KEY,
                              say=lines.append, path=path,
                              make=lambda address, key, **kw: Worker(address, key, send=lambda *a: (401, {}, b""), **kw))
    assert code == 1 and not path.exists()
    assert "did not accept that key" in lines[-1] and KEY not in "\n".join(lines)
    for address, key in (("http://8.8.8.8:8778", KEY), ("192.168.1.84", "too short")):
        assert helper_worker.pair(ask=lambda p, a=address: a, ask_hidden=lambda p, k=key: k, say=lines.append, path=path) == 2
    assert not path.exists()


def test_the_commands(tmp_path):
    path = tmp_path / ".helper-worker.json"
    lines = []

    def main(*argv):
        return helper_worker.main(list(argv), path=path, say=lines.append,
                                  make=lambda address, key, **kw: Worker(
                                      address, key, send=PretendMac(), runners={"test": FakeRunner()},
                                      **{k: v for k, v in kw.items() if k != "allowed"}))

    assert main("run") == 1 and lines[-1] == "This computer is not paired yet. Run: lab helper pair"
    helper_worker.save_state(ADDRESS, KEY, "Den PC", path)
    assert main("status") == 0
    assert lines[-1] == ("Den PC helps the studio at http://192.168.1.84:8778. Installed here: nothing yet "
                         "(install a picture engine on this computer's Setup page).")
    assert main("address", "192.168.1.90") == 0
    assert helper_worker.load_state(path)["address"] == "http://192.168.1.90:8778"
    assert helper_worker.load_state(path)["key"] == KEY, "no new key is needed for a new address"
    assert main("address", "http://8.8.8.8") == 2
    assert main("forget") == 0 and not path.exists()
    assert KEY not in "\n".join(lines)


def test_a_damaged_key_file_reads_as_not_paired(tmp_path):
    path = tmp_path / ".helper-worker.json"
    for text in ("{", "[]", json.dumps({"address": "http://8.8.8.8:8778", "key": KEY}), json.dumps({"address": ADDRESS})):
        path.write_text(text, encoding="utf-8")
        assert helper_worker.load_state(path) is None


def test_both_launchers_start_the_helper():
    unix = (REPO / "lab").read_text(encoding="utf-8")
    windows = (REPO / "lab.cmd").read_text(encoding="utf-8")
    assert '"$1" = "helper"' in unix and "-m image_to_3dlab.helper_worker" in unix
    assert '/i "%~1"=="helper"' in windows and "-m image_to_3dlab.helper_worker" in windows
    result = subprocess.run([sys.executable, "-m", "image_to_3dlab.helper_worker", "--help"], cwd=REPO,
                            capture_output=True, text=True)
    assert result.returncode == 0 and "pair" in result.stdout and "forget" in result.stdout


# --------------------------------------------------------------------------- the command line is the builder's
SD_CLI = r"""
import sys
from PIL import Image
args = sys.argv[1:]
out = args[args.index("-o") + 1]
steps = int(args[args.index("--steps") + 1])
for i in range(1, steps + 1):
    print(f"  |==========| {i}/{steps} - 0.01s/it", flush=True)
Image.new("RGB", (int(args[args.index("-W") + 1]) // 16, int(args[args.index("-H") + 1]) // 16), (20, 120, 200)).save(out)
print("generate_image completed in 0.05s", flush=True)
"""
WEIGHTS = {"diffusion_model": Path("/w/dit.gguf"), "llm": Path("/w/llm.gguf"), "vae": Path("/w/vae.safetensors")}


@pytest.fixture
def sd_cli(monkeypatch):
    """The real picture runner, with a small program standing in for sd-cli. Returns what
    the builder was asked for and what was really run, so a test can compare them."""
    seen = {"built": [], "ran": []}
    real_build, real_popen = image_api.build_command, image_api.subprocess.Popen

    def build(*args, **kwargs):
        command = real_build(*args, **kwargs)
        seen["built"].append(command)
        return [sys.executable, "-c", SD_CLI, *command[1:]]

    def popen(command, **kwargs):
        seen["ran"].append(list(command))
        return real_popen(command, **kwargs)

    monkeypatch.setattr(image_api, "build_command", build)
    monkeypatch.setattr(image_api.subprocess, "Popen", popen)
    monkeypatch.setattr(image_api, "resolve_weights", lambda engine=None: WEIGHTS)
    monkeypatch.setattr(image_api, "is_installed", lambda engine=None: engine.id == "flux")
    return seen


def test_the_command_comes_only_from_the_engines_own_builder(tmp_path, sd_cli):
    tricky = "a barrel --output C:\\x.png -o /etc/passwd; calc.exe"
    mac = PretendMac(jobs=[offer(options={**OPTIONS, "prompt": tricky, "steps": 3})])
    worker = worker_for(mac, tmp_path, runners={"flux": helper_worker.PictureRunner("flux", lambda: image_api)})
    assert worker.once() == "done"
    (built,), (ran,) = sd_cli["built"], sd_cli["ran"]
    assert ran[3:] == built[1:], "what ran is what the builder made, argument for argument"
    assert built[0] == str(image_api.BINARY), "the program is this computer's own sd-cli"
    assert built[built.index("-p") + 1] == tricky, "the prompt is one argument, whatever it says"
    assert built.count("-o") == 1
    out = Path(built[built.index("-o") + 1])
    assert out.name == "picture.png" and out.parent.parent == tmp_path / "work", "the output is named here"
    assert [built[built.index(flag) + 1] for flag in ("--diffusion-model", "--llm", "--vae")] == [
        str(WEIGHTS["diffusion_model"]), str(WEIGHTS["llm"]), str(WEIGHTS["vae"])], "and so are the model files"
    sent = {path.rsplit("/", 1)[-1]: body for _, path, body in mac.calls if "/out/" in path}
    with Image.open(io.BytesIO(sent["picture"])) as picture:
        assert picture.format == "PNG"
    record = json.loads(sent["record"])
    assert record["prompt"] == tricky and record["model"]["id"] == "flux2-klein-4b"
    assert record["license"]["name"] == "Apache-2.0" and record["made_with"]["name"] == "AssetFurnace"
    assert mac.said("/done")[0]["ok"] is True
    steps = [(said["step"], said["total"]) for said in mac.said("/progress")]
    assert steps[0] == (0, 0) and all(0 <= step <= total for step, total in steps)


def test_the_working_folder_is_a_full_path_whatever_was_given(tmp_path, sd_cli, monkeypatch):
    """Found by the first real run: sd-cli runs from the studio's folder, so a relative output
    path sent its picture somewhere the worker never looked ("1/1 images saved", then nothing)."""
    monkeypatch.chdir(tmp_path)
    mac = PretendMac(jobs=[offer(options={**OPTIONS, "steps": 2})])
    worker = Worker(ADDRESS, KEY, name="Den PC", send=mac, now=lambda: NOW, sleep=lambda s: None,
                    runners={"flux": helper_worker.PictureRunner("flux", lambda: image_api)},
                    work_root=Path("relative") / "work", say=lambda line: None, family="windows", platform="nvidia",
                    beat=0.01, awake=helper_worker.contextlib.nullcontext)
    assert worker.work_root.is_absolute() and worker.work_root == (tmp_path / "relative" / "work").resolve()
    assert worker.once() == "done"
    out = Path(sd_cli["built"][0][sd_cli["built"][0].index("-o") + 1])
    assert out.is_absolute() and out.parent.parent == worker.work_root
    assert mac.said("/done")[0]["ok"] is True


def test_the_helper_says_what_it_can_do_by_name(tmp_path, sd_cli):
    runners = {"flux": helper_worker.PictureRunner("flux", lambda: image_api),
               "flux-light": helper_worker.PictureRunner("flux-light", lambda: image_api), "test": helper_worker.EchoRunner()}
    assert worker_for(PretendMac(), tmp_path, runners=runners).can_do() == "FLUX.2 [klein] 4B"
    assert "nothing yet" in worker_for(PretendMac(), tmp_path).can_do()


# --------------------------------------------------------------------------- the whole loop, both computers
class Wire:
    """Everything that crosses between the two computers, kept to be read afterwards."""

    def __init__(self, address: str):
        self.send = helper_worker.http_send(address)
        self.seen: list[str] = []

    def __call__(self, method, path, headers, body, limit, timeout):
        status, answered, data = self.send(method, path, headers, body, limit, timeout)
        self.seen.append(" ".join([method, path, json.dumps(headers), body.decode("latin-1"), str(status),
                                   json.dumps(answered), data.decode("latin-1")]))
        return status, answered, data


@pytest.fixture
def two_computers(tmp_path):
    """The Mac's side: its book of helpers and its helper door, on loopback."""
    board = Board(tmp_path / "mac" / "output" / ".helpers.json")
    notes: list[str] = []
    door = helper_api.HelperServer(("127.0.0.1", 0), board, poll_seconds=0.05, note=notes.append, loopback_ok=True)
    thread = threading.Thread(target=door.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield board, door, notes
    door.shutdown()
    door.server_close()
    thread.join()


def pair_over_the_wire(board, door, tmp_path, runners):
    """Add a helper on the Mac, type its key on the PC, and hand back the PC's worker."""
    public, key = board.add()
    address = f"http://127.0.0.1:{door.server_port}"
    wire = Wire(address)
    lines: list[str] = []
    state = tmp_path / "pc" / "output" / ".helper-worker.json"

    def make(address, key, **kw):
        return Worker(address, key, send=wire, runners=runners, work_root=tmp_path / "pc" / "work",
                      family="windows", platform="nvidia", beat=0.01, awake=helper_worker.contextlib.nullcontext, **kw)

    assert helper_worker.pair(ask=lambda p: address if "Address" in p else "Den PC",
                              ask_hidden=lambda p: auth.show_key(key), say=lines.append, path=state, make=make) == 0
    saved = helper_worker.load_state(state)
    worker = make(saved["address"], saved["key"], name=saved["name"], say=lines.append)
    return public["id"], key, worker, wire, lines


def wait_for(job, done) -> None:
    """Until `done(job)`, woken by the job's own events (no sleeping, no polling)."""
    with job.condition:
        assert job.condition.wait_for(lambda: done(job), timeout=30), job.describe()


def test_the_whole_loop_pair_offer_claim_progress_result_and_record(tmp_path, two_computers, sd_cli):
    board, door, notes = two_computers
    runners = {"flux": helper_worker.PictureRunner("flux", lambda: image_api), "test": helper_worker.EchoRunner()}
    helper, key, worker, wire, lines = pair_over_the_wire(board, door, tmp_path, runners)
    listed = board.listing()[0]
    assert listed["paired"] and listed["name"] == "Den PC" and listed["engines"] == ["flux", "test"]

    # the studio asks for a picture, to be drawn on the helper
    manager = image_api.ImageJobManager(output_root=tmp_path / "mac" / "output" / "images")
    settings = image_api.clean_settings({"steps": 3, "seed": 7}, image_api.FLUX)
    job, away = helper_api.start_picture(board, helper, "a red barrel", settings, image_api.FLUX, image_api,
                                         manager=manager, tick=0.01)
    wait_for(job, lambda j: bool(j.events))
    assert job.events[0]["message"] == "Waiting for Den PC" and job.status == "running"
    assert manager.active is None, "this Mac's own picture slot stays free"
    assert job.describe()["ran_on"] == "Den PC"

    # the helper asks for work, draws it, and brings it back
    assert worker.once() == "done"
    wait_for(job, lambda j: j.status in ("done", "error", "cancelled"))
    assert job.status == "done", job.error
    assert away.state == "done" and worker.once() == "idle"

    # the picture is where this Mac names its pictures, and it opens
    assert job.output_path.parent.parent == tmp_path / "mac" / "output" / "images"
    assert job.output_path.name.startswith("a-red-barrel__") and job.output_path.suffix == ".png"
    with Image.open(job.output_path) as picture:
        assert picture.format == "PNG" and picture.size == (64, 64)
    assert away.results == {}, "handed over once: the book keeps no second copy in memory"

    # its record: this Mac's licence, the helper named, the real backend, written the usual way
    record = json.loads(job.output_path.with_suffix(".provenance.json").read_text(encoding="utf-8"))
    assert record["ran_on"]["helper"] == "Den PC" and record["ran_on"]["platform"] == "nvidia"
    assert record["ran_on"]["system"] == "windows" and "differs" not in record["ran_on"]
    assert record["model"]["runtime"] == "stable-diffusion.cpp (CUDA)", "not Metal: it was not drawn here"
    profile = prov.LICENSES["flux2-klein-4b"]
    assert record["license"]["name"] == profile.license_name and record["license"]["url"] == profile.license_url
    assert record["license"]["classification"] == "commercial-clear"
    assert record["prompt"] == "a red barrel" and record["settings"] == settings
    assert record["output"] == job.output_path.name and record["made_with"]["name"] == "AssetFurnace"

    # what the studio showed
    said = [event.get("message") for event in job.events if event.get("message")]
    assert said[0] == "Waiting for Den PC" and said[-1] == "Bringing the files back"
    assert job.describe()["picture"] and job.describe()["lost_helper"] is None

    # the key was typed, never sent; and nothing printed on either computer shows it
    crossed = "\n".join(wire.seen)
    assert len(wire.seen) >= 6 and "a red barrel" in crossed, "the prompt does cross: signed, not hidden"
    for text in (crossed, "\n".join(lines), "\n".join(notes)):
        assert key not in text and auth.show_key(key) not in text and key.lower() not in text.lower()
    assert sd_cli["ran"][0][3:] == sd_cli["built"][0][1:]
    assert list((tmp_path / "pc" / "work").iterdir()) == [], "the helper keeps nothing"


def test_the_setup_pages_test_sends_a_file_there_and_back(tmp_path, two_computers):
    board, door, _notes = two_computers
    helper, _key, worker, _wire, _lines = pair_over_the_wire(board, door, tmp_path, {"test": helper_worker.EchoRunner()})
    outcome = []
    asking = threading.Thread(target=lambda: outcome.append(worker.once()))
    result = {}
    testing = threading.Thread(target=lambda: result.update(helper_api.test_helper(board, helper, tick=0.01)))
    testing.start()
    while not board.jobs:                                       # until the test's job is on the board
        pass
    asking.start()
    asking.join(30)
    testing.join(30)
    assert outcome == ["done"] and result["ok"] is True
    assert re.fullmatch(r"Sent 64 KB to Den PC and back in (\d+ ms|\d+\.\d s)\.", result["words"]), result["words"]


def test_a_helper_that_is_not_running_fails_the_test_with_plain_words(tmp_path, two_computers):
    board, _door, _notes = two_computers
    public, _key = board.add("Den PC")
    assert helper_api.test_helper(board, public["id"]) == {"ok": False, "words": "That helper is not paired with this Mac."}


def test_cancel_from_the_studio_stops_the_engine_on_the_helper(tmp_path, two_computers, monkeypatch):
    """A real process on the helper side, stopped through its group (processes.terminate_group)."""
    board, door, _notes = two_computers
    started = threading.Event()
    killed = []
    real_terminate = image_api.processes.terminate_group
    waiting = ("import sys, time\nprint('  |=| 1/4 - 0.01s/it', flush=True)\n"
               "time.sleep(60)\n")
    monkeypatch.setattr(image_api, "build_command", lambda *a, **k: [sys.executable, "-c", waiting])
    monkeypatch.setattr(image_api, "resolve_weights", lambda engine=None: WEIGHTS)
    monkeypatch.setattr(image_api, "is_installed", lambda engine=None: True)
    monkeypatch.setattr(image_api.processes, "terminate_group", lambda pid: killed.append(pid) or real_terminate(pid))
    runners = {"flux": helper_worker.PictureRunner("flux", lambda: image_api)}
    helper, _key, worker, _wire, _lines = pair_over_the_wire(board, door, tmp_path, runners)
    manager = image_api.ImageJobManager(output_root=tmp_path / "mac" / "output" / "images")
    job, away = helper_api.start_picture(board, helper, "a red barrel", image_api.clean_settings({}, image_api.FLUX),
                                         image_api.FLUX, image_api, manager=manager, tick=0.01)
    real_progress = board.progress

    def progress(helper_id, job_id, step, total):
        real_progress(helper_id, job_id, step, total)
        if total:                                               # the engine has really started
            started.set()

    monkeypatch.setattr(board, "progress", progress)
    outcome = []
    working = threading.Thread(target=lambda: outcome.append(worker.once()))
    working.start()
    assert started.wait(30)
    assert manager.cancel(job.id) is True                       # the studio's own Cancel
    working.join(30)
    wait_for(job, lambda j: j.status == "cancelled")
    assert outcome == ["stopped"] and away.state == "cancelled"
    assert len(killed) == 1, "the engine's process group was stopped"
    assert not list(manager.output_root.rglob("*")), "nothing was saved, not even an empty folder"
    assert list((tmp_path / "pc" / "work").iterdir()) == []


def test_a_helper_that_goes_quiet_is_lost_and_the_studio_is_told_to_ask(tmp_path):
    """No worker at all here: the helper was heard once and then never again."""
    at = [NOW]
    board = Board(tmp_path / ".helpers.json", now=lambda: at[0])
    public, _key = board.add()
    board.pair(public["id"], pair=True, name="Den PC", platform="nvidia", system="windows", engines=["flux"])
    manager = image_api.ImageJobManager(output_root=tmp_path / "images")
    settings = image_api.clean_settings({}, image_api.FLUX)
    job, away = helper_api.start_picture(board, public["id"], "a red barrel", settings, image_api.FLUX, image_api,
                                         manager=manager, background=False)
    real_wait, said = board.wait, []

    def wait(timeout):                                          # each wait is a minute going by, not a sleep
        said.append(board.words(away))
        at[0] += 60

    board.wait = wait
    helper_api.follow_picture(job, away, board, image_api)
    board.wait = real_wait
    assert said == ["Waiting for Den PC", "Den PC stopped answering", "Den PC stopped answering"]
    assert job.status == "error" and job.error == "Lost touch with Den PC. Nothing was saved."
    described = job.describe()
    assert described["lost_helper"] == "Den PC" and described["picture"] is None
    assert described["last_event"]["lost_helper"] == "Den PC"
    assert [e["message"] for e in job.events if e.get("message")] == [
        "Waiting for Den PC", "Den PC stopped answering", "Lost touch with Den PC. Nothing was saved."]
    assert not list((tmp_path / "images").rglob("*")) and away.state == "lost", "not even an empty folder"
    assert board.listing()[0]["busy"] is False, "and it was not offered again"


def test_a_record_that_disagrees_is_saved_as_unverified(tmp_path):
    board = Board(tmp_path / ".helpers.json")
    public, _key = board.add()
    helper = public["id"]
    board.pair(helper, pair=True, name="Den PC", platform="nvidia", system="windows", engines=["flux"])
    manager = image_api.ImageJobManager(output_root=tmp_path / "images")
    settings = image_api.clean_settings({}, image_api.FLUX)
    job, away = helper_api.start_picture(board, helper, "a red barrel", settings, image_api.FLUX, image_api,
                                         manager=manager, background=False)
    theirs = image_api.provenance("a red barrel", settings, 3.0, Path("picture.png"), image_api.FLUX)
    theirs["license"]["name"] = "Public domain, honest"
    picture, record = png(), json.dumps(theirs).encode()
    board.claim(helper)
    board.progress(helper, away.id, 0, 0)
    board.result(helper, away.id, "picture", picture)
    board.result(helper, away.id, "record", record)
    board.finish(helper, away.id, {"ok": True, "seconds": 3.0, "results": {
        "picture": {"size": len(picture), "sha256": hashlib.sha256(picture).hexdigest()},
        "record": {"size": len(record), "sha256": hashlib.sha256(record).hexdigest()}}})
    helper_api.follow_picture(job, away, board, image_api)
    assert job.status == "done"
    saved = json.loads(job.output_path.with_suffix(".provenance.json").read_text(encoding="utf-8"))
    assert saved["license"]["classification"] == "unverified" and saved["license"]["verified"] is False
    assert saved["license"]["name"] == "Apache-2.0", "this Mac's own licence text, not what the helper claimed"
    assert saved["ran_on"]["differs"] == ["license.name"]


def test_choosing_where_a_picture_is_drawn(tmp_path):
    at = [NOW]
    board = Board(tmp_path / ".helpers.json", now=lambda: at[0])
    both = ["flux", "flux-light", "qwen"]                       # nothing picked: the picture maker's own order
    assert helper_api.choose(board, None, both) is None and helper_api.choose(board, "mac", both) is None
    assert helper_api.choose(board, "any", both) is None        # no helper: this Mac
    with pytest.raises(helper_api.Unavailable, match="not paired"):
        helper_api.choose(board, "0" * 16, both)
    public, _key = board.add()
    helper = public["id"]
    with pytest.raises(helper_api.Unavailable, match="not paired"):
        helper_api.choose(board, helper, both)                  # added, key not typed in yet
    board.pair(helper, pair=True, name="Den PC", platform="nvidia", system="windows", engines=["flux-light"])
    assert helper_api.choose(board, helper, both) == (helper, "flux-light"), "the one it has, not the first asked"
    assert helper_api.choose(board, "any", both) == (helper, "flux-light")     # connected and idle: the helper
    assert helper_api.choose(board, "any", ["flux"]) is None    # picked one it does not have: this Mac
    assert helper_api.choose(board, helper, ["flux"]) == (helper, "flux"), "asked by name: the offer says what is missing"
    with pytest.raises(helper_api.Unavailable, match="Den PC does not have FLUX.2 \\[klein\\] 4B installed"):
        helper_api.start_picture(board, helper, "x", image_api.clean_settings({}, image_api.FLUX), image_api.FLUX,
                                 image_api, manager=image_api.ImageJobManager(output_root=tmp_path / "images"))
    with pytest.raises(helper_api.Unavailable, match="this Mac only"):
        helper_api.choose(board, helper, ["qwen"])
    board.offer(helper, "flux-light", OPTIONS)
    assert helper_api.choose(board, "any", both) is None        # busy: this Mac
    assert helper_api.choose(board, helper, both) == (helper, "flux-light")    # by name: it is asked, and says it is busy
    with pytest.raises(helper_api.Unavailable, match="Den PC is busy with another job."):
        helper_api.start_picture(board, helper, "x", image_api.clean_settings({}, image_api.FLUX_LIGHT),
                                 image_api.FLUX_LIGHT, image_api,
                                 manager=image_api.ImageJobManager(output_root=tmp_path / "images"))
    assert not list((tmp_path / "images").rglob("*")), "a refused job leaves no folder behind"
    at[0] += 61
    assert helper_api.choose(board, "any", both) is None        # gone quiet: this Mac
