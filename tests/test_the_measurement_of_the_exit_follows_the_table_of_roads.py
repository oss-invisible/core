"""The exit is measured by ONE function that reads a TABLE of roads, and the fact it makes has no default.

The roads are data (``_geo._ROADS``): for each kind of session, who resolves the name of an echo (so whether the core asks by name or by
literal) and which families the road carries to a literal. No line of the measurement compares a scheme: a new kind of proxy is a new
row. The static checks below read the source of the module with ``ast``, so they fail when a case per proxy type comes back, when the
exit gets a default, or when a kind of proxy the core accepts has no row.
"""
from __future__ import annotations

import ast
import dataclasses
import inspect
import socket
import threading

import pytest

from invisible_core import _exit, _geo, _proxy, _udp_exit
from invisible_core._exit import Exit
from invisible_core._geo import SessionGeo
from invisible_core._webrtc_network import declared_network, network_to_declare

pytestmark = pytest.mark.unit

EXIT4 = "203.0.113.7"
EXIT6 = "3fff:0:1:2::abcd"
SOCKS5 = {"server": "socks5://gw.example:1080"}
SOCKS4 = {"server": "socks4://gw.example:1080"}
HTTP = {"server": "http://gw.example:8080"}
HTTPS = {"server": "https://gw.example:8443"}


class _Resp:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def _record(monkeypatch, *, v4=EXIT4, v6=EXIT6, seen=None):
    """Answer every echo of the table by what it is and record ``(url, proxies, family)``; ``None`` is an echo that cannot connect."""
    names = {u: a for q, a in (("seen", seen if seen is not None else (v6 or v4)), ("v4", v4), ("v6", v6))
             for u in _geo._NAME_ECHOES[q]}
    literals = {u: a for q, a in (("v4", v4), ("v6", v6)) for u in _geo._LITERAL_ECHOES[q]}
    calls = []

    def fake_get(url, proxies=None, timeout=None, family=None):
        calls.append((url, proxies, family))
        answer = names[url] if url in names else literals[url]
        if answer is None:
            raise ConnectionError("no route")
        return _Resp(answer if url in names else "fl=1\nip=%s\nts=0\n" % answer)

    monkeypatch.setattr(_geo, "_http_get", fake_get)
    return calls


def _measure(proxy):
    return _geo.measure_exit(proxy, _udp_exit.stun_servers(None))


# --- the table, read by one function ----------------------------------------------------------------------------------


def test_a_direct_session_asks_every_echo_by_name_from_the_host_and_each_family_on_its_own_socket(monkeypatch):
    calls = _record(monkeypatch)
    exit = _measure(None)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT6, EXIT4, EXIT6)
    by_url = {url: (proxies, family) for url, proxies, family in calls}
    assert set(by_url) == {u for urls in _geo._NAME_ECHOES.values() for u in urls[:1]}, "the first echo of each question answered"
    assert all(proxies is None for proxies, _ in by_url.values())
    assert by_url[_geo._NAME_ECHOES["v4"][0]][1] == socket.AF_INET
    assert by_url[_geo._NAME_ECHOES["v6"][0]][1] == socket.AF_INET6


@pytest.mark.parametrize("proxy", [HTTP, HTTPS], ids=["http", "https"])
def test_an_http_session_asks_every_echo_by_name_through_the_proxy(monkeypatch, proxy):
    calls = _record(monkeypatch)
    exit = _measure(proxy)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT6, EXIT4, EXIT6)
    urls = {url for url, _, _ in calls}
    assert urls <= {u for echoes in _geo._NAME_ECHOES.values() for u in echoes}, "only names: the proxy resolves them"
    scheme = proxy["server"].split("://")[0]
    assert all(p == {"http": "%s://gw.example:%s" % (scheme, proxy["server"].rsplit(":", 1)[1]),
                     "https": "%s://gw.example:%s" % (scheme, proxy["server"].rsplit(":", 1)[1])} for _, p, _ in calls)


def test_a_socks5_session_asks_by_literal_through_socks5_and_never_by_name(monkeypatch):
    calls = _record(monkeypatch)
    exit = _measure(SOCKS5)
    literals = {u for echoes in _geo._LITERAL_ECHOES.values() for u in echoes}
    assert {url for url, _, _ in calls} <= literals, "no name of the table is asked behind SOCKS5"
    assert all(p == {"http": "socks5://gw.example:1080", "https": "socks5://gw.example:1080"} for _, p, _ in calls)
    assert (exit.v4, exit.v6) == (EXIT4, EXIT6)
    assert exit.seen == EXIT6, "`seen` is derived (IPv6 first, as Firefox connects), never asked of a dual-stack echo"


def test_a_socks4_session_asks_by_ipv4_literal_through_socks4_and_has_no_ipv6(monkeypatch):
    calls = _record(monkeypatch)
    exit = _measure(SOCKS4)
    assert {url for url, _, _ in calls} == set(_geo._LITERAL_ECHOES["v4"][:1]), "one IPv4 literal, and no IPv6 literal, no name"
    assert all(p == {"http": "socks4://gw.example:1080", "https": "socks4://gw.example:1080"} for _, p, _ in calls)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT4, EXIT4, None)


def test_without_an_ipv6_answer_the_address_seen_through_socks_is_the_ipv4_one(monkeypatch):
    _record(monkeypatch, v6=None, seen=EXIT4)
    exit = _measure(SOCKS5)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT4, EXIT4, None)


def test_the_questions_of_one_measurement_run_side_by_side(monkeypatch):
    """Direct: the dual-stack, the IPv4-only and the IPv6-only echo are all in flight at once. A barrier of three parties is passed only
    when they are: a measurement that asked them one after the other would wait for itself (the hang bound of the plugin fails it)."""
    gate = threading.Barrier(3)
    names = {u: a for q, a in (("seen", EXIT6), ("v4", EXIT4), ("v6", EXIT6)) for u in _geo._NAME_ECHOES[q]}

    def fake_get(url, proxies=None, timeout=None, family=None):
        gate.wait()
        return _Resp(names[url])

    monkeypatch.setattr(_geo, "_http_get", fake_get)
    assert _measure(None).seen == EXIT6


@pytest.mark.timeout(120)
def test_the_questions_are_not_asked_one_after_the_other_even_with_a_proxy(monkeypatch):
    gate = threading.Barrier(2)

    def fake_get(url, proxies=None, timeout=None, family=None):
        gate.wait()
        return _Resp("fl=1\nip=%s\nts=0\n" % (EXIT6 if url in _geo._LITERAL_ECHOES["v6"] else EXIT4))

    monkeypatch.setattr(_geo, "_http_get", fake_get)
    assert _measure(SOCKS5).seen == EXIT6


@pytest.mark.parametrize("refused", ["2001:db8::1", "2001:0:53aa::1", "2002:c000:204::1", "fd12:3456:789a::1", "fe80::1"])
def test_an_ipv6_the_engine_would_refuse_is_no_ipv6_exit(monkeypatch, refused):
    """``v6`` is what the engine accepts as the network of a home (``prefix6_of``), so a declaration made from it is never one the
    engine drops (and its IPv4 address with it)."""
    _record(monkeypatch, v6=refused, seen=EXIT4)
    exit = _measure(None)
    assert exit.v6 is None and exit.prefix6 == ""
    assert exit.v4 == EXIT4


def test_the_prefix_and_the_verdict_are_derived_not_stored():
    assert {f.name for f in dataclasses.fields(Exit)} == {"seen", "v4", "v6", "udp", "seen_error"}
    exit = Exit(EXIT6, EXIT4, EXIT6, None, None)
    assert exit.prefix6 == "3fff:0:1:2::/64" and exit.udp_verdict is None
    assert Exit(EXIT4, EXIT4, None, None, None).prefix6 == ""
    assert Exit(EXIT4, EXIT4, None, None, ValueError("x")) == Exit(EXIT4, EXIT4, None, None, None), "the reason is not compared"
    assert "seen_error" not in repr(Exit(None, None, None, None, ValueError("x")))
    with pytest.raises(dataclasses.FrozenInstanceError):
        exit.v6 = None


# --- no default, no case per proxy type ---------------------------------------------------------------------------------


def test_the_fact_of_the_exit_has_no_default_anywhere():
    assert all(f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
               for f in dataclasses.fields(Exit) if f.name != "seen_error"), "a field of the exit has a default"
    assert dataclasses.fields(Exit)[-1].name == "seen_error"
    for function in (network_to_declare, declared_network):
        parameter = inspect.signature(function).parameters["exit"]
        assert parameter.default is inspect.Parameter.empty, "%s gives the exit a default" % function.__name__
    assert "exit" not in SessionGeo._field_defaults
    assert SessionGeo._fields == ("timezone", "exit", "latitude", "longitude", "locale", "accuracy")
    assert all(SessionGeo._field_defaults.get(name, "none") is None
               for name in ("latitude", "longitude", "locale", "accuracy"))


def _function_nodes(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def test_no_function_of_the_measurement_compares_a_scheme_or_a_type_of_proxy():
    """The only reader of the type of a proxy is ``_road_of``, a lookup in the table. Anything else that mentions ``.type``, or that
    compares something with a string naming a kind of proxy, is a case per proxy type, which the table exists to prevent."""
    tree = ast.parse(inspect.getsource(_geo))
    # `_road_of` is the lookup; `_classify` reads the TEXT of an error ("SOCKS" in the message of a missing PySocks), not a proxy.
    allowed = {"_road_of", "_classify"}
    offenders = []
    for function in _function_nodes(tree):
        if function.name in allowed:
            continue
        for node in ast.walk(function):
            if isinstance(node, ast.Attribute) and node.attr in ("type", "scheme_of"):
                offenders.append((function.name, node.lineno, "." + node.attr))
            if isinstance(node, ast.Compare):
                for operand in [node.left] + list(node.comparators):
                    for sub in ast.walk(operand):
                        if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and any(
                                word in sub.value.lower() for word in ("socks", "http", "https")):
                            offenders.append((function.name, node.lineno, repr(sub.value)))
    assert not offenders, "a case per kind of proxy in the measurement: %r" % offenders


def test_the_old_translation_of_the_scheme_is_gone():
    source = inspect.getsource(_geo)
    for word in ("socks5h", "socks4a", "_proxies_for_requests", "discover_egress_ip", "_host_is_ipv6_only"):
        code = [line for line in source.splitlines() if word in line and not line.lstrip().startswith("#")]
        assert not code, "%s is back: %r" % (word, code)


def test_every_kind_of_proxy_the_core_accepts_has_a_road():
    assert set(_geo._ROADS) == {None} | set(_proxy._PROXY_TYPES.values())
    for road in _geo._ROADS.values():
        assert road.by_name or road.literal_families, "a road is asked by name or by literal"
        assert not (road.by_name and road.literal_families)


def test_the_two_measurements_of_one_exit_are_gone():
    assert not hasattr(_geo, "discover_egress_ip") and not hasattr(_geo, "_measure_egress_ip")
    assert not hasattr(_udp_exit, "judge")
    assert hasattr(_geo, "measure_exit") and hasattr(_exit, "udp_verdict_of")
