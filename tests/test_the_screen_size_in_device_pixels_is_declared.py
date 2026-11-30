"""The persona's screen size in device pixels is declared, and the work area is derived from it.

The engine makes its headless screen the declared screen, so it needs the size in device pixels
(`zoom.stealth.screen.device_width/height`); the work area (`avail_device_*`) is that size minus the
taskbar, which is 48 CSS pixels rounded to device pixels.
"""
import pytest

from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs

SEEDS = range(1, 301)


@pytest.mark.unit
@pytest.mark.parametrize("seed", SEEDS)
def test_the_device_size_is_the_persona_screen_and_the_work_area_is_derived_from_it(seed):
    """Known-bad: the core declared the work area but not the screen it comes from."""
    p = generate_profile(seed)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    screen = p.screen
    assert prefs["zoom.stealth.screen.device_width"] == screen.width
    assert prefs["zoom.stealth.screen.device_height"] == screen.height
    taskbar = int(screen.taskbar_px * screen.dpr + 0.5)
    assert prefs["zoom.stealth.screen.avail_device_width"] == prefs["zoom.stealth.screen.device_width"]
    assert (prefs["zoom.stealth.screen.avail_device_height"]
            == prefs["zoom.stealth.screen.device_height"] - taskbar)


@pytest.mark.unit
@pytest.mark.parametrize("dpr,taskbar", [(1.0, 48), (1.25, 60), (1.5, 72), (2.0, 96)])
def test_the_work_area_loses_the_taskbar_in_device_pixels_at_every_scale(dpr, taskbar):
    p = generate_profile(7, pin={"screen.width": 2048, "screen.height": 1280, "screen.dpr": dpr})
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert prefs["zoom.stealth.screen.device_width"] == 2048
    assert prefs["zoom.stealth.screen.device_height"] == 1280
    assert prefs["zoom.stealth.screen.avail_device_height"] == 1280 - taskbar
