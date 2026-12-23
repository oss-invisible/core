"""The viewport a client asks for chooses the screen of the seed (the decision of 20/12 for the 77).

A client that opens a page of 1280x720 asks for a content area, and a page reads it back as `innerWidth` and
`innerHeight`. A retail window is never bigger than the content area its screen gives (`ScreenProfile.viewport`): the
page of 1280x720 on a screen of 1366x768 at 100%, whose content area is 1366x635, is a machine no Windows has. So
`generate_profile(seed, viewport={"width": 1280, "height": 720})` draws the screen, by the same pick of the seed, only
among the screens whose content area holds it, and refuses with a ValueError a viewport that no screen holds, or that
the screen of a pin does not hold.

Known-bad: the generator before this, which took no viewport: the screen was drawn without it, a client asked for a
page bigger than its content area, and the page read an `innerHeight` of 720 in a window whose screen gives 635.
"""
from __future__ import annotations

import pytest

import invisible_core
from invisible_core._fpforge import generate, generate_profile
from invisible_core._fpforge.generate import REGISTRY, TABLES
from invisible_core._fpforge.pick import pick_option
from invisible_core._fpforge.profile import Panel

pytestmark = pytest.mark.unit

SEEDS = range(2000)
#: What a client asks for. 1280x720 is the client's usual page; 2560x1300 is a page that only the 1440p screens and up
#: give (a 2560x1440 panel at 100% has a content area of 2560x1307).
ASKED = [(1280, 720), (1366, 600), (1920, 1080), (2560, 1300)]
#: Pages bigger than the content area of every screen of the table (the widest is 3440, the highest 1467).
NO_SCREEN = [(3441, 1000), (1920, 1500), (2560, 1500), (10000, 10000)]


def _vp(width, height):
    return {"width": width, "height": height}


def _screens():
    """The options of the table of screens, as panels."""
    return [Panel(**o.value) for o in TABLES["screens"].rows([])]


@pytest.mark.parametrize("width,height", ASKED)
def test_the_screen_of_a_seed_holds_the_viewport_the_client_asks_for(width, height):
    for seed in SEEDS:
        screen = generate_profile(seed, viewport=_vp(width, height)).screen
        content = screen.viewport
        assert width <= content[0] and height <= content[1], \
            "seed %d: a page of %dx%d on a screen whose content area is %dx%d (%s)" % (
                seed, width, height, content[0], content[1], screen.panel)


@pytest.mark.parametrize("width,height", ASKED)
def test_the_screen_a_viewport_leaves_is_a_screen_of_the_table(width, height):
    table = {(p.width, p.height, p.dpr) for p in _screens()}
    for seed in range(300):
        panel = generate_profile(seed, viewport=_vp(width, height)).screen.panel
        assert (panel.width, panel.height, panel.dpr) in table


@pytest.mark.parametrize("width,height", ASKED)
def test_the_same_seed_and_the_same_viewport_give_the_same_screen(width, height):
    for seed in range(300):
        first = generate_profile(seed, viewport=_vp(width, height))
        again = generate_profile(seed, viewport=_vp(width, height))
        assert first == again


@pytest.mark.parametrize("width,height", ASKED)
def test_a_seed_whose_screen_holds_the_viewport_keeps_that_screen(width, height):
    """The filter keeps the pick of the seed: a seed that gave a screen the viewport fits has the same screen with the
    viewport, and only the seeds that gave a screen too small are given another."""
    moved = kept = 0
    for seed in range(500):
        free = generate_profile(seed).screen
        asked = generate_profile(seed, viewport=_vp(width, height)).screen
        if width <= free.viewport[0] and height <= free.viewport[1]:
            assert asked.panel == free.panel, "seed %d: its screen holds the viewport and was changed" % seed
            kept += 1
        else:
            assert asked.panel != free.panel
            moved += 1
    assert kept + moved == 500


def test_a_viewport_that_every_screen_holds_changes_nothing():
    for seed in range(500):
        assert generate_profile(seed, viewport=_vp(1, 1)) == generate_profile(seed)


def test_no_viewport_is_the_profile_there_was():
    for seed in range(500):
        assert generate_profile(seed, viewport=None) == generate_profile(seed)
        assert generate_profile(seed, pin={"dark_theme": True}, viewport=None) == generate_profile(
            seed, pin={"dark_theme": True})


def test_every_screen_of_the_table_is_still_reached_without_a_viewport():
    """No row of the table is dead: some seed picks each of the screens, by the pick the generator makes of them."""
    rows = TABLES["screens"].rows([])
    reached = {str(pick_option(seed, "screen.panel", rows)) for seed in range(20000)}
    assert len(reached) == len(rows), "screens no seed of 20,000 picks: %s" % sorted(
        {str(o.value) for o in rows} - reached)


def test_every_screen_of_the_table_is_reached_by_a_viewport_it_holds():
    """With a viewport the screens left are those that hold it, and each of them is the screen of some seed."""
    from invisible_core._fpforge.profile import _panel_content_area  # new with the fix: absent on the old code

    wanted = _vp(1280, 720)
    left = [o for o in TABLES["screens"].rows([])
            if all(have >= need for have, need in zip(_panel_content_area(Panel(**o.value), 48), (1280, 720)))]
    assert left, "the screens of 1280x720"
    reached = {str(pick_option(seed, "screen.panel", left)) for seed in range(20000)}
    assert len(reached) == len(left)
    for seed in range(300):
        assert generate_profile(seed, viewport=wanted).screen.panel in [Panel(**o.value) for o in left]


@pytest.mark.parametrize("width,height", NO_SCREEN)
def test_a_viewport_no_screen_holds_is_refused_with_the_largest_screen_offered(width, height):
    with pytest.raises(ValueError) as refused:
        generate_profile(7, viewport=_vp(width, height))
    text = str(refused.value)
    assert "viewport %dx%d" % (width, height) in text
    assert "no Windows screen is of that size" in text
    assert "The largest it offers is 3440x1307 on width 3440, height 1440, dpr 1.0" in text, text


def test_a_viewport_no_screen_holds_is_refused_for_every_seed():
    for seed in range(200):
        with pytest.raises(ValueError):
            generate_profile(seed, viewport=_vp(2561, 1500))


def test_the_pin_of_a_screen_that_does_not_hold_the_viewport_is_refused():
    pin = {"screen.width": 1366, "screen.height": 768, "screen.dpr": 1.0}
    with pytest.raises(ValueError) as refused:
        generate_profile(7, pin=pin, viewport=_vp(1280, 720))
    text = str(refused.value)
    assert "viewport 1280x720" in text
    assert "screen.width=1366" in text and "screen.height=768" in text and "screen.dpr=1.0" in text
    assert "1366x635" in text
    assert "Remove the pin" in text and "viewport" in text.split("Remove the pin", 1)[1]


def test_the_pin_of_a_screen_that_holds_the_viewport_is_kept():
    pin = {"screen.width": 1920, "screen.height": 1080, "screen.dpr": 1.0}
    screen = generate_profile(7, pin=pin, viewport=_vp(1280, 720)).screen
    assert (screen.width, screen.height, screen.dpr) == (1920, 1080, 1.0)


def test_a_pin_of_some_parts_of_the_screen_keeps_the_screens_that_agree_with_it_and_hold_the_viewport():
    for seed in range(100):
        screen = generate_profile(seed, pin={"screen.width": 1920}, viewport=_vp(1500, 800)).screen
        assert screen.width == 1920
        assert 1500 <= screen.viewport[0] and 800 <= screen.viewport[1]


def test_a_pin_of_some_parts_of_the_screen_that_no_screen_holds_is_refused_with_what_the_pin_leaves():
    with pytest.raises(ValueError) as refused:
        generate_profile(7, pin={"screen.width": 1366}, viewport=_vp(1280, 900))
    text = str(refused.value)
    assert "viewport 1280x900" in text and "screen.width=1366" in text
    assert "at most 1366x635" in text and "Remove the pin" in text


def test_the_taskbar_a_pin_gives_is_the_one_the_viewport_is_held_against():
    """The content area depends on the taskbar, a constant a pin may move (to 0, a taskbar that hides): the screen is
    chosen for the taskbar the profile will have. A page of 1366x640 is not held by a screen of 1366x768 with the
    taskbar (635), and is held by it without."""
    asked = _vp(1366, 640)
    with_taskbar = {generate_profile(seed, viewport=asked).screen.panel for seed in range(300)}
    hidden = {generate_profile(seed, pin={"screen.taskbar_px": 0}, viewport=asked).screen.panel for seed in range(300)}
    assert Panel(1366, 768, 1.0) not in with_taskbar
    assert Panel(1366, 768, 1.0) in hidden
    for seed in range(300):
        screen = generate_profile(seed, pin={"screen.taskbar_px": 0}, viewport=asked).screen
        assert screen.taskbar_px == 0
        assert 1366 <= screen.viewport[0] and 640 <= screen.viewport[1]


@pytest.mark.parametrize("viewport", [
    {"width": 0, "height": 720}, {"width": 1280, "height": -1}, {"width": "1280", "height": 720},
    {"width": 1280.0, "height": 720}, {"width": True, "height": 720}, {"width": 1280}, {},
    {"width": 1280, "height": 720, "dpr": 1}, (1280, 720), "1280x720",
])
def test_a_viewport_that_is_not_two_ints_above_zero_is_refused(viewport):
    with pytest.raises(ValueError, match="viewport"):
        generate_profile(7, viewport=viewport)


def test_the_public_call_takes_the_viewport_and_refuses_what_the_package_refuses():
    asked = invisible_core.generate_profile(7, viewport=_vp(1280, 720))
    assert asked == generate_profile(7, viewport=_vp(1280, 720))
    assert 1280 <= asked.screen.viewport[0] and 720 <= asked.screen.viewport[1]
    with pytest.raises(ValueError, match="no Windows screen"):
        invisible_core.generate_profile(7, pin={"dark_theme": True}, viewport=_vp(3441, 1000))


def test_the_area_the_generator_holds_the_viewport_against_is_the_one_the_profile_declares():
    """One derivation: the content area of the panel the generator reads is `ScreenProfile.viewport`, for every screen
    of the table (not a copy of its formula)."""
    from invisible_core._fpforge.profile import _panel_content_area  # new with the fix: absent on the old code

    for seed in range(300):
        screen = generate_profile(seed).screen
        assert _panel_content_area(screen.panel, screen.taskbar_px) == screen.viewport


def test_a_field_that_declares_a_content_area_reads_only_constants():
    content = [f for f in REGISTRY.fields if f.declared.content is not None]
    assert [f.key for f in content] == ["screen.panel"]
    for key in content[0].declared.content.reads:
        assert REGISTRY.field(key).declared.kind == "constant"
    generate.check_tables(REGISTRY, TABLES)


class _Drawn(Exception):
    """Raised by the double of the generator: the entry point asked for the machine."""


@pytest.mark.parametrize("entry", ["get_default_stealth_prefs", "build_launch_plan"])
def test_whoever_uses_the_core_alone_has_the_viewport_choose_the_screen(entry, monkeypatch, tmp_path):
    """The two entry points of the core that make a machine pass the viewport to the generator. Known-bad: they called it with the seed and the
    pin only, and had no parameter to say the page size."""
    from types import SimpleNamespace

    from invisible_core import _fpforge, _geo, config, launch

    geo = SimpleNamespace(locale=None, timezone="Europe/Rome")
    monkeypatch.setattr(_geo, "prepare_session_geo", lambda *a, **kw: geo)
    monkeypatch.setattr(config, "prepare_session_geo", lambda *a, **kw: geo)
    asked = {}

    def generator(seed, pin=None, viewport=None):
        asked.update(seed=seed, viewport=viewport)
        raise _Drawn

    monkeypatch.setattr(_fpforge, "generate_profile", generator)
    monkeypatch.setattr(config, "generate_profile", generator)
    with pytest.raises(_Drawn):
        if entry == "build_launch_plan":
            launch.build_launch_plan(7, profile_dir=tmp_path, binary_path="engine", viewport=_vp(1280, 720))
        else:
            config.get_default_stealth_prefs(seed=7, viewport=_vp(1280, 720))
    assert asked == {"seed": 7, "viewport": _vp(1280, 720)}
