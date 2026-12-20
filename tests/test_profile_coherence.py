"""The profile and the page name one GPU, and the GPU is chosen by its renderer alone.

`generate_profile` draws one validated persona, its vendor and renderer together, and `translate_profile_to_prefs` reads
the persona back by its renderer and vendor. The screen and the browsing history do not depend on the GPU (no public
source crosses them with it), and the class the 76 gave a GPU is gone: a caller asks for a GPU by pinning a renderer.
"""
from __future__ import annotations

import pytest

from invisible_core import generate_profile, translate_profile_to_prefs
from invisible_core._webgl_personas import _gpu_pool

pytestmark = pytest.mark.unit

ZONE = "America/New_York"


def _in_the_pool(renderer, vendor):
    return (renderer, vendor) in {(e["renderer"], e["vendor"]) for e in _gpu_pool()}


def test_there_is_no_way_to_ask_for_a_class_but_the_renderer():
    """Known-bad: the field `gpu.class_tier` of the 76 and 77.0, whose pin picked a persona of that class."""
    import inspect
    assert "fixed_gpu_class" not in inspect.signature(generate_profile).parameters
    with pytest.raises(TypeError):
        generate_profile(42, fixed_gpu_class="mid_range")
    with pytest.raises(ValueError, match="no field has this key"):
        generate_profile(7, pin={"gpu.class_tier": "low_end"})


@pytest.mark.parametrize("persona", _gpu_pool(), ids=lambda p: p["renderer"])
def test_a_pinned_renderer_brings_its_vendor(persona):
    for seed in range(40):
        p = generate_profile(seed, pin={"gpu.renderer": persona["renderer"]})
        assert p.gpu.vendor == persona["vendor"]


def test_the_profile_is_still_a_pure_function_of_the_seed():
    for seed in (0, 42, 999):
        a, b = generate_profile(seed=seed), generate_profile(seed=seed)
        assert translate_profile_to_prefs(a, timezone=ZONE) == translate_profile_to_prefs(b, timezone=ZONE)


def test_a_pinned_taskbar_moves_availheight():
    """availHeight and the taskbar describe the same window, so a pin that moves one moves the other. The pin is in CSS
    pixels; a Windows 11 taskbar is 48 at every scale, or it hides (0) and the work area is the whole screen: 72 is a
    taskbar no Windows 11 draws (https://learn.microsoft.com/dotnet/api/system.windows.forms.screen.workingarea)."""
    p = generate_profile(42, pin={"screen.taskbar_px": 0})
    assert p.screen.taskbar_px == 0
    assert p.screen.avail_height == p.screen.height - 0


def test_the_work_area_is_not_a_pin():
    """The engine derives the available rectangle from the width, the height and the taskbar, and no pref reads
    `screen.avail_*`, so pinning one would move a label and nothing a page can read."""
    with pytest.raises(ValueError, match="no pref reads this field"):
        generate_profile(42, pin={"screen.avail_height": 1000})


def test_availheight_matches_the_taskbar_with_no_pin_at_all():
    for seed in (0, 42, 999, 45061):
        s = generate_profile(seed).screen
        # The taskbar is `taskbar_px` CSS pixels and the height is in device pixels: the taskbar at the scale, rounded half
        # up, as the engine is given it (`prefs.py`: zoom.stealth.screen.avail_device_height, `StealthPrefList.yaml`).
        assert s.avail_height == s.height - s.taskbar_device


# ── the name, not just the class ────────────────────────────────────────────

def test_the_reported_gpu_name_and_vendor_are_the_ones_the_page_receives():
    """The question "which GPU does this profile have" has one answer: `p.gpu.renderer` is what a consumer shows a
    user, and a user who reads one name and sees another on a test page concludes the product does not work."""
    disagreements = []
    for seed in range(200):
        p = generate_profile(seed)
        prefs = translate_profile_to_prefs(p, timezone=ZONE)
        if (p.gpu.renderer, p.gpu.vendor) != (prefs["zoom.stealth.webgl.renderer"], prefs["zoom.stealth.webgl.vendor"]):
            disagreements.append((seed, p.gpu.renderer, prefs["zoom.stealth.webgl.renderer"]))
    assert not disagreements, "%d seeds out of 200, the first %r" % (len(disagreements), disagreements[:1])


def test_the_vendor_and_the_renderer_come_out_of_one_persona():
    """The vendor is cross-checked against the renderer, so the two are one option of one table."""
    for seed in range(200):
        p = generate_profile(seed)
        assert _in_the_pool(p.gpu.renderer, p.gpu.vendor), (seed, p.gpu)


def test_an_explicit_pin_outranks_the_seed_s_persona():
    """The pin is the caller's will, and the emitted prefs are what decide what a page reads."""
    wanted = next(p for p in _gpu_pool() if p["renderer"] != generate_profile(42).gpu.renderer)
    p = generate_profile(42, pin={"gpu.renderer": wanted["renderer"]})
    prefs = translate_profile_to_prefs(p, timezone=ZONE)
    assert (p.gpu.renderer, prefs["zoom.stealth.webgl.renderer"], prefs["zoom.stealth.webgl.vendor"]) == (
        wanted["renderer"], wanted["renderer"], wanted["vendor"])


def test_a_renderer_the_pool_cannot_present_is_refused_not_relabelled():
    """A free string can never be honoured: the getParameter values, the shader precisions and the extension list
    travel with the name, so it is refused, and the message names the renderers that exist."""
    with pytest.raises(ValueError) as excinfo:
        generate_profile(42, pin={"gpu.renderer": "ANGLE (Nope, Not A Real Card)"})
    message = str(excinfo.value)
    assert "pin gpu.vendor, gpu.renderer together" in message
    assert all(p["renderer"] in message for p in _gpu_pool())


def test_the_label_and_the_page_agree_for_every_seed_pinned_or_not():
    """Whatever a caller pins, `Profile.gpu` and the emitted prefs name the same GPU: one decision read twice."""
    other = _gpu_pool()[-1]
    pins = [None,
            {"gpu.renderer": other["renderer"]},
            {"gpu.vendor": other["vendor"]},
            {"gpu.renderer": other["renderer"], "gpu.vendor": other["vendor"]}]
    disagreements = []
    for seed in range(60):
        for pin in pins:
            p = generate_profile(seed, pin=pin)
            prefs = translate_profile_to_prefs(p, timezone=ZONE)
            if (p.gpu.renderer, p.gpu.vendor) != (prefs["zoom.stealth.webgl.renderer"],
                                                  prefs["zoom.stealth.webgl.vendor"]):
                disagreements.append((seed, pin, p.gpu.renderer, prefs["zoom.stealth.webgl.renderer"]))
    assert not disagreements, "%d profile/page disagreements, first: %r" % (len(disagreements), disagreements[:1])
