"""The exit of a session is ONE fact, measured once, on the road the session will use, and the session declares what it says.

A browser on a dual-stack network goes over IPv6, like a retail Firefox there, and a site can see which family a request came by
(the first submission of a challenge page is refused when the family is not the one the site expects). The core used to declare
``v6=0`` for every session, so the engine switched IPv6 off for the whole browser. Now ``v6`` is the exit's: an echo that answers
over IPv6 only answered, on the road the session uses. The declaration carries the bit only: the address is the exit's, measured by the core and carried by the ``road`` of the proxy commands.

The roads differ in who resolves the name of an echo, and the core asks the way the browser asks (the engine's proxy info leaves the
resolution of a name to the browser for SOCKS: ``SessionRoute.js:140`` of the series main carries ``udpFlagFor(proxy)`` and never
``TRANSPARENT_PROXY_RESOLVES_HOST``):

    direct         the host's resolver           echoes by NAME, from the host
    http, https    the browser, then a literal   echoes by LITERAL (the CONNECT names the address, engine 74) and by NAME (``CONNECT name:443``)
    socks5         the browser, then a literal   echoes by LITERAL (ATYP 1 or 4) and by NAME (ATYP 3)
    socks4         the browser, then a literal   echoes by IPv4 LITERAL only, never a name (4a), and no IPv6 at all

The proxies here are fakes on loopback (port 0, shut down at the end of each test); the echoes are named by constants of ``_geo`` that
each test points at documentation addresses (203.0.113.0/24, 3fff::/20: RFC 9637), never a real one. The names of the constants differ
between the versions of the module, so they are set with ``raising=False`` for both and the fields are read with ``getattr``: the
file runs on the code before the change too, where every test is red by an assertion.
"""
from __future__ import annotations

import socket
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from _exit_support import EXIT6
from invisible_core import _geo, _udp_exit, build_launch_plan, network_to_declare, prepare_session_geo

#: A hang bound only: the plugin kills a test that never ends and fails it with its name and stack.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]

_REAL_HTTP_GET = _geo._http_get   # before the autouse fixture of conftest.py refuses it

EXIT4 = "203.0.113.7"
OTHER4 = "198.51.100.4"

NAME4 = "http://echo4.invalid/"
NAME6 = "http://echo6.invalid/"
LITERAL4 = "http://203.0.113.50/cdn-cgi/trace"
LITERAL6 = "http://[3fff::50]/cdn-cgi/trace"
TRACE4 = "fl=1\nip=" + EXIT4 + "\nts=0\n"
TRACE6 = "fl=1\nip=" + EXIT6 + "\nts=0\n"


def _point_the_echoes_at_the_test(monkeypatch):
    """The echoes of both versions of the module: the old names (one IPv4 echo, one IPv6-only probe) and the new table."""
    monkeypatch.setattr(_geo, "_IP_ECHO_ENDPOINTS", (NAME4,), raising=False)
    monkeypatch.setattr(_geo, "_IPV6_ECHO_ENDPOINTS", (NAME6,), raising=False)
    monkeypatch.setattr(_geo, "_NAME_ECHOES", {"v4": (NAME4,), "v6": (NAME6,)}, raising=False)
    monkeypatch.setattr(_geo, "_LITERAL_ECHOES", {"v4": (LITERAL4,), "v6": (LITERAL6,)}, raising=False)


def _declaration(geo) -> str:
    """What the session declares, whichever version of the module made ``geo``."""
    exit = getattr(geo, "exit", None)
    return network_to_declare(42, exit, proxy=None) if exit is not None else network_to_declare(42)


def _verdict(geo):
    exit = getattr(geo, "exit", None)
    return exit.udp_verdict if exit is not None else geo.udp_exit


class _Resp:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


@pytest.fixture
def real_road(monkeypatch):
    """The real ``_geo._http_get`` over loopback, with the echoes of the test and no proxy of the host in between."""
    _point_the_echoes_at_the_test(monkeypatch)
    monkeypatch.setattr(_geo, "_http_get", _REAL_HTTP_GET)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")


# --- the direct session -----------------------------------------------------------------------------------------------


def _stub_direct(monkeypatch):
    """The direct echoes by stub: the IPv6-only echo says ``EXIT6``, the IPv4-only one ``EXIT4``."""
    _point_the_echoes_at_the_test(monkeypatch)

    def fake_get(url, proxies=None, timeout=None, family=socket.AF_INET):
        return _Resp(EXIT6 if url == NAME6 else EXIT4)

    monkeypatch.setattr(_geo, "_http_get", fake_get)


def test_a_direct_launch_on_a_dual_stack_host_declares_ipv6(monkeypatch, tmp_path):
    _stub_direct(monkeypatch)
    plan = build_launch_plan(42, profile_dir=tmp_path, binary_path="firefox", timezone="America/New_York", locale="en-US")
    assert plan.env["STEALTHFOX_WEBRTC_NETWORK"].endswith(";v6=1"), plan.env["STEALTHFOX_WEBRTC_NETWORK"]


# --- the zone follows the address a site sees -------------------------------------------------------------------------


def test_the_zone_is_the_one_of_the_address_a_dual_stack_site_sees(monkeypatch):
    """``seen`` is IPv6 and ``v4`` is in another zone: the session is in the zone of the address the site sees (a retail Firefox
    on this network connects over IPv6 first). The database is a fake keyed by address: the minimal database of the suite is
    IPv4-only and holds one record."""
    _stub_direct(monkeypatch)
    records = {EXIT6: {"location": {"time_zone": "Asia/Tokyo", "latitude": 35.6, "longitude": 139.7},
                       "country": {"iso_code": "JP"}},
               EXIT4: {"location": {"time_zone": "Europe/Rome", "latitude": 41.9, "longitude": 12.5},
                       "country": {"iso_code": "IT"}}}
    monkeypatch.setattr(_geo, "_geo_record", lambda ip, mmdb: records.get(ip))
    geo = prepare_session_geo("auto", None, "en-US")
    assert geo.timezone == "Asia/Tokyo"


# --- HTTP: the address goes to the proxy -----------------------------------------------------------------------------


def _http_reply(body: str) -> bytes:
    data = body.encode()
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(data) + data


class _HttpProxy(ThreadingHTTPServer):
    """An HTTP proxy for plain ``http://`` URLs: it records the request target (an absolute URL, so the host the client sent) and
    answers by literal, in the form of the trace: ``EXIT6`` for the IPv6 literal, ``EXIT4`` for the IPv4 one."""

    daemon_threads = True

    def __init__(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.targets.append(self.path)
                body = TRACE6 if "[3fff::50]" in self.path else TRACE4
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        super().__init__(("127.0.0.1", 0), Handler)
        self.targets = []
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()

    @property
    def endpoint(self):
        return "http://127.0.0.1:%d" % self.server_address[1]

    def close(self):
        self.shutdown()
        self.server_close()
        self._thread.join()


def test_an_http_proxy_session_asks_the_echoes_by_literal_and_by_name_and_declares_the_ipv6_that_answers(real_road):
    """The engine 74 names the address the browser resolved in the CONNECT (``netwerk/protocol/http/StealthConnectTarget.cpp`` of
    ``d1ec171b4c``), so the core asks the echoes by literal. CHANGED: it asks the echoes by name as well (the road is probed by form), so
    the names reach the proxy too; the proxy here answers a name with a trace, which is no address, so the exit is the one by literal."""
    proxy = _HttpProxy()
    try:
        geo = prepare_session_geo("America/New_York", {"server": proxy.endpoint}, "en-US")
        targets = list(proxy.targets)
    finally:
        proxy.close()
    assert LITERAL4 in targets and LITERAL6 in targets, "the proxy receives the ADDRESSES of the echoes: %r" % targets
    assert NAME4 in targets and NAME6 in targets, "the names of the echoes are asked of the proxy as names: %r" % targets
    assert _declaration(geo).endswith(";v6=1"), _declaration(geo)


# --- SOCKS5: no name reaches the proxy; the IPv6 echo is asked as an IPv6 literal -----------------------------------------


class _Socks(socketserver.ThreadingTCPServer):
    """A SOCKS proxy without authentication, version 5 or 4. It records the destination of every CONNECT and serves HTTP itself:
    the trace of ``EXIT4`` to the IPv4 literal of the echo, the trace of ``EXIT6`` to its IPv6 literal, and the text of the
    address to a name (``EXIT6`` for the IPv6-only echoes). SOCKS5 UDP ASSOCIATE is refused (error 7).

    ``connects`` holds ``(kind, host, port)``: kind is ``"atyp1"``, ``"atyp3"``, ``"atyp4"`` (SOCKS5), ``"v4"`` (SOCKS4 with an
    address) or ``"v4a"`` (SOCKS4a, a name)."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, version):
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    outer._serve(self.request)
                except OSError:
                    pass

        super().__init__(("127.0.0.1", 0), Handler)
        self.version = version
        self.connects = []
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()

    @property
    def endpoint(self):
        return "socks%d://127.0.0.1:%d" % (self.version, self.server_address[1])

    @staticmethod
    def _read(sock, n):
        data = b""
        while len(data) < n:
            chunk = sock.recv(n - len(data))
            if not chunk:
                raise OSError("closed")
            data += chunk
        return data

    def _until_nul(self, sock):
        out = b""
        while True:
            byte = self._read(sock, 1)
            if byte == b"\x00":
                return out
            out += byte

    def _serve(self, sock):
        first = self._read(sock, 1)
        if first == b"\x05":
            kind, host, port = self._socks5(sock)
            if kind is None:
                return
            granted = b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00"
        else:
            kind, host, port = self._socks4(sock)
            granted = b"\x00\x5a" + b"\x00" * 6
        with self._lock:
            self.connects.append((kind, host, port))
        sock.sendall(granted)
        request = b""
        while b"\r\n\r\n" not in request:
            chunk = sock.recv(4096)
            if not chunk:
                return
            request += chunk
        if kind in ("atyp1", "v4"):
            body = TRACE4
        elif kind == "atyp4":
            body = TRACE6
        else:
            body = EXIT6 if ("echo6" in host or "echo-seen" in host) else EXIT4
        sock.sendall(_http_reply(body))

    def _socks5(self, sock):
        count = self._read(sock, 1)[0]
        self._read(sock, count)
        sock.sendall(b"\x05\x00")
        _, cmd, _, atyp = self._read(sock, 4)
        if atyp == 1:
            host, kind = socket.inet_ntop(socket.AF_INET, self._read(sock, 4)), "atyp1"
        elif atyp == 4:
            host, kind = socket.inet_ntop(socket.AF_INET6, self._read(sock, 16)), "atyp4"
        else:
            host, kind = self._read(sock, self._read(sock, 1)[0]).decode(), "atyp3"
        port = int.from_bytes(self._read(sock, 2), "big")
        if cmd != 1:
            sock.sendall(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
            return None, None, None
        return kind, host, port

    def _socks4(self, sock):
        self._read(sock, 1)
        port = int.from_bytes(self._read(sock, 2), "big")
        address = self._read(sock, 4)
        self._until_nul(sock)
        if address[:3] == b"\x00\x00\x00" and address[3] != 0:
            return "v4a", self._until_nul(sock).decode(), port
        return "v4", socket.inet_ntoa(address), port

    def close(self):
        self.shutdown()
        self.server_close()
        self._thread.join()


def _through(version, real_road):
    proxy = _Socks(version)
    try:
        geo = prepare_session_geo("America/New_York", {"server": proxy.endpoint}, "en-US")
        connects = list(proxy.connects)
    finally:
        proxy.close()
    return geo, connects


def test_a_socks5_session_sends_the_names_as_names_and_asks_the_ipv6_echo_as_an_ipv6_literal(real_road):
    """CHANGED (was ``..._sends_no_name_to_the_proxy_...``: ``not [c for c in connects if c[0] == "atyp3"]``): the road is probed by form,
    so the names of the echoes reach the proxy as names (ATYP 3), and the addresses as addresses."""
    geo, connects = _through(5, real_road)
    assert ("atyp3", "echo4.invalid", 80) in connects and ("atyp3", "echo6.invalid", 80) in connects, (
        "the names of the echoes are sent as names (ATYP 3): %r" % connects)
    assert ("atyp4", "3fff::50", 80) in connects, "the IPv6 echo is asked as an IPv6 literal (ATYP 4): %r" % connects
    assert ("atyp1", "203.0.113.50", 80) in connects, "the IPv4 echo is asked as an IPv4 literal (ATYP 1): %r" % connects
    assert _declaration(geo).endswith(";v6=1"), _declaration(geo)


def test_a_socks4_session_sends_no_name_and_no_ipv6_literal_and_declares_no_ipv6(real_road):
    geo, connects = _through(4, real_road)
    assert not [c for c in connects if c[0] == "v4a"], "a NAME reached the proxy (SOCKS4a), the browser never sends one: %r" % connects
    assert ("v4", "203.0.113.50", 80) in connects, "the IPv4 echo is asked as an IPv4 literal: %r" % connects
    assert not [c for c in connects if ":" in c[1]], "an IPv6 literal was asked of a protocol that has no IPv6: %r" % connects
    assert _declaration(geo).endswith(";v6=0"), _declaration(geo)


# --- UDP, per family -------------------------------------------------------------------------------------------------


def _servers_for_the_relay(stuns):
    """The STUN servers of the launch: the IPv4 ones the relay can reach, and (in the version that measures per family) an IPv6 one
    that this relay, which carries IPv4 only, never answers."""
    servers = ["%s:%d" % s.address for s in stuns]
    if hasattr(_udp_exit, "server_text"):
        servers.append(_udp_exit.server_text(("3fff::1", 3478)))
    return servers


def test_an_exit_with_ipv6_and_a_relay_that_carries_only_ipv4_is_not_coherent(monkeypatch):
    """A dual-stack network that filters UDP over one family: the page would see an IPv4 srflx and no IPv6 one, which no
    single home line shows. The verdict is ``no`` (it was ``coherent``, because only the IPv4 exit was compared)."""
    from _udp_gateway import FakeStun, UdpGateway

    _point_the_echoes_at_the_test(monkeypatch)
    monkeypatch.setattr(_udp_exit, "SCHEDULE", (0.0, 0.1, 0.2))   # a short exchange: the IPv6 server is never answered
    monkeypatch.setattr(_udp_exit, "END", 0.8)

    def fake_get(url, proxies=None, timeout=None, family=socket.AF_INET):
        if url == NAME6:
            return _Resp(EXIT6)
        if url == LITERAL6:
            return _Resp(TRACE6)
        if url == LITERAL4:
            return _Resp(TRACE4)
        return _Resp(EXIT4)

    monkeypatch.setattr(_geo, "_http_get", fake_get)
    stuns = [FakeStun(EXIT4), FakeStun(EXIT4)]
    try:
        with UdpGateway() as gw:
            geo = prepare_session_geo("America/New_York", gw.proxy, "en-US", udp_stun_servers=_servers_for_the_relay(stuns))
    finally:
        for s in stuns:
            s.close()
    assert _verdict(geo) == "no"


# --- the fact has no default -----------------------------------------------------------------------------------------


def test_a_declaration_cannot_be_made_without_the_exit():
    with pytest.raises(TypeError):
        network_to_declare(42)
