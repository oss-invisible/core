"""The changes of the releases before the 80, taken back: without each, the digests of `test_every_value_of_a_seed_is_held.py`
are the ones of before it. The held digests and the helpers are there; these tests are a file of their own so that the
suite, which gives one file to one process, runs them beside the others."""
from __future__ import annotations

import pytest

import _every_value_of_a_seed as judge
from test_every_value_of_a_seed_is_held import (
    BEFORE_THE_FINALE,
    BEFORE_THE_FOUR_FIELDS,
    BEFORE_THE_GPU_PREF,
    BEFORE_THE_NOISE_OF_ANY_SEED,
    BEFORE_THE_ONE_BUILD_PREFS,
    BEFORE_THE_WINDOWS_BUILD_PREFS,
    DISK_FIELDS,
    FOUR_FIELDS,
    _held_before_the_platform_authenticator,
    _with_the_coverage_ladder,
    _without_the_data_of_engine_162,
    _without_the_platform_authenticator,
)

# Every digest this file holds was taken before the core declared the report period of the mouse, and before F554 changed
# the two ends of the opening of the silent output.
pytestmark = [pytest.mark.unit,
              pytest.mark.usefixtures("before_the_report_period", "windows_versions_of_159", "stream_wait_of_before")]


@pytest.mark.parametrize("pins", judge.PINS)
def test_the_prefs_of_a_set_are_the_ones_of_before_the_gpu_pref_but_for_its_name(pins, monkeypatch):
    """The three prefs `zoom.stealth.webgl.renderer`, `.vendor` and `.int_params` became ONE, `zoom.stealth.webgl.persona`. With the one put back as the
    three, and the generic-family table and font manifest of before put back, without the prefs added since, the prefs of every seed of the gate are the bytes of before: no seed gives a page another GPU,
    and no other pref moved."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    monkeypatch.setenv(judge.HEVC_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_data_of_engine_162(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real = judge.with_the_ladder_of_before(judge._prefs)

    def as_before(profile, platform):
        return judge.with_the_fonts_of_before(judge.prefs_of_before(judge.without_the_windows_build_prefs(
            judge.prefs_before_the_finale(real(profile, platform)))))

    monkeypatch.setattr(judge, "_prefs", as_before)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system(BEFORE_THE_GPU_PREF[pins])
    assert {surface: got[surface] for surface in held} == held


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_prefs_of_one_build_the_prefs_are_the_ones_of_before(pins, monkeypatch):
    """F374 and its class add prefs with one value for every seed: without them the prefs of every seed of the gate are the bytes of before,
    so no seed became another machine."""
    _with_the_coverage_ladder(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    _without_the_data_of_engine_162(monkeypatch)
    real = judge._prefs
    monkeypatch.setenv(judge.HEVC_AS_BEFORE, "1")

    def as_before(profile, platform):
        return judge.without_the_one_build_prefs(judge.prefs_with_the_manifest_of_before_the_optical_names(real(profile, platform)))

    monkeypatch.setattr(judge, "_prefs", as_before)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system(BEFORE_THE_ONE_BUILD_PREFS[pins])
    assert {surface: got[surface] for surface in held} == held


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_prefs_of_the_windows_build_the_prefs_are_the_ones_of_before(pins, monkeypatch, disk_of_before):
    """F127, F128 and F176 add prefs with one value for every seed: without them the prefs of every seed of the gate are the bytes of before, so
    no seed became another machine. The two codec prefs are put back as of before F136 too (`judge.av1_of_before`): its
    commit (6ee54375) took the digests of `HELD` again and not these."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    monkeypatch.setenv(judge.HEVC_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_data_of_engine_162(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real = judge.with_the_ladder_of_before(judge._prefs)

    def as_before(profile, platform):
        return judge.without_the_windows_build_prefs(judge.av1_of_before(judge.prefs_before_the_finale(real(profile, platform))))

    monkeypatch.setattr(judge, "_prefs", as_before)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system(BEFORE_THE_WINDOWS_BUILD_PREFS[pins])
    assert {surface: got[surface] for surface in held} == held


@pytest.mark.parametrize("pins", list(BEFORE_THE_FOUR_FIELDS))
def test_the_profile_of_a_set_with_a_pin_is_the_one_of_before_the_four_accessibility_fields_but_for_their_names(pins, monkeypatch):
    """The `profile` surface of a set with a pin is every field of the profile of each seed. With the four accessibility fields folded back into the
    one flag they were (all four are the same value for every seed of the gate, which this asserts), the digest is the one of K5: only those
    keys moved, no seed has another value of any other field. The generic-family table and the font manifest of before are put back the same way."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    monkeypatch.setenv(judge.HEVC_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real = judge.values

    def as_before(seed, pins="no pin"):
        out = real(seed, pins)
        profile = dict(out["profile"])
        flags = {profile.pop(name) for name in FOUR_FIELDS}
        assert len(flags) == 1, (seed, flags)
        profile["hardware.accessibility_overrides"] = flags.pop()
        profile["hardware.generics"] = judge.GENERICS
        profile["font.manifest"] = judge.MANIFEST_BEFORE
        for name in DISK_FIELDS:
            del profile[name]
        profile["desktop.srgb_output"] = True  # the field went with the pref it wrote; every seed had True
        profile["audio.output_latency_ms"] = judge.LATENCY_BEFORE_ITS_DRAW
        del profile["audio.start_delay_min_ms"], profile["audio.start_delay_max_ms"]
        return dict(out, profile=profile)

    monkeypatch.setattr(judge, "values", as_before)
    assert judge.digests(judge.SEEDS, pins)["profile"] == BEFORE_THE_FOUR_FIELDS[pins]


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_last_changes_of_the_78_every_digest_is_the_one_of_before(pins, monkeypatch, disk_of_before):
    """With the changes `prefs_before_the_finale` names taken back, every surface of every set has the digest `HELD`
    had before them: they are the whole difference, and each is one value for every seed or a formula of the panel and
    the scale."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    monkeypatch.setenv(judge.HEVC_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_data_of_engine_162(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real_prefs, real_values = judge.with_the_ladder_of_before(judge._prefs), judge.values

    def prefs(profile, platform):
        return judge.prefs_before_the_finale(real_prefs(profile, platform))

    def values(seed, pins="no pin"):
        out = real_values(seed, pins)
        if "font.manifest" in out:
            out["font.manifest"] = judge.manifest_before_the_finale(out["font.manifest"])
        if "profile" in out:
            profile = dict(out["profile"])
            profile["font.manifest"] = judge.manifest_before_the_finale(profile["font.manifest"])
            out["profile"] = profile
        return out

    monkeypatch.setattr(judge, "_prefs", prefs)
    monkeypatch.setattr(judge, "values", values)
    got = judge.digests(judge.SEEDS, pins)
    held = judge.on_this_system({**_held_before_the_platform_authenticator(pins), **BEFORE_THE_NOISE_OF_ANY_SEED[pins],
                                 **BEFORE_THE_FINALE[pins]})
    assert got == held


@pytest.mark.parametrize("pins", judge.PINS)
def test_with_the_noise_seed_of_eight_put_back_every_digest_is_the_one_of_before(pins, monkeypatch, disk_of_before):
    """The render-noise seed is the whole difference: with the one of eight each seed had put back, every surface of every
    set has the digest `HELD` had before. The prefs and the profile of then had the manifest without the localized names."""
    monkeypatch.setenv(judge.NOISE_AS_BEFORE, "1")
    monkeypatch.setenv(judge.HEVC_AS_BEFORE, "1")
    _with_the_coverage_ladder(monkeypatch)
    _without_the_data_of_engine_162(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    real_prefs, real_values = judge.with_the_ladder_of_before(judge._prefs), judge.values

    def prefs(profile, platform):
        return judge.prefs_with_the_manifest_of_before_the_localized_names(
            judge.without_the_one_build_prefs(real_prefs(profile, platform)))

    def values(seed, pins="no pin"):
        out = real_values(seed, pins)
        if "profile" in out:
            profile = dict(out["profile"])
            profile["font.manifest"] = judge.manifest_before_the_localized_names(profile["font.manifest"])
            out["profile"] = profile
        return out

    monkeypatch.setattr(judge, "_prefs", prefs)
    monkeypatch.setattr(judge, "values", values)
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system(
        {**_held_before_the_platform_authenticator(pins), **BEFORE_THE_NOISE_OF_ANY_SEED[pins]})
