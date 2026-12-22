"""A pref that reads the profile is a node: its name, the fields it reads, and a function of those fields only.

The declarations are checked when the package is imported (a name once, every parent a field of the profile), and a
function never receives the profile: what a pref depends on is what its declaration says.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from invisible_core import prefs
from invisible_core._fpforge.declare import fixed, pref, pref_block

pytestmark = pytest.mark.unit


def test_a_name_declared_twice_is_refused():
    nodes = (pref("a.name", ("audio.sample_rate",)), pref("a.name", ("audio.max_channel_count",)))
    with pytest.raises(ValueError, match="declared twice"):
        prefs._declared(nodes)


def test_a_parent_that_is_not_a_field_of_the_profile_is_refused():
    with pytest.raises(ValueError, match="'audio.rate' is not a field"):
        prefs._declared((pref("a.name", ("audio.rate",)),))


def test_the_declared_nodes_pass_the_same_check():
    assert prefs._declared(prefs.NODES) == prefs.NODES and prefs.NODES


def test_a_function_receives_its_parents_in_order_and_nothing_else():
    profile = SimpleNamespace(one=SimpleNamespace(a=1), two=SimpleNamespace(b=2))
    nodes = (pref("x", ("two.b", "one.a"), lambda *values: values), fixed("y", 7, source="a test"), pref("z", ("one.a",)))
    assert prefs.compose(nodes, profile) == {"x": (2, 1), "y": 7, "z": 1}


def test_a_block_reads_its_parents_and_its_parents_are_checked():
    profile = SimpleNamespace(one=SimpleNamespace(a="k"))
    assert prefs.compose((pref_block(("one.a",), lambda a: {a: 1, a + ".dark": 2}),), profile) == {"k": 1, "k.dark": 2}
    with pytest.raises(ValueError, match="'audio.rate' is not a field"):
        prefs._declared((pref_block(("audio.rate",), lambda rate: {}),))


def test_a_name_that_a_block_writes_again_is_refused():
    nodes = (fixed("a.name", 1, source="a test"), pref_block((), lambda: {"a.name": 2}))
    with pytest.raises(ValueError, match="written twice"):
        prefs.compose(nodes, SimpleNamespace())


@pytest.mark.parametrize("platform, written", [("linux", {"x": 1, "l": 2}), ("win32", {"x": 1, "w": 3})])
def test_a_node_of_one_engine_is_written_on_that_engine_only(monkeypatch, platform, written):
    nodes = (fixed("x", 1, source="a test"), fixed("l", 2, source="a test", on="linux"),
             fixed("w", 3, source="a test", on="win32"))
    monkeypatch.setattr(prefs.sys, "platform", platform)
    assert prefs.compose(nodes, SimpleNamespace()) == written


def test_a_pref_whose_value_is_none_is_not_written():
    assert prefs.compose((fixed("x", None, source="a test"), fixed("y", "", source="a test")), SimpleNamespace()) == {"y": ""}
