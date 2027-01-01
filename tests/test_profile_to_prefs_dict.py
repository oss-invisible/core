"""`Profile.to_prefs_dict()`: the flat dict of the sampler of the 76, kept for the consumers of the core.

The keys are the old sampler's and each value is the field of the new profile it stands for (#437, #419).
"""
import dataclasses

import pytest

from invisible_core import _webgl_personas, constants
from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.generate import TABLES
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

INTEL_400 = "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)"
#: The family of each device behind INTEL_400, from the table `win_gfx_devices`.
_FAMILY = {d["label"]: d["family"] for d in _webgl_personas._gfx_devices()[INTEL_400]}

# The keys of `generate_profile(seed).to_prefs_dict()` on the base of the 77, e76/road-on-the-wire at 15f4ebc and
# 9673616: the same 71 keys for every seed measured (300 seeds). Written out here, not read from the code under test.
BASE_KEYS = frozenset("""
accessibility_overrides app_code_name app_version audio_max_channel_count audio_output_latency_ms audio_sample_rate
audio_start_delay_max_ms audio_start_delay_min_ms
av1_enabled branding browsing_history dark_theme desktop_document_colors desktop_drag_threshold desktop_hour_cycle
desktop_os_client_certs desktop_overlay_scrollbars desktop_palette desktop_scroll_to_click desktop_scrollbar_size
desktop_scrollbar_style desktop_select_on_focus desktop_select_styling desktop_text_scale
desktop_theme_accent desktop_word_select_eats_space dpr fake_media_devices font_alpha_ladder font_cleartype_contrast
font_cleartype_gamma font_cleartype_level font_cleartype_pixel_structure font_cleartype_rendering_mode
font_dialog_family font_freetype_contrast font_freetype_gamma font_manifest font_monospace_size
font_system_text_quality font_ui_family font_ui_size gfx_device gpu_class hw_concurrency intra_tier
max_touch_points media_enumeration_ms mediasource_mp4 mediasource_webm msaa_samples oscpu platform product_sub
screen_avail_h screen_avail_w screen_color_depth screen_h screen_refresh_hz screen_tier screen_w stealth_seed
storage_enabled storage_quota_mb taskbar_px user_agent voices webdriver webgl_renderer webgl_vendor
webm_encoder_enabled
""".split())

# The key of the base the new profile has no field for, and no constant of the core owns: it is left out, none is made
# up. `intra_tier` was the budget, standard or premium label of the old sampler's draw (`cpt_intra_tier_given_class.json`
# of the base); the new generator has no such draw. `gpu_class` was the class `classify_gpu` gave the GPU, which the
# screen and the browsing history were drawn for: they no longer depend on the GPU, and the class is gone.
# `font_alpha_ladder` was the table of the levels of a glyph edge for the declared ClearType: the engine computes the edge
# from the gamma and the contrast, and the core declares no table.
WITHOUT_A_FIELD = frozenset({"intra_tier", "gpu_class", "font_alpha_ladder"})

SEEDS = (1, 42, 7, 1561645783, 2**31 - 1)


def _expected(p):
    """The value each key stands for, read off the profile one key at a time, not through the map under test."""
    return {
        "stealth_seed": p.seed,
        "webgl_vendor": p.gpu.vendor,
        "webgl_renderer": p.gpu.renderer,
        "gfx_device": p.gpu.device,
        "screen_w": p.screen.width,
        "screen_h": p.screen.height,
        "screen_avail_w": p.screen.avail_width,
        "screen_avail_h": p.screen.avail_device_height,
        "dpr": p.screen.dpr,
        "screen_tier": p.screen.tier,
        "taskbar_px": p.screen.taskbar_px,
        "hw_concurrency": p.hardware.concurrency,
        "storage_quota_mb": p.hardware.storage_quota_mb,
        "media_enumeration_ms": p.hardware.media_enumeration_ms,
        "audio_sample_rate": p.audio.sample_rate,
        "audio_output_latency_ms": p.audio.output_latency_ms,
        "audio_start_delay_min_ms": p.audio.start_delay_min_ms,
        "audio_start_delay_max_ms": p.audio.start_delay_max_ms,
        "audio_max_channel_count": p.audio.max_channel_count,
        "av1_enabled": p.codec.av1_enabled,
        "mediasource_mp4": p.codec.mediasource_mp4,
        "msaa_samples": p.webgl.msaa_samples,
        "font_ui_size": p.font.ui_size,
        "font_cleartype_gamma": p.font.cleartype_gamma,
        "desktop_palette": p.desktop.palette,
        "desktop_scrollbar_size": p.desktop.scrollbar_size,
        "dark_theme": p.dark_theme,
        "branding": p.branding,
        "browsing_history": p.browsing_history,
        "user_agent": constants.USER_AGENT,
        "platform": constants.PLATFORM_OVERRIDE,
        "oscpu": constants.OSCPU_OVERRIDE,
        "app_version": constants.APPVERSION_OVERRIDE,
        # Written out, not read from the constants of the core. The sources are Firefox's:
        # navigator.appCodeName: dom/base/Navigator.cpp:292 GetAppCodeName -> nsHttpHandler::GetAppName
        #   (netwerk/protocol/http/nsHttpHandler.cpp:2283) -> mLegacyAppName{"Mozilla"} (nsHttpHandler.h:640);
        # navigator.productSub: dom/base/Navigator.cpp:497-499, LEGACY_UA_GECKO_TRAIL "20100101"
        #   (toolkit/components/resistfingerprinting/nsRFPService.h:63);
        # navigator.webdriver: dom/base/Navigator.cpp:2378 Navigator::Webdriver() is true only under Marionette or
        #   the Remote Agent; the Firefox of a user says false.
        "app_code_name": "Mozilla",
        "product_sub": "20100101",
        "webdriver": False,
    }


@pytest.mark.parametrize("seed", SEEDS)
def test_to_prefs_dict_has_the_keys_of_the_base_but_the_ones_the_profile_has_no_field_for(seed):
    assert set(generate_profile(seed=seed).to_prefs_dict()) == BASE_KEYS - WITHOUT_A_FIELD


def test_the_keys_left_out_are_keys_of_the_base():
    assert WITHOUT_A_FIELD < BASE_KEYS


@pytest.mark.parametrize("seed", SEEDS)
def test_every_value_of_to_prefs_dict_is_the_field_of_the_profile_it_stands_for(seed):
    p = generate_profile(seed=seed)
    got = p.to_prefs_dict()
    for key, want in _expected(p).items():
        assert got[key] == want, key


@pytest.mark.parametrize("seed", SEEDS)
def test_the_font_and_desktop_keys_are_the_fields_of_their_group(seed):
    p = generate_profile(seed=seed)
    got = p.to_prefs_dict()
    for f in dataclasses.fields(p.font):
        assert got["font_" + f.name] == getattr(p.font, f.name), f.name
    for f in dataclasses.fields(p.desktop):
        assert got["desktop_" + f.name] == getattr(p.desktop, f.name), f.name


def test_to_prefs_dict_keeps_the_types_of_the_base():
    got = generate_profile(seed=42).to_prefs_dict()
    assert type(got["dpr"]) is float
    assert type(got["stealth_seed"]) is int
    assert type(got["font_ui_size"]) is str
    assert type(got["browsing_history"]) is list
    assert type(got["gfx_device"]) is str
    assert type(got["dark_theme"]) is bool


def test_a_pin_shows_in_to_prefs_dict_as_it_does_on_the_profile():
    # The taskbar pin is in CSS pixels: a Windows 11 taskbar is 48 at every scale, or it hides (0) and the work area is the
    # whole screen; 72 is a taskbar no Windows 11 draws, which the package refuses.
    # The family of the device that INTEL_400 gives has the thread counts of `threads`, and 6 is a count of only some of
    # the families behind this renderer (`gpu_devices`), so the device is pinned with it, whatever the seed draws.
    device = TABLES["gpu_devices"].rows([INTEL_400])[0].value
    threads = next(o.value for o in TABLES["threads"].rows([_FAMILY[device]]) if o.p)
    p = generate_profile(seed=42, pin={"gpu.renderer": INTEL_400, "gpu.device": device, "screen.taskbar_px": 0,
                                       "hardware.concurrency": threads})
    got = p.to_prefs_dict()
    assert got["webgl_renderer"] == INTEL_400 == p.gpu.renderer
    assert got["taskbar_px"] == 0
    assert got["screen_avail_h"] == p.screen.height - 0 == p.screen.avail_height
    assert got["hw_concurrency"] == threads == p.hardware.concurrency
    assert "gpu_class" not in got
    assert set(got) == BASE_KEYS - WITHOUT_A_FIELD


def test_to_prefs_dict_is_a_copy_a_caller_may_change():
    p = generate_profile(seed=42)
    got = p.to_prefs_dict()
    got["screen_w"] = 1
    got["browsing_history"].clear()
    assert p.to_prefs_dict()["screen_w"] == p.screen.width
    assert p.to_prefs_dict()["browsing_history"] == p.browsing_history != []


def test_screen_avail_h_is_the_height_the_engine_is_given_at_a_scale_other_than_1():
    # A 1920x1080 screen at 125% with the 48 CSS pixel taskbar: the engine is given 1080 less round(48 * 1.25) = 60, that
    # is 1020, while the height less 48 is 1032. The dict had the second, so a consumer of the core read a work area
    # the engine does not have. Windows offers 125% on 1920x1080 (src/invisible_core/window_frame.py).
    p = generate_profile(seed=42, pin={"screen.width": 1920, "screen.height": 1080, "screen.dpr": 1.25,
                                       "screen.taskbar_px": 48})
    assert (p.screen.dpr, p.screen.taskbar_px) == (1.25, 48)
    engine = translate_profile_to_prefs(p, timezone="America/New_York")["zoom.stealth.screen.avail_device_height"]
    assert p.to_prefs_dict()["screen_avail_h"] == engine == 1020
    assert engine != p.screen.height - p.screen.taskbar_px
