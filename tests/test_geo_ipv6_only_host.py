"""A direct session on a host that only has IPv6 is refused, with a reason.

The session declares the IPv6 of its exit (``v6=1`` when an IPv6-only echo answers), and the persona asks A records only for the
parts of the browser that follow the declaration of IPv4: on a host with IPv6 and NO IPv4 route there is no connectivity at all.
The core says so at launch instead of handing back a browser that loads nothing. The refusal is read from the one measured
fact, the exit: a direct session whose exit has ``v6`` and no ``v4`` (:func:`invisible_core._geo.refusal_of`).

The direct echoes are made on sockets of their own family: the IPv4-only echoes bound to ``0.0.0.0``, the IPv6-only ones to ``::``,
the dual-stack one to neither (the system chooses, as it does for a browser).

The family is forced on the request's own sockets and never on urllib3's global ``allowed_gai_family``. Most tests here stub
``_geo._http_get`` and read the family asked for; the last group opens real sockets on loopback, to prove that the binding
is what keeps a request on its family.
"""
from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
import urllib3.util.connection as u3conn

from _exit_support import EXIT6, echoes, seen_of
from invisible_core import _geo, _proxy, _udp_exit
from invisible_core._geo import GeoTimezoneError, prepare_session_geo

pytestmark = pytest.mark.unit

_REAL_HTTP_GET = _geo._http_get   # before the autouse fixture of conftest.py refuses it

HTTP = {"server": "http://gw.example:8080", "username": "u", "password": "p"}


def _v6_urls():
    """The IPv6-only echoes of the table, read when a test runs (the table is the one of the code under test)."""
    return set(_geo._NAME_ECHOES["v6"])


def _v4_urls():
    return set(_geo._NAME_ECHOES["v4"])


def _literal_v6_urls():
    """The IPv6 echoes asked by literal, which every road behind a proxy asks."""
    return set(_geo._LITERAL_ECHOES["v6"])


def _literals():
    return {url for urls in _geo._LITERAL_ECHOES.values() for url in urls}


REFUSAL = "an IPv6-only host without a proxy is not supported"


class _Resp:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def _install(monkeypatch, *, v4, v6):
    """Stub the echoes. ``v4`` and ``v6`` are the replies for the IPv4 and IPv6 echoes (the dual-stack echo answers as the IPv4
    one does): a string answers, an exception is raised. Records (url, family asked, proxies)."""
    calls = []

    def fake_get(url, **kw):
        calls.append((url, kw.get("family", socket.AF_UNSPEC), kw.get("proxies")))
        reply = v6 if url in _v6_urls() | _literal_v6_urls() else v4
        if isinstance(reply, BaseException):
            raise reply
        # a literal echo answers in the lines of the trace (`ip=`), a name echo with the address alone
        return _Resp("fl=1\nip=%s\nts=0\n" % reply if url in _literals() and reply.strip() else reply)

    monkeypatch.setattr(_geo, "_http_get", fake_get)
    return calls


def _down():
    return requests.exceptions.ConnectionError("Network is unreachable")


def _measure(proxy=None):
    return _geo.measure_exit(proxy, _udp_exit.stun_servers(None))


def test_each_direct_echo_is_made_over_its_own_family(monkeypatch):
    original = u3conn.allowed_gai_family
    calls = _install(monkeypatch, v4="203.0.113.7", v6=EXIT6)
    exit = _measure(None)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT6, "203.0.113.7", EXIT6), "a dual-stack exit is seen by its IPv6 address"
    families = {url: family for url, family, _ in calls}
    assert all(families[url] == socket.AF_INET6 for url in _v6_urls() if url in families)
    assert all(families[url] == socket.AF_INET for url in _v4_urls() if url in families)
    assert not [url for url in _geo._NAME_ECHOES["seen"] if url in families], "a direct session asks no dual-stack echo"
    assert set(families) <= _v4_urls() | _v6_urls(), "every echo of a direct session is bound to one family: %r" % sorted(families)
    assert u3conn.allowed_gai_family is original  # never touched


def test_the_global_family_is_not_touched_when_the_echo_raises(monkeypatch):
    original = u3conn.allowed_gai_family
    _install(monkeypatch, v4=_down(), v6=_down())
    with pytest.raises(GeoTimezoneError):
        seen_of(None)
    assert u3conn.allowed_gai_family is original


def test_ipv4_echo_down_and_ipv6_echo_up_is_refused(monkeypatch):
    _install(monkeypatch, v4=_down(), v6=EXIT6)
    with pytest.raises(GeoTimezoneError) as ei:
        prepare_session_geo("auto", None)
    assert ei.value.kind == "ipv6_only_no_proxy"
    msg = str(ei.value)
    assert REFUSAL in msg
    assert "proxy" in msg and "IPv4" in msg


def test_the_refusal_names_every_ipv4_echo_of_that_measurement_that_failed_and_asks_none_again(monkeypatch):
    """The message says what THIS measurement saw (the URL and the reason of each IPv4 echo that failed, as `_Attempt.line` writes
    them), and it is made from the exit: no echo is asked a second time to write it."""
    calls = _install(monkeypatch, v4=_down(), v6=EXIT6)
    with pytest.raises(GeoTimezoneError) as ei:
        prepare_session_geo("auto", None)
    message = str(ei.value)
    asked_over_ipv4 = [url for url, family, _ in calls if family == socket.AF_INET]
    assert sorted(asked_over_ipv4) == sorted(_v4_urls()), "the IPv4 echoes asked were %r" % asked_over_ipv4
    for url in _v4_urls():
        assert any(url in line and "connect_failed" in line for line in message.splitlines()), (
            "the refusal does not name the failed echo %s: %r" % (url, message))
    assert len(calls) == len(set(url for url, _, _ in calls)), "an echo was asked twice: %r" % [c[0] for c in calls]
    assert [a.url for a in ei.value.attempts] == asked_over_ipv4, "the attempts of the error are those of the measurement"
    assert "a browser session here uses IPv4" not in message


def test_the_refusal_says_that_the_machine_a_session_declares_has_an_ipv4_adapter(monkeypatch):
    """The true reason of the refusal (decision page-15), and the way out that exists."""
    _install(monkeypatch, v4=_down(), v6=EXIT6)
    with pytest.raises(GeoTimezoneError) as ei:
        prepare_session_geo("auto", None)
    message = str(ei.value)
    assert "always has an IPv4 adapter" in message and "Use a proxy" in message, message


_PROXY_OF_EACH_KIND = {
    "http": {"server": "http://gw.example:8080"},
    "https": {"server": "https://gw.example:8443"},
    "socks": {"server": "socks5://gw.example:1080"},
    "socks4": {"server": "socks4://gw.example:1080"},
}


def test_every_kind_of_proxy_of_the_table_has_a_proxy_here():
    assert set(_PROXY_OF_EACH_KIND) == set(_proxy.ROADS) - {None}, "a kind of proxy of the table has no case in this file"


@pytest.mark.parametrize("kind,v6", [("http", EXIT6), ("https", EXIT6), ("socks", EXIT6), ("socks4", None)])
def test_with_a_proxy_of_any_kind_an_exit_with_no_ipv4_is_never_refused(monkeypatch, kind, v6):
    """Through a proxy the exit is the proxy's: IPv6 and no IPv4 is a supported session, on every road of the table. SOCKS4 has no
    IPv6 literal at all, so its exit shows no IPv6 (and so is not the IPv6-only exit either): still no refusal."""
    echoes(monkeypatch, seen=EXIT6, v6=EXIT6)
    monkeypatch.setattr(_udp_exit, "start_measurement", lambda *a, **kw: None)
    geo = prepare_session_geo("Europe/Rome", _PROXY_OF_EACH_KIND[kind], "it-IT")
    assert geo.exit.v4 is None, "the exit of the test has no IPv4"
    assert geo.exit.v6 == v6, "the IPv6 of the exit on the road of %s was %r" % (kind, geo.exit.v6)


def test_a_direct_session_on_a_dual_stack_exit_is_not_refused(monkeypatch):
    _install(monkeypatch, v4="203.0.113.7", v6=EXIT6)
    geo = prepare_session_geo("Europe/Rome", None, "it-IT")
    assert (geo.exit.v4, geo.exit.v6) == ("203.0.113.7", EXIT6)


def test_the_refusal_is_read_from_the_exit(monkeypatch):
    _install(monkeypatch, v4=_down(), v6=EXIT6)
    exit = _measure(None)
    assert (exit.v4, exit.v6) == (None, EXIT6)
    assert _geo.refusal_of(exit, proxied=False).kind == "ipv6_only_no_proxy"
    assert _geo.refusal_of(exit, proxied=True) is None


def test_both_echoes_down_keeps_todays_failure(monkeypatch):
    _install(monkeypatch, v4=_down(), v6=_down())
    with pytest.raises(GeoTimezoneError) as ei:
        seen_of(None)
    assert ei.value.kind == "connect_failed"
    assert REFUSAL not in str(ei.value)


def test_a_bad_ipv4_answer_with_ipv6_up_is_an_exit_with_no_ipv4(monkeypatch):
    """The IPv4 echo CONNECTED and said something wrong while the IPv6-only echo answers: the exit has IPv6 and no IPv4, and
    the direct session is refused as the IPv6-only host it is (the rule is the exit's, not the kind of the failure of the IPv4
    echo: ``Exit`` carries no such kind)."""
    _install(monkeypatch, v4="<html>captive portal</html>", v6=EXIT6)
    with pytest.raises(GeoTimezoneError) as ei:
        prepare_session_geo("auto", None)
    assert ei.value.kind == "ipv6_only_no_proxy"


@pytest.mark.parametrize("answer", ["203.0.113.9", "not an address", "", "2001:db8::1"])
def test_an_ipv6_echo_that_does_not_answer_with_an_ipv6_address_the_engine_accepts_proves_nothing(
        monkeypatch, answer):
    _install(monkeypatch, v4=_down(), v6=answer)
    with pytest.raises(GeoTimezoneError) as ei:
        seen_of(None)
    # No address is seen, and the error carries the attempts of both families: the IPv4 echoes could not connect and the IPv6 one
    # answered something that is no IPv6 exit. Not the refusal of an IPv6-only host.
    assert ei.value.kind == "mixed", ei.value.kind
    assert "connect_failed" in {a.kind for a in ei.value.attempts}, [a.kind for a in ei.value.attempts]
    assert _measure(None).v6 is None


def test_with_a_proxy_every_echo_goes_through_it_and_nothing_is_refused(monkeypatch):
    """CHANGED (was "no IPv6 probe"): the IPv6 echo is asked through the proxy too, by literal (the engine 74 names the address in the
    CONNECT, ``netwerk/protocol/http/StealthConnectTarget.cpp`` of ``d1ec171b4c``), because the exit of a proxied session is the proxy's.
    Nothing is refused for the host's own family. Behind a proxy `seen` is derived from the families that answered (the IPv6 address
    first, as the browser connects), so with no IPv4 it is the IPv6 one."""
    calls = _install(monkeypatch, v4=_down(), v6=EXIT6)
    exit = _measure(HTTP)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT6, None, EXIT6)
    assert _geo.refusal_of(exit, proxied=True) is None
    assert any(c[0] in _literal_v6_urls() for c in calls)
    assert all(c[2] for c in calls)                 # every request went through the proxy


def test_launch_geo_refuses_even_with_an_explicit_zone_and_locale(monkeypatch):
    """Connectivity is not a geo question: an explicit zone does not make a browser
    with no route usable, so the refusal is not the swallowed discovery failure."""
    _install(monkeypatch, v4=_down(), v6=EXIT6)
    with pytest.raises(GeoTimezoneError) as ei:
        prepare_session_geo("Europe/Rome", None, "it-IT")
    assert ei.value.kind == "ipv6_only_no_proxy"


def test_launch_geo_with_a_proxy_is_not_refused_for_the_host_family(monkeypatch):
    _install(monkeypatch, v4="203.0.113.7", v6=_down())
    geo = prepare_session_geo("Europe/Rome", HTTP, "it-IT")
    assert geo.exit.seen == "203.0.113.7"


def test_launch_geo_both_echoes_down_and_an_explicit_zone_still_goes_on(monkeypatch):
    _install(monkeypatch, v4=_down(), v6=_down())
    geo = prepare_session_geo("Europe/Rome", None, "it-IT")
    assert geo.timezone == "Europe/Rome" and geo.exit.seen is None


# --- the binding itself: real sockets, on loopback only --------------------------------------------------------------


class _Echo(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = b"203.0.113.7"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class _V6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6


def _serve(cls, host):
    server = cls((host, 0), _Echo)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


@pytest.fixture
def v4_echo():
    server, thread = _serve(ThreadingHTTPServer, "127.0.0.1")
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(5)


@pytest.fixture
def v6_echo():
    try:
        server, thread = _serve(_V6Server, "::1")
    except OSError:
        pytest.skip("no IPv6 loopback on this host")
    yield f"http://[::1]:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(5)


def test_the_ipv4_binding_reaches_an_ipv4_address_and_only_that(monkeypatch, v4_echo, v6_echo):
    original = u3conn.allowed_gai_family
    monkeypatch.setenv("NO_PROXY", "*")   # loopback must not be sent to a proxy of the host
    ok = _REAL_HTTP_GET(v4_echo, timeout=(5, 5), family=socket.AF_INET)
    assert ok.text == "203.0.113.7"
    with pytest.raises(requests.exceptions.ConnectionError):
        _REAL_HTTP_GET(v6_echo, timeout=(5, 5), family=socket.AF_INET)
    assert u3conn.allowed_gai_family is original


def test_the_ipv6_binding_reaches_an_ipv6_address_and_only_that(monkeypatch, v4_echo, v6_echo):
    monkeypatch.setenv("NO_PROXY", "*")
    ok = _REAL_HTTP_GET(v6_echo, timeout=(5, 5), family=socket.AF_INET6)
    assert ok.text == "203.0.113.7"
    with pytest.raises(requests.exceptions.ConnectionError):
        _REAL_HTTP_GET(v4_echo, timeout=(5, 5), family=socket.AF_INET6)


def test_a_tls_connection_is_opened_from_the_bound_address(monkeypatch):
    """The echoes are https: the binding must reach the TLS connection too. The socket is
    never opened - the connect function is replaced and records what it was asked."""
    seen = []

    def fake_create_connection(address, timeout=None, source_address=None, socket_options=None):
        seen.append(source_address)
        raise OSError("stop here")

    monkeypatch.setattr(u3conn, "create_connection", fake_create_connection)
    monkeypatch.setenv("NO_PROXY", "*")
    for family, source in ((socket.AF_INET, ("0.0.0.0", 0)), (socket.AF_INET6, ("::", 0))):
        with pytest.raises(requests.exceptions.ConnectionError):
            _REAL_HTTP_GET("https://echo.invalid/", timeout=(1, 1), family=family)
        assert seen[-1] == source


def test_a_request_through_a_proxy_is_not_bound_to_a_family(monkeypatch):
    got = {}

    def fake_requests_get(url, **kw):
        got.update(kw)
        return _Resp("203.0.113.7")

    monkeypatch.setattr(_geo.requests, "get", fake_requests_get)
    _REAL_HTTP_GET("https://echo.invalid/", proxies={"https": "http://gw.example:8080"}, timeout=(1, 1))
    assert got["proxies"] == {"https": "http://gw.example:8080"}
