"""The helper machine's signing (image_to_3dlab/helper_auth.py): a wrong key, a changed body,
a copy sent again, an old message and a request passed off as an answer are all refused."""

from __future__ import annotations

import hashlib
import hmac

import pytest

from image_to_3dlab import helper_auth as auth

KEY = "0123456789ABCDEFGHJKMNPQRS"
OTHER = "ZZZZZZZZZZZZZZZZZZZZZZZZZZ"
NOW = 1_800_000_000.0
PATH = "/helper/v1/poll"
BODY = b'{"engines":["flux"]}'


def keys(helper: str) -> str | None:
    return KEY if helper == auth.helper_id(KEY) else None


def signed(key: str = KEY, *, session: str = "a" * 32, counter: int = 1, method: str = "POST",
           path: str = PATH, body: bytes = BODY, now: float = NOW, nonce: str | None = None) -> dict[str, str]:
    return auth.sign_request(key, session=session, counter=counter, method=method, path=path,
                             body=body, now=now, nonce=nonce)


def read(headers, method: str = "POST", path: str = PATH, now: float = NOW) -> auth.Signed:
    return auth.read_request(headers, method, path, key_for=keys, now=now)


# --------------------------------------------------------------------------- the key
def test_a_key_is_26_characters_and_never_the_same_twice():
    a, b = auth.new_key(), auth.new_key()
    assert a != b and len(a) == auth.KEY_LENGTH == 26
    assert set(a + b) <= set(auth.KEY_ALPHABET) and len(auth.KEY_ALPHABET) == 32      # 130 bits


def test_a_key_typed_with_dashes_spaces_or_lookalikes_is_read_as_shown():
    shown = auth.show_key(KEY)
    assert shown == "01234-56789-ABCDE-FGHJK-MNPQRS"
    assert auth.clean_key(shown) == KEY
    assert auth.clean_key(" o1234 56789 abcde fghjk mnpqrs ") == KEY        # o for 0, lower case
    assert auth.clean_key("0I234-56789-ABCDE-FGHJK-MNPQRS") == KEY          # I for 1
    for bad in ("", "short", KEY + "0", KEY[:-1] + "!", KEY[:-1] + "U"):
        with pytest.raises(ValueError, match="26 letters and digits"):
            auth.clean_key(bad)


def test_the_helper_id_does_not_give_the_key_away():
    ident = auth.helper_id(KEY)
    assert len(ident) == 16 and ident != auth.helper_id(OTHER)
    assert KEY not in ident and KEY.lower() not in ident
    assert ident == hmac.new(KEY.encode(), b"AFH1 helper id", hashlib.sha256).hexdigest()[:16]


# --------------------------------------------------------------------------- what is signed
def test_the_signed_text_is_the_documented_lines_in_order():
    sha = auth.body_hash(BODY)
    assert auth.request_text(helper="h" * 16, session="s" * 32, counter=7, nonce="n" * 32, when=99,
                             method="POST", path=PATH, body_sha=sha) == (
        f"AFH1\nrequest\n{'h' * 16}\n{'s' * 32}\n7\n{'n' * 32}\n99\nPOST\n{PATH}\n{sha}").encode()
    assert auth.answer_text(helper="h" * 16, session="s" * 32, counter=7, nonce="n" * 32, when=99,
                            status=200, body_sha=sha) == (
        f"AFH1\nanswer\n{'h' * 16}\n{'s' * 32}\n7\n{'n' * 32}\n99\n200\n{sha}").encode()


def test_the_code_is_plain_hmac_sha256_from_the_standard_library():
    assert auth.sign(KEY, b"text") == hmac.new(KEY.encode(), b"text", hashlib.sha256).hexdigest()


def test_a_good_request_is_read():
    got = read(signed())
    assert got.helper == auth.helper_id(KEY) and got.counter == 1 and got.session == "a" * 32
    assert got.body_sha == auth.body_hash(BODY)
    auth.check_body(got.body_sha, BODY)


def test_the_key_itself_never_travels():
    headers = signed()
    sent = " ".join([*headers, *headers.values()])
    assert KEY not in sent and KEY.lower() not in sent.lower()
    assert set(headers) == {auth.H_HELPER, auth.H_SESSION, auth.H_COUNTER, auth.H_NONCE, auth.H_TIME,
                            auth.H_BODY, auth.H_SIGNATURE}


def test_the_wrong_key_is_refused():
    headers = signed(OTHER)
    with pytest.raises(auth.Refused, match="wrong signature"):
        read(headers)                                   # a helper nobody added
    headers[auth.H_HELPER] = auth.helper_id(KEY)        # ...claiming to be the real one
    with pytest.raises(auth.Refused, match="wrong signature") as refusal:
        read(headers)
    assert refusal.value.counts is True


def test_an_altered_body_is_refused():
    got = read(signed())
    with pytest.raises(auth.Refused, match="changed"):
        auth.check_body(got.body_sha, BODY + b" ")
    swapped = {**signed(), auth.H_BODY: auth.body_hash(b"another body")}
    with pytest.raises(auth.Refused, match="wrong signature"):
        read(swapped)                                   # the hash is signed too


@pytest.mark.parametrize("header, value", [
    (auth.H_COUNTER, "2"), (auth.H_SESSION, "b" * 32), (auth.H_NONCE, "c" * 32), (auth.H_TIME, str(int(NOW) + 1)),
])
def test_every_signed_field_is_covered(header, value):
    with pytest.raises(auth.Refused, match="wrong signature"):
        read({**signed(), header: value})


def test_another_route_or_method_is_refused():
    headers = signed()
    with pytest.raises(auth.Refused, match="wrong signature"):
        read(headers, path="/helper/v1/hello")
    with pytest.raises(auth.Refused, match="wrong signature"):
        read(headers, method="GET")
    for path in ("/api/catalog", "/helper/v1/../../.env", "/helper/v1/poll?x=1", "/helper/v1/a\nb", "/helper/v1/"):
        with pytest.raises(auth.Refused, match="not a helper route"):
            read(signed(path=path), path=path)


def test_a_stale_time_stamp_is_refused_both_ways():
    headers = signed()
    read(headers, now=NOW + 120)
    for drift in (121, -121, 86_400):
        with pytest.raises(auth.Refused, match="stale") as refusal:
            read(headers, now=NOW + drift)
        assert refusal.value.signed.helper == auth.helper_id(KEY)   # the key was right: the reason can be signed
    with pytest.raises(auth.Refused, match="wrong signature") as refusal:
        read(signed(OTHER), now=NOW + 500)
    assert refusal.value.signed is None                 # a stranger learns nothing, late or not


def test_garbled_headers_are_refused_without_a_crash():
    good = signed()
    for name in good:
        for bad in ("", "x", "1" * 400, "0x10", "\n"):
            with pytest.raises(auth.Refused):
                read({**good, name: bad})
        with pytest.raises(auth.Refused):
            read({k: v for k, v in good.items() if k != name})


def test_codes_are_compared_in_constant_time(monkeypatch):
    calls = []
    real = hmac.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(auth.hmac, "compare_digest", spy)
    read(signed())
    assert len(calls) == 1
    with pytest.raises(auth.Refused):
        read(signed(OTHER))                             # an unknown helper is compared too, not skipped
    assert len(calls) == 2
    auth.check_body(auth.body_hash(BODY), BODY)
    answer = auth.sign_answer(KEY, read(signed()), 200, b"{}", now=NOW)
    auth.check_answer(KEY, session="a" * 32, counter=1, nonce=read(signed(nonce="d" * 32)).nonce, status=200,
                      headers=auth.sign_answer(KEY, read(signed(nonce="d" * 32)), 200, b"{}", now=NOW),
                      body=b"{}", now=NOW)
    assert answer and len(calls) >= 6


# --------------------------------------------------------------------------- answers
def answered(status: int = 200, body: bytes = b'{"job":null}', nonce: str = "e" * 32):
    request = read(signed(nonce=nonce))
    return request, auth.sign_answer(KEY, request, status, body, now=NOW)


def check(headers, *, body: bytes = b'{"job":null}', status: int = 200, nonce: str = "e" * 32,
          counter: int = 1, key: str = KEY, now: float = NOW) -> None:
    auth.check_answer(key, session="a" * 32, counter=counter, nonce=nonce, status=status,
                      headers=headers, body=body, now=now)


def test_a_good_answer_passes_and_a_fake_mac_does_not():
    _, headers = answered()
    check(headers)
    with pytest.raises(auth.Refused, match="wrong signature"):
        check(headers, key=OTHER)                       # a Mac without the key
    with pytest.raises(auth.Refused, match="wrong signature"):
        check(headers, body=b'{"job":{"engine":"flux"}}')
    with pytest.raises(auth.Refused, match="wrong signature"):
        check(headers, status=409)
    with pytest.raises(auth.Refused, match="not a signed answer"):
        check({})


def test_an_answer_kept_from_an_earlier_request_is_refused():
    _, old = answered(nonce="e" * 32)
    with pytest.raises(auth.Refused, match="wrong signature"):
        check(old, nonce="f" * 32)                      # the same counter, a new nonce
    with pytest.raises(auth.Refused, match="wrong signature"):
        check(old, counter=2)
    with pytest.raises(auth.Refused, match="stale"):
        check(old, now=NOW + 121)


def test_a_request_played_back_as_an_answer_is_refused():
    """Swapped direction: what the helper sent cannot be handed back to it as the Mac's word."""
    sent = signed(nonce="e" * 32, body=b'{"job":null}')
    echoed = {auth.H_TIME: sent[auth.H_TIME], auth.H_BODY: sent[auth.H_BODY], auth.H_SIGNATURE: sent[auth.H_SIGNATURE]}
    with pytest.raises(auth.Refused, match="wrong signature"):
        check(echoed)
    # and the other way: an answer's code does not sign a request
    _, answer = answered()
    forged = {**signed(nonce="e" * 32), auth.H_SIGNATURE: answer[auth.H_SIGNATURE]}
    with pytest.raises(auth.Refused, match="wrong signature"):
        read(forged)


# --------------------------------------------------------------------------- no second use
def hello(nonce: str = "1" * 32, now: float = NOW) -> auth.Signed:
    return read(signed(session=auth.NO_SESSION, counter=0, path="/helper/v1/hello", nonce=nonce, now=now),
                path="/helper/v1/hello", now=now)


def opened(sessions: auth.Sessions, nonce: str = "1" * 32, now: float = NOW) -> str:
    request = hello(nonce, now)
    sessions.hello(request, now)
    return sessions.open(request.helper)


def test_a_replayed_counter_is_refused():
    sessions = auth.Sessions()
    session = opened(sessions)
    first = read(signed(session=session, counter=1))
    sessions.use(first)
    with pytest.raises(auth.Refused, match="used before") as refusal:
        sessions.use(first)                             # the same request again
    assert refusal.value.counts is True and refusal.value.signed is None
    sessions.use(read(signed(session=session, counter=5)))
    with pytest.raises(auth.Refused, match="used before"):
        sessions.use(read(signed(session=session, counter=4)))      # an older one, held back and sent late


def test_a_replayed_hello_is_refused_and_does_not_end_the_live_session():
    sessions = auth.Sessions()
    session = opened(sessions)
    with pytest.raises(auth.Refused, match="used before"):
        sessions.hello(hello(), NOW + 5)
    sessions.use(read(signed(session=session, counter=1)))          # still the live one


def test_a_request_for_a_session_that_is_gone_asks_for_a_new_hello():
    sessions = auth.Sessions()
    old = opened(sessions, "1" * 32)
    new = opened(sessions, "2" * 32)
    assert old != new and len(new) == 32
    with pytest.raises(auth.Refused, match="no such session") as refusal:
        sessions.use(read(signed(session=old, counter=1)))
    assert refusal.value.counts is False                # a restart, not an attack
    assert refusal.value.signed.counter == 1            # the code was right: it gets a signed "say hello again"
    fresh = auth.Sessions()                             # the Mac restarted: nothing is known
    with pytest.raises(auth.Refused, match="no such session"):
        fresh.use(read(signed(session=new, counter=9)))


def test_hello_cannot_name_a_session_or_a_counter():
    sessions = auth.Sessions()
    with pytest.raises(auth.Refused, match="opens a session"):
        sessions.hello(read(signed(counter=0, path="/helper/v1/hello"), path="/helper/v1/hello"), NOW)
    with pytest.raises(auth.Refused, match="opens a session"):
        sessions.hello(read(signed(session=auth.NO_SESSION, counter=3, path="/helper/v1/hello"),
                            path="/helper/v1/hello"), NOW)


def test_old_hellos_are_forgotten_once_their_time_has_passed():
    sessions = auth.Sessions()
    sessions.hello(hello("1" * 32), NOW)
    sessions.hello(hello("2" * 32, now=NOW + 300), NOW + 300)
    assert list(sessions._hellos) == [(auth.helper_id(KEY), "2" * 32)]


# --------------------------------------------------------------------------- lockout
def test_ten_bad_tries_in_a_row_lock_an_address_out_for_a_while():
    clock = [NOW]
    lock = auth.Lockout(limit=10, seconds=300, now=lambda: clock[0])
    for _ in range(9):
        lock.bad("192.168.1.50")
    assert not lock.blocked("192.168.1.50")
    lock.bad("192.168.1.50")
    assert lock.blocked("192.168.1.50") and not lock.blocked("192.168.1.51")
    clock[0] += 299
    assert lock.blocked("192.168.1.50")
    clock[0] += 2
    assert not lock.blocked("192.168.1.50")


def test_a_good_request_clears_the_count():
    lock = auth.Lockout(limit=3, now=lambda: NOW)
    lock.bad("a")
    lock.bad("a")
    lock.good("a")
    lock.bad("a")
    lock.bad("a")
    assert not lock.blocked("a")


# --------------------------------------------------------------------------- many callers at once
class Watched:
    """Stands in for a lock and notes each time it is taken."""

    def __init__(self):
        self.taken = 0

    def __enter__(self):
        self.taken += 1

    def __exit__(self, *exc):
        return False


def test_checking_and_remembering_a_request_happen_under_one_lock():
    """The door answers each call on its own thread. Without the lock, a copy racing the real
    request could pass the "seen before?" check before either had been noted."""
    sessions = auth.Sessions()
    session = opened(sessions)
    sessions._lock = watched = Watched()
    sessions.use(read(signed(session=session, counter=1)))
    assert watched.taken == 1
    with pytest.raises(auth.Refused):
        sessions.use(read(signed(session=session, counter=1)))
    sessions.hello(hello("9" * 32), NOW)
    sessions.open(auth.helper_id(KEY))
    sessions.close(auth.helper_id(KEY))
    assert watched.taken == 5


def test_the_lockout_counts_under_a_lock_too():
    lock = auth.Lockout(limit=2, now=lambda: NOW)
    lock._lock = watched = Watched()
    lock.bad("a")
    lock.good("a")
    assert lock.blocked("a") is False and watched.taken == 3
