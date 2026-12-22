"""The rule that reads the answers of the probes of a road: which forms the proxy accepts, the families of the exit, its value, and whether it is stable.

``_geo.judge_probes`` is a PURE function (no network, no clock): it gets what each probe answered (the form of its destination, its family,
its place in the list of echoes, the address it reported or none, and whether its twin on port 80 was tunnelled) and gives the record of
the road. Every case below is a table row with the expected record written out, never computed by the rule itself. WHY: the measurement
used to ask by address on every road and call a refusal of the address a refusal of the proxy; a proxy that tunnels only to names then had
no exit, and the rule is what lets the exit be measured by the form that works while saying which forms do.

The names of the code under test are read inside the tests, so that the file is collected on the code before the change.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit

A, B, C = "203.0.113.2", "203.0.113.3", "198.51.100.4"
X6, Y6 = "3fff:0:1:2::abcd", "3fff:0:1:2::1234"     # one /64
Z6 = "3fff:0:9:9::1"                                   # another /64


def _answer(form, question, order, address=None, twin=False):
    from invisible_core import _geo
    return _geo._Answer(form, question, order, address, twin)


def _probes(*rows):
    """``rows``: ``(form, question, order, address or None[, twin])`` for each probe that was made."""
    return [_answer(*row) for row in rows]


def _record(rows):
    from invisible_core import _geo
    judged = _geo.judge_probes(_probes(*rows))
    return (judged.forms.name, judged.forms.address, judged.forms.port_80), judged.v4, judged.v6, judged.stable


# Every probe of a proxy road, as the table lists them: by address 3 for IPv4 and 2 for IPv6, by name 3 for IPv4 and 2 for IPv6.
def _road(address4=(None, None, None), address6=(None, None), name4=(None, None, None), name6=(None, None), twins=()):
    """The rows of the probes of a full road, with the address each reported (``None``: it failed) and the numbers (in the order made: address v4, address
    v6, name v4, name v6) of the probes whose twin on port 80 was tunnelled."""
    rows, number = [], 0
    for form, question, answers in (("address", "v4", address4), ("address", "v6", address6),
                                    ("name", "v4", name4), ("name", "v6", name6)):
        for order, address in enumerate(answers):
            rows.append((form, question, order, address, number in twins))
            number += 1
    return rows


CASES = [
    # (id, the answers, the record expected: (forms (name, address, port_80), v4, v6, stable))
    ("address-accepted-names-refused",
     _road(address4=(A, A, None)),
     (("refused", "accepted", "refused"), A, None, True)),
    ("only-names-answer-so-the-address-is-refused-and-the-exit-is-measured-by-name",
     _road(name4=(A, A, None)),
     (("accepted", "refused", "refused"), A, None, True)),
    ("a-form-of-address-refused-against-a-family-that-is-missing-decided-by-the-pair-of-names",
     _road(name4=(A, None, None), name6=(X6, None)),
     (("accepted", "refused", "refused"), A, X6, None)),
    ("probes-that-disagree-the-family-is-there",
     _road(address4=(None, B, None), name4=(None, None, None)),
     (("unmeasured", "accepted", "unmeasured"), B, None, None)),
    ("one-probe-by-name-answers-so-the-address-is-unmeasured",
     _road(name4=(A, None, None)),
     (("accepted", "unmeasured", "unmeasured"), A, None, None)),
    ("no-probe-answers-no-form-is-accepted-and-nothing-is-known",
     _road(),
     (("unmeasured", "unmeasured", "unmeasured"), None, None, None)),
    ("the-value-is-the-first-of-the-list-of-the-same-form",
     _road(address4=(None, B, A)),
     (("refused", "accepted", "refused"), B, None, False)),
    ("the-value-is-taken-by-address-when-the-address-is-accepted",
     _road(address4=(None, None, A), name4=(B, None, None)),
     (("accepted", "accepted", "refused"), A, None, False)),
    # CHANGED: an address is accepted only when every family the exit has answered by address; here IPv6 answered by name only, and one
    # answer by name is not two, so the address is unmeasured; the values are those by name, and IPv4, which no probe by name answered, is the one by address.
    ("an-address-that-answers-in-one-family-only-is-not-an-accepted-address-so-the-values-are-those-by-name",
     _road(address4=(A, None, None), name6=(X6, None)),
     (("accepted", "unmeasured", "refused"), A, X6, None)),
    ("an-address-refused-in-one-family-of-the-exit-the-road-is-the-names",
     _road(address4=(A, A, A), address6=(None, None), name4=(A, A, A), name6=(X6, X6)),
     (("accepted", "refused", "refused"), A, X6, True)),
    ("the-values-of-a-road-of-names-are-those-by-name-even-when-the-address-answered-in-the-other-family",
     _road(address4=(B, B, B), address6=(None, None), name4=(A, A, A), name6=(X6, X6)),
     (("accepted", "refused", "refused"), A, X6, False)),
    ("both-families-answer-by-address-so-the-address-is-accepted-and-the-values-are-those-by-address",
     _road(address4=(A, A, A), address6=(X6, X6), name4=(B, B, B), name6=(Z6, Z6)),
     (("accepted", "accepted", "refused"), A, X6, False)),
    ("an-address-refused-in-one-family-and-one-name-answering-is-unmeasured",
     _road(address4=(A, A, A), address6=(None, None), name4=(None, None, None), name6=(X6, None)),
     (("accepted", "unmeasured", "refused"), A, X6, True)),
    ("two-answers-of-one-family-from-two-networks-are-not-stable",
     _road(address4=(A, B, None)),
     (("refused", "accepted", "refused"), A, None, False)),
    ("two-ipv6-answers-in-one-slash-64-are-stable",
     _road(address6=(X6, Y6)),
     (("refused", "accepted", "refused"), None, X6, True)),
    ("two-ipv6-answers-in-two-slash-64-are-not-stable",
     _road(address6=(X6, Z6)),
     (("refused", "accepted", "refused"), None, X6, False)),
    ("one-answer-of-each-family-is-not-two-answers-of-one-so-nothing-is-known-of-the-stability",
     _road(address4=(A, None, None), address6=(X6, None)),
     (("refused", "accepted", "refused"), A, X6, None)),
    ("the-stability-reads-every-probe-of-the-family-by-address-and-by-name",
     _road(address4=(A, None, None), name4=(B, None, None)),
     (("accepted", "accepted", "refused"), A, None, False)),
    ("one-network-in-one-family-and-two-in-another-is-not-stable",
     _road(address4=(A, A, None), address6=(X6, Z6)),
     (("refused", "accepted", "refused"), A, X6, False)),
    ("a-twin-on-port-80-answers-so-port-80-is-accepted",
     _road(address4=(A, A, None), twins=(0,)),
     (("refused", "accepted", "accepted"), A, None, True)),
    ("two-answers-on-443-and-no-twin-so-port-80-is-refused",
     _road(address4=(A, None, None), name4=(A, None, None)),
     (("accepted", "accepted", "refused"), A, None, True)),
    ("one-answer-on-443-and-no-twin-so-port-80-is-unmeasured",
     _road(address4=(A, None, None)),
     (("unmeasured", "accepted", "unmeasured"), A, None, None)),
    ("a-twin-of-a-probe-that-failed-on-443-still-says-port-80-is-accepted",
     _road(twins=(2,)),
     (("unmeasured", "unmeasured", "accepted"), None, None, None)),
]


@pytest.mark.parametrize("answers,expected", [(c[1], c[2]) for c in CASES], ids=[c[0] for c in CASES])
def test_the_record_of_a_road_is_what_the_rule_says_of_the_answers_of_its_probes(answers, expected):
    assert _record(answers) == expected


@pytest.mark.parametrize("answers", [c[1] for c in CASES], ids=[c[0] for c in CASES])
def test_the_record_does_not_depend_on_the_order_in_which_the_answers_come(answers):
    """The value is the first of the lists, never the first to arrive: the same answers in the opposite order, and in an order mixed by a
    stride, give the same record. Nothing in the rule reads a time."""
    assert _record(list(reversed(answers))) == _record(answers)
    assert _record(answers[1::2] + answers[0::2]) == _record(answers)


def test_a_road_that_cannot_ask_by_name_never_refuses_the_form_name():
    """SOCKS4 sends the address and has no probe by name: ``name`` stays ``unmeasured`` however many probes by address answer, and the
    address is ``accepted``."""
    rows = [("address", "v4", 0, A, False), ("address", "v4", 1, A, False), ("address", "v4", 2, A, False)]
    forms, v4, v6, stable = _record(rows)
    assert forms == ("unmeasured", "accepted", "refused") and (v4, v6, stable) == (A, None, True)


def test_an_address_the_proxy_refuses_in_one_family_of_the_exit_is_not_an_accepted_address():
    """The case of a real proxy over HTTP: it tunnels a ``CONNECT`` to IPv4 addresses (200) but answers 454 with an empty body to every
    ``CONNECT`` to an IPv6 literal, and it tunnels the names of both families. The engine sends the proxy the first address of the
    record (the AAAA first) and does not try the next, so declaring the addresses accepted made the page fail where the stock browser,
    which sends the name, loads. The road is then the names: ``address`` is refused and the values are those by name."""
    from invisible_core import _geo
    judged = _geo.judge_probes(_probes(*_road(address4=(A, A, A), address6=(None, None), name4=(A, A, A), name6=(X6, X6))))
    assert judged.forms.address == "refused"
    assert judged.forms.name == "accepted"
    assert judged.v6 == X6
    assert judged.v4 == A
    # The values are those by name: the address that answered by IPv4 is not the value of the road of names.
    by_names = _geo.judge_probes(_probes(*_road(address4=(B, B, B), address6=(None, None), name4=(A, A, A), name6=(X6, X6))))
    assert by_names.forms.address == "refused"
    assert by_names.v4 == A and by_names.v4 != B
    assert by_names.v6 == X6


def test_a_road_with_no_probe_answers_nothing():
    assert _record([]) == (("unmeasured", "unmeasured", "unmeasured"), None, None, None)


class _Reply:
    text = "203.0.113.7"

    def raise_for_status(self):
        pass


def test_a_direct_session_has_every_form_accepted_and_no_stability(monkeypatch):
    """A line of home has no proxy that refuses a form, and makes no probe: the exit says so without one."""
    from invisible_core import _geo, _proxy
    from invisible_core._exit import Forms
    assert _geo._probes_of(_proxy.ROADS[None]) == []
    monkeypatch.setattr(_geo, "_http_get", lambda url, proxies=None, timeout=None, family=None: _Reply())
    exit = _geo.measure_exit(None, ())
    assert exit.forms == Forms("accepted", "accepted", "accepted") and exit.stable is None


def test_the_probes_of_each_road_are_the_ones_its_row_allows():
    """HTTP and SOCKS5: every echo by address and by name of both families; SOCKS4: only the IPv4 echoes by address."""
    from invisible_core import _geo, _proxy
    everything = [(form, question, url) for form, table in (("address", _geo._LITERAL_ECHOES), ("name", _geo._NAME_ECHOES))
                  for question in ("v4", "v6") for url in table[question]]
    for key in ("http", "https", "socks"):
        assert [(p.form, p.question, p.url) for p in _geo._probes_of(_proxy.ROADS[key])] == everything
    assert [(p.form, p.question, p.url) for p in _geo._probes_of(_proxy.ROADS["socks4"])] == [
        ("address", "v4", url) for url in _geo._LITERAL_ECHOES["v4"]]


# --- a refusal of the proxy to a probe by address, which the family of the exit makes a refusal of the road of the addresses -----------------


def _refused(form, question, order, twin=False):
    """A probe the proxy answered without opening the tunnel: no address, and ``refused``."""
    from invisible_core import _geo
    return _geo._Answer(form, question, order, None, twin, True)


def test_a_literal_of_a_family_the_exit_has_not_that_the_proxy_refused_does_not_count():
    """An exit of IPv4 only, a proxy that tunnels the IPv4 literals and answers the IPv6 literals with an error: the engine sends no IPv6 literal
    where the exit has no IPv6 (``StealthNextAddrOfTheExit``), so the addresses stay accepted."""
    from invisible_core import _geo
    rows = _probes(*[("address", "v4", order, A, False) for order in range(3)], *[("name", "v4", order, A, False) for order in range(3)])
    rows += [_refused("address", "v6", 0), _refused("address", "v6", 1)]
    judged = _geo.judge_probes(rows)
    assert judged.forms.address == "accepted", "a refused literal of a family the exit has not made the road the names: %r" % (judged,)
    assert judged.v4 == A and judged.v6 is None


def test_a_literal_the_proxy_refused_in_a_family_of_the_exit_is_a_refusal_of_the_road_of_the_addresses_and_the_reason_counts_them():
    """The proxy answered the first two IPv4 literals and refused the third, and the exit has IPv4: the engine may be sent the third."""
    from invisible_core import _geo
    rows = _probes(("address", "v4", 0, A, False), ("address", "v4", 1, A, False), *[("name", "v4", order, A, False) for order in range(3)])
    rows += [_refused("address", "v4", 2)]
    judged = _geo.judge_probes(rows)
    assert judged.forms.address == "refused" and judged.forms.name == "accepted", "the forms were %r" % (judged.forms,)
    assert judged.v4 == A, "the value is the one by name: %r" % (judged,)
    assert judged.reason == "the proxy refused 1 of 3 CONNECTs to an address of the family v4 of the exit", judged.reason


def test_a_probe_by_address_that_ran_out_of_time_is_not_a_refusal():
    """The same three probes by address, the third one not answered and not refused (the time ran out): the proxy said nothing, and the
    addresses of the two that answered are accepted."""
    from invisible_core import _geo
    rows = _probes(("address", "v4", 0, A, False), ("address", "v4", 1, A, False), ("address", "v4", 2, None, False),
                   *[("name", "v4", order, A, False) for order in range(3)])
    judged = _geo.judge_probes(rows)
    assert judged.forms.address == "accepted", "a probe that ran out of time made the road the names: %r" % (judged,)
    assert judged.reason is None


@pytest.mark.parametrize("kind,refused", [("proxy_rejected", True), ("proxy_auth", False), ("connect_failed", False), ("read_timeout", False),
                                          ("socks_unanswered", False)])
def test_only_an_answer_of_the_proxy_that_opens_no_tunnel_is_a_refusal_not_a_407_and_not_a_time_that_ran_out(monkeypatch, kind, refused):
    """The one place that reads the class of an attempt: the first probe by address of IPv4 fails with an attempt of ``kind`` and the others
    answer. Only ``proxy_rejected`` (an HTTP status other than a 2xx and a 407, a SOCKS5 reply other than 0) refuses the road of the addresses."""
    from invisible_core import _geo
    from invisible_core._proxy import parse_proxy, road_of

    def probe(item, proxies, proxy, timeout, budget, connect_by_http=False):
        if item.form == "address" and item.question == "v4" and item.order == 0:
            return None, _geo._Attempt(item.url, 0.0, kind, "the attempt")
        if item.question == "v4":
            return A, None
        return None, _geo._Attempt(item.url, 0.0, "connect_failed", "no route")

    monkeypatch.setattr(_geo, "_probe_through_proxy", probe)
    monkeypatch.setattr(_geo, "_twin_through_proxy", lambda *args, **kwargs: False)
    endpoint = parse_proxy({"server": "http://gw.example:8080"})
    judgement, _, _ = _geo._probe_the_road(endpoint, None, road_of(endpoint), 10.0, 15.0)
    assert (judgement.forms.address == "refused") is refused, "an attempt of kind %s gave address %s" % (kind, judgement.forms.address)


def test_a_road_with_no_probe_by_name_has_no_refusal_of_the_addresses():
    """SOCKS4 sends the address like the retail and has no probe by name: two literals of IPv4 answer and one is refused, and the road of the
    addresses stays accepted, the only one it has."""
    from invisible_core import _geo
    rows = _probes(("address", "v4", 0, A, False), ("address", "v4", 1, A, False))
    rows += [_refused("address", "v4", 2)]
    judged = _geo.judge_probes(rows)
    assert judged.forms.address == "accepted", "a refusal made the road of the addresses, which a road with no name has not: %r" % (judged,)
    assert judged.reason is None
