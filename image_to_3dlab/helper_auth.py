"""Signing for the helper machine: who is talking, and that nothing was changed on the way.

A helper is a second computer on the same Wi-Fi (docs/helper.md). It and the Mac share one
pairing key, typed once by hand and never sent. Every request the helper makes and every
answer the Mac gives carries a code made from that key and the message (HMAC-SHA256, from
Python's standard library). A wrong key, an altered body, a copy sent again, an old message
or a request passed off as an answer all fail the check.

This signs, it does not hide: on plain Wi-Fi the prompts and pictures can still be read by
others on the network. Hiding them is a later step (docs/helper.md).

Pure functions and two small in-memory tables, so the tests import them. Nothing here opens
a socket or touches a file.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import NamedTuple

VERSION = "AFH1"

# The pairing key: 26 characters, 5 bits each (130 bits). Crockford's alphabet has no I, L,
# O or U, so a key read off a screen cannot be mistyped into another valid one that way.
KEY_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
KEY_LENGTH = 26
_TYPED_AS = str.maketrans({"O": "0", "I": "1", "L": "1"})

# A message older or newer than this, by the receiver's clock, is refused.
WINDOW_SECONDS = 120

H_HELPER = "X-Helper-Id"
H_SESSION = "X-Helper-Session"
H_COUNTER = "X-Helper-Counter"
H_NONCE = "X-Helper-Nonce"
H_TIME = "X-Helper-Time"
H_BODY = "X-Helper-Body"
H_SIGNATURE = "X-Helper-Signature"

NO_SESSION = "-"            # what `hello` sends: it is the call that opens a session
PATH = re.compile(r"/helper/v1/[a-z0-9/_-]{1,160}")
_HEX16 = re.compile(r"[0-9a-f]{16}")
_HEX32 = re.compile(r"[0-9a-f]{32}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_NUMBER = re.compile(r"[0-9]{1,16}")


class Refused(Exception):
    """A message that failed a check. `why` is for our own log and tests, never for a stranger.
    `counts` says whether it goes toward locking the sender out (a wrong code does; an old
    session after a restart does not). `signed` is set when the code itself was right, so
    the refusal can be answered with a signed reason (a wrong clock, a session that is gone)."""

    def __init__(self, why: str, *, counts: bool = True, signed: Signed | None = None):
        super().__init__(why)
        self.why = why
        self.counts = counts
        self.signed = signed


# --------------------------------------------------------------------------- the key
def new_key() -> str:
    return "".join(secrets.choice(KEY_ALPHABET) for _ in range(KEY_LENGTH))


def clean_key(typed: str) -> str:
    """The key as typed (any case, spaces and dashes allowed, O for 0 and I or L for 1)."""
    key = re.sub(r"[\s-]", "", str(typed or "")).upper().translate(_TYPED_AS)
    if len(key) != KEY_LENGTH or any(c not in KEY_ALPHABET for c in key):
        raise ValueError(f"The key is {KEY_LENGTH} letters and digits. Check it and type it again.")
    return key


def show_key(key: str) -> str:
    """Grouped for reading aloud or copying by hand: five groups, the last one a character longer."""
    groups = [key[i:i + 5] for i in range(0, 20, 5)] + [key[20:]]
    return "-".join(groups)


def helper_id(key: str) -> str:
    """The public name of a key: which helper is calling. Made from the key one way (HMAC),
    so knowing it does not help anyone guess the key."""
    return hmac.new(key.encode(), f"{VERSION} helper id".encode(), hashlib.sha256).hexdigest()[:16]


# --------------------------------------------------------------------------- what is signed
def body_hash(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def request_text(*, helper: str, session: str, counter: int, nonce: str, when: int,
                 method: str, path: str, body_sha: str) -> bytes:
    """Exactly what a request's code is made from, one field per line, in this order."""
    return "\n".join([VERSION, "request", helper, session, str(counter), nonce, str(when),
                      method, path, body_sha]).encode()


def answer_text(*, helper: str, session: str, counter: int, nonce: str, when: int,
                status: int, body_sha: str) -> bytes:
    """Exactly what an answer's code is made from. It names the request it answers (session,
    counter, nonce), so an answer cannot be kept and played back to a later request, and the
    word "answer" on line two means a request can never pass for one."""
    return "\n".join([VERSION, "answer", helper, session, str(counter), nonce, str(when),
                      str(status), body_sha]).encode()


def sign(key: str, text: bytes) -> str:
    return hmac.new(key.encode(), text, hashlib.sha256).hexdigest()


def same(a: str, b: str) -> bool:
    """Compared in constant time, so the time a refusal takes says nothing about the code."""
    return hmac.compare_digest(a.encode(), b.encode())


class Signed(NamedTuple):
    """A request whose code checked out."""

    helper: str
    session: str
    counter: int
    nonce: str
    when: int
    body_sha: str


def sign_request(key: str, *, session: str, counter: int, method: str, path: str, body: bytes,
                 now: float | None = None, nonce: str | None = None) -> dict[str, str]:
    """The headers a helper adds to one request."""
    helper = helper_id(key)
    nonce = nonce or secrets.token_hex(16)
    when = int(time.time() if now is None else now)
    body_sha = body_hash(body)
    code = sign(key, request_text(helper=helper, session=session, counter=counter, nonce=nonce,
                                  when=when, method=method, path=path, body_sha=body_sha))
    return {H_HELPER: helper, H_SESSION: session, H_COUNTER: str(counter), H_NONCE: nonce,
            H_TIME: str(when), H_BODY: body_sha, H_SIGNATURE: code}


def read_request(headers: Mapping[str, str], method: str, path: str, *,
                 key_for: Callable[[str], str | None], now: float,
                 window: int = WINDOW_SECONDS) -> Signed:
    """Check a request's headers and code. The body is not read here: its hash is one of the
    signed fields, so the caller knows who is asking before it reads a byte of body, and then
    checks what it read against `Signed.body_sha` (`check_body`)."""
    def get(name: str) -> str:
        return str(headers.get(name) or "")

    helper, session, nonce = get(H_HELPER), get(H_SESSION), get(H_NONCE)
    counter, when, body_sha, code = get(H_COUNTER), get(H_TIME), get(H_BODY), get(H_SIGNATURE)
    if not (_HEX16.fullmatch(helper) and _HEX32.fullmatch(nonce) and _HEX64.fullmatch(body_sha)
            and _HEX64.fullmatch(code) and _NUMBER.fullmatch(counter) and _NUMBER.fullmatch(when)
            and (session == NO_SESSION or _HEX32.fullmatch(session))):
        raise Refused("not a signed request")
    if method not in ("GET", "POST") or not PATH.fullmatch(path):
        raise Refused("not a helper route")
    key = key_for(helper)
    # an unknown helper is checked against a throwaway key, so it takes as long as a known one
    expected = sign(key or secrets.token_hex(16), request_text(
        helper=helper, session=session, counter=int(counter), nonce=nonce, when=int(when),
        method=method, path=path, body_sha=body_sha))
    if not same(code, expected) or key is None:
        raise Refused("wrong signature")
    request = Signed(helper, session, int(counter), nonce, int(when), body_sha)
    if abs(now - int(when)) > window:
        raise Refused("stale", counts=False, signed=request)
    return request


def check_body(signed_sha: str, body: bytes) -> None:
    if not same(signed_sha, body_hash(body)):
        raise Refused("the body was changed")


def sign_answer(key: str, request: Signed, status: int, body: bytes,
                now: float | None = None) -> dict[str, str]:
    """The headers the Mac adds to its answer to `request`."""
    when = int(time.time() if now is None else now)
    body_sha = body_hash(body)
    code = sign(key, answer_text(helper=request.helper, session=request.session,
                                 counter=request.counter, nonce=request.nonce, when=when,
                                 status=status, body_sha=body_sha))
    return {H_TIME: str(when), H_BODY: body_sha, H_SIGNATURE: code}


def check_answer(key: str, *, session: str, counter: int, nonce: str, status: int,
                 headers: Mapping[str, str], body: bytes, now: float,
                 window: int = WINDOW_SECONDS) -> None:
    """The helper's check of an answer to the request it just made. The session, counter and
    nonce are its own, not read from the answer, so only an answer to this very request passes."""
    when, code = str(headers.get(H_TIME) or ""), str(headers.get(H_SIGNATURE) or "")
    if not (_NUMBER.fullmatch(when) and _HEX64.fullmatch(code)):
        raise Refused("not a signed answer")
    expected = sign(key, answer_text(helper=helper_id(key), session=session, counter=counter,
                                     nonce=nonce, when=int(when), status=status,
                                     body_sha=body_hash(body)))
    if not same(code, expected):
        raise Refused("wrong signature")
    if abs(now - int(when)) > window:
        raise Refused("stale", counts=False)


# --------------------------------------------------------------------------- no second use
class Sessions:
    """Which requests have been seen, so a copy sent again is refused.

    `hello` opens a session: the Mac answers with a random session name, and every later
    request names it and a counter that only goes up. A copied request has a counter already
    used. A copied `hello` is caught by its nonce, remembered for as long as its time stamp
    would still pass. Kept in memory: after a restart there is no session, so an old request
    fits nowhere and the helper is told to say hello again.

    Every check-then-remember here is under one lock: the door answers each call on its own
    thread, and a copy racing the real request must not slip between the check and the note."""

    def __init__(self, window: int = WINDOW_SECONDS):
        self.window = window
        self._lock = threading.Lock()
        self._session: dict[str, tuple[str, int]] = {}       # helper -> (session, last counter)
        self._hellos: OrderedDict[tuple[str, str], int] = OrderedDict()

    def hello(self, request: Signed, now: float) -> None:
        """Take a hello once. It names no session and no counter, so its nonce is what marks it."""
        with self._lock:
            for seen in [k for k, when in self._hellos.items() if now - when > 2 * self.window]:
                del self._hellos[seen]
            if request.session != NO_SESSION or request.counter != 0:
                raise Refused("hello opens a session; it cannot name one")
            if (request.helper, request.nonce) in self._hellos:
                raise Refused("this hello was used before")
            self._hellos[(request.helper, request.nonce)] = request.when

    def open(self, helper: str) -> str:
        """A new session for `helper`; the one it had, if any, is over."""
        session = secrets.token_hex(16)
        with self._lock:
            self._session[helper] = (session, 0)
        return session

    def use(self, request: Signed) -> None:
        with self._lock:
            session, last = self._session.get(request.helper, ("", 0))
            if not session or not same(session, request.session):
                raise Refused("no such session", counts=False, signed=request)
            if request.counter <= last:
                raise Refused("this request was used before")
            self._session[request.helper] = (session, request.counter)

    def close(self, helper: str) -> None:
        with self._lock:
            self._session.pop(helper, None)


class Lockout:
    """After `limit` refused requests in a row from one address, that address is not listened
    to for `seconds`. By address, not by helper: a helper's id travels in the open, and anyone
    could otherwise lock the real helper out by using it."""

    def __init__(self, limit: int = 10, seconds: int = 300, now: Callable[[], float] = time.time):
        self.limit, self.seconds, self.now = limit, seconds, now
        self._lock = threading.Lock()
        self._bad: dict[str, int] = {}
        self._until: dict[str, float] = {}

    def blocked(self, who: str) -> bool:
        with self._lock:
            until = self._until.get(who)
            if until is None:
                return False
            if self.now() >= until:
                del self._until[who]
                return False
            return True

    def bad(self, who: str) -> None:
        with self._lock:
            self._bad[who] = self._bad.get(who, 0) + 1
            if self._bad[who] >= self.limit:
                self._until[who] = self.now() + self.seconds
                del self._bad[who]

    def good(self, who: str) -> None:
        with self._lock:
            self._bad.pop(who, None)
