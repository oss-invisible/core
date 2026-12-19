"""No seed gives a value that no real machine has (#419).

The invariants, each with its source, are in `src/invisible_core/_invariants.py`, where `generate_profile` reads them
for a pin. Here they are checked on the 2,000 seeds of the gate, and each one is shown red on a machine that breaks
it, made with a pin on the loop of the generator (the package refuses it, `test_a_pin_that_makes_an_impossible_
machine_is_refused.py`) or by changing what a page reads: an
invariant that has only ever said "it holds" is not known to be able to say anything else. The 200,000 seeds are the
`wide-judge` job's (`python tests/_no_impossible_value.py wide`).
"""
from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

import _every_value_of_a_seed as judge
import _no_impossible_value as invariants
from _no_impossible_value import RENDERER, THREADS, VENDOR, P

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
    "quota": lambda: _machine({"hardware.storage_quota_mb": 2048}),
    "touch": lambda: _machine(prefs={"dom.w3c_touch_events.enabled": 1}),
    "render-seed": lambda: _machine(prefs={P + "fpp.hw_seed": 0}),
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
