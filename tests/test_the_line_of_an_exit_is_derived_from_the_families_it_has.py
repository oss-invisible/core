"""``Exit.line`` names the line of the exit by the families it has, and is derived, never stored.

``C1`` is an exit with IPv4 only, ``C2`` one with both families, ``C3`` one with IPv6 only, and an exit with neither has no line. WHY: the
line is what the measurement of a road reports to whoever has to choose what the browser is told, and a stored copy beside ``v4`` and ``v6``
could disagree with them.
"""
from __future__ import annotations

import dataclasses

import pytest

pytestmark = pytest.mark.unit

V4 = "203.0.113.7"
V6 = "3fff:0:1:2::abcd"


@pytest.mark.parametrize("v4,v6,line", [(V4, None, "C1"), (V4, V6, "C2"), (None, V6, "C3"), (None, None, None)],
                         ids=["ipv4-only", "both", "ipv6-only", "neither"])
def test_the_line_is_what_the_families_say(v4, v6, line):
    from invisible_core._exit import Exit, Forms, UNMEASURED
    assert Exit(v6 or v4, v4, v6, None, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None).line == line


def test_the_line_and_the_road_of_udp_are_derived_and_not_fields():
    from invisible_core._exit import Exit, Forms, UNMEASURED
    names = {f.name for f in dataclasses.fields(Exit)}
    assert "line" not in names and "udp_road" not in names
    assert "line" not in Exit(V4, V4, None, None, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None).to_wire() and "udp_road" not in Exit(V4, V4, None, None, None, forms=Forms(UNMEASURED, UNMEASURED, UNMEASURED), stable=None).to_wire()
