"""The helper machine's door on the Mac, and what the studio does with a helper.

A second computer on the same Wi-Fi asks this Mac for work (docs/helper.md). It gets its own
listener, started only when "Listen for helpers" is on:

- its own port (8778), bound to this Mac's home-network address. Never every interface,
  never a public address.
- its own handler, `HelperHandler`. It is not the studio's handler and shares no code with
  the file server: there is nothing here that can read a file from disk and send it. The
  studio stays on 127.0.0.1:8777 with its own guard, and never faces the Wi-Fi.
- six routes under /helper/v1/, every one signed with the helper's pairing key
  (image_to_3dlab/helper_auth.py). The studio's key opens nothing here, and a helper's key
  opens nothing in the studio.

Anything else answers 404, before any key is looked at.

The second half is the studio's side: sending a picture job to a helper and saving what
comes back (`start_picture`), and the Setup page's Test (`test_helper`).
"""

from __future__ import annotations

import contextlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from image_to_3dlab import helper_auth, helper_engines, helper_jobs
from image_to_3dlab.helper_jobs import ACTIVE, Board, Busy, Gone

PORT = 8778
HOST_ENV = "I3D_HELPER_HOST"        # name the address yourself; 127.0.0.1 to try it on one machine
POLL_SECONDS = 25                   # how long "any work?" is held before answering "none"
SMALL_BODY = 64 * 1024              # every body that is not a result file
BOARD_FILE = REPO / "output" / ".helpers.json"

# The addresses a home router hands out. A helper door opens on one of these or not at all.
HOME_NETWORKS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

ROUTE = re.compile(
    r"/helper/v1/(?:(?P<plain>hello|work)"
    r"|jobs/(?P<job>[0-9a-f]{32})/(?P<step>progress|done)"
    r"|jobs/(?P<filejob>[0-9a-f]{32})/(?P<way>in|out)/(?P<slot>[a-z]{1,16}))")


def home_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.version == 4 and any(ip in network for network in HOME_NETWORKS)


def loopback(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def check_bind(address: str, *, loopback_ok: bool = False) -> str:
    """The address the helper door may open on, or ValueError with words for the person.

    Only this Mac's own home-network address. Not 0.0.0.0 (that is every network the Mac is
    on, a hotel's or a phone hotspot's included), not a public address, not a name."""
    if home_address(address) or (loopback_ok and loopback(address)):
        return address
    raise ValueError(f"Helpers are only listened for on this Mac's home Wi-Fi address (like 192.168.1.20), "
                     f"not on {address or 'nothing'}.")


def wifi_address() -> str | None:
    """This Mac's address on the network it reaches the world through. Nothing is sent: a
    UDP socket is only pointed at an address, and asked which of ours it would leave from."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))         # TEST-NET-1: reserved, never a real machine
        return probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()


def studio_name() -> str:
    # "Mac.attlocal.net" or "Studio.local": the first part is the name a person knows it by
    return helper_engines.plain_name(socket.gethostname().split(".")[0], "the studio")


class HelperHandler(BaseHTTPRequestHandler):
    """The only thing that answers on the helper port. No file is ever read from disk here."""

    server_version = "AssetFurnaceHelper"
    sys_version = ""
    timeout = 30                    # a connection that sends nothing is dropped

    def log_message(self, fmt, *args) -> None:
        pass                        # refusals are noted by `_refuse`; nothing else is worth a line

    # every method lands in the same place, so nothing falls through to a default
    def do_GET(self) -> None:
        self._serve("GET")

    def do_POST(self) -> None:
        self._serve("POST")

    def _not_found(self) -> None:
        self._plain(404)

    do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _not_found

    def _plain(self, status: int) -> None:
        """An unsigned refusal: a status and nothing a stranger could learn from."""
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _refuse(self, status: int, why: str) -> None:
        self.server.note(f"helper door: refused {self.client_address[0]} ({why})")
        self._plain(status)

    def _answer(self, key: str, request: helper_auth.Signed, status: int, value: Any) -> None:
        body = value if isinstance(value, bytes) else json.dumps(value, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/octet-stream" if isinstance(value, bytes) else "application/json")
        self.send_header("Content-Length", str(len(body)))
        for name, text in helper_auth.sign_answer(key, request, status, body, now=self.server.now()).items():
            self.send_header(name, text)
        self.end_headers()
        self.wfile.write(body)

    def _serve(self, method: str) -> None:
        server = self.server
        route = ROUTE.fullmatch(self.path)
        if route is None or (method == "GET") != (route["way"] == "in"):
            self._plain(404)                    # a repo file, a studio route, anything: not here
            return
        peer = self.client_address[0]
        if not (home_address(peer) or (loopback(peer) and loopback(server.server_address[0]))):
            self._plain(403)                    # not from the home network
            return
        if any(self.headers.get(name) for name in ("Origin", "Cookie", "Sec-Fetch-Site")):
            self._plain(403)                    # a web page in a browser, not a helper
            return
        if server.lockout.blocked(peer):
            self._plain(429)
            return
        hello = route["plain"] == "hello"
        try:
            signed = helper_auth.read_request(self.headers, method, self.path, key_for=server.board.key_for,
                                              now=server.now())
            if hello:
                server.sessions.hello(signed, server.now())
            else:
                server.sessions.use(signed)
        except helper_auth.Refused as refused:
            if refused.signed is not None:
                # the key was right: say why, signed, so the helper can tell a restart of the
                # studio or a wrong clock from a stranger
                key = server.board.key_for(refused.signed.helper)
                if key:
                    self._drain()
                    self._answer(key, refused.signed, 409, {"error": "clock" if refused.why == "stale" else "session"})
                    return
            if refused.counts:
                server.lockout.bad(peer)
            self._refuse(401, refused.why)
            return
        key = server.board.key_for(signed.helper)
        if key is None:
            self._plain(401)
            return
        try:
            body = self._body(signed, route)
        except Gone as gone:
            self._drain()
            self._answer(key, signed, 410, {"gone": str(gone)})
            return
        except ValueError as exc:
            self._drain()
            self._answer(key, signed, 413 if "too large" in str(exc) else 422, {"error": str(exc)})
            return
        except helper_auth.Refused as refused:
            server.lockout.bad(peer)
            self._refuse(401, refused.why)
            return
        server.lockout.good(peer)
        try:
            status, value = self._act(signed, route, body)
        except Gone as gone:
            status, value = 410, {"gone": str(gone)}
        except (ValueError, KeyError) as exc:
            status, value = 422, {"error": str(exc)}
        self._answer(key, signed, status, value)

    def _drain(self) -> None:
        """Read a small unread body so the answer arrives; a large one just closes the line."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if 0 < length <= SMALL_BODY:
            self.rfile.read(length)
        elif length:
            self.close_connection = True

    def _body(self, signed: helper_auth.Signed, route: re.Match) -> bytes:
        """The request's body, read only now that we know who is asking, and only up to the
        limit for this route, said before a byte is read."""
        limit = SMALL_BODY
        if route["way"] == "out":
            limit = self.server.board.result_limit(signed.helper, route["filejob"], route["slot"])
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            raise ValueError("no length")
        if length > limit:
            raise ValueError(f"too large: this takes up to {limit} bytes")
        body = self.rfile.read(length) if length else b""
        if len(body) != length:
            raise helper_auth.Refused("the body was cut short")
        helper_auth.check_body(signed.body_sha, body)
        return body

    def _act(self, signed: helper_auth.Signed, route: re.Match, body: bytes) -> tuple[int, Any]:
        server, board, helper = self.server, self.server.board, signed.helper
        if route["way"] == "out":
            board.heard(helper)
            board.result(helper, route["filejob"], route["slot"], body)
            return 200, {}
        if route["way"] == "in":
            board.heard(helper)
            return 200, board.input(helper, route["filejob"], route["slot"])
        try:
            said = json.loads(body or b"{}")
        except ValueError:
            said = None
        if not isinstance(said, dict):
            raise ValueError("send JSON")
        if route["plain"] == "hello":
            try:
                board.pair(helper, pair=said.get("pair") is True, name=said.get("name"),
                           platform=said.get("platform"), system=said.get("system"), engines=said.get("engines"))
            except ValueError as exc:
                return 409, {"error": str(exc)}
            return 200, {"session": server.sessions.open(helper), "studio": studio_name()}
        if route["plain"] == "work":
            board.heard(helper, said.get("engines"))
            return 200, {"job": board.claim(helper, server.poll_seconds)}
        board.heard(helper)
        if route["step"] == "progress":
            board.progress(helper, route["job"], said.get("step"), said.get("total"))
        else:
            board.finish(helper, route["job"], said)
        return 200, {}


class HelperServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], board: Board, *, poll_seconds: float = POLL_SECONDS,
                 now: Callable[[], float] = time.time, note: Callable[[str], None] | None = None,
                 loopback_ok: bool = False):
        check_bind(address[0], loopback_ok=loopback_ok)     # here too: no caller can skip it
        self.board = board
        self.sessions = helper_auth.Sessions()
        self.lockout = helper_auth.Lockout(now=now)
        self.poll_seconds = poll_seconds
        self.now = now
        self.note = note or (lambda line: print(line, file=sys.stderr, flush=True))
        super().__init__(address, HelperHandler)

    def handle_error(self, request, client_address) -> None:
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return                      # a helper that went away mid-call is normal
        super().handle_error(request, client_address)


class HelperListener:
    """The switch: "Listen for helpers". Off, there is no socket at all."""

    def __init__(self, board: Board, *, port: int = PORT, host: str | None = None,
                 poll_seconds: float = POLL_SECONDS, environ=None):
        self.board, self.port, self.host, self.poll_seconds = board, port, host, poll_seconds
        self.environ = os.environ if environ is None else environ
        self.server: HelperServer | None = None
        self.thread: threading.Thread | None = None
        self.error: str | None = None
        self.lock = threading.Lock()

    def _where(self) -> tuple[str, bool]:
        """(address, whether the person named it). Only a named address may be loopback."""
        named = self.host or (self.environ.get(HOST_ENV) or "").strip()
        return (named, True) if named else (wifi_address() or "", False)

    def start(self) -> dict[str, Any]:
        with self.lock:
            if self.server is not None:
                return self._status()
            address, named = self._where()
            try:
                check_bind(address, loopback_ok=named)
                self.server = HelperServer((address, self.port), self.board, poll_seconds=self.poll_seconds,
                                           loopback_ok=named)
            except ValueError as exc:
                self.error = str(exc)
                raise
            except OSError as exc:
                self.error = (f"Could not listen on {address}:{self.port} ({exc.strerror or exc}). "
                              "Is another studio already listening for helpers?")
                raise ValueError(self.error) from exc
            self.error = None
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            return self._status()

    def stop(self) -> None:
        with self.lock:
            server, self.server = self.server, None
            thread, self.thread = self.thread, None
        if server is None:
            return
        self.board.wake()               # a held "any work?" goes home now, not in 25 seconds
        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join(5)

    def switch(self, on: bool) -> dict[str, Any]:
        """Turn listening on or off, and remember the choice for the next start."""
        if on:
            self.start()
        else:
            self.stop()
        self.board.set_listen(on)
        return self.status()

    def _status(self) -> dict[str, Any]:
        listening = self.server is not None
        address, port = self.server.server_address[:2] if listening else (None, self.port)
        return {"listening": listening, "address": f"http://{address}:{port}" if listening else None,
                "port": port, "error": self.error}

    def status(self) -> dict[str, Any]:
        with self.lock:
            return self._status()


_LISTENER: HelperListener | None = None


def listener() -> HelperListener:
    """The studio's one listener (and its book of helpers), made the first time it is asked for."""
    global _LISTENER
    if _LISTENER is None:
        _LISTENER = HelperListener(Board(BOARD_FILE))
    return _LISTENER


# --------------------------------------------------------------------------- the studio's side
class Unavailable(RuntimeError):
    """Why a job cannot go to a helper, in words for the person."""


THIS_MAC, WHICHEVER = "mac", "any"


def payload(the: HelperListener | None = None) -> dict[str, Any]:
    """What the Setup page and Create are told. Never a key."""
    the = the or listener()
    return {**the.status(), "helpers": the.board.listing(), "switched_on": the.board.listen}


def choose(board: Board, run_on: Any, wanted: list[str]) -> tuple[str, str] | None:
    """Where a picture is drawn: (helper id, engine id), or None for this Mac.

    `wanted` is the picture engines to try, best first (one, when the person picked it).
    "Whichever is free" picks a helper that is connected, idle and has one of them; with
    none, this Mac. A helper asked for by name is used or the reason is said; it never
    quietly falls back to this Mac."""
    if run_on in (None, "", THIS_MAC):
        return None
    listing = board.listing()
    if run_on == WHICHEVER:
        for helper in listing:
            has = [engine for engine in wanted if engine in helper["engines"]]
            if helper["state"] == "connected" and not helper["busy"] and has:
                return helper["id"], has[0]
        return None
    helper = next((h for h in listing if h["id"] == run_on and h["paired"]), None)
    if helper is None:
        raise Unavailable("That helper is not paired with this Mac.")
    known = [engine for engine in wanted if engine in helper_engines.ENGINES]
    if not known:
        raise Unavailable("That picture engine runs on this Mac only for now.")
    has = [engine for engine in known if engine in helper["engines"]]
    return helper["id"], (has or known)[0]     # not installed there: the offer says so, by name


def start_picture(board: Board, helper_id: str, prompt: str, settings: dict[str, Any], engine,
                  pictures, *, manager=None, background: bool = True, tick: float = 1.0):
    """Send one text-to-picture job to a helper. Answers the studio's usual picture job, so
    the run card, the plan runner and agents follow it as they follow one drawn here.
    `pictures` is the picture maker (the image_api module): its job list and its record."""
    manager = manager or pictures.MANAGER
    try:
        away = board.offer(helper_id, engine.id, {"prompt": prompt, **settings})
    except (ValueError, Busy) as exc:
        raise Unavailable(str(exc)) from exc
    job = manager.create(prompt, settings, engine=engine, ran_on=away.helper_name)
    if background:
        threading.Thread(target=follow_picture, args=(job, away, board, pictures), kwargs={"tick": tick},
                         daemon=True).start()
    return job, away


def follow_picture(job, away: helper_jobs.HelperJob, board: Board, pictures, *, tick: float = 1.0) -> None:
    """Carry a helper's job into the studio's picture job: its words as they change, then the
    picture and its record, or why there is none."""
    started = time.monotonic()
    shown = (away.state, board.words(away))
    job.set_status("running", total_steps=job.settings["steps"], message=shown[1], phase="helper")
    while True:
        if job.cancel_requested:
            board.cancel(away.id)
        board.tick()
        state, words = away.state, board.words(away)
        if state not in ACTIVE:
            break
        if (state, words) != shown:
            shown = (state, words)
            event = {"phase": "helper", "message": words, "total_steps": away.total or job.settings["steps"]}
            if state == "running" and away.total:
                event |= {"step": away.step, "percent": round(100.0 * away.step / away.total, 1)}
            job.emit(event)
        board.wait(tick)
    if state != "done":
        with contextlib.suppress(OSError):
            job.directory.rmdir()       # "Nothing was saved": not an empty folder in the Library's place either
    if state == "cancelled" or job.cancel_requested:
        job.set_status("cancelled")
    elif state == "done":
        try:
            save_picture(job, away, board, pictures, time.monotonic() - started)
        except Exception as exc:        # a record that cannot be written must end the job, not hang it
            job.error = f"The picture from {away.helper_name} could not be saved: {exc}"
            job.set_status("error", error=job.error)
    else:
        job.error = away.error or words
        if state == "lost":
            job.lost_helper = away.helper_name      # the studio asks what to do; it never reruns by itself
        job.set_status("error", error=job.error, message=job.error,
                       **({"lost_helper": away.helper_name} if state == "lost" else {}))


def save_picture(job, away: helper_jobs.HelperJob, board: Board, pictures, seconds: float) -> None:
    """Write the picture under this Mac's own name for it, and its record through the usual
    writer: this Mac's licence text, the helper named in `ran_on`."""
    import usage_api

    from image_to_3dlab import provenance

    helper = next((h for h in board.listing() if h["id"] == away.helper), {})
    results = board.collect(away)
    theirs = json.loads(results["record"])
    job.output_path.write_bytes(results["picture"])
    record = pictures.provenance(job.prompt, job.settings, seconds, job.output_path, job.engine,
                                 runtime=pictures.runtime_label(helper.get("platform", "other")))
    provenance.with_helper(record, theirs, helper=away.helper_name, platform=helper.get("platform", "other"),
                           system=helper.get("system", "other"), seconds=away.seconds)
    provenance.write_provenance(job.output_path.with_suffix(".provenance.json"), record)
    job.emit({"phase": "helper", "message": "Bringing the files back", "percent": 100.0})
    job.set_status("done", result_url=f"/api/image/{job.id}/result.png", elapsed_seconds=round(seconds, 1))
    usage_api.count_done("picture")


def test_helper(board: Board, helper_id: str, *, timeout: float = 30.0, size: int = 64 * 1024,
                tick: float = 0.25) -> dict[str, Any]:
    """Setup's Test: a small file there and back, through the same doors a real job uses."""
    data = secrets.token_bytes(size)
    started = time.monotonic()
    try:
        job = board.offer(helper_id, "test", {}, {"file": data})
    except (ValueError, Busy) as exc:
        return {"ok": False, "words": str(exc)}
    while job.state in ACTIVE and time.monotonic() - started < timeout:
        board.tick()
        board.wait(tick)
    name = job.helper_name
    if job.state in ACTIVE:
        board.cancel(job.id)
        return {"ok": False, "words": f"{name} did not answer in time."}
    if job.state != "done":
        return {"ok": False, "words": job.error or board.words(job)}
    if not hmac.compare_digest(board.collect(job).get("file", b""), data):
        return {"ok": False, "words": f"The file came back from {name} changed."}
    seconds = time.monotonic() - started
    took = f"{seconds:.1f} s" if seconds >= 1 else f"{max(1, round(seconds * 1000))} ms"
    return {"ok": True, "words": f"Sent {size // 1024} KB to {name} and back in {took}.", "seconds": round(seconds, 3)}
