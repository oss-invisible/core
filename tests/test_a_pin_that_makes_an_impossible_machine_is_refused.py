"""A pin that makes a machine no real Windows machine is, is refused where it is given (#419).

The invariants of a machine (`src/invisible_core/_invariants.py`, each with its source) hold for every seed with no pin;
a pin is the one way to a machine that breaks one. `generate_profile` reads them when a pin is given and raises a
ValueError that names the pin and the invariant, so a machine with the WebM encoder off, an odd thread count or a
render-noise seed that was never measured does not reach a launch. A value no invariant names stays free to pin.

Known-bad: `generate_profile(42, pin={"codec.webm_encoder_enabled": False})`, which gave that machine.
"""
from __future__ import annotations

import pytest

from invisible_core import data as core_data, generate_profile
from invisible_core._fpforge.generate import TABLES

pytestmark = pytest.mark.unit

NVIDIA = "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0, D3D11)"
HD_400 = "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)"
#: The most a quota can be: Firefox's 10 GiB group cap, from the retail table (capture R37, `storage_quota.json`).
QUOTA_CAP_MB = core_data.read("storage_quota", core_data.RETAIL)["quota_mb"]
#: An integrated device of the table `gpu_devices` behind the renderer HD_400: its family has the thread counts of
#: `threads` (4 and 8 for this one), and 32 is not among them.
INTEGRATED = TABLES["gpu_devices"].rows([HD_400])[0].value


@pytest.mark.parametrize("pin, key, invariant", [
    ({"codec.webm_encoder_enabled": False}, "codec.webm_encoder_enabled", "codecs"),
    ({"codec.av1_enabled": False}, "codec.av1_enabled", "codecs"),
    ({"webgl.render_noise_seed": 12345}, "webgl.render_noise_seed", "render-seed"),
    ({"hardware.concurrency": 7}, "hardware.concurrency", "even"),
    ({"gpu.renderer": NVIDIA, "hardware.concurrency": 7}, "hardware.concurrency", "even"),
    ({"screen.taskbar_px": 60}, "screen.taskbar_px", "work-area"),
    ({"screen.taskbar_px": 72}, "screen.taskbar_px", "work-area"),
    ({"screen.taskbar_px": 40}, "screen.taskbar_px", "work-area"),
    ({"screen.taskbar_px": 47}, "screen.taskbar_px", "work-area"),
    ({"gpu.renderer": HD_400, "gpu.device": INTEGRATED, "hardware.concurrency": 32}, "hardware.concurrency", "family"),
    ({"codec.mediasource_webm": False}, "codec.mediasource_webm", "codecs"),
    ({"codec.mediasource_mp4": False}, "codec.mediasource_mp4", "codecs"),
    ({"hardware.storage_quota_mb": 0}, "hardware.storage_quota_mb", "quota"),
    ({"hardware.storage_quota_mb": -1}, "hardware.storage_quota_mb", "quota"),
    ({"hardware.storage_quota_mb": QUOTA_CAP_MB + 1}, "hardware.storage_quota_mb", "quota"),
])
def test_a_pin_that_breaks_an_invariant_is_refused_with_the_pin_and_the_invariant(pin, key, invariant):
    with pytest.raises(ValueError) as refused:
        generate_profile(42, pin=pin)
    from invisible_core import _invariants  # read when a pin is given, and not before
    named = next(i for i in _invariants.INVARIANTS if i.name == invariant)
    assert repr(key) in str(refused.value)
    assert f"{invariant} ({named.what})" in str(refused.value)


def test_the_pin_named_is_the_one_the_machine_is_possible_without():
    """Other pins given with it are not named: a dark theme and a renderer are fine, the encoder off is not."""
    with pytest.raises(ValueError) as refused:
        generate_profile(42, pin={"dark_theme": True, "gpu.renderer": NVIDIA, "codec.webm_encoder_enabled": False})
    assert "'codec.webm_encoder_enabled': False" in str(refused.value)
    assert "dark_theme" not in str(refused.value) and "gpu.renderer" not in str(refused.value)


@pytest.mark.parametrize("pin", [
    {"dark_theme": True},
    {"dark_theme": False},
    {"gpu.renderer": HD_400},
    {"hardware.concurrency": 8, "gpu.renderer": NVIDIA},
    {"screen.width": 2560, "screen.height": 1440, "screen.dpr": 1.0},
    {"codec.av1_enabled": True},
    # Firefox's quota on a disk under 100 GiB is a tenth of the disk (tests/test_prefs.py): a small disk is a real machine.
    {"hardware.storage_quota_mb": 6553},
    {"hardware.storage_quota_mb": QUOTA_CAP_MB},
    # A Windows 11 taskbar is 48 CSS pixels at every scale, or it hides and the work area is the whole screen.
    {"screen.taskbar_px": 0},
    {"screen.taskbar_px": 48},
])
def test_a_pin_that_makes_a_possible_machine_is_accepted(pin):
    from invisible_core import _invariants
    profile = generate_profile(42, pin=pin)
    assert not _invariants.broken_invariants(profile)


def test_a_call_with_no_pin_reads_no_invariant(monkeypatch):
    """The seeds keep the invariants (the judge shows it), so a call with no pin costs the loop and nothing more."""
    from invisible_core import _invariants
    from invisible_core._fpforge import possible

    def read(*_):
        raise AssertionError("the invariants were read for a call with no pin")

    monkeypatch.setattr(_invariants, "check_possible", read)
    for pin in (None, {}):
        assert generate_profile(42, pin=pin) == possible.generate.generate_profile(42, pin=pin)
