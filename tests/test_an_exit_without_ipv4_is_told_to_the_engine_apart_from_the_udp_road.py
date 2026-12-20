"""That the exit of a session has no IPv4 is one fact, and the engine is told it twice: the exit has no IPv4 (``STEALTHFOX_EXIT_HAS_NO_IPV4=1``) and the machine has no IPv4 adapter (``v4=none`` of ``STEALTHFOX_WEBRTC_NETWORK``), on every road.

The known-bad input: an exit with IPv6 only (behind a proxy) cannot reach the IPv4 literal of the DNS-over-HTTPS bootstrap, and the
engine learned it from ONE field, the ``v4=none`` of ``STEALTHFOX_WEBRTC_NETWORK``. The first correction told it apart in its own variable
and kept ``v4=none`` for the roads where WebRTC's UDP leaves by the exit (no proxy, or a SOCKS5 whose relay was measured ``coherent``),
because the IPv6 host address of a PeerConnection then depended on a STUN binding. That reason is gone: since the engine 77 the IPv6 host
entry is a fact of the road, born from the exit with or without UDP (``StealthExitReflex.cpp``, ``StealthExitFamily.cpp``). A retail
Firefox on a line with IPv6 only has no IPv4 host candidate, and the declared machine of a session behind an HTTP, HTTPS or SOCKS5 proxy
without a coherent UDP relay kept a private IPv4 address that its exit does not have: a page read one host candidate more than retail.

The rule now (CHANGED, was "``v4=none`` only where the UDP leaves by the exit"; the source of the change is the engine 77 above and the
retail behaviour on a line with IPv6 only): the declaration has ``v4=none`` exactly when the exit has no IPv4, on every road; the exit's own
absence of IPv4 is ``STEALTHFOX_EXIT_HAS_NO_IPV4=1``, written by the environment builder from the exit alone, on every road. Whenever it is
``1`` the declaration says ``v6=1``: an exit without any family never carries it.

The boundary is what the session builders compose and the engine reads: the core's ``build_launch_plan`` for a direct launch (a hand-made
``SessionGeo``), and for a proxied one the pair the wrapper calls, ``network_to_declare`` and ``build_launch_env``, given the proxy and the
exit as the version of the code under test asks for them (the old code has neither the ``proxy`` nor the ``exit_has_no_ipv4`` keyword;
this file composes its environment by their names when they exist, so it runs on the code before the change and fails there by assertion).
The environment is read with ``.get``. Nothing here asks a network: the exits are made by hand with documentation addresses.
"""
from __future__ import annotations

import inspect
import re

import pytest

from invisible_core import _geo, build_launch_plan
from invisible_core._exit import Exit, UdpProbe
from invisible_core._geo import SessionGeo
from invisible_core.launch import build_launch_env
from invisible_core._webrtc_network import network_to_declare

pytestmark = pytest.mark.unit

NO_IPV4 = "STEALTHFOX_EXIT_HAS_NO_IPV4"
NETWORK = "STEALTHFOX_WEBRTC_NETWORK"
SEED = 42
V4 = "203.0.113.7"
V6 = "3fff:0:1:2::abcd"      # RFC 9637: global unicast, so a home IPv6 exit to the core

_FORM = re.compile(r"^v4=(none|\d+\.\d+\.\d+\.\d+);v6=([01])$")


def _exit(v4, v6, udp=None) -> Exit:
    # The facts of the road (``forms``, ``stable``) are passed by name when ``Exit`` has them, as the environment above is composed,
    # so the file runs on the code before them too.
    facts = {}
    if "forms" in inspect.signature(Exit).parameters:
        from invisible_core._exit import UNMEASURED, Forms
        facts = {"forms": Forms(UNMEASURED, UNMEASURED, UNMEASURED), "stable": None}
    return Exit(v4 or v6, v4, v6, udp, None, **facts)


#: The four exits of a session. ``relay`` is the probe a SOCKS5 relay that carries exactly the families of the exit would report.
EXITS = {
    "dual stack": (V4, V6),
    "ipv4 only": (V4, None),
    "ipv6 only": (None, V6),
    "no family": (None, None),
}

#: The roads. ``proxy`` is what the launch is given; ``udp`` says what the UDP probe saw ("coherent" is the probe of a relay that
#: carries the families of the exit, "refused" and "silent" are a SOCKS5 whose verdict is ``no`` and ``unmeasured``, ``None``: no relay).
ROADS = {
    "direct": (None, None),
    "http proxy": ({"server": "http://192.0.2.1:8080"}, None),
    "socks5 with a coherent relay": ({"server": "socks5://192.0.2.3:1080"}, "coherent"),
    "socks5 with a verdict no": ({"server": "socks5://192.0.2.3:1080"}, "refused"),
    "socks5 with a verdict unmeasured": ({"server": "socks5://192.0.2.3:1080"}, "silent"),
}


def _the_exit(exit_name, udp_name) -> Exit:
    v4, v6 = EXITS[exit_name]
    if udp_name is None:
        probe = None
    elif udp_name == "coherent":
        probe = UdpProbe("mapped", v4, v6)
    else:
        probe = UdpProbe(udp_name)
    return _exit(v4, v6, probe)


def _compose(monkeypatch, tmp_path, proxy, exit):
    """The environment a session of this road and this exit starts the engine with, from the entry the session builders use."""
    if proxy is None:
        monkeypatch.setattr(_geo, "prepare_session_geo",
                            lambda tz, p, locale, _exit=exit, **_kw: SessionGeo("America/New_York", _exit))
        plan = build_launch_plan(SEED, profile_dir=tmp_path, binary_path="firefox", timezone="America/New_York")
        return plan.env
    declare = {"proxy": proxy} if "proxy" in inspect.signature(network_to_declare).parameters else {}
    build = {"exit_has_no_ipv4": exit.has_no_ipv4} if "exit_has_no_ipv4" in inspect.signature(build_launch_env).parameters else {}
    return build_launch_env({}, network_declared=network_to_declare(SEED, exit, **declare), base_env={}, **build)


def _declared(env):
    match = _FORM.match(env.get(NETWORK, ""))
    assert match, "the declaration is not the two fields the engine reads: %r" % env.get(NETWORK)
    return match.group(1), match.group(2)


@pytest.fixture(autouse=True)
def _a_host_with_no_declaration(monkeypatch):
    """The direct launch starts from ``os.environ``: nothing of the host's about the network is there."""
    monkeypatch.delenv(NO_IPV4, raising=False)
    monkeypatch.delenv(NETWORK, raising=False)


# --- the roads that were wrong -------------------------------------------------------------------------------------------------


def test_a_direct_launch_on_an_exit_with_ipv6_only_declares_v4_none(monkeypatch, tmp_path):
    """The road where the declaration was right and stays so: the exit has no IPv4, so the adapter has none."""
    env = _compose(monkeypatch, tmp_path, None, _the_exit("ipv6 only", None))
    assert env.get(NETWORK) == "v4=none;v6=1", env.get(NETWORK)


def test_an_exit_with_ipv6_only_behind_an_http_proxy_declares_v4_none_and_the_engine_is_told_it_has_no_ipv4(monkeypatch, tmp_path):
    """CHANGED (was "keeps the private address"): an HTTP proxy carries no UDP, and a retail Firefox on a line with IPv6 only has no IPv4 host
    candidate with or without UDP: the engine 77 gives the IPv6 host entry from the exit, so the adapter has no IPv4 either."""
    proxy, udp = ROADS["http proxy"]
    env = _compose(monkeypatch, tmp_path, proxy, _the_exit("ipv6 only", udp))
    assert env.get(NETWORK) == "v4=none;v6=1", "an exit with no IPv4 declares an adapter with none, declared %r" % env.get(NETWORK)
    assert env.get(NO_IPV4) == "1", "the exit has no IPv4 and the engine is not told: %r" % env.get(NO_IPV4)


def test_an_exit_with_ipv6_only_behind_a_socks5_with_a_coherent_relay_declares_v4_none_and_the_engine_is_told_it_has_no_ipv4(monkeypatch, tmp_path):
    """The UDP leaves by the exit: the adapter has no IPv4, and the exit's own fact travels apart on this road too."""
    proxy, udp = ROADS["socks5 with a coherent relay"]
    exit = _the_exit("ipv6 only", udp)
    assert exit.udp_verdict == "coherent"
    env = _compose(monkeypatch, tmp_path, proxy, exit)
    assert env.get(NETWORK) == "v4=none;v6=1", env.get(NETWORK)
    assert env.get(NO_IPV4) == "1", "the exit has no IPv4 and the engine is not told: %r" % env.get(NO_IPV4)


@pytest.mark.parametrize("road", ["socks5 with a verdict no", "socks5 with a verdict unmeasured"])
def test_an_exit_with_ipv6_only_behind_a_socks5_that_is_not_coherent_declares_v4_none_and_is_told_apart(monkeypatch, tmp_path, road):
    """CHANGED (was "keeps the private address"): a SOCKS5 whose relay was not measured coherent is ``Kind::Blocked`` to the engine (no UDP),
    and the exit has no IPv4: the adapter has none, as on a retail line with IPv6 only."""
    proxy, udp = ROADS[road]
    exit = _the_exit("ipv6 only", udp)
    assert exit.udp_verdict in ("no", "unmeasured")
    env = _compose(monkeypatch, tmp_path, proxy, exit)
    assert env.get(NETWORK) == "v4=none;v6=1", "%s: an exit with no IPv4 declares an adapter with none, declared %r" % (road, env.get(NETWORK))
    assert env.get(NO_IPV4) == "1", "%s: the exit has no IPv4 and the engine is not told: %r" % (road, env.get(NO_IPV4))


#: The proxies of the four dual-stack cells whose exit has IPv6 only (``proxy-http-v6``, ``proxy-https-v6``, ``proxy-socks5-v4-v6``,
#: ``proxy-socks5-none-v6``) and the verdict of the UDP probe of each: a road with no UDP that is coherent with the exit.
V6_ONLY_CELLS = {
    "proxy-http-v6": ({"server": "http://192.0.2.1:8080"}, None),
    "proxy-https-v6": ({"server": "https://192.0.2.2:8443"}, None),
    "proxy-socks5-v4-v6": ({"server": "socks5://192.0.2.3:1080"}, "refused"),
    "proxy-socks5-none-v6": ({"server": "socks5://192.0.2.3:1080"}, "silent"),
}


@pytest.mark.parametrize("seed", [SEED, 7, 2**31 - 1])
@pytest.mark.parametrize("cell", list(V6_ONLY_CELLS))
def test_an_exit_with_ipv6_only_declares_v4_none_on_a_road_without_a_udp_that_leaves_by_the_exit(cell, seed):
    """The four cells of the dual-stack matrix whose exit has IPv6 only and whose road has no coherent UDP: the declared machine has no IPv4
    adapter (a retail Firefox on a line with IPv6 only has no IPv4 host candidate), whatever the seed. Red on the code that kept the private
    address there, by assertion: ``v4=<private address>;v6=1`` is not ``v4=none;v6=1``."""
    proxy, udp = V6_ONLY_CELLS[cell]
    exit = _the_exit("ipv6 only", udp)
    assert exit.has_no_ipv4 and exit.udp_verdict != "coherent"
    assert network_to_declare(seed, exit, **({"proxy": proxy} if "proxy" in inspect.signature(network_to_declare).parameters else {})) == "v4=none;v6=1"


# --- the whole table ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("road", list(ROADS))
@pytest.mark.parametrize("exit_name", list(EXITS))
def test_the_engine_is_told_the_exit_has_no_ipv4_when_it_has_ipv6_only_on_every_road_and_the_declaration_then_says_v6(
        monkeypatch, tmp_path, exit_name, road):
    """The variable is ``1`` if and only if the exit has IPv6 and no IPv4; whenever it is ``1`` the declaration says ``v6=1``; the exit with
    no family at all has no variable and ``v6=0``; ``v4=none`` exactly where the exit has no IPv4, on every road (CHANGED, was "and the
    UDP leaves by the exit")."""
    proxy, udp = ROADS[road]
    exit = _the_exit(exit_name, udp)
    env = _compose(monkeypatch, tmp_path, proxy, exit)
    v4, v6 = _declared(env)
    told = env.get(NO_IPV4)

    assert (told == "1") == (exit_name == "ipv6 only"), "%s on %s: the variable is %r" % (exit_name, road, told)
    assert told in (None, "1"), "the variable is 1 or absent, never another value: %r" % told
    if told == "1":
        assert v6 == "1", "%s on %s: the engine is told the exit has no IPv4 and the declaration says v6=%s" % (exit_name, road, v6)
    if exit_name == "no family":
        assert told is None and v6 == "0", "%s on %s: %r %r" % (exit_name, road, told, env.get(NETWORK))
    assert v6 == ("1" if exit.v6 else "0")
    assert (v4 == "none") == (exit_name == "ipv6 only"), "%s on %s: v4=%s (none exactly where the exit has no IPv4)" % (exit_name, road, v4)


@pytest.mark.parametrize("road", list(ROADS))
def test_an_exit_with_ipv4_carries_no_variable_whatever_the_host_says(monkeypatch, tmp_path, road):
    """The variable is born from the exit: a value of the host never reaches the engine, so an exit with IPv4 has none."""
    proxy, udp = ROADS[road]
    for exit_name in ("dual stack", "ipv4 only", "no family"):
        monkeypatch.setenv(NO_IPV4, "1")
        env = _compose(monkeypatch, tmp_path, proxy, _the_exit(exit_name, udp))
        assert env.get(NO_IPV4) is None, "%s on %s: a value of the host reached the engine: %r" % (exit_name, road, env.get(NO_IPV4))


def test_a_value_the_caller_or_the_host_wrote_does_not_win_over_the_exit(monkeypatch, tmp_path):
    """The exit has no IPv4: the variable is ``1`` whatever the host wrote (``0``, empty, another spelling of the name)."""
    for written in ("0", "", "yes"):
        monkeypatch.setenv(NO_IPV4, written)
        env = _compose(monkeypatch, tmp_path, None, _the_exit("ipv6 only", None))
        assert env.get(NO_IPV4) == "1", "the host wrote %r and the engine got %r" % (written, env.get(NO_IPV4))
    env = build_launch_env({}, base_env={NO_IPV4: "1", "stealthfox_exit_has_no_ipv4": "1"},
                           **({"exit_has_no_ipv4": False} if "exit_has_no_ipv4" in inspect.signature(build_launch_env).parameters else {}))
    assert [k for k in env if k.upper() == NO_IPV4] == [], "the exit has IPv4 and a value of the caller reached the engine"
