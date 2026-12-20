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

import socket
import threading
from typing import Dict, List, NamedTuple

import pytest

from _exit_support import echoes
from _tunnel_lab import _REAL_PROXY_ADDRESSES, _REAL_HTTP_GET, laboratory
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
