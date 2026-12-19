"""The class of a GPU and the tier of a screen are their decision tables.

`classify_gpu` (the class of a persona, from its renderer string) and `_screen_tier` (the tier of a screen, from its
width and height) are still live: the class conditions the screen and the browsing history of a profile, the tier is the
screen's. Both were tested by the cases of tests/test_sampler.py, which went away with the sampler (#433, #419); these
are the same cases, with the same expected values, taken from `origin/e76/road-on-the-wire:tests/test_sampler.py`.
The only change is the signature of `_screen_tier`, which now takes `(width, height)` and not a context; so the case of an empty context (a default of 1920x1080) is gone
with the context it defaulted.
"""
import pytest

from invisible_core._fpforge.profile import _screen_tier
from invisible_core._webgl_personas import classify_gpu

pytestmark = pytest.mark.unit

# ── classify_gpu ────────────────────────────────────────────────────────
#
# Decision-table tests against every branch of the classifier. Inputs use
# the ANGLE renderer string format that Firefox actually exposes.

def _gpu(renderer):
    return {"renderer": renderer, "vendor": "Google Inc."}


@pytest.mark.parametrize("renderer", [
    "ANGLE (Intel, Intel(R) HD Graphics 3000 Direct3D11 vs_5_0 ps_5_0)",
    "ANGLE (Intel, Intel(R) HD Graphics 4000 Direct3D11 vs_5_0 ps_5_0)",
    "ANGLE (Intel, Intel(R) HD Graphics 2500 Direct3D11 vs_5_0 ps_5_0)",
])
def test_classify_gpu_intel_hd_old_buckets(renderer):
    """CG1-CG3 [DT]: HD 2500/3000/4000 → integrated_old."""
    assert classify_gpu(_gpu(renderer)) == "integrated_old"


@pytest.mark.parametrize("renderer", [
    "ANGLE (Intel, Intel(R) HD Graphics 530 Direct3D11)",
    "ANGLE (Intel, Intel(R) UHD Graphics 630 Direct3D11)",
    "ANGLE (Intel, Intel(R) Iris Xe Graphics Direct3D11)",
    # Integrated Arc iGPUs (Core Ultra "Arc 130T/140T/Graphics") stay integrated_modern.
    "ANGLE (Intel, Intel(R) Arc(TM) 140T GPU Direct3D11)",
])
def test_classify_gpu_intel_modern(renderer):
    """CG4-CG7 [DT]: modern Intel HD/UHD/Iris + integrated Arc → integrated_modern."""
    assert classify_gpu(_gpu(renderer)) == "integrated_modern"


@pytest.mark.parametrize("renderer,expected", [
    # Discrete Intel Arc DESKTOP cards are NOT integrated: A5xx/A7xx/Bxxx ~ mid-range
    # discrete (RTX 3060 tier); A3xx are entry discrete → low_end.
    ("ANGLE (Intel, Intel(R) Arc(TM) A750 Graphics Direct3D11 vs_5_0 ps_5_0)", "mid_range"),
    ("ANGLE (Intel, Intel(R) Arc(TM) A770 Graphics Direct3D11)", "mid_range"),
    ("ANGLE (Intel, Intel(R) Arc(TM) B580 Graphics Direct3D11)", "mid_range"),
    ("ANGLE (Intel, Intel(R) Arc(TM) A380 Graphics Direct3D11)", "low_end"),
])
def test_classify_gpu_intel_arc_discrete(renderer, expected):
    """Discrete Intel Arc desktop SKUs map to a discrete-GPU class, not integrated."""
    assert classify_gpu(_gpu(renderer)) == expected


@pytest.mark.parametrize("renderer", [
    "ANGLE (AMD, AMD Radeon Graphics Direct3D11)",
    "ANGLE (AMD, AMD Radeon Vega 8 Direct3D11)",
])
def test_classify_gpu_amd_integrated(renderer):
    """CG8-CG9 [DT]: AMD APU graphics → integrated_modern."""
    assert classify_gpu(_gpu(renderer)) == "integrated_modern"


@pytest.mark.parametrize("renderer", [
    "ANGLE (NVIDIA, NVIDIA GeForce 8800 GTX Direct3D11)",
    "ANGLE (NVIDIA, NVIDIA GeForce GTX 480 Direct3D11)",
    "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11)",
    "ANGLE (NVIDIA, NVIDIA GeForce GT 1030 Direct3D11)",
])
def test_classify_gpu_nvidia_vintage_buckets(renderer):
    """CG10-CG13 [DT]: vintage GeForce buckets → low_end."""
    assert classify_gpu(_gpu(renderer)) == "low_end"


def test_classify_gpu_nvidia_modern_geforce_falls_to_low_end():
    """CG14 [DT]: GeForce GTX 1060 - sanitized vintage → low_end via fallback."""
    assert classify_gpu(_gpu(
        "ANGLE (NVIDIA, NVIDIA GeForce GTX 1060 Direct3D11)"
    )) == "low_end"


def test_classify_gpu_nvidia_quadro_k_matches_vintage_pattern():
    """CG15 [DT]: Quadro K2200 → low_end (matches vintage Quadro K pattern)."""
    assert classify_gpu(_gpu(
        "ANGLE (NVIDIA, NVIDIA Quadro K2200 Direct3D11)"
    )) == "low_end"


def test_classify_gpu_amd_radeon_high_end_boundary():
    """CG16 [DT]: AMD Radeon RX 5700 XT (n=5700) → high_end."""
    assert classify_gpu(_gpu(
        "ANGLE (AMD, AMD Radeon RX 5700 XT Direct3D11)"
    )) == "high_end"


@pytest.mark.parametrize("renderer", [
    "ANGLE (AMD, AMD Radeon RX 5500 Direct3D11)",
    "ANGLE (AMD, AMD Radeon RX 580 Direct3D11)",
])
def test_classify_gpu_amd_radeon_mid_range(renderer):
    """CG17-CG18 [DT]: RX 5500 / RX 580 → mid_range."""
    assert classify_gpu(_gpu(renderer)) == "mid_range"


def test_classify_gpu_amd_radeon_below_mid_range():
    """CG19 [DT]: RX 480 (n=480, not in mid_range buckets) → low_end."""
    assert classify_gpu(_gpu(
        "ANGLE (AMD, AMD Radeon RX 480 Direct3D11)"
    )) == "low_end"


def test_classify_gpu_amd_firepro_falls_through_to_fallback():
    """CG20 [DT]: AMD FirePro W7100 - workstation regex requires
    'Radeon' prefix, FirePro alone doesn't match → falls through to
    mid_range fallback. (Plan claimed workstation; actual code path
    only routes Radeon-Pro-prefixed cards into the workstation bucket.)
    """
    assert classify_gpu(_gpu(
        "ANGLE (AMD, AMD FirePro W7100 Direct3D11)"
    )) == "mid_range"


def test_classify_gpu_amd_radeon_pro_workstation():
    """CG21 [DT]: AMD Radeon Pro WX 7100 → workstation."""
    assert classify_gpu(_gpu(
        "ANGLE (AMD, AMD Radeon Pro WX 7100 Direct3D11)"
    )) == "workstation"


def test_classify_gpu_unknown_renderer_falls_back_to_mid_range():
    """CG22 [DT]: completely unknown vendor/renderer → mid_range fallback."""
    assert classify_gpu(_gpu(
        "ANGLE (Unknown, Something Else Direct3D11)"
    )) == "mid_range"


def test_classify_gpu_empty_renderer_falls_back_to_mid_range():
    """CG23 [BVA]: empty renderer string → mid_range fallback."""
    assert classify_gpu({"renderer": "", "vendor": ""}) == "mid_range"


@pytest.mark.parametrize("renderer", [
    "ANGLE (AMD, AMD Radeon RX 5699 Direct3D11)",   # CG24: just below 5700
    "ANGLE (AMD, AMD Radeon RX 5601 Direct3D11)",   # CG25: just above 5600
    "ANGLE (AMD, AMD Radeon RX 579 Direct3D11)",    # CG26: just below 580
    "ANGLE (AMD, AMD Radeon RX 591 Direct3D11)",    # CG27: just above 590
])
def test_classify_gpu_amd_radeon_boundary_values_outside_mid_range(renderer):
    """CG24-CG27 [BVA]: AMD Radeon numbers just outside mid_range buckets → low_end."""
    assert classify_gpu(_gpu(renderer)) == "low_end"


def test_classify_gpu_missing_renderer_key_uses_empty_default():
    """CG28 [ERR]: dict without 'renderer' key → mid_range fallback (r='')."""
    assert classify_gpu({"vendor": "X"}) == "mid_range"


# ── _screen_tier ────────────────────────────────────────────────────────

@pytest.mark.parametrize("w,h,expected", [
    (1920, 1080, "1080p"),         # ST1 [ECP]
    (2560, 1440, "1440p"),         # ST2 [ECP]
    (3840, 2160, "2160p"),         # ST3 [ECP]
    (3440, 1440, "ultrawide"),     # ST4 [ECP] aspect 2.39 > 2.1
    (1921, 1080, "1440p"),         # ST5 [BVA] just above 1920
    (2561, 1440, "2160p"),         # ST6 [BVA] just above 2560
    (3841, 2160, "ultrawide"),     # ST7 [BVA] just above 3840
    (1280, 720,  "1080p"),         # ST8 [BVA] below 1920
])
def test_screen_tier_classification(w, h, expected):
    assert _screen_tier(w, h) == expected


def test_screen_tier_4200x2000_is_ultrawide_via_width_branch():
    """ST10 [BVA]: w=4200,h=2000 - ratio 2.1 is NOT >2.1 (strict), but
    w>3840 also routes to the final ultrawide branch."""
    assert _screen_tier(4200, 2000) == "ultrawide"
