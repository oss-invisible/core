"""Every rule of a machine, on every combination of the fields it reads (#419).

`_invariants.INVARIANTS` are the rules. `RULES` says what each one reads: the fields of the profile whose values make the
combinations, the attributes of the profile and the prefs it looks at. A rule is given those and nothing else (another
read is a `LookupError` or an `AttributeError`, so the declaration cannot be short), and is read on every combination
that the declared fields and their ancestors in the graph can take (`generate._worlds`), with the prefs of a Windows
and of a Linux launch: the core runs on both. A rule with more than `LIMIT`
combinations is red and says how many: split it in rules that read less.

The one field that is a list of options, the browsing history, has one combination: the list of all the options. The
rule that reads it says that no site is in it twice, which a part of a list without a site twice cannot break.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import NamedTuple, Tuple

import pytest

import _every_value_of_a_seed as judge
from invisible_core._fpforge import generate, tables
from invisible_core._invariants import INVARIANTS, P, RENDERER, THREADS, VENDOR, _as_read

pytestmark = pytest.mark.unit

LIMIT = 200_000
SEED = 7
SYSTEMS = ("win32", "linux")


class Reads(NamedTuple):
    fields: Tuple[str, ...]
    prefs: Tuple[str, ...] = ()
    profile: Tuple[str, ...] = ()


GPU = ("gpu.renderer", "gpu.vendor")
SCREEN = ("screen.width", "screen.height", "screen.dpr")
PANEL_PREFS = (P + "screen.device_width", P + "screen.device_height", "layout.css.devPixelsPerPx")
CODEC_FIELDS = ("codec.av1_enabled", "codec.webm_encoder_enabled", "codec.mediasource_webm", "codec.mediasource_mp4")

RULES = {
    "vendor": Reads(GPU, prefs=(RENDERER, VENDOR)),
    "software": Reads(GPU, prefs=(RENDERER, VENDOR)),
    "device": Reads((*GPU, "gpu.device"), prefs=(RENDERER,), profile=("gpu.device",)),
    "page": Reads((*GPU, "hardware.concurrency", *SCREEN), prefs=(RENDERER, VENDOR, THREADS, *PANEL_PREFS),
                  profile=(*GPU, "hardware.concurrency", *SCREEN)),
    "even": Reads(("hardware.concurrency",), prefs=(THREADS,)),
    "family": Reads(("gpu.device", "hardware.concurrency"), prefs=(THREADS,), profile=("gpu.device",)),
    "core-ultra": Reads(("gpu.device", "hardware.concurrency"), prefs=(THREADS,), profile=("gpu.device",)),
    "scale": Reads(SCREEN, prefs=PANEL_PREFS),
    "css-size": Reads(SCREEN, prefs=(*PANEL_PREFS, P + "screen.width", P + "screen.height")),
    "work-area": Reads((*SCREEN, "windows_version"),
                       prefs=(*PANEL_PREFS, P + "screen.avail_device_width", P + "screen.avail_device_height"),
                       profile=("windows_version",)),
    "codecs": Reads(CODEC_FIELDS, prefs=("media.av1.enabled", "media.encoder.webm.enabled", "media.webm.enabled",
                                         "media.mp4.enabled")),
    "msaa": Reads(("webgl.msaa_samples",), prefs=("webgl.msaa-samples",), profile=("webgl.msaa_samples",)),
    "touch": Reads(("hardware.max_touch_points",),
                   prefs=("dom.maxtouchpoints.testing.value", "dom.w3c_touch_events.enabled", "ui.allPointerCapabilities")),
    "render-seed": Reads(("webgl.render_noise_seed",), prefs=(P + "fpp.hw_seed",)),
    "history": Reads(("browsing_history",), profile=("browsing_history",)),
    "quota": Reads(("hardware.storage_quota_mb", "hardware.disk_size_gb", "hardware.disk_reserved_mib",
                    "hardware.disk_capacity_kib"), prefs=(P + "storage.disk_capacity_kib",),
                   profile=("hardware.storage_quota_mb",)),
}


class Only(dict):
    """The declared prefs, and a `LookupError` for any other, by `[]` or by `get`."""

    def __missing__(self, key):
        raise LookupError("the rule reads the pref %s, which it does not declare" % key)

    def get(self, key, default=None):
        return self[key]


def _only_profile(profile, keys):
    out = SimpleNamespace()
    for key in keys:
        node, value = out, profile
        *groups, name = key.split(".")
        for group in groups:
            value = getattr(value, group)
            if not hasattr(node, group):
                setattr(node, group, SimpleNamespace())
            node = getattr(node, group)
        setattr(node, name, getattr(value, name))
    return out


def _worlds(fields):
    by_key = {f.key: f for f in generate.REGISTRY.fields}
    lists = [k for k in fields if by_key[k].declared.kind == "drawn"
             and generate.TABLES[by_key[k].declared.table].kind == "each"]
    worlds = generate._worlds(generate.REGISTRY, generate.TABLES, [k for k in fields if k not in lists])
    for key in lists:
        every = [dict(o.value) for o in generate.TABLES[by_key[key].declared.table].rows([])]
        worlds = [{**world, key: every} for world in worlds]
    return worlds


def _machine_of(world):
    values = {}
    for f in generate.REGISTRY.fields:
        values[f.key] = world[f.key] if f.key in world else generate._one(SEED, generate.REGISTRY, f, generate.TABLES,
                                                                          values, {})
    return generate.build(generate.REGISTRY, values)


def _read(profile, system):
    return _as_read(judge._prefs(profile, system))


def _proof(rules):
    """{rule's name: (the number of combinations, [(combination, value)] that break it)}. The rules that declare the
    same fields share their machines."""
    by_fields = {}
    for rule in rules:
        by_fields.setdefault(frozenset(RULES[rule.name].fields), []).append(rule)
    out = {}
    for fields, group in by_fields.items():
        worlds = _worlds(sorted(fields))
        if len(worlds) > LIMIT:
            raise AssertionError("%s: %d combinations of %s, more than %d: split the rule" % (
                ", ".join(r.name for r in group), len(worlds), sorted(fields), LIMIT))
        broken = {r.name: [] for r in group}
        for world in worlds:
            profile = _machine_of(world)
            for system in SYSTEMS:
                prefs = _read(profile, system)
                for rule in group:
                    reads = RULES[rule.name]
                    value = rule.broken(_only_profile(profile, reads.profile),
                                        Only({k: prefs[k] for k in reads.prefs}))
                    if value:
                        world_read = {k: world[k] for k in fields if k != "browsing_history"}
                        broken[rule.name].append(({**world_read, "system": system}, value))
        out.update({r.name: (len(worlds), broken[r.name]) for r in group})
    return out


def test_every_rule_declares_what_it_reads():
    assert set(RULES) == {i.name for i in INVARIANTS}, "a rule without its declaration, or a declaration without a rule"


@pytest.mark.parametrize("rule", INVARIANTS, ids=lambda r: r.name)
def test_a_rule_holds_on_every_combination_of_the_fields_it_reads(rule, record_property):
    count, broken = _proof([rule])[rule.name]
    record_property("combinations", count)
    assert count, rule.name
    assert not broken, "%d times over %d combinations on %s break %s, the first: %r" % (
        len(broken), count, SYSTEMS, rule.name, broken[:3])


def test_the_prefs_a_rule_reads_are_made_by_the_fields_it_declares():
    """Two seeds that agree on a rule's fields agree on its prefs: a pref that another field moves means that the
    combinations of the declared ones do not cover what the rule reads."""
    seen = {}
    for seed in judge.SEEDS:
        profile = generate.generate_profile(seed)
        for system in SYSTEMS:
            prefs = _read(profile, system)
            for name, reads in RULES.items():
                if "browsing_history" in reads.fields:
                    continue
                key = (name, system, json.dumps([judge._plain(_field(profile, k)) for k in reads.fields]))
                value = json.dumps([prefs[k] for k in reads.prefs], sort_keys=True)
                assert seen.setdefault(key, value) == value, (name, system, seed, "another field moves %s" % (
                    reads.prefs,))


def _field(profile, key):
    for part in key.split("."):
        profile = getattr(profile, part)
    return profile


def _with_row(table, value, weight=1e-9):
    data = json.loads((tables.DATA / (table + ".json")).read_text(encoding="utf-8"))
    for row in data["rows"] if data["parents"] else [{"options": data["rows"]}]:
        row["options"].append({"value": value, "weight": weight})
    return {**generate.TABLES, table: tables.parse(table, data)}


def _rule(name):
    return next(i for i in INVARIANTS if i.name == name)


@pytest.mark.parametrize("name", ["even", "family"])
def test_a_bad_row_of_a_table_is_red(monkeypatch, name):
    """Known-bad: 7 threads in every row of `threads`, at a weight of one in a billion, which no seed of the gate
    picks."""
    monkeypatch.setattr(generate, "TABLES", _with_row("threads", 7))
    count, broken = _proof([_rule(name)])[name]
    assert count and broken and "7 threads" in broken[0][1]


def test_a_site_twice_in_the_history_is_red(monkeypatch):
    first = generate.TABLES["browsing_history"].rows([])[0].value
    monkeypatch.setattr(generate, "TABLES", _with_row("browsing_history", {**first, "category": "another"}, 0.5))
    _, broken = _proof([_rule("history")])["history"]
    assert broken and first["name"] in broken[0][1]


def test_a_rule_that_reads_what_it_does_not_declare_is_red(monkeypatch):
    monkeypatch.setitem(RULES, "even", Reads(("hardware.concurrency",), prefs=()))
    with pytest.raises(LookupError, match="does not declare"):
        _proof([_rule("even")])
    monkeypatch.setitem(RULES, "family", Reads(("gpu.device", "hardware.concurrency"), prefs=(THREADS,)))
    with pytest.raises(AttributeError):
        _proof([_rule("family")])


def test_a_rule_with_too_many_combinations_is_red_and_says_how_many(monkeypatch):
    monkeypatch.setitem(globals(), "LIMIT", 10)
    with pytest.raises(AssertionError, match=r"\d+ combinations of .*, more than 10: split the rule"):
        _proof([_rule("even")])
