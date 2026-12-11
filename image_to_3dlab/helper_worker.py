"""The helper machine's side: `lab helper`, run on the second computer (docs/helper.md).

    lab helper pair      type the address and the one-time key shown on the Mac
    lab helper           ask the Mac for work, do it, send it back; Ctrl+C stops it
    lab helper status    who this computer helps, and what it can do
    lab helper address   the Mac's address changed: say the new one (no new key needed)
    lab helper forget    delete the key kept here

This computer calls the Mac; it opens no port of its own. What it will and will not do:

- It runs only the engines in `RUNNERS`, and only those installed here. It never downloads
  anything: installing is done by a person, on this computer's own Setup page.
- A job is checked again here with this computer's own copy of the rules
  (helper_engines.py). The command line is built here, by the engine's own code. Nothing the
  Mac sends is run, used as a path or used as a file name.
- Every answer from the Mac is checked against the pairing key before it is believed. An
  answer that fails is ignored, so something pretending to be the Mac gets nowhere.
- It keeps this computer awake only while a job runs.

Written to run the same on Windows, macOS and Linux: no signals, no shell, no fixed paths.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import hashlib
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from image_to_3dlab import helper_auth, helper_engines
from image_to_3dlab.host import host_platform, os_family

REPO = Path(__file__).resolve().parents[1]
STATE_FILE = REPO / "output" / ".helper-worker.json"
WORK_ROOT = REPO / "output" / ".helper-work"
DEFAULT_PORT = 8778
ALLOW_ENV = "I3D_HELPER_ENGINES"   # e.g. "flux,test": run only these here, whatever else is installed
SMALL = 64 * 1024               # the most a plain answer may weigh
BEAT_SECONDS = 2.0              # how often a running job tells the Mac it is alive
ASK_TIMEOUT = 40.0              # the Mac holds "any work?" for about 25 s
CALL_TIMEOUT = 20.0
HOME_NETWORKS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

Send = Callable[[str, str, dict[str, str], bytes, int, float], tuple[int, dict[str, str], bytes]]


CLOCKS = "The two computers' clocks are more than two minutes apart. Set both to the right time."
# what an unsigned refusal most likely means, said as a guess because it cannot be checked
UNSIGNED = {
    401: "The Mac did not accept this computer's key. If you pressed Forget on the Mac, pair again: lab helper pair",
    403: "The Mac refused this computer: it only listens to its own home network.",
    404: "Nothing at that address is listening for helpers. Is Listen for helpers on?",
    429: "The Mac is not listening to this computer for a few minutes, after too many refused tries.",
}
GIVE_UP_SECONDS = 180           # out of touch this long mid-job: stop, as the Mac has given up too


class Untrusted(Exception):
    """An answer that did not check out against the key. It is not believed or acted on."""


class Stop(Exception):
    """The Mac says this job is over (cancelled, lost, forgotten). Stop and send nothing."""


class NewSession(Exception):
    """The Mac does not know this session (it restarted): say hello again."""


class RunFailed(Exception):
    """The engine could not do the job. The words go back to the Mac."""


# --------------------------------------------------------------------------- where the Mac is
def check_address(text: str) -> str:
    """`http://192.168.1.20:8778` from whatever was typed. Only a home-network address (or
    this same computer): the link is signed but not hidden, so it never leaves the house."""
    typed = str(text or "").strip().rstrip("/")
    parts = urlsplit(typed if "://" in typed else f"http://{typed}")
    try:
        host, port = parts.hostname or "", parts.port or DEFAULT_PORT
        ip = ipaddress.ip_address(host)
    except ValueError:
        raise ValueError("Type the address shown on the Mac, like http://192.168.1.20:8778") from None
    if parts.scheme != "http" or parts.path or parts.query or parts.username:
        raise ValueError("Type the address shown on the Mac, like http://192.168.1.20:8778")
    if not (ip.is_loopback or (ip.version == 4 and any(ip in network for network in HOME_NETWORKS))):
        raise ValueError(f"{host} is not a home-network address. The helper only talks to a Mac on the same Wi-Fi.")
    return f"http://{host}:{port}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None             # the Mac never sends us elsewhere; something that tries is refused


def http_send(address: str) -> Send:
    """Plain HTTP to the one address this helper was paired with: no proxy, no redirects, and
    never more of an answer read than the caller said it would take."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def send(method: str, path: str, headers: dict[str, str], body: bytes, limit: int, timeout: float):
        request = urllib.request.Request(address + path, data=body if method == "POST" else None,
                                         method=method, headers=headers)
        try:
            response = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            try:
                length = int(response.headers.get("Content-Length") or -1)
            except ValueError:
                length = -1
            if not 0 <= length <= limit:
                raise Untrusted("the answer did not say its size, or was too large")
            data = response.read(length)
            if len(data) != length:
                raise Untrusted("the answer was cut short")
            return response.status, dict(response.headers.items()), data

    return send


# --------------------------------------------------------------------------- staying awake
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


@contextlib.contextmanager
def keep_awake(family: str | None = None, *, kernel32=None, popen=subprocess.Popen) -> Iterator[None]:
    """Stop this computer sleeping for as long as the block runs, and not a moment longer.
    Never fails a job: if it cannot be asked for, the job runs anyway."""
    family = family or os_family()
    release: Callable[[], Any] | None = None
    try:
        if family == "windows":
            if kernel32 is None:
                import ctypes

                kernel32 = ctypes.windll.kernel32
            # asked for and given back on this same thread: Windows keeps the request per thread
            kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
            release = lambda: kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        elif family == "macos":
            child = popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())],
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            release = child.terminate
    except Exception:               # whatever went wrong asking: the job matters more than the nap
        release = None
    try:
        yield
    finally:
        if release is not None:
            with contextlib.suppress(Exception):
                release()


# --------------------------------------------------------------------------- the engines, here
class Run:
    """One job running in its own thread. `work(self)` returns {result slot: file} or raises."""

    def __init__(self, work: Callable[[Run], dict[str, Path]], stop: Callable[[], None] | None = None):
        self.step, self.total = 0, 0
        self.results: dict[str, Path] = {}
        self.error: str | None = None
        self.stopped = False
        self._stop = stop
        self._work = work
        self._thread = threading.Thread(target=self._go, daemon=True)

    def _go(self) -> None:
        try:
            self.results = self._work(self)
        except Exception as exc:        # whatever the engine raised is the reason sent back
            self.error = str(exc) or type(exc).__name__

    def start(self) -> Run:
        self._thread.start()
        return self

    def alive(self) -> bool:
        return self._thread.is_alive()

    def wait(self, seconds: float | None) -> None:
        self._thread.join(seconds)

    def stop(self) -> None:
        self.stopped = True
        if self._stop is not None:
            self._stop()


def _pictures():
    """The picture maker (viewer/image_api.py): the same code the studio draws with."""
    viewer = str(REPO / "viewer")
    if viewer not in sys.path:
        sys.path.insert(0, viewer)
    import image_api

    return image_api


class PictureRunner:
    """Text to picture with one of the picture maker's engines, through its own runner: the
    command line comes from `image_api.build_command`, the files from this computer's own
    model folder, and the output file is named here."""

    def __init__(self, engine_id: str, pictures: Callable[[], Any] = _pictures):
        self.engine_id, self._pictures = engine_id, pictures

    def installed(self) -> bool:
        pictures = self._pictures()
        return pictures.is_installed(pictures.ENGINES[self.engine_id])

    def start(self, options: dict[str, Any], inputs: dict[str, Path], work: Path) -> Run:
        pictures = self._pictures()
        engine = pictures.ENGINES[self.engine_id]
        prompt = options["prompt"]
        settings = pictures.clean_settings({k: v for k, v in options.items() if k != "prompt"}, engine)
        manager = pictures.ImageJobManager(output_root=work)
        job = manager.create(prompt, settings, output_path=work / "picture.png", engine=engine)

        def draw(run: Run) -> dict[str, Path]:
            watcher = threading.Thread(target=self._watch, args=(job, run), daemon=True)
            watcher.start()
            pictures.run_job(job, manager)
            watcher.join(5)
            if job.status != "done":
                raise RunFailed(job.error or "the picture was not made")
            return {"picture": job.output_path, "record": job.output_path.with_suffix(".provenance.json")}

        return Run(draw, stop=lambda: manager.cancel(job.id))

    @staticmethod
    def _watch(job, run: Run) -> None:
        """Copy the runner's step count to the run as it changes."""
        seen = 0
        while True:
            with job.condition:
                if seen >= len(job.events) and job.status not in ("done", "error", "cancelled"):
                    job.condition.wait(1.0)
                fresh, seen = job.events[seen:], len(job.events)
                over = job.status in ("done", "error", "cancelled")
            for event in fresh:
                if event.get("total_steps"):
                    run.total = int(event["total_steps"])
                    run.step = int(event.get("step") or run.step)
            if over and not fresh:
                return


class EchoRunner:
    """Setup's Test: hand the file straight back. Always here; it needs nothing installed."""

    def installed(self) -> bool:
        return True

    def start(self, options: dict[str, Any], inputs: dict[str, Path], work: Path) -> Run:
        return Run(lambda run: {"file": inputs["file"]})


def default_runners() -> dict[str, Any]:
    return {"flux": PictureRunner("flux"), "flux-light": PictureRunner("flux-light"), "test": EchoRunner()}


# --------------------------------------------------------------------------- the worker
class Worker:
    def __init__(self, address: str, key: str, *, name: str | None = None, send: Send | None = None,
                 runners: dict[str, Any] | None = None, allowed: set[str] | None = None,
                 now: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 work_root: Path = WORK_ROOT, say: Callable[[str], None] = print,
                 family: str | None = None, platform: str | None = None, beat: float = BEAT_SECONDS,
                 awake: Callable[..., Any] = keep_awake, clock: Callable[[], float] = time.monotonic):
        self.address = check_address(address)
        self.key = helper_auth.clean_key(key)
        self.name = helper_engines.plain_name(name or socket.gethostname(), "helper")
        self.send = send or http_send(self.address)
        self.runners = default_runners() if runners is None else runners
        # this computer's own list of what it will run; a job for anything else is refused
        self.allowed = set(self.runners) if allowed is None else set(allowed) & set(self.runners)
        self.now, self.sleep, self.say, self.beat, self.awake, self.clock = now, sleep, say, beat, awake, clock
        # A full path: the engine runs from another folder, and a relative one would mean a
        # different place to it (the first real run lost its picture exactly that way).
        self.work_root = Path(work_root).resolve()
        self.family = family or os_family()
        self.platform = platform or host_platform()
        self.session: str | None = None
        self.counter = 0
        self.studio = "the Mac"

    # -- talking to the Mac
    def call(self, method: str, path: str, said: dict[str, Any] | bytes | None = None, *,
             limit: int = SMALL, timeout: float = CALL_TIMEOUT, hello: bool = False) -> tuple[int, bytes]:
        """One signed call. Returns only an answer that checked out against the key."""
        body = said if isinstance(said, bytes) else b"" if method == "GET" else json.dumps(said or {}).encode()
        if hello:
            session, counter = helper_auth.NO_SESSION, 0
        else:
            if self.session is None:
                raise NewSession
            self.counter += 1
            session, counter = self.session, self.counter
        headers = helper_auth.sign_request(self.key, session=session, counter=counter, method=method,
                                           path=path, body=body, now=self.now())
        if method == "POST":
            headers["Content-Type"] = "application/octet-stream" if isinstance(said, bytes) else "application/json"
        status, answered, data = self.send(method, path, headers, body, max(limit, SMALL), timeout)
        lowered = {str(name).lower(): text for name, text in answered.items()}
        try:
            helper_auth.check_answer(
                self.key, session=session, counter=counter, nonce=headers[helper_auth.H_NONCE], status=status,
                headers={name: lowered.get(name.lower()) for name in (helper_auth.H_TIME, helper_auth.H_SIGNATURE)},
                body=data, now=self.now())
        except helper_auth.Refused as refused:
            # An answer without a good signature is only ever a hint for the person reading
            # this window. Nothing is done because of it.
            raise Untrusted(CLOCKS if refused.why == "stale" else UNSIGNED.get(
                status, f"an answer ({status}) failed its check against the key")) from None
        if status == 409 and self._json(data).get("error") == "session":
            self.session = None
            raise NewSession
        if status == 409 and self._json(data).get("error") == "clock":
            raise Untrusted(CLOCKS)
        if status == 410:
            raise Stop(str(self._json(data).get("gone") or "over"))
        return status, data

    @staticmethod
    def _json(data: bytes) -> dict[str, Any]:
        try:
            value = json.loads(data or b"{}")
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def installed(self) -> list[str]:
        """What this computer can do right now: allowed here, and set up here."""
        return [engine_id for engine_id in helper_engines.ENGINES if self._ready(engine_id)]

    def can_do(self) -> str:
        """What is installed here, by name, for the person at this computer."""
        names = [helper_engines.ENGINES[e].label for e in self.installed() if e != "test"]
        return ", ".join(names) or "nothing yet (install a picture engine on this computer's Setup page)"

    def _ready(self, engine_id: str) -> bool:
        runner = self.runners.get(engine_id)
        if runner is None or engine_id not in self.allowed:
            return False
        try:
            return bool(runner.installed())
        except Exception:               # a broken install is "not installed", not a crash
            return False

    def hello(self, pair: bool = False) -> None:
        status, data = self.call("POST", "/helper/v1/hello", {
            "pair": pair, "name": self.name, "platform": self.platform, "system": self.family,
            "engines": self.installed()}, hello=True)
        answer = self._json(data)
        session = answer.get("session")
        if status != 200 or not isinstance(session, str) or len(session) != 32:
            raise Untrusted({"already paired": "This key was already used to pair. On the Mac, press Add a helper for a new one.",
                             "not paired": "This computer is not paired yet. Run: lab helper pair"}
                            .get(str(answer.get("error")), f"the Mac answered {status}"))
        self.session, self.counter = session, 0
        self.studio = helper_engines.plain_name(answer.get("studio"), "the Mac")

    # -- one round
    def once(self) -> str:
        """Ask for work once and do it if there is some. Says what happened in one word."""
        if self.session is None:
            self.hello()
        try:
            _, data = self.call("POST", "/helper/v1/work", {"engines": self.installed()}, timeout=ASK_TIMEOUT)
        except NewSession:
            return "hello again"
        offer = self._json(data).get("job")
        if offer is None:
            return "idle"
        try:
            return self.work(offer)
        except Stop as stop:
            self.say(f"Stopped: the studio no longer wants this job ({stop}).")
            return "stopped"
        except NewSession:
            return "hello again"

    def _refuse(self, offer: Any, why: str) -> str:
        job_id = offer.get("id") if isinstance(offer, dict) else None
        self.say(f"Refused a job: {why}")
        if isinstance(job_id, str) and helper_engines.JOB_ID.fullmatch(job_id):
            self.call("POST", f"/helper/v1/jobs/{job_id}/done", {"ok": False, "error": why})
        return "refused"

    def work(self, offer: Any) -> str:
        try:
            job = helper_engines.check_job(offer, allowed=self.allowed)    # this computer's own rules
        except ValueError as exc:
            return self._refuse(offer, str(exc))
        engine = helper_engines.ENGINES[job["engine"]]
        runner = self.runners.get(engine.id)
        if runner is None or engine.id not in self.installed():
            return self._refuse(job, f"{self.name} does not have {engine.label} installed. "
                                     "Install it there, on that computer's own Setup page.")
        base = f"/helper/v1/jobs/{job['id']}"
        self.work_root.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="job-", dir=self.work_root))     # named here, never by the Mac
        started = time.monotonic()
        try:
            self.call("POST", f"{base}/progress", {"step": 0, "total": 0})     # "I have started"
            inputs: dict[str, Path] = {}
            for slot in engine.inputs:
                claim = job["inputs"][slot.name]
                _, data = self.call("GET", f"{base}/in/{slot.name}", limit=claim["size"])
                if len(data) != claim["size"] or not helper_auth.same(hashlib.sha256(data).hexdigest(), claim["sha256"]):
                    return self._refuse(job, "a file from the Mac did not arrive whole")
                inputs[slot.name] = folder / f"in-{slot.name}"
                inputs[slot.name].write_bytes(data)
            self.say(f"Working for {self.studio}: {engine.label}")
            run = runner.start(job["options"], inputs, folder).start()
            try:
                with self.awake(self.family):
                    heard = self.clock()
                    while run.alive():
                        try:
                            self.call("POST", f"{base}/progress", {"step": run.step, "total": run.total})
                            heard = self.clock()
                        except (Untrusted, OSError):
                            # A dropped call or an answer that fails its check must not end a job
                            # (anyone on the Wi-Fi could send one). Only real silence does.
                            if self.clock() - heard >= GIVE_UP_SECONDS:
                                raise
                        run.wait(self.beat)
            except BaseException:
                # Cancelled or lost (Stop), the Mac restarted, three minutes of silence, or this
                # window was closed with Ctrl+C: whichever it was, the engine must not run on.
                run.stop()
                run.wait(30)
                raise
            if run.error is not None:
                self.say(f"It failed: {run.error}")
                self.call("POST", f"{base}/done", {"ok": False, "error": run.error})
                return "failed"
            sent = {}
            for slot in engine.results:
                try:
                    data = run.results[slot.name].read_bytes()
                except (KeyError, OSError):
                    return self._refuse(job, f"the engine left no {slot.name}")
                if len(data) > slot.max_bytes:
                    return self._refuse(job, f"the {slot.name} came out larger than {slot.max_bytes} bytes")
                self.call("POST", f"{base}/out/{slot.name}", data)
                sent[slot.name] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            seconds = round(time.monotonic() - started, 1)
            self.call("POST", f"{base}/done", {"ok": True, "results": sent, "seconds": seconds})
            self.say(f"Done in {seconds} s.")
            return "done"
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def forever(self) -> None:
        self.say(f"Helping {self.address}. Can do: {self.can_do()}. Ctrl+C stops.")
        wait = 2.0
        while True:
            try:
                self.once()
                wait = 2.0
                continue
            except Untrusted as exc:
                self.session = None
                self.say(f"Not believed, so ignored: {exc}")
            except (OSError, ValueError) as exc:
                self.session = None
                self.say(f"Can't reach the Mac at {self.address} ({exc}). Trying again.")
            except Exception as exc:    # a fault of ours must not end the helper: say it, and carry on
                self.session = None
                self.say(f"Something went wrong here ({type(exc).__name__}: {exc}). Trying again.")
            self.sleep(wait)
            wait = min(wait * 2, 30.0)


# --------------------------------------------------------------------------- kept on this computer
def save_state(address: str, key: str, name: str, path: Path = STATE_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)     # owner-only: the key is in here
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"address": address, "key": key, "name": name}, handle)


def load_state(path: Path = STATE_FILE) -> dict[str, str] | None:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        return {"address": check_address(saved["address"]), "key": helper_auth.clean_key(saved["key"]),
                "name": helper_engines.plain_name(saved.get("name"), "helper")}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def pair(*, ask: Callable[[str], str] = input, ask_hidden: Callable[[str], str] = getpass.getpass,
         say: Callable[[str], None] = print, path: Path = STATE_FILE, make=Worker) -> int:
    say("On the Mac: Setup & Status, Helper machine, switch on Listen for helpers, then Add a helper.")
    try:
        address = check_address(ask("Address shown on the Mac (like http://192.168.1.20:8778): "))
        key = helper_auth.clean_key(ask_hidden("One-time key (it stays hidden as you type): "))
    except ValueError as exc:
        say(str(exc))
        return 2
    name = helper_engines.plain_name(ask(f"A name for this computer [{socket.gethostname()}]: ") or socket.gethostname())
    worker = make(address, key, name=name, say=say)
    try:
        worker.hello(pair=True)
    except Untrusted as exc:
        say(f"Not paired: {exc}" if "paired" in str(exc) or "clocks" in str(exc) else
            "Not paired: the Mac did not accept that key. Check the address and the key, "
            "and that Listen for helpers is on.")
        return 1
    except OSError as exc:
        say(f"Not paired: nothing answered at {address} ({exc}). Is Listen for helpers on, and both on the same Wi-Fi?")
        return 1
    save_state(address, key, name, path)
    say(f"Paired with {worker.studio}. Start helping with: lab helper")
    return 0


def main(argv: list[str] | None = None, *, path: Path = STATE_FILE, say: Callable[[str], None] = print,
         make=Worker) -> int:
    parser = argparse.ArgumentParser(prog="lab helper", description="Do jobs for a studio on the same Wi-Fi.")
    parser.add_argument("action", nargs="?", default="run", choices=["run", "pair", "status", "address", "forget"])
    parser.add_argument("value", nargs="?", help="for `address`: the Mac's new address")
    args = parser.parse_args(argv)
    if args.action == "pair":
        return pair(say=say, path=path, make=make)
    if args.action == "forget":
        path.unlink(missing_ok=True)
        say("Forgotten here. On the Mac, press Forget this helper too.")
        return 0
    state = load_state(path)
    if state is None:
        say("This computer is not paired yet. Run: lab helper pair")
        return 1
    if args.action == "address":
        try:
            save_state(check_address(args.value or ""), state["key"], state["name"], path)
        except ValueError as exc:
            say(str(exc))
            return 2
        say("Saved. Start helping with: lab helper")
        return 0
    # nothing a job runs may fetch a model: Hugging Face's libraries read this and stay offline
    os.environ["HF_HUB_OFFLINE"] = "1"
    # this computer's own list of what it will run, if it wants fewer than everything installed
    only = {name.strip() for name in os.environ.get(ALLOW_ENV, "").split(",") if name.strip()} or None
    worker = make(state["address"], state["key"], name=state["name"], say=say, allowed=only)
    if args.action == "status":
        say(f"{state['name']} helps the studio at {state['address']}. Installed here: {worker.can_do()}.")
        return 0
    try:
        worker.forever()
    except KeyboardInterrupt:
        say("Stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
