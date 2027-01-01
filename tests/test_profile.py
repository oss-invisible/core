"""Unit tests for `_fpforge/profile.py`: the keys a pin may name, `generate_profile`, and the pins as interventions.

Test cases derived via ECP/BVA/error guessing.
"""
import dataclasses
import sys
from dataclasses import FrozenInstanceError

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.generate import REGISTRY, TABLES, pin_keys
from invisible_core._fpforge.profile import Profile

INTEL_400 = "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)"


# ─────────────────────────────────────────────────────────────────────
#  the keys a pin may name
# ─────────────────────────────────────────────────────────────────────

@pytest.mark.unit
@pytest.mark.parametrize("key", ["dark_theme", "screen.width", "gpu.renderer", "audio.sample_rate", "branding",
                                 "gpu.device", "webgl.render_noise_seed", "desktop.palette"])
def test_a_field_a_pref_reads_can_be_pinned(key):
    assert key in pin_keys()


@pytest.mark.unit
@pytest.mark.parametrize("key", ["webgl.msaa_samples", "screen.tier", "screen.avail_width",
                                 "screen.avail_height", "seed", "browsing_history", "windows_version"])
def test_a_field_no_pref_reads_cannot_be_pinned(key):
    """The pins that only set a label, which nothing downstream reads (#419)."""
    assert key not in pin_keys()
    with pytest.raises(ValueError, match="no pref reads this field"):
        generate_profile(seed=42, pin={key: generate_profile(seed=42).seed})


@pytest.mark.unit
@pytest.mark.parametrize("key", ["bogus", "network.port", "screen.brightness", "", "gpu.class_tier"])
def test_a_key_that_names_no_field_is_refused(key):
    with pytest.raises(ValueError, match="no field has this key"):
        generate_profile(seed=42, pin={key: 1})


@pytest.mark.unit
@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_a_pinned_coverage_ladder_is_refused_on_both_engines(monkeypatch, platform):
    """The coverage ladder went with the engine that read it: a pin of `font.alpha_ladder`, which a caller could write
    before, names no field now and is refused on Windows and on Linux alike, never taken in silence."""
    monkeypatch.setattr(sys, "platform", platform)
    with pytest.raises(ValueError, match=r"'font\.alpha_ladder': no field has this key"):
        generate_profile(seed=42, pin={"font.alpha_ladder": ()})


@pytest.mark.unit
def test_every_key_of_every_group_is_a_field_of_the_registry():
    keys = {f.key for f in REGISTRY.fields}
    assert set(pin_keys()) <= keys
    for group in ("gpu", "screen", "hardware", "audio", "codec", "webgl", "font", "desktop"):
        assert any(k.startswith(group + ".") for k in pin_keys()), group


# ─────────────────────────────────────────────────────────────────────
#  generate_profile
# ─────────────────────────────────────────────────────────────────────

@pytest.mark.unit
def test_generate_profile_happy_path():
    """GP1 - returns a fully populated Profile."""
    p = generate_profile(seed=42)
    assert isinstance(p, Profile)
    assert p.seed == 42
    assert p.gpu.vendor
    assert p.gpu.renderer
    assert p.gpu.device
    assert p.screen.width > 0
    assert p.screen.height > 0
    assert p.hardware.concurrency > 0
    assert p.audio.sample_rate > 0


@pytest.mark.unit
def test_generate_profile_deterministic():
    """GP2 - same seed → identical Profile (equality on frozen dataclass)."""
    assert generate_profile(seed=42) == generate_profile(seed=42)


@pytest.mark.unit
def test_generate_profile_seed_float_refused():
    """GP3 - a float seed is refused, not truncated: a seed is an int in 0 .. 2**31 - 1 (#419)."""
    with pytest.raises(ValueError):
        generate_profile(seed=42.7)


@pytest.mark.unit
def test_generate_profile_seed_string_refused():
    """GP4 - a numeric string seed is refused, not converted (#419)."""
    with pytest.raises(ValueError):
        generate_profile(seed="42")


@pytest.mark.unit
def test_generate_profile_no_pin_samples_freely():
    """GP5 - no pin: 2 seeds differ."""
    assert generate_profile(seed=1) != generate_profile(seed=2)


@pytest.mark.unit
def test_generate_profile_empty_pin_equals_no_pin():
    """GP9 - empty pin dict is a no-op."""
    assert generate_profile(seed=42, pin={}) == generate_profile(seed=42)


@pytest.mark.unit
def test_generate_profile_is_frozen():
    """GP10 - Profile dataclass is immutable."""
    p = generate_profile(seed=42)
    with pytest.raises(FrozenInstanceError):
        p.seed = 99  # type: ignore[misc]


@pytest.mark.unit
def test_generate_profile_seed_zero():
    """GP13 - seed=0 is a valid lowest-value boundary."""
    assert generate_profile(seed=0).seed == 0


@pytest.mark.unit
def test_generate_profile_seed_max_int31():
    """GP14 - seed at int31 upper bound works."""
    seed = (1 << 31) - 1
    assert generate_profile(seed=seed).seed == seed


@pytest.mark.unit
def test_generate_profile_dark_theme_is_bool():
    """GP15 - dark_theme is a bool on the dataclass."""
    assert isinstance(generate_profile(seed=42).dark_theme, bool)


@pytest.mark.unit
def test_generate_profile_pin_dark_theme_true():
    assert generate_profile(seed=42, pin={"dark_theme": True}).dark_theme is True


@pytest.mark.unit
def test_generate_profile_pin_dark_theme_false():
    assert generate_profile(seed=42, pin={"dark_theme": False}).dark_theme is False


@pytest.mark.unit
@pytest.mark.parametrize("value", [1, "True", None])
def test_a_pin_of_another_type_is_refused(value):
    with pytest.raises(ValueError, match="is not a bool"):
        generate_profile(seed=42, pin={"dark_theme": value})


@pytest.mark.unit
def test_generate_profile_pin_gpu_renderer_propagates():
    """A pinned renderer reaches the browser, with the vendor and a device of its own bucket."""
    from invisible_core.prefs import translate_profile_to_prefs
    for seed in (42, 1, 2, 3):
        p = generate_profile(seed=seed, pin={"gpu.renderer": INTEL_400})
        assert (p.gpu.renderer, p.gpu.vendor) == (INTEL_400, "Google Inc. (Intel)")
        assert p.gpu.device in {o.value for o in TABLES["gpu_devices"].rows([INTEL_400])}
        prefs = translate_profile_to_prefs(p, timezone="America/New_York")
        from _gpu_prefs import gpu_of  # here and not at the top: the proof of a registry row collects this file on the code before the fix
        assert gpu_of(prefs)["renderer"] == INTEL_400


@pytest.mark.unit
def test_a_renderer_outside_the_personas_is_refused():
    with pytest.raises(ValueError, match="pin gpu.vendor, gpu.renderer together"):
        generate_profile(seed=42, pin={"gpu.renderer": "ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 Direct3D11)"})


@pytest.mark.unit
def test_a_device_outside_the_bucket_of_its_renderer_cannot_be_declared():
    """A pin does not draw its parents again to explain it (#419), so a device pinned alone keeps the seed's
    renderer, and the prefs refuse a device that bucket does not have. Pinned with its renderer, it is declared."""
    from invisible_core.prefs import translate_profile_to_prefs
    nvidia = next(o.value["renderer"] for o in TABLES["gpu_personas"].rows([]) if "NVIDIA" in o.value["renderer"])
    device = TABLES["gpu_devices"].rows([nvidia])[0].value
    seed = next(s for s in range(100) if generate_profile(seed=s).gpu.renderer != nvidia)
    with pytest.raises(ValueError, match="no device"):
        translate_profile_to_prefs(generate_profile(seed=seed, pin={"gpu.device": device}),
                                   timezone="America/New_York")
    p = generate_profile(seed=seed, pin={"gpu.device": device, "gpu.renderer": nvidia})
    assert (p.gpu.renderer, p.gpu.device) == (nvidia, device)
    translate_profile_to_prefs(p, timezone="America/New_York")


@pytest.mark.unit
def test_a_pinned_screen_keeps_the_options_that_agree_and_the_work_area_follows():
    """The example of #419: a screen pinned to 2560x1440 is 2560 x (1440 - taskbar) to work in."""
    p = generate_profile(seed=42, pin={"screen.width": 2560, "screen.height": 1440, "screen.dpr": 1.0})
    assert (p.screen.avail_width, p.screen.avail_height) == (2560, 1440 - p.screen.taskbar_px)
    with pytest.raises(ValueError, match="pin screen.width, screen.height, screen.dpr together"):
        generate_profile(seed=42, pin={"screen.width": 9999})
    assert generate_profile(seed=42, pin={"screen.width": 9999, "screen.height": 999, "screen.dpr": 1}).screen.width \
        == 9999


@pytest.mark.unit
def test_a_pinned_taskbar_moves_the_work_area():
    """The pin is in CSS pixels, and a Windows 11 taskbar is 48 of them at every scale, or it hides and the work area
    is the whole screen: 0 is a taskbar that hides, and 72 is a taskbar no Windows 11 draws, which is refused
    (https://learn.microsoft.com/dotnet/api/system.windows.forms.screen.workingarea)."""
    free, pinned = generate_profile(seed=42), generate_profile(seed=42, pin={"screen.taskbar_px": 0})
    assert pinned.screen.avail_height == free.screen.height - 0
    assert dataclasses.replace(pinned.screen, taskbar_px=free.screen.taskbar_px,
                               avail_height=free.screen.avail_height) == free.screen


@pytest.mark.unit
def test_the_work_area_of_the_profile_is_the_one_the_engine_is_given_at_every_scale():
    """The taskbar is 48 CSS pixels, so at a scale it is round_half_up(48 * scale) device pixels, and the screen's work
    area is the height in device pixels less that: `prefs.py` gives the engine `avail_device_height`, the same number.
    The field was the height less 48 (device pixels less CSS pixels): two work areas at a scale other than 1."""
    from invisible_core.prefs import translate_profile_to_prefs

    pins = [{"screen.width": 1920, "screen.height": 1080, "screen.dpr": 1.25},
            {"screen.width": 1920, "screen.height": 1080, "screen.dpr": 1.5},
            {"screen.width": 2560, "screen.height": 1440, "screen.dpr": 1.0}]
    machines = [generate_profile(seed=s) for s in (1, 2, 14, 32, 42)] + [generate_profile(seed=42, pin=p) for p in pins]
    assert {m.screen.dpr for m in machines} - {1.0}, "no machine with a scale other than 1"
    for p in machines:
        engine = translate_profile_to_prefs(p, timezone="America/New_York")["zoom.stealth.screen.avail_device_height"]
        assert p.screen.avail_height == engine == p.screen.height - int(p.screen.taskbar_px * p.screen.dpr + 0.5), p.screen


@pytest.mark.unit
def test_a_pin_of_the_value_the_seed_already_draws_changes_nothing():
    for seed in range(30):
        free = generate_profile(seed=seed)
        assert generate_profile(seed=seed, pin={"screen.width": free.screen.width,
                                                "hardware.concurrency": free.hardware.concurrency,
                                                "gpu.renderer": free.gpu.renderer}) == free


def test_declared_hardware_constants_have_the_right_types():
    p = generate_profile(seed=42)
    assert isinstance(p.hardware.max_touch_points, int)
    assert isinstance(p.screen.color_depth, int)
    assert isinstance(p.font.cleartype_gamma, int)


def test_the_windows_claim_has_exactly_one_source_each():
    """platform, oscpu and the User-Agent come from the shared constants, not from two literals that match today."""
    from invisible_core import constants
    from invisible_core.prefs import translate_profile_to_prefs

    prefs = translate_profile_to_prefs(generate_profile(seed=42), timezone="America/New_York")
    assert prefs["general.platform.override"] is constants.PLATFORM_OVERRIDE
    assert prefs["general.oscpu.override"] is constants.OSCPU_OVERRIDE
    assert prefs["general.useragent.override"] is constants.USER_AGENT


def test_a_constant_is_its_dataclass_default_and_nothing_else_has_one():
    """One copy of every declared value: the default of a constant is its value, and a drawn or derived field has
    no default a construction could fall back on."""
    for f in REGISTRY.fields:
        kind = REGISTRY.groups[f.group] if f.group else REGISTRY.profile
        declared = next(d for d in dataclasses.fields(kind) if d.name == f.name)
        if f.declared.kind == "constant":
            assert declared.default == f.value, f.key
        else:
            assert declared.default is dataclasses.MISSING and declared.default_factory is dataclasses.MISSING, f.key
