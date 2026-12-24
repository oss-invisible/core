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


def test_one_name_has_one_node_on_each_engine_and_never_two_on_one():
    both = (fixed("a.name", 1, source="a test", on="linux"), fixed("a.name", 2, source="a test", on="win32"))
    assert prefs._declared(both) == both
    for first, second in (("win32", "win32"), ("win32", None), (None, "linux")):
        with pytest.raises(ValueError, match="declared twice"):
            prefs._declared((fixed("a.name", 1, source="a test", on=first),
                             fixed("a.name", 2, source="a test", on=second)))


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
    assert prefs.compose((pref_block(("one.a",), lambda a: {a: 1, a + ".dark": 2}, names=("k",)),), profile) == {"k": 1, "k.dark": 2}
    with pytest.raises(ValueError, match="'audio.rate' is not a field"):
        prefs._declared((pref_block(("audio.rate",), lambda rate: {}, names=("k",)),))


def test_a_name_that_a_block_writes_again_is_refused():
    nodes = (fixed("a.name", 1, source="a test"), pref_block((), lambda: {"a.name": 2}, names=("a.",)))
    with pytest.raises(ValueError, match="written twice"):
        prefs.compose(nodes, SimpleNamespace())


def test_a_name_that_two_blocks_write_is_refused():
    block = pref_block((), lambda: {"a.name": 1}, names=("a.",))
    with pytest.raises(ValueError, match="written twice"):
        prefs.compose((block, block), SimpleNamespace())


@pytest.mark.parametrize("value", [None, 1])
def test_a_block_cannot_write_the_name_of_a_node_that_this_engine_does_not_write(monkeypatch, value):
    other = "linux" if value == 1 else None
    nodes = (pref_block((), lambda: {"a.name": 2}, names=("a.",)), fixed("a.name", value, source="a test", on=other))
    monkeypatch.setattr(prefs.sys, "platform", "win32")
    with pytest.raises(ValueError, match="written twice"):
        prefs.compose(nodes, SimpleNamespace())


def test_a_block_writes_only_under_its_prefixes_and_not_a_name_of_the_baseline():
    with pytest.raises(ValueError, match="outside its prefixes"):
        prefs.compose((pref_block((), lambda: {"b.name": 1}, names=("a.",)),), SimpleNamespace())
    with pytest.raises(ValueError, match="written twice"):
        prefs.compose((pref_block((), lambda: {"a.name": 1}, names=("a.",)),), SimpleNamespace(), taken={"a.name": 0})
    with pytest.raises(ValueError, match="names no prefix"):
        prefs._declared((pref_block((), lambda: {}, names=()),))


def test_no_pref_has_a_node_and_a_key_of_the_baseline():
    prefs._apart(prefs.NODES, prefs._BASELINE)
    with pytest.raises(ValueError, match="by a node and by the baseline"):
        prefs._apart((fixed("a.name", 1, source="a test"),), {"a.name": 1})


@pytest.mark.parametrize("platform, written", [("linux", {"x": 1, "l": 2}), ("win32", {"x": 1, "w": 3})])
def test_a_node_of_one_engine_is_written_on_that_engine_only(monkeypatch, platform, written):
    nodes = (fixed("x", 1, source="a test"), fixed("l", 2, source="a test", on="linux"),
             fixed("w", 3, source="a test", on="win32"))
    monkeypatch.setattr(prefs.sys, "platform", platform)
    assert prefs.compose(nodes, SimpleNamespace()) == written


def test_a_pref_whose_value_is_none_is_not_written():
    assert prefs.compose((fixed("x", None, source="a test"), fixed("y", "", source="a test")), SimpleNamespace()) == {"y": ""}


def test_a_parent_of_the_launch_is_read_from_what_was_asked_and_is_checked():
    nodes = (pref("x", ("asked.zone",)),)
    assert prefs.compose(nodes, SimpleNamespace(), asked=prefs.Asked(None, "Europe/Rome")) == {"x": "Europe/Rome"}
    with pytest.raises(ValueError, match="'asked.city' is not a field"):
        prefs._declared((pref("x", ("asked.city",)),))
