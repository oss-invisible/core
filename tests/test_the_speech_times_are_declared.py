"""F459: while a context has a proxy of its own the engine answers `SpeechRecognition.available()` itself, because the
request Firefox sends for it to Mozilla's model hub would go on the road of the session. It answers after the time that
request takes: the seed declares the first time and sixteen later ones (`dom/media/webspeech/recognition/
StealthSpeechRoad.h`)."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs

FIRST = "zoom.stealth.speech.available_first_ms"
NEXT = "zoom.stealth.speech.available_ms"


def _times(seed, **pin):
    prefs = translate_profile_to_prefs(generate_profile(seed, pin=pin), timezone="America/New_York")
    return prefs[FIRST], prefs[NEXT]


def _source():
    return json.loads((Path(__file__).resolve().parents[1] / "scripts/tables/sources/speech-available-time.json")
                      .read_bytes())


def test_a_seed_declares_the_times_the_line_measured():
    """The first call between the smallest and the largest HEAD on a new connection measured (33 to 63 ms); the later
    ones are sixteen of the HEADs on an open connection, as often as the line took them:
    scripts/tables/speech_available_time.py. Known-bad: a first time of 0 and no later time, the answer in the same turn,
    which no request to another machine gives."""
    times = [_times(s) for s in range(2000)]
    assert {first for first, _ in times} == set(range(33, 64))
    later = [[int(ms) for ms in after.split(",")] for _, after in times]
    assert {len(each) for each in later} == {16}
    assert len({tuple(each) for each in later}) > 1900
    measured = Counter(round(ms) for ms in _source()["open_connection_ms"])
    drawn = Counter(ms for each in later for ms in each)
    assert set(drawn) <= set(measured)
    calls = sum(measured.values())
    for ms, count in measured.items():
        assert abs(drawn[ms] / sum(drawn.values()) - count / calls) < 0.01, ms


def test_a_pin_names_the_times():
    assert _times(42, **{"hardware.speech_available_first_ms": 900,
                         "hardware.speech_available_ms": [200, 1200]}) == (900, "200,1200")


def test_a_seed_takes_the_same_times_each_time():
    assert [_times(s) for s in range(64)] == [_times(s) for s in range(64)]
