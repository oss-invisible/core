"""The client's side of the tracking key: kept, got, renewed, and handed to the engine as a directory only.

The server here is a stand-in on this machine that answers what the contract of the key says (start, finish, renew); the
engine is a spawn that stops the launch and keeps the environment it was given. Keys carry no real signature: the client
does not verify one, the engine does.
"""
from __future__ import annotations

import base64
import errno
import gzip
import hashlib
import json
import os
import pathlib
import re
import socket
import stat
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from invisible_core import __main__ as core_command
from invisible_core import _cached_asset, _trust, environment, launch, tracking
from invisible_core._proxy import ProxyEndpoint
from invisible_core._version import __version__
from invisible_core.juggler import connection
from invisible_core.testing import tracking as lab
from _module_time import own_time
from _udp_gateway import HANG_GUARD

pytestmark = pytest.mark.unit

NOW = 1_800_000_000
DAY = 24 * 3600
#: The `key` command of a client that gives no name: the core's.
CORE_KEY = "python -m invisible_core key"
#: The real one, read before any test: the conftest names a directory of the run for a test that gives none.
DIRECTORY = tracking.directory


def _key(kind: str, expires: int, server: str = "http://127.0.0.1:1", persona: str = "p1",
         issued: int = NOW - DAY) -> tracking.Key:
    payload = json.dumps({"p": persona, "k": kind, "i": issued, "e": expires, "s": server})
    encoded = base64.urlsafe_b64encode(payload.encode("ascii")).decode("ascii").rstrip("=")
    return tracking.parse_key("tk1.%s.signed" % encoded)


class _Server:
    """The key server: each path answers its list of ``(status, body)`` in order, the last one again afterwards. A body
    of bytes goes out as it is (what is in front of a server answers in its own words), a status of None is no answer.
    `agents` is the `User-Agent` of each request and `headers` all of them; `during`, when set, is called with the path
    before the answer goes."""

    def __init__(self) -> None:
        self.answers: dict = {}
        self.requests: list = []
        self.agents: list = []
        self.headers: list = []
        self.during = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                if self.headers.get("Content-Type") != "application/gzip":    # a diary is kept as its bytes
                    raw = json.loads(raw) if raw else None
                outer.requests.append((self.path, self.headers.get("Authorization"), raw))
                outer.agents.append(self.headers.get("User-Agent"))
                outer.headers.append(dict(self.headers))
                if outer.during is not None:
                    outer.during(self.path)
                planned = outer.answers[self.path]
                status, body = planned.pop(0) if len(planned) > 1 else planned[0]
                if status is None:
                    self.close_connection = True
                    return
                data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self._http.server_address[1]
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._http.shutdown()
        self._http.server_close()


@pytest.fixture
def server():
    stand_in = _Server()
    yield stand_in
    stand_in.close()


def _stored(folder, key) -> str:
    tracking.save_key(str(folder), key)
    return str(folder)


# -- the key and its directory ------------------------------------------------

@pytest.mark.parametrize("text", [
    "", "tk1", "tk1..x", "tk2.e30.x", "tk1.e30.x", "tk1.bm90IGpzb24.x",
    "tk1." + base64.urlsafe_b64encode(b'{"p":"a","k":"free","i":1,"e":2,"s":"https://x"}').decode().rstrip("=") + ".x",
    "tk1." + base64.urlsafe_b64encode(b'{"p":"a","k":"lab","i":1,"e":"2","s":"https://x"}').decode().rstrip("=") + ".x",
])
def test_a_text_of_another_shape_is_not_a_key(text):
    with pytest.raises(tracking.TrackingError, match="not a tracking key"):
        tracking.parse_key(text)


def test_without_a_key_the_launch_stops_and_names_the_command(tmp_path):
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(str(tmp_path), now=NOW)
    assert CORE_KEY in str(caught.value)
    install = (tmp_path / "install").read_text(encoding="ascii")
    assert re.fullmatch(r"[0-9a-f]{32}\n", install), install


@pytest.mark.parametrize("there, said", [
    (None, "cannot read the tracking key"),
    (b"not a key", "does not hold a tracking key"),
], ids=["a directory in its place", "another text"])
def test_a_key_file_that_gives_no_key_stops_the_launch_and_says_which(tmp_path, there, said):
    path = tmp_path / "key"
    if there is None:
        path.mkdir()
    else:
        path.write_bytes(there)
    for read in (lambda: tracking.read_key(str(tmp_path)), lambda: tracking.ensure_key(str(tmp_path), now=NOW)):
        with pytest.raises(tracking.TrackingError, match=said) as caught:
            read()
        assert str(path) in str(caught.value), str(caught.value)
    assert CORE_KEY in str(caught.value), "the launch says how to get a key"


def test_the_key_of_the_environment_that_is_no_key_is_refused_and_says_what_to_do(tmp_path):
    given = {environment.TRACKING_KEY: "not a key", environment.TRACKING_DIR: str(tmp_path)}
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.with_the_tracking(given)
    said = str(caught.value)
    assert environment.TRACKING_KEY + " does not hold a tracking key" in said, said
    assert "unset it" in said and CORE_KEY in said, said
    assert not (tmp_path / "key").exists()


def test_a_key_file_another_process_never_lets_go_is_said_after_fifty_tries(tmp_path, monkeypatch):
    tried = []

    def held(source, target):
        tried.append(target)
        raise PermissionError(13, "Permission denied", target)

    monkeypatch.setattr(os, "replace", held)
    own_time(monkeypatch, tracking, sleep=lambda _seconds: None)
    with pytest.raises(tracking.TrackingError, match="cannot write the tracking directory") as caught:
        tracking.save_key(str(tmp_path), _key("lab", NOW + DAY))
    _names_the_directory(caught, tmp_path)
    assert len(tried) == 50
    assert not list(tmp_path.glob("key*")), "neither the key nor a part of it is left"


def test_the_id_of_the_installation_is_made_once(tmp_path):
    folder = _stored(tmp_path, _key("lab", NOW + DAY))
    tracking.ensure_key(folder, now=NOW)
    first = (tmp_path / "install").read_bytes()
    tracking.ensure_key(folder, now=NOW)
    assert (tmp_path / "install").read_bytes() == first


def test_a_key_that_is_not_due_asks_nothing_of_the_server(tmp_path, server):
    key = _key("tracked", NOW + DAY, server.url)
    assert tracking.ensure_key(_stored(tmp_path, key), now=NOW) == key
    assert server.requests == []


@pytest.mark.parametrize("kind", ["tracked", "lab"])
def test_an_expired_key_is_renewed_and_the_new_one_is_stored(tmp_path, server, kind):
    old = _key(kind, NOW - 1, server.url)
    new = _key(kind, NOW + 30 * DAY, server.url)
    server.answers["/v1/keys/renew"] = [(200, {"key": new.text})]
    folder = _stored(tmp_path, old)
    assert tracking.ensure_key(folder, now=NOW) == new
    assert tracking.read_key(folder) == new
    assert server.requests == [("/v1/keys/renew", "Bearer " + old.text, None)]


@pytest.mark.parametrize("status, error, said", [
    (403, "no_diaries", "no diary from this key"),
    (403, "not_paid", "paid period of this key has ended"),
    (403, "unknown", "does not know this key"),
])
@pytest.mark.parametrize("kind", ["tracked", "lab"])
def test_a_refused_renewal_stops_the_launch_and_says_why(tmp_path, server, kind, status, error, said):
    server.answers["/v1/keys/renew"] = [(status, {"error": error})]
    old = _key(kind, NOW - 1, server.url)
    folder = _stored(tmp_path, old)
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(folder, now=NOW)
    assert said in str(caught.value) and CORE_KEY in str(caught.value)
    assert old.text not in str(caught.value)
    assert tracking.read_key(folder) == old


#: Answers that are neither a new key nor the server's no: status 403 with one of its reasons is the only no.
_NOT_THE_SERVERS = [
    (403, b"error code: 1010"),    # the check of the platform in front of the server
    (403, {"error": "blocked"}),
    (403, {}),
    (401, {"error": "unknown"}),
    (404, {}),
    (302, {}),
    (500, {}),
    (503, b"<html>no</html>"),
    (200, {}),
    (200, {"key": "not a key"}),
    (200, b"not json"),
]


@pytest.mark.parametrize("kind", ["tracked", "lab"])
@pytest.mark.parametrize("status, body", _NOT_THE_SERVERS)
def test_an_answer_that_is_not_the_servers_leaves_the_key_in_use(tmp_path, server, kind, status, body):
    server.answers["/v1/keys/renew"] = [(status, body)]
    old = _key(kind, NOW - DAY, server.url)
    folder = _stored(tmp_path, old)
    assert tracking.ensure_key(folder, now=NOW) == old
    assert tracking.read_key(folder) == old
    assert len(server.requests) == 1, "it asked, and asks again at the next launch"


def _closed_address() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return "http://127.0.0.1:%d" % probe.getsockname()[1]


@pytest.mark.parametrize("kind", ["tracked", "lab"])
def test_a_server_nobody_answers_at_leaves_the_key_in_use(tmp_path, kind):
    old = _key(kind, NOW - DAY, _closed_address())
    assert tracking.ensure_key(_stored(tmp_path, old), now=NOW) == old


@pytest.mark.parametrize("kind", ["tracked", "lab"])
def test_the_week_after_the_expiry_ends_to_the_second(tmp_path, server, kind):
    server.answers["/v1/keys/renew"] = [(500, {})]
    last = _key(kind, NOW - 7 * DAY + 1, server.url)
    assert tracking.ensure_key(_stored(tmp_path / "last", last), now=NOW) == last
    over = _key(kind, NOW - 7 * DAY, server.url)
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(_stored(tmp_path / "over", over), now=NOW)
    assert "cannot reach 127.0.0.1" in str(caught.value) and "status 500" in str(caught.value)
    assert CORE_KEY in str(caught.value) and over.text not in str(caught.value)


def test_a_paid_key_has_no_week_after_its_expiry(tmp_path, server):
    server.answers["/v1/keys/renew"] = [(500, {})]
    last = _key("paid", NOW + 1, server.url)
    assert tracking.ensure_key(_stored(tmp_path / "last", last), now=NOW) == last
    with pytest.raises(tracking.TrackingError, match="cannot reach"):
        tracking.ensure_key(_stored(tmp_path / "over", _key("paid", NOW, server.url)), now=NOW)


def test_a_paid_key_holds_to_its_expiry_also_after_a_no(tmp_path, server):
    server.answers["/v1/keys/renew"] = [(403, {"error": "not_paid"})]
    old = _key("paid", NOW + DAY, server.url)
    assert tracking.ensure_key(_stored(tmp_path, old), now=NOW) == old


def test_a_paid_key_is_renewed_a_week_before_it_expires(tmp_path, server):
    old = _key("paid", NOW + 6 * DAY, server.url)
    new = _key("paid", NOW + 60 * DAY, server.url)
    server.answers["/v1/keys/renew"] = [(200, {"key": new.text})]
    assert tracking.ensure_key(_stored(tmp_path, old), now=NOW) == new


def test_a_paid_key_that_still_holds_launches_when_the_renewal_fails(tmp_path, server):
    old = _key("paid", NOW + DAY, server.url)
    server.answers["/v1/keys/renew"] = [(500, {})]
    assert tracking.ensure_key(_stored(tmp_path, old), now=NOW) == old
    assert len(server.requests) == 1


class _Answer:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


def test_a_renewal_goes_through_the_proxy_of_the_session(monkeypatch, tmp_path):
    new = _key("tracked", NOW + 30 * DAY, "https://keys.invalid")
    asked = []

    def post(url, **options):
        asked.append((url, options))
        return _Answer({"key": new.text})

    monkeypatch.setattr(_trust, "post", post)
    folder = _stored(tmp_path, _key("tracked", NOW - 1, "https://keys.invalid"))
    tracking.ensure_key(folder, proxy=ProxyEndpoint("http", "localhost", 8080, "u", "pw", ()), now=NOW)
    [(url, options)] = asked
    assert url == "https://keys.invalid/v1/keys/renew"
    assert options["proxies"]["https"] == "http://u:pw@localhost:8080"
    assert options["allow_redirects"] is False


def test_a_key_server_elsewhere_is_addressed_with_https(tmp_path):
    folder = _stored(tmp_path, _key("tracked", NOW - 1, "http://keys.invalid"))
    with pytest.raises(tracking.TrackingError, match="https") as caught:
        tracking.ensure_key(folder, now=NOW)
    assert "Unset " + environment.TRACKING_SERVER in str(caught.value), str(caught.value)


# -- what a renewal costs a launch --------------------------------------------

class _Slow:
    """A peer on this machine that takes a connection and never ends its answer: it says `head` and then, when `drip`,
    one byte at a time, each long before a read of the client gives up. With `drop` it closes after `head` instead."""

    def __init__(self, head: bytes = b"", drip: bool = False, drop: bool = False) -> None:
        self.connections: list = []
        self._head, self._drip, self._drop, self._stop = head, drip, drop, threading.Event()
        self._accepted = threading.Condition()
        self._pace = tracking.RENEWAL_BUDGET / 25    # between two bytes: far less than one read of the client waits
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = self._listener.getsockname()[1]
        self.url = "http://127.0.0.1:%d" % self.port
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                taken, _ = self._listener.accept()
            except OSError:
                return
            with self._accepted:
                self.connections.append(taken)
                self._accepted.notify_all()
            threading.Thread(target=self._answer, args=(taken,), daemon=True).start()

    def _answer(self, taken) -> None:
        try:
            taken.recv(65536)
            taken.sendall(self._head)
            while self._drip and not self._stop.wait(self._pace):
                taken.sendall(b"a")
            if self._drop:
                taken.close()
        except OSError:
            pass

    def taken(self, count: int) -> int:
        """How many connections the peer has, once it has `count` of them. It accepts on a thread of its own, so a
        caller can be back before that thread has run; the limit of the wait only ends a test that would hang."""
        with self._accepted:
            self._accepted.wait_for(lambda: len(self.connections) >= count, HANG_GUARD)
            return len(self.connections)

    def close(self) -> None:
        self._stop.set()
        self._listener.close()
        for taken in self.connections:
            taken.close()


@pytest.fixture
def slow():
    made = []

    def make(head: bytes = b"", drip: bool = False, drop: bool = False) -> _Slow:
        made.append(_Slow(head, drip, drop))
        return made[-1]

    yield make
    for peer in made:
        peer.close()


@pytest.fixture
def waits(monkeypatch):
    """For each request a launch makes aside: how long the launch waits for it, which is all the request may cost it, and
    why it ended when it ended without an answer."""
    noted = {"waited": [], "failed": []}
    join, within = threading.Thread.join, getattr(tracking, "_post_within", None)

    def joined(thread, timeout=None):
        if thread.name == "tracking-request":
            noted["waited"].append(timeout)
        join(thread, timeout)

    def asked(seconds, url, **options):
        try:
            return within(seconds, url, **options)
        except tracking.TrackingError as exc:
            noted["failed"].append(str(exc))
            raise

    monkeypatch.setattr(threading.Thread, "join", joined)
    monkeypatch.setattr(tracking, "_post_within", asked, raising=False)
    return noted


#: How a renewal that no one answers ends: for time.
_FOR_TIME = ("no answer within 5 seconds", "timed out")
#: How a renewal ends when its proxy refuses the tunnel, and when it closes without answering: on the proxy. The name of the
#: server resolves nowhere, so no other road can end either way.
_REFUSED = ("Tunnel connection failed: 403",)
_DROPPED = ("Connection aborted", "Unable to connect to proxy", "Cannot connect to proxy")


@pytest.mark.timeout(60)    # a launch a peer can hold for ever ends here
@pytest.mark.parametrize("head, drip, through_a_proxy, drop, ends", [
    (b"", False, False, False, _FOR_TIME),
    (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 4096\r\n\r\n", True, False, False, _FOR_TIME),
    (b"", False, True, False, _FOR_TIME),
    (b"HTTP/1.1 200 Connection established\r\nX-Slow: ", True, True, False, _FOR_TIME),
    (b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n", False, True, True, _REFUSED),
    (b"", False, True, True, _DROPPED),
], ids=["a silent server", "a dripping server", "a silent proxy", "a dripping proxy", "a refusing proxy",
        "a dropping proxy"])
def test_a_renewal_costs_a_launch_five_seconds_at_most(slow, tmp_path, waits, head, drip, through_a_proxy, drop, ends):
    assert getattr(tracking, "RENEWAL_BUDGET", None) == 5.0
    peer = slow(head, drip, drop)
    old = _key("tracked", NOW - DAY, "https://keys.invalid" if through_a_proxy else peer.url)
    proxy = ProxyEndpoint("http", "127.0.0.1", peer.port, "", "", ()) if through_a_proxy else None
    folder = _stored(tmp_path, old)
    assert tracking.ensure_key(folder, proxy=proxy, now=NOW) == old
    assert peer.taken(1) == 1
    assert waits["waited"] == [tracking.RENEWAL_BUDGET], "one wait, and it is all a renewal may cost a launch"
    failed, = waits["failed"]    # it ended for time, or on the proxy that refused or dropped it
    assert any(end in failed for end in ends), failed
    if drip:    # each byte starts the wait of a read again: only the budget of the whole request ends this one
        assert "no answer within 5 seconds" in failed, failed


@pytest.mark.timeout(60)
def test_a_launch_with_less_time_left_waits_less_for_a_renewal(slow, tmp_path, waits):
    peer = slow()
    old = _key("tracked", NOW - DAY, peer.url)
    folder = _stored(tmp_path, old)
    left = tracking.RENEWAL_BUDGET / 5
    assert tracking.ensure_key(folder, timeout=left, now=NOW) == old
    assert waits["waited"] == [left] and peer.taken(1) == 1, "what the launch had left, and no more"


@pytest.mark.parametrize("kind, expires", [("tracked", NOW - DAY), ("lab", NOW - DAY), ("paid", NOW + DAY)])
def test_a_server_that_was_not_reached_is_asked_again_only_an_hour_later(tmp_path, server, kind, expires):
    server.answers["/v1/keys/renew"] = [(500, {})]
    old = _key(kind, expires, server.url)
    folder = _stored(tmp_path, old)
    for later in (0, 1, 3599):
        assert tracking.ensure_key(folder, now=NOW + later) == old
    assert len(server.requests) == 1, "within the hour nothing is asked"
    for later in (3600, 3601):    # the hour runs from the last failure
        assert tracking.ensure_key(folder, now=NOW + later) == old
    assert len(server.requests) == 2


@pytest.mark.parametrize("kind, expires", [("tracked", NOW - 7 * DAY), ("lab", NOW - 8 * DAY), ("paid", NOW)])
def test_a_key_that_no_longer_holds_is_asked_for_at_every_launch(tmp_path, server, kind, expires):
    server.answers["/v1/keys/renew"] = [(500, {})]
    folder = _stored(tmp_path, _key(kind, expires, server.url))
    for _ in range(2):
        with pytest.raises(tracking.TrackingError, match="cannot reach"):
            tracking.ensure_key(folder, now=NOW)
    assert len(server.requests) == 2


def test_a_no_does_not_put_off_the_next_renewal(tmp_path, server):
    server.answers["/v1/keys/renew"] = [(403, {"error": "not_paid"})]
    old = _key("paid", NOW + DAY, server.url)
    folder = _stored(tmp_path, old)
    for later in (0, 1):
        assert tracking.ensure_key(folder, now=NOW + later) == old
    assert len(server.requests) == 2


@pytest.mark.parametrize("written", ["", "not a time", "%d\n" % (NOW + DAY)])
def test_a_note_that_is_not_of_a_past_failure_puts_off_nothing(tmp_path, server, written):
    new = _key("tracked", NOW + 30 * DAY, server.url)
    server.answers["/v1/keys/renew"] = [(200, {"key": new.text})]
    folder = _stored(tmp_path, _key("tracked", NOW - DAY, server.url))
    (tmp_path / "renewal_failed").write_text(written, encoding="ascii")
    assert tracking.ensure_key(folder, now=NOW) == new

# -- the sign-in --------------------------------------------------------------

# -- the diaries that wait ----------------------------------------------------

_NO_DIARIES = (403, {"error": "no_diaries"})


def _diary(folder, number: int, tries: int = 0) -> str:
    """A sealed diary as the engine leaves it, the `number`-th of the installation: its path without the ending."""
    stem = os.path.join(str(folder), hashlib.sha256(b"%d" % number).hexdigest()[:32])    # names in no order
    with open(stem + ".gz", "wb") as handle:
        handle.write(gzip.compress(b'{"v":1}\n%d\n' % number))
    with open(stem + ".meta", "wb") as handle:
        handle.write(("%d %s 0 %d %d\n" % (number, "%064x" % number, 10 + number, tries)).encode("ascii"))
    return stem


def _line(stem: str) -> list:
    with open(stem + ".meta", encoding="ascii") as handle:
        return handle.read().split()


def _hold(path: str):
    """The lock of PROTOCOL.md 9 on `path`, written here from the contract: `flock`, or on Windows `LockFileEx` on the one
    byte at 0x7FFFFFFFFFFFFFFE. An open handle that holds it, or None when another holds it."""
    handle = open(path, "r+b")
    try:
        if os.name == "nt":
            import ctypes
            import msvcrt
            from ctypes import wintypes

            class Place(ctypes.Structure):
                _fields_ = [("a", ctypes.c_size_t), ("b", ctypes.c_size_t), ("low", wintypes.DWORD),
                            ("high", wintypes.DWORD), ("event", wintypes.HANDLE)]

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.LockFileEx.argtypes = [wintypes.HANDLE] + [wintypes.DWORD] * 4 + [ctypes.POINTER(Place)]
            place = Place(0, 0, 0x7FFFFFFFFFFFFFFE & 0xFFFFFFFF, 0x7FFFFFFFFFFFFFFE >> 32, None)
            if not kernel.LockFileEx(msvcrt.get_osfhandle(handle.fileno()), 3, 0, 1, 0, ctypes.byref(place)):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


# -- a clock that is wrong ----------------------------------------------------


def _given(kind: str, days_ago: int, server: str) -> tracking.Key:
    """The key a server gives `days_ago` days before NOW, what the clock of this computer says: it holds 30 days."""
    issued = NOW - days_ago * DAY
    return _key(kind, issued + 30 * DAY, server, issued=issued)


@pytest.mark.parametrize("kind, days", [("tracked", 40), ("tracked", 37), ("lab", 40), ("paid", 30)])
def test_a_clock_ahead_keeps_no_renewed_key_and_is_said(tmp_path, server, kind, days):
    old = _key(kind, NOW - 8 * DAY, server.url)
    server.answers["/v1/keys/renew"] = [(200, {"key": _given(kind, days, server.url).text})]
    folder = _stored(tmp_path, old)
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(folder, now=NOW)
    said = str(caught.value)
    assert said.startswith("the clock of this computer is %d days ahead: set it right." % days), said
    assert "\n" not in said, said
    assert tracking.read_key(folder) == old


@pytest.mark.parametrize("kind, days", [("tracked", 36), ("paid", 29), ("tracked", -40)],
                         ids=["ahead, inside the grace", "ahead, a paid key not over", "behind"])
def test_a_clock_by_which_the_renewed_key_still_holds_keeps_it(tmp_path, server, kind, days):
    new = _given(kind, days, server.url)
    server.answers["/v1/keys/renew"] = [(200, {"key": new.text})]
    folder = _stored(tmp_path, _key(kind, NOW - 8 * DAY, server.url))
    assert tracking.ensure_key(folder, now=NOW) == new
    assert tracking.read_key(folder) == new


def test_a_clock_ahead_is_said_for_the_key_a_diary_brings_too(tmp_path, server):
    old = _key("tracked", NOW - 8 * DAY, server.url)
    server.answers["/v1/keys/renew"] = [_NO_DIARIES]
    server.answers["/v1/diary"] = [(200, {"key": _given("tracked", 40, server.url).text})]
    folder = _stored(tmp_path, old)
    _diary(folder, 1)
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(folder, now=NOW)
    assert str(caught.value).startswith("the clock of this computer is 40 days ahead: set it right."), str(caught.value)
    assert tracking.read_key(folder) == old


@pytest.mark.parametrize("kind", ["tracked", "lab"])
def test_before_it_stops_for_no_diaries_the_launch_sends_the_waiting_ones(tmp_path, server, kind):
    old, new = _key(kind, NOW - 8 * DAY, server.url), _key(kind, NOW + 30 * DAY, server.url)
    server.answers["/v1/keys/renew"] = [_NO_DIARIES]
    server.answers["/v1/diary"] = [(200, {"key": new.text, "images": False})]
    folder = _stored(tmp_path, old)
    stems = [_diary(folder, 1), _diary(folder, 2)]
    bodies = [open(stem + ".gz", "rb").read() for stem in stems]
    assert tracking.ensure_key(folder, client="invisible-playwright/80.1.0", now=NOW) == new
    assert tracking.read_key(folder) == new
    assert server.requests == [("/v1/keys/renew", "Bearer " + old.text, None),
                               ("/v1/diary", "Bearer " + old.text, bodies[0]),
                               ("/v1/diary", "Bearer " + new.text, bodies[1])], "each with the key of that moment"
    for at, sent in enumerate(server.headers[1:]):
        assert sent["User-Agent"] == "invisible-playwright/80.1.0"
        assert sent["Content-Type"] == "application/gzip"
        assert sent["X-Body-SHA256"] == hashlib.sha256(bodies[at]).hexdigest()
        assert sent["X-Prev-SHA256"] == "%064x" % (at + 1)
        assert "Content-Encoding" not in sent
    assert not [name for name in os.listdir(folder) if name.endswith((".gz", ".meta", ".tmp"))]


@pytest.mark.parametrize("answer", [(200, {"key": None, "images": None}), (409, {})], ids=["no key", "had it already"])
def test_diaries_on_the_server_that_bring_no_key_stop_the_launch_and_say_so(tmp_path, server, answer):
    old = _key("tracked", NOW - DAY, server.url)
    server.answers["/v1/keys/renew"] = [_NO_DIARIES, (200, {"key": _key("tracked", NOW + 30 * DAY, server.url).text})]
    server.answers["/v1/diary"] = [answer]
    folder = _stored(tmp_path, old)
    stem = _diary(folder, 1)
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(folder, now=NOW)
    said = str(caught.value)
    assert "no diary from this key" in said and "had them already, and gave no new key" in said, said
    assert "do not reach" not in said and CORE_KEY in said, said
    assert [path for path, _, _ in server.requests] == ["/v1/keys/renew", "/v1/diary"], "no second renewal"
    assert tracking.read_key(folder) == old
    assert not os.path.exists(stem + ".gz") and not os.path.exists(stem + ".meta")


def test_the_waiting_diaries_go_in_the_engines_order_each_locked_and_counted(tmp_path, server):
    old = _key("tracked", NOW - DAY, server.url)
    server.answers["/v1/keys/renew"] = [_NO_DIARIES]
    server.answers["/v1/diary"] = [(409, {}), (400, {}), (413, {}), (500, {})]
    folder = _stored(tmp_path, old)
    stems = {number: _diary(folder, number, tries) for number, tries in [(1, 2), (2, 0), (3, 0), (4, 1)]}
    seen = []

    def during(path):
        if path == "/v1/diary":
            sent = server.requests[-1][2]
            [number] = [n for n, stem in stems.items()
                        if os.path.exists(stem + ".gz") and pathlib.Path(stem + ".gz").read_bytes() == sent]
            held = _hold(stems[number] + ".gz")
            seen.append((number, _line(stems[number])[4], held))

    server.during = during
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(folder, now=NOW)
    assert seen == [(2, "1", None), (3, "1", None), (4, "2", None), (1, "3", None)], \
        "fewer tries first, the older among equals; counted when the request starts and locked until its answer"
    assert not os.path.exists(stems[2] + ".gz") and not os.path.exists(stems[2] + ".meta")
    for number, tries in [(3, 1), (4, 2), (1, 3)]:
        assert _line(stems[number]) == [str(number), "%064x" % number, "0", str(10 + number), str(tries)]
        assert os.path.exists(stems[number] + ".gz")
        _hold(stems[number] + ".gz").close()    # and let go afterwards
    said = str(caught.value)
    assert "no diary from this key" in said and "do not reach the server: the server answered 400" in said, said
    assert [path for path, _, _ in server.requests].count("/v1/keys/renew") == 1


@pytest.mark.parametrize("answer, why", [((401, {}), "refuses the key (status 401)"), ((None, None), "cannot reach")])
def test_a_refused_key_or_no_answer_ends_the_send(tmp_path, server, answer, why):
    server.answers["/v1/keys/renew"] = [_NO_DIARIES]
    server.answers["/v1/diary"] = [answer]
    folder = _stored(tmp_path, _key("tracked", NOW - DAY, server.url))
    stems = [_diary(folder, 1), _diary(folder, 2)]
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(folder, now=NOW)
    said = str(caught.value)
    assert "do not reach the server" in said and why in said and CORE_KEY in said, said
    assert [path for path, _, _ in server.requests].count("/v1/diary") == 1
    assert all(os.path.exists(stem + ".gz") and os.path.exists(stem + ".meta") for stem in stems)


def test_a_diary_another_sender_holds_is_left_to_it(tmp_path, server):
    server.answers["/v1/keys/renew"] = [_NO_DIARIES]
    server.answers["/v1/diary"] = [(200, {"key": None})]
    folder = _stored(tmp_path, _key("tracked", NOW - DAY, server.url))
    held, free = _diary(folder, 1), _diary(folder, 2)
    other = _hold(held + ".gz")
    try:
        with pytest.raises(tracking.TrackingError, match="another process is sending"):
            tracking.ensure_key(folder, now=NOW)
    finally:
        other.close()
    assert _line(held)[4] == "0" and os.path.exists(held + ".gz") and not os.path.exists(free + ".gz")
    assert [path for path, _, _ in server.requests].count("/v1/diary") == 1


@pytest.mark.timeout(60)
def test_sending_the_waiting_diaries_ends_when_its_time_does(tmp_path, server, monkeypatch, waits):
    assert tracking.SEND_BUDGET == 60.0
    monkeypatch.setattr(tracking, "SEND_BUDGET", 1.0)
    server.answers["/v1/keys/renew"] = [_NO_DIARIES]
    server.answers["/v1/diary"] = [(200, {"key": None})]
    arrived, let_go = threading.Event(), threading.Event()

    def never_answered(path):    # this server answers no diary
        if path == "/v1/diary":
            arrived.set()
            let_go.wait()

    server.during = never_answered
    folder = _stored(tmp_path, _key("tracked", NOW - DAY, server.url))
    stems = [_diary(folder, 1), _diary(folder, 2)]
    try:
        with pytest.raises(tracking.TrackingError, match="do not reach the server"):
            tracking.ensure_key(folder, now=NOW)
        # The request is made aside: on a slow machine the launch is back before it reaches the server.
        assert arrived.wait(HANG_GUARD), "no diary was ever asked of the server"
    finally:
        let_go.set()
    renewal, sending = waits["waited"]
    assert renewal == tracking.RENEWAL_BUDGET and 0 < sending <= tracking.SEND_BUDGET, "the diary got what was left"
    assert [path for path, _, _ in server.requests].count("/v1/diary") == 1, "and the sending ends with it"
    assert all(os.path.exists(stem + ".gz") for stem in stems)


def test_a_key_put_there_during_the_send_is_not_replaced_by_the_answer(tmp_path, server):
    old = _key("tracked", NOW - DAY, server.url)
    put = _key("tracked", NOW + 10 * DAY, server.url, persona="p2")
    brought = _key("tracked", NOW + 30 * DAY, server.url)
    server.answers["/v1/keys/renew"] = [_NO_DIARIES]
    server.answers["/v1/diary"] = [(200, {"key": brought.text})]
    folder = _stored(tmp_path, old)
    _diary(folder, 1)
    server.during = lambda path: tracking.save_key(folder, put) if path == "/v1/diary" else None
    assert tracking.ensure_key(folder, now=NOW) == put
    assert tracking.read_key(folder) == put


@pytest.mark.parametrize("kind, left", [("tracked", ()), ("tracked", (".gz",)), ("tracked", (".meta",)),
                                        ("paid", (".gz", ".meta"))])
def test_with_no_diary_to_send_a_no_diaries_stops_at_once(tmp_path, server, kind, left):
    server.answers["/v1/keys/renew"] = [_NO_DIARIES]
    folder = _stored(tmp_path, _key(kind, NOW - 8 * DAY, server.url))
    stem = _diary(folder, 1)
    for ending in (".gz", ".meta"):
        if ending not in left:
            os.unlink(stem + ending)
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(folder, now=NOW)
    assert "do not reach" not in str(caught.value), str(caught.value)
    assert [path for path, _, _ in server.requests] == ["/v1/keys/renew"]


# -- a directory that cannot be written ---------------------------------------

def _names_the_directory(caught, folder) -> None:
    said = str(caught.value)
    assert str(folder) in said and environment.TRACKING_DIR in said, said


@pytest.mark.parametrize("inside", ["", "tracking"], ids=["the folder is a file", "its parent is a file"])
def test_a_directory_that_cannot_be_made_is_named(tmp_path, inside):
    (tmp_path / "taken").write_bytes(b"x")
    folder = os.path.join(str(tmp_path / "taken"), inside) if inside else str(tmp_path / "taken")
    given = {environment.TRACKING_KEY: _key("lab", NOW + DAY).text, environment.TRACKING_DIR: folder}
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.with_the_tracking(given)
    _names_the_directory(caught, folder)
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(folder, now=NOW)
    _names_the_directory(caught, folder)


def _only_reads(monkeypatch, folder: str) -> None:
    """`folder` as a directory that only reads: no file is made in it (a mode says nothing to a superuser or to Windows)."""
    real = os.open

    def refuse(path, flags, *args, **kwargs):
        if flags & os.O_CREAT and str(path).startswith(folder) and not os.path.exists(path):
            raise PermissionError(13, "Permission denied", path)
        return real(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", refuse)


@pytest.mark.parametrize("kind, expires", [("tracked", NOW + DAY), ("lab", NOW + DAY), ("paid", NOW + DAY)],
                         ids=["tracked", "lab", "a paid key to renew"])
def test_a_launch_says_it_cannot_write_its_directory(tmp_path, server, monkeypatch, kind, expires):
    server.answers["/v1/keys/renew"] = [(200, {"key": _key(kind, NOW + 30 * DAY, server.url).text})]
    folder = _stored(tmp_path, _key(kind, expires, server.url))
    tracking._ensure_install(folder)
    _only_reads(monkeypatch, folder)
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.ensure_key(folder, now=NOW)
    _names_the_directory(caught, folder)


def test_a_paid_key_that_is_not_due_needs_nothing_written_again(tmp_path, monkeypatch):
    key = _key("paid", NOW + 20 * DAY)
    folder = _stored(tmp_path, key)
    tracking._ensure_install(folder)
    _only_reads(monkeypatch, folder)
    assert tracking.ensure_key(folder, now=NOW) == key


# -- a home that cannot be written --------------------------------------------

class _Home:
    """The default tracking directory in a home of its own, and a temporary directory of its own. `only_reads` makes the
    home a read-only mount (an image run with its home mounted so, or by another user): nothing is made under it."""

    def __init__(self, monkeypatch, tmp_path) -> None:
        self._monkeypatch = monkeypatch
        self.top = tmp_path / "home"
        self.usual = str(self.top / "data" / "tracking")
        self.temporary = tmp_path / "temporary"
        self.temporary.mkdir()
        monkeypatch.setattr(tracking, "directory", DIRECTORY)
        monkeypatch.setattr(tracking.platformdirs, "user_data_dir", lambda *a, **k: str(self.top / "data"))
        monkeypatch.setattr(tempfile, "gettempdir", lambda: str(self.temporary))

    def only_reads(self) -> None:
        top, real_open, real_mkdir = str(self.top), os.open, os.mkdir

        def refused(path):
            return OSError(errno.EROFS, "Read-only file system", str(path))

        def open_(path, flags, *args, **kwargs):
            if flags & os.O_CREAT and str(path).startswith(top) and not os.path.exists(path):
                raise refused(path)
            return real_open(path, flags, *args, **kwargs)

        def mkdir_(path, *args, **kwargs):
            if str(path).startswith(top) and not os.path.isdir(path):
                raise refused(path)
            return real_mkdir(path, *args, **kwargs)

        self._monkeypatch.setattr(os, "open", open_)
        self._monkeypatch.setattr(os, "mkdir", mkdir_)
        self._monkeypatch.setattr(_cached_asset, "can_write", lambda root: self.top not in root.parents)

    def beside(self, folder: str) -> bool:
        return folder.startswith(str(self.temporary)) and os.path.basename(folder) == "tracking"


@pytest.fixture
def home(monkeypatch, tmp_path):
    return _Home(monkeypatch, tmp_path)


def _launched_with(tmp_path, env) -> str:
    """The tracking directory the engine of a launch is handed."""
    with pytest.raises(_Spawned) as caught:
        _launch(tmp_path, env)
    return caught.value.env[environment.TRACKING_DIR]


def test_a_home_that_can_be_written_keeps_its_directory(home):
    assert tracking.directory({}) == home.usual
    if os.name != "nt":    # a mode says nothing to Windows
        assert stat.S_IMODE(os.stat(home.usual).st_mode) == 0o700, "the directory of the key is its owner's only"


def test_a_home_that_only_reads_takes_the_key_of_the_environment(spawn, home, tmp_path):
    home.only_reads()
    key = _key("lab", int(time.time()) + DAY)
    folder = _launched_with(tmp_path, {environment.TRACKING_KEY: key.text})
    assert home.beside(folder), folder
    assert tracking.read_key(folder) == key
    assert not home.top.exists()


def test_the_key_a_home_that_only_reads_holds_is_read_there_and_renewed_beside_it(spawn, server, home, tmp_path):
    held = _key("tracked", int(time.time()) - 60, server.url)
    _stored(home.usual, held)
    new = _key("tracked", int(time.time()) + DAY, server.url)
    server.answers["/v1/keys/renew"] = [(200, {"key": new.text})]
    home.only_reads()
    folder = _launched_with(tmp_path, {})
    assert home.beside(folder), folder
    assert tracking.read_key(folder) == new
    assert tracking.read_key(home.usual) == held
    assert _launched_with(tmp_path, {}) == folder
    assert tracking.read_key(folder) == new, "the older key of the home took the place of the renewed one"
    assert [path for path, _, _ in server.requests] == ["/v1/keys/renew"]


def test_a_home_that_only_reads_and_holds_no_key_is_refused_as_ever(spawn, home, tmp_path):
    home.only_reads()
    with pytest.raises(tracking.TrackingError, match=CORE_KEY):
        _launch(tmp_path, {})


def test_a_directory_named_by_hand_that_only_reads_is_not_replaced(spawn, home, tmp_path):
    _stored(home.usual, _key("lab", int(time.time()) + DAY))
    tracking._ensure_install(home.usual)
    home.only_reads()
    with pytest.raises(tracking.TrackingError) as caught:
        _launch(tmp_path, {environment.TRACKING_DIR: home.usual})
    _names_the_directory(caught, home.usual)
    assert not list(home.temporary.glob("invisible-playwright-state*"))


def test_a_user_with_no_home_directory_keeps_it_under_the_temporary_one(spawn, monkeypatch, tmp_path):
    """A container run under a number with no HOME has no user data directory to name: the launch still reaches the engine,
    which says what the official browser says about the missing home, and a directory named by hand stays that one."""
    def no_home(*_args, **_kwargs):
        raise RuntimeError("could not determine the home directory")

    temporary = tmp_path / "temporary"
    temporary.mkdir()
    monkeypatch.setattr(tracking, "directory", DIRECTORY)
    monkeypatch.setattr(tracking.platformdirs, "user_data_dir", no_home)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(temporary))
    key = _key("lab", int(time.time()) + DAY)
    try:
        folder = _launched_with(tmp_path, {environment.TRACKING_KEY: key.text})
    except RuntimeError as error:    # the missing home stops the launch before the engine
        folder = error
    assert not isinstance(folder, RuntimeError), repr(folder)
    assert folder.startswith(str(temporary)) and os.path.basename(folder) == "tracking", folder
    assert tracking.read_key(folder) == key
    named = str(tmp_path / "named")
    assert _launched_with(tmp_path, {environment.TRACKING_KEY: key.text, environment.TRACKING_DIR: named}) == named


_START = (200, {"session": "s1", "user_code": "ABCD-1234", "verification_uri": "https://github.invalid/login/device",
                "interval": 5, "expires_in": 900})


def _sign_in(server, folder, handed=None, **kwargs):
    said, slept = [], []

    def say(line):
        said.append((line, len(server.requests)))

    def sleep(seconds):
        slept.append(seconds)
        assert len(slept) <= 10, "the sign-in asks again after what should have ended it"

    env = {environment.TRACKING_SERVER: server.url, environment.TRACKING_DIR: str(folder), **(handed or {})}
    key = tracking.get_key(env, say=say, sleep=sleep, **kwargs)
    return key, said, slept


def test_the_first_run_text_is_shown_before_anything_is_asked(tmp_path, server):
    key = _key("tracked", NOW + 30 * DAY, server.url)
    server.answers["/v1/keys/start"] = [_START]
    server.answers["/v1/keys/finish"] = [(202, {"pending": True, "interval": 7}), (200, {"key": key.text})]
    got, said, slept = _sign_in(server, tmp_path)
    assert got == key and tracking.read_key(str(tmp_path)) == key
    assert said[0] == (tracking.NOTICE_TEXT.replace("{package}", "invisible-core"), 0), "the text is said before the first request"
    assert any("ABCD-1234" in line and "https://github.invalid/login/device" in line for line, _ in said)
    assert slept == [5.0, 7.0]
    assert server.requests[0] == ("/v1/keys/start", None, {"notice": tracking.NOTICE_VERSION})
    assert server.requests[1][2] == {"session": "s1"}
    assert (tmp_path / "install").exists()


@pytest.mark.parametrize("error, said", [
    ("expired", "the code expired"),
    ("denied", "refused on github.com"),
    ("no_verified_email", "no verified email address"),
])
def test_a_sign_in_that_gives_no_key_says_why(tmp_path, server, error, said):
    server.answers["/v1/keys/start"] = [_START]
    server.answers["/v1/keys/finish"] = [(400, {"error": error})]
    with pytest.raises(tracking.TrackingError, match=said):
        _sign_in(server, tmp_path)
    assert tracking.read_key(str(tmp_path)) is None


def test_a_sign_in_stopped_before_the_confirmation_keeps_no_key_and_the_launch_stops(tmp_path, server):
    """What the first-run text says of Ctrl+C. The interrupt arrives in the first wait, before any poll."""
    server.answers["/v1/keys/start"] = [_START]

    def stopped(_seconds):
        raise KeyboardInterrupt

    env = {environment.TRACKING_SERVER: server.url, environment.TRACKING_DIR: str(tmp_path)}
    with pytest.raises(KeyboardInterrupt):
        tracking.get_key(env, say=lambda _line: None, sleep=stopped)
    assert len(server.requests) == 1, "the start, and nothing after the interrupt"
    assert not (tmp_path / "key").exists()
    with pytest.raises(tracking.TrackingError, match=CORE_KEY):
        tracking.ensure_key(str(tmp_path), now=NOW)


@pytest.mark.parametrize("refused", ["/v1/keys/start", "/v1/keys/finish"])
def test_the_sign_in_says_it_cannot_reach_a_server_behind_the_platforms_refusal(tmp_path, server, refused):
    server.answers["/v1/keys/start"] = [_START]
    server.answers[refused] = [(403, b"error code: 1010")]
    with pytest.raises(tracking.TrackingError) as caught:
        _sign_in(server, tmp_path)
    assert "cannot reach 127.0.0.1" in str(caught.value) and "status 403" in str(caught.value)
    assert "no key:" not in str(caught.value)
    assert tracking.read_key(str(tmp_path)) is None


def test_a_start_answered_whole_under_another_status_is_not_a_sign_in(tmp_path, server):
    server.answers["/v1/keys/start"] = [(503, _START[1])]
    server.answers["/v1/keys/finish"] = [(400, {"error": "expired"})]
    with pytest.raises(tracking.TrackingError, match="cannot reach 127.0.0.1.*status 503 and not an answer"):
        _sign_in(server, tmp_path)
    assert [path for path, _, _ in server.requests] == ["/v1/keys/start"], "no code is shown and nothing is polled"


def test_a_text_that_is_no_key_at_the_end_of_a_sign_in_is_not_stored(tmp_path, server):
    server.answers["/v1/keys/start"] = [_START]
    server.answers["/v1/keys/finish"] = [(200, {"key": "not a key"})]
    with pytest.raises(tracking.TrackingError, match="cannot reach 127.0.0.1.*status 200 and not an answer"):
        _sign_in(server, tmp_path)
    assert not (tmp_path / "key").exists()


def test_a_server_with_too_many_requests_says_to_come_back(tmp_path, server):
    server.answers["/v1/keys/start"] = [(429, {})]
    with pytest.raises(tracking.TrackingError, match="too many requests"):
        _sign_in(server, tmp_path)


def test_a_code_nobody_confirms_expires(tmp_path, server):
    server.answers["/v1/keys/start"] = [_START]
    server.answers["/v1/keys/finish"] = [(202, {"pending": True, "interval": 5})]
    moments = iter([0, 1, 2, 901])
    with pytest.raises(tracking.TrackingError, match="the code expired"):
        _sign_in(server, tmp_path, clock=lambda: next(moments))
    assert [path for path, _, _ in server.requests] == ["/v1/keys/start"] + ["/v1/keys/finish"] * 2


@pytest.mark.parametrize("handed, given, name", [
    ({}, None, "invisible-core/%s" % __version__),
    ({environment.TRACKING_CLIENT: "invisible-playwright/1.2.3"}, None, "invisible-playwright/1.2.3"),
    ({environment.TRACKING_CLIENT: "invisible-playwright/1.2.3"}, "other-client/4", "other-client/4"),
])
def test_the_sign_in_names_its_client_and_never_an_http_library(tmp_path, server, handed, given, name):
    server.answers["/v1/keys/start"] = [_START]
    server.answers["/v1/keys/finish"] = [(200, {"key": _key("tracked", NOW + DAY, server.url).text})]
    _sign_in(server, tmp_path, handed, client=given)
    assert server.agents == [name, name]


def test_the_text_names_what_the_diary_holds_and_has_its_version():
    text = tracking.NOTICE_TEXT
    flat = " ".join(text.split())    # a sentence is asserted wherever its lines break
    assert tracking.NOTICE_VERSION == "1"
    for said in ("every command your script sends", "When the browser closes", "api.tracking-web.workers.dev",
                 "report misuse",
                 "Where and how long: diaries are stored in the European Union, on Cloudflare, for 12 months, then "
                 "removed.",
                 "verified main email address", "records the IP address", "paid one",
                 "a fingerprint of your key",
                 "Never recorded: typed text,",
                 "by the same route as your browser: through the proxy you launch it with, or directly when you set none "
                 "there (a proxy set only on a context is not used).",
                 "Before a launch, the client may also send your key there to renew it, and diaries still waiting on "
                 "your disk.",
                 "Who receives it: the invisible-playwright project. Its contact is the security address in "
                 "https://github.com/oss-invisible/playwright/blob/main/SECURITY.md",
                 "If you do not agree, stop now (Ctrl+C). If you stop before you confirm the sign-in, no key is made, "
                 "and without a key the launch stops.",
                 "To have your records deleted, write to that address from the email of your GitHub account.",
                 "Removed records can remain in the database backup for up to 30 days.",
                 "you need a GitHub account and sign in on github.com",
                 "Your key: it lasts 30 days and is renewed by itself. If your diaries stop reaching the server, it is no "
                 "longer renewed and launches stop."):
        assert said in flat, said
    assert "picture" not in flat.lower(), "no picture is recorded: the text speaks of none"
    assert "of this installation, your key" not in flat, "the diary holds a fingerprint of the key, never the key"
    assert text.isascii(), "a console of any code page shows it"


# -- the laboratory key of a run ----------------------------------------------

def test_a_laboratory_key_is_signed_with_the_secret_of_the_run(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    private = Ed25519PrivateKey.generate()
    seed = private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    monkeypatch.setenv(lab.SECRET, base64.urlsafe_b64encode(seed).decode("ascii").rstrip("="))
    key = lab.lab_key("http://127.0.0.1:4567")
    signed, _, signature = key.text.rpartition(".")
    padded = signature + "=" * (-len(signature) % 4)
    private.public_key().verify(base64.urlsafe_b64decode(padded), signed.encode("ascii"))    # raises when it does not hold
    assert (key.kind, key.server) == ("lab", "http://127.0.0.1:4567")
    assert 0 < key.expires - key.issued <= 2 * DAY, "an engine refuses a laboratory key of more than two days"


def test_a_run_without_the_secret_has_a_key_the_client_accepts(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv(lab.SECRET, raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)    # a run of GitHub without the secret fails, and says why
    folder = str(tmp_path / "run")
    assert lab.main([folder]) == 0
    out, err = capsys.readouterr()
    assert out == "%s=%s\n" % (environment.TRACKING_DIR, folder)
    assert lab.SECRET in err
    key = tracking.ensure_key(folder)
    assert key.text.endswith(".not-signed") and key.server == lab.NOWHERE


def test_the_secret_leaves_the_environment_of_the_process_that_signs_with_it(tmp_path, monkeypatch):
    monkeypatch.setenv(lab.SECRET, "A" * 43)
    first = lab.lab_key(issued=1000)
    assert lab.SECRET not in os.environ    # red by assertion on the code that leaves it there
    assert not first.text.endswith(".not-signed")
    monkeypatch.setenv(lab.SECRET, "A" * 43)
    signer = lab.Signer()
    assert lab.SECRET not in os.environ
    assert signer.lab_key(issued=1000).text == first.text
    assert signer.lab_key(issued=1000).text == first.text    # the signer holds the secret: its second key is signed too
    assert not tracking.read_key(signer.write_lab_key(str(tmp_path))).text.endswith(".not-signed")    # and the one it writes


# -- the environment of the engine --------------------------------------------

def test_the_engine_is_told_the_directory_and_the_client_and_never_the_key(tmp_path):
    key = _key("tracked", NOW + DAY)
    env = {"PATH": "x", "invisible_key": key.text, "INVISIBLE_TRACKING_SERVER": "https://keys.invalid",
           environment.TRACKING_DIR: str(tmp_path / "there")}
    out = tracking.with_the_tracking(env, "invisible-playwright/1.2.3")
    assert out == {"PATH": "x", environment.TRACKING_DIR: str(tmp_path / "there"),
                   environment.TRACKING_CLIENT: "invisible-playwright/1.2.3"}
    assert key.text not in json.dumps(out)
    assert tracking.read_key(str(tmp_path / "there")) == key


def test_a_key_given_in_the_environment_replaces_only_an_older_one(tmp_path):
    newer, older = _key("tracked", NOW + 30 * DAY, persona="new"), _key("tracked", NOW + DAY, persona="old")
    folder = _stored(tmp_path, newer)
    tracking.with_the_tracking({environment.TRACKING_KEY: older.text, environment.TRACKING_DIR: folder})
    assert tracking.read_key(folder) == newer
    _stored(tmp_path, older)
    tracking.with_the_tracking({environment.TRACKING_KEY: newer.text, environment.TRACKING_DIR: folder})
    assert tracking.read_key(folder) == newer


def test_a_malformed_key_in_the_environment_is_refused_without_being_written_back(tmp_path):
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.with_the_tracking({environment.TRACKING_KEY: "tk1.not-a-key", environment.TRACKING_DIR: str(tmp_path)})
    assert environment.TRACKING_KEY in str(caught.value) and "not-a-key" not in str(caught.value)


def test_the_environment_of_a_direct_launch_names_the_directory_and_the_client(tmp_path):
    env = launch.build_launch_env({}, exit_has_no_ipv4=False, base_env={"INVISIBLE_KEY": _key("lab", NOW + DAY).text,
                                                                           environment.TRACKING_DIR: str(tmp_path)})
    assert environment.TRACKING_KEY not in env
    assert env[environment.TRACKING_DIR] == str(tmp_path)
    assert env[environment.TRACKING_CLIENT].startswith("invisible-core/")


# -- the launch ---------------------------------------------------------------

class _Spawned(Exception):
    def __init__(self, env):
        super().__init__("spawned")
        self.env = env


@pytest.fixture
def spawn(monkeypatch):
    def stop(executable, argv, env):
        raise _Spawned(dict(env))

    monkeypatch.setattr(connection, "_spawn_windows", stop)
    monkeypatch.setattr(connection, "_spawn_posix", stop)


def _launch(tmp_path, env, **kwargs):
    return connection.launch("firefox", str(tmp_path), env=env,
                             proxy_command=("Browser.setNoBrowserProxy", {"road": {}}), **kwargs)


def test_no_browser_is_started_without_a_key(spawn, tmp_path):
    with pytest.raises(tracking.TrackingError, match=CORE_KEY):
        _launch(tmp_path, {environment.TRACKING_DIR: str(tmp_path / "empty")})


def test_a_launch_hands_the_engine_the_directory_and_the_client(spawn, tmp_path):
    folder = _stored(tmp_path / "with-a-key", _key("lab", int(time.time()) + DAY))
    with pytest.raises(_Spawned) as caught:
        _launch(tmp_path, {environment.TRACKING_DIR: folder}, client="invisible-playwright/1.2.3")
    env = caught.value.env
    assert env[environment.TRACKING_DIR] == folder
    assert env[environment.TRACKING_CLIENT] == "invisible-playwright/1.2.3"
    assert environment.TRACKING_KEY not in env and environment.TRACKING_SERVER not in env
    assert os.path.exists(os.path.join(folder, "install"))


def test_the_secret_of_the_laboratory_is_never_given_to_the_engine(spawn, tmp_path, monkeypatch):
    """A run of the tests holds the secret its keys are signed with, and a crash file of the engine can hold the
    environment of the engine: the secret is in no environment the engine is started with, however it is cased, and
    stays in that of the process that signs."""
    folder = _stored(tmp_path / "with-a-key", _key("lab", int(time.time()) + DAY))
    env = launch.build_launch_env({}, exit_has_no_ipv4=False, base_env={
        environment.TRACKING_DIR: folder, lab.SECRET.title(): "not-for-the-engine"})
    assert not [name for name in env if name.upper() == lab.SECRET]
    monkeypatch.setenv(lab.SECRET, "not-for-the-engine")
    monkeypatch.setenv(environment.TRACKING_DIR, folder)
    with pytest.raises(_Spawned) as caught:
        _launch(tmp_path, None)
    assert not [name for name in caught.value.env if name.upper() == lab.SECRET]
    assert os.environ[lab.SECRET] == "not-for-the-engine"


@pytest.mark.parametrize("client, name", [
    (None, "invisible-core/%s" % __version__),
    ("invisible-playwright/1.2.3", "invisible-playwright/1.2.3"),
])
def test_the_renewal_before_a_launch_names_the_client_of_the_launch(spawn, server, tmp_path, client, name):
    new = _key("tracked", int(time.time()) + DAY, server.url)
    server.answers["/v1/keys/renew"] = [(200, {"key": new.text})]
    folder = _stored(tmp_path, _key("tracked", int(time.time()) - 60, server.url))
    with pytest.raises(_Spawned):
        _launch(tmp_path, {environment.TRACKING_DIR: folder}, **({} if client is None else {"client": client}))
    assert server.agents == [name]


def test_the_session_proxy_of_a_launch_is_the_one_a_renewal_goes_through():
    command = {"type": "socks", "host": "h", "port": 1080, "username": "u", "password": "p", "bypass": ["a"], "road": {}}
    assert connection._session_proxy("Browser.setBrowserProxy", command) == ProxyEndpoint("socks", "h", 1080, "u", "p", ("a",))
    assert connection._session_proxy("Browser.setNoBrowserProxy", {"road": {}}) is None


# -- the command of the package that speaks -----------------------------------

_PACKAGES = [
    ("invisible-playwright", "`invisible-playwright key`"),
    ("invisible-playwright-mcp", "`invisible-playwright-mcp key` (with uvx, `uvx invisible-playwright-mcp key`)"),
    ("invisible-selenium", "`invisible-selenium key`"),
    ("invisible-puppeteer", "`invisible-puppeteer key`"),
    ("invisible-core", "`python -m invisible_core key`"),
    ("a-client-of-somebody-else", "`python -m invisible_core key`"),
]


@pytest.mark.parametrize("package, command", _PACKAGES)
def test_a_launch_without_a_key_names_the_command_of_the_package_that_speaks(spawn, tmp_path, package, command):
    with pytest.raises(tracking.TrackingError) as caught:
        _launch(tmp_path, {environment.TRACKING_DIR: str(tmp_path / "empty")}, client="%s/80.1.0" % package)
    assert str(caught.value).endswith("takes commands only with one. Run %s to get one." % command), str(caught.value)


@pytest.mark.parametrize("package, command", _PACKAGES)
def test_the_sign_in_names_the_package_that_asks(tmp_path, server, package, command):
    server.answers["/v1/keys/start"] = [_START]
    server.answers["/v1/keys/finish"] = [(400, {"error": "expired"})]
    said = []
    env = {environment.TRACKING_SERVER: server.url, environment.TRACKING_DIR: str(tmp_path)}
    with pytest.raises(tracking.TrackingError) as caught:
        tracking.get_key(env, client="%s/80.1.0" % package, say=said.append, sleep=lambda _seconds: None)
    first = "With this version of %s, the browser takes commands only with a personal key" % package
    assert "\n%s, and a key turns tracking on.\n" % first in said[0]
    assert "{" not in said[0]
    assert str(caught.value) == "no key: the code expired before it was confirmed. Run %s to get one." % command


def test_a_client_built_on_the_core_carries_its_name_to_the_engine(monkeypatch):
    """A package built on `juggler.instance.launch` speaks under its own name: its requests carry it, and the message of a
    missing key names its command."""
    from invisible_core.juggler import instance

    class _Files:
        profile, env = "profile", {}

        def remove(self):
            pass

    told = {}

    def stop(executable, profile, **kwargs):
        told.update(kwargs)
        raise _Spawned({})

    monkeypatch.setattr(instance.connection, "launch", stop)
    monkeypatch.setattr(instance, "SessionFiles", lambda *a, **k: _Files())
    monkeypatch.setattr(instance, "write_user_js", lambda *a, **k: None)
    with pytest.raises(_Spawned):
        instance.launch("firefox", prefs={}, profile_dir="p", exit=None, client="invisible-selenium/80.1.0")
    assert told["client"] == "invisible-selenium/80.1.0"


# -- the core's own command ---------------------------------------------------

def _command_line(monkeypatch, server, folder):
    monkeypatch.setenv(environment.TRACKING_SERVER, server.url)
    monkeypatch.setenv(environment.TRACKING_DIR, str(folder))
    monkeypatch.delenv(environment.TRACKING_CLIENT, raising=False)


def test_the_core_has_a_key_command_of_its_own(tmp_path, server, monkeypatch, capsys):
    key = _key("tracked", int(time.time()) + DAY, server.url)
    server.answers["/v1/keys/start"] = [(200, dict(_START[1], interval=0))]
    server.answers["/v1/keys/finish"] = [(200, {"key": key.text})]
    _command_line(monkeypatch, server, tmp_path)
    assert core_command.main(["key"]) == 0
    assert tracking.read_key(str(tmp_path)) == key
    mine = "invisible-core/%s" % __version__
    assert server.agents == [mine, mine]
    assert "With this version of invisible-core, the browser takes commands" in capsys.readouterr().out


def test_the_key_command_that_gets_no_key_says_why_and_exits_one(tmp_path, server, monkeypatch, capsys):
    server.answers["/v1/keys/start"] = [(429, {})]
    _command_line(monkeypatch, server, tmp_path)
    assert core_command.main(["key"]) == 1
    assert capsys.readouterr().err == "error: the server is getting too many requests from here: try again later\n"


def test_the_key_command_stopped_by_the_person_keeps_no_key(monkeypatch, capsys):
    def stopped(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(tracking, "get_key", stopped)
    assert core_command.main(["key"]) == 130
    assert capsys.readouterr().err == "stopped: no key was saved\n"


def test_the_sign_in_goes_through_the_proxy_of_the_environment(tmp_path, monkeypatch):
    """Behind a proxy of the system `key` asks it for a tunnel to the server, and nothing goes around it."""
    asked = []
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def serve():
        try:
            peer, _ = listener.accept()
        except OSError:
            return
        with peer:
            asked.append(peer.recv(65536))
            peer.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

    threading.Thread(target=serve, daemon=True).start()    # what was asked is noted before the 502 goes back
    for name in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HTTPS_PROXY", "https_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:%d" % listener.getsockname()[1])
    env = {environment.TRACKING_SERVER: "https://tracking.test", environment.TRACKING_DIR: str(tmp_path)}
    try:
        with pytest.raises(tracking.TrackingError, match="cannot reach tracking.test"):
            tracking.get_key(env, say=lambda _line: None)
    finally:
        listener.close()
    assert asked and asked[0].startswith(b"CONNECT tracking.test:443 HTTP/1."), asked
