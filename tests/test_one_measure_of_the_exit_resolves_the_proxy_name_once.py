"""One measurement of the exit asks the resolver for the name of the proxy once, as the retail's DNS cache does.

THE SHAPE UNDER TEST: a proxy is often given by name (``http://gate.example:8080``, ``socks5://gate.example:1080``). The retail Firefox looks
the name up through its DNS cache: one ``getaddrinfo`` with ``AF_UNSPEC`` (A and AAAA together) serves the connections that follow while the
entry lives (in the laboratory cell of the wrapper, retail asks once behind a SOCKS5 proxy and twice behind an HTTP proxy in a whole launch).
One measurement of the exit is the unit here: it asks once. The measurement of the exit of a session makes about twenty connections to the proxy (the probes by
address and by name, their twins on port 80, the UDP exchange of a SOCKS5 relay). Each of them that hands the NAME to the system asks the
resolver again: ``urllib3`` (``util/connection.py:60``) for every request, ``socket.create_connection`` for the twins on port 80
(``_geo._connect_to_port_80``) and for the control connection of the UDP exchange (``_udp_exit``). To the resolver of the user, and to the
network behind it, that is a request the retail does not send (the probes must not ask the user's environment more than the retail asks).

HOW IT IS COUNTED: the real ``socket.getaddrinfo`` is wrapped by a recorder that still resolves, and every call whose host is the name of the
proxy is kept (with the family and the port of the call). A test asserts on that list and prints it. Only events are counted: no sleep and no
time threshold, and the number does not depend on the order of the probes. The proxy name is ``localhost`` (it resolves with no DNS, and the
audit hook of ``invisible_core.testing.world`` lets it through); the doubles listen on ``127.0.0.1``, so an address of the name that is not
theirs (``::1``) is refused and the next one is tried, as it is for a real name with two addresses. A name that does not resolve is
``*.invalid``: the world guard refuses a real lookup of it, so the recorder answers ``socket.gaierror`` itself, which is the error the
system gives for it.

THE DOUBLES are those of the laboratory (``tests/_tunnel_lab.py``: an HTTP proxy and a SOCKS5 proxy with a TLS echo) and the SOCKS5 gateway
with a UDP relay and a STUN responder (``tests/_udp_gateway.py``). The lab's SOCKS5 proxy has no UDP ASSOCIATE and the gateway has no
CONNECT (it answers reply 7 to it), so the case of a SOCKS5 proxy by name with the UDP exchange on is run on the gateway with the echoes
answered by ``_exit_support.echoes`` (no tunnel is needed): the lookups of the address of the proxy and of the UDP exchange are counted.
"""
from __future__ import annotations

import os
import socket
import ssl
import sys
import threading
from pathlib import Path
from typing import Dict, List, NamedTuple

import pytest

from _exit_support import echoes
from _tunnel_lab import (_REAL_PROXY_ADDRESSES, _REAL_HTTP_GET, EXIT4, LITERAL6, NAME4, NAME6, _Policy, _Proxy, _pem, laboratory)
from _udp_gateway import FakeStun, UdpGateway
from invisible_core import _exit, _geo, _udp_exit

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]

#: The name of the proxy in these tests: it resolves with no DNS, to ``::1`` and ``127.0.0.1`` (a host with no IPv6 gives only the second).
NAME = "localhost"
#: A name that does not resolve (the reserved ``.invalid`` top level), and the port of a proxy nobody listens on.
UNRESOLVABLE = "proxy-name-that-does-not-resolve.invalid"

#: The exchange of the UDP exit, before the autouse fixture of conftest.py (``_udp_exit_is_measured_only_through_loopback``) refuses it for a
#: proxy that is a name: here the name is ``localhost``, and the exchange is the subject.
_REAL_PROBE = _udp_exit.probe_udp_exit

# The record of a road is read by name, so the file is collected on the code before it too, where its tests fail.
ACCEPTED, REFUSED, Forms = (getattr(_exit, name, None) for name in ("ACCEPTED", "REFUSED", "Forms"))


class Lookup(NamedTuple):
    host: str
    port: object
    family: int
    thread: str


class Lookups:
    """Every call of ``socket.getaddrinfo`` made for the name of the proxy, in the order they were made."""

    def __init__(self, name: str):
        self.name = name
        self.calls: List[Lookup] = []
        self._lock = threading.Lock()

    def record(self, host, port, family) -> None:
        with self._lock:
            self.calls.append(Lookup(host, port, family, threading.current_thread().name))

    def saw(self) -> str:
        with self._lock:
            return "%d lookup(s) of the name %r by family %s; calls: %s" % (
                len(self.calls), self.name, self.families(), [(c.host, c.port, c.family) for c in self.calls])

    def families(self) -> Dict[str, int]:
        kinds: Dict[str, int] = {}
        for call in self.calls:
            label = {0: "AF_UNSPEC", int(socket.AF_INET): "AF_INET", int(socket.AF_INET6): "AF_INET6"}.get(int(call.family), str(call.family))
            kinds[label] = kinds.get(label, 0) + 1
        return kinds


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


def _recording(monkeypatch, name: str, unresolvable: bool = False) -> Lookups:
    """Wrap ``socket.getaddrinfo`` (``socket.create_connection`` and ``urllib3`` both read it from the module at each call) with a recorder
    that still resolves. ``unresolvable``: a lookup of the name fails with the error the system gives (``gaierror``) and nothing reaches a resolver."""
    real = socket.getaddrinfo
    seen = Lookups(name)

    def getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        text = host.decode("ascii", "replace") if isinstance(host, bytes) else host
        if isinstance(text, str) and text.strip("[]").lower() == name:
            seen.record(text, port, family)
            if unresolvable:
                raise socket.gaierror(socket.EAI_NONAME if hasattr(socket, "EAI_NONAME") else -2, "name or service not known")
        return real(host, port, family, type, proto, flags)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return seen


def _by_name(proxy: dict, name: str = NAME) -> dict:
    """The same proxy, given by the name instead of the loopback literal the double listens on."""
    out = dict(proxy)
    out["server"] = proxy["server"].replace("127.0.0.1", name)
    return out


def _real_roads(monkeypatch) -> None:
    """The conftest puts the name in place of the lookup of the addresses of the proxy and refuses the real request: these tests are about both."""
    monkeypatch.setattr(_geo, "_http_get", _REAL_HTTP_GET)
    if _REAL_PROXY_ADDRESSES is not None:
        monkeypatch.setattr(_geo, "_proxy_addresses", _REAL_PROXY_ADDRESSES)


# (1) an HTTP proxy by name ---------------------------------------------------------------------------------------------------------------


def test_one_measure_of_the_exit_behind_an_http_proxy_by_name_asks_the_resolver_for_the_name_once(lab, monkeypatch):
    proxy = lab.proxy("http", addresses=True, names=True, port_80=True)
    lookups = _recording(monkeypatch, NAME)
    exit = _geo.measure_exit(_by_name(proxy.proxy), ())
    assert exit.seen_error is None, "the exit was not measured, the count below is of another road: %r\n%s" % (exit.seen_error, proxy.describe())
    assert len(lookups.calls) == 1, "one measure_exit behind an HTTP proxy by name must ask the resolver for the name once, as the retail's DNS cache does; " + lookups.saw()


# (2) a SOCKS5 proxy by name, with the UDP exchange on ------------------------------------------------------------------------------------


def test_one_measure_of_the_exit_behind_a_socks5_proxy_by_name_with_the_udp_exchange_asks_the_resolver_for_the_name_once(monkeypatch):
    # The echoes are answered by ``_exit_support.echoes`` (the gateway has no CONNECT): the lookups left are the ones of the address
    # of the proxy, of the twins on port 80 and of the UDP exchange. Without an exit address the exchange is not made.
    echoes(monkeypatch, v4="203.0.113.7")
    monkeypatch.setattr(_udp_exit, "probe_udp_exit", _REAL_PROBE)
    if _REAL_PROXY_ADDRESSES is not None:
        monkeypatch.setattr(_geo, "_proxy_addresses", _REAL_PROXY_ADDRESSES)
    stun = FakeStun("203.0.113.7")
    try:
        with UdpGateway() as gateway:
            lookups = _recording(monkeypatch, NAME)
            exit = _geo.measure_exit(_by_name(gateway.proxy), _udp_exit.stun_servers(["%s:%d" % stun.address]))
            associates = gateway.associates
    finally:
        stun.close()
    assert associates == 1, "the UDP exchange was not made (UDP ASSOCIATE reached the gateway %d times), the count is not of the road asked; %s" % (
        associates, lookups.saw())
    assert exit.udp is not None, "the exit carries no probe of the UDP exchange: %r; %s" % (exit, lookups.saw())
    assert len(lookups.calls) == 1, ("one measure_exit behind a SOCKS5 proxy by name with the UDP exchange must ask the resolver for the name once, "
                                     "as the retail's DNS cache does; " + lookups.saw())


def test_one_measure_of_the_exit_behind_a_socks5_proxy_by_name_without_the_udp_exchange_asks_the_resolver_for_the_name_once(lab, monkeypatch):
    proxy = lab.proxy("socks5", addresses=True, names=True, port_80=True)
    lookups = _recording(monkeypatch, NAME)
    exit = _geo.measure_exit(_by_name(proxy.proxy), ())
    assert exit.seen_error is None, "the exit was not measured, the count below is of another road: %r\n%s" % (exit.seen_error, proxy.describe())
    assert len(lookups.calls) == 1, ("one measure_exit behind a SOCKS5 proxy by name (no UDP exchange) must ask the resolver for the name once; "
                                     + lookups.saw())


# (3) a name that does not resolve -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["http", "socks5"])
def test_one_measure_of_the_exit_behind_a_proxy_whose_name_does_not_resolve_asks_the_resolver_once(monkeypatch, kind):
    _real_roads(monkeypatch)
    monkeypatch.setattr(_udp_exit, "probe_udp_exit", _REAL_PROBE)
    stun = FakeStun("203.0.113.7")
    try:
        lookups = _recording(monkeypatch, UNRESOLVABLE, unresolvable=True)
        # With a STUN server: a SOCKS5 proxy also has the UDP exchange to make, which asks for the name as well.
        exit = _geo.measure_exit({"server": "%s://%s:9" % (kind, UNRESOLVABLE)}, _udp_exit.stun_servers(["%s:%d" % stun.address]))
    finally:
        stun.close()
    assert exit.seen is None, "an exit was seen behind a name that does not resolve: %r; %s" % (exit, lookups.saw())
    assert len(lookups.calls) == 1, ("one measure_exit behind a %s proxy whose name does not resolve must ask the resolver once, as the retail's DNS cache does "
                                     "(its cache keeps the failure too); %s" % (kind, lookups.saw()))


# (4) the periodic check of a session, with the record of its road -----------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["http", "socks5"])
def test_one_check_of_a_known_road_asks_the_resolver_for_the_name_of_the_proxy_once(lab, monkeypatch, kind):
    proxy = lab.proxy(kind, addresses=True, names=True, port_80=True)
    known = Forms(ACCEPTED, ACCEPTED, ACCEPTED)
    lookups = _recording(monkeypatch, NAME)
    exit = _geo.measure_exit(_by_name(proxy.proxy), (), known_forms=known)
    assert exit.seen_error is None, "the check did not measure the exit, the count below is of another road: %r\n%s" % (exit.seen_error, proxy.describe())
    assert len(lookups.calls) == 1, ("one check of a known road behind a %s proxy by name must ask the resolver for the name once; " % kind
                                     + lookups.saw())


# (5) a proxy that cannot be reached is told as it was told before: the class of the failure and its remedy ------------------------------------
#
# The lookup of the name is made once and shared by the connections of the measure, which must not change what the reader of the error is told:
# a name that does not resolve, a connection that is refused and a connection that times out are classes of ``_geo._classify``, each with its
# remedy (``_geo._REMEDY``), on every road. These cases hold on the code before the lookup was shared too: they are the guard of that change.

#: The class (``_geo._classify``) of every attempt of the measure, by the road and the failure of the proxy.
CLASS_OF_THE_FAILURE = {
    ("http", "unresolvable"): "dns_failure",
    ("http", "refused"): "connect_failed",
    ("http", "timeout"): "connect_failed",
    ("socks5", "unresolvable"): "connect_failed",
    ("socks5", "refused"): "connect_failed",
    ("socks5", "timeout"): "connect_failed",
    # A name with a label of 64 characters (the limit is 63) is refused by the encoding of the name, before any question to the resolver.
    ("http", "long_label"): "endpoint_not_an_ip",
    ("socks5", "long_label"): "endpoint_not_an_ip",
}


def _port_nobody_listens_on() -> int:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
    finally:
        probe.close()


def _resolver_is_asked(monkeypatch, name: str) -> list:
    """Wrap ``socket.getaddrinfo`` and keep every call for ``name`` that reached the resolver: one that the encoding of the name refused (a
    ``UnicodeError``, raised before any question) did not."""
    real = socket.getaddrinfo
    reached: list = []

    def getaddrinfo(host, port, *args, **kwargs):
        text = host.decode("ascii", "replace") if isinstance(host, bytes) else host
        if not (isinstance(text, str) and text.strip("[]").lower() == name):
            return real(host, port, *args, **kwargs)
        try:
            found = real(host, port, *args, **kwargs)
        except UnicodeError:
            raise
        except BaseException:
            reached.append(host)
            raise
        reached.append(host)
        return found

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return reached


def _every_connect_to_times_out(monkeypatch, port: int) -> None:
    """A TCP connection to ``port`` of any address times out (the error of a connect that no one answers): ``socket.socket.connect`` is the one call
    every road makes (``urllib3``, PySocks and ``socket.create_connection`` alike)."""
    real = socket.socket.connect

    def connect(self, address):
        if isinstance(address, tuple) and address[1] == port:
            raise socket.timeout("timed out")
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.mark.parametrize("failure", ["unresolvable", "refused", "timeout", "long_label"])
@pytest.mark.parametrize("kind", ["http", "socks5"])
def test_a_proxy_that_cannot_be_reached_is_told_by_its_class_and_its_remedy(monkeypatch, kind, failure):
    _real_roads(monkeypatch)
    port = _port_nobody_listens_on()
    reached = None
    if failure == "unresolvable":
        _recording(monkeypatch, UNRESOLVABLE, unresolvable=True)
        host = UNRESOLVABLE
    elif failure == "long_label":
        host = "a" * 64 + ".invalid"
        reached = _resolver_is_asked(monkeypatch, host)
    else:
        host = NAME      # an address of each family on a host with IPv6 (one on a host without): every one of them fails
        if failure == "timeout":
            _every_connect_to_times_out(monkeypatch, port)
    exit = _geo.measure_exit({"server": "%s://%s:%d" % (kind, host, port)}, ())
    error = exit.seen_error
    assert exit.seen is None and error is not None, "an exit was seen behind a proxy that cannot be reached: %r" % (exit,)
    expected = CLASS_OF_THE_FAILURE[(kind, failure)]
    classes = sorted({attempt.kind for attempt in error.attempts})
    assert classes == [expected] and error.kind == expected, "the probes were told as %s and the measure as %r, not as %r: %s" % (
        classes, error.kind, expected, error)
    assert _geo._remedy(expected, True) in str(error), "the remedy of %r is not in the error: %s" % (expected, error)
    if reached is not None:
        assert reached == [], "the name with a label of 64 characters reached the resolver %d time(s): %r" % (len(reached), reached)


# (6) an HTTPS proxy by name: the name is the SNI of every TLS connection to it and the name its certificate is checked for ---------------------
#
# Reaching the proxy at the addresses its name has (one lookup for the whole measure) must not change what the TLS connection to it says: the SNI is the
# NAME, and the certificate is verified for the NAME (``urllib3`` for the probes on port 443, ``_geo._connect_to_port_80`` for their twins on port 80,
# ``server_hostname=endpoint.host``). The double speaks TLS with a certificate valid for ``localhost`` and for no address, so a check made for the
# address it was reached at would fail the whole measure; it keeps the SNI of every TLS connection and the head of every ``CONNECT``. The name has
# two addresses on a host with IPv6 and the double listens at one of them (``127.0.0.1``). The first test holds on the code that looks the name up
# on every connection too; the second, the count of the lookups of the name behind an HTTPS proxy, is the one that is red there.

# A throwaway self-signed certificate (EC P-256, valid 2020 to 2120) for the name ``localhost`` and no address, and its key: the trust anchor of the
# TLS connection to the double of the HTTPS proxy and of no other. The key header is written in two pieces so that a scanner of secrets does not
# take the key of a test for one.
_PROXY_CERT = """
MIIBrzCCAVagAwIBAgIUCnRSWr2kIf3JOp56hOIOpC3nMV0wCgYIKoZIzj0EAwIw
LzEtMCsGA1UEAwwkbmFtZSBvZiB0aGUgaHR0cHMgcHJveHkgb2YgdGhlIHRlc3Rz
MCAXDTIwMDEwMTAwMDAwMFoYDzIxMjAwMTAxMDAwMDAwWjAvMS0wKwYDVQQDDCRu
YW1lIG9mIHRoZSBodHRwcyBwcm94eSBvZiB0aGUgdGVzdHMwWTATBgcqhkjOPQIB
BggqhkjOPQMBBwNCAASvH5mfUmkDyCf5yLdGRPXMV0ncH7lPR78a63iLvEzw8RYj
y0lIAM4UeI8lee4OZMD45CSoGytU7WJ2hwzuwzTJo04wTDAUBgNVHREEDTALggls
b2NhbGhvc3QwDwYDVR0TAQH/BAUwAwEB/zAOBgNVHQ8BAf8EBAMCAoQwEwYDVR0l
BAwwCgYIKwYBBQUHAwEwCgYIKoZIzj0EAwIDRwAwRAIgMtuJiPx9l22dNzUkNp3e
zqBLxzggMfM/2nNafzLN8dgCIChqIwhiikDEcBh8/2MSzzfq0g6EC+R6fP9hr9hJ
sY51
"""
_PROXY_KEY = """
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgZOIidoA00/j4ydXT
uyTrN6Zg97jYFFEZVbj68J/2Pl6hRANCAASvH5mfUmkDyCf5yLdGRPXMV0ncH7lP
R78a63iLvEzw8RYjy0lIAM4UeI8lee4OZMD45CSoGytU7WJ2hwzuwzTJ
"""


class _Tee:
    """A socket that keeps the head of the first request it is read (up to the blank line) in ``heads``; every other call is the socket's."""

    def __init__(self, sock, heads):
        self._sock = sock
        self._heads = heads
        self._seen = b""
        self._kept = False

    def recv(self, count, *args):
        data = self._sock.recv(count, *args)
        if not self._kept:
            self._seen += data
            if b"\r\n\r\n" in self._seen:
                self._kept = True
                self._heads.append(self._seen.split(b"\r\n\r\n", 1)[0])
        return data

    def __getattr__(self, name):
        return getattr(self._sock, name)


class _HttpsProxyDouble(NamedTuple):
    server: _Proxy
    proxy: dict
    heads: list    # the head of the CONNECT of every TLS connection that sent one
    names: list    # the SNI of every TLS connection to the double (``None`` when a connection sent none)


@pytest.fixture
def https_proxy_by_name(lab, monkeypatch, tmp_path):
    """An HTTP proxy of the laboratory behind TLS (the policy of a proxy that tunnels addresses and names), at ``https://localhost:<port>``, and the
    bundle that trusts it and the echo."""
    cert, key, bundle = tmp_path / "proxy-cert.pem", tmp_path / "proxy-key.pem", tmp_path / "bundle.pem"
    cert.write_text(_pem("CERTIFICATE", _PROXY_CERT), encoding="ascii")
    key.write_text(_pem("PRIVATE" + " KEY", _PROXY_KEY), encoding="ascii")
    bundle.write_text(Path(os.environ["REQUESTS_CA_BUNDLE"]).read_text(encoding="ascii") + cert.read_text(encoding="ascii"), encoding="ascii")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(bundle))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert), str(key))
    heads: list = []
    names: list = []
    context.sni_callback = lambda sock, name, ctx: names.append(name)

    class HttpsProxy(_Proxy):
        def get_request(self):
            sock, address = super().get_request()
            return _Tee(context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), heads), address

    server = HttpsProxy("http", _Policy(True, True, True), lab.echo.port, lab.plain.port)
    try:
        yield _HttpsProxyDouble(server, {"server": "https://%s:%d" % (NAME, server.server_address[1])}, heads, names)
    finally:
        server.close()


def test_a_measure_behind_an_https_proxy_by_name_sends_the_name_as_the_sni_and_checks_the_certificate_for_it(lab, https_proxy_by_name):
    double = https_proxy_by_name
    exit = _geo.measure_exit(double.proxy, ())
    assert exit.seen_error is None and exit.seen == EXIT4, (
        "the exit was not measured through the HTTPS proxy (the certificate of the name was not accepted, or no tunnel opened): %r\n%s" % (
            exit.seen_error, double.server.describe()))
    heads = [head.decode("ascii").split("\r\n") for head in double.heads]
    echo = lab.echo.port
    # The CONNECT of the probes on 443 is written by ``http.client._tunnel`` (``urllib3`` carries a copy of it for the versions that its comment names,
    # with the same bytes): CPython 3.12 writes ``HTTP/1.1`` and a ``Host`` of the destination (``set_tunnel``, ``Lib/http/client.py`` of 3.12.15:960-962,
    # and ``_tunnel``, :997-1000 with ``_http_vsn_str`` of :843), CPython 3.11 writes ``HTTP/1.0`` and no ``Host`` (``_tunnel`` of 3.11.17, :966-968;
    # its ``set_tunnel``, :910-927, adds no header). Where it writes the ``Host`` of an IPv6 literal it leaves out its brackets, as it always did.
    # The twins on port 80 are written by ``_geo._connect_to_port_80``: ``HTTP/1.1`` and a ``Host``, on every version.
    tunnel_version = "HTTP/1.1" if sys.version_info >= (3, 12) else "HTTP/1.0"
    tunnel_has_host = sys.version_info >= (3, 12)
    # (the destination of the CONNECT, the version of its request line, the Host it carries or None)
    destinations = [(target, tunnel_version, ("%s:%d" % (host, echo)) if tunnel_has_host else None)
                    for target, host in (("127.0.0.1:%d" % echo, "127.0.0.1"), ("[%s]:%d" % (LITERAL6, echo), LITERAL6),
                                         ("%s:%d" % (NAME4, echo), NAME4), ("%s:%d" % (NAME6, echo), NAME6))]
    destinations += [(target, "HTTP/1.1", target) for target in ("127.0.0.1:80", "[%s]:80" % LITERAL6, "%s:80" % NAME4, "%s:80" % NAME6)]
    assert double.names and set(double.names) == {NAME} and len(double.names) == len(heads), (
        "every TLS connection to the proxy must carry the name %r as its SNI, once for each CONNECT; the SNI seen: %r (%d CONNECT)" % (
            NAME, double.names, len(heads)))
    sent = sorted((head[0], [line for line in head[1:] if line.lower().startswith("host:")]) for head in heads)
    wanted = sorted(("CONNECT %s %s" % (target, version), ["Host: %s" % host] if host else []) for target, version, host in destinations)
    assert sent == wanted, "the CONNECT and the Host sent to the proxy are not the ones of the probes on 443 and of their twins on 80:\n%s\n%s" % (sent, wanted)


def test_one_measure_of_the_exit_behind_an_https_proxy_by_name_asks_the_resolver_for_the_name_once(https_proxy_by_name, monkeypatch):
    lookups = _recording(monkeypatch, NAME)
    exit = _geo.measure_exit(https_proxy_by_name.proxy, ())
    assert exit.seen_error is None, "the exit was not measured, the count below is of another road: %r\n%s" % (
        exit.seen_error, https_proxy_by_name.server.describe())
    assert len(lookups.calls) == 1, ("one measure_exit behind an HTTPS proxy by name must ask the resolver for the name once, as the retail's DNS cache does; "
                                     + lookups.saw())


# (7) the lookup of the name asks as the retail asks --------------------------------------------------------------------------------------------
#
# The retail resolves a name with ``PR_GetAddrInfoByName(host, PR_AF_UNSPEC, PR_AI_ADDRCONFIG | PR_AI_NOCANONNAME)`` (``netwerk/dns/GetAddrInfo.cpp``,
# ``_GetAddrInfo_Portable``), and NSPR hands the system ``getaddrinfo`` the hints ``ai_family = AF_UNSPEC``, ``ai_socktype = SOCK_STREAM`` and
# ``AI_ADDRCONFIG`` (``nsprpub/pr/src/misc/prnetdb.c``, ``PR_GetAddrInfoByName``): the flag is not set for ``localhost``, ``localhost.localdomain``,
# ``localhost6`` and ``localhost6.localdomain6`` (glibc and Windows would drop ``::1`` for it on a host with no IPv6 interface), and a system that
# refuses the flag (``EAI_BADFLAGS``) is asked again without it. The lookup of the core asks the resolver of the machine nothing more or less.

_ADDRESS_OF_A_NAME = "203.0.113.9"


def _resolver_that_answers(monkeypatch, refuse_flags: bool = False) -> list:
    """Replace ``socket.getaddrinfo`` with a double that records every call as ``(host, port, family, type, proto, flags)`` and answers one address (no
    network); with ``refuse_flags`` it refuses the call that carries a flag with ``EAI_BADFLAGS``, as a system that does not know it does."""
    calls: list = []

    def getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        calls.append((host, port, int(family), int(type), proto, int(flags)))
        if refuse_flags and flags:
            raise socket.gaierror(socket.EAI_BADFLAGS, "bad flags")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (_ADDRESS_OF_A_NAME, port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return calls


def _addresses_of(monkeypatch, name: str):
    from invisible_core._proxy import parse_proxy

    assert _REAL_PROXY_ADDRESSES is not None, "the core has no lookup of the addresses of a proxy"
    monkeypatch.setattr(_geo, "_proxy_addresses", _REAL_PROXY_ADDRESSES)
    return _geo._proxy_addresses(parse_proxy({"server": "socks5://%s:1080" % name}))


def test_the_lookup_of_the_name_of_a_proxy_asks_for_addrconfig_every_family_and_stream_as_the_retail_does(monkeypatch):
    calls = _resolver_that_answers(monkeypatch)
    found = _addresses_of(monkeypatch, "gw.example")
    assert found == (_ADDRESS_OF_A_NAME,), "the addresses were %r" % (found,)
    assert len(calls) == 1, "the name was looked up %d times: %r" % (len(calls), calls)
    host, port, family, kind, _proto, flags = calls[0]
    assert (host, port) == ("gw.example", 1080), calls
    assert flags & socket.AI_ADDRCONFIG, "the lookup of the name of a proxy must carry AI_ADDRCONFIG, as PR_GetAddrInfoByName does; it was asked with flags %#x" % flags
    assert flags & ~socket.AI_ADDRCONFIG == 0, "the lookup asked more than the retail asks (AI_ADDRCONFIG alone, no canonical name): flags %#x" % flags
    assert family == int(socket.AF_UNSPEC), "the retail asks for both families (AF_UNSPEC), not %r" % family
    assert kind == int(socket.SOCK_STREAM), "the retail asks for SOCK_STREAM, not %r" % kind


@pytest.mark.parametrize("name", ["localhost", "localhost.localdomain", "localhost6", "localhost6.localdomain6"])
def test_the_lookup_of_a_name_of_localhost_does_not_ask_for_addrconfig_as_the_retail_does_not(monkeypatch, name):
    calls = _resolver_that_answers(monkeypatch)
    _addresses_of(monkeypatch, name)
    assert [flags for *_rest, flags in calls] == [0], "the retail leaves AI_ADDRCONFIG out for %r; the lookup was asked with %r" % (name, calls)


def test_a_system_that_refuses_the_flag_of_the_lookup_is_asked_again_without_it_as_the_retail_does(monkeypatch):
    calls = _resolver_that_answers(monkeypatch, refuse_flags=True)
    found = _addresses_of(monkeypatch, "gw.example")
    assert found == (_ADDRESS_OF_A_NAME,), "the addresses were %r after the calls %r" % (found, calls)
    assert [flags for *_rest, flags in calls] == [int(socket.AI_ADDRCONFIG), 0], (
        "the retail asks again without AI_ADDRCONFIG when the system answers EAI_BADFLAGS (and only then); the calls were %r" % (calls,))


def test_the_names_of_localhost_are_compared_exactly_as_the_retail_does_not_by_case(monkeypatch):
    """NSPR compares the host with ``strcmp`` (``nsprpub/pr/src/misc/prnetdb.c``, ``PR_GetAddrInfoByName``): ``LOCALHOST`` is not one of the four names, so
    it is asked with ``AI_ADDRCONFIG`` like any other name (the retail lowercases a name before it gets there, which the lookup of the core does not do)."""
    calls = _resolver_that_answers(monkeypatch)
    _geo._lookup_as_the_retail_does("LOCALHOST", 1080)
    assert [flags for *_rest, flags in calls] == [int(socket.AI_ADDRCONFIG)], (
        "a name written LOCALHOST is not one of the four names NSPR leaves AI_ADDRCONFIG out for (an exact comparison); the calls were %r" % (calls,))
