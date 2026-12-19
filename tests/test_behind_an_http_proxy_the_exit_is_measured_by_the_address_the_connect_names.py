"""Behind an HTTP or HTTPS proxy the exit is measured by ADDRESS and by NAME, and a proxy that tunnels to none of the echoes leaves the exit unmeasured.

THE FACT (engine 74, commit ``d1ec171b4c`` of the engine, read with ``git show``): behind an HTTP or HTTPS proxy the browser resolves a
name by DoH through the proxy and the CONNECT names the address it got, not the name (``netwerk/protocol/http/StealthConnectTarget.cpp``:
``StealthConnectTargetPending`` waits for the lookup, ``OnLookupComplete`` takes the first address with ``GetNextAddrAsString``;
``nsHttpConnection.cpp:2069``, ``Http2StreamTunnel.cpp:312`` and ``Http3StreamTunnel.cpp:588`` write it; an IPv6 authority is between
brackets, ``StealthConnectTarget.cpp:57-68``). The core measures the exit by every form the road allows (``_geo._probes_of``): the proxy is
sent ``CONNECT 1.1.1.1:443`` and ``CONNECT [2606:4700:4700::1111]:443`` (by address), ``CONNECT name:443`` (by name), and the twin of each on
port 80.

A proxy that answers a refusal to the CONNECT of every probe, by address and by name, opens no tunnel to the echoes of the measurement, and
a proxy that lets through only an allowlist of sites answers every echo that way: the exit stays unmeasured and the error is kept as
``seen_error`` of the class ``proxy_rejected``. A zone written goes on (the retail Firefox starts behind such a proxy); the zone ``auto``,
which needs the address of the exit, is refused with that error. A proxy that refuses one family only leaves that family absent, as the
browser would see it. The proxy here is a fake on loopback (port 0, shut down at the end of each test) that records every request
target it is sent; no name reaches a resolver and no real address is asked.

The names of the code under test are read inside the tests: the file is collected on the code before the change too, where every
test is red by an assertion.
"""
from __future__ import annotations

import ipaddress
import socketserver
import threading
from urllib.parse import urlsplit

import pytest
import requests

from _exit_support import EXIT6
from invisible_core import _geo, _udp_exit
from invisible_core._exit import UNMEASURED

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]

_REAL_HTTP_GET = _geo._http_get   # before the autouse fixture of conftest.py refuses it

EXIT4 = "203.0.113.7"
SECRET = "secret-pass"
#: A plain-HTTP echo at a documentation address: through an HTTP proxy it is a GET of an absolute URI (no CONNECT), so a fake proxy can
#: answer it, where an ``https://`` echo is a CONNECT to an address the fake does not terminate.
PLAIN4 = "http://203.0.113.50/cdn-cgi/trace"
PLAIN6 = "http://[3fff::50]/cdn-cgi/trace"
TRACE4 = "fl=1\nip=" + EXIT4 + "\nts=0\n"
TRACE6 = "fl=1\nip=" + EXIT6 + "\nts=0\n"


def _reply(status: str, body: str = "") -> bytes:
    data = body.encode()
    return ("HTTP/1.1 %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % (status, len(data))).encode() + data


class _Proxy(socketserver.ThreadingTCPServer):
    """An HTTP proxy that records the target of every request it is sent: ``connects`` holds the authority of every CONNECT
    (``1.1.1.1:443``, ``[2606:4700:4700::1111]:443``, ``api64.ipify.org:443``), ``gets`` the absolute URL of every plain request.

    ``on_connect(authority)`` returns the bytes to answer a CONNECT, or ``None`` to close the connection with no answer (a tunnel that
    is opened and dropped); ``on_get(url)`` returns the body that answers a plain request."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, on_connect, on_get=lambda url: ""):
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                data = b""
                while b"\r\n\r\n" not in data:
                    chunk = self.request.recv(4096)
                    if not chunk:
                        return
                    data += chunk
                method, target, _ = data.split(b"\r\n", 1)[0].decode().split(" ", 2)
                with outer.lock:
                    (outer.connects if method == "CONNECT" else outer.gets).append(target)
                if method == "CONNECT":
                    answer = outer.on_connect(target)
                    if answer is not None:
                        self.request.sendall(answer)
                else:
                    self.request.sendall(_reply("200 OK", outer.on_get(target)))

        super().__init__(("127.0.0.1", 0), Handler)
        self.on_connect, self.on_get = on_connect, on_get
        self.lock = threading.Lock()
        self.connects, self.gets = [], []
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()

    @property
    def server(self) -> str:
        return "http://127.0.0.1:%d" % self.server_address[1]

    @property
    def proxy(self) -> dict:
        return {"server": self.server, "username": "user", "password": SECRET}

    def close(self):
        self.shutdown()
        self.server_close()
        self._thread.join()


@pytest.fixture
def real_road(monkeypatch):
    """The real ``_geo._http_get`` over loopback, with no proxy of the host in between."""
    monkeypatch.setattr(_geo, "_http_get", _REAL_HTTP_GET)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")


@pytest.fixture
def proxy_of(real_road):
    """Makes a fake proxy and shuts it down at the end of the test."""
    made = []

    def make(*args, **kw):
        made.append(_Proxy(*args, **kw))
        return made[-1]

    yield make
    for proxy in made:
        proxy.close()


def _refuse_every_connect(authority: str) -> bytes:
    return _reply("403 Forbidden")


def _the_literals_of_the_table():
    """The authority of every echo by address of the table, as a CONNECT writes it."""
    found = []
    for urls in _geo._LITERAL_ECHOES.values():
        for url in urls:
            parts = urlsplit(url)
            found.append("%s:%d" % (parts.netloc, parts.port or 443))
    return found


def _the_names_of_the_table():
    """The authority of every echo by name of the table, as a CONNECT writes it."""
    return ["%s:%d" % (urlsplit(url).netloc, urlsplit(url).port or 443) for urls in _geo._NAME_ECHOES.values() for url in urls]


def _is_an_address(authority: str) -> bool:
    host = authority.rpartition(":")[0]
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return not authority.startswith("[") or host.endswith("]")


def _measure(proxy: dict):
    return _geo.measure_exit(proxy, _udp_exit.stun_servers(None))


def _launch(proxy: dict, timezone: str):
    """``(error, geo)`` of ``prepare_session_geo`` behind ``proxy``: the refusal it raises, or what it returns."""
    from invisible_core import prepare_session_geo
    try:
        return None, prepare_session_geo(timezone, proxy, "it-IT")
    except _geo.GeoTimezoneError as exc:
        return exc, None


# --- (a) the proxy is sent addresses, never a name -------------------------------------------------------------------


def test_behind_an_http_proxy_the_exit_is_measured_by_address_and_by_name_and_each_probe_is_sent_once(proxy_of):
    """CHANGED (was ``..._by_literal_and_no_name_is_sent_to_the_proxy``: ``targets == the literals``, so no name): the road is probed by
    form, so the proxy is sent the CONNECT of every echo by address AND of every echo by name, on 443, once each, and the twin of each on
    port 80. The fake opens the tunnel and drops it, so the echoes fail after the CONNECT: what is asserted is what the proxy was sent."""
    proxy = proxy_of(lambda authority: None)
    _measure(proxy.proxy)
    targets = sorted(t for t in proxy.connects if t.endswith(":443"))
    assert "1.1.1.1:443" in targets and "[2606:4700:4700::1111]:443" in targets, "the proxy was sent %r" % targets
    assert targets == sorted(_the_literals_of_the_table() + _the_names_of_the_table()), "the CONNECTs on 443 were %r" % targets
    assert sorted(t for t in targets if _is_an_address(t)) == sorted(_the_literals_of_the_table()), "the addresses were sent as addresses"
    twins = sorted(t for t in proxy.connects if t.endswith(":80"))
    assert len(twins) == len(targets), "one twin on port 80 for each probe: %r" % twins
    assert not proxy.gets, "a plain request reached the proxy: %r" % proxy.gets


def test_an_https_proxy_scheme_is_asked_for_the_same_literals():
    """The row of ``https`` is the row of ``http``: only the scheme to the proxy differs, never what the proxy is sent."""
    from invisible_core import _proxy
    http, https = _proxy.ROADS["http"], _proxy.ROADS["https"]
    assert (http.address_families, http.name_families, http.udp_relay) == ((4, 6), (4, 6), False)
    assert (https.address_families, https.name_families, https.udp_relay) == ((4, 6), (4, 6), False)
    assert (http.scheme, https.scheme) == ("http", "https")
    assert (http.name_scheme, https.name_scheme) == ("http", "https"), "the proxy is sent the name by the same scheme"


# --- (b) a proxy that opens no tunnel to any echo: a zone written goes on, the zone auto is refused ---------------------


def test_a_proxy_that_answers_403_to_every_connect_lets_a_zone_written_go_on_with_the_exit_unmeasured(proxy_of):
    """CHANGED (was ``test_a_proxy_that_answers_403_to_every_connect_refuses_the_launch_whatever_the_zone``, parametrized over ``Europe/Rome``
    and ``auto``: ``error.kind == "proxy_rejected"`` for both): a proxy that answers every echo without opening the tunnel says only that it
    opens none to OUR echoes. A proxy that lets through an allowlist of sites answers that way and carries the sites of its user, and the
    retail Firefox starts behind it, so the launch with a zone written goes on (the fourth question of ``CLAUDE.md``: where the retail starts,
    ours starts; the refusal of a zone written was born with no census of the proxies it excludes, ``f4117b0``, 2026-12-10). The exit is
    not measured, and the error is kept for the report."""
    proxy = proxy_of(_refuse_every_connect)
    error, geo = _launch(proxy.proxy, "Europe/Rome")
    assert error is None, "the launch with a zone written was refused behind a proxy that opens no tunnel to the echoes: %s" % error
    assert geo.timezone == "Europe/Rome", "the zone of the session is the one written: %r" % geo.timezone
    exit = geo.exit
    assert exit.seen is None and (exit.v4, exit.v6) == (None, None), "an exit was seen where every tunnel was refused: %r" % (exit,)
    assert (exit.forms.name, exit.forms.address, exit.forms.port_80) == (UNMEASURED,) * 3, "the forms were %r" % (exit.forms,)
    assert exit.seen_error is not None and exit.seen_error.kind == "proxy_rejected", "the report lost the error: %r" % exit.seen_error


def test_a_proxy_that_answers_403_to_every_connect_refuses_the_zone_auto_and_says_to_give_the_zone(proxy_of):
    """CHANGED (was ``test_a_proxy_that_answers_403_to_every_connect_refuses_the_launch_whatever_the_zone``, the case ``auto`` of it): the
    zone ``auto`` needs the address of the exit, which is not measured, so it is still refused with ``proxy_rejected``; the message now also
    says that an explicit zone goes on."""
    proxy = proxy_of(_refuse_every_connect)
    error, geo = _launch(proxy.proxy, "auto")
    assert error is not None, "the zone auto went on behind a proxy that opens no tunnel to the echoes: %r" % (geo,)
    assert error.kind == "proxy_rejected", "the launch was refused as %r: %s" % (error.kind, error)
    assert "give an explicit IANA zone" in str(error), "the way out is not said: %r" % str(error)


def test_the_refusal_names_the_proxy_the_destinations_and_the_status_and_what_to_do_and_no_credentials(proxy_of):
    """CHANGED (was ``..._names_the_proxy_the_address_and_the_status_the_reason_and_what_to_do...``: the class ``connect_address_refused``
    and its text about DoH and IP addresses are gone): the refusal says the proxy refuses a tunnel to every destination asked, names and
    addresses, with the codes it answered and the advice of the class ``proxy_rejected``.
    CHANGED (was asked with the zone ``Europe/Rome``): a zone written is no longer refused, so the refusal whose message is read is the
    one of the zone ``auto``; every assertion on the message is the same."""
    proxy = proxy_of(_refuse_every_connect)
    error, _ = _launch(proxy.proxy, "auto")
    assert error is not None and error.kind == "proxy_rejected", "no refusal of this class was raised"
    message = str(error)
    assert proxy.server in message, message
    assert "1.1.1.1" in message and "[2606:4700:4700::1111]" in message, "an address probe is not named: %r" % message
    assert "names and addresses" in message, "what was refused is not said: %r" % message
    assert "403" in message, message
    assert _geo._remedy("proxy_rejected", True) in message, "what to do is not said: %r" % message
    assert SECRET not in message and "user:" not in message, "the credentials reached the message: %r" % message
    assert [a.kind for a in error.attempts] and {a.kind for a in error.attempts} == {"proxy_rejected"}


def test_behind_a_proxy_that_refuses_every_tunnel_the_name_is_asked_as_well_as_the_address(proxy_of):
    """CHANGED (was ``..._that_refuses_the_address_no_name_is_asked_instead``, which asserted every CONNECT was an address): the refusal
    of the launch is a road on which NO form got through, so the name is asked too, once, before the launch is refused.
    CHANGED (was asked with the zone ``Europe/Rome``): a zone written is no longer refused, so the launch that is refused is the one of the
    zone ``auto``; the probes asserted are the same."""
    proxy = proxy_of(_refuse_every_connect)
    error, _ = _launch(proxy.proxy, "auto")
    assert error is not None, "the launch was not refused"
    on_443 = [t for t in proxy.connects if t.endswith(":443")]
    assert [t for t in on_443 if _is_an_address(t)] and [t for t in on_443 if not _is_an_address(t)], (
        "both an address and a name must have been asked of the proxy: %r" % on_443)
    assert sorted(on_443) == sorted(_the_literals_of_the_table() + _the_names_of_the_table()), "each probe once: %r" % on_443
    assert not proxy.gets, proxy.gets


def test_the_zone_decides_what_is_made_of_the_refusal_of_the_exit_by_whoever_holds_a_proxy_and_a_direct_session_has_none(proxy_of):
    """CHANGED (was ``test_the_refusal_is_read_from_the_exit_by_whoever_holds_a_proxy_and_not_for_a_direct_session``: ``refusal_of(exit, True)``
    was the ``proxy_rejected`` error of the exit, whatever the zone): a context with a proxy of its own and a launch both decide with
    ``session_geo_of``, and ``refusal_of`` has no refusal behind a proxy (the proxy that opens no tunnel to the echoes may open one to the sites
    of its user, where the retail Firefox starts): the zone ``auto`` raises the error of the exit, a zone written goes on."""
    proxy = proxy_of(_refuse_every_connect)
    exit = _measure(proxy.proxy)
    assert exit.seen is None and (exit.v4, exit.v6) == (None, None)
    assert exit.seen_error.kind == "proxy_rejected"
    assert _geo.refusal_of(exit, True) is None, "a proxy that opens no tunnel to the echoes is no refusal of the launch"
    with pytest.raises(_geo.GeoTimezoneError) as refused:
        _geo.session_geo_of(exit, "auto", proxy.proxy, "it-IT")
    assert refused.value is exit.seen_error, "the zone auto did not raise the error of the exit"
    assert _geo.session_geo_of(exit, "Europe/Rome", proxy.proxy, "it-IT").timezone == "Europe/Rome"
    assert _geo.refusal_of(exit, False) is None, "a direct session has no proxy to refuse"


def test_a_407_is_the_credentials_and_not_a_refusal_of_the_launch(proxy_of):
    """The credentials (407) keep the class they had, and it is not the refusal of a proxy that tunnels to nothing."""
    proxy = proxy_of(lambda authority: _reply("407 Proxy Authentication Required"))
    exit = _measure(proxy.proxy)
    assert exit.seen is None
    assert exit.seen_error.kind == "proxy_auth"
    assert _geo.refusal_of(exit, True) is None


def test_a_502_to_every_probe_is_a_proxy_that_rejects_the_tunnel_and_follows_the_rule_of_every_such_proxy(proxy_of):
    """CHANGED (was ``test_only_a_4xx_other_than_407_is_the_refusal_of_an_address``, parametrized with 502: ``refusal_of(...) is None``):
    a road on which no probe got through and every one was answered ``proxy_rejected``, whatever the code (the code decides nothing, it is
    for the message), so a proxy that fails with a 502 to every destination is the same as one that answers 403.
    CHANGED again (was ``test_a_502_to_every_probe_is_a_proxy_that_rejects_the_tunnel_and_the_launch_is_refused``: ``refusal_of(exit, True) is
    exit.seen_error``): the rule of every such proxy is the one of the 403: the zone ``auto`` is refused, a zone written goes on with the exit
    unmeasured (the retail Firefox starts behind a proxy that opens no tunnel to the echoes but opens one to the sites of its user)."""
    proxy = proxy_of(lambda authority: _reply("502 Bad Gateway"))
    exit = _measure(proxy.proxy)
    assert exit.seen is None
    assert exit.seen_error.kind == "proxy_rejected"
    assert _geo.refusal_of(exit, True) is None
    refused, _ = _launch(proxy.proxy, "auto")
    assert refused is not None and refused.kind == "proxy_rejected", "the zone auto was not refused as proxy_rejected: %r" % refused
    error, geo = _launch(proxy.proxy, "Europe/Rome")
    assert error is None and geo.exit.seen is None, "the launch with a zone written did not go on: %r" % error


# --- (c) a family that is refused is absent, and the launch goes on ---------------------------------------------------


def test_a_proxy_that_refuses_only_the_ipv6_address_gives_an_exit_with_no_ipv6_and_the_launch_goes_on(proxy_of, monkeypatch):
    """The IPv4 echo is plain HTTP here (a GET of an absolute URI the fake answers); the IPv6 echo is the one of the table, whose
    CONNECT to ``[2606:4700:4700::1111]:443`` the proxy refuses with a 403."""
    monkeypatch.setattr(_geo, "_LITERAL_ECHOES", {"v4": (PLAIN4,), "v6": (_geo._LITERAL_ECHOES["v6"][0],)})
    proxy = proxy_of(lambda authority: _reply("403 Forbidden") if authority.startswith("[") else None,
                     lambda url: TRACE4)
    exit = _measure(proxy.proxy)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT4, EXIT4, None), "the exit was (seen, v4, v6) = %r" % ((exit.seen, exit.v4, exit.v6),)
    assert exit.seen_error is None and _geo.refusal_of(exit, True) is None
    error, geo = _launch(proxy.proxy, "Europe/Rome")
    assert error is None and geo.exit.v6 is None and geo.exit.v4 == EXIT4, "the launch did not go on: %r" % error


def test_a_proxy_that_refuses_only_the_ipv4_address_gives_an_exit_with_no_ipv4_and_the_launch_goes_on(proxy_of, monkeypatch):
    monkeypatch.setattr(_geo, "_LITERAL_ECHOES", {"v4": (_geo._LITERAL_ECHOES["v4"][0],), "v6": (PLAIN6,)})
    proxy = proxy_of(lambda authority: _reply("403 Forbidden") if not authority.startswith("[") else None,
                     lambda url: TRACE6)
    exit = _measure(proxy.proxy)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT6, None, EXIT6), "the exit was (seen, v4, v6) = %r" % ((exit.seen, exit.v4, exit.v6),)
    assert exit.seen_error is None and _geo.refusal_of(exit, True) is None
    error, geo = _launch(proxy.proxy, "Europe/Rome")
    assert error is None and geo.exit.v4 is None and geo.exit.v6 == EXIT6, "the launch did not go on: %r" % error


# --- the table, and the two copies of the name of the class -----------------------------------------------------------


def test_the_class_of_a_refusal_of_an_address_is_gone_and_the_refusal_is_the_one_class_of_the_proxy():
    """CHANGED (was ``..._the_refusal_has_one_name_and_a_remedy_of_its_own``, which held ``connect_address_refused``): a proxy that
    refuses only the address is measured by name and refused by no one; the one refusal of a proxy is ``proxy_rejected``."""
    assert not hasattr(_geo, "_ADDRESS_REFUSED") and "connect_address_refused" not in _geo._REMEDY
    proxied, direct = _geo._REMEDY["proxy_rejected"]
    assert proxied != direct


def test_the_literals_of_the_table_are_the_ones_the_proxy_is_sent():
    """CHANGED (was four: the third IPv4 address, ``162.159.36.1``, is a probe of the road like the two before it)."""
    assert _the_literals_of_the_table() == ["1.1.1.1:443", "1.0.0.1:443", "162.159.36.1:443",
                                            "[2606:4700:4700::1111]:443", "[2606:4700:4700::1001]:443"]


def test_the_requests_library_writes_an_ipv6_connect_between_brackets():
    """The fact the literal echo relies on, against a real socket: ``requests`` sends ``CONNECT [addr]:443`` as the engine 74 writes the
    authority of an IPv6 tunnel (``StealthConnectTarget.cpp:57-68``), so the proxy of a test and the proxy of a user read the same line."""
    seen = []
    server = _Proxy(lambda authority: seen.append(authority) or _reply("403 Forbidden"))
    try:
        with pytest.raises(requests.exceptions.RequestException):
            requests.get("https://[3fff::50]/cdn-cgi/trace", proxies={"https": server.server})
    finally:
        server.close()
    assert seen == ["[3fff::50]:443"]
