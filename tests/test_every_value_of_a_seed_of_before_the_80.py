"""The 80, taken back: without what each of its changes added, every digest of `test_every_value_of_a_seed_is_held.py` is the
one of before it. The held digests and the helpers are there; these tests are a file of their own so that the suite, which
gives one file to one process, runs them beside the others."""
from __future__ import annotations

import pytest

import _every_value_of_a_seed as judge
from test_every_value_of_a_seed_is_held import (
    BEFORE_THE_C_DRIVE,
    BEFORE_THE_ENGINE_162,
    _held_before_the_ladder_went,
    _held_before_the_platform_authenticator,
    _held_before_the_speech_times,
    _with_the_coverage_ladder,
    _without_the_data_of_engine_162,
    _without_the_platform_authenticator,
    _without_the_speech_times,
)

pytestmark = pytest.mark.unit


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
