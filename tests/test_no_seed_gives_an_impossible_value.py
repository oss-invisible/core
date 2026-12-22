"""No seed gives a value that no real machine has (#419).

The invariants, each with its source, are in `src/invisible_core/_invariants.py`, where `generate_profile` reads them
for a pin. Here they are checked on the 2,000 seeds of the gate, and each one is shown red on a machine that breaks
it, made with a pin on the loop of the generator (the package refuses it, `test_a_pin_that_makes_an_impossible_
machine_is_refused.py`) or by changing what a page reads: an
invariant that has only ever said "it holds" is not known to be able to say anything else. The 200,000 seeds are the
`wide-judge` job's (`python tests/_no_impossible_value.py wide`).

The seeds are a sample. The exhaustive proof is the other way round: `generate._worlds` lists every combination of
values that the fields drawn from a table can take together, parents before children, and each of them is a machine
that a seed can reach (every option of every table is a draw with a weight above 0, which `check_tables` holds), so
the invariants are read on every machine that can exist, and not on those that 2,000 seeds happened to give.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

import _every_value_of_a_seed as judge
import _no_impossible_value as invariants
from _no_impossible_value import RENDERER, THREADS, VENDOR, P
from invisible_core._fpforge import generate
from invisible_core._invariants import broken_invariants

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
NVIDIA = "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0, D3D11)"
HD = "ANGLE (Intel, Intel(R) HD Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)"
HD_400 = "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)"
SEED = 7


def _machine(pin=None, profile=None, prefs=None):
    """A machine of SEED, with a pin, then a change of the profile no pin makes, then a change of what a page reads."""
    made, read = invariants.machine(SEED, pin)
    if profile:
        made = profile(made)
    return made, {**read, **(prefs or {})}


#: The invariant's name -> a machine that breaks it.
BROKEN = {
    "vendor": lambda: _machine({"gpu.renderer": NVIDIA}, prefs={VENDOR: "Google Inc. (Intel)"}),
    "software": lambda: _machine(prefs={
        RENDERER: "ANGLE (Microsoft, Microsoft Basic Render Driver Direct3D11 vs_5_0 ps_5_0, D3D11)",
        VENDOR: "Google Inc. (Microsoft)"}),
    "device": lambda: _machine({"gpu.renderer": NVIDIA},
                               profile=lambda p: replace(p, gpu=replace(p.gpu, device="uhd630_2145"))),
    "page": lambda: _machine({"hardware.concurrency": 8}, prefs={THREADS: 12}),
    "even": lambda: _machine({"gpu.renderer": NVIDIA, "hardware.concurrency": 7}),
    "family": lambda: _machine({"gpu.renderer": HD, "gpu.device": "irisxe_7085", "hardware.concurrency": 32}),
    "core-ultra": lambda: _machine({"gpu.renderer": HD_400, "gpu.device": "uhd630_2145", "hardware.concurrency": 14}),
    "scale": lambda: _machine(prefs={P + "screen.device_width": 1366, P + "screen.device_height": 768,
                                     "layout.css.devPixelsPerPx": "1.5"}),
    "css-size": lambda: _machine({"screen.width": 1920, "screen.height": 1080, "screen.dpr": 1.25},
                                 prefs={P + "screen.width": 1920}),
    "work-area": lambda: _machine({"screen.width": 1920, "screen.height": 1080, "screen.dpr": 1.25},
                                  prefs={P + "screen.avail_device_height": 1080 - 48}),
    "codecs": lambda: _machine({"codec.av1_enabled": False}),
    "msaa": lambda: _machine(prefs={"webgl.msaa-samples": 8}),
    "touch": lambda: _machine(prefs={"dom.w3c_touch_events.enabled": 1}),
    "render-seed": lambda: _machine(prefs={P + "fpp.hw_seed": 0}),
    "quota": lambda: _machine(prefs={P + "storage.quota_mb": 0}),
    "history": lambda: _machine(profile=lambda p: replace(p, browsing_history=[*p.browsing_history,
                                                                               p.browsing_history[0]])),
}


def test_no_seed_of_the_gate_gives_an_impossible_value():
    """Known-bad: main's generator, where 3% of seeds had an odd thread count and 1.3% a count that no processor with
    their integrated GPU has."""
    found = invariants.sweep(judge.SEEDS)
    assert not found, "%d seeds of %d have an impossible value, the first: %r" % (
        len({seed for seed, _, _ in found}), len(judge.SEEDS), found[:5])


def test_every_invariant_has_a_machine_that_breaks_it():
    assert set(BROKEN) == {i.name for i in invariants.INVARIANTS}
    assert len({i.name for i in invariants.INVARIANTS}) == len(invariants.INVARIANTS)


@pytest.mark.parametrize("invariant", invariants.INVARIANTS, ids=lambda i: i.name)
def test_an_invariant_is_red_on_a_machine_that_breaks_it_and_holds_on_the_seed_s_own(invariant):
    assert invariant.broken(*invariants.machine(SEED)) is None
    value = invariant.broken(*BROKEN[invariant.name]())
    assert isinstance(value, str) and value, invariant.what


def test_a_pin_can_make_an_impossible_machine_and_the_sweep_names_it(monkeypatch):
    """The sweep itself sees one: with seed 3 given 7 threads, it names the seed, the invariant and the value."""
    real = invariants.machine
    monkeypatch.setattr(invariants, "machine", lambda seed, pin=None: real(
        seed, {"gpu.renderer": NVIDIA, "hardware.concurrency": 7} if seed == 3 else pin))
    found = invariants.sweep(range(6))
    assert [(seed, name) for seed, name, _ in found] == [(3, "even")] and "7" in found[0][2]


def test_every_invariant_names_its_source_and_a_file_it_names_is_there():
    """A source is where a reader checks the invariant. A file of this repository it names is looked for under the
    root, the package and its tables; a file of Firefox or of Windows is not here to be found."""
    places = (ROOT, ROOT / "src" / "invisible_core" / "_fpforge" / "data")
    for invariant in invariants.INVARIANTS:
        assert len(invariant.source) > 20 and invariant.what, invariant.name
        for named in re.findall(r"[\w./-]+\.(?:json|py|md)\b", invariant.source):
            assert any((place / named).is_file() for place in places), (invariant.name, named)


# ── every combination a seed can reach, with the invariants ────────────────

#: The fields whose combinations are read together because an invariant reads them together, by the keys `_worlds`
#: takes: the GPU, the thread count and the screen (the `scale` and `css-size` invariants read the screen, the `family`
#: and `core-ultra` ones the device and the threads, and the screen is drawn for the class of the GPU); the screen and
#: the Windows version (the taskbar of `work-area` is the version's). Every other field drawn from a table is read
#: alone: no invariant reads two of them. A field drawn as a list of options (`each`) is not a combination: a seed lets
#: each option in by its own draw, and the 2,000 seeds above are the sample of what they let in.
TOGETHER = (("hardware.concurrency", "screen.panel"), ("screen.panel", "windows_version"))


def _keys_to_read():
    alone = [(f.key,) for f in generate.REGISTRY.fields
             if f.declared.kind == "drawn" and generate.TABLES[f.declared.table].kind == "one"]
    return [*alone, *TOGETHER]


def _machine_of(world, seed=SEED):
    """The profile of `seed` where every field of `world` has the value of the world: the loop of the generator, with
    the world's values in the place of the draws of its fields. A field not in the world is drawn for the seed from its
    parents' values, so a world is never half of a machine."""
    values = {}
    for f in generate.REGISTRY.fields:
        values[f.key] = world[f.key] if f.key in world else generate._one(seed, generate.REGISTRY, f, generate.TABLES,
                                                                          values, {})
    return generate.build(generate.REGISTRY, values)


def _impossible_in_every_world(keys):
    """(the number of machines read, [(the world's values of `keys`, the invariant, the value)]) for every combination
    that `generate._worlds` gives for the fields `keys` and what they are drawn for."""
    count, found = 0, []
    for world in generate._worlds(generate.REGISTRY, generate.TABLES, keys):
        profile = _machine_of(world)
        for invariant, value in broken_invariants(profile, judge._prefs(profile, "win32")):
            found.append(({k: world[k] for k in keys}, invariant.name, value))
        count += 1
    return count, found


@pytest.mark.parametrize("keys", _keys_to_read(), ids=lambda keys: "+".join(keys))
def test_no_combination_of_values_that_a_seed_can_reach_is_an_impossible_machine(keys):
    count, found = _impossible_in_every_world(keys)
    assert count, keys
    assert not found, "%d of %d reachable combinations of %s break an invariant, the first: %r" % (
        len(found), count, keys, found[:3])


def test_the_worlds_of_a_field_with_no_parent_are_the_options_a_seed_can_pick():
    """The proof reads every option that a seed can pick: a field drawn from a table with no parent has a world for
    each option of the table whose weight is above 0, and for no other."""
    for f in generate.REGISTRY.fields:
        table = generate.TABLES[f.declared.table] if f.declared.kind == "drawn" else None
        if table is None or table.kind != "one" or f.declared.parents:
            continue
        live = [o for o in table.rows([]) if o.p]
        assert len(generate._worlds(generate.REGISTRY, generate.TABLES, [f.key])) == len(live) > 0, f.key


def test_an_exhaustive_read_names_the_machine_that_breaks_an_invariant(monkeypatch):
    """The read itself sees one: when every machine has 7 threads, the worlds are named with the invariant."""
    real = _machine_of
    monkeypatch.setitem(globals(), "_machine_of", lambda world, seed=SEED: (
        lambda p: replace(p, hardware=replace(p.hardware, concurrency=7)))(real(world, seed)))
    count, found = _impossible_in_every_world(("windows_version",))
    assert count and len(found) >= count and {name for _, name, _ in found} >= {"even"} and "7" in found[0][2]


def test_a_row_of_a_table_that_makes_an_impossible_machine_is_found_though_no_seed_of_the_gate_picks_it(monkeypatch):
    """Known-bad: a thread count of 7, an odd one, at a weight of one in a billion in every row of `threads`. The 2,000
    seeds of the gate never pick it; the worlds hold it, with the invariant that it breaks."""
    from invisible_core._fpforge import tables

    data = json.loads((tables.DATA / "threads.json").read_text(encoding="utf-8"))
    for row in data["rows"]:
        row["options"].append({"value": 7, "weight": 1e-9})
    monkeypatch.setattr(generate, "TABLES", {**generate.TABLES, "threads": tables.parse("threads", data)})
    assert not invariants.sweep(judge.SEEDS)
    count, found = _impossible_in_every_world(("hardware.concurrency",))
    assert count and {name for _, name, _ in found} >= {"even", "family"}
