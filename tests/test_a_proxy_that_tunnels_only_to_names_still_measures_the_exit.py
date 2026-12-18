"""A proxy that tunnels only to NAMES still has its exit measured, and a proxy that tunnels to nothing is told apart from it.

THE SHAPE UNDER TEST: some proxies (a residential provider's gateway is the usual one) accept a tunnel to a host name and refuse a tunnel
to an IP address: a SOCKS5 request of address type 1 or 4 is answered with reply 2 (not allowed by the ruleset), an HTTP ``CONNECT`` to a
literal (``127.0.0.1:443``, ``[3fff::50]:443``) with a 403. The same proxy tunnels the same request when it names the host (address type
3, ``CONNECT name:443``). The measurement of the exit of a session behind such a proxy must still find the exit: its outcome is judged here
and nothing else, as the fields of the :class:`invisible_core._exit.Exit` that ``measure_exit`` returns, the error it carries, and the
requests the proxy was sent.

THE OUTCOMES, each held by a case below:

  * a proxy that tunnels only to names: the exit is seen (``seen_error`` is None, ``v4`` and ``seen`` are the address the echo reports),
    ``refusal_of`` has no refusal, and the proxy was sent a tunnel request that names the echo (SOCKS5 address type 3 answered 0; an HTTP
    CONNECT to ``name:port`` answered 200);
  * a proxy that refuses names too (SOCKS5 reply 2 to everything, HTTP 403 to everything): nothing is seen and the error is the class
    ``proxy_rejected`` with the advice of that class, for SOCKS5 and for HTTP alike;
  * the control: a proxy that tunnels to addresses (the common one) is measured by address: the value of the exit is the one the probe by
    address gave, the form ``address`` is ``accepted`` and the form ``name`` is not (a probe by name is made on every road and this proxy
    refuses it).

THE FAKES are those of ``tests/_tunnel_lab.py``: on loopback with port 0 and shut down at the end of each test, a TLS echo, and a SOCKS5
proxy and an HTTP proxy that follow a policy (tunnel addresses, tunnel names) and record every request they are sent, with the answer
they gave. The request itself is the real ``_geo._http_get`` through the real ``requests``; no name reaches a resolver.

The names of the code under test are read inside the tests: the file is collected on the code before the change too, where the cases of
names are red by an assertion.
"""
from __future__ import annotations

import pytest

from _tunnel_lab import EXIT4, NAME4, _Proxy, laboratory
from invisible_core import _geo

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


def _measure(proxy: _Proxy):
    # No STUN server: the UDP exchange of the exit is not what these cases judge, and with none no datagram is sent anywhere.
    return _geo.measure_exit(proxy.proxy, ())


def _saw(exit, proxy: _Proxy) -> str:
    """What the measurement found and what the proxy was sent, for the message of an assertion."""
    error = exit.seen_error
    return "the exit was (seen, v4, v6) = %r with seen_error %s; the proxy was sent:\n%s" % (
        (exit.seen, exit.v4, exit.v6), "None" if error is None else "%s (kind=%r): %s" % (type(error).__name__, getattr(error, "kind", None), error),
        proxy.describe())


# --- (a) a proxy that tunnels only to names: the exit is seen, by name -------------------------------------------------------


def test_behind_a_socks5_proxy_that_tunnels_only_to_names_the_exit_is_measured_by_name(lab):
    proxy = lab.proxy("socks5", addresses=False, names=True)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen_error is None, "the exit was not seen behind a SOCKS5 proxy that tunnels to a name: " + saw
    assert exit.v4 == EXIT4, "the IPv4 address of the exit is the one the echo reports: " + saw
    assert exit.seen == EXIT4, "the address a site sees is the IPv4 one (the IPv6 echo is refused): " + saw
    assert _geo.refusal_of(exit, True) is None, "a proxy that tunnels to names is not a refusal: " + saw
    named = [r for r in proxy.connects() if r.atyp == 3 and r.host == NAME4 and r.port == lab.echo.port and r.answer == 0]
    assert named, "no CONNECT of address type 3 to the name of the IPv4 echo was answered 0: " + saw


def test_behind_an_http_proxy_that_tunnels_only_to_names_the_exit_is_measured_by_name(lab):
    proxy = lab.proxy("http", addresses=False, names=True)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen_error is None, "the exit was not seen behind an HTTP proxy that tunnels to a name: " + saw
    assert exit.v4 == EXIT4, "the IPv4 address of the exit is the one the echo reports: " + saw
    assert exit.seen == EXIT4, "the address a site sees is the IPv4 one (the IPv6 echo is refused): " + saw
    assert _geo.refusal_of(exit, True) is None, "a proxy that tunnels to names is not a refusal: " + saw
    wanted = "%s:%d" % (NAME4, lab.echo.port)
    named = [r for r in proxy.connects() if r.destination == wanted and r.answer == 200]
    assert named, "no CONNECT %s was answered 200: %s" % (wanted, saw)


# --- (b) a proxy that refuses names too: nothing is seen, and the class says the proxy rejected the tunnel ------------------


def test_a_socks5_proxy_that_refuses_names_too_is_a_proxy_that_rejects_the_tunnel(lab):
    proxy = lab.proxy("socks5", addresses=False, names=False)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen is None, "an exit was seen behind a proxy that tunnels to nothing: " + saw
    error = exit.seen_error
    assert isinstance(error, _geo.GeoTimezoneError), "no error of the measurement says why nothing was seen: " + saw
    assert error.kind == "proxy_rejected", "the class of the failure is %r, not proxy_rejected: %s" % (error.kind, saw)
    assert _geo._remedy("proxy_rejected", True) in str(error), "the advice of the class is not in the message: " + saw


def test_an_http_proxy_that_refuses_names_too_is_a_proxy_that_rejects_the_tunnel(lab):
    proxy = lab.proxy("http", addresses=False, names=False)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen is None, "an exit was seen behind a proxy that tunnels to nothing: " + saw
    error = exit.seen_error
    assert isinstance(error, _geo.GeoTimezoneError), "no error of the measurement says why nothing was seen: " + saw
    assert error.kind == "proxy_rejected", "the class of the failure is %r, not proxy_rejected: %s" % (error.kind, saw)
    assert _geo._remedy("proxy_rejected", True) in str(error), "the advice of the class is not in the message: " + saw


# --- (c) the control: a proxy that tunnels to addresses is measured by address, and the form name is not accepted ----------------------


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_a_proxy_that_tunnels_to_addresses_is_measured_by_address_and_refuses_the_name(lab, kind):
    proxy = lab.proxy(kind, addresses=True, names=False)
    exit = _measure(proxy)
    saw = _saw(exit, proxy)
    assert exit.seen_error is None, "the exit was not seen behind a proxy that tunnels to addresses: " + saw
    assert exit.v4 == EXIT4, "the IPv4 address of the exit is the one the literal echo reports: " + saw
    assert exit.seen == EXIT4, "the address a site sees is the IPv4 one (the IPv6 literal is unreachable): " + saw
    assert _geo.refusal_of(exit, True) is None, "a proxy that tunnels to addresses is not a refusal: " + saw
    opened = [r for r in proxy.connects() if r.destination == "127.0.0.1:%d" % lab.echo.port and r.answer == proxy.opened]
    assert opened, "the literal of the IPv4 echo was never tunnelled: " + saw
    assert exit.forms.address == "accepted", "the form address is accepted behind a proxy that tunnels to addresses: " + saw
    assert exit.forms.name != "accepted", "the form name is not accepted behind a proxy that refuses names: " + saw

