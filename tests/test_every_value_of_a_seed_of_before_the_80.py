"""The 80, taken back: without what each of its changes added, every digest of `test_every_value_of_a_seed_is_held.py` is the
one of before it. The held digests and the helpers are there; these tests are a file of their own so that the suite, which
gives one file to one process, runs them beside the others."""
from __future__ import annotations

import pytest

import _every_value_of_a_seed as judge
from test_every_value_of_a_seed_is_held import (
    BEFORE_THE_C_DRIVE,
    BEFORE_THE_ENGINE_162,
    BEFORE_THE_HEVC_NO,
    BEFORE_THE_OPTICAL_NAMES,
    _held_before_the_ladder_went,
    _held_before_the_platform_authenticator,
    _held_before_the_speech_times,
    _with_the_coverage_ladder,
    _without_the_data_of_engine_162,
    _without_the_platform_authenticator,
    _without_the_speech_times,
)

# Every digest this file holds was taken before the core declared the report period of the mouse, and before F554 changed
# the two ends of the opening of the silent output.
pytestmark = [pytest.mark.unit,
              pytest.mark.usefixtures("before_the_report_period", "windows_versions_of_159", "stream_wait_of_before")]


@pytest.mark.parametrize("pins", judge.PINS)
def test_with_the_disk_sizes_of_before_every_digest_is_the_one_of_before(pins, monkeypatch, disk_of_before):
    """The sizes of the disk are the whole difference: with the table of before, every surface of every set has the digest
    `HELD` had, so no seed has another value of anything else."""
    _with_the_coverage_ladder(monkeypatch)
    got = judge.digests(judge.SEEDS, pins)
    assert got == judge.on_this_system({**_held_before_the_ladder_went(pins), **BEFORE_THE_C_DRIVE[pins]})


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_data_of_engine_162_every_digest_is_the_one_of_before(pins, monkeypatch, disk_of_before):
    """What reading Firefox 162.0.2 changed in the prefs is the whole difference: with it taken back, every surface of
    every set has the digest `HELD` had before. No other value of any seed moved."""
    _with_the_coverage_ladder(monkeypatch)
    _without_the_data_of_engine_162(monkeypatch)
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system(
        {**_held_before_the_ladder_went(pins), **BEFORE_THE_C_DRIVE[pins], **BEFORE_THE_ENGINE_162[pins]})


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_speech_times_every_digest_is_the_one_of_before(pins, monkeypatch, disk_of_before):
    """The fields and the prefs of F459 are the whole difference: without them, every surface of every set has the
    digest `HELD` had before. No other value of any seed moved."""
    _with_the_coverage_ladder(monkeypatch)
    _without_the_data_of_engine_162(monkeypatch)
    _without_the_speech_times(monkeypatch)
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system(_held_before_the_speech_times(pins))


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_platform_authenticator_every_digest_is_the_one_of_before(pins, monkeypatch, disk_of_before):
    """The fields and the prefs of F447 are the whole difference: without them, every surface of every set has the
    digest `HELD` had before. No other value of any seed moved."""
    _with_the_coverage_ladder(monkeypatch)
    _without_the_data_of_engine_162(monkeypatch)
    _without_the_platform_authenticator(monkeypatch)
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system(_held_before_the_platform_authenticator(pins))


@pytest.mark.parametrize("pins", judge.PINS)
def test_with_the_coverage_ladder_put_back_every_digest_is_the_one_of_before(pins, monkeypatch):
    """The pref and the profile field of the coverage ladder are the whole difference: with them put back, every surface
    of every set has the digest `HELD` had before. No other value of any seed moved."""
    _with_the_coverage_ladder(monkeypatch)
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system(_held_before_the_ladder_went(pins))


@pytest.mark.parametrize("pins", judge.PINS)
def test_without_the_named_instances_of_the_variable_fonts_every_digest_is_the_one_of_before(pins, monkeypatch):
    """F357 is the whole difference: with the manifest of before put back, the same for every seed, every surface of
    every set has the digest `HELD` had before."""
    _with_the_coverage_ladder(monkeypatch)
    real_prefs, real_values = judge._prefs, judge.values

    def prefs(profile, platform):
        return judge.prefs_with_the_manifest_of_before_the_optical_names(real_prefs(profile, platform))

    def values(seed, pins="no pin"):
        out = real_values(seed, pins)
        if "font.manifest" in out:
            out["font.manifest"] = judge.manifest_before_the_optical_names(out["font.manifest"])
        if "profile" in out:
            profile = dict(out["profile"])
            profile["font.manifest"] = judge.manifest_before_the_optical_names(profile["font.manifest"])
            out["profile"] = profile
        return out

    monkeypatch.setattr(judge, "_prefs", prefs)
    monkeypatch.setattr(judge, "values", values)
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system(
        {**_held_before_the_ladder_went(pins), **BEFORE_THE_OPTICAL_NAMES[pins]})


@pytest.mark.parametrize("pins", judge.PINS)
def test_with_hevc_put_back_every_digest_is_the_one_of_before(pins, monkeypatch):
    """HEVC is the whole difference: with the codec prefs saying it as they did (`judge.hevc_of_before`), every surface of
    every set has the digest `HELD` had before."""
    _with_the_coverage_ladder(monkeypatch)
    monkeypatch.setenv(judge.HEVC_AS_BEFORE, "1")
    assert judge.digests(judge.SEEDS, pins) == judge.on_this_system({**_held_before_the_ladder_went(pins), **BEFORE_THE_HEVC_NO[pins]})
