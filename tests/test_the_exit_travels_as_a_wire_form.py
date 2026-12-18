"""The exit the launch measured travels whole to a browser that is served, as a plain dict, and comes back equal.

``Exit.to_wire`` writes the six facts (``seen``, ``v4``, ``v6``, ``udp``, ``forms`` and ``stable``) and no diagnosis; ``Exit.from_wire``
accepts exactly that form and refuses any other with ``ValueError``, never guessing. Equality is the one of the dataclass, which leaves the diagnoses out.
The names this module tests are imported inside the tests: it is collected on the code before the change.
"""
from __future__ import annotations

import json

import pytest

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

V4 = "203.0.113.7"
V6 = "3fff:0:1:2::abcd"


def _exits():
    from invisible_core._exit import Exit, Forms, UdpProbe, UNMEASURED
    return [
        Exit(V6, V4, V6, UdpProbe("mapped", V4, V6), None, forms=Forms("accepted", "accepted", "accepted"), stable=True),
        Exit(V4, V4, None, UdpProbe("refused"), None, forms=Forms("refused", "accepted", "refused"), stable=False),
        Exit(V4, V4, None, None, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None),
        Exit(None, None, None, UdpProbe("silent"), None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None),
        Exit(V6, None, V6, UdpProbe("mapped", None, V6), None, forms=Forms("accepted", "refused", "unmeasured"), stable=None),
    ]


@pytest.mark.parametrize("index", range(5))
def test_an_exit_goes_to_the_wire_and_comes_back_equal(index):
    from invisible_core._exit import Exit
    exit = _exits()[index]
    wire = json.loads(json.dumps(exit.to_wire()))
    assert Exit.from_wire(wire) == exit
    assert Exit.from_wire(exit.to_wire()).udp_verdict == exit.udp_verdict


def test_the_wire_form_is_the_six_facts_and_no_diagnosis():
    from invisible_core._exit import Exit, Forms, UdpProbe
    exit = Exit(V4, V4, None, UdpProbe("mapped", V4, None), ConnectionError("a diagnosis"), v4_failed=("an attempt",),
                forms=Forms("refused", "accepted", "unmeasured"), stable=True)
    assert exit.to_wire() == {"seen": V4, "v4": V4, "v6": None, "udp": {"outcome": "mapped", "v4": V4, "v6": None},
                              "forms": {"name": "refused", "address": "accepted", "port_80": "unmeasured"}, "stable": True}
    back = Exit.from_wire(exit.to_wire())
    assert back == exit and back.seen_error is None and back.v4_failed == ()


def test_an_exit_with_no_udp_keeps_none():
    from invisible_core._exit import Exit, Forms, UNMEASURED
    exit = Exit(V4, V4, None, None, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None)
    assert exit.to_wire()["udp"] is None and Exit.from_wire(exit.to_wire()).udp is None


def test_an_exit_built_without_its_forms_or_its_stable_is_a_type_error():
    """A construction that forgets the two facts of the road fails loudly: they have no default, and they are keyword-only, so they are
    never bound to the wrong place."""
    from invisible_core._exit import Exit, Forms, UNMEASURED
    from invisible_core._proxy import Road
    with pytest.raises(TypeError):
        Exit(V4, V4, None, None, None)
    with pytest.raises(TypeError):
        Exit(V4, V4, None, None, None, (), Forms(UNMEASURED, UNMEASURED, UNMEASURED), True)
    with pytest.raises(TypeError):
        Forms()
    with pytest.raises(TypeError):
        Road(scheme=None, name_scheme=None, address_families=(), name_families=(), udp_relay=False)


def _good():
    return _exits()[0].to_wire()


def _without(key):
    wire = _good()
    del wire[key]
    return wire


def _with(**changes):
    wire = _good()
    wire.update(changes)
    return wire


def _udp(**changes):
    wire = _good()
    wire["udp"] = dict(wire["udp"], **changes)
    return wire


@pytest.mark.parametrize("wire", [
    _without("seen"), _without("v4"), _without("v6"), _without("udp"), _without("forms"), _without("stable"),
    _with(extra=1), _with(seen_error="x"),
    _with(forms="accepted"), _with(forms=None), _with(forms={"name": "accepted", "address": "accepted"}),
    _with(forms={"name": "accepted", "address": "accepted", "port_80": "accepted", "extra": "accepted"}),
    _with(forms={"name": "yes", "address": "accepted", "port_80": "accepted"}),
    _with(forms={"name": None, "address": "accepted", "port_80": "accepted"}),
    _with(forms={"name": True, "address": "accepted", "port_80": "accepted"}),
    _with(stable="yes"), _with(stable=1), _with(stable=0),
    _with(seen="not an address"), _with(seen=4), _with(v4=V6), _with(v6=V4), _with(v4="203.0.113.7/24"), _with(v4=""),
    _with(udp="mapped"), _with(udp=[]),
    _udp(outcome="coherent"), _udp(outcome=None), _udp(v4="x"), _udp(v6=V4), _udp(v4=V6), _udp(extra=1),
    {"seen": V4, "v4": V4, "v6": None, "udp": {"outcome": "mapped", "v4": V4}},
    None, "an exit", [V4],
], ids=lambda w: repr(w)[:60])
def test_a_wire_form_that_is_not_the_one_written_is_refused(wire):
    from invisible_core._exit import Exit
    with pytest.raises(ValueError):
        Exit.from_wire(wire)
