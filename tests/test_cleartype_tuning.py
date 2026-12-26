"""The ClearType key a persona draws text with, and the canvas it leaves.

Retail Firefox 151 never changes a pixel between drawing and reading, so the canvas a page reads is the canvas that
was drawn. With the fonts fixed, what differs between Windows machines is the edge DirectWrite draws, which the
ClearType tuning decides. No share of tunings among Windows users is measured, so every persona is the untuned
machine (#419): a constant, and a pin away from any other key of the domain. The core declares the gamma and the
contrast alone, and no table of the levels of a glyph edge: the engine's rasterizer computes the edge from the two.
"""
from __future__ import annotations

import pytest

from invisible_core._fpforge import profile as P
from invisible_core._fpforge.generate import REGISTRY, generate_profile
from invisible_core import prefs as prefs_module
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

UNTUNED = (1800, 100)
GAMMA_PREF = "gfx.font_rendering.cleartype_params.gamma"
CONTRAST_PREF = "gfx.font_rendering.cleartype_params.enhanced_contrast"
#: The prefs that decide how a glyph edge is drawn. A persona's own prefs are written over the emitted ones, so one
#: carrying any of these would replace the declared values without a word.
TEXT_RASTER = ("zoom.stealth.text.", "gfx.font_rendering.")


def _prefs(seed=42, pin=None):
    return translate_profile_to_prefs(generate_profile(seed, pin=pin), timezone="America/New_York")


def test_every_persona_is_the_untuned_machine():
    """Gamma 1800, contrast 100: what retail Firefox 151 draws on a Windows machine whose ClearType was never tuned.
    2200 is DirectWrite's API default, and declaring it moved the text away from retail's (1707 differing pixels
    against 1527 at 1800, on the canvas bench)."""
    for key in ("font.cleartype_gamma", "font.cleartype_contrast"):
        declared = REGISTRY.field(key).declared
        assert declared.kind == "constant" and declared.source
    assert (P.FONT_CLEARTYPE_GAMMA, P.FONT_CLEARTYPE_CONTRAST) == UNTUNED
    fonts = {(f.cleartype_gamma, f.cleartype_contrast) for f in (generate_profile(seed).font for seed in range(50))}
    assert fonts == {UNTUNED}


def test_every_seed_emits_the_key_it_declares():
    """Over many identities, persona included, the prefs the engine reads hold the untuned key."""
    for seed in range(0, 2000, 37):
        prefs = _prefs(seed)
        assert (prefs[GAMMA_PREF], prefs[CONTRAST_PREF]) == UNTUNED, seed


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_a_pinned_key_reaches_the_prefs(monkeypatch, platform):
    monkeypatch.setattr(prefs_module.sys, "platform", platform)
    prefs = _prefs(pin={"font.cleartype_gamma": 1400, "font.cleartype_contrast": 50})
    assert prefs[GAMMA_PREF] == 1400
    assert prefs[CONTRAST_PREF] == 50


def test_any_key_of_the_domain_is_taken_and_one_outside_it_is_refused():
    """No table is looked up, so a key nobody measured on retail is a key like any other."""
    assert _prefs(pin={"font.cleartype_gamma": 1234, "font.cleartype_contrast": 75})[GAMMA_PREF] == 1234
    with pytest.raises(ValueError, match="font.cleartype_gamma"):
        generate_profile(42, pin={"font.cleartype_gamma": 999})


@pytest.mark.parametrize("platform", ["linux", "win32"])
@pytest.mark.parametrize("seed", [0, 42, 0xC0FFEE])
def test_no_coverage_ladder_is_declared(monkeypatch, platform, seed):
    """The engine reads no table of glyph-edge levels: its rasterizer computes them from the declared gamma and
    contrast. A table declared beside the two would be a second truth, and on Windows the snap to one left 14 to 34
    alpha values that retail Firefox 159 on Windows 11 never draws."""
    monkeypatch.setattr(prefs_module.sys, "platform", platform)
    assert "zoom.stealth.text.coverage_ladder" not in _prefs(seed)


def test_the_text_quality_is_declared_and_only_one_the_engine_reads():
    assert _prefs()["zoom.stealth.text.system_quality"] == P.FONT_SYSTEM_TEXT_QUALITY == 5
    for quality in P.SYSTEM_TEXT_QUALITIES:
        assert _prefs(pin={"font.system_text_quality": quality})["zoom.stealth.text.system_quality"] == quality
    with pytest.raises(ValueError, match="system_text_quality"):
        generate_profile(42, pin={"font.system_text_quality": 3})


def test_no_persona_in_the_pool_carries_a_text_raster_pref():
    """In what this package ships, the profile's declarations are the one source of how a glyph edge is drawn."""
    from invisible_core._webgl_personas import _gpu_pool
    carrying = sorted({(p["renderer"], k) for p in _gpu_pool()
                       for k in p.get("prefs", {}) if k.startswith(TEXT_RASTER)})
    assert not carrying, carrying


def test_baseline_protection_is_on_with_only_its_canvas_target():
    prefs = _prefs()
    assert prefs["privacy.baselineFingerprintingProtection"] is True
    assert prefs["privacy.baselineFingerprintingProtection.overrides"] == (
        "-ScreenAvailToResolution,-MaxTouchPointsCollapse,+DeviceSensors")  # +DeviceSensors: no motion event of the host
