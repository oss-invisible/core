"""What the tests of the geo decision share to give a session an exit without asking the network.

``_geo.measure_exit`` is the one measurement of the exit of a session (:class:`invisible_core._exit.Exit`). A test that is not
about the measurement itself replaces it with :func:`fake_measure_exit`, which answers an address (or a failure) of the
test's choosing; a test about the measurement stubs ``_geo._http_get`` and, when it only cares about the address a site
sees, narrows the echoes with :func:`only_seen_echoes` and reads it with :func:`seen_of`.

Nothing the change of the exit added is imported when this module loads (``invisible_core._exit``): it is imported inside the helper
that uses it, so that a test file that uses this module is collected on the code before the change, and a test that needs the new
API fails by itself there (the judge of ``scripts/ci_red_on_main.py`` runs the files of a change on main's code).
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from invisible_core import _geo, _udp_exit

if TYPE_CHECKING:  # annotations only (``from __future__ import annotations``): nothing is imported at run time
    from invisible_core._exit import Exit, UdpProbe

#: The IPv6 address an exit of a test is seen from, and the /64 the core declares for it. 3fff::/20 is the documentation range of
#: RFC 9637: global unicast, so the engine accepts it as the network of a home (2001:db8::/32 it refuses). ONE constant for every test.
EXIT6 = "3fff:0:1:2::abcd"
PREFIX6 = "3fff:0:1:2::/64"


def an_exit(seen: Optional[str] = "203.0.113.7", *, v4: Any = "same", v6: Optional[str] = None,
            udp: Optional[UdpProbe] = None, error: Optional[BaseException] = None) -> Exit:
    """An exit by hand. ``v4`` is ``seen`` unless said otherwise (an IPv4-only exit sees itself by its IPv4 address)."""
    from invisible_core._exit import Exit, Forms, UNMEASURED
    if v4 == "same":
        v4 = seen if seen is not None and ":" not in seen else None
    return Exit(seen, v4, v6, udp, error, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None)


def a_session_without_a_proxy() -> tuple:
    """The first command of a session with no proxy and no exit (``Exit.unmeasured``), as ``(method, params)``: what a test that only
    needs ``connection.launch`` to start gives it as ``proxy_command``. Imported here, as ``an_exit`` does."""
    return _udp_exit.launch_proxy_command(None, exit=None)


def fake_measure_exit(result: Any, calls: Optional[list] = None):
    """A replacement for ``_geo.measure_exit``: ``result`` is an :class:`Exit`, an address, or an exception (the failure to see an
    address, as the measurement carries it). Every call is appended to ``calls`` as ``(proxy, kwargs)``."""
    def fake(proxy=None, stun_servers=(), **kw):
        from invisible_core._exit import Exit, Forms, UNMEASURED
        if calls is not None:
            calls.append((proxy, kw))
        if isinstance(result, Exit):
            return result
        if isinstance(result, BaseException):
            return Exit(None, None, None, None, result, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None)
        return an_exit(result)
    return fake


def only_seen_echoes(monkeypatch, urls=None) -> tuple:
    """Narrow the by-name echoes to the ONE question a test needs to learn the address a site sees: the IPv4-only echo of a direct
    session (which derives ``seen`` from the families). ``urls`` replaces the list of that question; a road asked by literal is left as
    it is. The measurement then asks one question per session, and the test is about the address a site sees. Returns ``urls``, or the
    IPv4-only list of the module."""
    original = _geo._question_urls
    chosen = tuple(urls) if urls is not None else None

    def narrowed(road):
        if road.address_families or road.name_families:    # a road behind a proxy makes probes, not questions
            return original(road)
        return {"v4": (chosen if chosen is not None else _geo._NAME_ECHOES["v4"], False)}

    monkeypatch.setattr(_geo, "_question_urls", narrowed)
    return chosen if chosen is not None else _geo._NAME_ECHOES["v4"]


def only_v4_literal_echoes(monkeypatch, urls=None) -> tuple:
    """Narrow the probes of a road behind a proxy to the IPv4 ones by address (``urls``, or the module's own), with no IPv6 echo and no
    echo by name: the measurement behind a proxy then asks the exit's IPv4 address by address and nothing else, and ``seen`` is that
    address. (A test about the probes by name sets ``_geo._NAME_ECHOES`` itself.)"""
    urls = tuple(urls) if urls is not None else _geo._LITERAL_ECHOES["v4"]
    monkeypatch.setattr(_geo, "_LITERAL_ECHOES", {"v4": urls, "v6": ()})
    monkeypatch.setattr(_geo, "_NAME_ECHOES", {"v4": (), "v6": ()})
    return urls


def seen_of(proxy=None, **kw) -> str:
    """The address a site sees, or the error that says why it could not be seen (what the old discovery returned or raised)."""
    measured = _geo.measure_exit(proxy, _udp_exit.stun_servers(None), **kw)
    if measured.seen is None:
        raise measured.seen_error
    return measured.seen


class _Reply:
    def __init__(self, text: str) -> None:
        self.text = text

    def raise_for_status(self) -> None:
        pass


def echoes(monkeypatch, *, v4: Any = None, v6: Any = None, calls: Optional[list] = None):
    """Answer the echoes of the measurement by what the test says the exit is, on whatever road the session has.

    ``v4`` and ``v6`` are the addresses the echoes report (an exception is raised by the request, ``None`` is a request that cannot
    connect). A by-name echo answers the address as text, a by-literal one in the ``key=value`` form of the trace. Every request is
    appended to ``calls`` as ``(url, proxies, family)``. ``seen`` is derived by the product from the two families: what that rule gives
    is what a test of it asserts, so a helper must not compute it too."""
    by_name = {}
    for question, answer in (("v4", v4), ("v6", v6)):
        for url in _geo._NAME_ECHOES[question]:
            by_name[url] = answer
    by_literal = {}
    for question, answer in (("v4", v4), ("v6", v6)):
        for url in _geo._LITERAL_ECHOES[question]:
            by_literal[url] = answer

    def fake_get(url, proxies=None, timeout=None, family=None, **kw):
        if calls is not None:
            calls.append((url, proxies, family))
        answer = by_name[url] if url in by_name else by_literal.get(url)
        if answer is None:
            raise ConnectionError("no route to the echo")
        if isinstance(answer, BaseException):
            raise answer
        return _Reply(answer if url in by_name else "fl=1\nip=%s\nts=0\n" % answer)

    monkeypatch.setattr(_geo, "_http_get", fake_get)
    return fake_get


def stub_geoip(monkeypatch, table: dict) -> None:
    """Answer the geoip lookups of ``_geo`` by the address of the exit, with no database: ``table`` maps an address to
    ``(IANA zone, ISO country, (latitude, longitude))``. An address that is not in it is a lookup that fails, as a database
    that does not know it would (the zone lookup raises, the country and the point are ``None`` / an error)."""
    def row(ip):
        try:
            return table[ip]
        except KeyError:
            raise LookupError("the geoip stub has no row for %s" % ip) from None

    monkeypatch.setattr(_geo, "ensure_geoip_mmdb", lambda *a, **kw: "stub.mmdb")
    monkeypatch.setattr(_geo, "ip_to_timezone", lambda ip, mmdb: row(ip)[0])
    monkeypatch.setattr(_geo, "ip_to_country", lambda ip, mmdb: row(ip)[1])
    monkeypatch.setattr(_geo, "ip_to_coordinates", lambda ip, mmdb: row(ip)[2])
