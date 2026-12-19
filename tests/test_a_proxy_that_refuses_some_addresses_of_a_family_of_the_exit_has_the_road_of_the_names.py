"""A proxy that tunnels to some IPv4 literals and answers the others without opening a tunnel has not the road of the addresses: it has the road of the names.

THE SHAPE UNDER TEST: a gateway that opens the tunnel to two of the IPv4 addresses the measurement asks (two of the three echoes by address,
here two of four) and answers every other IPv4 address with an error (HTTP 525, or SOCKS5 reply 5) while it tunnels to the names. The
engine sends the proxy the FIRST address of the record of the name, whichever it is, and does not try the next (the comment of
``_geo._seen_of`` cites the lines): behind that gateway a page whose name resolves to one of the refused addresses does not load, where the stock
browser, which sends the name, does. Two answers by address were enough for ``judge_probes`` to declare the addresses accepted, and the browser
was sent the addresses.

THE OUTCOMES, each held by a case below:

  * ``forms.address`` is ``refused`` and ``forms.name`` is ``accepted``: the road is the names, as the stock browser sends;
  * the value of the exit is the one the probes by name report, and the reason says how many of how many ``CONNECT`` to an address of the family
    of the exit the proxy refused;
  * the control beside it: the same gateway asked only the two addresses it tunnels to has the road of the addresses.

No case reads a clock: every answer is an event of the gateway. The names of the code under test (``_probe_the_road``, ``Judgement.reason``) are
read inside the tests, so that the file is collected on the code before the change and its cases fail by assertion there.
"""
from __future__ import annotations

import pytest

from _tunnel_lab import EXIT4, LITERALS4, laboratory
from invisible_core import _geo
from invisible_core._exit import ACCEPTED, REFUSED
from invisible_core._proxy import parse_proxy, road_of

pytestmark = pytest.mark.unit

#: The two IPv4 literals the gateway answers with an error, after the two it tunnels to (``LITERALS4``): documentation addresses.
SHUT = ("198.51.100.13", "198.51.100.14")


@pytest.fixture
def lab(monkeypatch, tmp_path):
    yield from laboratory(monkeypatch, tmp_path)


def _point_the_echoes_by_address_at(monkeypatch, lab, hosts) -> None:
    """The IPv4 echoes by address are ``hosts`` (on the port of the TLS echo, whichever host the gateway tunnels to); the IPv6 ones stay what
    the laboratory made them."""
    monkeypatch.setattr(_geo, "_LITERAL_ECHOES", {"v4": tuple("https://%s:%d/trace" % (host, lab.echo.port) for host in hosts),
                                                  "v6": _geo._LITERAL_ECHOES["v6"]})


def _probe(gateway):
    endpoint = parse_proxy(gateway.proxy)
    return _geo._probe_the_road(endpoint, None, road_of(endpoint), 10.0, 15.0)[0]


@pytest.mark.parametrize("kind,rejects", [("http", 525), ("socks5", 5)], ids=["http-525", "socks5-reply-5"])
def test_behind_a_proxy_that_tunnels_two_ipv4_literals_and_refuses_the_others_the_road_is_the_names(lab, monkeypatch, kind, rejects):
    gateway = lab.proxy(kind, addresses=True, names=True, v4_literals=LITERALS4, rejects=rejects)
    _point_the_echoes_by_address_at(monkeypatch, lab, LITERALS4 + SHUT)
    judgement = _probe(gateway)
    saw = "the judgement was %r; the proxy was sent:\n%s" % (judgement, gateway.describe())
    sent = {r.host for r in gateway.connects() if r.atyp == 1 and r.port == lab.echo.port}
    assert sent == set(LITERALS4 + SHUT), "the proxy was not sent a CONNECT to each of the four literals, so the case was not made: " + saw
    answers = {r.host: r.answer for r in gateway.connects() if r.atyp == 1 and r.port == lab.echo.port}
    assert [answers[host] for host in LITERALS4] == [gateway.opened] * 2 and [answers[host] for host in SHUT] == [rejects] * 2, \
        "the proxy did not tunnel to the first two literals and answer the last two %d: %s" % (rejects, saw)
    assert judgement.forms.address == REFUSED, "a proxy that refuses some addresses of the family of its exit has the road of the addresses: " + saw
    assert judgement.forms.name == ACCEPTED, "the names are tunnelled, so the road of the names is accepted: " + saw
    assert judgement.v4 == EXIT4, "the exit is the address the probes by name report: " + saw
    assert getattr(judgement, "reason", None) == "the proxy refused 2 of 4 CONNECTs to an address of the family v4 of the exit", \
        "the reason says how many of how many CONNECTs to an address of which family the proxy refused: " + saw


@pytest.mark.parametrize("kind,rejects", [("http", 525), ("socks5", 5)], ids=["http-525", "socks5-reply-5"])
def test_the_same_proxy_asked_only_the_two_addresses_it_tunnels_to_has_the_road_of_the_addresses(lab, monkeypatch, kind, rejects):
    """The control: no address it was asked was refused, so the addresses are accepted and there is no reason to give."""
    gateway = lab.proxy(kind, addresses=True, names=True, v4_literals=LITERALS4, rejects=rejects)
    _point_the_echoes_by_address_at(monkeypatch, lab, LITERALS4)
    judgement = _probe(gateway)
    saw = "the judgement was %r; the proxy was sent:\n%s" % (judgement, gateway.describe())
    assert judgement.forms.address == ACCEPTED, "the two addresses answered, and none was refused: " + saw
    assert judgement.v4 == EXIT4, "the value is the one the probes by address report: " + saw
    assert getattr(judgement, "reason", None) is None, "an accepted road has no reason of a refusal: " + saw
