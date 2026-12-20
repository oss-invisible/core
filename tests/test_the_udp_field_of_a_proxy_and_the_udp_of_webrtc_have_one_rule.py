"""The ``udp`` of the road of a proxy declaration is decided in ONE place, and "WebRTC's UDP leaves by the exit" reads it there.

``Browser.setBrowserProxy`` (the launch) and ``Browser.setContextProxy`` (a context with a proxy of its own) carry the road of the exit,
and its ``udp`` is ``whole`` when the verdict of the exit is ``coherent`` and ``none`` for anything else (:attr:`Exit.udp_road`, through
:meth:`Exit.to_road`). The engine relays WebRTC's UDP through the proxy only for a SOCKS5 proxy and ``whole`` (``udpFlagFor`` of
``SessionRoute.js``; ``StealthPcUdpProxy.cpp``: ``Kind::Socks5``; every other proxy is ``Kind::Blocked``), and the core declares
``v4=none`` for an exit without IPv4 whatever that UDP does (CHANGED, was "only when that UDP leaves by the exit": the engine 77 gives the IPv6
host entry from the exit with or without UDP, and a retail line with IPv6 only has no IPv4 host candidate; the declaration no longer reads
:func:`invisible_core._udp_exit.webrtc_udp_leaves_by_the_exit`). That predicate is the same rule as the road, read, not a third copy of it: this file pins that the three agree on every road and every
verdict, and that the two commands do not carry a rule of their own.
"""
from __future__ import annotations

import inspect

import pytest

from invisible_core import _udp_exit, environment
from invisible_core._exit import Exit, UdpProbe, Forms, UNMEASURED
from invisible_core._proxy import parse_proxy, road_of
from invisible_core._udp_exit import context_proxy_command, launch_proxy_command
from invisible_core._webrtc_network import declared_network, network_to_declare
from invisible_core.launch import build_launch_env

pytestmark = pytest.mark.unit

V4 = "203.0.113.7"
V6 = "3fff:0:1:2::abcd"

PROXIES = {
    "http": {"server": "http://192.0.2.1:8080"},
    "https": {"server": "https://192.0.2.1:8443"},
    "socks4": {"server": "socks4://192.0.2.3:1080"},
    "socks5": {"server": "socks5://192.0.2.3:1080"},
}

#: (probe, the verdict it means on an exit with IPv6 only)
PROBES = {
    "none": (None, None),
    "coherent": (UdpProbe("mapped", None, V6), "coherent"),
    "other address": (UdpProbe("mapped", None, "3fff:0:1:3::1"), "no"),
    "refused": (UdpProbe("refused"), "no"),
    "silent": (UdpProbe("silent"), "unmeasured"),
}


def _exit(probe) -> Exit:
    # The facts of the road (``forms``, ``stable``) are passed by name when ``Exit`` has them, so the file is collected on the code
    # before them too, where its tests fail.
    facts = {}
    if "forms" in inspect.signature(Exit).parameters:
        from invisible_core._exit import UNMEASURED, Forms
        facts = {"forms": Forms(UNMEASURED, UNMEASURED, UNMEASURED), "stable": None}
    return Exit(V6, None, V6, probe, None, **facts)


def test_a_launch_with_no_proxy_has_its_udp_by_the_exit():
    assert _udp_exit.webrtc_udp_leaves_by_the_exit(None, _exit(None)) is True
    assert _udp_exit.webrtc_udp_leaves_by_the_exit({}, _exit(None)) is True
    assert _udp_exit.webrtc_udp_leaves_by_the_exit({"server": "direct://"}, _exit(None)) is True


@pytest.mark.parametrize("name", ["http", "https", "socks4"])
@pytest.mark.parametrize("probe", list(PROBES))
def test_a_proxy_that_has_no_udp_relay_never_has_its_udp_by_the_exit(name, probe):
    """HTTP, HTTPS and SOCKS4 are ``Kind::Blocked`` to the engine, whatever a (never made) probe says."""
    assert _udp_exit.webrtc_udp_leaves_by_the_exit(PROXIES[name], _exit(PROBES[probe][0])) is False


@pytest.mark.parametrize("probe,leaves", [("coherent", True), ("other address", False), ("refused", False), ("silent", False), ("none", False)])
def test_a_socks5_has_its_udp_by_the_exit_only_when_its_relay_is_coherent(probe, leaves):
    exit = _exit(PROBES[probe][0])
    assert exit.udp_verdict == (PROBES[probe][1] if probe != "none" else None)
    assert _udp_exit.webrtc_udp_leaves_by_the_exit(PROXIES["socks5"], exit) is leaves


@pytest.mark.parametrize("name", list(PROXIES))
@pytest.mark.parametrize("probe", list(PROBES))
def test_the_two_commands_the_predicate_and_the_declaration_read_one_rule(name, probe):
    """For every road and every probe: the ``udp`` of the road of the context command, the one of the launch command (given the exit) and
    the predicate agree (the predicate reads that same line of ``to_road``: a road with a relay and a coherent verdict), and the declaration has ``v4=none`` exactly when
    the exit has no IPv4, whatever the predicate says (CHANGED, was "and the predicate holds")."""
    proxy, exit = PROXIES[name], _exit(PROBES[probe][0])
    in_context = context_proxy_command(proxy, exit)["road"]["exit"]["udp"]
    method, launch = launch_proxy_command(proxy, exit=exit)
    at_launch = launch["road"]["exit"]["udp"]
    assert method == "Browser.setBrowserProxy" and "udp" not in launch
    assert in_context == at_launch, "the two commands say %r and %r of the same exit" % (in_context, at_launch)
    assert _udp_exit.webrtc_udp_leaves_by_the_exit(proxy, exit) is (in_context == "whole")
    assert in_context == exit.to_road(road_of(parse_proxy(proxy)))["exit"]["udp"]
    declared = declared_network(7, exit, proxy=proxy)
    assert (declared.v4 == "none") is exit.has_no_ipv4
    assert declared.v6 is True


def test_the_two_commands_carry_no_rule_of_the_field_of_their_own():
    """Not a third copy, not a second one: the commands ask :meth:`Exit.to_road`, they do not test the road or write ``whole`` / ``none``
    / ``unmeasured``; and the rule that turns a verdict into the road is ONE line of ``_exit`` that the predicate reads."""
    for function in (context_proxy_command, launch_proxy_command):
        source = inspect.getsource(function)
        assert "to_road" in source, "%s does not take the road from the exit" % function.__name__
        for word in ("UNMEASURED", "udp_relay", '"whole"', '"none"'):
            assert word not in source.split('"""')[2], "%s decides the udp of the road itself (%s)" % (function.__name__, word)
    from invisible_core import _exit
    assert inspect.getsource(_exit).count('"whole" if self.udp_verdict == COHERENT else "none"') == 1
    assert inspect.getsource(_exit).count('road.udp_relay and self.udp_road == "whole"') == 1
    assert "to_road" in inspect.getsource(_udp_exit.webrtc_udp_leaves_by_the_exit)


def test_the_proxy_and_the_exit_flag_have_no_default():
    """A caller that has not said the road, or has not asked the exit, has no declaration to make: a ``TypeError``, never the old rule."""
    for function in (declared_network, network_to_declare):
        parameter = inspect.signature(function).parameters["proxy"]
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY and parameter.default is inspect.Parameter.empty
        with pytest.raises(TypeError):
            function(7, _exit(None))
    parameter = inspect.signature(build_launch_env).parameters["exit_has_no_ipv4"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY and parameter.default is inspect.Parameter.empty
    with pytest.raises(TypeError):
        build_launch_env({}, base_env={})


def test_the_variable_is_one_of_the_registry_and_the_core_writes_it():
    assert environment.EXIT_HAS_NO_IPV4 == "STEALTHFOX_EXIT_HAS_NO_IPV4"
    assert environment.EXIT_HAS_NO_IPV4 in environment.HANDOFFS and environment.EXIT_HAS_NO_IPV4 in environment.READ
    assert build_launch_env({}, base_env={}, exit_has_no_ipv4=True).get(environment.EXIT_HAS_NO_IPV4) == "1"
    assert environment.EXIT_HAS_NO_IPV4 not in build_launch_env({}, base_env={}, exit_has_no_ipv4=False)
