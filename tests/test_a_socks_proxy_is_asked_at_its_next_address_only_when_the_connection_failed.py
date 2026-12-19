"""A SOCKS proxy whose name has several addresses is asked at the next address ONLY when the TCP connection to the previous one failed.

THE RULE, which is Firefox's and the one ``urllib3`` already applies to an HTTP or HTTPS proxy: the name of the proxy is looked up once per
measurement (``_geo._proxy_addresses``); the next address is tried only when the TCP connection to the previous one failed; once the
connection is open the SOCKS negotiation runs once, on that address, whatever happens after. PySocks alone does the opposite (it repeats
the whole negotiation on every address of a name), so the core hands it one literal at a time (``_geo._try_each_address``) and reads from the
exception chain whether the connection to the proxy failed (``_geo._tcp_to_proxy_failed``), because ``requests`` and ``urllib3`` hide the class
PySocks raised.

THE CASES, each on the real ``requests``, ``urllib3`` and PySocks over loopback, with no SOCKS double (the one gateway that speaks SOCKS is
the fake of ``tests/_tunnel_lab.py``, used where a tunnel must open; where it must not, the listener says nothing at all):

  * the first address refuses the TCP connection (nothing listens there) and the second is the gateway: the request goes on to the second and
    gets its answer; the gateway is sent its CONNECT once, or twice with the backup connection Firefox opens when the negotiation is slow
    (``_geo._SOCKS_BACKUP_AFTER``), never three times, and always to the same destination;
  * the first address accepts the TCP connection and closes it at once (a negotiation that fails): the request stops there, the probe has
    failed, and the first address is connected to once, or twice with that backup connection, never three times, and the second address is never
    connected to (a count per address, on the side of the listeners);
  * the lookup of the addresses itself: each address once in the order of the system, an IP literal with no lookup, a lookup that fails
    giving the name.

No outcome depends on a clock: a refusal and a close are events of the sockets, and the instants the listeners record only go into the messages.
Whether the backup connection was due cannot be read from the doubles (the instant a double sees a connection is the one at which its thread had
the CPU, and the instant the code reads a reply is the one of its own thread): the time and the order of the backup are proved on the function with
fake connections, in ``tests/test_a_socks_proxy_is_connected_to_as_the_browser_connects.py``.
"""
from __future__ import annotations

import socket
import threading
import time

import pytest

from _tunnel_lab import _REAL_PROXY_ADDRESSES, EXIT4, laboratory
from invisible_core import _geo
from invisible_core._proxy import parse_proxy, road_of

pytestmark = pytest.mark.unit

GATEWAY = "gateway.exit-test.invalid"


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


@pytest.fixture
def real_lookup(monkeypatch):
    """The real ``_geo._proxy_addresses``: the autouse fixture of ``conftest.py`` answers the name in its place."""
    monkeypatch.setattr(_geo, "_proxy_addresses", _REAL_PROXY_ADDRESSES)


def _ways(port: int, *addresses: str) -> list:
    """The proxies mappings of a SOCKS5 proxy at ``port``, one per address, as ``_probe_the_road`` builds them."""
    endpoint = parse_proxy({"server": "socks5://%s:%d" % (GATEWAY, port)})
    road = road_of(endpoint)
    return [_geo._proxies_for(endpoint, road, address=address) for address in addresses]


class _AcceptsAndCloses:
    """A listener on loopback that accepts every connection and closes it at once, and counts them: a proxy whose negotiation fails."""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self.port = self._sock.getsockname()[1]
        self.accepted = 0
        #: ``time.monotonic()`` of each accept: only for the messages of the tests.
        self.at: list = []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            self.accepted += 1
            self.at.append(time.monotonic())
            conn.close()

    def close(self) -> None:
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._sock.close()


class _Silent:
    """A listening socket at ``address`` on ``port`` that nobody accepts from: it says whether something connected to it."""

    def __init__(self, address: str, port: int) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind((address, port))
        self._sock.listen(8)
        self._sock.setblocking(False)

    def connected(self) -> bool:
        try:
            self._sock.accept()
        except BlockingIOError:
            return False
        return True

    def close(self) -> None:
        self._sock.close()


def test_the_next_address_is_asked_when_the_tcp_connection_to_the_first_was_refused(lab):
    gateway = lab.proxy("socks5", addresses=True, names=True)
    port = gateway.server_address[1]
    # 127.0.0.2 has nothing listening on the port of the gateway (which listens at 127.0.0.1 only): the connection is refused.
    ways = _ways(port, "127.0.0.2", "127.0.0.1")
    address, attempt = _geo._ask_one("v4", _geo._LITERAL_ECHOES["v4"][0], True, ways, None, 10.0, 15.0)
    saw = "the gateway was sent:\n%s\nthe attempt was %r" % (gateway.describe(), attempt)
    assert attempt is None and address == EXIT4, "the request did not go on to the second address after a refused connection: " + saw
    sent = gateway.connects()
    assert len({r.destination for r in sent}) == 1 and len(sent) in (1, 2), \
        "the gateway was sent %d CONNECT, to one destination, once or twice (the connection and its backup) and never three times: %s" % (len(sent), saw)


def test_the_next_address_is_not_asked_when_the_first_accepted_the_connection_and_the_negotiation_failed(lab):
    first = _AcceptsAndCloses()
    second = None
    try:
        second = _Silent("127.0.0.2", first.port)
        ways = _ways(first.port, "127.0.0.1", "127.0.0.2")
        address, attempt = _geo._ask_one("v4", _geo._LITERAL_ECHOES["v4"][0], True, ways, None, 10.0, 15.0)
        reached = second.connected()
        started = first.at[0] if first.at else 0.0
        saw = "the first address accepted %d connections (at +%s ms), the second was %sconnected to; the attempt was %r" % (
            first.accepted, ", ".join("%d" % round((at - started) * 1000) for at in first.at), "" if reached else "not ", attempt)
        assert address is None and attempt is not None, "a proxy that closes the connection during the negotiation gave an exit: " + saw
        assert first.accepted in (1, 2), "the first address was not connected to once, or twice with the backup connection of Firefox: " + saw
        assert not reached, "a failed negotiation on the first address went on to the second: " + saw
    finally:
        if second is not None:
            second.close()
        first.close()


def test_every_address_of_the_name_is_asked_once_in_the_order_of_the_system(monkeypatch, real_lookup):
    resolve = socket.getaddrinfo
    lookups = []

    def several(host, service, *args, **kwargs):
        if host == GATEWAY:
            lookups.append((host, service))
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, service))
                    for address in ("127.0.0.3", "127.0.0.2", "127.0.0.3", "127.0.0.1")]
        return resolve(host, service, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", several)
    found = _geo._proxy_addresses(parse_proxy({"server": "socks5://%s:1080" % GATEWAY}))
    assert found == ("127.0.0.3", "127.0.0.2", "127.0.0.1"), "the addresses were %r" % (found,)
    assert lookups == [(GATEWAY, 1080)], "the name was looked up %r" % (lookups,)


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
def test_an_ip_literal_is_its_own_address_and_is_not_looked_up(monkeypatch, real_lookup, host):
    lookups = []
    resolve = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: lookups.append(args) or resolve(*args, **kwargs))
    shown = "[%s]" % host if ":" in host else host
    found = _geo._proxy_addresses(parse_proxy({"server": "socks5://%s:1080" % shown}))
    assert found == (host,) and lookups == [], "the literal gave %r after the lookups %r" % (found, lookups)


def test_a_lookup_that_fails_gives_the_name_so_that_the_libraries_raise_what_they_did_before(monkeypatch, real_lookup):
    def failing(host, service, *args, **kwargs):
        raise socket.gaierror(-2, "no such name")

    monkeypatch.setattr(socket, "getaddrinfo", failing)
    assert _geo._proxy_addresses(parse_proxy({"server": "socks5://%s:1080" % GATEWAY})) == (GATEWAY,)
