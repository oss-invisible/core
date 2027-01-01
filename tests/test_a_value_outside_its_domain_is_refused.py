"""A value outside the domain of its field is refused by the generator, whoever gives it (D3, #419).

Every field a pin may name declares its domain (`one_of`, `between` or `matching`, `_fpforge/declare.py`), and the
generator refuses a value outside it, with the field and the domain in the message: the value of a pin, of a table
row, of a derivation and of a constant. A record is refused whole as well: a screen is not a width, a height and a
scale that are each possible, but a scale that Windows offers on a panel of that size. And no row of a table is dead:
an option with a weight of 0, or a row for parents' values that no seed reaches, is a value kept for a machine that
does not exist.

Known-bad: the generator before D3, where `generate_profile(7, pin={"screen.width": 100, ...})` and a screen of
1366x768 at 150% gave a profile, the first with a window narrower than any Windows runs and the second a scale the
Windows of that panel does not offer, and where a table could keep a row that no seed reaches.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import pytest

from invisible_core._fpforge import declare
from invisible_core._fpforge.declare import constant, derived, drawn, registry, the_seed
from invisible_core._fpforge.generate import REGISTRY, check_tables, generate_profile, pin_keys
from invisible_core._fpforge.profile import Panel
from invisible_core._fpforge.tables import parse

pytestmark = pytest.mark.unit

SEED = 7
META = {"source": "this test", "sha256": "0" * 64, "script": "tests/test_a_value_outside_its_domain_is_refused.py"}


def _domain(key):
    return getattr(REGISTRY.field(key).declared, "domain", None)


@pytest.mark.parametrize("key", pin_keys())
def test_every_field_a_pin_may_name_declares_its_domain(key):
    assert _domain(key) is not None, "%s: a field a pin may name declares the values it can take" % key


def _outside(domain, value):
    """A value of the type of `value` that the domain does not hold, or None when there is none (a bool)."""
    if domain.kind == "one_of":
        if isinstance(value, bool):
            return None
        if isinstance(value, float):
            return 1.33
        if isinstance(value, int):
            return max(v for v in domain.values if isinstance(v, int)) + 1
        return "\0"
    if domain.kind == "between":
        return (domain.hi + 1,) if isinstance(value, tuple) else domain.hi + 1
    if isinstance(value, tuple):
        return None
    return next(v for v in ("", "\n", "|\n|") if not domain.holds(v))


def _the_record_of(key):
    """The keys of the record that `key` is a part of, with their values on the machine of SEED."""
    f = REGISTRY.field(key)
    if f.declared.kind != "part":
        return {key: None}
    return {p.key: None for p in REGISTRY.parts[f.declared.parents[0]]}


def _value_of(profile, key):
    group, _, name = key.rpartition(".")
    return getattr(getattr(profile, group), name) if group else getattr(profile, name)


@pytest.mark.parametrize("key", pin_keys())
def test_a_pin_outside_the_domain_of_its_field_is_refused_with_the_field_and_the_domain(key):
    profile = generate_profile(SEED)
    domain = _domain(key)
    assert domain is not None
    outside = _outside(domain, _value_of(profile, key))
    if outside is None:
        # A bool is True or False and the domain holds both: no value of its type is outside it, so what is refused is a value of another type (never a skip).
        assert isinstance(_value_of(profile, key), bool), "%s: a field with no value outside its domain is a bool, not a %s" % (key, type(_value_of(profile, key)).__name__)
        with pytest.raises(ValueError, match=re.escape("%s: 2 is not a bool" % key)):
            generate_profile(SEED, pin={k: _value_of(profile, k) for k in _the_record_of(key)} | {key: 2})
        return
    assert not domain.holds(outside)
    # A part of a record is given with the others at their values: a pin of some of the parts only is the options
    # of the table that agree, which a value outside the domain has none of.
    pin = {k: _value_of(profile, k) for k in _the_record_of(key)}
    pin[key] = outside
    with pytest.raises(ValueError) as refused:
        generate_profile(SEED, pin=pin)
    if REGISTRY.field(key).declared.check:  # a field with a check of its own is refused, first, with the words of it
        return
    assert "pin " + key + ":" in str(refused.value) and re.search(r"is not (one of|between|a text)", str(refused.value))


@pytest.mark.parametrize("mode", [5, 6])
def test_the_text_rendering_mode_that_does_not_match_retail_is_refused(mode):
    """NATURAL_SYMMETRIC (5) does not match retail (page-05); OUTLINE (6) would be GDI classic on Windows and the
    default mode on Linux."""
    with pytest.raises(ValueError, match="font.cleartype_rendering_mode cannot be %d" % mode):
        generate_profile(1, pin={"font.cleartype_rendering_mode": mode})


@pytest.mark.parametrize("key, first_refused", [("hardware.concurrency", 129), ("font.cleartype_contrast", 101),
                                                ("font.freetype_gamma", 401), ("font.freetype_contrast", 101)])
def test_a_value_the_engine_would_cut_is_refused(key, first_refused):
    """A pin the engine cuts, or answers where Firefox never would, is a declared value no page reads."""
    with pytest.raises(ValueError, match="pin %s: .*is not between" % key):
        generate_profile(SEED, pin={key: first_refused})


def test_a_value_of_another_type_is_refused_before_the_domain():
    with pytest.raises(ValueError, match="screen.height: '720' is not a int"):
        generate_profile(SEED, pin={"screen.width": 1280, "screen.height": "720", "screen.dpr": 1.0})
    with pytest.raises(ValueError, match="codec.av1_enabled: 1 is not a bool"):
        generate_profile(SEED, pin={"codec.av1_enabled": 1})


@pytest.mark.parametrize("pin, why", [
    ({"screen.width": 1366, "screen.height": 768, "screen.dpr": 1.5}, "does not offer 150% on a 1366x768 screen"),
    ({"screen.width": 1920, "screen.height": 1080, "screen.dpr": 2.0}, "does not offer 200% on a 1920x1080 screen"),
    ({"screen.width": 3840, "screen.height": 2160, "screen.dpr": 4.0}, "does not offer 400% on a 3840x2160 screen"),
], ids=["1366x768-at-150", "1920x1080-at-200", "3840x2160-at-400"])
def test_a_screen_whose_scale_the_panel_does_not_offer_is_refused_whole(pin, why):
    """Each of the three is a possible value alone (a width Windows runs, a scale it offers somewhere): the record is
    what Windows does not draw."""
    with pytest.raises(ValueError, match="pin screen.width, screen.height, screen.dpr together: .*" + why):
        generate_profile(SEED, pin=pin)


def test_a_screen_the_panel_offers_is_accepted():
    profile = generate_profile(SEED, pin={"screen.width": 1366, "screen.height": 768, "screen.dpr": 1.0})
    assert (profile.screen.width, profile.screen.height, profile.screen.dpr) == (1366, 768, 1.0)


# ── the domains ────────────────────────────────────────────────────────────

def test_a_domain_holds_what_it_says_and_nothing_else():
    one_of, between, matching = declare.one_of, declare.between, declare.matching
    assert one_of(1, 2, source="t").holds(2) and not one_of(1, 2, source="t").holds(3)
    assert not one_of(1, 2, source="t").holds(True) and not one_of(True, False, source="t").holds(1), "for Python True is 1: for the engine it is not"
    assert one_of(1.0, 1.25, source="t").holds(1) and one_of("a", source="t").holds("a") and not one_of("a", source="t").holds("A")
    assert between(1, 3, source="t").holds(1) and between(1, 3, source="t").holds(3) and not between(1, 3, source="t").holds(3.5) and not between(1, 3, source="t").holds(0)
    assert not between(0, 1, source="t").holds(True) and not between(1, 3, source="t").holds("2")
    assert between(0, 255, source="t").holds((0, 128, 255)) and not between(0, 255, source="t").holds((0, 256))
    assert matching(r"\d+", source="t").holds("12") and not matching(r"\d+", source="t").holds("12\n") and not matching(r"\d+", source="t").holds(12)
    assert matching(r"a.b", source="t").holds("a\nb"), "a newline is any character"
    for bad in (lambda: one_of(source="t"), lambda: between(3, 1, source="t"), lambda: between(1, 3, source=" ")):
        with pytest.raises(ValueError):
            bad()
    with pytest.raises(TypeError):
        between(1, 3)


def test_every_domain_of_a_field_says_where_its_limits_are_from():
    unsourced = [f.key for f in REGISTRY.fields if f.declared.domain and not f.declared.domain.source.strip()]
    assert not unsourced, unsourced


# ── a table or a constant that is outside the domain of its field does not load ──

@dataclass(frozen=True, kw_only=True)
class Toy:
    seed: int = the_seed()
    kind: str = drawn("kinds", pref=False)
    threads: int = drawn("threads", parents=("kind",))


def _table(name, rows, parents=(), kind="one"):
    return parse(name, {"_meta": META, "kind": kind, "parents": list(parents), "rows": rows})


def _options(pairs):
    return [{"value": value, "weight": weight} for value, weight in pairs]


def _toy(**tables):
    base = {
        "kinds": _table("kinds", _options([("a", 1), ("b", 1)])),
        "threads": _table("threads", [{"when": {"kind": "a"}, "options": _options([(4, 1), (8, 1)])},
                                      {"when": {"kind": "b"}, "options": _options([(8, 1), (16, 1)])}], ["kind"]),
    }
    return {**base, **tables}


def test_the_toy_is_a_valid_world():
    check_tables(registry(Toy), _toy())


def test_a_row_of_a_table_outside_the_domain_of_its_field_does_not_load():
    @dataclass(frozen=True, kw_only=True)
    class Bounded:
        seed: int = the_seed()
        kind: str = drawn("kinds", pref=False)
        threads: int = drawn("threads", parents=("kind",), domain=declare.between(2, 12, source="this test"))

    with pytest.raises(ValueError, match=r"threads: 16 is not between 2 and 12"):
        check_tables(registry(Bounded), _toy())
    with pytest.raises(ValueError, match=r"threads: 'x' is not a int"):
        check_tables(registry(Bounded), _toy(threads=_table(
            "threads", [{"when": {"kind": k}, "options": _options([("x", 1)])} for k in "ab"], ["kind"])))


def test_a_constant_outside_the_domain_of_its_field_does_not_load():
    @dataclass(frozen=True, kw_only=True)
    class Fixed:
        seed: int = the_seed()
        depth: int = constant(32, source="this test", domain=declare.one_of(24, 30, source="this test"))

    with pytest.raises(ValueError, match=r"constant depth: 32 is not one of 24, 30"):
        check_tables(registry(Fixed), {})


def test_a_derived_value_outside_the_domain_of_its_field_is_refused():
    @dataclass(frozen=True, kw_only=True)
    class Doubled:
        seed: int = the_seed()
        kind: str = drawn("kinds", pref=False)
        twice: int = derived(lambda kind: 2 * len(kind) + 20, parents=("kind",), source="this test",
                             domain=declare.between(0, 10, source="this test"))

    from invisible_core._fpforge.generate import compute
    with pytest.raises(ValueError, match=r"derived twice: 22 is not between 0 and 10"):
        compute(registry(Doubled), _toy(), SEED)


def test_a_record_whose_check_refuses_it_does_not_load_as_a_row():
    @dataclass(frozen=True, kw_only=True)
    class Screen:
        seed: int = the_seed()
        panel: Panel = drawn("screens", pref=False, check=lambda panel: _refuse_if_small(panel))
        width: int = declare.part("panel")
        height: int = declare.part("panel")
        dpr: float = declare.part("panel")

    def _refuse_if_small(panel):
        if panel.width < 1000:
            raise ValueError("this test's screen is too small")
        return panel

    rows = _options([({"width": 1920, "height": 1080, "dpr": 1.0}, 1), ({"width": 800, "height": 600, "dpr": 1.0}, 1)])
    with pytest.raises(ValueError, match=r"screens: width, height, dpr together: this test's screen is too small"):
        check_tables(registry(Screen), {"screens": _table("screens", rows)})


# ── no row of a table is dead ──────────────────────────────────────────────

def test_an_option_that_no_seed_picks_does_not_load():
    dead = _toy(kinds=_table("kinds", _options([("a", 1), ("b", 1), ("c", 0)])))
    with pytest.raises(ValueError, match=r"kind: kinds has options with a weight of 0, which no seed picks: 'c'"):
        check_tables(registry(Toy), dead)


def test_a_row_for_values_of_the_parents_that_no_seed_reaches_does_not_load():
    dead = _toy(threads=_table("threads", [{"when": {"kind": "a"}, "options": _options([(4, 1)])},
                                           {"when": {"kind": "b"}, "options": _options([(8, 1)])},
                                           {"when": {"kind": "c"}, "options": _options([(16, 1)])}], ["kind"]))
    with pytest.raises(ValueError, match=r"threads: threads has rows that no seed reaches, for kind=\"c\""):
        check_tables(registry(Toy), dead)


def test_a_row_for_a_value_that_the_parent_gives_only_at_a_weight_of_0_is_dead():
    """The parent has 'c' in its table at weight 0: no seed draws it, so the row of its children is dead."""
    with pytest.raises(ValueError, match=r"has options with a weight of 0"):
        check_tables(registry(Toy), _toy(kinds=_table("kinds", _options([("a", 1), ("b", 1), ("c", 0)]))))


def test_the_tables_of_the_package_have_no_dead_row():
    """`check_tables` runs when the generator loads: this is the same check, read again on the real tables."""
    from invisible_core._fpforge.generate import TABLES
    check_tables(REGISTRY, TABLES)


_DAVID = "Microsoft David - English (United States)|en-US"


@pytest.mark.parametrize("voices", [_DAVID + "|1|1", _DAVID + "|0|0", _DAVID + "|0|1," + _DAVID.replace("David", "Zira") + "|1|1"],
                         ids=["a default voice", "a voice that is not local", "a default voice among good ones"])
def test_a_pinned_voice_no_windows_has_is_refused(voices):
    """Firefox registers every voice of Windows as a local one and names no default (`AddVoice(..., true, true)`,
    `dom/media/webspeech/synth/windows/SapiService.cpp:315-316`; the voices a retail reads, `RetailCaptures`
    `notes/speech-voices.md`), so a pin names no other. Known-bad: the domain that took 0 and 1 in both places."""
    with pytest.raises(ValueError, match="hardware.voices"):
        generate_profile(SEED, pin={"hardware.voices": voices})
