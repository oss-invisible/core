"""Every field a pin can set reaches the browser, and every field declared as read by no pref reaches none.

The class of defect [B206] belongs to: a field the core declares that something downstream silently overrides or
never reads. A pin of such a field sets a label on the Profile and nothing a page sees. The declarations say which
fields a pref reads (`pref=` in `_fpforge.declare`), and the pin keys come from them, so the gate checks the
declarations themselves, both ways, by executing: it changes each field and diffs the prefs the browser is
launched with.
"""
from __future__ import annotations

import dataclasses
import sys

import pytest

from invisible_core._fpforge import generate_profile as a_machine  # the package's, which judges a pin
from invisible_core._fpforge.generate import REGISTRY, TABLES, generate_profile, pin_keys
from invisible_core._fpforge.profile import BRANDING_SETS, COVERAGE_LADDERS, SYSTEM_TEXT_QUALITIES
from invisible_core._webgl_personas import gfx_device_for
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

SEED = 1561645783
ZONE = "America/New_York"

#: Fields read by no pref that this gate does not change on the Profile: the seed is the input, and the browsing
#: history is read by the cookie pre-seed, which is not a pref.
NOT_CHANGED = {"seed", "browsing_history"}


#: A value of the domain of a field whose domain is a format and not a list, for a field that its own value with "-X"
#: after it is not in the domain of.
MATCHING = {
    "hardware.voices": ("X Voice|en-US|0|1",),
    "font.ui_size": ("13",),
}


def _current(profile, key):
    group, _, name = key.rpartition(".")
    return getattr(getattr(profile, group), name) if group else getattr(profile, name)


def _another_option(key, profile):
    """Another value this field takes in its table, for the values its parents have in `profile`."""
    f = REGISTRY.field(key)
    drawn = REGISTRY.field(f.declared.parents[0]) if f.declared.kind == "part" else f
    rows = TABLES[drawn.declared.table].rows([_current(profile, p) for p in drawn.declared.parents])
    current = _current(profile, key)
    values = [o.value[f.name] if f.declared.kind == "part" else o.value for o in rows]
    return next(v for v in values if v != current)


def _status(profile, device):
    return gfx_device_for(profile.gpu.renderer, device)["feature_status"]


def _seed_for(key):
    """SEED, or for the device a seed whose bucket holds devices that official Firefox does not treat alike: in the
    other buckets every device has the same blocklist outcomes, which are what the browser is told of it."""
    if key != "gpu.device":
        return SEED
    for seed in range(1000):
        profile = generate_profile(seed)
        rows = TABLES["gpu_devices"].rows([profile.gpu.renderer])
        if len({_status(profile, o.value) for o in rows}) > 1:
            return seed
    raise AssertionError("no bucket holds devices with different blocklist outcomes")


def _perturb(key, profile):
    """A different value for this field that its pin accepts."""
    value = _current(profile, key)
    if key == "gpu.device":
        rows = TABLES["gpu_devices"].rows([profile.gpu.renderer])
        return next(o.value for o in rows if _status(profile, o.value) != _status(profile, value))
    if REGISTRY.field(key).declared.kind == "part":
        return _another_option(key, profile)
    if key == "branding":
        return next(b for b in BRANDING_SETS if b != value)
    if key == "font.cleartype_gamma":
        return next(g for g, c in sorted(COVERAGE_LADDERS) if c == profile.font.cleartype_contrast and g != value)
    if key == "font.cleartype_contrast":
        return next(c for g, c in sorted(COVERAGE_LADDERS) if g == profile.font.cleartype_gamma and c != value)
    if key == "font.system_text_quality":
        return next(q for q in SYSTEM_TEXT_QUALITIES if q != value)
    declared = REGISTRY.field(key).declared.domain
    if declared.kind == "one_of":
        return next(v for v in declared.values if v != value)
    if declared.kind == "matching":
        return next(v for v in (value + "-X", *MATCHING.get(key, ())) if v != value and declared.holds(v))
    if isinstance(value, int) and not isinstance(value, bool):
        return next(v for v in (value + 7, value - 7, declared.lo, declared.hi) if v != value and declared.holds(v))
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 7
    if isinstance(value, float):
        return round(value + 0.25, 4)
    if isinstance(value, str):
        return (value + "-X") if value else "X"
    if isinstance(value, tuple):
        return tuple(list(value)[1:] + list(value)[:1])
    raise AssertionError("no perturbation for %s" % key)


def _moved(base, other):
    return sorted(k for k in set(base) | set(other) if base.get(k) != other.get(k))


@pytest.mark.parametrize("key", pin_keys())
def test_every_pinnable_field_reaches_the_browser(key, monkeypatch):
    seed = _seed_for(key)
    profile = generate_profile(seed)
    after = _perturb(key, profile)
    assert after != _current(profile, key), "the probe failed to change %s" % key
    # A pin has to reach the browser on each of the two builds, or be refused. One field is read by one only:
    # font.alpha_ladder is the FreeType ladder of src/invisible_core/prefs/fonts.py:37 (on="linux"), and on Windows that
    # pref is the fixed identity of fonts.py:39 (on="win32"), where DirectWrite draws as retail does.
    for platform in ("linux", "win32"):
        monkeypatch.setattr(sys, "platform", platform)
        if key == "font.alpha_ladder" and platform == "win32":
            with pytest.raises(ValueError, match="only the linux engine reads it"):
                a_machine(seed, pin={key: after})
            continue
        moved = _moved(translate_profile_to_prefs(profile, timezone=ZONE),
                       translate_profile_to_prefs(generate_profile(seed, pin={key: after}), timezone=ZONE))
        assert moved, ("pin %r changes nothing the browser is told on %s: declare the field pref=False, which takes it "
                       "out of the pin keys, or make a pref read it" % (key, platform))


@pytest.mark.parametrize("key", sorted(f.key for f in REGISTRY.fields
                                       if not f.declared.pref and f.key not in NOT_CHANGED))
def test_every_field_declared_as_read_by_no_pref_reaches_none(key):
    profile = generate_profile(SEED)
    group, _, name = key.rpartition(".")
    value = _current(profile, key)
    if key in REGISTRY.parts:  # a record: another option of its table, whole, with the parts left as they are
        f = REGISTRY.field(key)
        rows = TABLES[f.declared.table].rows([_current(profile, p) for p in f.declared.parents])
        other = type(value)(**next(o.value for o in rows if o.value != dataclasses.asdict(value)))
    else:
        other = ("X" + value) if isinstance(value, str) else value + 7
    if group:
        changed = dataclasses.replace(profile, **{group: dataclasses.replace(getattr(profile, group), **{name: other})})
    else:  # a field of the Profile itself, such as `windows_version`: it has no group to replace into
        changed = dataclasses.replace(profile, **{name: other})
    moved = _moved(translate_profile_to_prefs(profile, timezone=ZONE),
                   translate_profile_to_prefs(changed, timezone=ZONE))
    assert not moved, "%s is declared pref=False and moved %s: declare it pref=True, which makes it pinnable" % (
        key, moved)


def test_msaa_is_the_same_on_both_builds(monkeypatch):
    """The two builds emit the same sample count, and it does not vary: the judge is retail Windows."""
    seen = {}
    for platform in ("win32", "linux"):
        monkeypatch.setattr(sys, "platform", platform)
        seen[platform] = [
            translate_profile_to_prefs(generate_profile(seed), timezone=ZONE)["webgl.msaa-samples"]
            for seed in (0, 7, 42, 1000, 1561645783, 555, 99, 12345)
        ]
    assert seen["win32"] == seen["linux"], seen
    assert set(seen["win32"]) == {4}, sorted(set(seen["win32"]))


def test_msaa_force_follows_the_emitted_count(monkeypatch):
    """The force flag is derived from the count, so it cannot contradict it."""
    for platform in ("win32", "linux"):
        monkeypatch.setattr(sys, "platform", platform)
        prefs = translate_profile_to_prefs(generate_profile(42), timezone=ZONE)
        assert prefs["webgl.msaa-force"] is (prefs["webgl.msaa-samples"] > 0)


def test_msaa_samples_is_not_offered_as_a_pin():
    """A key that cannot be honoured refuses, rather than looking like it worked."""
    with pytest.raises(ValueError, match="webgl.msaa_samples"):
        generate_profile(42, pin={"webgl.msaa_samples": 8})
