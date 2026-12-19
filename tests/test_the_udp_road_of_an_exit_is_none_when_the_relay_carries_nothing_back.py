"""``Exit.udp_road`` is ``whole`` exactly when the relay of the proxy carries what the exit has, and ``none`` in every other case.

``udp_road`` is DERIVED from the verdict of the UDP exchange (``udp_verdict == "coherent"``), never stored; the line C4 is ``udp_road == "none"``.
The exchange here is the real one of ``_udp_exit`` (``probe_udp_exit``: UDP ASSOCIATE, then a STUN Binding request with the retransmissions of the
schedule) through a SOCKS5 gateway on loopback (``tests/_udp_gateway.py``) and STUN responders on loopback; the schedule is a short one of
the same shape as the real one. Two classes of proxy that grant the association and carry nothing back:

  * a relay that swallows every datagram (a firewall that drops UDP): ``silent``;
  * a relay that carries UDP to port 443 and to no other (two of the providers of the survey): the STUN servers of the measurement are not
    on 443, so every datagram of the exchange goes nowhere. The responders of the laboratory listen on a port of the system's choosing, which
    is not 443, and the relay of the second case forwards only 443.

The controls: a relay that carries everything, and one that carries the port the servers listen on, are ``whole``.
"""
from __future__ import annotations

import inspect

import pytest

from _udp_gateway import FakeStun, UdpGateway
from invisible_core import _proxy, _udp_exit
from invisible_core._exit import Exit

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]

EXIT = "203.0.113.7"
#: The same shape as the real schedule, shorter: three transmissions and the end.
SCHEDULE = (0.0, 0.1, 0.2)
END = 0.8


@pytest.fixture
def stuns():
    made = [FakeStun(EXIT), FakeStun(EXIT)]
    yield made
    for stun in made:
        stun.close()


def _road_through(gateway, stuns):
    """The exit of a proxy whose TCP exit is ``EXIT``, with the UDP exchange of the measurement run through ``gateway``: ``(probe, exit)``."""
    servers = _udp_exit.stun_servers(["%s:%d" % s.address for s in stuns])
    endpoint = _proxy.parse_proxy(gateway.proxy)
    probe = _udp_exit.probe_udp_exit(endpoint, servers, END, SCHEDULE, lambda: frozenset({4}))
    return probe, Exit(EXIT, EXIT, None, probe, None, **_facts())


def _facts() -> dict:
    """The facts of the road (``forms``, ``stable``), passed by name when ``Exit`` has them, so the file is collected on the code before
    them too, where its tests fail."""
    if "forms" not in inspect.signature(Exit).parameters:
        return {}
    from invisible_core._exit import UNMEASURED, Forms
    return {"forms": Forms(UNMEASURED, UNMEASURED, UNMEASURED), "stable": None}


def test_a_relay_that_grants_the_association_and_swallows_every_datagram_is_a_road_with_no_udp(stuns):
    with UdpGateway(silent=True) as gateway:
        probe, exit = _road_through(gateway, stuns)
        assert gateway.associates == 1, "the association was granted"
    assert probe.outcome == "silent"
    assert exit.udp_road == "none"


def test_a_relay_that_carries_udp_to_port_443_only_is_a_road_with_no_udp_for_the_servers_of_the_measurement(stuns):
    ports = {s.address[1] for s in stuns}
    assert 443 not in ports, "the responders of the laboratory must not be on the port the relay carries"
    with UdpGateway(only_ports=(443,)) as gateway:
        probe, exit = _road_through(gateway, stuns)
        gateway.wait_until(lambda d: {p for _, p, _ in d} >= ports, "a datagram to each responder")
        assert gateway.associates == 1 and gateway.datagrams, "the association was granted and the datagrams were sent"
    assert probe.outcome == "silent", "nothing came back from a relay that carries only 443: %r" % (probe,)
    assert all(s.requests == 0 for s in stuns), "a datagram reached a responder through a relay that carries only 443"
    assert exit.udp_road == "none"


def test_a_relay_that_carries_everything_is_a_whole_road(stuns):
    with UdpGateway() as gateway:
        probe, exit = _road_through(gateway, stuns)
    assert probe.outcome == "mapped"
    assert exit.udp_road == "whole"


def test_a_relay_that_carries_the_port_of_the_servers_is_a_whole_road(stuns):
    """The control of the case above: the same gateway option, with the port the responders are on, carries them."""
    with UdpGateway(only_ports=tuple(s.address[1] for s in stuns)) as gateway:
        _, exit = _road_through(gateway, stuns)
    assert exit.udp_road == "whole"


def test_a_relay_that_answers_from_another_address_is_a_road_with_no_udp(stuns):
    """``coherent`` is the verdict of a relay that carries the exit the exit has: a relay that leaves from another address is not whole."""
    other = [FakeStun("198.51.100.4"), FakeStun("198.51.100.4")]
    try:
        with UdpGateway() as gateway:
            _, exit = _road_through(gateway, other)
    finally:
        for stun in other:
            stun.close()
    assert exit.udp_road == "none"


def test_a_proxy_with_no_relay_has_no_udp_road():
    """No exchange was made (an exit of an HTTP proxy has ``udp`` None): the road carries no UDP."""
    assert Exit(EXIT, EXIT, None, None, None, **_facts()).udp_road == "none"
