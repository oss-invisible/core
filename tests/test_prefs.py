# MOVED FROM invisible_playwright/tests/ ON 2026-07-27.
#
# Every test in this file exercises code in THIS package and reached it through
# a four-line back-compat shim in the wrapper. That is not where coverage for a
# module belongs, and it was not academic: measured on 2026-07-27, six realistic
# one-line breaks in core code SURVIVED the core's own suite and were caught
# only by the wrapper's - `cloak_prefs()` returning {}, SOCKS detection always
# False, the scheme never stripped from a proxy server, `_proxy_is_set` always
# True, the locale always en-US, `get_default_args()` injecting -headless. The
# core's pre-push gate and its publish gate were both green over all six.
#
# `test_no_test_reaches_the_core_through_a_shim` in the wrapper keeps them here.
import dataclasses
import json
import re
import sys
from pathlib import Path

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.generate import TABLES
from invisible_core._fpforge.palette import _WIN_DARK_COLORS, _WIN_LIGHT_COLORS
from invisible_core.prefs import translate_profile_to_prefs
from _gpu_prefs import gpu_of


@pytest.mark.unit
def test_translate_includes_gpu_renderer_windows(monkeypatch):
    """On Windows we falsify the GPU to a real-Firefox GPU from the telemetry-derived pool
    (prevalence-weighted; full coherent renderer+vendor+params+extensions). The chosen GPU's
    renderer/vendor are applied verbatim and the renderer is in ANGLE D3D11 wire format."""
    monkeypatch.setattr(sys, "platform", "win32")
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert gpu_of(prefs)["renderer"] == p.gpu.renderer
    assert gpu_of(prefs)["renderer"].endswith(", D3D11)")
    assert gpu_of(prefs)["vendor"] == p.gpu.vendor
    assert "Google Inc." in gpu_of(prefs)["vendor"]


@pytest.mark.unit
def test_translate_includes_screen():
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert prefs["zoom.stealth.screen.width"] == p.screen.css_width
    assert prefs["zoom.stealth.screen.height"] == p.screen.css_height


@pytest.mark.unit
@pytest.mark.parametrize("panel,dpr,css", [
    # measured on retail Firefox 151, Windows 11, 2026-10-08: a 2048x1280 panel
    ((2048, 1280), 1.0, (2048, 1280)), ((2048, 1280), 1.25, (1638, 1024)),
    ((2048, 1280), 1.5, (1365, 853)), ((2048, 1280), 2.0, (1024, 640)),
    # the panels the screen table samples at a scale above 100%
    ((1920, 1080), 1.25, (1536, 864)), ((1920, 1080), 1.5, (1280, 720)),
    ((2560, 1440), 1.25, (2048, 1152)), ((3840, 2160), 1.5, (2560, 1440)),
])
def test_the_screen_a_page_reads_is_the_panel_divided_by_the_scale(panel, dpr, css):
    """Known-bad until 37.33.0: the panel went out as CSS, so a 1920x1080 panel
    at 125% reported screen.width 1920 beside devicePixelRatio 1.25 - a
    2400x1350 display no machine has."""
    from invisible_core import context_geometry

    p = generate_profile(seed=7, pin={"screen.width": panel[0], "screen.height": panel[1],
                                      "screen.dpr": dpr})
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert (prefs["zoom.stealth.screen.width"], prefs["zoom.stealth.screen.height"]) == css
    geometry = context_geometry(p)
    assert geometry["screen"] == {"width": css[0], "height": css[1]}
    assert geometry["viewport"]["width"] == css[0]


@pytest.mark.unit
@pytest.mark.parametrize("dpr,frame,viewport,avail_device", [
    # A 2048x1280 panel. Device pixels: border, UI above a maximized window's
    # content (the density rule's value for the work area: normal at 100%,
    # 125% and 150%, compact at 200% where availHeight is 592 CSS), popup UI.
    # The viewport is the work area (panel minus a 48
    # CSS taskbar) minus the UI, divided by the scale: 891 at 125% is
    # (1220 - 106) / 1.25.
    (1.0, (8, 85, 72), (2048, 1147), (2048, 1232)),
    (1.25, (9, 106, 89), (1638, 891), (2048, 1220)),
    (1.5, (11, 127, 106), (1365, 721), (2048, 1208)),
    (2.0, (13, 146, 140), (1024, 519), (2048, 1184)),
])
def test_the_window_frame_is_declared_in_device_pixels_per_scale(dpr, frame, viewport, avail_device):
    """Known-bad until 38.x: one CSS window for every scale and every window -
    at (0, 0), no side border, content 85 below - where a maximized Windows
    Firefox sits a border off the screen, is two borders wider than the work
    area, and has its content 85.6 CSS below at 125%."""
    from invisible_core import context_geometry

    p = generate_profile(seed=7, pin={"screen.width": 2048, "screen.height": 1280,
                                      "screen.dpr": dpr})
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert (prefs["zoom.stealth.screen.frame_border"],
            prefs["zoom.stealth.screen.maximized_ui"],
            prefs["zoom.stealth.screen.popup_ui"]) == frame
    assert "zoom.stealth.screen.popup_position" not in prefs  # the engine places an unpositioned popup itself
    assert (prefs["zoom.stealth.screen.avail_device_width"],
            prefs["zoom.stealth.screen.avail_device_height"]) == avail_device
    assert context_geometry(p)["viewport"] == {"width": viewport[0], "height": viewport[1]}
    for gone in ("window_x", "window_y", "chrome_w", "chrome_h"):
        assert "zoom.stealth.screen." + gone not in prefs


@pytest.mark.unit
@pytest.mark.parametrize("scale", [1.33, 1.1, 0.75, 2.75, 5.5])
def test_a_scale_windows_does_not_offer_is_refused(scale):
    """The frame exists at the twelve scales Windows offers (100..500%) and
    nowhere else; a frame interpolated for 133% would be one no Windows
    machine draws. Pinned alone, the scale is refused where the screen is drawn, since no option of the table has
    it; pinned with a whole screen, by the domain of the scale; a profile made by hand with it, by the prefs."""
    with pytest.raises(ValueError, match="pin screen.width, screen.height, screen.dpr together"):
        generate_profile(seed=7, pin={"screen.dpr": scale})
    whole = generate_profile(seed=7)
    s = whole.screen
    with pytest.raises(ValueError, match="pin screen.dpr: .* is not one of"):  # the domain of the scale
        generate_profile(seed=7, pin={"screen.width": s.width, "screen.height": s.height, "screen.dpr": scale})
    # the profile the generator refuses, made by hand: the prefs refuse it as well
    p = dataclasses.replace(whole, screen=dataclasses.replace(s, dpr=scale))
    with pytest.raises(ValueError, match="Windows does not offer"):
        translate_profile_to_prefs(p, timezone="America/New_York")


@pytest.mark.unit
@pytest.mark.parametrize("key", ["screen.chrome_w", "screen.chrome_h",
                                 "screen.window_x", "screen.window_y"])
def test_the_old_window_pins_are_gone(key):
    with pytest.raises(ValueError):
        generate_profile(seed=7, pin={key: 0})


@pytest.mark.unit
def test_translate_is_deterministic_per_seed():
    a = translate_profile_to_prefs(generate_profile(seed=42), timezone="America/New_York")
    b = translate_profile_to_prefs(generate_profile(seed=42), timezone="America/New_York")
    assert a == b


@pytest.mark.unit
def test_translate_varies_across_seeds():
    a = translate_profile_to_prefs(generate_profile(seed=1), timezone="America/New_York")
    b = translate_profile_to_prefs(generate_profile(seed=2), timezone="America/New_York")
    assert a != b


@pytest.mark.unit
def test_translate_has_stealth_baseline_constants():
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert prefs.get("privacy.resistFingerprinting") is False
    assert "media.peerconnection.enabled" in prefs


@pytest.mark.unit
def test_webgpu_is_in_a_service_worker_as_on_windows():
    """A Linux release build has `navigator.gpu` in a window and not in a service
    worker; retail 159.0.1 on Windows has it in both."""
    prefs = translate_profile_to_prefs(generate_profile(7), timezone="Europe/Rome")
    assert prefs["dom.webgpu.enabled"] is True
    assert prefs["dom.webgpu.service-workers.enabled"] is True


@pytest.mark.unit
def test_the_middle_button_is_the_one_of_windows():
    """The Linux build pastes the host's selection on a middle click and does not
    autoscroll; a page reads both. Windows: all.js `middlemouse.*` false,
    firefox.js `general.autoScroll` true."""
    prefs = translate_profile_to_prefs(generate_profile(7), timezone="Europe/Rome")
    assert prefs["middlemouse.paste"] is False
    assert prefs["middlemouse.scrollbarPosition"] is False
    assert prefs["general.autoScroll"] is True


@pytest.mark.unit
@pytest.mark.parametrize("name, windows", [
    ("clipboard.autocopy", False),
    ("middlemouse.openNewWindow", False),
    ("layout.scrollbars.click_and_hold_track.continue_to_end", False),
    ("slider.snapMultiplier", 6),
    ("full-screen-api.transition-duration.enter", "200 200"),
    ("full-screen-api.transition-duration.leave", "200 200"),
    ("content.sink.pending_event_mode", 1),
    ("browser.drag_out_of_frame_style", 0),
    ("helpers.global_mime_types_file", ""),
    ("helpers.private_mime_types_file", ""),
    ("network.tcp.keepalive.probe_count", 10),
    ("network.http.http3.max_gso_segments", 1),
])
def test_a_preference_a_page_reads_has_the_value_of_the_windows_build(name, windows):
    """Each of these is another value on the Linux build and a page, or the server it talks to, reads it through behaviour (the reading of each one, and where
    the Windows value comes from, is in the comment of ``_BASELINE``)."""
    prefs = translate_profile_to_prefs(generate_profile(7), timezone="Europe/Rome")
    assert prefs.get(name) == windows and type(prefs.get(name)) is type(windows)


def test_the_http_cache_is_sized_as_on_a_pc_with_room_and_not_by_the_host():
    """Firefox sizes the cache from the free disk and the RAM of the host (netwerk/cache2: SmartCacheSize, MemoryCacheCapacity)."""
    prefs = translate_profile_to_prefs(generate_profile(7), timezone="Europe/Rome")
    assert prefs["browser.cache.disk.smart_size.enabled"] is False
    assert prefs["browser.cache.disk.capacity"] == 1048576
    assert prefs["browser.cache.memory.capacity"] == 32768


def test_a_launch_never_registers_its_binary_to_start_at_login():
    """157's first run writes a Windows Run key for the binary unless the
    first-run decision is already recorded; every launch here is a first run,
    and on 2026-10-28 a reboot started twelve registered builds at once."""
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert prefs.get("browser.startup.windowsLaunchOnLogin.alreadyApplied") is True
    # The user-facing setting stays the retail's default.
    assert "browser.startup.windowsLaunchOnLogin.enabled" not in prefs


@pytest.mark.unit
def test_a_launch_keeps_the_first_run_record_in_the_profile(tmp_path, monkeypatch):
    """The record has to reach the profile the engine reads, not only the dict
    the core composes: `launch` writes the session's prefs to `user.js` and
    takes some out on the way, and a pref lost there is a first run again."""
    import pathlib
    import tempfile
    from invisible_core.juggler import instance
    from invisible_core.juggler.connection import EventListeners

    class _Conn(EventListeners):
        def startup_send(self, method, params=None):
            return {}

        def close(self):
            pass

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(instance.connection, "launch", lambda *a, **kw: _Conn())
    prefs = translate_profile_to_prefs(generate_profile(seed=42),
                                       timezone="America/New_York")
    browser = instance.launch("x", prefs=prefs, env={}, exit=None)
    try:
        user_js = pathlib.Path(browser._files.profile, "user.js").read_text(
            encoding="utf-8")
    finally:
        browser.close()
    assert ('user_pref("browser.startup.windowsLaunchOnLogin.alreadyApplied", '
            'true);') in user_js


# The language-table tests (AL1-AL3) moved to test_session_locale.py in 36.x,
# with the table: they go through decide_session_locale, its one caller.


@pytest.mark.unit
def test_the_accept_language_header_has_no_second_copy_here():
    """The header is Firefox's, derived from intl.accept_languages in
    nsHttpHandler; the core declares the list, never the header. Known-bad:
    zoom.stealth.http.accept_language back in the prefs, a hand-built copy of
    the header that once went out with q=0.5 on every request."""
    prefs = translate_profile_to_prefs(generate_profile(seed=7),
                                       locale="it-IT", timezone="America/New_York")
    assert "zoom.stealth.http.accept_language" not in prefs
    assert prefs["intl.accept_languages"] == "it-IT, it, en-US, en"


# ──────────────────────────────────────────────────────────────────────
#  Platform-specific GPU / MSAA (Windows)
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_gpu_renderer_persona_on_windows(monkeypatch):
    # PG2: Windows exposes a validated persona renderer (well-formed ANGLE bucket, NOT empty/native).
    monkeypatch.setattr(sys, "platform", "win32")
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    r = gpu_of(prefs)["renderer"]
    assert r and r.startswith("ANGLE (") and r.rstrip().endswith(", D3D11)")
    assert gpu_of(prefs)["vendor"].startswith("Google Inc. (")


@pytest.mark.unit
def test_msaa_is_4_and_not_pinnable(monkeypatch):
    """PG4. This read "Windows pins to 4" and only asserted Windows, which is
    how the Linux half stayed loose: the same seed emitted 4 here and a sampled
    {0, 2, 4, 8} there, on a value whose own comment calls variation detectable.
    Both builds emit 4 now, and the key is no longer offered as a pin. The
    cross-platform assertion lives in tests/test_pin_surface.py."""
    monkeypatch.setattr(sys, "platform", "win32")
    prefs = translate_profile_to_prefs(generate_profile(seed=42), timezone="America/New_York")
    assert prefs["webgl.msaa-samples"] == 4
    assert prefs["webgl.msaa-force"] is True
    with pytest.raises(ValueError):
        generate_profile(seed=42, pin={"webgl.msaa_samples": 8})


# ──────────────────────────────────────────────────────────────────────
#  Canvas noise skip mask (Windows always uses intel path)
# ──────────────────────────────────────────────────────────────────────

def _persona_named(fragment):
    """A real pool entry whose vendor contains `fragment`.

    These tests used to pin invented renderer strings, a 4090 and a UHD 630, purely
    as setup. A pin now has to name a validated persona, and reading the pool
    instead of retyping a string also stops the test drifting the day the pool is
    edited - those strings were a second copy of data that lives in one file."""
    from invisible_core._webgl_personas import _gpu_pool
    return next(e for e in _gpu_pool() if fragment in e["vendor"])



# ──────────────────────────────────────────────────────────────────────
#  WebGL extensions (Windows clears them)
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_webgl_extensions_persona_on_windows(monkeypatch):
    # WE2: with a persona active on Windows, the webgl1/webgl2 extension lists are FORCED to
    # the chosen GPU's real native-order lists (carried in the persona's coherent `prefs`),
    # NOT cleared. Order is load-bearing (must match the GPU's real capture verbatim).
    monkeypatch.setattr(sys, "platform", "win32")
    from invisible_core._webgl_personas import persona_for
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    persona = persona_for(p.gpu.renderer, p.gpu.vendor)
    assert prefs["zoom.stealth.webgl.extensions"] == persona["prefs"]["zoom.stealth.webgl.extensions"]
    assert prefs["zoom.stealth.webgl2.extensions"] == persona["prefs"]["zoom.stealth.webgl2.extensions"]
    assert prefs["zoom.stealth.webgl.extensions"]  # non-empty (a real GPU's ext list)


# ──────────────────────────────────────────────────────────────────────
#  Timezone (platform-agnostic)
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_timezone_set_uses_juggler_pref():
    # TZ1 - juggler.timezone.override is the sole C++-read timezone pref;
    # the old zoom.stealth.timezone alias (orphan) must NOT be reintroduced.
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert prefs["juggler.timezone.override"] == "America/New_York"
    assert "zoom.stealth.timezone" not in prefs


@pytest.mark.unit
@pytest.mark.parametrize("missing", [None, "", "  ", "auto", "AUTO"])
def test_a_missing_timezone_is_refused_not_left_to_the_host(missing):
    """TZ2. Until 49.46.0 this test was `test_timezone_empty_omits_the_key`:
    an empty zone wrote no key, and the engine answered `Intl` and `Date` from
    the host's operating system. The requirement changed on 2026-10-17 by the
    owner's decision (28-valori-dell-host.md A16): the zone comes from the
    exit, never from the machine, so the composition refuses to go on without
    one - and "auto" is a request to resolve, which only prepare_session_geo
    can do, not a zone."""
    p = generate_profile(seed=42)
    with pytest.raises(ValueError, match="timezone is missing"):
        translate_profile_to_prefs(p, timezone=missing)


# ──────────────────────────────────────────────────────────────────────
#  extra_prefs overlay (platform-agnostic)
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_extra_prefs_adds_custom_key():
    # EP1
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, extra_prefs={"custom.pref": 42}, timezone="America/New_York")
    assert prefs["custom.pref"] == 42


@pytest.mark.unit
def test_extra_prefs_none_value_deletes_key():
    # EP2
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(
        p, extra_prefs={"privacy.resistFingerprinting": None}, timezone="America/New_York"
    )
    assert "privacy.resistFingerprinting" not in prefs


@pytest.mark.unit
def test_extra_prefs_overrides_existing_key():
    # EP3 - override a real baseline key (hw_seed is the live cross-process seed)
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, extra_prefs={"zoom.stealth.fpp.hw_seed": 999}, timezone="America/New_York")
    assert prefs["zoom.stealth.fpp.hw_seed"] == 999


@pytest.mark.unit
def test_extra_prefs_none_is_no_op():
    # EP4
    p = generate_profile(seed=42)
    base = translate_profile_to_prefs(p, timezone="America/New_York")
    with_none = translate_profile_to_prefs(p, extra_prefs=None, timezone="America/New_York")
    assert base == with_none


@pytest.mark.unit
def test_extra_prefs_empty_dict_is_no_op():
    # EP5
    p = generate_profile(seed=42)
    base = translate_profile_to_prefs(p, timezone="America/New_York")
    with_empty = translate_profile_to_prefs(p, extra_prefs={}, timezone="America/New_York")
    assert base == with_empty


# ──────────────────────────────────────────────────────────────────────
#  System colors / dark theme (platform-agnostic - palette is Windows 11)
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.parametrize("dark", [False, True])
def test_the_palette_of_both_schemes_is_declared_for_every_persona(dark):
    """SC1 and SC2, one test since 49.46.0.

    Until then a light persona got the light palette and a DARK persona got
    none (SC2 asserted its absence), so its colours were the host's on both
    schemes, and nobody had the `.dark` names at all. The requirement changed
    with the retail measurement of 2026-10-17 (28-valori-dell-host.md A4): a
    page asks for a scheme per element, retail answers from the scheme asked
    for and not from the OS theme, so both tables go to every persona and
    only `ui.systemUsesDarkTheme` follows the persona."""
    p = generate_profile(seed=42, pin={"dark_theme": dark})
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert prefs["ui.systemUsesDarkTheme"] == int(dark)
    for table in (_WIN_LIGHT_COLORS, _WIN_DARK_COLORS):
        for key, value in table.items():
            assert prefs.get(key) == value, key


@pytest.mark.unit
def test_every_dark_name_overrides_a_light_one():
    """The engine reads `ui.<name>.dark` and falls back to `ui.<name>`
    (GetColorFromPref), so a `.dark` entry whose plain name is not in the light
    table would be a dark value with no light one beside it, the shape of a
    typo in the name - the underscore spellings of menuhover and oddtreerow
    are where one already happened."""
    for key in _WIN_DARK_COLORS:
        assert key.endswith(".dark"), key
        assert key[:-len(".dark")] in _WIN_LIGHT_COLORS, key


# ──────────────────────────────────────────────────────────────────────
#  Locale prefs (platform-agnostic)
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_locale_en_us_accept_languages():
    # LC1
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, locale="en-US", timezone="America/New_York")
    assert prefs["intl.accept_languages"] == "en-US, en"


@pytest.mark.unit
def test_locale_underscore_form_normalized():
    """LC2. The underscore becomes a hyphen, and the list carries the English tail.

    `de` has no row in the engine's table, so it falls into the `_` branch with
    the region: "de-DE, de", plus ", en-US, en" because add_en_us stays true.
    ``intl.locale.requested`` is not a shape of the list: it is the Firefox
    build the session runs as, and the German one is ``de``.
    """
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, locale="de_DE", timezone="America/New_York")
    assert prefs["intl.accept_languages"] == "de-DE, de, en-US, en"
    assert prefs["intl.locale.requested"] == "de"


@pytest.mark.unit
def test_locale_empty_falls_back_to_en_us():
    # LC3
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, locale="", timezone="America/New_York")
    assert prefs["intl.accept_languages"] == "en-US, en"


# ──────────────────────────────────────────────────────────────────────
#  Xvfb workarounds (Windows must NOT set Linux-only keys)
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_xvfb_workarounds_absent_on_windows(monkeypatch):
    # XW2
    monkeypatch.setattr(sys, "platform", "win32")
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert "gfx.webrender.all" not in prefs
    # webgl.force-enabled is gone from every host: the engine answers the gfx
    # blocklist from the declaration (tests/test_webgl_not_decided_by_host_blocklist.py).


#: The one ``security.sandbox.*`` pref of a session, the same for every seed and both systems (F508): it is no sandbox level.
#: At Firefox 162 its one reader outside the tests is the infobar of ``SandboxUtils.maybeWarnAboutMissingUserNamespaces``
#: (security/sandbox/common/SandboxUtils.sys.mjs), which only Linux shows. Any other key of the prefix is red.
ONLY_A_BAR_OF_THE_SANDBOX = {"security.sandbox.warn_unprivileged_namespaces": False}


# ──────────────────────────────────────────────────────────────────────
#  Windows virtual-desktop workarounds
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.parametrize("virtual_display", [False, True])
def test_the_hidden_desktop_writes_no_sandbox_pref_on_windows(monkeypatch, virtual_display):
    # VD1: the hidden desktop is made to fit the browser's own sandbox
    # (``_headless._label_the_hidden_desktop``), so Firefox's own levels apply (content 9,
    # GPU 2) and the core writes no ``security.sandbox.*`` key that sets a level. On a desktop with no Low
    # label retail 159.0's GPU process dies (3 of 3 launches), so the label is the fix,
    # not lower levels.
    monkeypatch.setattr(sys, "platform", "win32")
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, virtual_display=virtual_display, timezone="America/New_York")
    assert {k: v for k, v in prefs.items() if k.startswith("security.sandbox.")} == ONLY_A_BAR_OF_THE_SANDBOX


# ──────────────────────────────────────────────────────────────────────
#  Seed-derived LAN IP (platform-agnostic)
# ──────────────────────────────────────────────────────────────────────


# ──────────────────────────────────────────────────────────────────────
#  Linux-specific tests - exercise the branches that only fire when
#  ``sys.platform.startswith("linux")``. Patched via ``monkeypatch`` so
#  these run on any host CI environment.
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_gpu_renderer_set_from_profile_on_linux(monkeypatch):
    # PG1: on Linux (as on EVERY host) we apply the telemetry-derived Windows-ANGLE GPU persona,
    # so the page sees a consistent Windows GPU (rule: always look Windows). The C++ WebGL
    # override is platform-independent (SanitizeRenderer is pure string regex), so the same
    # persona renderer/vendor is presented on Linux too - no more "Generic Renderer".
    monkeypatch.setattr(sys, "platform", "linux")
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert gpu_of(prefs)["renderer"] == p.gpu.renderer
    assert gpu_of(prefs)["renderer"].endswith(", D3D11)")
    assert gpu_of(prefs)["vendor"] == p.gpu.vendor


@pytest.mark.unit
def test_msaa_on_linux_is_what_windows_emits(monkeypatch):
    """PG3, inverted on 2026-09-15 because it asserted the divergence.

    It read "on Linux, MSAA comes from the profile's sampled value rather than
    being pinned to 4", which is exactly the tell: seven seeds out of eight
    emitted a different count on the two builds. The target is Windows and the
    judge is retail Windows, so Linux moves onto Windows, never the reverse.
    PG3b went with it - the `> 0` guard on the force flag is still covered, by
    test_msaa_force_follows_the_emitted_count in tests/test_pin_surface.py,
    which derives the expectation instead of hard-coding a count that can no
    longer occur."""
    monkeypatch.setattr(sys, "platform", "linux")
    prefs = translate_profile_to_prefs(generate_profile(seed=42), timezone="America/New_York")
    assert prefs["webgl.msaa-samples"] == 4
    assert prefs["webgl.msaa-force"] is True


@pytest.mark.unit
@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_no_pref_of_a_readback_noise_is_emitted(monkeypatch, platform):
    # The engine noises a WebGL canvas in its shaders and changes no pixel
    # that a page reads back: it reads none of these, and nothing may write them.
    monkeypatch.setattr(sys, "platform", platform)
    prefs = translate_profile_to_prefs(generate_profile(seed=42), timezone="America/New_York")
    for gone in ("substitute_pixels", "edge_tolerance", "edge_step"):
        assert "zoom.stealth.canvas." + gone not in prefs


@pytest.mark.unit
def test_webgl_extensions_preserved_on_linux(monkeypatch):
    # WE1: on Linux the persona's WebGL1/2 extension lists
    # are in the prefs dict so the patched binary publishes them
    # instead of native Mesa's set.
    monkeypatch.setattr(sys, "platform", "linux")
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    assert prefs["zoom.stealth.webgl.extensions"]
    assert prefs["zoom.stealth.webgl2.extensions"]
    # Spot-check a canonical Windows ANGLE extension is in the list.
    assert "ANGLE_instanced_arrays" in prefs["zoom.stealth.webgl.extensions"]
    assert "OVR_multiview2" in prefs["zoom.stealth.webgl2.extensions"]


@pytest.mark.unit
def test_xvfb_workarounds_applied_on_linux(monkeypatch):
    # XW1: there is no Linux table any more (it held one dead pref):
    # nothing of it reaches the prefs, and what a caller passes in ``extra_prefs`` still wins.
    monkeypatch.setattr(sys, "platform", "linux")
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, timezone="America/New_York")
    # `gfx.webrender.all=False` is gone: it was the engine's default and did nothing
    # (WebRender is mandatory in 159; on llvmpipe `gfx.webrender.reject-software-driver`
    # decides). `gfx.webrender.force-disabled` is gone since 49.46.0: no file of the
    # engine reads it ([B171], tests/test_pref_types.py).
    assert "gfx.webrender.all" not in prefs
    assert "gfx.webrender.force-disabled" not in prefs


@pytest.mark.unit
def test_xvfb_workarounds_caller_can_override(monkeypatch):
    # XW1b: the workarounds are added with ``setdefault``, so a user-
    # supplied ``extra_prefs`` value wins. Verifies the override path
    # doesn't get clobbered by the platform branch.
    monkeypatch.setattr(sys, "platform", "linux")
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(
        p, extra_prefs={"gfx.webrender.all": True}, timezone="America/New_York"
    )
    assert prefs["gfx.webrender.all"] is True


@pytest.mark.unit
def test_virtual_display_writes_no_sandbox_pref_on_linux(monkeypatch):
    # VD3: Even when True, Linux writes no ``security.sandbox.*`` pref that sets a level: Firefox's own
    # defaults apply under Xvfb.
    monkeypatch.setattr(sys, "platform", "linux")
    p = generate_profile(seed=42)
    prefs = translate_profile_to_prefs(p, virtual_display=True, timezone="America/New_York")
    assert {k: v for k, v in prefs.items() if k.startswith("security.sandbox.")} == ONLY_A_BAR_OF_THE_SANDBOX


# ──────────────────────────────────────────────────────────────────────
#  Web APIs that must EXIST, which is a different question from what they
#  answer. Added 2026-08-09 after a 119-field sweep against stock 151.
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_the_apis_a_real_firefox_has_are_not_switched_off():
    """Three APIs were missing from the page, and none of it was on purpose.

    `geo.enabled` and `dom.push.enabled` were False for a NETWORK reason -
    startup chatter through a residential proxy - and the side effect was that
    `navigator.geolocation` and `window.PushManager` did not exist. Stock 151
    has both. `'geolocation' in navigator` is one line, and rule 12 counts a
    suppressed signal as a FAIL rather than a pass.

    `dom.w3c_touch_events.enabled` is the cross-OS half: at its default the
    Touch interfaces appear on Windows and not on Linux, so a persona claiming
    Windows had them on one host and not the other.

    Asserted as the literal prefs rather than through a browser, because this
    suite never launches one - the browser-side proof is the sweep, and this is
    what keeps someone from switching them off again for the network reason
    that is still written next to them.
    """
    prefs = translate_profile_to_prefs(generate_profile(42), timezone="America/New_York")
    assert prefs["geo.enabled"] is True
    assert prefs["dom.push.enabled"] is True
    # ⛔ And `dom.push.connection.enabled` is NOT declared at all any more.
    # This line demanded it be False, with the comment "the network goal the
    # False came from is held by these two": that was true until 2026-08-19,
    # when the owner decided that prefs suppressing traffic retail makes are
    # REMOVED rather than set to retail's value - removing inherits Gecko's
    # default, which is by definition retail's, while setting leaves a value of
    # ours that diverges the day upstream changes its mind.
    #
    # Asserted as an ABSENCE, in the same shape as the permissions.default.geo
    # line below, so that putting it back requires deleting a test that explains
    # why it is not there.
    assert "dom.push.connection.enabled" not in prefs
    # And NOT permissions.default.geo. It was set to 2 (deny) to keep the
    # network quiet, and `navigator.permissions.query({name:"geolocation"})`
    # then answered `denied` where stock answers `prompt` - the only divergence
    # across 21 permission names, measured. A profile that has never been asked
    # says prompt. Asserted as an absence so the next person who wants a quiet
    # geolocation reaches for the provider URL instead.
    assert "permissions.default.geo" not in prefs


@pytest.mark.unit
def test_the_three_touch_surfaces_come_from_one_declaration():
    """maxTouchPoints, the Touch interfaces and any-pointer must agree.

    A page reads the touch story three ways, and they used to come from three
    places: this file (0), `dom.w3c_touch_events.enabled` at its default of 2
    which asks the HOST, and a compiled `Fine | Hover` in nsMediaFeatures.cpp.

    Measured 2026-08-09: our Windows build had the Touch interfaces present
    (this machine has a digitizer) with maxTouchPoints 0 and any-pointer coarse
    false - a machine that supports touch events, has no touch points and has
    no coarse pointer. Our Linux build had no Touch interfaces at all, so one
    persona answered differently on the two hosts.

    The bits are PointerCapabilities from ServoTypes.h: Coarse 1, Fine 2,
    Hover 4.
    """
    desktop = translate_profile_to_prefs(generate_profile(42), timezone="America/New_York")
    assert desktop["dom.maxtouchpoints.testing.value"] == 0
    # The count is declared through Firefox's own pref only.
    assert "zoom.stealth.max_touch_points" not in desktop
    # NEVER 2 - at 2 the engine calls PlatformSupportsTouch() and answers with
    # whatever machine it is running on.
    assert desktop["dom.w3c_touch_events.enabled"] == 0
    assert desktop["ui.primaryPointerCapabilities"] == 6
    assert desktop["ui.allPointerCapabilities"] == 6

    # And pinning the count alone has to move all three, or they are not one
    # declaration - they are three that happen to agree today.
    laptop = translate_profile_to_prefs(
        generate_profile(42, pin={"hardware.max_touch_points": 10}), timezone="America/New_York")
    assert laptop["dom.maxtouchpoints.testing.value"] == 10
    assert laptop["dom.w3c_touch_events.enabled"] == 1
    # The primary pointer of a touch laptop is still the mouse; only the union
    # gains Coarse. That distinction is the whole reason `pointer` and
    # `any-pointer` are two different media features.
    assert laptop["ui.primaryPointerCapabilities"] == 6
    assert laptop["ui.allPointerCapabilities"] == 7


@pytest.mark.unit
def test_the_touch_count_is_a_declared_constant_until_it_is_measured():
    """No share of touchscreens among Windows Firefox users is measured, so the count is the desktop's 0, declared
    with its source (#419); the test above shows a touchscreen persona is one pin away, and a measured table would
    make the field drawn with one line of its declaration."""
    from invisible_core._fpforge.generate import REGISTRY

    touch = REGISTRY.field("hardware.max_touch_points")
    assert (touch.declared.kind, touch.value) == ("constant", 0) and touch.declared.source
    assert {generate_profile(seed).hardware.max_touch_points for seed in range(50)} == {0}


@pytest.mark.unit
def test_the_storage_quota_is_a_value_firefox_can_actually_report():
    """10 GiB, because Firefox caps the group limit at 10 GB and says so.

    `QuotaManager::GetGroupLimitForLimit` in dom/quota/ActorsParent.cpp reads
    `std::min<uint64_t>(aLimit / 5, 10 GB)`, with the comment "cap the group
    limit to 10GB". So `navigator.storage.estimate().quota` is exactly
    10737418240 on any machine whose disk is 100 GiB or more - which is all of
    them - and the disk size never reaches the page at all.

    The sampled pool held 13 values from 40 GiB to 3 TB, chosen to "mask the
    real disk size while staying in a realistic range". There was nothing to
    mask, and none of the 13 was a number a real Firefox can return. Measured
    2026-08-09 against stock 151: stock 10737418240, ours 429496729600.

    Asserted in BYTES as well as MB, because the megabyte figure is the one a
    reader can talk themselves into and the byte figure is the one the page
    sees.

    Asserted on the declaration, not over samples, so a value that would be
    merely rare cannot hide: the quota is one constant, the retail table's.
    """
    from invisible_core import data as core_data
    from invisible_core._fpforge.generate import REGISTRY

    # The cap is the retail table's (generated from the captures, R37).
    cap = core_data.read("storage_quota", core_data.RETAIL)
    field = REGISTRY.field("hardware.storage_quota_mb")
    assert (field.declared.kind, field.value) == ("constant", cap["quota_mb"])

    # And the sampled path on top, because a correct table reached through a
    # broken translation is still the wrong number on the wire.
    for seed in (1, 42, 1234, 99999):
        prefs = translate_profile_to_prefs(generate_profile(seed), timezone="America/New_York")
        # the engine gets the volume, and Firefox answers a tenth of it, at most the cap
        volume = prefs["zoom.stealth.storage.disk_capacity_kib"]
        assert min(volume * 1024 // 10, cap["quota_bytes"]) == cap["quota_bytes"], seed
        assert "zoom.stealth.storage.quota_mb" not in prefs

    # Still a field and still pinnable: on a genuinely small disk the real rule
    # is disk/10, and that persona has to remain expressible.
    pinned = translate_profile_to_prefs(
        generate_profile(42, pin={"hardware.storage_quota_mb": 6553}), timezone="America/New_York")
    assert pinned["zoom.stealth.storage.disk_capacity_kib"] == 6553 * 10 * 1024


@pytest.mark.unit
def test_the_quota_and_the_volume_of_a_pin_are_one_machine():
    """10 MB is the least Firefox gives one site (GetGroupLimitForLimit, dom/quota/ActorsParent.cpp), and it gives a
    tenth of the volume: two pins that say two machines are refused, one pin gives the other."""
    quota, volume = "hardware.storage_quota_mb", "hardware.disk_capacity_kib"
    with pytest.raises(ValueError, match="at least 10"):
        generate_profile(42, pin={quota: 9})
    assert generate_profile(42, pin={quota: 10}).hardware.disk_capacity_kib == 10 * 10 * 1024
    with pytest.raises(ValueError, match="(?s)6553.*104857600"):
        generate_profile(42, pin={quota: 6553, volume: 104857600})
    assert generate_profile(42, pin={quota: 6553, volume: 6553 * 10240}).hardware.disk_capacity_kib == 6553 * 10240
    assert generate_profile(42, pin={volume: 6553 * 10240}).hardware.storage_quota_mb == 6553
    large = generate_profile(42, pin={volume: 2 * 104857600}).hardware
    assert (large.storage_quota_mb, large.disk_capacity_kib) == (10240, 2 * 104857600)


@pytest.mark.unit
def test_each_seed_has_the_volume_of_a_disk_that_is_sold():
    """The volume Firefox starts its limits from: the partition of a disk of one of the sizes of
    `disk_sizes.json`, one 4096-byte sector under a whole number of MiB (persisted() pages read half of it)."""
    volumes = set()
    for seed in range(50):
        hardware = generate_profile(seed).hardware
        kib = translate_profile_to_prefs(generate_profile(seed), timezone="America/New_York")[
            "zoom.stealth.storage.disk_capacity_kib"]
        disk = (97696368 + 1953504 * (hardware.disk_size_gb - 50)) * 512
        assert (kib + 4) % 1024 == 0, seed
        assert 0 < disk - kib * 1024 < 1400 << 20, seed
        volumes.add(kib)
    assert len(volumes) > 40


@pytest.mark.unit
def test_the_disks_of_the_seeds_have_the_sizes_of_windows_c_drives():
    """The size of the disk follows the capacity of the C: drive, where the profile is, and not the total drive space of
    a PC, which adds up every disk and gave 2000 GB to 48.8% of the seeds. A size in GB of 10^9 bytes reads smaller in
    the units Windows shows: each size of `disk_sizes.json` falls in one class of the source, and the sizes of a class
    weigh what the source says of it."""
    source = Path(__file__).resolve().parents[1] / "scripts" / "tables" / "sources" / "easeus-windows-storage-2026-h1.json"
    percent = json.loads(source.read_bytes())["percent"] if source.is_file() else {}
    bounds = {"<120GB": (0, 120), "120GB - 250GB": (120, 250), "250GB - 500GB": (250, 500),
              "500GB - 1TB": (500, 1024), "≥1TB": (1024, 1 << 20)}
    weights = dict.fromkeys(bounds, 0.0)
    for row in TABLES["disk_sizes"].options[()]:
        shown = row.value * 10**9 / 2**30
        weights[next(name for name, (low, high) in bounds.items() if low <= shown < high)] += row.weight
    assert {name: round(100 * weight, 2) for name, weight in weights.items()} == percent


@pytest.mark.unit
def test_no_pref_is_emitted_as_a_python_float():
    """Gecko has no float pref type, so a float here is always the wrong type.

    `Preferences::GetFloat` reads a CHAR pref and parses the text - that is why
    `layout.css.devPixelsPerPx` is `str(...)` and why FONT_UI_SIZE carries the
    note "string: Preferences::GetFloat parses text". A pref emitted as a Python
    float arrives as a number pref, so the name exists with the wrong type and
    the read fails.

    Written as a property over the WHOLE emitted set rather than as a check on
    the one pref that got it wrong, because the failure it catches is a habit,
    not an instance: the next float declared will be written the same way by
    whoever does not know this paragraph exists.

    What the instance cost, on 2026-08-10: `ui.textScaleFactor = 1.0` made
    opening a page in a SECOND browser context kill the browser on Windows. The
    first context worked, so nothing on the normal path showed it, and the e2e
    suite wedged for twenty-two minutes rather than failing. Fourteen launches
    of a binary search over 230 prefs found it, after the engine, the window
    cloak, the context kwargs, the environment, the cursor layer and the process
    job object had each been excluded by measurement.
    """
    for seed in (0, 42, 999):
        prefs = translate_profile_to_prefs(generate_profile(seed), timezone="America/New_York")
        floats = {k: v for k, v in prefs.items() if isinstance(v, float)}
        assert floats == {}, (
            "these prefs are emitted as Python floats, and Gecko has no float "
            "pref type - write them as strings, the way GetFloat reads them: "
            f"{sorted(floats)}"
        )
