"""F447: `isUserVerifyingPlatformAuthenticatorAvailable()` was answered by webauthn.dll of the host, so it said what the
machine under the browser has, and `False` on every Linux. The seed declares it now; the engine asks the pref
`zoom.stealth.webauthn.platform_authenticator` before the host."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs

PREF = "zoom.stealth.webauthn.platform_authenticator"


@pytest.mark.parametrize("declared", [True, False])
def test_the_pref_of_the_platform_authenticator_is_the_declared_one(declared):
    profile = generate_profile(42, pin={"hardware.platform_authenticator": declared})
    assert translate_profile_to_prefs(profile, timezone="America/New_York")[PREF] == int(declared)


def test_the_seeds_declare_both():
    assert {translate_profile_to_prefs(generate_profile(s), timezone="America/New_York")[PREF] for s in range(64)} == {0, 1}


FIRST = "zoom.stealth.webauthn.uvpaa_first_ms"
NEXT = "zoom.stealth.webauthn.uvpaa_ms"


def _times(seed, declared):
    profile = generate_profile(seed, pin={"hardware.platform_authenticator": declared})
    prefs = translate_profile_to_prefs(profile, timezone="America/New_York")
    return prefs[FIRST], prefs[NEXT]


def test_a_machine_without_windows_hello_does_not_wait():
    """Retail on a machine without Windows Hello answers in a few milliseconds the first time and in less after; the
    engine adds nothing there."""
    assert {_times(s, False) for s in range(64)} == {(0, "")}


def _measured():
    """{time in whole ms: the calls after the first that took it}, of the two rounds of the source."""
    source = json.loads((Path(__file__).resolve().parents[1] / "scripts/tables/sources/uvpaa-time.json").read_bytes())
    return Counter(round(ms) for round_ in source["rounds"] for process in round_["next_ms"] for ms in process)


def test_a_machine_with_windows_hello_takes_the_times_the_pc_measured():
    """The first call between the smallest and the largest measured, without the once-per-boot one (6 to 73 ms); the
    later ones are sixteen of the measured times, as often as the PC took them, so they differ from one call to the next
    as there: scripts/tables/uvpaa_time.py. Known-bad: a time of 0, the answer in one millisecond that a page tells from
    Windows Hello, and one time for every later call, which no PC with Windows Hello has."""
    times = [_times(s, True) for s in range(2000)]
    assert {first for first, _ in times} == set(range(6, 74))
    later = [[int(ms) for ms in after.split(",")] for _, after in times]
    assert {len(each) for each in later} == {16}
    assert all(len(set(each)) > 1 for each in later)
    measured, drawn = _measured(), Counter(ms for each in later for ms in each)
    assert set(drawn) <= set(measured)
    calls = sum(measured.values())
    for ms, count in measured.items():
        assert abs(drawn[ms] / sum(drawn.values()) - count / calls) < 0.01, ms


def test_a_pin_names_the_times_the_later_calls_take_in_turn():
    profile = generate_profile(42, pin={"hardware.platform_authenticator": True, "hardware.uvpaa_ms": [200, 1200]})
    assert translate_profile_to_prefs(profile, timezone="America/New_York")[NEXT] == "200,1200"


def test_a_seed_takes_the_same_times_each_time():
    assert [_times(s, True) for s in range(64)] == [_times(s, True) for s in range(64)]
