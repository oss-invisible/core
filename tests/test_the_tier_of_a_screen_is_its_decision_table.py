"""The tier of a screen is its decision table.

`_screen_tier` (the tier of a screen, from its width and height) is the label `screen.tier` carries. It was tested by the
cases of tests/test_sampler.py, which went away with the sampler (#433, #419); these are the same cases, with the same
expected values, taken from `origin/e76/road-on-the-wire:tests/test_sampler.py`. The cases of `classify_gpu` that shared
this file went with the function: the class of a GPU no longer exists, since the screen and the browsing history do not
depend on the GPU.
"""
import pytest

from invisible_core._fpforge.profile import _screen_tier

pytestmark = pytest.mark.unit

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
