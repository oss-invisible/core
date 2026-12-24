"""The ClearType key a persona draws text with, and the canvas it leaves.

Retail Firefox 151 never changes a pixel between drawing and reading, so the canvas a page reads is the canvas that
was drawn. With the fonts fixed, what differs between Windows machines is the edge DirectWrite draws, which the
ClearType tuning decides. No share of tunings among Windows users is measured, so every persona is the untuned
machine (#419): a constant, whose coverage ladder was measured on retail, and a pin away from any other measured key.
"""
from __future__ import annotations

import pytest

from invisible_core._fpforge import profile as P
from invisible_core._fpforge.generate import REGISTRY, generate_profile
from invisible_core import prefs as prefs_module
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

UNTUNED = (1800, 100)


def _prefs(seed=42, pin=None):
    return translate_profile_to_prefs(generate_profile(seed, pin=pin), timezone="America/New_York")


def test_every_persona_is_the_untuned_machine():
    for key in ("font.cleartype_gamma", "font.cleartype_contrast"):
        declared = REGISTRY.field(key).declared
        assert declared.kind == "constant" and declared.source
    assert (P.FONT_CLEARTYPE_GAMMA, P.FONT_CLEARTYPE_CONTRAST) == UNTUNED
    fonts = {(f.cleartype_gamma, f.cleartype_contrast, f.alpha_ladder)
             for f in (generate_profile(seed).font for seed in range(50))}
    assert fonts == {UNTUNED + (P.COVERAGE_LADDERS[UNTUNED],)}


def test_a_pinned_key_reaches_the_prefs_with_its_own_ladder(monkeypatch):
    monkeypatch.setattr(prefs_module.sys, "platform", "linux")  # the engine that snaps to the table
    prefs = _prefs(pin={"font.cleartype_gamma": 1400, "font.cleartype_contrast": 50})
    assert prefs["gfx.font_rendering.cleartype_params.gamma"] == 1400
    assert prefs["gfx.font_rendering.cleartype_params.enhanced_contrast"] == 50
    ladder = tuple(int(v) for v in prefs["zoom.stealth.text.coverage_ladder"].split(","))
    assert ladder == P.COVERAGE_LADDERS[(1400, 50)]
    font = generate_profile(42, pin={"font.cleartype_gamma": 2200, "font.cleartype_contrast": 0}).font
    assert font.alpha_ladder == P.COVERAGE_LADDERS[(2200, 0)]


def test_a_key_without_a_measured_ladder_is_refused():
    with pytest.raises(ValueError, match="no measured coverage ladder"):
        generate_profile(42, pin={"font.cleartype_gamma": 1234})


def test_baseline_protection_is_on_with_only_its_canvas_target():
    prefs = _prefs()
    assert prefs["privacy.baselineFingerprintingProtection"] is True
    assert prefs["privacy.baselineFingerprintingProtection.overrides"] == (
        "-ScreenAvailToResolution,-MaxTouchPointsCollapse,+DeviceSensors")  # +DeviceSensors: no motion event of the host
