"""The screens of a seed are the formula of their two public sources, with no parent (#419, the 77).

`screens.json` is what `scripts/tables/mozilla_hardware.py` writes: P(R), the share of each of the 13 monitor
resolutions the Mozilla hardware report names (device pixels, renormalised, `Other` left out), times P(s | R), the scale
Windows gives that resolution, fitted by EM to the CSS resolutions of StatCounter (desktop, worldwide, November 2026) on
the scales Windows offers for it. Nothing public crosses the screen with the GPU, so the table has no parent.

This file fixes the quotes of the table against the formula of the script (not against numbers written here), and the
controls of the design: the scales of 1920x1080 are about 70/20/10 at 100/125/150% (StatCounter alone says that), and the
resolutions that StatCounter shows at their own size, 1366x768 and 1440x900, are at 100%. The marginal scale over every
resolution is printed by `python scripts/tables/mozilla_hardware.py screens-report` next to the figures Mozilla gave for
Windows (bug 1974034); they are internal and cannot be checked, so no test holds them.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from invisible_core import window_frame
from invisible_core._fpforge.generate import REGISTRY, TABLES
from invisible_core.constants import WINDOW_FRAME_BY_DPR

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "tables" / "mozilla_hardware.py"
#: How far the table may be from the formula: both are floats of the same sums, written and read back.
EXACT = 1e-12


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("_tables_mozilla_hardware_screens", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def model(script):
    return script.screen_model()


def _options():
    return {(o.value["width"], o.value["height"], o.value["dpr"]): o.p / o.q for o in TABLES["screens"].rows([])}


def _share(width, height):
    return {dpr: weight for (w, h, dpr), weight in _options().items() if (w, h) == (width, height)}


def test_the_screen_has_no_parent():
    """Known-bad: the 76 table, drawn for the class of the GPU (`gpu.class_tier`), so a screen was a function of the GPU
    that no source crosses it with."""
    assert TABLES["screens"].parents == ()
    assert REGISTRY.field("screen.panel").declared.parents == ()


def test_the_quotes_of_the_table_are_those_of_the_formula_of_its_script(script, model):
    """Known-bad: a weight of screens.json changed by hand (the byte test of the script catches the file, this names
    the quote): every pair (resolution, scale) weighs P(R) * P(s | R), and a pair under SCREEN_FLOOR is not there."""
    total = 0.0
    wanted = {}
    for w, h, share in model["resolutions"]:
        for percent, p in model["scales"][(w, h)]:
            weight = float(share) * p
            if weight >= script.SCREEN_FLOOR:
                wanted[(w, h, percent / 100)] = weight
                total += weight
    got = _options()
    assert sorted(got) == sorted(wanted)
    assert abs(sum(got.values()) - 1) < EXACT
    for key, weight in wanted.items():
        assert abs(got[key] - weight / total) < EXACT, (key, got[key], weight / total)


def test_a_resolution_weighs_the_share_of_the_report(script, model):
    """P(R) is the report's share of `resolution_<w>x<h>` over the 13 it names, with `Other` left out: the pairs of a
    resolution add up to it, less what the floor leaves out. Known-bad: `Other` renormalised in, or the 13 shares not
    renormalised (the report's 13 add up to 90.78%)."""
    figures = json.loads(script.EXTRACT.read_text(encoding="utf-8"))["figures"]
    named = {k[len("resolution_"):]: v for k, v in figures.items() if k.startswith("resolution_") and not k.endswith("Other")}
    assert len(named) == 13
    total = sum(named.values())
    options = _options()
    for name, share in named.items():
        w, h = map(int, name.split("x"))
        got = sum(weight for (ow, oh, _), weight in options.items() if (ow, oh) == (w, h))
        assert abs(got - share / total) < 1e-5, (name, got, share / total)
    assert {(w, h) for w, h, _ in options} == {tuple(map(int, name.split("x"))) for name in named}


def test_every_scale_of_the_table_is_one_windows_offers_for_that_resolution():
    """Known-bad: a scale Windows does not offer on the screen (200% on a 1366x768 panel, which keeps 800x600), which no
    Windows machine has and the window frame refuses."""
    for (w, h, dpr), _ in _options().items():
        assert dpr in WINDOW_FRAME_BY_DPR, (w, h, dpr)
        assert window_frame.offers_scale(dpr, w, h), (w, h, dpr)


def test_1080p_is_about_70_20_10_at_100_125_150_percent():
    """The design's control: StatCounter alone says 1920x1080, 1536x864 and 1280x720 split 65.7/23.4/11.0 (September
    2026), 60.8/20.8/18.3 (June) and 61.4/26.8/11.8 (March); the fit, which also has to explain the other resolutions,
    gives 73.5/20.3/6.2, within 5 points of 70/20/10. Known-bad: the 76 table's 62/24/14 from main."""
    share = _share(1920, 1080)
    total = sum(share.values())
    assert set(share) == {1.0, 1.25, 1.5}
    for dpr, wanted in ((1.0, 0.70), (1.25, 0.20), (1.5, 0.10)):
        assert abs(share[dpr] / total - wanted) < 0.05, (dpr, share[dpr] / total)


@pytest.mark.parametrize("width, height", [(1366, 768), (1440, 900)])
def test_a_resolution_that_statcounter_shows_at_its_own_size_is_at_100_percent(width, height):
    """1366x768 and 1440x900 are named by StatCounter at their own size (7.18% and 2.98%), and the fit puts these
    resolutions at 100% and nowhere else (the design: the widths under 1600 that the data tells apart come out at 100% or
    nearly). 1024x768 and 1280x1024 are not in this control: StatCounter names none of their sizes."""
    share = _share(width, height)
    assert share[1.0] / sum(share.values()) > 0.99, share


def test_the_sizes_no_resolution_gives_are_left_out_and_counted(script, model):
    """The CSS sizes StatCounter names that no (resolution, scale) of the table produces are discarded, and the script
    prints their share. Known-bad: such a size renormalised into the fit, which would push a resolution to a scale that
    gives a size it never has."""
    produced = {"%dx%d" % script.css_size(w, h, p) for w, h, _ in model["resolutions"]
                for p in window_frame.offered_scales(w, h)}
    _, _, counted = script.statcounter()
    assert set(model["discarded"]) == {c for c in counted if c not in produced} != set()
    assert set(model["observed"]) == {c for c in counted if c in produced}
    assert abs(sum(model["observed"].values()) - 1) < EXACT
    assert round(sum(model["discarded"].values()), 2) == 9.83


def test_the_resolutions_the_data_does_not_tell_apart_keep_their_uniform_start(model):
    """A resolution none of whose sizes StatCounter names (1024x768, 1280x1024, 3440x1440) has no data for its scale, and
    the fit leaves the uniform start the design gives it. Fixed so that a change that moves them says so."""
    for resolution in ((1024, 768), (1280, 1024), (3440, 1440)):
        scales = model["scales"][resolution]
        assert len({round(p, 12) for _, p in scales}) == 1, (resolution, scales)
