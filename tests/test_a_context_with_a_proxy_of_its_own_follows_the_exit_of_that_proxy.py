"""A page in a context with a proxy of its own sees the exit of THAT proxy: its IPv6, its zone, its language and its position.

The known-bad input: a context given a proxy of its own (``Browser.setContextProxy``) kept the IPv6, the zone, the language and the
position of the LAUNCH. The core measured the UDP verdict of that proxy and nothing else, so a page in the context saw the address of
the proxy it went out by and the zone of another exit: two truths about one network, which a site compares. And the declared network
travelled with no ``v6`` at all, which the engine reads as an exit without IPv6, whatever the proxy had.

The rule now, one fact for the whole context (:class:`invisible_core._exit.Exit`, measured once per endpoint per browser):

* ``Browser.setContextProxy`` always carries ``v6`` in the ``road`` of its exit (``road.exit.v6``): the IPv6 address of the exit of THAT proxy
  (the one the core measured), or ``None`` when it has none;
* the zone, the language and the position of the context, when the caller wrote none, are decided from that exit by the function the
  launch decides them with (``session_geo_of``), and what the caller wrote wins;
* a context whose exit could not be seen is decided as the launch decides it (``session_geo_of``, through ``own_proxy_context``):
  a zone that is "auto" or absent is refused with the cause and never given the launch's, a zone written needs no address, and a
  language that is "auto" or absent with none is the fallback the launch announces;
* the exit of an endpoint is measured once per browser, whatever the kind of the proxy, and the proxy of the launch is already known.

The measurement of the exit is the seam (``_geo.measure_exit``) and the geoip lookups are made up: nothing here asks a network. Every
command goes through the engine's closed world (``_closed_world.check_command``), so a field the mirror does not declare is refused as
the engine would refuse it. Nothing new is imported when this module loads: it is collected on the code before the change.
"""
from __future__ import annotations

import pytest

from _exit_support import EXIT6, an_exit, stub_geoip

from invisible_core import _geo

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

ROME = "203.0.113.7"
TOKYO = "198.51.100.4"
GEOIP = {ROME: ("Europe/Rome", "IT", (41.9, 12.5)), TOKYO: ("Asia/Tokyo", "JP", (35.7, 139.7))}
SEED = 20261210

HTTP_ROME = {"server": "http://192.0.2.1:8080"}
HTTP_TOKYO = {"server": "http://192.0.2.2:8080"}
SOCKS_ROME = {"server": "socks5://192.0.2.3:1080"}


class _Conn:
    """The pipe of a browser: records every command after the engine's closed world has checked it."""

    def __init__(self):
        self.sent = []
        self._contexts = 0

    def send(self, command, params=None, timeout=None):
        from _closed_world import check_command
        check_command(command, params)
        self.sent.append((command, dict(params or {})))
        if command == "Browser.createBrowserContext":
            self._contexts += 1
            return {"browserContextId": "ctx-%d" % self._contexts}
        return {}

    def startup_send(self, command, params=None):
        pass

    def add_listener(self, listener):
        pass

    def add_close_listener(self, listener):
        pass

    def close(self):
        pass

    def of(self, command, context="ctx-1"):
        """The params of every ``command`` sent about ``context``."""
        return [p for c, p in self.sent if c == command and p.get("browserContextId") == context]


def _browser():
    from invisible_core.juggler.instance import Browser
    conn = _Conn()
    return Browser(conn, "70.0", session_seed=SEED), conn


def _exits(monkeypatch, exits, calls=None):
    """``_geo.measure_exit`` answers the exit of the proxy by its server; every call is appended to ``calls``."""
    def fake(proxy=None, stun_servers=(), **kw):
        key = proxy["server"] if proxy else None
        if calls is not None:
            calls.append(key)
        return exits[key]

    monkeypatch.setattr(_geo, "measure_exit", fake)


@pytest.fixture(autouse=True)
def _geoip(monkeypatch):
    stub_geoip(monkeypatch, GEOIP)


# (a) the declared network is the context's own ----------------------------------------------------------------------
@pytest.mark.parametrize("proxy", [HTTP_ROME, SOCKS_ROME], ids=["http", "socks5"])
@pytest.mark.parametrize("exit_v6", [EXIT6, None], ids=["exit-with-ipv6", "exit-without-ipv6"])
def test_a_context_declares_whether_the_exit_of_its_proxy_has_ipv6(monkeypatch, proxy, exit_v6):
    _exits(monkeypatch, {proxy["server"]: an_exit(ROME, v6=exit_v6)})
    browser, conn = _browser()
    browser.new_context({"proxy": proxy, "timezoneId": "Europe/Rome", "locale": "it-IT"})
    (params,) = conn.of("Browser.setContextProxy")
    assert params["road"]["exit"]["v6"] == exit_v6, "v6 of the declared network is not the exit's: %r" % (params,)


def test_two_contexts_behind_two_exits_declare_each_its_own_ipv6(monkeypatch):
    _exits(monkeypatch, {HTTP_ROME["server"]: an_exit(ROME, v6=EXIT6), HTTP_TOKYO["server"]: an_exit(TOKYO)})
    browser, conn = _browser()
    browser.new_context({"proxy": HTTP_ROME})
    browser.new_context({"proxy": HTTP_TOKYO})
    assert conn.of("Browser.setContextProxy", "ctx-1")[0]["road"]["exit"]["v6"] == EXIT6
    assert conn.of("Browser.setContextProxy", "ctx-2")[0]["road"]["exit"]["v6"] is None


# (a2) the exit without IPv4 is told to the engine: its DNS-over-HTTPS bootstrap names an IPv4 literal that exit cannot reach -----
@pytest.mark.parametrize("proxy", [HTTP_ROME, SOCKS_ROME], ids=["http", "socks5"])
@pytest.mark.parametrize("exit_v4", [ROME, None], ids=["exit-with-ipv4", "exit-without-ipv4"])
def test_a_context_declares_whether_the_exit_of_its_proxy_has_ipv4(monkeypatch, proxy, exit_v4):
    exit = an_exit(ROME, v6=None) if exit_v4 else an_exit(EXIT6, v4=None, v6=EXIT6)
    _exits(monkeypatch, {proxy["server"]: exit})
    browser, conn = _browser()
    browser.new_context({"proxy": proxy, "timezoneId": "Europe/Rome", "locale": "it-IT"})
    (params,) = conn.of("Browser.setContextProxy")
    assert params["road"]["exit"]["v4"] is (exit_v4 is not None), "v4 of the declared network is not the exit's: %r" % (params,)


def test_two_contexts_behind_two_exits_declare_each_its_own_ipv4(monkeypatch):
    _exits(monkeypatch, {HTTP_ROME["server"]: an_exit(ROME), HTTP_TOKYO["server"]: an_exit(TOKYO, v4=None, v6=EXIT6)})
    browser, conn = _browser()
    browser.new_context({"proxy": HTTP_ROME})
    browser.new_context({"proxy": HTTP_TOKYO})
    assert conn.of("Browser.setContextProxy", "ctx-1")[0]["road"]["exit"]["v4"] is True
    assert conn.of("Browser.setContextProxy", "ctx-2")[0]["road"]["exit"]["v4"] is False


# (b) the zone, the language and the position are the exit's -----------------------------------------------------------
def _what_the_launch_decides(monkeypatch, proxy, exit):
    """The zone, the language and the position the LAUNCH decides for this exit (``prepare_session_geo``, which the context must
    agree with when given the same exit)."""
    _exits(monkeypatch, {proxy["server"]: exit})
    return _geo.prepare_session_geo("auto", proxy, "auto", seed=SEED)


def test_the_zone_language_and_position_of_a_context_are_those_of_the_exit_of_its_proxy(monkeypatch):
    tokyo = an_exit(TOKYO)
    launch = _what_the_launch_decides(monkeypatch, HTTP_TOKYO, tokyo)
    assert launch.timezone == "Asia/Tokyo" and launch.geolocation_override() is not None
    _exits(monkeypatch, {HTTP_TOKYO["server"]: tokyo})
    browser, conn = _browser()
    browser.new_context({"proxy": HTTP_TOKYO})
    assert [p["timezoneId"] for p in conn.of("Browser.setTimezoneOverride")] == [launch.timezone]
    assert [p["locale"] for p in conn.of("Browser.setLocaleOverride")] == [launch.locale.accept_languages]
    assert [p["geolocation"] for p in conn.of("Browser.setGeolocationOverride")] == [launch.geolocation_override()]


def test_two_contexts_behind_two_exits_have_two_zones(monkeypatch):
    _exits(monkeypatch, {HTTP_ROME["server"]: an_exit(ROME), HTTP_TOKYO["server"]: an_exit(TOKYO)})
    browser, conn = _browser()
    browser.new_context({"proxy": HTTP_ROME})
    browser.new_context({"proxy": HTTP_TOKYO})
    assert conn.of("Browser.setTimezoneOverride", "ctx-1")[0]["timezoneId"] == "Europe/Rome"
    assert conn.of("Browser.setTimezoneOverride", "ctx-2")[0]["timezoneId"] == "Asia/Tokyo"


def test_what_the_caller_wrote_for_the_context_wins(monkeypatch):
    from invisible_core import SessionLocale
    _exits(monkeypatch, {HTTP_TOKYO["server"]: an_exit(TOKYO)})
    browser, conn = _browser()
    written = {"latitude": 40.7, "longitude": -74.0, "accuracy": 50.0}
    browser.new_context({"proxy": HTTP_TOKYO, "timezoneId": "America/New_York", "locale": "de-DE", "geolocation": written})
    assert [p["timezoneId"] for p in conn.of("Browser.setTimezoneOverride")] == ["America/New_York"]
    assert [p["locale"] for p in conn.of("Browser.setLocaleOverride")] == [SessionLocale.of("de-DE").accept_languages]
    assert [p["geolocation"] for p in conn.of("Browser.setGeolocationOverride")] == [written]
    # the zone and the language written, the position not: that one is the exit's
    browser.new_context({"proxy": HTTP_TOKYO, "timezoneId": "America/New_York", "locale": "de-DE"})
    (position,) = [p["geolocation"] for p in conn.of("Browser.setGeolocationOverride", "ctx-2")]
    assert position != written and abs(position["latitude"] - 35.7) < 0.5 and abs(position["longitude"] - 139.7) < 0.5


def test_what_the_caller_did_not_write_is_the_exits_even_when_it_wrote_the_rest(monkeypatch):
    launch = _what_the_launch_decides(monkeypatch, HTTP_TOKYO, an_exit(TOKYO))
    _exits(monkeypatch, {HTTP_TOKYO["server"]: an_exit(TOKYO)})
    browser, conn = _browser()
    browser.new_context({"proxy": HTTP_TOKYO, "timezoneId": "America/New_York"})
    assert [p["timezoneId"] for p in conn.of("Browser.setTimezoneOverride")] == ["America/New_York"]
    assert [p["locale"] for p in conn.of("Browser.setLocaleOverride")] == [launch.locale.accept_languages]
    assert [p["geolocation"] for p in conn.of("Browser.setGeolocationOverride")] == [launch.geolocation_override()]


def test_a_context_whose_exit_cannot_be_seen_is_refused_with_the_cause_and_is_not_given_the_launchs(monkeypatch):
    from invisible_core.juggler.instance import EngineError
    unseen = an_exit(None, error=_geo.GeoTimezoneError("no route to the echo through the proxy"))
    _exits(monkeypatch, {HTTP_ROME["server"]: unseen})
    browser, conn = _browser()
    with pytest.raises(EngineError, match="no route to the echo through the proxy"):
        browser.new_context({"proxy": HTTP_ROME})
    assert conn.of("Browser.setContextProxy") == [] and conn.of("Browser.setTimezoneOverride") == []
    # written by the caller, the zone and the language need no exit: the context goes on, and declares an exit with no IPv6
    browser.new_context({"proxy": HTTP_ROME, "timezoneId": "Europe/Rome", "locale": "it-IT"})
    assert conn.of("Browser.setContextProxy", "ctx-2")[0]["road"]["exit"]["v6"] is None
    assert conn.of("Browser.setTimezoneOverride", "ctx-2")[0]["timezoneId"] == "Europe/Rome"


def test_a_language_auto_on_an_exit_nobody_saw_with_a_zone_written_follows_the_launch(monkeypatch):
    """The cases of the border are the launch's (``session_geo_of``): a zone written with a language "auto" on an exit that could not be
    seen is not refused (the launch is not), and the language is the fallback the launch announces. The rule of the context used to
    refuse it by a second rule of its own; the rule now is that the same function as the launch decides every border case."""
    unseen = an_exit(None, error=_geo.GeoTimezoneError("no route to the echo through the proxy"))
    launch = _geo.session_geo_of(unseen, "Europe/Rome", HTTP_ROME, "auto", seed=SEED)
    _exits(monkeypatch, {HTTP_ROME["server"]: unseen})
    browser, conn = _browser()
    browser.new_context({"proxy": HTTP_ROME, "timezoneId": "Europe/Rome", "locale": "auto"})
    assert [p["timezoneId"] for p in conn.of("Browser.setTimezoneOverride")] == ["Europe/Rome"]
    assert [p["locale"] for p in conn.of("Browser.setLocaleOverride")] == [launch.locale.accept_languages]
    assert conn.of("Browser.setGeolocationOverride") == []
    # a zone "auto" still needs the address: the launch refuses it and so does the context
    from invisible_core.juggler.instance import EngineError
    with pytest.raises(EngineError, match="no route to the echo through the proxy"):
        browser.new_context({"proxy": HTTP_ROME, "timezoneId": "auto", "locale": "it-IT"})


# (c) one measurement per endpoint per browser ---------------------------------------------------------------------------
def test_an_endpoint_is_measured_once_per_browser_whatever_the_kind_of_the_proxy(monkeypatch):
    calls = []
    other = {"server": "http://192.0.2.9:8080", "username": "u", "password": "p"}
    same_other = dict(other)
    different_credentials = dict(other, password="q")
    _exits(monkeypatch, {p["server"]: an_exit(ROME) for p in (HTTP_ROME, SOCKS_ROME, other)}, calls)
    browser, conn = _browser()
    for proxy in (HTTP_ROME, HTTP_ROME, SOCKS_ROME, other, same_other, different_credentials):
        browser.new_context({"proxy": proxy})
    assert calls == [HTTP_ROME["server"], SOCKS_ROME["server"], other["server"], other["server"]]
    again, _ = _browser()
    again.new_context({"proxy": HTTP_ROME})
    assert calls[-1] == HTTP_ROME["server"] and len(calls) == 5, "a new browser kept nothing of the first one's exits"
    # a context with no proxy of its own measures nothing and is given nothing of an exit
    plain, plain_conn = _browser()
    plain.new_context({"timezoneId": "America/New_York"})
    assert len(calls) == 5, "a context with no proxy of its own measured an exit"
    assert [p["timezoneId"] for p in plain_conn.of("Browser.setTimezoneOverride")] == ["America/New_York"]
    assert plain_conn.of("Browser.setContextProxy") == [] and plain_conn.of("Browser.setLocaleOverride") == []
    assert plain_conn.of("Browser.setGeolocationOverride") == []


def _launch(monkeypatch, proxy, exit):
    """`instance.launch` against a fake pipe. It hands the browser the exit of its proxy (``exit=``), as the launch's geo step does."""
    from invisible_core.juggler import instance
    conn = _Conn()

    class _Files:
        profile = "profile"
        env = {}

        def remove(self):
            pass

    monkeypatch.setattr(instance.connection, "launch", lambda executable, profile, **kw: conn)
    monkeypatch.setattr(instance, "SessionFiles", lambda *a, **k: _Files())
    monkeypatch.setattr(instance, "write_user_js", lambda *a, **k: None)
    monkeypatch.setattr(instance, "read_version", lambda executable: "70.0")
    browser = instance.launch("firefox", prefs={}, profile_dir="p", proxy=proxy, exit=exit)
    return browser, conn


def test_the_proxy_of_the_launch_is_not_measured_again_for_its_context(monkeypatch):
    calls = []
    _exits(monkeypatch, {HTTP_ROME["server"]: an_exit(ROME, v6=EXIT6)}, calls)
    browser, conn = _launch(monkeypatch, HTTP_ROME, an_exit(ROME, v6=EXIT6))
    browser.new_context({"proxy": dict(HTTP_ROME), "timezoneId": "Europe/Rome", "locale": "it-IT"})
    assert calls == [], "the exit the launch measured for its proxy was measured again for a context given the same proxy"
    assert conn.of("Browser.setContextProxy")[0]["road"]["exit"]["v6"] == EXIT6, "the context did not take the exit the launch measured"


# the same function as the launch ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("timezone, locale", [("auto", "auto"), ("America/New_York", "de-DE")])
def test_session_geo_of_is_what_the_launch_decides_after_it_measured(monkeypatch, timezone, locale):
    from invisible_core._geo import session_geo_of
    exit = an_exit(TOKYO)
    _exits(monkeypatch, {HTTP_TOKYO["server"]: exit})
    assert session_geo_of(exit, timezone, HTTP_TOKYO, locale, seed=SEED) == _geo.prepare_session_geo(
        timezone, HTTP_TOKYO, locale, seed=SEED)


def test_session_geo_of_asks_no_network_for_the_exit(monkeypatch):
    from invisible_core._geo import session_geo_of

    def refuse(*a, **kw):
        raise AssertionError("the exit is measured by whoever calls session_geo_of, never by it")

    monkeypatch.setattr(_geo, "measure_exit", refuse)
    assert session_geo_of(an_exit(TOKYO), "auto", HTTP_TOKYO, "auto", seed=SEED).timezone == "Asia/Tokyo"


# the pure command -----------------------------------------------------------------------------------------------------------
def test_the_command_of_a_context_proxy_is_pure_and_always_says_v6(monkeypatch):
    from invisible_core import _udp_exit
    from invisible_core._exit import UdpProbe

    def refuse(*a, **kw):
        raise AssertionError("the command is built from the exit and asks the network nothing")

    monkeypatch.setattr(_geo, "measure_exit", refuse)
    unmeasured = {"name": "unmeasured", "address": "unmeasured", "port_80": "unmeasured"}     # what ``an_exit`` gives
    http = _udp_exit.context_proxy_command({"server": "http://u:p@192.0.2.1:8080"}, an_exit(ROME, v6=EXIT6))
    assert http == {"type": "http", "host": "192.0.2.1", "port": 8080, "bypass": [], "username": "u", "password": "p",
                    "road": {"forms": unmeasured, "exit": {"v4": True, "v6": EXIT6, "udp": "none"}}}
    coherent = an_exit(ROME, udp=UdpProbe("mapped", ROME, None))
    socks = _udp_exit.context_proxy_command({"server": "socks5://192.0.2.3:1080"}, coherent)
    assert socks["road"] == {"forms": unmeasured, "exit": {"v4": True, "v6": None, "udp": "whole"}}
    assert _udp_exit.context_proxy_command(
        {"server": "socks5://192.0.2.3:1080"}, an_exit(ROME))["road"]["exit"]["udp"] == "none"
    method, launch = _udp_exit.launch_proxy_command({"server": "socks5://192.0.2.3:1080"}, exit=coherent)
    assert method == "Browser.setBrowserProxy" and launch["road"] == socks["road"]
    assert "v6" not in launch, "Browser.setBrowserProxy declares no v6 beside its road: the engine is a closed world"


# one function for the context, whoever calls it ------------------------------------------------------------------------------
def test_the_juggler_client_calls_own_proxy_context_and_decides_no_zone_or_language_itself():
    """``own_proxy_context`` is the ONE function of the core for a context with a proxy of its own: ``instance.py`` calls it and says its
    refusals, and holds no logic of its own for the zone, the language or the position of that context (the wrapper had a copy of its own
    and a second copy diverges). Known bad: the logic back in ``instance.py`` (a call of ``session_geo_of`` or ``context_exit``,
    a ``_written`` rule, an assignment of ``timezoneId``, ``locale`` or ``geolocation`` into the options)."""
    import ast
    import inspect

    from invisible_core.juggler import instance
    tree = ast.parse(inspect.getsource(instance))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert "own_proxy_context" in names, "instance.py does not call the one function of the core for a context with a proxy of its own"
    own = {"session_geo_of", "context_exit", "context_proxy_command", "geolocation_override", "SessionGeo", "_written"}
    assert not own & names, "instance.py has logic of its own for the context with a proxy: %s" % sorted(own & names)
    stored = [n.slice.value for n in ast.walk(tree) if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store)
              and isinstance(n.slice, ast.Constant) and n.slice.value in ("timezoneId", "locale", "geolocation")]
    assert not stored, "instance.py writes %s into the options of a context itself" % stored


def test_own_proxy_context_returns_the_command_and_a_copy_of_the_options_with_the_exit_of_that_proxy(monkeypatch):
    from invisible_core._udp_exit import own_proxy_context
    _exits(monkeypatch, {HTTP_TOKYO["server"]: an_exit(TOKYO, v6=EXIT6)})
    options = {"proxy": HTTP_TOKYO, "timezoneId": "auto", "locale": "", "viewport": {"width": 800, "height": 600}}
    command, decided = own_proxy_context(options, None, None, SEED)
    assert command["road"]["exit"]["v6"] == EXIT6 and "browserContextId" not in command
    assert (decided["timezoneId"], decided["viewport"]) == ("Asia/Tokyo", {"width": 800, "height": 600})
    assert decided["locale"] is not None and decided["geolocation"]["latitude"] and decided is not options
    assert options == {"proxy": HTTP_TOKYO, "timezoneId": "auto", "locale": "", "viewport": {"width": 800, "height": 600}}, \
        "the options of the caller were changed"
    written = {"proxy": HTTP_TOKYO, "timezoneId": "Europe/Rome", "locale": "it-IT", "geolocation": {"latitude": 1.0, "longitude": 2.0}}
    assert own_proxy_context(written, None, None, SEED)[1] == written, "what the caller wrote did not win"


def test_own_proxy_context_follows_the_launch_on_the_border_cases_and_says_its_refusals_by_exception(monkeypatch):
    from invisible_core._geo import GeoTimezoneError, session_geo_of
    from invisible_core._udp_exit import own_proxy_context
    unseen = an_exit(None, error=GeoTimezoneError("no route to the echo through the proxy"))
    _exits(monkeypatch, {HTTP_ROME["server"]: unseen})
    # zone written, language "auto", exit not seen: the language is the fallback the launch announces, no refusal
    command, decided = own_proxy_context({"proxy": HTTP_ROME, "timezoneId": "Europe/Rome", "locale": "auto"}, None, None, SEED)
    launch = session_geo_of(unseen, "Europe/Rome", HTTP_ROME, "auto", seed=SEED)
    assert decided["locale"] == launch.locale and "geolocation" not in decided and command["road"]["exit"]["v6"] is None
    # zone "auto" without an address: GeoTimezoneError with the cause, as at the launch
    with pytest.raises(GeoTimezoneError, match="no route to the echo through the proxy"):
        own_proxy_context({"proxy": HTTP_ROME, "locale": "it-IT"}, None, None, SEED)
    # a proxy nobody can read, a list of STUN servers that is not one: ValueError, before any network
    with pytest.raises(ValueError):
        own_proxy_context({"proxy": {"server": "ftp://192.0.2.1:21"}}, None, None, SEED)
    with pytest.raises(ValueError):
        own_proxy_context({"proxy": HTTP_ROME}, ["not-an-address"], None, SEED)


def test_the_command_of_a_context_proxy_always_says_v4_whatever_the_exit_and_the_road():
    """``v4`` is a key of EVERY command, like ``v6``: the engine reads an absent ``v4`` as an exit WITH IPv4 (the opposite of ``v6``), so
    an exit without IPv4 is told with ``False`` and never by leaving the key out. ``False`` is for an exit KNOWN to have no IPv4 (it has
    IPv6 and no IPv4); an exit of which nothing is known (neither family) is told ``True``, as the engine reads it absent. Whatever the
    caller wrote under ``v4`` is not read."""
    from invisible_core import _udp_exit
    from invisible_core._exit import UdpProbe

    for proxy in (HTTP_ROME, SOCKS_ROME):
        for exit, has_ipv4 in ((an_exit(ROME), True), (an_exit(EXIT6, v4=None, v6=EXIT6), False), (an_exit(ROME, v6=EXIT6), True),
                               (an_exit(ROME, udp=UdpProbe("mapped", ROME, None)), True), (an_exit(None, v4=None, v6=None), True)):
            command = _udp_exit.context_proxy_command(dict(proxy, v4=not has_ipv4), exit)
            assert command["road"]["exit"]["v4"] is has_ipv4, "v4 of the command is not the exit's (%r): %r" % (exit, command)
            assert "v4" not in command, "a v4 the caller wrote was carried beside the road: %r" % (command,)


# (e) the proxy is the LAST command about the context ----------------------------------------------------------------
def test_the_proxy_of_a_context_is_the_last_command_about_it_before_its_first_page(monkeypatch):
    """The engine opens the DoH connection of a context (the warm one) when it receives ``Browser.setContextProxy``, as Playwright's own
    ``FFBrowserContext.initialize`` sends it last: the certificate errors, offline and every other option of the context must already be in place."""
    _exits(monkeypatch, {HTTP_ROME["server"]: an_exit(ROME)})
    browser, conn = _browser()
    browser.new_context({
        "proxy": HTTP_ROME, "ignoreHTTPSErrors": True, "offline": True, "bypassCSP": True, "hasTouch": True,
        "extraHTTPHeaders": [{"name": "X-A", "value": "b"}], "httpCredentials": {"username": "u", "password": "p"},
        "viewport": {"width": 800, "height": 600}, "permissions": ["geolocation"], "javaScriptEnabled": False,
        "downloadOptions": {"behavior": "saveToDisk", "downloadsDir": "downloads"}})
    about_the_context = [c for c, p in conn.sent if c.startswith("Browser.") and p.get("browserContextId") == "ctx-1"]
    assert "Browser.setIgnoreHTTPSErrors" in about_the_context and "Browser.setOnlineOverride" in about_the_context, about_the_context
    assert about_the_context.count("Browser.setContextProxy") == 1, about_the_context
    assert about_the_context[-1] == "Browser.setContextProxy", "the proxy is not the last command about the context: %r" % about_the_context
