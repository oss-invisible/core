"""A gateway that takes only names and keeps the tunnel of the IPv6 name open is asked that name as the browser asks it, however many addresses
its own name has: twice behind a SOCKS5 gateway (the connection and its backup), once behind an HTTP one.

THE SHAPE UNDER TEST: a residential gateway reached by a host name that has SEVERAL addresses (a name with several A records), that tunnels to
names and to nothing else (it refuses an address), and whose exit has no IPv6: the ``CONNECT`` it is sent for the name of the IPv6 echo is
taken and never answered, neither opened nor refused. The measurement asks that name, on port 443 and on port 80 (the twin of the probe),
beside every other probe. A probe is ONE request (``_geo._probe_through_proxy``) and behind a SOCKS5 gateway it is made on the connection
Firefox makes: when the TCP connection and the negotiation have not finished after the time of its backup (``_geo._SOCKS_BACKUP_AFTER``, the
250 ms of ``network.http.connection-retry-timeout``, ``modules/libpref/init/all.js:1197``; ``DnsAndConnectSocket.cpp:272-291``, ``:313-327``) a
second connection to the SAME address of the gateway is opened beside the first, and never a third. So the gateway must be sent each of those
``CONNECT`` exactly twice behind a SOCKS5 gateway (the first connection and the backup), and once behind an HTTP one.

WHY SEVERAL ADDRESSES MATTER: ``requests`` reached a SOCKS5 gateway through PySocks (``socks.create_connection``), which opens a fresh
connection to EACH address of the gateway's name in turn and, when the request on one of them fails (a held ``CONNECT`` ends by the timeout of
the request like any other failure), tries the next with the whole timeout again. The gateway was then sent the same ``CONNECT`` once per
address (four, here), and the wait of the probe was the sum of the waits. The backup connection of the browser goes to the same address and is
never a third. The test judges that, an outcome the gateway counts, and reads no clock.

THE OUTCOMES, each held by a case below, for a SOCKS5 gateway and for an HTTP ``CONNECT`` gateway alike:

  * every ``CONNECT`` the gateway took and never answered (a name and a port) was sent to it exactly as often as the browser sends it (twice
    behind a SOCKS5 gateway, once behind an HTTP one), and not once per address of its name;
  * the gateway was sent the ``CONNECT`` of the IPv6 name, held, so the case was made (the outcomes here are of that request and not of a
    measurement that never asked it);
  * the measurement returns, and what it says is the exit of a gateway that has IPv4 and no IPv6: ``v4`` is the address the IPv4 echo
    reports, ``v6`` is ``None``, the address a site sees is the IPv4 one, there is no error and no refusal.

THE HTTP CASE is green on the code before the change, and stays as the guard of the same outcome: urllib3 tries the addresses of the gateway
only until one connects, and then reads the tunnel once, so an HTTP gateway is sent each ``CONNECT`` once there. The SOCKS5 case is red on the
code before the change of the addresses (four ``CONNECT`` for each target, one per address) and on the code before the backup connection
(one).

THE FAKES are those of ``tests/_tunnel_lab.py`` (a gateway that follows a policy and records every request it is sent, with the names it
holds). The several addresses of the gateway are the resolver of the process (``socket.getaddrinfo``, replaced the way
``tests/test_concurrent_launches_measure_the_egress_once.py`` does) answering the name of the gateway with :data:`ADDRESSES` entries that all
reach it: ``requests``, urllib3 and PySocks resolve a host by that function and by no other. The gateway is called ``localhost`` because the
operating system resolves that name by itself, and PySocks connects to the name it was given.

The names of the code under test are read inside the tests: the file is collected on the code before the change too.
"""
from __future__ import annotations

import collections
import socket

import pytest

from _tunnel_lab import EXIT4, NAME6, laboratory
from invisible_core import _geo

#: How many addresses the name of the gateway has: "several", more than one so that a loop over them is a loop (a residential gateway name has
#: a handful of records).
ADDRESSES = 4

#: The name the gateway is reached by. The operating system resolves it (PySocks connects to the name, and the audit of the suite lets
#: loopback through); the process resolver is replaced for it only, to give it several addresses.
GATEWAY = "localhost"

pytestmark = pytest.mark.unit


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


def _the_gateway_has_several_addresses(monkeypatch, port: int) -> None:
    """The process resolves the name of the gateway to ``ADDRESSES`` entries, each of which reaches the gateway (the same loopback address
    N times: a gateway name whose records all lead to it), and every other name as it did."""
    resolve = socket.getaddrinfo

    def several(host, service, *args, **kwargs):
        if host == GATEWAY and service == port:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))] * ADDRESSES
        return resolve(host, service, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", several)


def _measure_behind_a_gateway_that_holds_the_ipv6_name(lab, monkeypatch, kind: str):
    """The exit of a session behind a gateway of ``kind`` that tunnels to names only and holds the name of the IPv6 echo.
    ``(the Exit, the gateway)``."""
    gateway = lab.proxy(kind, addresses=False, names=True, holds=(NAME6,))
    port = gateway.server_address[1]
    _the_gateway_has_several_addresses(monkeypatch, port)
    # No STUN server: the UDP exchange of the exit is not what these cases judge, and with none no datagram is sent anywhere.
    exit = _geo.measure_exit({"server": "%s://%s:%d" % (kind, GATEWAY, port)}, ())
    return exit, gateway


def _judge(exit, gateway, lab, sent_each: int) -> None:
    saw = "the exit was (seen, v4, v6) = %r with seen_error %r; the gateway was sent:\n%s" % (
        (exit.seen, exit.v4, exit.v6), exit.seen_error, gateway.describe())
    held = gateway.held()
    assert any(r.host == NAME6 and r.port == lab.echo.port for r in held), \
        "the gateway was never sent the CONNECT of the IPv6 name, so the case was not made: " + saw
    sent = collections.Counter((r.host, r.port) for r in held)
    again = {"%s:%d" % target: count for target, count in sent.items() if count != sent_each}
    assert not again, "a CONNECT the gateway holds was not sent to it exactly %d times (a count per target; more than that is once per address of its name, fewer is no backup connection): %r\n%s" % (sent_each, again, saw)
    assert exit.seen_error is None, "the exit was not seen behind a gateway that holds the IPv6 name: " + saw
    assert exit.v4 == EXIT4, "the IPv4 address of the exit is the one the IPv4 echo reports: " + saw
    assert exit.v6 is None, "a gateway whose exit has no IPv6 was declared an IPv6 exit: " + saw
    assert exit.seen == EXIT4, "the address a site sees is the IPv4 one: " + saw
    assert _geo.refusal_of(exit, True) is None, "a gateway that holds one name is not a refusal: " + saw


def test_behind_a_socks5_gateway_that_holds_the_ipv6_name_the_gateway_is_asked_it_twice_as_the_browser_connects(lab, monkeypatch):
    """The connection and its backup (``_geo._SOCKS_BACKUP_AFTER``): the CONNECT of each held target reaches the gateway twice, never a third time."""
    exit, gateway = _measure_behind_a_gateway_that_holds_the_ipv6_name(lab, monkeypatch, "socks5")
    _judge(exit, gateway, lab, 2)


def test_behind_an_http_gateway_that_holds_the_ipv6_name_the_gateway_is_asked_it_once(lab, monkeypatch):
    """Green on the code before the change: the guard of the outcome, not its proof."""
    exit, gateway = _measure_behind_a_gateway_that_holds_the_ipv6_name(lab, monkeypatch, "http")
    _judge(exit, gateway, lab, 1)
