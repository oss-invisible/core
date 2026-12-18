"""The thread count of a persona is one that a machine with its GPU has (#419).

An integrated GPU comes with its processor, so `hardware.concurrency` is a child of `gpu.device`: a device with a GPU
family draws only the counts of the processors whose GPU is of that family
(scripts/tables/sources/integrated-gpu-processors.json, written by scripts/tables/processor_threads.py into
threads.json); a card goes with any processor. Before, the count was drawn without looking at the GPU, from a
marginal with Brave's odd counts in it: 10, 14 and 22 threads came with Intel GPUs older than Core Ultra, 32 with
Tiger Lake, and 3, 5, 7 or 9 with anything.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from invisible_core import generate_profile
from invisible_core._fpforge.profile import _TABLES

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "scripts" / "tables" / "sources"
FAMILIES = json.loads((SOURCES / "integrated-gpu-processors.json").read_text(encoding="utf-8"))["families"]
DEVICES = json.loads((ROOT / "src" / "invisible_core" / "_fpforge" / "data" / "win_gfx_devices.json")
                     .read_text(encoding="utf-8"))["by_renderer"]
FAMILY = {d["label"]: d["family"] for devs in DEVICES.values() for d in devs}
DEVICE_ID = {d["label"]: d["device_id"] for devs in DEVICES.values() for d in devs}
#: The invariants of a seed's machine are held wider (tests/_no_impossible_value.py); this sweep sees every device.
SEEDS = 3000


@pytest.fixture(scope="module")
def fleet():
    return [generate_profile(seed) for seed in range(SEEDS)]


def _counts(label):
    return {int(n) for n in FAMILIES[FAMILY[label]]["threads"]}


def test_an_integrated_gpu_has_a_count_of_its_family_s_processors(fleet):
    """Known-bad: 14 or 22 threads with a UHD 630, 32 with an Iris Xe of Tiger Lake."""
    wrong = {p.seed: (p.gpu.device, p.hardware.concurrency) for p in fleet
             if FAMILY[p.gpu.device] and p.hardware.concurrency not in _counts(p.gpu.device)}
    assert not wrong, dict(list(wrong.items())[:10])
    seen = {p.gpu.device for p in fleet if FAMILY[p.gpu.device]}
    assert seen == {label for label, family in FAMILY.items() if family}


def test_an_intel_gpu_older_than_core_ultra_never_has_10_14_18_or_22(fleet):
    """Only Core Ultra has those counts among Intel's processors; its GPU family here is gen12-arl."""
    intel = [p for p in fleet if FAMILY[p.gpu.device] and FAMILY[p.gpu.device].startswith("gen")
             and FAMILY[p.gpu.device] != "gen12-arl"]
    assert len(intel) > 1500
    assert not [p.seed for p in intel if p.hardware.concurrency in (10, 14, 18, 22)]


def test_no_persona_has_an_odd_thread_count(fleet):
    """Known-bad: 3, 5, 7 or 9 threads on 3% of seeds, Brave's random counts under Chrome's userAgent."""
    assert not [p.seed for p in fleet if p.hardware.concurrency % 2]


def test_a_card_goes_with_every_count():
    """A card goes with any processor: its row is every count of the marginal, the same for every card."""
    cards = [label for label, family in FAMILY.items() if not family]
    rows = {label: {o.value for o in _TABLES["threads"].rows([label])} for label in cards}
    assert cards and all(row == rows[cards[0]] for row in rows.values())
    assert rows[cards[0]] == {2, 4, 6, 8, 10, 12, 14, 16, 20, 22, 24, 28, 32}


def test_every_integrated_device_is_an_id_of_its_family():
    """The weight of a device is its family's share in Firefox's report, and its counts its family's processors', so
    the family is the one the report counts the device's id in. Known-bad: the UHD 620 of Kaby Lake Refresh (5917)
    declared in gen9-kabylake-gt2, which gave it twice the share of the family the report counts it in."""
    for label, family in FAMILY.items():
        if family:
            assert DEVICE_ID[label].lower().removeprefix("0x") in FAMILIES[family]["ids"], (label, family)
