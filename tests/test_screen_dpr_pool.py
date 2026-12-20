"""The device pixel ratios the screen table gives 1920x1080 panels, and the shares of the screens the seeds draw.

Until 51.48.0 a 1920x1080 panel was at 100% in 94.8% of seeds and never at 150%, while the Windows fleet runs that panel
at 125% and 150% in about a third of page views: StatCounter's desktop screen resolutions are CSS pixels, so the panel
reads 1920x1080 at 100%, 1536x864 at 125% and 1280x720 at 150%. The 77 table (screens.json) is what
`scripts/tables/mozilla_hardware.py` computes from the Mozilla report and StatCounter of November 2026 (the table
against the script: test_the_screens_of_a_seed_are_the_formula_of_their_sources.py). Here the seeds are held to the
table: the scale mix of the 1920x1080 panels the script computes, within 3 points, and every screen's share of the seeds
within 4 standard errors of its weight in the table. The script prints the mix (73.5/20.3/6.2 at 100/125/150%; the
70/20/10 of the design was an estimate, not a source, and no test holds it).
"""
import collections
import importlib.util
import math
from pathlib import Path

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "tables" / "mozilla_hardware.py"
SEEDS = 4000


def _computed_by_the_script():
    """{(width, height, dpr): share of the screens} as the script computes it from its fixed sources."""
    spec = importlib.util.spec_from_file_location("_tables_mozilla_hardware_dpr_pool", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {(o["value"]["width"], o["value"]["height"], o["value"]["dpr"]): o["weight"]
            for o in module.screen_options()}


@pytest.mark.unit
def test_1080p_panels_follow_the_fleet_scale_mix():
    """Known-bad: the 51.48.0 table, 94.8 / 5.2 / 0.0."""
    computed = {dpr: share for (w, h, dpr), share in _computed_by_the_script().items() if (w, h) == (1920, 1080)}
    target = {dpr: share / sum(computed.values()) for dpr, share in computed.items()}
    assert set(target) == {1.0, 1.25, 1.5}
    counts = collections.Counter()
    for seed in range(1, SEEDS + 1):
        screen = generate_profile(seed).screen
        if (screen.width, screen.height) == (1920, 1080):
            counts[screen.dpr] += 1
    total = sum(counts.values())
    assert total > SEEDS / 2, "1080p is more than half of the seeds; the sample says %d of %d" % (total, SEEDS)
    for dpr, share in target.items():
        assert abs(counts[dpr] / total - share) < 0.03, (dpr, counts[dpr] / total, dict(counts))
    assert set(counts) <= set(target), dict(counts)


@pytest.mark.unit
def test_the_shares_of_the_screens_of_the_seeds_follow_the_table():
    """Each screen (resolution and scale) is drawn by a share of the seeds within 4 standard errors of its weight in the
    table, and no seed has a screen the table does not have. Known-bad: a table drawn for another weight than the one it
    says, or a screen drawn that is not one of its options."""
    weights = _computed_by_the_script()
    counts = collections.Counter()
    for seed in range(1, SEEDS + 1):
        screen = generate_profile(seed).screen
        counts[(screen.width, screen.height, screen.dpr)] += 1
    assert set(counts) <= set(weights), sorted(set(counts) - set(weights))
    for key, weight in weights.items():
        error = math.sqrt(weight * (1 - weight) / SEEDS)
        assert abs(counts[key] / SEEDS - weight) < 4 * error, (key, counts[key] / SEEDS, weight, error)


@pytest.mark.unit
def test_every_sampled_scale_has_its_frame_and_prefs():
    """A scale the table samples but the frame table does not know is refused at
    launch (test_a_scale_with_no_measured_frame_is_refused): every pair the
    table can return must translate."""
    pairs = {}
    for seed in range(1, SEEDS + 1):
        p = generate_profile(seed)
        pairs.setdefault((p.screen.width, p.screen.height, p.screen.dpr), p)
    assert {d for _, _, d in pairs} >= {1.0, 1.25, 1.5}, sorted(pairs)
    for (w, h, dpr), p in pairs.items():
        prefs = translate_profile_to_prefs(p, timezone="America/New_York")
        assert prefs["layout.css.devPixelsPerPx"] == str(dpr)
        # A page reads the panel in app units rounded half up to CSS pixels: apd = lround(60 / scale) app units per device
        # pixel (gfx/src/nsDeviceContext.cpp L52-55), width * apd / 60 (nsScreen::GetRect L99). At 2.25 that is apd 27, so
        # 2880 reads 1296 and not the 1280 of 2880 / 2.25; the retail 159.0 at 1.75 reads 1600 as 907 (r14).
        apd = int(60 / dpr + 0.5)
        assert prefs["zoom.stealth.screen.width"] == (2 * w * apd + 60) // 120, (w, h, dpr)


