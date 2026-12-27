"""The UDP verdict of a SOCKS5 proxy is judged per address family against the exit the session measured.

A home line has one address per family. ``coherent`` is said ONLY when the relay carries every family the exit has with the SAME
address, carries no family the exit lacks, and carries at least one. A refusal or another address is ``no``; a silence, a closed
connection or an error is ``unmeasured`` (the engine acts on ``coherent`` alone, so ``unmeasured`` is ``no`` to it and stays for the
report). The measurement asks a STUN server by IPv4 literal (ATYP 1) and one by IPv6 literal (ATYP 4) in the same association.

Hermetic: a fake SOCKS5 gateway with a UDP relay and STUN responders on loopback (``_udp_gateway.py``). The IPv6 destination a test
asks is a documentation address (3fff::/20) that the gateway maps to a responder on 127.0.0.1.
"""
from __future__ import annotations

import pytest

from _exit_support import EXIT6
from _udp_gateway import FakeStun, UdpGateway

from invisible_core import _udp_exit

pytestmark = pytest.mark.unit

#: The final values of the verdict, as the engine reads them in the ``udp`` field. Written out here (not imported from
#: ``invisible_core._exit``, which the code before the change lacks) so that the file is collected on that code.
COHERENT, NO, UNMEASURED = "coherent", "no", "unmeasured"

V4 = "203.0.113.7"
OTHER4 = "198.51.100.4"
OTHER6 = "3fff:0:9:9::1"
STUN6 = ("3fff::1", 3478)
FAST = dict(schedule=(0.0, 0.15, 0.3), budget=1.2)


@pytest.fixture
def stuns():
    made = []

    def make(mapped, **kw):
        stun = FakeStun(mapped, **kw)
        made.append(stun)
        return stun

    yield make
    for stun in made:
        stun.close()


def _two_families(stuns, mapped4=V4, mapped6=EXIT6):
    """A relay that reaches an IPv4 STUN (twice, by address) and an IPv6 one (by the documentation literal), and the list of servers."""
    v4 = [stuns(mapped4), stuns(mapped4)]
    v6 = stuns(mapped6)
    servers = ["%s:%d" % s.address for s in v4] + [_udp_exit.server_text(STUN6)]
    return servers, {STUN6: v6.address}


def _verdict(gateway, servers, v4, v6, **kw):
    # A family the exit lacks is waited for only until the window of the exchange closes, counted from its start, which a
    # loaded runner can outlast: when the relay carries that family, it delivers its answer before the others, so the
    # verdict reads it whenever it comes.
    asked = {6 if server.startswith("[") else 4 for server in servers}
    has = {family for family, address in ((4, v4), (6, v6)) if address is not None}
    carried = {4, 6} if gateway.v6_destinations else {4}
    gateway.first_family = next(iter((asked - has) & carried), None)
    return _udp_exit.measure_udp_exit(gateway.proxy, v4, v6, udp_stun_servers=servers, **FAST, **kw)


def test_an_exit_with_both_families_and_a_relay_that_carries_both_with_the_same_addresses_is_coherent(stuns):
    servers, v6_map = _two_families(stuns)
    with UdpGateway(v6_destinations=v6_map) as gw:
        assert _verdict(gw, servers, V4, EXIT6) == COHERENT
        asked_v6 = [d for d in gw.datagrams if d[0] == STUN6[0]]
    assert asked_v6, "the IPv6 server was asked by an IPv6 literal (ATYP 4)"


def test_an_exit_with_ipv6_and_a_relay_that_carries_only_ipv4_is_no(stuns):
    """A dual-stack network that filters UDP over IPv6: the page would see an IPv4 srflx and no IPv6 one. The old comparison against
    the IPv4 exit alone said ``coherent``."""
    servers, _ = _two_families(stuns)
    with UdpGateway() as gw:     # the IPv6 destination is recorded and goes nowhere
        assert _verdict(gw, servers, V4, EXIT6) == NO


def test_an_exit_with_ipv4_only_and_a_relay_that_also_shows_ipv6_is_no(stuns):
    """A family the exit does not have must not appear."""
    servers, v6_map = _two_families(stuns)
    with UdpGateway(v6_destinations=v6_map) as gw:
        assert _verdict(gw, servers, V4, None) == NO


@pytest.mark.parametrize("mapped4,mapped6", [(OTHER4, EXIT6), (V4, OTHER6)], ids=["ipv4-differs", "ipv6-differs"])
def test_a_family_that_leaves_from_another_address_is_no(stuns, mapped4, mapped6):
    servers, v6_map = _two_families(stuns, mapped4, mapped6)
    with UdpGateway(v6_destinations=v6_map) as gw:
        assert _verdict(gw, servers, V4, EXIT6) == NO


def test_an_exit_with_ipv6_only_and_a_relay_that_carries_ipv6_only_is_coherent(stuns):
    v6 = stuns(EXIT6)
    with UdpGateway(v6_destinations={STUN6: v6.address}) as gw:
        assert _verdict(gw, [_udp_exit.server_text(STUN6)], None, EXIT6) == COHERENT


def test_an_exit_with_ipv4_only_keeps_the_old_answer_over_ipv4(stuns):
    servers = ["%s:%d" % stuns(V4).address, "%s:%d" % stuns(V4).address]
    with UdpGateway() as gw:
        assert _verdict(gw, servers, V4, None) == COHERENT


def test_the_ipv6_address_is_compared_after_normalisation(stuns):
    servers, v6_map = _two_families(stuns)
    with UdpGateway(v6_destinations=v6_map) as gw:
        assert _verdict(gw, servers, V4, EXIT6.upper().replace("::ABCD", ":0:0:0:ABCD")) == COHERENT


# --- the derivation, without a socket -------------------------------------------------------------------------------------


@pytest.mark.parametrize("probe,v4,v6,expected", [
    (None, V4, EXIT6, None),                                                # no relay on the road: nothing is declared
    (("refused",), V4, EXIT6, NO),
    (("silent",), V4, EXIT6, UNMEASURED),
    (("closed",), V4, None, UNMEASURED),
    (("error",), V4, None, UNMEASURED),
    (("mapped", V4, EXIT6), V4, EXIT6, COHERENT),
    (("mapped", V4, None), V4, EXIT6, NO),                          # the relay lacks a family the exit has
    (("mapped", None, EXIT6), V4, EXIT6, NO),
    (("mapped", V4, EXIT6), V4, None, NO),                          # the relay shows a family the exit lacks
    (("mapped", V4, None), None, EXIT6, NO),                        # the exit is IPv6-only, the relay shows IPv4
    (("mapped", V4, None), V4, None, COHERENT),
    (("mapped", V4, None), None, None, UNMEASURED),              # nothing is known of the exit: nothing to compare
    (("mapped", None, None), V4, None, UNMEASURED),
])
def test_the_verdict_is_derived_from_the_probe_and_the_exit(probe, v4, v6, expected):
    """``probe`` is the arguments of a ``UdpProbe`` (``None``: no relay); the class is imported here, where it is used."""
    from invisible_core._exit import Exit, UdpProbe, udp_verdict_of, Forms, UNMEASURED
    probe = UdpProbe(*probe) if probe is not None else None
    assert udp_verdict_of(probe, v4, v6) == expected
    assert Exit(None, v4, v6, probe, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None).udp_verdict == expected, "the verdict reads the addresses of the exit, not `seen`"


def test_the_servers_take_ipv6_in_brackets_and_the_error_names_both_forms():
    assert _udp_exit.stun_servers(["[3fff::1]:3478"]) == (("3fff::1", 3478),)
    with pytest.raises(ValueError) as refused:
        _udp_exit.stun_servers(["stun.example.org:3478"])
    message = str(refused.value)
    assert "udp_stun_servers" in message and '"ip:port"' in message and '"[ipv6]:port"' in message
