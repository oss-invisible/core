"""The tables the generator draws from decide who every user is: what they must say.

The order of a table changes nothing: every option has its own draw (`_fpforge/pick.py`), so reordering the
personas moves no seed, and a change of a weight moves only the seeds that enter or leave its row
(`test_one_seed_one_draw_one_pick.py`). What a seed gives is held field by field by the judge
(`test_every_value_of_a_seed_is_held.py`), and a table that misses a combination of its parents' values stops the
profile module from loading (`generate.check_tables`). What remains here is what the tables must say.
"""
from __future__ import annotations

import json
import re

import pytest

from invisible_core import generate_profile
from invisible_core._fpforge import profile as P
from invisible_core._fpforge.generate import TABLES
from invisible_core._fpforge.pick import pick_option
from invisible_core._fpforge.tables import DATA
from invisible_core._webgl_personas import _gpu_pool

pytestmark = pytest.mark.unit

_DATA = DATA
_SWEEP = 1500

#: What some named seeds are since #419 moved every seed once, so a failure names something a human recognises. 42
#: is the quickstart's seed.
_ANCHORS = {
    0: "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)",
    1: "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)",
    7: "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)",
    9: "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0, D3D11)",
    42: "ANGLE (AMD, Radeon R9 200 Series Direct3D11 vs_5_0 ps_5_0, D3D11)",
    123: "ANGLE (AMD, Radeon R9 200 Series Direct3D11 vs_5_0 ps_5_0, D3D11)",
    1234: "ANGLE (Intel, Intel(R) HD Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)",
}


@pytest.mark.parametrize("seed,renderer", sorted(_ANCHORS.items()))
def test_a_named_seed_draws_its_gpu(seed, renderer):
    assert generate_profile(seed).gpu.renderer == renderer


def test_the_order_of_the_personas_moves_no_seed():
    """Reversing the 14 rows of the pool used to give 1,409 of 1,500 seeds another GPU, with no entry and no weight
    changed. Each option is scored on its own draw now."""
    personas = TABLES["gpu_personas"].rows([])
    for seed in range(_SWEEP):
        assert pick_option(seed, "gpu.persona", personas) == pick_option(seed, "gpu.persona", personas[::-1])


def test_the_clean_render_seed_list_is_exact():
    """The calibrated clean values, each as likely as the others. 0 is not one: three C++ sites read
    `zoom.stealth.fpp.hw_seed` as off when it is 0 (maxTouchPoints, pointer and hover, the audio noise)."""
    rows = TABLES["webgl_render_noise_seeds"].rows([])
    assert sorted(o.value for o in rows) == [5, 6, 9, 11, 16, 19, 20, 28]
    assert len({o.p * 1000 // o.q for o in rows}) == 1


def test_the_browsing_table_stays_a_credible_history_length():
    """Each site is let in by its own probability, so their sum is the expected number of visited sites. Drift here
    breaks nothing loudly; it makes every history implausibly short or long."""
    for key, options in TABLES["browsing_history"].options.items():
        expected = sum(o.p / o.q for o in options)
        assert 12 <= expected <= 34, (key, expected)
        assert len(options) >= 40, key


def test_the_available_screen_rect_matches_what_the_engine_computes():
    """The taskbar has one home, `constants.TASKBAR_PX`, and the work area, the profile field and the pref the
    engine reads all come from it: the engine answers availHeight as the height less the declared taskbar."""
    from invisible_core.constants import TASKBAR_PX
    from invisible_core.prefs import translate_profile_to_prefs

    assert TASKBAR_PX == 48, "the value the engine compiles in as its floor"
    # The taskbar is 48 CSS pixels at every scale, and the height is in device pixels: the engine is given the height
    # less round_half_up(48 * scale) (`prefs.py`: zoom.stealth.screen.avail_device_height; the taskbar of
    # `StealthPrefList.yaml` is in CSS pixels), which is 48, 60 or 72 device pixels at a scale of 1, 1.25 or 1.5.
    profiles = [generate_profile(seed=s) for s in range(300)]
    assert {p.screen.taskbar_px for p in profiles} == {TASKBAR_PX}
    for p in profiles:
        assert p.screen.height - p.screen.avail_height == int(TASKBAR_PX * p.screen.dpr + 0.5) == p.screen.taskbar_device
    for seed in (1, 42, 777):
        p = generate_profile(seed=seed)
        assert translate_profile_to_prefs(p, timezone="America/New_York")["zoom.stealth.screen.taskbar_px"] == TASKBAR_PX
    # The pin is in CSS pixels; a Windows 11 taskbar is 48 at every scale, or it hides (0) and the work area is the whole
    # screen: 60 is a taskbar no Windows 11 draws, and the package refuses it (`_invariants.py`, work-area).
    pinned = generate_profile(seed=42, pin={"screen.taskbar_px": 0})
    assert pinned.screen.avail_height == pinned.screen.height - 0
    assert translate_profile_to_prefs(pinned, timezone="America/New_York")["zoom.stealth.screen.taskbar_px"] == 0


def test_no_pool_for_any_platform_carries_a_software_renderer():
    """The `win` list is the one the loader reads; the other two are covered too, because the day someone wires
    per-OS personas is the day they go live."""
    software = re.compile(r"basic render|llvmpipe|softpipe|swiftshader|mesa offscreen|virgl|vmware svga", re.I)
    pool = json.loads((_DATA / "webgl_gpu_pool.json").read_text(encoding="utf-8"))
    bad = [(os_key, i, e["prefs"]["zoom.stealth.webgl.renderer"])
           for os_key in ("win", "mac", "lin") for i, e in enumerate(pool[os_key])
           if software.search(e["prefs"]["zoom.stealth.webgl.renderer"] + " " + e.get("vendor", ""))]
    assert not bad, f"software renderer(s) in a persona pool: {bad}"


def test_the_windows_pool_has_one_entry_per_persona():
    """The pool holds the parameters of each persona the profile draws, once: two entries of one renderer could
    disagree, and the prefs would read the first."""
    renderers = [e["renderer"] for e in _gpu_pool()]
    assert len(set(renderers)) == len(renderers)
    assert sorted(renderers) == sorted(o.value["renderer"] for o in TABLES["gpu_personas"].rows([]))


def test_every_persona_of_the_draw_is_in_the_pool_and_has_a_class_the_tables_cover():
    pool = {(e["renderer"], e["vendor"]): e["gpu_class"] for e in _gpu_pool()}
    covered = {json.loads(key[0]) for key in TABLES["screens"].options}
    for o in TABLES["gpu_personas"].rows([]):
        klass = pool.get((o.value["renderer"], o.value["vendor"]))
        assert klass is not None and klass in covered, o.value
