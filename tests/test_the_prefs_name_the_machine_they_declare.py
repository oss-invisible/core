"""F254: the prefs of `get_default_stealth_prefs` say which machine they are.

A server given those prefs and no session composed a session of its own, drawn
from a seed of its own: the screen it held a viewport to, the Windows version
and the network of the environment were another machine's than the one in the
prefs. The key beside the prefs names the seed, the pin and the viewport, so the
rest of the machine is composed from them (`persona_file.take_machine`).
"""
from __future__ import annotations

import json

import pytest

from invisible_core import config, persona_file
from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.profile import VOICES, VOICES_BY_LANGUAGE
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

SEEDS = (0, 2, 42, 970411, 2 ** 31 - 1)
VIEWPORT = {"width": 1280, "height": 720}
#: Two lists of one voice each, no language's: rows of the measured list.
ONE_VOICE, ANOTHER_VOICE = VOICES.split(",")[:2]


def prefs_of(seed, **kwargs):
    kwargs.setdefault("locale", "en-US")
    kwargs.setdefault("timezone", "America/New_York")
    return config.get_default_stealth_prefs(seed, **kwargs)


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("kwargs", [
    {}, {"viewport": VIEWPORT}, {"pin": {"screen.dpr": 1.5}},
    {"locale": "ru-RU", "timezone": "Asia/Tokyo", "virtual_display": True, "humanize": False},
    {"locale": "it-IT", "timezone": "Europe/Rome"},
    {"extra_prefs": {"zoom.stealth.fpp.hw_seed": 7, "zoom.stealth.screen.width": 1111}},
    {"udp_stun_servers": ["192.0.2.1:3478"]},
], ids=("seed", "viewport", "pin", "session", "italian", "extra", "stun"))
def test_the_key_names_the_machine_and_leaves_the_prefs_whole(seed, kwargs):
    prefs = prefs_of(seed, **kwargs)
    rest, machine = persona_file.take_machine(prefs)
    assert machine == (seed, kwargs.get("pin"), kwargs.get("viewport"))
    assert rest == {k: v for k, v in prefs.items() if k != persona_file.MACHINE_PREF}
    assert persona_file.MACHINE_PREF in prefs, "the caller's dict is not changed"


@pytest.mark.parametrize("language", sorted(set(VOICES_BY_LANGUAGE) | {"ru-RU", "de-DE"}))
def test_only_the_prefs_of_the_language_and_the_zone_change_with_them(language):
    for seed in range(40):
        profile = generate_profile(seed)
        one = translate_profile_to_prefs(profile, locale="en-US", timezone="America/New_York")
        other = translate_profile_to_prefs(profile, locale=language, timezone="Asia/Tokyo")
        assert {name for name in one if one[name] != other.get(name)} <= persona_file.SESSION_LOCALE_PREFS


@pytest.mark.parametrize("pin", [None, {"hardware.voices": ONE_VOICE}], ids=("language", "pin"))
def test_voices_that_are_neither_a_languages_nor_the_pins_are_refused(pin):
    prefs = prefs_of(42, pin=pin, locale="it-IT", timezone="Europe/Rome")
    assert persona_file.take_machine(prefs)[1][0] == 42
    prefs["zoom.stealth.voices.list"] = ANOTHER_VOICE
    with pytest.raises(persona_file.PersonaFileError, match="compose the prefs again"):
        persona_file.take_machine(prefs)


@pytest.mark.parametrize("change", [
    {"seed": 43}, {"viewport": {"width": 3000, "height": 1600}}, {"pin": {"screen.dpr": 2.0}},
], ids=("seed", "viewport", "pin"))
def test_a_key_that_is_not_the_machine_of_the_prefs_is_refused(change):
    prefs = prefs_of(42, viewport=VIEWPORT)
    prefs[persona_file.MACHINE_PREF] = json.dumps(dict(json.loads(prefs[persona_file.MACHINE_PREF]), **change))
    with pytest.raises(persona_file.PersonaFileError, match="compose the prefs again"):
        persona_file.take_machine(prefs)


@pytest.mark.parametrize("name", ["zoom.stealth.fpp.hw_seed", "zoom.stealth.screen.width"])
def test_a_machine_pref_changed_outside_extra_prefs_is_refused(name):
    prefs = prefs_of(42)
    prefs[name] += 1
    with pytest.raises(persona_file.PersonaFileError, match="compose the prefs again"):
        persona_file.take_machine(prefs)


@pytest.mark.parametrize("value", ["", "{}", "[1]", '{"override": [], "pin": {}, "seed": -1, "viewport": null}'])
def test_a_key_that_cannot_be_read_is_refused(value):
    prefs = prefs_of(42)
    prefs[persona_file.MACHINE_PREF] = value
    with pytest.raises(persona_file.PersonaFileError, match="compose the prefs again"):
        persona_file.take_machine(prefs)


def test_the_prefs_say_which_machine_they_are():
    prefs = prefs_of(42)
    assert "invisible.server.machine" in prefs
    assert json.loads(prefs["invisible.server.machine"])["seed"] == 42


def test_a_seeded_machine_with_no_key_is_refused():
    prefs = prefs_of(42)
    del prefs[persona_file.MACHINE_PREF]
    with pytest.raises(persona_file.PersonaFileError, match="compose the prefs again"):
        persona_file.take_machine(prefs)


def test_prefs_that_declare_no_machine_pass():
    prefs = {"browser.startup.page": 0}
    assert persona_file.take_machine(prefs) == (prefs, None)
