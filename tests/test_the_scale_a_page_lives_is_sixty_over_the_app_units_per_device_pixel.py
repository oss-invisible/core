"""A page lives at the scale 60 / apd(scale), not at the scale Windows names, and the screen it reads is made with it.

At 175% Windows names 1.75, but Firefox gives the CSS pixel lround(60 / 1.75) = 34 app units per device pixel
(nsDeviceContext::ComputeAppUnitsPerDevPixelForWidgetScale, gfx/src/nsDeviceContext.cpp L52-55), so the scale a page
lives is 60 / 34 = 1.7647 (the retail's `devicePixelRatio`), and `screen.width / height / availHeight` are the device size
in app units, rounded half up to CSS pixels (nsScreen::GetRect L99 and GetAvailRect L152, CSSIntRect::FromAppUnitsRounded).
The core divided by 1.75 and was one CSS pixel off: a panel of 1600x1200 read 914x686 with availHeight 638, where the
retail 159.0 reads 907x680 with 632.

The expected values are read from the captures of the retail Firefox 159.0 on a GitHub Windows runner (RetailCaptures,
round r14, 2026-12-20, branch capture/window-geometry-r14-20261220, `dpr1.75/<resolution>/m/raw.json`, the maximized
step), copied whole under `tests/data/window_geometry_r14/`: `steps.maximized.content` has `screen`, `innerWidth`,
`innerHeight`, `devicePixelRatio` and `mozInnerScreenY`. Nothing here is typed from them.
"""
import json
from fractions import Fraction
from pathlib import Path

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

DATA = Path(__file__).parent / "data" / "window_geometry_r14" / "dpr1.75"
RESOLUTIONS = ("1600x1200", "1680x1050", "1920x1080")


def _maximized(resolution):
    """The maximized step of the retail capture of this panel at 175%."""
    raw = json.loads((DATA / resolution / "m" / "raw.json").read_text(encoding="utf-8"))
    assert raw["dpr_asked"] == 1.75 and raw["firefox_version"] == "159.0" and raw["error"] is None
    return raw["steps"]["maximized"]


def _profile(resolution):
    width, height = (int(n) for n in resolution.split("x"))
    return generate_profile(7, pin={"screen.width": width, "screen.height": height, "screen.dpr": 1.75})


@pytest.mark.parametrize("resolution", RESOLUTIONS)
def test_a_screen_at_175_percent_reads_what_the_retail_159_reads(resolution):
    """Known-bad: the core divided the panel by 1.75, so 1600x1200 read 914x686 with availHeight 638 and a viewport of
    914x565, where the retail reads 907x680, 632 and 907x560."""
    content = _maximized(resolution)["content"]
    screen = _profile(resolution).screen
    read = content["screen"]
    assert (screen.css_width, screen.css_height) == (read["width"], read["height"])
    assert screen.css_width == read["availWidth"]  # the work area takes the whole width
    assert screen.css_avail_height == read["availHeight"]
    assert screen.viewport == (content["innerWidth"], content["innerHeight"])


@pytest.mark.parametrize("resolution", RESOLUTIONS)
def test_the_declared_screen_is_the_pref_the_engine_returns_to_the_page_and_the_scale_pref_stays_windows_own(resolution):
    """The prefs carry the CSS size the page reads, and `layout.css.devPixelsPerPx` stays the scale Windows names: the
    engine derives the scale a page lives from it (apd), as Firefox does."""
    read = _maximized(resolution)["content"]["screen"]
    prefs = translate_profile_to_prefs(_profile(resolution), timezone="America/New_York")
    assert (prefs["zoom.stealth.screen.width"], prefs["zoom.stealth.screen.height"]) == (read["width"], read["height"])
    assert prefs["layout.css.devPixelsPerPx"] == "1.75"


@pytest.mark.parametrize("resolution", RESOLUTIONS)
def test_the_bar_of_the_maximized_window_declared_in_device_pixels_is_the_retail_s_in_css_at_the_scale_the_page_lives(
        resolution):
    """The retail reads mozInnerScreenY 72.5333 CSS px at devicePixelRatio 1.7647: 128 device px, the declared bar."""
    content = _maximized(resolution)["content"]
    prefs = translate_profile_to_prefs(_profile(resolution), timezone="America/New_York")
    declared = prefs["zoom.stealth.screen.maximized_ui"]
    assert declared == int(content["mozInnerScreenY"] * content["devicePixelRatio"] + 0.5) == 128
    assert declared / content["devicePixelRatio"] == pytest.approx(content["mozInnerScreenY"], abs=1e-5)


def test_the_scale_a_page_lives_at_175_percent_is_the_devicepixelratio_of_the_retail():
    """60 / 34, the number the retail reports, and not the 1.75 of Windows."""
    from invisible_core import window_frame

    for resolution in RESOLUTIONS:
        assert window_frame.effective_scale(1.75) == _maximized(resolution)["content"]["devicePixelRatio"]


@pytest.mark.parametrize("scale,app_units", [(1.75, 34), (2.25, 27), (3.5, 17), (4.5, 13)])
def test_a_scale_that_does_not_divide_sixty_is_lived_at_sixty_over_its_rounded_app_units(scale, app_units):
    """lround(60 / 1.75) = 34, 60 / 2.25 = 26.67 -> 27, 60 / 3.5 = 17.14 -> 17, 60 / 4.5 = 13.33 -> 13, and a device size
    is the same in app units rounded half up, over every size a panel has."""
    from invisible_core import window_frame

    assert window_frame.apd(scale) == app_units
    assert window_frame.effective_scale(scale) == 60 / app_units
    for device in range(0, 16385):
        half_up = (Fraction(device * app_units, 60) + Fraction(1, 2)).__floor__()
        assert window_frame.css_of_device(device, scale) == half_up


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0])
def test_a_scale_that_divides_sixty_gives_the_numbers_it_always_gave(scale):
    """At these scales the scale Windows names is the scale a page lives: dividing by it is the same, for every size."""
    from invisible_core import window_frame

    assert window_frame.effective_scale(scale) == scale
    assert [window_frame.css_of_device(device, scale) for device in range(0, 16385)] == [
        int(device / scale + 0.5) for device in range(0, 16385)]
