"""The exit is measured by ONE function that reads a TABLE of roads, and the fact it makes has no default.

The roads are data (``_proxy.ROADS``): for each kind of session, who resolves the name of an echo (so whether the core asks by name or by
literal), which families the road carries to a literal, and whether it has a UDP relay. No line of the core compares a scheme or a type
of proxy: a new kind of proxy is a new row. The static checks below read the source of the module with ``ast``, so they fail when a case per proxy type comes back, when the
exit gets a default, or when a kind of proxy the core accepts has no row.
"""
from __future__ import annotations

import ast
import dataclasses
import inspect
import socket
import threading
import types

import pytest

from _exit_support import EXIT6, PREFIX6
from invisible_core import _geo, _proxy, _udp_exit

pytestmark = pytest.mark.unit

EXIT4 = "203.0.113.7"
SOCKS5 = {"server": "socks5://gw.example:1080"}
SOCKS4 = {"server": "socks4://gw.example:1080"}
HTTP = {"server": "http://gw.example:8080"}
HTTPS = {"server": "https://gw.example:8443"}


class _Resp:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def _record(monkeypatch, *, v4=EXIT4, v6=EXIT6, seen=EXIT6):
    """Answer every echo of the table by what it is and record ``(url, proxies, family)``; ``None`` is an echo that cannot connect."""
    names = {u: a for q, a in (("seen", seen), ("v4", v4), ("v6", v6))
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


def test_a_direct_session_asks_the_echo_of_each_family_by_name_from_the_host_on_its_own_socket(monkeypatch):
    calls = _record(monkeypatch)
    exit = _measure(None)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT6, EXIT4, EXIT6)
    by_url = {url: (proxies, family) for url, proxies, family in calls}
    assert set(by_url) == {u for question in ("v4", "v6") for u in _geo._NAME_ECHOES[question][:1]}, "the first echo of each family answered"
    assert all(proxies is None for proxies, _ in by_url.values())
    assert by_url[_geo._NAME_ECHOES["v4"][0]][1] == socket.AF_INET
    assert by_url[_geo._NAME_ECHOES["v6"][0]][1] == socket.AF_INET6


@pytest.mark.parametrize("proxy", [HTTP, HTTPS], ids=["http", "https"])
def test_an_http_session_asks_by_literal_through_the_proxy_and_never_by_name(monkeypatch, proxy):
    """CHANGED (was: every echo by name, the proxy resolving it): the engine 74 makes the browser resolve the name by DoH through the
    proxy and the CONNECT names the address (``netwerk/protocol/http/StealthConnectTarget.cpp`` of ``d1ec171b4c``), so the core asks the
    echoes the same way as it does behind SOCKS, and ``seen`` is derived (the IPv6 address first)."""
    calls = _record(monkeypatch)
    exit = _measure(proxy)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT6, EXIT4, EXIT6)
    urls = {url for url, _, _ in calls}
    assert urls <= {u for echoes in _geo._LITERAL_ECHOES.values() for u in echoes}, "only literals: no name reaches the proxy"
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


@pytest.mark.parametrize("proxy,v4,v6,expected", [
    (SOCKS5, EXIT4, EXIT6, "3fff:0:1:2::abcd"),   # both families: the browser connects to the IPv6 address first
    (SOCKS5, EXIT4, None, "203.0.113.7"),         # IPv4 only
    (SOCKS4, EXIT4, EXIT6, "203.0.113.7"),        # the protocol has no IPv6: the IPv6 echo is not even asked
], ids=["socks5-both-families", "socks5-ipv4-only", "socks4-both-families"])
def test_the_address_a_dual_stack_site_sees_through_a_socks_proxy_is_the_one_the_browser_connects_to_first(monkeypatch, proxy, v4, v6, expected):
    """``seen`` on a road asked by literal is derived, and its rule is the order Firefox connects in (``_geo._seen_of``). The expected
    values are written out, never computed by the rule itself."""
    _record(monkeypatch, v4=v4, v6=v6, seen=None)
    assert _measure(proxy).seen == expected, "the address a dual-stack site sees behind %s" % proxy["server"]


@pytest.mark.parametrize("v6,expected", [(EXIT6, "3fff:0:1:2::abcd"), (None, "203.0.113.7")], ids=["both-families", "ipv4-only"])
def test_a_direct_session_sees_itself_by_its_ipv6_address_when_it_has_one_and_asks_no_dual_stack_echo(monkeypatch, v6, expected):
    """A direct request is connected as Firefox connects, IPv6 first when the exit has it, so ``seen`` is derived from the two families
    (``_geo._seen_of``) and the dual-stack echo is not asked. The expected values are written out. The dual-stack echo answers with an
    address that is neither, so that asking it would be seen in ``seen`` too."""
    calls = _record(monkeypatch, v6=v6, seen="198.51.100.4")
    exit = _measure(None)
    asked = [url for url, _, _ in calls if url in _geo._NAME_ECHOES["seen"]]
    assert not asked, "a direct session asked the dual-stack echo: %r" % asked
    assert exit.seen == expected, "the address a site sees, derived from v4=%r and v6=%r" % (exit.v4, exit.v6)


@pytest.mark.parametrize("proxy", [HTTP, HTTPS], ids=["http", "https"])
def test_an_http_session_asks_no_dual_stack_echo_because_the_proxy_is_sent_the_address(monkeypatch, proxy):
    """Beside the direct session: behind HTTP and HTTPS the CONNECT names the address the browser resolved (engine 74), so no echo of a
    name is asked and ``seen`` is derived from the two families. The dual-stack echo answers with an address that is neither, so that
    asking it would be seen in ``seen`` too."""
    calls = _record(monkeypatch, seen="198.51.100.4")
    exit = _measure(proxy)
    assert not [url for url, _, _ in calls if url in _geo._NAME_ECHOES["seen"]], "the dual-stack echo was asked behind an HTTP proxy"
    assert exit.seen == EXIT6, "`seen` is derived from the two families, IPv6 first"


def test_without_an_ipv6_answer_the_address_seen_through_socks_is_the_ipv4_one(monkeypatch):
    _record(monkeypatch, v6=None, seen=EXIT4)
    exit = _measure(SOCKS5)
    assert (exit.seen, exit.v4, exit.v6) == (EXIT4, EXIT4, None)


@pytest.mark.parametrize("proxy,parties", [(None, 2)], ids=["direct-two-questions"])
def test_the_questions_of_one_measurement_run_side_by_side(monkeypatch, proxy, parties):
    """Every question of the road is in flight at once: the IPv4-only and the IPv6-only echo of a direct session. A barrier of that
    many parties is passed only when they are: a measurement that asked them one after the other would wait for itself (the hang
    bound of the plugin fails it). Behind a proxy the questions are by literal and the test below does the same for every proxy."""
    gate = threading.Barrier(parties)
    names = {u: a for q, a in (("seen", EXIT6), ("v4", EXIT4), ("v6", EXIT6)) for u in _geo._NAME_ECHOES[q]}

    def fake_get(url, proxies=None, timeout=None, family=None):
        gate.wait()
        return _Resp(names[url])

    monkeypatch.setattr(_geo, "_http_get", fake_get)
    assert _measure(proxy).seen == EXIT6


@pytest.mark.timeout(120)
@pytest.mark.parametrize("proxy", [SOCKS5, HTTP, HTTPS], ids=["socks5", "http", "https"])
def test_the_questions_are_not_asked_one_after_the_other_even_with_a_proxy(monkeypatch, proxy):
    """Behind every proxy the two questions are by literal (the engine 74 names the address in the CONNECT of HTTP and HTTPS as SOCKS
    does), and a barrier of two parties is passed only when they are in flight at once."""
    gate = threading.Barrier(2)

    def fake_get(url, proxies=None, timeout=None, family=None):
        gate.wait()
        return _Resp("fl=1\nip=%s\nts=0\n" % (EXIT6 if url in _geo._LITERAL_ECHOES["v6"] else EXIT4))

    monkeypatch.setattr(_geo, "_http_get", fake_get)
    assert _measure(proxy).seen == EXIT6


@pytest.mark.parametrize("refused", ["2001:db8::1", "2001:0:53aa::1", "2002:c000:204::1", "fd12:3456:789a::1", "fe80::1"])
def test_an_ipv6_the_engine_would_refuse_is_no_ipv6_exit(monkeypatch, refused):
    """``v6`` is what the engine accepts as the network of a home (``prefix6_of``), so a declaration made from it is never one the
    engine drops (and its IPv4 address with it)."""
    _record(monkeypatch, v6=refused, seen=EXIT4)
    exit = _measure(None)
    assert exit.v6 is None and exit.prefix6 == ""
    assert exit.v4 == EXIT4


def test_the_prefix_and_the_verdict_are_derived_not_stored():
    from invisible_core._exit import Exit      # here, not at the top: the file is collected on the code before the change
    assert {f.name for f in dataclasses.fields(Exit)} == {"seen", "v4", "v6", "udp", "seen_error", "v4_failed"}
    exit = Exit(EXIT6, EXIT4, EXIT6, None, None)
    assert exit.prefix6 == PREFIX6 and exit.udp_verdict is None
    assert Exit(EXIT4, EXIT4, None, None, None).prefix6 == ""
    assert Exit(EXIT4, EXIT4, None, None, ValueError("x")) == Exit(EXIT4, EXIT4, None, None, None), "the reason is not compared"
    assert "seen_error" not in repr(Exit(None, None, None, None, ValueError("x")))
    failed = (_geo._Attempt("https://echo.invalid/", 0.1, "connect_failed", "no route"),)
    assert Exit(EXIT6, None, EXIT6, None, None, failed) == Exit(EXIT6, None, EXIT6, None, None), "the failed echoes are not compared"
    assert "echo.invalid" not in repr(Exit(EXIT6, None, EXIT6, None, None, failed)) and "v4_failed" not in repr(exit)
    with pytest.raises(dataclasses.FrozenInstanceError):
        exit.v6 = None


# --- no default, no case per proxy type ---------------------------------------------------------------------------------


def test_the_fact_of_the_exit_has_no_default_anywhere():
    from invisible_core._exit import Exit
    from invisible_core._geo import SessionGeo
    from invisible_core._webrtc_network import declared_network, network_to_declare
    assert all(f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
               for f in dataclasses.fields(Exit) if f.name not in ("seen_error", "v4_failed")), "a field of the exit has a default"
    assert [f.name for f in dataclasses.fields(Exit)][-2:] == ["seen_error", "v4_failed"], "the diagnoses come after the facts"
    for function in (network_to_declare, declared_network):
        parameter = inspect.signature(function).parameters["exit"]
        assert parameter.default is inspect.Parameter.empty, "%s gives the exit a default" % function.__name__
    assert "exit" not in SessionGeo._field_defaults
    assert SessionGeo._fields == ("timezone", "exit", "latitude", "longitude", "locale", "accuracy")
    assert all(SessionGeo._field_defaults.get(name, "none") is None
               for name in ("latitude", "longitude", "locale", "accuracy"))


_WORDS = ("socks", "http", "https")

#: The functions that may read the type of a proxy or a scheme, and why. `road_of` is the lookup in the table; `_classify` reads the
#: TEXT of an error ("SOCKS" in the message of a missing PySocks). `parse_proxy` needs no exception: it reads text and compares no type.
_MAY_READ_A_TYPE = {("_proxy", "road_of"), ("_geo", "_classify")}


def _mentions_type(node):
    return any(isinstance(sub, ast.Attribute) and sub.attr == "type" for sub in ast.walk(node))


def _cases_per_proxy_type(module):
    """``(function, line, what)`` of every place in ``module`` that makes a case of the type of a proxy: ``.type`` compared, used
    with ``in`` or as the key of a table (a subscript, a dict key, a ``.get``), or a comparison with a string naming a kind of proxy.
    Reading ``.type`` to write it (``"type": self.type``, a tuple that is a cache key) is not a case."""
    found = []

    def visit(node, function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
            if (module.__name__.rsplit(".", 1)[-1], function) in _MAY_READ_A_TYPE:
                return
        if isinstance(node, ast.Compare):
            for operand in [node.left] + list(node.comparators):
                if _mentions_type(operand):
                    found.append((function, node.lineno, "a comparison of .type"))
                for sub in ast.walk(operand):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and any(w in sub.value.lower() for w in _WORDS):
                        found.append((function, node.lineno, "a comparison with %r" % sub.value))
        elif isinstance(node, ast.Subscript) and _mentions_type(node.slice):
            found.append((function, node.lineno, ".type as the key of a table"))
        elif isinstance(node, ast.Dict) and any(key is not None and _mentions_type(key) for key in node.keys):
            found.append((function, node.lineno, ".type as the key of a dict"))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "pop", "startswith", "endswith"):
            if any(_mentions_type(arg) for arg in node.args) or (
                    node.func.attr in ("startswith", "endswith") and any(
                        isinstance(sub, ast.Constant) and isinstance(sub.value, str) and any(w in sub.value.lower() for w in _WORDS)
                        for arg in node.args for sub in ast.walk(arg))):
                found.append((function, node.lineno, ".%s on a type or a kind of proxy" % node.func.attr))
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(ast.parse(inspect.getsource(module)), "<module>")
    return found


@pytest.mark.parametrize("module", [_geo, _udp_exit, _proxy], ids=lambda m: m.__name__.rsplit(".", 1)[-1])
def test_no_function_of_the_measurement_compares_a_scheme_or_a_type_of_proxy(module):
    """The readers of the type of a proxy are the two of ``_MAY_READ_A_TYPE``; outside them a comparison, an ``in`` or a table keyed
    by ``.type`` is a case per proxy type, which the table of roads exists to prevent (a new kind of proxy is a new row)."""
    offenders = _cases_per_proxy_type(module)
    assert not offenders, "a case per kind of proxy in %s (function, line, what): %r; make it a column of _proxy.ROADS" % (module.__name__, offenders)


def test_the_check_of_the_cases_per_proxy_type_sees_one_and_lets_a_plain_read_pass():
    """The positive beside the negative: the walk finds each form of a case, and finds nothing in a read that only writes the type."""
    bad = """
def a(e):
    return e.type == 'socks'
def b(e):
    return e.type in ('socks', 'socks4')
def c(e):
    return TABLE[e.type]
def d(e):
    return TABLE.get(e.type)
def f(e):
    return e.type != 'x'
def g(k):
    return k == 'https'
"""
    good = """
def a(e):
    return {'type': e.type, 'host': e.host}
def b(e):
    return (e.type, e.host, e.port)
"""
    for name, text, expected in (("bad", bad, {"a", "b", "c", "d", "f", "g"}), ("good", good, set())):
        module = types.ModuleType(name)
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(inspect, "getsource", lambda _m, text=text: text)
            found = {function for function, _, _ in _cases_per_proxy_type(module)}
        assert found == expected, "the walk of %s saw %r, expected %r" % (name, found, expected)


@pytest.mark.parametrize("flag", [True, False], ids=["asks-seen", "derives-seen"])
def test_a_road_that_asks_seen_asks_the_dual_stack_echo_and_one_that_does_not_derives_it(monkeypatch, flag):
    """Only the row of the table changes (``asks_seen``), never the code: the dual-stack echo is asked when the row says so, and
    otherwise ``seen`` is the one derived from the two families (IPv6 first). Only a road asked by name can ask it (today the direct
    row), because a road asked by literal has no echo of a name to ask."""
    key, proxy = None, None
    monkeypatch.setitem(_proxy.ROADS, key, _proxy.ROADS[key]._replace(asks_seen=flag))
    calls = _record(monkeypatch, seen="198.51.100.4")
    exit = _measure(proxy)
    asked = bool([url for url, _, _ in calls if url in _geo._NAME_ECHOES["seen"]])
    assert asked is flag, "asks_seen=%s on the row %r, and the dual-stack echo was %s" % (flag, key, "asked" if asked else "not asked")
    assert exit.seen == ("198.51.100.4" if flag else EXIT6)


# --- the UDP relay is a column of the table -----------------------------------------------------------------------------


class _Pending:
    """What ``_udp_exit.PendingMeasurement`` is for a measurement that must open no socket: it only says it was started."""

    started = []

    def __init__(self, endpoint, servers):
        _Pending.started.append(endpoint)

    def exit_is(self, v4, v6):
        pass

    def probe(self):
        return None


@pytest.mark.parametrize("flag", [True, False], ids=["relay", "no-relay"])
@pytest.mark.parametrize("key,proxy", [("http", HTTP), ("https", HTTPS), ("socks", SOCKS5), ("socks4", SOCKS4)])
def test_a_road_with_a_udp_relay_starts_the_exchange_and_declares_the_exit_and_one_without_does_neither(monkeypatch, key, proxy, flag):
    """Only the row of the table changes (``udp_relay`` of the kind of proxy), never the code: with a relay the UDP exchange starts and
    the proxy command carries the measured exit; without one neither happens, whatever the type of the proxy is."""
    monkeypatch.setitem(_proxy.ROADS, key, _proxy.ROADS[key]._replace(udp_relay=flag))
    _Pending.started = []
    monkeypatch.setattr(_udp_exit, "PendingMeasurement", _Pending)
    _record(monkeypatch)
    _measure(proxy)
    assert bool(_Pending.started) is flag, "udp_relay=%s on the row %r, and the exchange was %s" % (
        flag, key, "started" if _Pending.started else "not started")
    endpoint = _proxy.parse_proxy(proxy)
    assert ("udp" in endpoint._replace(udp="coherent").as_engine_command()) is flag, "udp_relay=%s on the row %r" % (flag, key)
    assert (_udp_exit._endpoint_to_measure(proxy) is not None) is flag


def test_the_old_translation_of_the_scheme_is_gone():
    source = inspect.getsource(_geo)
    for word in ("socks5h", "socks4a", "_proxies_for_requests", "discover_egress_ip", "_host_is_ipv6_only"):
        code = [line for line in source.splitlines() if word in line and not line.lstrip().startswith("#")]
        assert not code, "%s is back: %r" % (word, code)


def test_every_kind_of_proxy_the_core_accepts_has_a_road():
    assert set(_proxy.ROADS) == {None} | set(_proxy._PROXY_TYPES.values())
    for road in _proxy.ROADS.values():
        assert road.by_name or road.literal_families, "a road is asked by name or by literal"
        assert not (road.by_name and road.literal_families)
        assert road.by_name or not road.asks_seen, "only a road asked by name can ask the dual-stack echo"


def test_the_two_measurements_of_one_exit_are_gone():
    from invisible_core import _exit
    assert not hasattr(_geo, "discover_egress_ip") and not hasattr(_geo, "_measure_egress_ip")
    assert not hasattr(_udp_exit, "judge")
    assert hasattr(_geo, "measure_exit") and hasattr(_exit, "udp_verdict_of")
