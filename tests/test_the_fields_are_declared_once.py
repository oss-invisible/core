"""The profile is computed from the declarations of its fields (#419): `_fpforge/_fields.py` on a small profile.

A machine whose family is derived from its kind and whose thread count is drawn for its family, a screen whose width,
height and scale are one option of one table, with a constant taskbar and a derived available height, and a list of
sites each let in by its own probability.

Known-bad: a child computed before its parent; a pin that a child does not read, or that draws its parents again; a
joint draw that leaves the siblings of a pin on an option that disagrees with it; a table that misses a combination
of its parents' values and loads anyway; a key that no pref reads accepted as a pin; a change of one table that moves
another field.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import List

import pytest

from invisible_core._fpforge._fields import (build, check_tables, compute, constant, derived, drawn, registry,
                                             the_seed)
from invisible_core._fpforge._tables import parse

META = {"source": "this test", "sha256": "0" * 64, "script": "tests/test_the_fields_are_declared_once.py"}
SEEDS = range(600)


def _table(name, rows, parents=(), kind="one"):
    return parse(name, {"_meta": META, "kind": kind, "parents": list(parents), "rows": rows})


def _options(pairs):
    return [{"value": value, "weight": weight} for value, weight in pairs]


@dataclass(frozen=True, kw_only=True)
class Machine:
    kind: str = drawn("kinds")
    family: str = derived(lambda kind: kind.split("-")[0], parents=("machine.kind",), source="the prefix of the kind",
                          pref=False)
    threads: int = drawn("threads", parents=("machine.family",))


@dataclass(frozen=True, kw_only=True)
class Screen:
    width: int = drawn("screens", joint="screen")
    height: int = drawn("screens", joint="screen")
    scale: float = drawn("screens", joint="screen")
    bar: int = constant(48, source="this test")
    avail: int = derived(lambda height, bar: height - bar, parents=("screen.height", "screen.bar"),
                         source="the height less the bar", pref=False)


@dataclass(frozen=True, kw_only=True)
class Toy:
    seed: int = the_seed()
    machine: Machine
    screen: Screen
    sites: List[str] = drawn("sites", parents=("machine.family",))


def _tables(**changed):
    tables = {
        "kinds": _table("kinds", _options([("intel-old", 1), ("intel-new", 2), ("amd-new", 1)])),
        "threads": _table("threads", [
            {"when": {"machine.family": "intel"}, "options": _options([(4, 1), (8, 1)])},
            {"when": {"machine.family": "amd"}, "options": _options([(12, 1), (16, 1)])},
        ], parents=["machine.family"]),
        "screens": _table("screens", _options([
            ({"width": 1920, "height": 1080, "scale": 1.0}, 3),
            ({"width": 1920, "height": 1080, "scale": 1.25}, 2),
            ({"width": 2560, "height": 1440, "scale": 1.0}, 1),
        ])),
        "sites": _table("sites", [
            {"when": {"machine.family": "intel"}, "options": _options([("a.org", 0.5), ("b.org", 0.9)])},
            {"when": {"machine.family": "amd"}, "options": _options([("a.org", 0.1), ("c.org", 1)])},
        ], parents=["machine.family"], kind="each"),
    }
    tables.update(changed)
    return tables


REG = registry(Toy)
TABLES = _tables()


def _profile(seed, pin=None, tables=TABLES):
    return build(REG, compute(REG, tables, seed, pin))


def test_the_registry_puts_parents_before_children_and_a_joint_draw_together():
    keys = [f.key for f in REG.fields]
    assert keys.index("machine.kind") < keys.index("machine.family") < keys.index("machine.threads")
    assert keys.index("machine.family") < keys.index("sites")
    at = keys.index("screen.width")
    assert keys[at:at + 3] == ["screen.width", "screen.height", "screen.scale"]
    assert keys.index("screen.height") < keys.index("screen.avail")
    assert REG.pinnable() == ("machine.kind", "machine.threads", "screen.bar", "screen.height", "screen.scale",
                              "screen.width", "sites")


def test_a_profile_is_computed_from_its_declarations_and_built():
    check_tables(REG, TABLES)
    for seed in SEEDS:
        toy = _profile(seed)
        assert isinstance(toy, Toy) and toy.seed == seed
        assert toy.machine.family == toy.machine.kind.split("-")[0]
        assert toy.machine.threads in ({4, 8} if toy.machine.family == "intel" else {12, 16})
        assert toy.screen.avail == toy.screen.height - 48
        assert set(toy.sites) <= ({"a.org", "b.org"} if toy.machine.family == "intel" else {"a.org", "c.org"})
        assert toy.machine.family == "intel" or "c.org" in toy.sites


def test_a_pin_sets_its_field_and_its_children_read_it():
    for seed in SEEDS:
        toy = _profile(seed, {"machine.kind": "amd-new"})
        assert toy.machine.family == "amd" and toy.machine.threads in {12, 16} and "c.org" in toy.sites


def test_a_pinned_child_does_not_draw_its_parents_again():
    for seed in SEEDS:
        assert _profile(seed, {"machine.threads": 8}).machine.kind == _profile(seed).machine.kind


def test_a_derived_field_is_computed_from_a_pinned_parent():
    assert _profile(3, {"screen.bar": 60}).screen.avail == _profile(3).screen.height - 60
    toy = _profile(3, {"screen.height": 1440})
    assert (toy.screen.width, toy.screen.avail) == (2560, 1440 - 48)


def test_the_siblings_of_a_pinned_field_keep_the_options_that_agree_and_the_same_pick():
    for seed in SEEDS:
        free, pinned = _profile(seed), _profile(seed, {"screen.width": 1920})
        assert pinned.screen.height == 1080 and pinned.screen.scale in {1.0, 1.25}
        if free.screen.width == 1920:
            assert pinned == free


def test_a_pin_that_no_option_agrees_with_names_the_keys_to_pin_together():
    with pytest.raises(ValueError, match="pin screen.width, screen.height, screen.scale together"):
        _profile(1, {"screen.width": 1366})
    toy = _profile(1, {"screen.width": 1366, "screen.height": 768, "screen.scale": 1})
    assert (toy.screen.width, toy.screen.height, toy.screen.scale, toy.screen.avail) == (1366, 768, 1.0, 720)


def test_a_child_without_a_row_for_a_pinned_value_names_the_keys_to_pin_together():
    with pytest.raises(ValueError, match="pin machine.threads together with machine.family"):
        _profile(1, {"machine.kind": "arm-new"})
    assert _profile(1, {"machine.kind": "arm-new", "machine.threads": 8, "sites": []}).machine.family == "arm"


@pytest.mark.parametrize("key, reason", [("machine.family", "no pref reads"), ("screen.avail", "no pref reads"),
                                         ("seed", "no pref reads"), ("machine.nothing", "no field has")])
def test_a_key_that_no_pref_reads_is_refused_as_a_pin(key, reason):
    with pytest.raises(ValueError, match=reason):
        _profile(1, {key: 1})


def test_a_pin_of_another_type_is_refused():
    with pytest.raises(ValueError, match="is not a int"):
        _profile(1, {"machine.threads": "8"})
    with pytest.raises(ValueError, match="is not a int"):
        _profile(1, {"machine.threads": True})
    assert _profile(1, {"screen.scale": 1, "screen.width": 1920, "screen.height": 1080}).screen.scale == 1.0


def test_a_change_of_one_table_moves_that_field_alone():
    before = {seed: _profile(seed) for seed in SEEDS}
    screens = _table("screens", _options([
        ({"width": 1920, "height": 1080, "scale": 1.0}, 3),
        ({"width": 2560, "height": 1440, "scale": 1.0}, 1),
    ]))
    after = {seed: _profile(seed, tables=_tables(screens=screens)) for seed in SEEDS}
    moved = {seed for seed in SEEDS if after[seed] != before[seed]}
    assert moved == {seed for seed in SEEDS if before[seed].screen.scale == 1.25} != set()
    assert all(replace(after[seed], screen=before[seed].screen) == before[seed] for seed in SEEDS)


@pytest.mark.parametrize("changed, error", [
    ({"threads": _table("threads", [{"when": {"machine.family": "intel"}, "options": _options([(4, 1)])}],
                        parents=["machine.family"])}, "threads has no row for machine.family='amd'"),
    ({"threads": _table("threads", _options([(4, 1)]))}, "conditioned on"),
    ({"threads": _table("threads", [
        {"when": {"machine.family": "intel"}, "options": _options([("4", 1)])},
        {"when": {"machine.family": "amd"}, "options": _options([(12, 1)])}], parents=["machine.family"])},
     "is not a int"),
    ({"screens": _table("screens", _options([({"width": 1920, "height": 1080}, 1)]))}, "holds"),
    ({"kinds": _table("kinds", _options([("intel-old", 1), ("arm-new", 1)]))}, "no row for machine.family='arm'"),
])
def test_a_table_that_does_not_fit_its_declaration_fails_to_load(changed, error):
    with pytest.raises(ValueError, match=error):
        check_tables(REG, _tables(**changed))


@pytest.mark.parametrize("data, error", [
    ({"rows": _options([(1, 1)])}, "_meta"),
    ({"_meta": META, "rows": _options([(1, 1), (1, 2)])}, "listed twice"),
    ({"_meta": META, "rows": _options([(1, 0), (2, 0)])}, "weight above 0"),
    ({"_meta": META, "kind": "each", "rows": _options([(1, 1.5)])}, "probability"),
    ({"_meta": META, "kind": "some", "rows": _options([(1, 1)])}, "kind"),
    ({"_meta": META, "parents": ["a"], "rows": [{"when": {"b": 1}, "options": _options([(1, 1)])}]}, "a row is"),
    ({"_meta": META, "parents": ["a"], "rows": [{"when": {"a": 1}, "options": _options([(1, 1)])},
                                                {"when": {"a": 1}, "options": _options([(2, 1)])}]}, "two rows"),
])
def test_a_table_that_is_not_well_formed_fails_to_parse(data, error):
    with pytest.raises(ValueError, match=error):
        parse("t", data)


def test_a_cycle_or_a_parent_that_is_not_a_field_fails():
    @dataclass(frozen=True, kw_only=True)
    class Loop:
        a: int = derived(lambda b: b, parents=("b",), source="this test")
        b: int = derived(lambda a: a, parents=("a",), source="this test")

    @dataclass(frozen=True, kw_only=True)
    class Orphan:
        a: int = derived(lambda c: c, parents=("c",), source="this test")

    with pytest.raises(ValueError, match="cycle"):
        registry(Loop)
    with pytest.raises(ValueError, match="not a field"):
        registry(Orphan)
