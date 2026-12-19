"""The value of the ``udp`` field of a proxy declaration is decided in ONE place, and "WebRTC's UDP leaves by the exit" reads it there.

``Browser.setBrowserProxy`` (the launch) and ``Browser.setContextProxy`` (a context with a proxy of its own) carry ``udp``: the FINAL
verdict of the exit for a SOCKS5 road, ``unmeasured`` when it has none, no field for a road without a UDP relay
(:func:`invisible_core._udp_exit.udp_declared`). The engine relays WebRTC's UDP through the proxy only for ``coherent``
(``StealthPcUdpProxy.cpp``: ``Kind::Socks5``; every other proxy is ``Kind::Blocked``), and the core declares ``v4=none`` for an exit
without IPv4 only when that UDP leaves by the exit (:func:`invisible_core._udp_exit.webrtc_udp_leaves_by_the_exit`). That predicate is the
same rule as the field, read, not a third copy of it: this file pins that the three agree on every road and every verdict, and that the
two commands do not carry a rule of their own.
"""
from __future__ import annotations

import inspect

import pytest

from invisible_core import _udp_exit, environment
from invisible_core._exit import Exit, UdpProbe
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
    """For every road and every probe: the ``udp`` field of the context command, the one of the launch command (given the verdict of the
    exit) and the predicate agree, and the declaration has ``v4=none`` exactly when the exit has no IPv4 and the predicate holds."""
    proxy, exit = PROXIES[name], _exit(PROBES[probe][0])
    in_context = context_proxy_command(proxy, exit).get("udp")
    at_launch = launch_proxy_command(proxy, udp_exit=exit.udp_verdict).get("udp")
    assert in_context == at_launch, "the two commands say %r and %r of the same exit" % (in_context, at_launch)
    assert _udp_exit.webrtc_udp_leaves_by_the_exit(proxy, exit) is (in_context == "coherent")
    declared = declared_network(7, exit, proxy=proxy)
    assert (declared.v4 == "none") is (exit.has_no_ipv4 and _udp_exit.webrtc_udp_leaves_by_the_exit(proxy, exit))
    assert declared.v6 is True


def test_the_two_commands_carry_no_rule_of_the_field_of_their_own():
    """Not a third copy, not a second one: the commands ask :func:`udp_declared`, they do not test the road or write ``unmeasured``."""
    for function in (context_proxy_command, launch_proxy_command, _udp_exit._command):
        source = inspect.getsource(function)
        assert "UNMEASURED" not in source, "%s decides the udp field itself" % function.__name__
        assert "udp_relay" not in source or function is launch_proxy_command, "%s tests the road itself" % function.__name__
        assert "udp_declared" in source or function is launch_proxy_command   # the launch's goes through ``_command``
    assert inspect.getsource(_udp_exit).count("(verdict or UNMEASURED) if road_of(endpoint).udp_relay else None") == 1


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
