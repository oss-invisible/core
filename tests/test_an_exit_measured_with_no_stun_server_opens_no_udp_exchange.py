"""``measure_exit(proxy, ())`` measures the addresses and opens no UDP exchange.

A caller that only compares addresses (the periodic check that the exit of a session still holds) has no use for the UDP verdict, and
the exchange costs a UDP ASSOCIATE at the proxy and, when the relay is silent, the schedule of nICEr. With no STUN server the core asks
none: ``Exit.udp`` is ``None`` and the proxy never sees an ASSOCIATE; the addresses are measured as always. With the list of the session
(the positive beside the negative) the same gateway sees the ASSOCIATE and the exit carries the probe.

Hermetic: the fake SOCKS5 gateway of ``_udp_gateway.py`` on loopback; the echoes are answered by ``_exit_support.echoes`` with
documentation addresses (203.0.113.0/24).
"""
from __future__ import annotations

import pytest

from _exit_support import echoes
from _udp_gateway import FakeStun, UdpGateway

from invisible_core import _geo, _udp_exit

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

V4 = "203.0.113.7"


def test_no_server_asked_no_association_and_the_addresses_are_measured(monkeypatch):
    echoes(monkeypatch, seen=V4, v4=V4)
    with UdpGateway() as gw:
        measured = _geo.measure_exit(gw.proxy, ())
        associates = gw.associates
    assert associates == 0, "an exchange was opened with no server to ask"
    assert measured.udp is None and measured.udp_verdict is None
    assert measured.v4 == V4 and measured.seen == V4 and measured.v6 is None


def test_the_list_of_the_session_opens_the_exchange_on_the_same_gateway(monkeypatch):
    echoes(monkeypatch, seen=V4, v4=V4)
    stun = FakeStun(V4)
    try:
        with UdpGateway() as gw:
            measured = _geo.measure_exit(gw.proxy, _udp_exit.stun_servers(["%s:%d" % stun.address]))
            associates = gw.associates
    finally:
        stun.close()
    assert associates == 1, "the exchange of the list was not opened"
    assert measured.udp is not None and measured.v4 == V4 and measured.seen == V4
