"""The three proxy commands carry the ROAD of the exit of the session, from ONE function, and the families of the declared network are the road's.

The engine declares ``road`` (required, no default, closed world) in ``Browser.setBrowserProxy``, ``Browser.setContextProxy`` and
``Browser.setNoBrowserProxy``, in place of the ``udp``, ``v4`` and ``v6`` that travelled beside the proxy. The core takes it from
:meth:`invisible_core._exit.Exit.to_road`: the forms the proxy accepts, the families of the exit (:attr:`Exit.families`, the one birth of
them, which the declared network reads too) and what the road of the datagrams does (``whole`` or ``none``).

Every command is checked by the engine's own closed world (``_closed_world.check_command``, on the mirror generated from the Protocol.js
that declares ``road``) and compared WHOLE with the dict the rule gives: a field the mirror does not declare, a missing one or a word
outside the enum is refused as the engine would refuse it. No network: the exits are made by hand, from addresses of documentation.
"""
from __future__ import annotations

import tempfile

import pytest

from _closed_world import check_command
from _exit_support import EXIT6
from invisible_core import _udp_exit
from invisible_core._exit import ACCEPTED, REFUSED, UNMEASURED, Exit, Forms, UdpProbe
from invisible_core._proxy import ROADS, road_of
from invisible_core._proxy import parse_proxy
from invisible_core._webrtc_network import declared_network
from invisible_core.juggler import connection, instance

pytestmark = pytest.mark.unit

V4 = "203.0.113.7"          # RFC 5737
V6 = EXIT6                  # 3fff::/20 (RFC 9637): a network the core accepts for a home, which 2001:db8::/32 (RFC 3849) is not

SOCKS5 = {"server": "socks5://192.0.2.3:1080"}
SOCKS5_PARAMS = {"type": "socks", "host": "192.0.2.3", "port": 1080, "bypass": []}
HTTP = {"server": "http://192.0.2.1:8080"}
HTTP_PARAMS = {"type": "http", "host": "192.0.2.1", "port": 8080, "bypass": []}

ALL_ACCEPTED = Forms(ACCEPTED, ACCEPTED, ACCEPTED)


def _exit(*, v4=V4, v6=None, udp=None, forms=ALL_ACCEPTED) -> Exit:
    """An exit measured by hand: the addresses it has (``None`` for a family it lacks), the probe of its UDP relay and the forms of its proxy."""
    return Exit(v6 if v4 is None else v4, v4, v6, udp, None, forms=forms, stable=None)


def _road(forms, v4, v6, udp) -> dict:
    """``v6`` is the IPv6 address of the exit the core measured, or ``None`` when the exit has none (never a boolean)."""
    return {"forms": {"name": forms[0], "address": forms[1], "port_80": forms[2]}, "exit": {"v4": v4, "v6": v6, "udp": udp}}


def _checked(command):
    """``(method, params)`` of a command, after the engine's closed world accepted it."""
    check_command(*command)
    return command


# (a) SOCKS5 that accepts addresses, UDP coherent ---------------------------------------------------------------------------------------
def test_a_socks5_whose_relay_is_coherent_with_its_exit_declares_the_udp_road_whole():
    exit = _exit(udp=UdpProbe("mapped", V4, None))
    assert _checked(_udp_exit.launch_proxy_command(SOCKS5, exit=exit)) == (
        "Browser.setBrowserProxy", dict(SOCKS5_PARAMS, road=_road(ALL_ACCEPTED, True, None, "whole")))


def test_a_dual_stack_socks5_whose_relay_carries_both_families_declares_both_and_whole():
    exit = _exit(v6=V6, udp=UdpProbe("mapped", V4, V6))
    assert _checked(_udp_exit.launch_proxy_command(SOCKS5, exit=exit)) == (
        "Browser.setBrowserProxy", dict(SOCKS5_PARAMS, road=_road(ALL_ACCEPTED, True, V6, "whole")))


# (b) UDP refused, and a road with no relay ----------------------------------------------------------------------------------------------
def test_a_socks5_whose_udp_is_refused_declares_the_udp_road_none():
    exit = _exit(udp=UdpProbe("refused"))
    assert _checked(_udp_exit.launch_proxy_command(SOCKS5, exit=exit)) == (
        "Browser.setBrowserProxy", dict(SOCKS5_PARAMS, road=_road(ALL_ACCEPTED, True, None, "none")))


def test_an_http_proxy_declares_the_udp_road_none():
    assert _checked(_udp_exit.launch_proxy_command(HTTP, exit=_exit())) == (
        "Browser.setBrowserProxy", dict(HTTP_PARAMS, road=_road(ALL_ACCEPTED, True, None, "none")))


# (c) a proxy that tunnels to names only -------------------------------------------------------------------------------------------------
def test_a_proxy_that_tunnels_to_names_only_says_so_in_its_forms():
    forms = Forms(ACCEPTED, REFUSED, UNMEASURED)
    assert _checked(_udp_exit.launch_proxy_command(HTTP, exit=_exit(forms=forms))) == (
        "Browser.setBrowserProxy", dict(HTTP_PARAMS, road=_road(forms, True, None, "none")))


# (d) no proxy ---------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("proxy", [None, {}, {"server": "direct://"}], ids=["none", "empty", "direct"])
def test_a_session_without_a_proxy_says_no_proxy_and_the_direct_road(proxy):
    assert _checked(_udp_exit.launch_proxy_command(proxy, exit=_exit())) == (
        "Browser.setNoBrowserProxy", {"road": _road(ALL_ACCEPTED, True, None, "whole")})


def test_a_direct_session_is_whole_whatever_the_probe_of_its_exit_says():
    """A direct line has no relay to be coherent or not: the datagrams of the browser go where the engine lets them go."""
    exit = _exit(udp=UdpProbe("refused"))
    assert _udp_exit.launch_proxy_command(None, exit=exit) == (
        "Browser.setNoBrowserProxy", {"road": _road(ALL_ACCEPTED, True, None, "whole")})


@pytest.mark.parametrize("scheme", ["http", "https", "socks4"])
def test_a_proxy_with_no_udp_relay_says_none_even_for_a_coherent_probe_at_the_launch_and_in_a_context(scheme):
    """``whole`` behind a proxy wants a road with a UDP relay AND a coherent verdict (the rule ``udpFlagFor`` of the engine applies): an
    exit made by hand with a coherent probe behind HTTP, HTTPS or SOCKS4 is still ``none``, in the first command and in a context's."""
    proxy = {"server": "%s://192.0.2.1:8080" % scheme}
    exit = _exit(udp=UdpProbe("mapped", V4, None))
    assert exit.udp_road == "whole" and not ROADS[scheme].udp_relay
    method, launch = _checked(_udp_exit.launch_proxy_command(proxy, exit=exit))
    assert method == "Browser.setBrowserProxy" and launch["road"] == _road(ALL_ACCEPTED, True, None, "none")
    command = _udp_exit.context_proxy_command(proxy, exit)
    check_command("Browser.setContextProxy", command)
    assert command["road"] == launch["road"]
    assert _udp_exit.webrtc_udp_leaves_by_the_exit(proxy, exit) is False


# (e) a context with a proxy of its own --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("proxy,params", [(SOCKS5, SOCKS5_PARAMS), (HTTP, HTTP_PARAMS)], ids=["socks5", "http"])
@pytest.mark.parametrize("probe", [UdpProbe("mapped", V4, None), UdpProbe("refused"), None], ids=["coherent", "refused", "no-probe"])
def test_a_context_proxy_has_the_road_of_its_exit_as_the_launch_does(proxy, params, probe):
    exit = _exit(udp=probe)
    command = _udp_exit.context_proxy_command(proxy, exit)
    check_command("Browser.setContextProxy", command)
    assert command == dict(params, road=exit.to_road(road_of(parse_proxy(proxy))))
    assert _udp_exit.launch_proxy_command(proxy, exit=exit)[1]["road"] == command["road"]


# (f) a measured exit that saw nothing ---------------------------------------------------------------------------------------------------
def test_a_measured_exit_that_saw_nothing_is_the_line_of_a_home_direct_and_behind_a_proxy():
    nothing = _exit(v4=None, v6=None)
    assert nothing.v4 is None and nothing.v6 is None and nothing.seen is None
    assert _checked(_udp_exit.launch_proxy_command(None, exit=nothing)) == (
        "Browser.setNoBrowserProxy", {"road": _road(ALL_ACCEPTED, True, None, "whole")})
    judged = Forms(REFUSED, ACCEPTED, UNMEASURED)
    behind = _exit(v4=None, v6=None, forms=judged)
    assert _checked(_udp_exit.launch_proxy_command(SOCKS5, exit=behind)) == (
        "Browser.setBrowserProxy", dict(SOCKS5_PARAMS, road=_road(judged, True, None, "none")))


# (g) the exit nobody measured: born in one place ----------------------------------------------------------------------------------------
def test_the_exit_nobody_measured_direct_is_the_accepted_whole_line_of_a_home():
    exit = Exit.unmeasured(proxied=False)
    assert (exit.seen, exit.v4, exit.v6, exit.udp, exit.stable, exit.seen_error) == (None,) * 6
    assert exit.to_road(ROADS[None]) == _road(ALL_ACCEPTED, True, None, "whole")
    assert _udp_exit.launch_proxy_command(None, exit=None) == (
        "Browser.setNoBrowserProxy", {"road": _road(ALL_ACCEPTED, True, None, "whole")})


def test_the_exit_nobody_measured_behind_a_proxy_is_unmeasured_and_none():
    exit = Exit.unmeasured(proxied=True)
    unmeasured = Forms(UNMEASURED, UNMEASURED, UNMEASURED)
    assert exit.forms == unmeasured
    assert exit.to_road(ROADS["socks"]) == _road(unmeasured, True, None, "none")
    command = _checked(_udp_exit.launch_proxy_command(SOCKS5, exit=None))
    assert command == ("Browser.setBrowserProxy", dict(SOCKS5_PARAMS, road=_road(unmeasured, True, None, "none")))
    assert command == _udp_exit.launch_proxy_command(SOCKS5, exit=Exit.unmeasured(proxied=True))


# the families: the declaration of the network and the road have ONE birth ---------------------------------------------------------------
EXITS = {
    "ipv4 and ipv6": _exit(v6=V6),
    "ipv4 only": _exit(),
    "ipv6 only": _exit(v4=None, v6=V6),
    "nothing known": _exit(v4=None, v6=None),
}


@pytest.mark.parametrize("name", list(EXITS))
@pytest.mark.parametrize("proxy", [None, SOCKS5, HTTP], ids=["direct", "socks5", "http"])
def test_the_declared_network_and_the_road_say_the_same_families(name, proxy):
    exit = EXITS[name]
    road = _udp_exit.launch_proxy_command(proxy, exit=exit)[1]["road"]["exit"]
    declared = declared_network(7, exit, proxy=proxy)
    assert declared.v6 is (road["v6"] is not None) and (road["v6"] is not None) is exit.families.v6
    assert road["v6"] == exit.v6 and (road["v6"] is None or isinstance(road["v6"], str)), "the road carries the address the core measured"
    assert road["v4"] is (not exit.has_no_ipv4) is exit.families.v4
    assert road["v4"] or road["v6"] is not None, "an exit with neither family reached the engine"


@pytest.mark.parametrize("name", list(EXITS))
@pytest.mark.parametrize("proxy", [None, SOCKS5, HTTP], ids=["direct", "socks5", "http"])
def test_the_road_carries_the_ipv6_address_of_the_exit_or_none(name, proxy):
    """The known-bad input: ``exit.v6`` was a boolean, and the engine knew only that the exit had IPv6, not which address. It is the
    address the core measured (``Exit.v6``), or ``None`` for an exit without IPv6: one field, the family is read from it."""
    exit = EXITS[name]
    method, params = _checked(_udp_exit.launch_proxy_command(proxy, exit=exit))
    assert params["road"]["exit"]["v6"] == exit.v6
    assert params["road"]["exit"]["v6"] == (V6 if exit.v6 else None)
    assert exit.to_road(road_of(parse_proxy(proxy))) == params["road"]
    if proxy is not None:
        check_command("Browser.setContextProxy", _udp_exit.context_proxy_command(proxy, exit))


@pytest.mark.parametrize("boolean", [True, False])
@pytest.mark.parametrize("method,params", [
    ("Browser.setBrowserProxy", SOCKS5_PARAMS), ("Browser.setContextProxy", dict(SOCKS5_PARAMS)), ("Browser.setNoBrowserProxy", {})],
    ids=["browser", "context", "no-proxy"])
def test_a_road_with_a_boolean_v6_is_refused_by_the_closed_world(method, params, boolean):
    """The engine reads ``exit.v6`` as a string or null: the old boolean is refused, as the engine would refuse it."""
    road = _road(ALL_ACCEPTED, True, V6, "whole")
    road["exit"]["v6"] = boolean
    with pytest.raises(AssertionError, match="v6"):
        check_command(method, dict(params, road=road))
    check_command(method, dict(params, road=_road(ALL_ACCEPTED, True, V6, "whole")))


# the refusals ---------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["maybe", "", None, True, 1])
@pytest.mark.parametrize("place", [0, 1, 2], ids=["name", "address", "port_80"])
def test_a_form_outside_the_enum_is_a_value_error_and_no_command(bad, place):
    forms = list(ALL_ACCEPTED)
    forms[place] = bad
    exit = _exit(forms=Forms(*forms))
    with pytest.raises(ValueError):
        exit.to_road(ROADS["socks"])
    with pytest.raises(ValueError):
        _udp_exit.launch_proxy_command(SOCKS5, exit=exit)
    with pytest.raises(ValueError):
        _udp_exit.launch_proxy_command(None, exit=exit)
    with pytest.raises(ValueError):
        _udp_exit.context_proxy_command(SOCKS5, exit)


def test_the_road_of_a_form_the_engine_may_not_accept_is_still_told_to_it():
    """What forms the engine accepts is the engine's to judge: the core refuses no form that is in the enum, whatever its value."""
    for forms in (Forms(REFUSED, REFUSED, REFUSED), Forms(UNMEASURED, UNMEASURED, UNMEASURED)):
        assert _exit(forms=forms).to_road(ROADS["socks"])["forms"] == {"name": forms[0], "address": forms[1], "port_80": forms[2]}


def test_launch_proxy_command_has_no_exit_by_default():
    with pytest.raises(TypeError):
        _udp_exit.launch_proxy_command(SOCKS5)
    with pytest.raises(TypeError):
        _udp_exit.launch_proxy_command(SOCKS5, None)


class _Spawn:
    """Stands where the engine's two spawns are and records that a process would have been made."""

    def __init__(self):
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("a process was started")


@pytest.fixture
def spawn(monkeypatch):
    spawned = _Spawn()
    monkeypatch.setattr(connection, "_spawn_posix", spawned)
    monkeypatch.setattr(connection, "_spawn_windows", spawned)
    return spawned


def test_a_launch_of_the_core_client_without_exit_is_a_type_error_and_no_process_is_born(spawn, monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    with pytest.raises(TypeError):
        instance.launch("firefox", prefs={}, profile_dir=str(tmp_path / "profile"), proxy=SOCKS5)
    assert spawn.calls == 0 and not (tmp_path / "profile").exists()


def test_a_road_that_cannot_be_told_is_an_engine_error_and_no_process_is_born(spawn, monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(instance, "write_user_js", lambda *a, **k: None)
    bad = _exit(forms=Forms("maybe", ACCEPTED, ACCEPTED))
    with pytest.raises(instance.EngineError, match="cannot be applied"):
        instance.launch("firefox", prefs={}, profile_dir=str(tmp_path / "profile"), proxy=SOCKS5, exit=bad)
    assert spawn.calls == 0


@pytest.mark.parametrize("command", [
    ("Browser.setBrowserProxy", dict(SOCKS5_PARAMS)),                       # a proxy with no road
    ("Browser.setNoBrowserProxy", {}),                                      # no proxy with no road
    ("Browser.enable", {"road": _road(ALL_ACCEPTED, True, None, "whole")}),  # another method
    ("Browser.setContextProxy", dict(SOCKS5_PARAMS, road=_road(ALL_ACCEPTED, True, None, "whole"))),   # the one of a context
    ("Browser.setBrowserProxy", None),
    "Browser.setNoBrowserProxy",
    None,
], ids=["proxy-no-road", "no-proxy-no-road", "other-method", "context-method", "no-params", "a-bare-method", "none"])
def test_a_first_command_without_a_road_or_with_another_method_is_a_value_error_before_the_process(spawn, command):
    with pytest.raises(ValueError):
        connection.launch("firefox", "profile", proxy_command=command)
    assert spawn.calls == 0


def test_the_connection_launch_has_no_first_command_by_default(spawn):
    with pytest.raises(TypeError):
        connection.launch("firefox", "profile")
    assert spawn.calls == 0
