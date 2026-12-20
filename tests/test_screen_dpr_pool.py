"""The device pixel ratios the screen table gives 1920x1080 panels.

Until 51.48.0 a 1920x1080 panel was at 100% in 94.8% of seeds and never at 150%, while the Windows fleet runs that panel
at 125% and 150% in about a third of page views: StatCounter's desktop screen resolutions are CSS pixels, so the panel
reads 1920x1080 at 100%, 1536x864 at 125% and 1280x720 at 150%, and those three split 65.7/23.4/11.0 in September
2026, 60.8/20.8/18.3 in June and 61.4/26.8/11.8 in March. The 77 table (screens.json, written by mozilla_hardware.py
from the resolutions of the Mozilla report and the scales fitted to StatCounter of November 2026) splits it
73.5/20.3/6.2; the design asks for about 70/20/10, within 5 points (the tables' own control is in
test_the_screens_of_a_seed_are_the_formula_of_their_sources.py). The 76 table, 62/24/14 from main's
cpt_screen_given_class_tier.json, is not the source any more: the screen is drawn from the report and StatCounter.
"""
import collections
import json

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs

TARGET = {1.0: 0.70, 1.25: 0.20, 1.5: 0.10}
#: The width of "about" in points: StatCounter's own months move the three shares by up to 7 points.
ABOUT = 0.05
SEEDS = 4000


@pytest.mark.unit
def test_1080p_panels_follow_the_fleet_scale_mix():
    """Known-bad: the 51.48.0 table, 94.8 / 5.2 / 0.0."""
    counts = collections.Counter()
    for seed in range(1, SEEDS + 1):
        screen = generate_profile(seed).screen
        if (screen.width, screen.height) == (1920, 1080):
            counts[screen.dpr] += 1
    total = sum(counts.values())
    assert total > SEEDS / 2, "1080p is more than half of the seeds; the sample says %d of %d" % (total, SEEDS)
    for dpr, share in TARGET.items():
        assert abs(counts[dpr] / total - share) < ABOUT, (dpr, counts[dpr] / total, dict(counts))
    assert set(counts) <= set(TARGET), dict(counts)


@pytest.mark.unit
def test_every_sampled_scale_has_its_frame_and_prefs():
    """A scale the table samples but the frame table does not know is refused at
    launch (test_a_scale_with_no_measured_frame_is_refused): every pair the
    table can return must translate."""
    pairs = {}
    for seed in range(1, SEEDS + 1):
        p = generate_profile(seed)
        pairs.setdefault((p.screen.width, p.screen.height, p.screen.dpr), p)
    assert {d for _, _, d in pairs} >= set(TARGET), sorted(pairs)
    for (w, h, dpr), p in pairs.items():
        prefs = translate_profile_to_prefs(p, timezone="America/New_York")
        assert prefs["layout.css.devPixelsPerPx"] == str(dpr)
        assert prefs["zoom.stealth.screen.width"] == int(w / dpr + 0.5), (w, h, dpr)


