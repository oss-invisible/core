"""The thread count of a persona is one that a machine with its processor has (#419).

A processor decides the integrated GPU and the thread count of its machine. `hardware.cpu_family` is the family of the
processor: with an integrated GPU the family of the processors that carry it, with a card a family drawn on its own
(cpu_families.json). `hardware.concurrency` is a thread count of the processors of that family, weighed by the physical
cores Firefox's report counts (threads.json; both written by scripts/tables/processor_threads.py from
scripts/tables/sources/integrated-gpu-processors.json and mozilla-hardware-report.json).

The family is a child of the device and not its parent, so that a pin of the device brings its processor with it.

Before #419 the count was drawn without looking at the GPU, from a marginal with Brave's odd counts in it: 10, 14 and
22 threads came with Intel GPUs older than Core Ultra, 32 with Tiger Lake, and 3, 5, 7 or 9 with anything.
"""
from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import pytest

from invisible_core import generate_profile
from invisible_core._fpforge.generate import TABLES

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "scripts" / "tables" / "sources"
FAMILIES = json.loads((SOURCES / "integrated-gpu-processors.json").read_text(encoding="utf-8"))["families"]
FIGURES = json.loads((SOURCES / "mozilla-hardware-report.json").read_text(encoding="utf-8"))["figures"]
DEVICES = json.loads((ROOT / "src" / "invisible_core" / "_fpforge" / "data" / "win_gfx_devices.json")
                     .read_text(encoding="utf-8"))["by_renderer"]
RENDERER = {d["label"]: renderer for renderer, devs in DEVICES.items() for d in devs}
FAMILY = {d["label"]: d["family"] for devs in DEVICES.values() for d in devs}
DEVICE_ID = {d["label"]: d["device_id"] for devs in DEVICES.values() for d in devs}
#: The invariants of a seed's machine are held wider (tests/_no_impossible_value.py); this sweep sees every device.
SEEDS = 3000


@pytest.fixture(scope="module")
def fleet():
    return [generate_profile(seed) for seed in range(SEEDS)]


def _counts(family):
    return {p["threads"] for p in FAMILIES[family]["processors"] if p["threads"] % 2 == 0}


def _shares(table, key):
    options = TABLES[table].rows([key])
    total = sum(Fraction(o.p, o.q) for o in options)
    return {o.value: float(Fraction(o.p, o.q) / total) for o in options}


def test_an_integrated_gpu_comes_with_its_processor_family_and_a_count_of_it(fleet):
    """Known-bad: 14 or 22 threads with a UHD 630, 32 with an Iris Xe of Tiger Lake."""
    integrated = [p for p in fleet if FAMILY[p.gpu.device]]
    assert not [p.seed for p in integrated if p.hardware.cpu_family != FAMILY[p.gpu.device]]
    wrong = {p.seed: (p.gpu.device, p.hardware.concurrency) for p in integrated
             if p.hardware.concurrency not in _counts(p.hardware.cpu_family)}
    assert not wrong, dict(list(wrong.items())[:10])
    assert {p.gpu.device for p in integrated} == {label for label, family in FAMILY.items() if family}


def test_a_card_goes_with_any_processor_family_and_a_count_of_the_one_it_has(fleet):
    """A card's processor family is drawn on its own: the same table for every card, every family in it, Intel and
    AMD as the report weighs their processors."""
    cards = [label for label, family in FAMILY.items() if not family]
    rows = {label: _shares("cpu_families", label) for label in cards}
    assert cards and all(row == rows[cards[0]] for row in rows.values())
    assert set(rows[cards[0]]) == {family for family in FAMILY.values() if family}
    amd = sum(share for family, share in rows[cards[0]].items() if not family.startswith("gen"))
    vendors = FIGURES["cpuVendor_GenuineIntel"] + FIGURES["cpuVendor_AuthenticAMD"]
    assert amd == pytest.approx(FIGURES["cpuVendor_AuthenticAMD"] / vendors, abs=1e-5)
    with_a_card = [p for p in fleet if not FAMILY[p.gpu.device]]
    assert {p.hardware.cpu_family for p in with_a_card} == set(rows[cards[0]])
    assert not [p.seed for p in with_a_card if p.hardware.concurrency not in _counts(p.hardware.cpu_family)]


def test_a_pinned_device_brings_its_processor_family_and_a_count_of_it():
    """The reason the family is a child of the device. Known-bad: the family as the parent of the device, where a
    pinned Arrow Lake GPU keeps the processor the seed drew, and with it 4 threads of a Tiger Lake."""
    device = "arl_6629"
    pin = {"gpu.renderer": RENDERER[device], "gpu.vendor": "Google Inc. (Intel)", "gpu.device": device}
    seen = set()
    for seed in range(300):
        free, pinned = generate_profile(seed), generate_profile(seed, pin)
        assert pinned.hardware.cpu_family == "gen12-arl"
        assert pinned.hardware.concurrency in _counts("gen12-arl")
        seen.add(free.hardware.cpu_family)
    assert len(seen) > 5, "the seeds of this test draw other families when nothing is pinned"


def test_the_cores_weigh_as_the_report_counts_them_and_the_threads_as_the_processors_have_them():
    """Tiger Lake by hand: its processors have 2 cores (one with 2 threads, three with 4) or 4 cores (8 threads)."""
    processors = [(p["cores"], p["threads"]) for p in FAMILIES["gen12-tigerlake-gt2"]["processors"]]
    assert sorted(set(processors)) == [(2, 2), (2, 4), (4, 8)]
    assert processors.count((2, 2)) == 1 and processors.count((2, 4)) == 3
    two, four = FIGURES["cpuCores_2"], FIGURES["cpuCores_4"]
    expected = {2: two / (two + four) / 4, 4: two / (two + four) * 3 / 4, 8: four / (two + four)}
    assert _shares("threads", "gen12-tigerlake-gt2") == pytest.approx(expected, abs=1e-5)


def test_a_count_of_cores_the_report_does_not_name_weighs_an_equal_part_of_its_other():
    """Arrow Lake has 18, 20 and 24 cores, and Alder and Raptor Lake 5: the report names none of the four."""
    unnamed = sorted({p["cores"] for family in FAMILIES.values() for p in family["processors"]
                      if p["threads"] % 2 == 0 and f"cpuCores_{p['cores']}" not in FIGURES})
    assert unnamed == [5, 18, 20, 24]
    each = FIGURES["cpuCores_Other"] / len(unnamed)
    cores = {p["cores"] for p in FAMILIES["gen12-arl"]["processors"]}
    total = sum(FIGURES.get(f"cpuCores_{c}", each) for c in cores)
    twenty = [p["threads"] for p in FAMILIES["gen12-arl"]["processors"] if p["cores"] == 20]
    assert set(twenty) == {20}
    assert _shares("threads", "gen12-arl")[20] == pytest.approx(each / total, abs=1e-5)


def test_an_intel_gpu_older_than_core_ultra_never_has_10_14_18_or_22(fleet):
    """Only Core Ultra has those counts among Intel's processors; its GPU family here is gen12-arl."""
    intel = [p for p in fleet if FAMILY[p.gpu.device] and FAMILY[p.gpu.device].startswith("gen")
             and FAMILY[p.gpu.device] != "gen12-arl"]
    assert len(intel) > 1500
    assert not [p.seed for p in intel if p.hardware.concurrency in (10, 14, 18, 22)]


def test_no_persona_has_an_odd_thread_count(fleet):
    """Known-bad: 3, 5, 7 or 9 threads on 3% of seeds, Brave's random counts under Chrome's userAgent; the 5 threads
    of the Celeron 7305, which the processors file lists and the table leaves out."""
    assert not [p.seed for p in fleet if p.hardware.concurrency % 2]
    assert ("Celeron 7305", 5) in {(p["name"], p["threads"]) for p in FAMILIES["gen12-alderlake-gt2"]["processors"]}
    assert not [count for name in FAMILIES for count in _shares("threads", name) if count % 2]


def test_every_integrated_device_is_an_id_of_its_family():
    """The weight of a device is its family's share in Firefox's report, and its processor that family's, so the
    family is the one the report counts the device's id in. Known-bad: the UHD 620 of Kaby Lake Refresh (5917)
    declared in gen9-kabylake-gt2, which gave it twice the share of the family the report counts it in."""
    for label, family in FAMILY.items():
        if family:
            assert DEVICE_ID[label].lower().removeprefix("0x") in FAMILIES[family]["ids"], (label, family)
