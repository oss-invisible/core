"""The voices a session declares are those of its language (B315).

A machine that browses in Italian has Italian voices, and an it-IT session that
declared only the five American ones contradicted itself in one
`speechSynthesis.getVoices()`. The rows are the voice tokens a Windows of each
language holds (`_windows_voices`, read from the installed images). The list of an
en-US Windows with Italian added (measured 2026-10-15 on retail Firefox 151),
which release 79 declared for Italian, stays a list a persona file may hold.
"""
from __future__ import annotations

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.profile import VOICES, voices_for
from invisible_core._windows_voices import ITALIAN_ADDED
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

PREF = "zoom.stealth.voices.list"


def _names(voices):
    return [v.split("|")[0].split(" - ")[0].replace("Microsoft ", "") for v in voices.split(",")]


def test_the_italian_set_is_the_measured_one_in_its_order():
    italian_added = ",".join(ITALIAN_ADDED)
    assert _names(italian_added) == [
        "David", "Mark", "Zira", "Cosimo", "Elsa", "David Desktop", "Zira Desktop", "Elsa Desktop"]
    rows = [v.split("|") for v in ITALIAN_ADDED]
    assert {r[2] for r in rows} == {"0"}, "Gecko's SAPI backend makes no voice the default"
    assert {r[3] for r in rows} == {"1"}
    assert {r[1] for r in rows} == {"en-US", "it-IT"}


ITALIAN = ["Cosimo", "Elsa", "Elsa Desktop", "Zira Desktop"]
ENGLISH = _names(VOICES)


@pytest.mark.parametrize("locale,expected", [
    ("it-IT", ITALIAN), ("it", ITALIAN), ("it-CH", ITALIAN),
    ("en-US", ENGLISH),
    ("en-GB", ["George", "Hazel", "Susan", "Hazel Desktop", "Zira Desktop"]),
    ("de-DE", ["Hedda", "Katja", "Stefan", "Hedda Desktop", "Zira Desktop"]),
    ("fr-FR", ["Hortense", "Julie", "Paul", "Hortense Desktop", "Zira Desktop"]),
])
def test_a_session_declares_the_voices_of_its_language(locale, expected):
    prefs = translate_profile_to_prefs(generate_profile(seed=42), locale=locale, timezone="America/New_York")
    assert _names(prefs[PREF]) == expected
    assert voices_for(locale) == prefs[PREF]


def test_an_explicit_pin_wins_over_the_language():
    pinned = "Microsoft Hedda - German (Germany)|de-DE|0|1"
    profile = generate_profile(seed=42, pin={"hardware.voices": pinned})
    assert translate_profile_to_prefs(profile, locale="it-IT", timezone="America/New_York")[PREF] == pinned


@pytest.mark.parametrize("locale", ["en-US", "it-IT", "ja-JP"])
def test_the_list_is_never_empty(locale):
    # The engine's declaration gate refuses an empty list rather than read the
    # operating system's voice registry.
    assert translate_profile_to_prefs(generate_profile(seed=7), locale=locale, timezone="America/New_York")[PREF]
