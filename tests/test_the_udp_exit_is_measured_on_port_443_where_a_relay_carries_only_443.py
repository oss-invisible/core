"""A relay that carries UDP to port 443 only is measured ``coherent`` with the default servers: the road of its exit is ``whole``.

A class of real SOCKS5 providers grants the UDP association and carries datagrams to port 443 and to no other. The default STUN servers
(``_udp_exit.DEFAULT_STUN_SERVERS``) are asked on port 3478, the port the operator documents, and also on port 443. With only the 3478
servers such a relay answered nothing, the verdict was ``unmeasured`` and the road ``none``. With the default servers the relay carries the
443 ones, a Binding response comes back for each family, and the verdict is ``coherent`` and the road ``whole``.

Hermetic: loopback only. The gateway maps every default destination (IPv4 by ATYP 1, IPv6 by ATYP 4) to a ``FakeStun`` on 127.0.0.1, and
its relay forwards only port 443, so the 3478 destinations are asked, recorded, and dropped. The exchange is the product's own
(``probe_udp_exit``: the schedule and the end of nICEr, no schedule or budget given here); the test has no seconds, only outcomes.
"""
from __future__ import annotations

import pytest

from _exit_support import EXIT6
from _udp_gateway import FakeStun, UdpGateway
from invisible_core import _proxy, _udp_exit
from invisible_core._exit import UNMEASURED, Exit, Forms, UdpProbe, udp_verdict_of

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]

V4 = "203.0.113.7"


def test_a_relay_that_carries_udp_to_port_443_only_is_coherent_and_whole_with_the_default_servers():
    stun4, stun6 = FakeStun(V4), FakeStun(EXIT6)
    try:
        defaults = _udp_exit.stun_servers(None)
        v4_map = {s: stun4.address for s in defaults if ":" not in s[0]}
        v6_map = {s: stun6.address for s in defaults if ":" in s[0]}
        with UdpGateway(only_ports=(443,), v4_destinations=v4_map, v6_destinations=v6_map) as gw:
            endpoint = _proxy.parse_proxy(gw.proxy)
            probe = _udp_exit.probe_udp_exit(endpoint, defaults, wanted=lambda: frozenset({4, 6}))
            gw.wait_until(lambda d: {(h, p) for h, p, _ in d} >= set(defaults), "a datagram to every default server")
            asked = {(h, p) for h, p, _ in gw.datagrams}
        assert isinstance(probe, UdpProbe)
        verdict = udp_verdict_of(probe, V4, EXIT6)
        assert verdict == "coherent", "a relay that carries only 443 answered nothing to the default servers: %r (verdict %r)" % (probe, verdict)
        exit = Exit(EXIT6, V4, EXIT6, probe, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None)
        road = exit.to_road(_proxy.road_of(endpoint))["exit"]["udp"]
        assert road == "whole", "the road of a relay measured coherent was %r, not whole" % (road,)
        assert asked >= set(defaults), "the 443 entries are an addition: every default server is asked, 3478 ones included; asked %r" % (sorted(asked),)
        assert stun4.requests >= 1 and stun6.requests >= 1, (
            "the relay forwarded %d request(s) to the IPv4 responder and %d to the IPv6 one; each family needed one over port 443"
            % (stun4.requests, stun6.requests))
    finally:
        stun4.close()
        stun6.close()
