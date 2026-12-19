"""The measurement asks every probe on 443 a twin on port 80, and says whether the proxy tunnels to it.

THE CLASS: a forward proxy whose default only lets ``CONNECT`` through to the TLS port (``deny CONNECT !SSL_ports``, the default of the
most used open-source one) tunnels to a site on 443 and answers a refusal to the same site on 80; a page of plain text then cannot be
reached through it, and a browser on such a road is not the browser of a line that carries both. ``Exit.forms.port_80`` says which it is:
``accepted`` when a tunnel to port 80 opened and a status line came back (whatever the status), ``refused`` when none did and at least two
probes on 443 answered.

The twin of a probe is the same host, through the same proxy and with the same form of destination (an address, or a name); no redirect
is ever followed (the origin of the laboratory answers every request with a 301 to a name, and a followed redirect would be a second
request). The fakes are those of ``tests/_tunnel_lab.py``: loopback, port 0, shut down at the end of the test; the proxies forward port 80 to
a plain-text origin that counts the requests it was sent.
"""
from __future__ import annotations

import pytest

from _tunnel_lab import EXIT4, NAME4, TWIN6, laboratory
from invisible_core import _geo

pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


def _measure(proxy):
    return _geo.measure_exit(proxy.proxy, ())


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_a_proxy_that_tunnels_to_port_80_has_the_form_accepted(lab, kind):
    proxy = lab.proxy(kind, addresses=True, names=True, port_80=True)
    exit = _measure(proxy)
    assert exit.forms.port_80 == "accepted", "a tunnel to port 80 opened and the form is %r" % exit.forms.port_80
    assert exit.v4 == EXIT4, "the exit is measured as ever"


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_a_proxy_that_refuses_the_tunnel_to_port_80_and_accepts_443_has_the_form_refused(lab, kind):
    proxy = lab.proxy(kind, addresses=True, names=True, port_80=False)
    exit = _measure(proxy)
    assert exit.forms.port_80 == "refused", "the tunnel to port 80 was refused and the form is %r" % exit.forms.port_80
    assert exit.v4 == EXIT4 and exit.seen_error is None, "the refusal of port 80 does not touch the exit on 443"
    assert not lab.plain.requests, "nothing reached the origin of port 80: %r" % lab.plain.requests


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_the_twin_is_the_same_host_in_the_same_form_and_no_redirect_is_followed(lab, kind):
    """One twin for the probe by address (``127.0.0.1``) and one for the probe by name, each a CONNECT to port 80 of the SAME host, and the
    origin got exactly one request from each: its ``301`` to a name leads nowhere."""
    proxy = lab.proxy(kind, addresses=True, names=True, port_80=True)
    _measure(proxy)
    on_80 = [r for r in proxy.connects() if r.port == 80]
    assert {(r.atyp, r.host) for r in on_80 if r.answer == proxy.opened} == {(1, "127.0.0.1"), (3, NAME4)}, proxy.describe()
    assert len(lab.plain.requests) == 2, "a redirect was followed, or a twin was asked twice: %r" % lab.plain.requests
    assert all(line.startswith("GET /") and line.endswith("HTTP/1.1") for line in lab.plain.requests), lab.plain.requests


@pytest.mark.parametrize("kind", ["socks5", "http"])
def test_a_proxy_that_tunnels_to_names_only_gets_the_twin_by_name_only(lab, kind):
    """The twin keeps the form of its probe: a proxy that refuses addresses refuses the twin by address, accepts the one by name, and
    port 80 is accepted."""
    proxy = lab.proxy(kind, addresses=False, names=True, port_80=True)
    exit = _measure(proxy)
    assert exit.forms.port_80 == "accepted"
    assert len(lab.plain.requests) == 1, "only the twin by name reached the origin: %r" % lab.plain.requests


def test_the_twin_of_an_ipv6_literal_is_a_connect_to_it_in_brackets_and_a_host_in_brackets_without_a_port(lab, monkeypatch):
    """The twin of the probe by IPv6 address through an HTTP proxy: the proxy is sent ``CONNECT [addr]:80``, and inside the tunnel the
    request names the origin by ``Host: [addr]``, between brackets and with no port, the way a browser writes it for port 80
    (RFC 9110 section 7.2)."""
    monkeypatch.setattr(_geo, "_LITERAL_ECHOES", {"v4": _geo._LITERAL_ECHOES["v4"],
                                                  "v6": ("https://[%s]:%d/trace" % (TWIN6, lab.echo.port),)})
    proxy = lab.proxy("http", addresses=True, names=True, port_80=True)
    _measure(proxy)
    twins = [(r.atyp, r.host, r.answer) for r in proxy.connects() if r.port == 80 and r.atyp == 4]
    assert twins == [(4, TWIN6, proxy.opened)], "the proxy was sent CONNECT [%s]:80 and opened it: %r\n%s" % (TWIN6, twins, proxy.describe())
    hosts = {h for h in lab.plain.hosts if TWIN6 in h}
    assert hosts == {"[%s]" % TWIN6}, "the origin read the Host lines %r for the IPv6 twin (every Host line read: %r)" % (sorted(hosts), lab.plain.hosts)
