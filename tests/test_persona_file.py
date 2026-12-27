"""The persona file: the values of its table change while the browser runs, every other value waits for the next start.

A profile directory holds `persona.json`, written at every launch with what the launch declared. While the browser runs the client
looks at it (`persona_file.PersonaWatcher`): a valid change of the zone, the languages of the pages, the language of Firefox, the
keyboard or the position reaches the browser at once, in one message (`Browser.applyPersonaLive`) and the existing position command;
a change of any other value (the seed, the pin) is not sent; a file that cannot be read or that describes a machine no real one is
leaves the previous values in force. A context whose caller wrote a value for it keeps that value.

No browser: the connection is a stand-in that records what is sent.
"""
from __future__ import annotations

import dataclasses
import json
import pathlib
import sys
import tempfile
import threading
from unittest import mock

import pytest

from invisible_core import generate_profile, translate_profile_to_prefs
from invisible_core._fpforge.generate import TABLES
from invisible_core._fpforge.profile import VOICES as _VOICES, VOICES_BY_LANGUAGE
from invisible_core import _webgl_personas
from invisible_core._webgl_personas import PERSONA_RECORD_KEYS, WEBGL_PERSONA_PREF, compose_webgl_persona, parse_webgl_persona
from invisible_core._invariants import _family_threads
from invisible_core._locale import SessionLocale
from invisible_core.juggler import instance as module
from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.instance import launch
from invisible_core.juggler.keyboard import KEYBOARD_LAYOUT_PREF, Keyboard
from invisible_core import persona_file as pf
from invisible_core.persona_file import (APPLY_PERSONA_LIVE, FIELDS, LIVE_FIELDS, LIVE_PREFS, MACHINE_FIELDS, MACHINE_PINS, PERSONA_PREF,
                                         PREF_FIELD, SET_GEOLOCATION, Gpu, LiveContext, LiveState, Location, PersonaFileError,
                                         PersonaWatcher, diff, follows, live_commands, live_prefs, machine_profile, parse_persona, persona_bytes, persona_pref,
                                         pin_of_profile, read_machine, take_persona, values_from_declaration, values_of_launch,
                                         write_persona)

pytestmark = pytest.mark.unit

SEED = 42
#: A machine whose own GPU is a card that decodes AV1 (8 threads).
CARD_SEED = 56
ROME = Location(41.9, 12.5, 4000.0)
VOICES = _VOICES


def _prefs(languages="it-IT", zone="Europe/Rome"):
    profile = generate_profile(SEED)
    return translate_profile_to_prefs(profile, locale=SessionLocale.of(languages), timezone=zone)


def _values(**changes):
    values = values_of_launch(_prefs(), seed=SEED, location=ROME._asdict())
    return dataclasses.replace(values, **changes) if changes else values


_MACHINE = generate_profile(SEED)


def _other(options, current):
    return next(o for o in sorted(options) if o != current)


#: A value of each machine field that is not the machine's own and that a real machine of this one's kind has.
OTHER = {
    "processors": _other(_family_threads(_MACHINE.hardware.cpu_family), _MACHINE.hardware.concurrency),
    "canvas_noise_seed": 1001,
    "media_devices_delay_ms": _other({o.value for o in TABLES["media_enumeration_ms"].rows([])}, _MACHINE.hardware.media_enumeration_ms),
    "storage_quota_mb": 5000,
    "reduced_motion": True,
    "reduced_transparency": True,
    "voices": _other(set(VOICES_BY_LANGUAGE.values()) | {_VOICES}, _prefs()["zoom.stealth.voices.list"]),
}


def _persona_gpu(persona):
    return Gpu(persona["renderer"], persona["vendor"], persona["prefs"][PERSONA_RECORD_KEYS[2]])


#: The GPUs of the pool that are not the machine's own, each as the file writes it.
OTHER_GPUS = [_persona_gpu(p) for p in _webgl_personas._gpu_pool()
              if (p["renderer"], p["vendor"]) != (_MACHINE.gpu.renderer, _MACHINE.gpu.vendor)]
#: What the browser declares its video decoder takes, which comes from the device behind the GPU.
VIDEO_DECODER_PREFS = ("zoom.stealth.media.decode_support", "zoom.stealth.media.decoding_info")


def _decoder(values):
    prefs = translate_profile_to_prefs(machine_profile(values), locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
    return tuple(prefs[name] for name in VIDEO_DECODER_PREFS)


#: The GPUs whose device at the next start decodes AV1 as the machine's own does.
SAME_DECODER_GPUS = [g for g in OTHER_GPUS if _decoder(dataclasses.replace(_values(), gpu=g)) == _decoder(_values())]
OTHER["gpu"] = SAME_DECODER_GPUS[0]


def _bytes(values):
    return (json.dumps(values.to_json()) + "\n").encode("utf-8")


# ── the five, one list ──────────────────────────────────────────────────────
def test_the_five_are_one_list_and_every_pref_of_the_message_belongs_to_one_of_them():
    """The name stays (core-07 cites it): the table has grown from five values to twelve, and it is still ONE table."""
    session = ("timezone", "languages", "firefox_language", "keyboard", "location")
    machine = ("processors", "canvas_noise_seed", "media_devices_delay_ms", "storage_quota_mb", "reduced_motion",
               "reduced_transparency", "voices", "gpu")
    assert LIVE_FIELDS == session + machine == tuple(FIELDS) and MACHINE_FIELDS == machine
    assert set(PREF_FIELD.values()) <= set(LIVE_FIELDS) and tuple(PREF_FIELD) == LIVE_PREFS
    assert set(live_prefs(_values())) == set(LIVE_PREFS)
    # what is not in the table is a constant of the machine: nothing of the GPU, the screen, the text, the theme, the fonts, the codecs or
    # the high-contrast settings can reach the message, and the audio has no seed of its own
    assert not {"seed", "pin", "screen", "scale", "text", "device"} & set(LIVE_FIELDS)
    # of the GPU, a page reads the renderer, the vendor and the integer limits and they change together; the device behind them and the
    # blocklist outcome of the graphics features hold from the next start (`elenco-vivi.md`)
    assert Gpu._fields == ("renderer", "vendor", "int_params") and not [k for spec in FIELDS.values() for k in spec.pins if "device" in k]
    assert not [p for p in LIVE_PREFS if "audio" in p or "screen" in p or "font" in p or "webgpu" in p or "feature_status" in p
                or "webgl" in p and p != WEBGL_PERSONA_PREF or p in ("ui.invertedColors", "ui.useAccessibilityTheme")]
    # the engine's closed list (`interfaccia.md`, `PersonaLive.js`): exactly these thirteen names, written once more where the engine reads them
    assert set(LIVE_PREFS) == {
        "juggler.timezone.override", "juggler.locale.override", "juggler.locale.regional", "intl.locale.requested", "intl.accept_languages",
        "zoom.stealth.hw_concurrency", "zoom.stealth.fpp.hw_seed", "zoom.stealth.media.enumeration_ms", "zoom.stealth.storage.disk_capacity_kib",
        "ui.prefersReducedMotion", "ui.prefersReducedTransparency", "zoom.stealth.voices.list", "zoom.stealth.webgl.persona"}
    assert MACHINE_PINS == {"hardware.concurrency", "webgl.render_noise_seed", "hardware.media_enumeration_ms",
                            "hardware.storage_quota_mb", "hardware.voices", "hardware.reduced_motion", "hardware.reduced_transparency",
                            "gpu.renderer", "gpu.vendor"}


def test_the_prefs_marked_live_are_the_ones_decided_one_by_one():
    """The mark is on the node that computes the pref. The list is the owner's (20/12), no name more and none less."""
    from invisible_core.prefs import NODES
    assert {node.name: node.live for node in NODES if getattr(node, "live", "")} == {
        "juggler.timezone.override": "timezone",
        "juggler.locale.override": "languages",
        "juggler.locale.regional": "languages",
        "intl.accept_languages": "languages",
        "intl.locale.requested": "firefox_language",
        "zoom.stealth.hw_concurrency": "processors",
        "zoom.stealth.fpp.hw_seed": "canvas_noise_seed",
        "zoom.stealth.media.enumeration_ms": "media_devices_delay_ms",
        "zoom.stealth.storage.disk_capacity_kib": "storage_quota_mb",
        "ui.prefersReducedMotion": "reduced_motion",
        "ui.prefersReducedTransparency": "reduced_transparency",
        "zoom.stealth.voices.list": "voices",
        "zoom.stealth.webgl.persona": "gpu",
    }


def test_the_file_a_launch_writes_holds_every_declared_value(tmp_path):
    values = _values()
    path = write_persona(tmp_path, values)
    assert path.name == "persona.json" and path.parent == tmp_path
    doc = json.loads(path.read_bytes())
    # the voices are written only when they were: the file of a launch that pinned none has none
    assert set(doc) == {"format", "seed", "pin"} | set(LIVE_FIELDS) - {"voices"} and doc["format"] == 1
    assert doc["seed"] == SEED and doc["timezone"] == "Europe/Rome"
    assert doc["languages"] == ["it-IT", "it", "en-US", "en"] and doc["keyboard"] == "0410:00000410"
    assert doc["location"] == ROME._asdict()
    machine = generate_profile(SEED)
    assert doc["processors"] == machine.hardware.concurrency and doc["canvas_noise_seed"] == machine.webgl.render_noise_seed
    assert doc["media_devices_delay_ms"] == machine.hardware.media_enumeration_ms
    assert doc["storage_quota_mb"] == machine.hardware.storage_quota_mb
    assert doc["reduced_motion"] is False and doc["reduced_transparency"] is False
    assert doc["gpu"] == {"renderer": machine.gpu.renderer, "vendor": machine.gpu.vendor,
                          "int_params": parse_webgl_persona(_prefs()[WEBGL_PERSONA_PREF])["int_params"]}
    assert parse_persona(path.read_bytes()) == values
    assert b"\r" not in path.read_bytes() and not list(tmp_path.glob("*.tmp"))


def test_the_pin_of_the_file_never_holds_what_has_a_field_of_its_own_and_the_voices_are_written_only_when_pinned():
    pin = {"dark_theme": True, "hardware.concurrency": 8, "hardware.voices": VOICES}
    values = values_of_launch(_prefs(), seed=SEED, pin=pin)
    assert values.pin == {"dark_theme": True} and values.voices == _prefs()["zoom.stealth.voices.list"]
    assert values_of_launch(_prefs(), seed=SEED, pin={"dark_theme": True}).voices is None
    with pytest.raises(PersonaFileError, match="own fields"):
        parse_persona(json.dumps(dict(_values().to_json(), pin={"hardware.concurrency": 8})).encode())


#: The options of a launch that change what the file writes: the caller's pin of the machine (`pin` of the launchers) and of the devices
#: (real devices declare no media time: 0, which is no pin of the next start).
LAUNCH_OPTIONS = [
    {},
    {"hardware.fake_media_devices": False},
    {"hardware.reduced_motion": True, "hardware.reduced_transparency": True},
    {"hardware.storage_quota_mb": 5000},
    {"hardware.voices": _VOICES},
    {"dark_theme": True},
]


def _launched(seed, pin):
    prefs = translate_profile_to_prefs(generate_profile(seed, pin=pin or None), locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
    return values_of_launch(prefs, seed=seed, pin=pin, location=ROME._asdict())


def test_what_a_launch_writes_is_read_back_as_the_same_values_for_many_seeds(tmp_path):
    for seed in range(1, 241):
        values = _launched(seed, {})
        path = write_persona(tmp_path, values)
        assert parse_persona(path.read_bytes()) == values, seed
        machine = read_machine(tmp_path)
        assert machine.machine_pin() == values.machine_pin() and machine.seed == seed, seed


@pytest.mark.parametrize("pin", LAUNCH_OPTIONS, ids=lambda pin: ",".join(sorted(pin)) or "no pin")
def test_what_a_launch_writes_is_read_back_as_the_same_values_for_each_option_of_the_launch(tmp_path, pin):
    for seed in (3, 42, 101, 777, 2024):
        values = _launched(seed, pin)
        path = write_persona(tmp_path, values)
        assert parse_persona(path.read_bytes()) == values, (seed, pin)
        # and the next start makes the machine the launch had: the pin that file gives makes the same prefs
        again = pin_of_profile(tmp_path, None, seed=seed)
        prefs = translate_profile_to_prefs(generate_profile(seed, pin=again), locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
        assert values_of_launch(prefs, seed=seed, pin=pin, location=ROME._asdict()) == values, (seed, pin)


@pytest.mark.parametrize("platform", ["win32", "linux"])
@pytest.mark.parametrize("pin", LAUNCH_OPTIONS, ids=lambda pin: ",".join(sorted(pin)) or "no pin")
def test_a_normal_launch_writes_the_file_on_windows_and_on_linux_and_the_reader_takes_it_back(tmp_path, capsys, platform, pin):
    """What a launch writes is read again, on both systems: the prefs a launch composes (the platform the engine runs on changes some of them)
    always declare a machine the reader accepts, so ``values_from_declaration`` gives values (never None: a silent refusal of a legitimate
    composition would switch the file off with no round of tests noticing) and the file written from them is read as the same values."""
    for seed in (3, 42, 101, 777, 2024):
        with mock.patch.object(sys, "platform", platform):
            prefs = translate_profile_to_prefs(generate_profile(seed, pin=pin or None), locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
        persona = values_from_declaration(prefs, {"seed": seed, "pin": pin, "location": ROME._asdict()}, seed=seed)
        assert persona is not None, (platform, seed, pin)
        assert parse_persona(write_persona(tmp_path, persona).read_bytes()) == persona, (platform, seed, pin)
        assert read_machine(tmp_path).seed == seed, (platform, seed, pin)
    assert "no persona file is written" not in capsys.readouterr().err


def test_a_launch_with_real_devices_writes_the_media_time_it_has_and_not_a_missing_one(tmp_path):
    values = _launched(7, {"hardware.fake_media_devices": False})
    assert values.media_devices_delay_ms == 0 and json.loads(write_persona(tmp_path, values).read_bytes())["media_devices_delay_ms"] == 0
    assert parse_persona(write_persona(tmp_path, values).read_bytes()) == values


def test_a_profile_with_real_devices_starts_twice_and_the_file_it_writes_the_second_time_is_the_first_one(tmp_path):
    """The media time 0 of a launch with real devices says "no time declared": it is not a pin of the next start (0 is no time of the table of the
    first enumeration), so the machine the file stands for is made again and written again as it was."""
    pin = {"hardware.fake_media_devices": False}
    first = _launched(7, pin)
    assert first.media_devices_delay_ms == 0
    written = write_persona(tmp_path, first).read_bytes()
    again = pin_of_profile(tmp_path, None, seed=7)
    assert "hardware.media_enumeration_ms" not in again and again["hardware.fake_media_devices"] is False
    prefs = translate_profile_to_prefs(generate_profile(7, pin=again), locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
    second = values_of_launch(prefs, seed=7, pin=pin, location=ROME._asdict())
    assert second == first and write_persona(tmp_path, second).read_bytes() == written
    # the machine bears a change of another value while it runs, and the media time stays what it is
    change = diff(first, dataclasses.replace(first, processors=_other(_family_threads(generate_profile(7, pin=again).hardware.cpu_family),
                                                                      first.processors)))
    assert change.fields == ("processors",) and "zoom.stealth.media.enumeration_ms" not in change.prefs
    assert change.values.media_devices_delay_ms == 0


def test_a_launch_that_pins_the_media_time_0_beside_the_fake_devices_writes_a_file_the_reader_refuses(tmp_path):
    """The pin that this option of the launch was (`hardware.media_enumeration_ms` 0, kept with the fake devices) is no machine: 0 is the time
    of real devices, so the file says 0 and the reader refuses the pair instead of reading it back as a pin outside the table."""
    values = _launched(7, {"hardware.media_enumeration_ms": 0})
    assert values.media_devices_delay_ms == 0 and "hardware.fake_media_devices" not in values.pin
    with pytest.raises(PersonaFileError, match="declares real devices"):
        parse_persona(write_persona(tmp_path, values).read_bytes())


def test_a_media_time_that_does_not_fit_the_devices_the_pin_keeps_is_a_machine_no_one_has_and_is_refused(tmp_path):
    real = {"hardware.fake_media_devices": False}
    times = sorted({o.value for o in TABLES["media_enumeration_ms"].rows([])})
    # 0 with the fake devices (the pin does not name real ones), by the file and by a change while the browser runs
    fake_zero = dict(_values().to_json(), media_devices_delay_ms=0)
    with pytest.raises(PersonaFileError, match="declares real devices.*keeps the fake ones"):
        parse_persona(json.dumps(fake_zero).encode())
    with pytest.raises(PersonaFileError, match="declares real devices"):
        read_machine(_with_file(tmp_path / "a", fake_zero))
    # a time of the table with real devices
    real_timed = dict(_launched(7, real).to_json(), media_devices_delay_ms=times[0])
    with pytest.raises(PersonaFileError, match="time of the fake devices.*real ones"):
        parse_persona(json.dumps(real_timed).encode())
    with pytest.raises(PersonaFileError, match="time of the fake devices"):
        read_machine(_with_file(tmp_path / "b", real_timed))
    # a change while the browser runs towards either of them is refused and says the same, and the machine that runs is not changed
    fake, devices = _values(), _launched(7, real)
    with pytest.raises(PersonaFileError, match="declares real devices"):
        diff(fake, dataclasses.replace(fake, media_devices_delay_ms=0))
    with pytest.raises(PersonaFileError, match="time of the fake devices"):
        diff(devices, dataclasses.replace(devices, media_devices_delay_ms=times[0]))
    # the pair that fits is read, whichever way it was written
    assert parse_persona(json.dumps(devices.to_json()).encode()) == devices and parse_persona(json.dumps(fake.to_json()).encode()) == fake


#: A pref of the machine written by hand outside the domain of its field (the pin a launch declares beside it, when the field needs one).
HAND_WRITTEN_MACHINES = [
    ("zoom.stealth.hw_concurrency", 7, {}),
    ("zoom.stealth.hw_concurrency", "abc", {}),
    ("zoom.stealth.fpp.hw_seed", 0, {}),
    ("zoom.stealth.media.enumeration_ms", 0, {}),
    ("zoom.stealth.media.enumeration_ms", 12345, {}),
    ("zoom.stealth.storage.disk_capacity_kib", 9 * 10240, {}),
    ("zoom.stealth.voices.list", "no voices of a language", {"hardware.voices": VOICES}),
    ("zoom.stealth.webgl.persona", "renderer=a\nvendor=b\nint_params=c", {}),
]


@pytest.mark.parametrize("pref, value, pin", HAND_WRITTEN_MACHINES, ids=lambda x: x if isinstance(x, str) and "." in x else None)
def test_prefs_that_declare_a_machine_outside_its_domain_write_no_file_and_the_next_start_is_not_refused(tmp_path, capsys, pref, value, pin):
    """The file a launch writes is a file the reader accepts: prefs a caller wrote by hand (`extra_prefs` overwrites any pref) that declare a
    value outside the domain of its field write no file, the reason is said once, and the profile starts again with the machine of its seed."""
    prefs = dict(_prefs(), **{pref: value})
    persona = values_from_declaration(prefs, {"seed": SEED, "pin": pin, "location": None}, seed=SEED)
    assert persona is None
    assert len([line for line in capsys.readouterr().err.splitlines() if "no persona file is written" in line]) == 1
    assert not (tmp_path / "persona.json").exists() and pin_of_profile(tmp_path, None, seed=SEED) is None
    assert generate_profile(SEED) is not None
    # the same launch with its own values writes the file, and the reader takes it
    own = values_from_declaration(_prefs(), {"seed": SEED, "pin": {}, "location": None}, seed=SEED)
    assert own is not None and parse_persona(write_persona(tmp_path, own).read_bytes()) == own


def _with_file(directory, doc):
    directory.mkdir()
    (directory / "persona.json").write_bytes(json.dumps(doc).encode())
    return directory


def test_prefs_that_hold_no_machine_write_no_file_and_the_voices_a_file_did_not_write_are_not_a_change():
    prefs = {"intl.accept_languages": "it-IT, it", "juggler.timezone.override": "Europe/Rome", "intl.locale.requested": "it-IT"}
    assert values_from_declaration(prefs, None, seed=SEED) is None
    assert values_from_declaration(_prefs(), None, seed=SEED) is not None
    with pytest.raises(PersonaFileError, match="hold no"):
        values_of_launch(prefs, seed=SEED)
    pinned = _values(voices=OTHER["voices"])
    assert diff(pinned, dataclasses.replace(pinned, voices=None, timezone="Asia/Tokyo")).fields == ("timezone",)


# ── a change: the five and nothing else ─────────────────────────────────────
@pytest.mark.parametrize("field, value", [
    ("timezone", "Asia/Tokyo"),
    ("languages", ("ja", "en-US")),
    ("firefox_language", "ja"),
    ("keyboard", "0411:00000411"),
    ("location", Location(35.0, 139.0, 2000.0)),
] + [(name, OTHER[name]) for name in MACHINE_FIELDS])
def test_a_change_names_only_the_field_that_changed_and_sends_only_its_prefs(field, value):
    old = _values()
    change = diff(old, dataclasses.replace(old, **{field: value}))
    assert change.fields == (field,)
    assert set(change.prefs) == {name for name, owner in PREF_FIELD.items() if owner == field}
    assert set(change.prefs) <= set(LIVE_PREFS)
    for name, sent in change.prefs.items():       # typed as the pref is: a whole number, a 0/1 flag or a string, never a bare float
        assert type(sent) in (int, str), (name, sent)


@pytest.mark.parametrize("field", MACHINE_FIELDS)
def test_a_value_of_the_machine_that_changes_is_the_value_the_prefs_of_the_profile_it_makes_carry(field):
    """The prefs of the message are those a launch of the machine with that value would write (the machine is the pin)."""
    old = _values()
    new = dataclasses.replace(old, **{field: OTHER[field]})
    sent = diff(old, new).prefs
    fresh = translate_profile_to_prefs(generate_profile(SEED, pin=new.machine_pin()), locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
    assert sent and all(fresh[name] == value for name, value in sent.items())


def test_a_change_of_language_never_changes_the_voices_unless_the_file_wrote_them():
    old = _values()
    assert old.voices is None
    unwritten = diff(old, dataclasses.replace(old, languages=("de-DE", "de", "en-US", "en")))
    assert "zoom.stealth.voices.list" not in unwritten.prefs and unwritten.fields == ("languages",)
    pinned = dataclasses.replace(old, voices=OTHER["voices"])
    held = diff(pinned, dataclasses.replace(pinned, languages=("de-DE", "de", "en-US", "en")))
    assert "zoom.stealth.voices.list" not in held.prefs, "a change of language moved the voices the file wrote"
    written = diff(old, dataclasses.replace(old, voices=OTHER["voices"]))
    assert written.fields == ("voices",) and written.prefs == {"zoom.stealth.voices.list": OTHER["voices"]}


def test_the_noise_seed_is_one_pref_and_the_audio_has_none_of_its_own():
    change = diff(_values(), dataclasses.replace(_values(), canvas_noise_seed=OTHER["canvas_noise_seed"]))
    assert change.prefs == {"zoom.stealth.fpp.hw_seed": OTHER["canvas_noise_seed"]}


def test_a_processor_count_the_machine_s_family_does_not_have_is_refused_whole_and_the_family_is_named():
    old = _values()
    wrong = next(n for n in (2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 32) if n not in _family_threads(_MACHINE.hardware.cpu_family))
    with pytest.raises(PersonaFileError, match="family"):
        diff(old, dataclasses.replace(old, processors=wrong))
    with pytest.raises(PersonaFileError, match="even"):
        diff(old, dataclasses.replace(old, processors=7))


def test_a_fixed_value_that_was_edited_is_not_a_change_and_is_never_sent():
    old = _values()
    for edited in (dataclasses.replace(old, seed=7), dataclasses.replace(old, pin={"dark_theme": True})):
        change = diff(old, edited)
        assert not change and change.fields == () and dict(change.prefs) == {}
        assert live_commands(change, [LiveContext(None, frozenset(LIVE_FIELDS))]) == []
    both = diff(old, dataclasses.replace(old, seed=7, timezone="Asia/Tokyo"))
    assert both.fields == ("timezone",) and set(both.prefs) == {"juggler.timezone.override"}


def test_the_message_is_one_command_with_the_contexts_then_the_prefs_and_the_position_goes_by_its_own_command():
    old = _values()
    new = dataclasses.replace(old, timezone="Asia/Tokyo", languages=("ja", "en-US"), location=Location(35.0, 139.0, 2000.0),
                              keyboard="0411:00000411")
    follow = frozenset({"timezone", "languages", "location"})
    commands = live_commands(diff(old, new), [LiveContext(None, follow), LiveContext("c1", follow)])
    assert [name for name, _ in commands] == [APPLY_PERSONA_LIVE, SET_GEOLOCATION, SET_GEOLOCATION]
    apply_params = commands[0][1]
    assert apply_params["contexts"] == [{"timezoneId": "Asia/Tokyo", "locale": "ja, en-US"},
                                        {"browserContextId": "c1", "timezoneId": "Asia/Tokyo", "locale": "ja, en-US"}]
    assert set(apply_params["prefs"]) == {"intl.accept_languages", "juggler.locale.override", "juggler.locale.regional",
                                          "juggler.timezone.override"}
    assert "browserContextId" not in commands[1][1] and commands[2][1]["browserContextId"] == "c1"
    assert commands[1][1]["geolocation"] == {"latitude": 35.0, "longitude": 139.0, "accuracy": 2000.0}
    # the keyboard is the client's own: no command and no pref
    assert not any("keyboard" in json.dumps(params) for _, params in commands)


def test_a_context_that_has_a_value_of_its_own_is_not_touched():
    old = _values()
    own_zone = follows({"timezoneId": "America/New_York"})
    assert own_zone == {"languages", "location"}
    own_all = follows({"timezoneId": "America/New_York", "locale": "de-DE", "geolocation": {"latitude": 1.0, "longitude": 2.0, "accuracy": 3.0}})
    assert own_all == frozenset()
    # rule 2: a field the caller wrote is the caller's, also when it is the value the session has; only an absent field follows
    session_values = follows({"timezoneId": "Europe/Rome", "locale": "it-IT", "geolocation": ROME.as_override()})
    assert session_values == frozenset()
    assert follows({}) == {"timezone", "languages", "location"}
    new = dataclasses.replace(old, timezone="Asia/Tokyo", languages=("ja",), location=Location(35.0, 139.0, 2000.0))
    commands = live_commands(diff(old, new), [LiveContext("own", own_all), LiveContext("zone", own_zone)])
    sent_to = [params.get("browserContextId") for name, params in commands if name == SET_GEOLOCATION]
    assert sent_to == ["zone"]
    entries = commands[0][1]["contexts"]
    assert entries == [{"browserContextId": "zone", "locale": "ja"}]


def test_a_context_behind_a_proxy_of_its_own_follows_nothing_because_its_values_are_its_exit_s():
    assert follows({"proxy": {"server": "socks5://127.0.0.1:1"}}) == frozenset()


def test_a_field_the_caller_wrote_is_the_caller_s_even_when_it_is_the_value_of_the_session_and_a_field_it_did_not_write_follows():
    """Rule 2 (the persona file joined to the exit that moves): a field present in the options a context is born with was written by its
    caller and is its own, whatever its value; an absent one follows; a context with a proxy of its own follows nothing. The source of the
    rule: a value the caller wrote is the caller's."""
    assert follows({"timezoneId": "Europe/Rome"}) == {"languages", "location"}
    assert follows({"timezone_id": "Europe/Rome"}) == {"languages", "location"}
    assert follows({"locale": "it-IT"}) == {"timezone", "location"}
    assert follows({"geolocation": ROME.as_override()}) == {"timezone", "languages"}
    assert follows({}) == {"timezone", "languages", "location"}
    assert follows({"proxy": {"server": "socks5://127.0.0.1:1"}, "timezoneId": "Europe/Rome"}) == frozenset()



def test_a_file_with_no_position_leaves_the_position_of_the_exit():
    old = _values()
    exit_own = Location(48.8, 2.3, 3000.0)
    change = diff(old, dataclasses.replace(old, location=None), default_location=exit_own)
    assert change.fields == ("location",) and change.location == exit_own
    commands = live_commands(change, [LiveContext(None, frozenset({"location"}))])
    assert commands == [(SET_GEOLOCATION, {"geolocation": exit_own.as_override()})]
    # nothing declared by the exit: nothing to send
    assert live_commands(diff(old, dataclasses.replace(old, location=None)), [LiveContext(None, frozenset({"location"}))]) == []


# ── the file is refused as a whole ──────────────────────────────────────────
def _refused_texts():
    base = _values().to_json()
    wrong_threads = next(n for n in (2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 32)
                         if n not in _family_threads(_MACHINE.hardware.cpu_family))

    def with_(**kw):
        return json.dumps(dict(base, **kw)).encode()

    return {
        "garbage": b"{not json",
        "an array": b"[1]",
        "an unknown key": with_(colour="red"),
        "a missing key": json.dumps({k: v for k, v in base.items() if k != "keyboard"}).encode(),
        "a format that is not read": with_(format=3),
        "an odd number of processors": with_(processors=7),
        "a processor count of no family of the machine": with_(processors=wrong_threads),
        "processors that are not a number": with_(processors="eight"),
        "a quota over the cap of the group": with_(storage_quota_mb=_MACHINE.hardware.storage_quota_mb + 1),
        "a quota of nothing": with_(storage_quota_mb=0),
        "a render seed of 0, the engine's off-switch": with_(canvas_noise_seed=0),
        "a media time the table has no row for": with_(media_devices_delay_ms=7),
        "reduced motion that is not a flag": with_(reduced_motion="yes"),
        "voices of no language of the table": with_(voices="Nobody|xx|1|1"),
        "a value of the machine that a pin holds too": with_(pin={"hardware.concurrency": 8}),
        "a file without the values of the machine": json.dumps({k: v for k, v in base.items() if k != "processors"}).encode(),
        "a zone that is not IANA": with_(timezone="Mars/Olympus"),
        "a zone in capitals": with_(timezone="EUROPE/ROME"),
        "an empty list of languages": with_(languages=[]),
        "a language that is not a tag": with_(languages=["it IT"]),
        "a keyboard Windows does not have": with_(keyboard="0410:0000FFFF"),
        "a position out of the world": with_(location={"latitude": 91, "longitude": 0, "accuracy": 10}),
        "a position with an extra key": with_(location={"latitude": 1, "longitude": 0, "accuracy": 10, "altitude": 3}),
        "a seed out of range": with_(seed=2 ** 31),
        "an impossible machine": with_(pin={"codec.webm_encoder_enabled": False}),
    }


@pytest.mark.parametrize("what", sorted(_refused_texts()))
def test_parsing_refuses_each_of_them_on_its_own(what):
    with pytest.raises(PersonaFileError):
        parse_persona(_refused_texts()[what])


_DAVID = "Microsoft David - English (United States)|en-US"


@pytest.mark.parametrize("voices, why", [
    (_DAVID + "|1|1", "default voice"),
    (_DAVID + "|0|0", "not a local voice"),
    (_DAVID + "|0|1," + _DAVID.replace("David", "Zira") + "|1|1", "default voice"),
    ("", "empty list"),
], ids=["a default voice", "a voice that is not local", "a default voice among good ones", "an empty list"])
def test_voices_no_windows_retail_gives_are_refused_and_the_reason_is_said(voices, why):
    """The SAPI service of Firefox adds every voice local and sets no default (`dom/media/webspeech/synth/windows/SapiService.cpp:315-316`,
    `AddVoice(..., true, true)`; the voices of a retail 159.0 are `default` 0 and `localService` 1, `RetailCaptures` `notes/speech-voices.md`)."""
    text = json.dumps(dict(_values().to_json(), voices=voices)).encode()
    with pytest.raises(PersonaFileError, match=why):
        parse_persona(text)


@pytest.mark.parametrize("int_params, why", [
    (lambda ip: ",".join(p for p in ip.split(",") if not p.startswith("36183|")), "exactly one"),
    (lambda ip: ip.replace("36183|8", "36183|3").replace("36183|16", "36183|3").replace("36183|4", "36183|3"), "power of two"),
    (lambda ip: ip.replace("36183|8", "36183|64").replace("36183|16", "36183|64").replace("36183|4", "36183|64"), "power of two"),
    (lambda ip: ip.replace("36183|8", "36183|2").replace("36183|16", "36183|2").replace("36183|4", "36183|2"), "power of two"),
    (lambda ip: ip + ",36183|8", "exactly one"),
], ids=["no MAX_SAMPLES", "3 samples", "64 samples", "2 samples", "MAX_SAMPLES twice"])
def test_a_gpu_with_no_antialiasing_of_a_windows_gpu_is_refused_and_the_reason_is_said(int_params, why):
    """MAX_SAMPLES (`36183`) is a power of two from 4 to 32 on a Direct3D 11 device; the file names the GPU, so the file holds it.
    Source of the bounds: 32 is the ceiling of ANGLE on Direct3D 11 (`renderer11_utils.cpp:121-142` at the revision of `gfx/angle/moz.yaml`; the
    counts it proves are 1, 2, 4, ... up to 32). The set 4, 8, 16, 32 is a choice of the product. The GPUs of the pool
    declare 8 and 16; the retail measured only 8 (an Intel GPU, `oss-invisible/RetailCaptures` main); 4 and 32 are allowed and not measured."""
    gpu = dict(_values().to_json()["gpu"])
    gpu["int_params"] = int_params(gpu["int_params"])
    with pytest.raises(PersonaFileError, match=why):
        parse_persona(json.dumps(dict(_values().to_json(), gpu=gpu)).encode())


def test_every_gpu_of_the_pool_has_the_antialiasing_the_reader_accepts():
    for gpu in OTHER_GPUS:
        samples = dict(p.split("|") for p in gpu.int_params.split(","))["36183"]
        assert int(samples) in (4, 8, 16, 32), gpu.renderer


def test_the_machine_of_an_impossible_pin_is_refused_with_the_invariant_it_breaks():
    with pytest.raises(PersonaFileError, match="codecs"):
        parse_persona(json.dumps(dict(_values().to_json(), pin={"codec.webm_encoder_enabled": False})).encode())


@pytest.mark.parametrize("what", sorted(_refused_texts()))
def test_a_file_that_cannot_be_read_or_is_impossible_is_refused_and_the_previous_values_stay(tmp_path, what):
    values = _values()
    path = write_persona(tmp_path, values)
    state, sent, logged = LiveState(values), [], []
    watcher = PersonaWatcher(path, state, sent.append, log=logged.append)
    path.write_bytes(_refused_texts()[what])
    assert watcher.poll() is None
    assert sent == [] and state.values == values
    assert len(logged) == 1 and "the previous values stay" in logged[0]
    # the same bytes are not read again and not logged again
    assert watcher.poll() is None and len(logged) == 1
    # a refusal does not wedge the watcher: the next valid file is applied
    path.write_bytes(_bytes(dataclasses.replace(values, timezone="Asia/Tokyo")))
    assert watcher.poll() is not None and [c.fields for c in sent] == [("timezone",)]
    assert state.values.timezone == "Asia/Tokyo"


def test_the_watcher_sends_a_valid_change_once_and_a_touch_without_a_change_sends_nothing(tmp_path):
    values = _values()
    path = write_persona(tmp_path, values)
    state, sent = LiveState(values), []
    watcher = PersonaWatcher(path, state, sent.append)
    assert watcher.poll() is None                          # what the launch wrote is not a change
    path.write_bytes(_bytes(dataclasses.replace(values, languages=("ja", "en-US"))))
    change = watcher.poll()
    assert change is not None and change.fields == ("languages",) and len(sent) == 1
    assert watcher.poll() is None and len(sent) == 1
    path.write_bytes(_bytes(dataclasses.replace(values, languages=("ja", "en-US"))) + b"\n")   # touched, the same values
    assert watcher.poll() is None and len(sent) == 1
    path.write_bytes(_bytes(dataclasses.replace(values, languages=("ja", "en-US"), seed=9)))   # a fixed value only
    assert watcher.poll() is None and len(sent) == 1 and state.values.seed == SEED


def test_a_change_the_engine_refuses_leaves_the_previous_values_and_says_so(tmp_path):
    values = _values()
    path = write_persona(tmp_path, values)
    state, logged = LiveState(values), []

    def refuse(change):
        raise RuntimeError("the engine refused it")

    watcher = PersonaWatcher(path, state, refuse, log=logged.append)
    path.write_bytes(_bytes(dataclasses.replace(values, timezone="Asia/Tokyo")))
    assert watcher.poll() is None and state.values == values
    assert len(logged) == 1 and "the engine refused it" in logged[0]


def test_a_thread_of_the_watcher_ends_with_stop(tmp_path):
    path = write_persona(tmp_path, _values())
    watcher = PersonaWatcher(path, LiveState(_values()), lambda change: None, interval=0.01).start()
    assert watcher._thread.is_alive()
    watcher.stop()
    assert not watcher._thread.is_alive()


class _Held:
    """A stand-in for ``LiveState.exclusive`` that says whether the calling thread holds it, and tells when the thread named ``waiter`` asks
    for it (so a test knows that thread is at the door with no clock)."""

    def __init__(self, waiter):
        self._lock = threading.RLock()
        self._mine = threading.local()
        self._waiter = waiter
        self.waiter_asks = threading.Event()

    def held(self):
        return getattr(self._mine, "depth", 0) > 0

    def __enter__(self):
        if threading.current_thread().name == self._waiter:
            self.waiter_asks.set()
        self._lock.acquire()
        self._mine.depth = getattr(self._mine, "depth", 0) + 1
        return self

    def __exit__(self, *exc):
        self._mine.depth -= 1
        self._lock.release()


class _SeenPath:
    """The path of the watcher, saying whether the values are held when the file is read."""

    def __init__(self, real, held, seen):
        self._real, self._held, self._seen = real, held, seen

    def read_bytes(self):
        self._seen.append(("read", self._held.held()))
        return self._real.read_bytes()


def test_a_look_of_the_watcher_holds_the_values_from_the_read_of_the_file_to_the_accept(tmp_path, monkeypatch):
    """G3: the file is read, compared, parsed and diffed with the values held (``LiveState.exclusive``), not only sent and accepted under it: a
    look that read and compared outside the lock worked on a base a command could have moved."""
    values = _values()
    path = write_persona(tmp_path, values)
    state, held, seen = LiveState(values), _Held("-"), []
    state.exclusive = held
    watcher = PersonaWatcher(path, state, lambda change: seen.append(("apply", held.held())))
    watcher.path = _SeenPath(path, held, seen)
    real_parse, real_diff = pf.parse_persona, pf.diff
    monkeypatch.setattr(pf, "parse_persona", lambda data: (seen.append(("parse", held.held())), real_parse(data))[1])
    monkeypatch.setattr(pf, "diff", lambda *a, **kw: (seen.append(("diff", held.held())), real_diff(*a, **kw))[1])
    path.write_bytes(_bytes(dataclasses.replace(values, timezone="Asia/Tokyo")))
    assert watcher.poll() is not None
    assert seen == [("read", True), ("parse", True), ("diff", True), ("apply", True)], \
        "a look must hold the values for every step of it, saw %r" % (seen,)


@pytest.mark.timeout(60)
def test_a_change_saved_while_a_command_holds_the_values_is_applied_by_the_caller_and_the_next_look_starts_from_it(tmp_path):
    """T5. The thread of the watcher is at the door of the values while a command of the client holds them and calls ``poll`` itself: the
    change that is waiting is applied by that call, before the command goes on, and the look that comes after it diffs from the values
    already accepted (a look that read the file outside the lock applied the same change a second time, over a base that had moved)."""
    values = _values()
    path = write_persona(tmp_path, values)
    state, held, sent = LiveState(values), _Held("W"), []
    state.exclusive = held
    watcher = PersonaWatcher(path, state, sent.append)
    path.write_bytes(_bytes(dataclasses.replace(values, timezone="Asia/Tokyo")))
    with held:
        look = threading.Thread(target=watcher.poll, name="W")
        look.start()
        held.waiter_asks.wait()                      # the thread of the watcher is at the door; the command is inside
        by_the_command = watcher.poll()
        inside = ([c.fields for c in sent], state.values.timezone)
        path.write_bytes(_bytes(dataclasses.replace(values, timezone="Asia/Tokyo", languages=("ja", "en-US"))))
    look.join()
    assert by_the_command is not None and inside == ([("timezone",)], "Asia/Tokyo"), \
        "the change that was waiting was not applied inside the command, saw %r" % (inside,)
    assert [c.fields for c in sent] == [("timezone",), ("languages",)], "saw %r" % ([c.fields for c in sent],)
    assert state.values.timezone == "Asia/Tokyo" and state.values.languages == ("ja", "en-US")


def test_the_file_the_browser_rewrites_for_the_values_it_holds_is_not_read_back_as_a_change_of_a_person(tmp_path, monkeypatch):
    """G3: ``rewrite(values)`` writes the file with the values the session holds (an exit that moved the zone and the position) under the lock,
    and the next look does not take those bytes for an edit: nothing is applied, and a later edit of a person still is."""
    values = _values()
    path = write_persona(tmp_path, values)
    state, held, sent, written = LiveState(values), _Held("-"), [], []
    state.exclusive = held
    real = pf.write_persona
    monkeypatch.setattr(pf, "write_persona", lambda folder, v: (written.append(held.held()), real(folder, v))[1])
    watcher = PersonaWatcher(path, state, sent.append)
    moved = dataclasses.replace(values, timezone="Asia/Tokyo", location=Location(35.0, 139.0, 2000.0))
    state.accept(moved)
    watcher.rewrite(moved)
    assert written == [True], "the file must be written with the values held, saw %r" % (written,)
    assert parse_persona(path.read_bytes()) == moved
    assert watcher.poll() is None and sent == [], "the rewritten file was read back as a change: %r" % ([c.fields for c in sent],)
    path.write_bytes(_bytes(dataclasses.replace(moved, languages=("ja", "en-US"))))
    change = watcher.poll()
    assert change is not None and change.fields == ("languages",) and [c.fields for c in sent] == [("languages",)]


# ── the keyboard of the client ──────────────────────────────────────────────
class _KeyConn:
    def __init__(self):
        self.sent = []

    def send(self, method, params=None, session=None, timeout=None):
        self.sent.append((method, params))
        return {}


def test_a_keyboard_changed_while_the_session_runs_types_on_the_new_layout_and_keeps_its_held_keys():
    keyboard = Keyboard(_KeyConn(), "s", None, acts=None, layout="0410:00000410")
    assert keyboard.layouts == ["00000410"]
    keyboard.modifiers.add("Shift")
    keyboard.set_layout("0419:00000419;0409:00000409")
    assert keyboard.layouts == ["00000419", "00000409"] and keyboard.layout == "00000419"
    assert keyboard.modifiers == {"Shift"}
    with pytest.raises(KeyError):
        keyboard.set_layout("0410:0000FFFF")
    assert keyboard.layouts == ["00000419", "00000409"]      # a layout that cannot be built leaves the keyboard as it was


# ── the launch ──────────────────────────────────────────────────────────────
class _Conn(EventListeners):
    def __init__(self):
        super().__init__()
        self.sent = []
        self._n = 0

    def startup_send(self, method, params=None):
        return {}

    def send(self, method, params=None, session=None, timeout=None):
        self.sent.append((method, params))
        if method == "Browser.createBrowserContext":
            self._n += 1
            return {"browserContextId": "ctx%d" % self._n}
        return {}

    def close(self):
        pass


@pytest.fixture
def running(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    conn = _Conn()
    monkeypatch.setattr(module.connection, "launch", lambda *a, **kw: conn)
    prefs = _prefs()
    prefs[KEYBOARD_LAYOUT_PREF] = "0410:00000410"
    prefs[PERSONA_PREF] = persona_pref(SEED, None, ROME._asdict())
    browser = launch("x", prefs=prefs, env={}, exit=None, seed=SEED)
    browser._persona_watcher.stop()          # the test looks by hand: no look of the thread between two lines
    conn.sent.clear()
    yield browser, conn
    browser.close()


def _profile(browser):
    return pathlib.Path(browser._files.profile)


def _edit(browser, **changes):
    path = _profile(browser) / "persona.json"
    path.write_bytes(_bytes(dataclasses.replace(parse_persona(path.read_bytes()), **changes)))
    assert browser._persona_watcher.poll() is not None or not changes


def test_a_launch_writes_the_persona_file_and_nothing_of_it_reaches_user_js(running):
    browser, _ = running
    doc = json.loads((_profile(browser) / "persona.json").read_bytes())
    assert doc["seed"] == SEED and doc["timezone"] == "Europe/Rome" and doc["location"] == ROME._asdict()
    assert doc["keyboard"] == "0410:00000410"
    user_js = (_profile(browser) / "user.js").read_text(encoding="utf-8")
    assert PERSONA_PREF not in user_js and "invisible.server" not in user_js


# ── the viewport of the launch ──────────────────────────────────────────────
#: A viewport that gives the machine of SEED another screen than the draw of the seed: 1920x1080 with none, 2560x1440 with this one.
VIEWPORT = {"width": 2300, "height": 1100}


def _launched_with_viewport(viewport):
    profile = generate_profile(SEED, viewport=viewport)
    prefs = translate_profile_to_prefs(profile, locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
    prefs[PERSONA_PREF] = persona_pref(SEED, None, ROME._asdict(), viewport)
    rest, carried = take_persona(prefs)
    return rest, carried


def test_the_machine_the_persona_file_validates_is_the_machine_the_launch_drew_for_its_viewport(tmp_path):
    """The viewport chooses the screen (``generate_profile(seed, viewport=)``): a machine rebuilt from the seed and the pin alone has
    another screen than the one the launch declared. The launcher carries the viewport with the seed and the pin; the values keep it, the
    machine is made with it, and the file does not hold it (the next start has its own launch)."""
    assert (generate_profile(SEED).screen.width, generate_profile(SEED, viewport=VIEWPORT).screen.width) == (1920, 2560)
    prefs, carried = _launched_with_viewport(VIEWPORT)
    assert carried["viewport"] == VIEWPORT
    values = values_from_declaration(prefs, carried, seed=SEED)
    assert values is not None and values.viewport == VIEWPORT
    from invisible_core.persona_file import machine_profile
    assert machine_profile(values).screen == generate_profile(SEED, viewport=VIEWPORT).screen
    assert machine_profile(dataclasses.replace(values, viewport=None)).screen == generate_profile(SEED).screen
    # the change of a value keeps the machine of the launch: the values a change accepts carry the viewport of the launch on
    change = diff(values, dataclasses.replace(values, timezone="Asia/Tokyo"))
    assert change.values.viewport == VIEWPORT
    # the file is the one of a launch with no viewport: no new key, and what is read back is the same values
    path = write_persona(tmp_path, values)
    assert "viewport" not in json.loads(path.read_bytes()) and parse_persona(path.read_bytes()) == values


def test_a_launch_with_no_viewport_declares_the_same_persona_pref_as_before():
    assert json.loads(persona_pref(5, {"dark_theme": True}, None)) == {"seed": 5, "pin": {"dark_theme": True}, "location": None}
    assert json.loads(persona_pref(5, None, None, None)) == {"seed": 5, "pin": {}, "location": None}


def test_take_persona_takes_the_key_out_and_returns_what_the_launcher_declared():
    prefs = {"a": 1, PERSONA_PREF: persona_pref(5, {"dark_theme": True}, None)}
    rest, carried = take_persona(prefs)
    assert rest == {"a": 1} and carried == {"seed": 5, "pin": {"dark_theme": True}, "location": None}
    assert take_persona({"a": 1}) == ({"a": 1}, None)


def test_a_launch_that_declares_no_seed_has_no_persona_file(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(module.connection, "launch", lambda *a, **kw: _Conn())
    browser = launch("x", prefs=_prefs(), env={}, exit=None)
    try:
        assert not (_profile(browser) / "persona.json").exists() and browser._persona_watcher is None
    finally:
        browser.close()


def test_a_change_of_the_file_reaches_the_default_context_in_one_message_and_a_context_of_its_own_keeps_its_zone(running):
    browser, conn = running
    default = browser.default_context({})                  # rule 2: a caller that wrote nothing follows; one that wrote the session's own value does not
    own = browser.new_context({"timezoneId": "America/New_York"})
    assert default.follows == {"timezone", "languages", "location"} and own.follows == {"languages", "location"}
    conn.sent.clear()
    _edit(browser, timezone="Asia/Tokyo", languages=("ja", "en-US"), location=Location(35.0, 139.0, 2000.0))
    names = [name for name, _ in conn.sent]
    assert names == [APPLY_PERSONA_LIVE, SET_GEOLOCATION, SET_GEOLOCATION]
    applied = conn.sent[0][1]
    assert applied["contexts"] == [{"timezoneId": "Asia/Tokyo", "locale": "ja, en-US"},
                                   {"browserContextId": own.context_id, "locale": "ja, en-US"}]
    assert applied["prefs"] == {"intl.accept_languages": "ja, en-US", "juggler.locale.override": "ja, en-US",
                                "juggler.locale.regional": "ja-JP", "juggler.timezone.override": "Asia/Tokyo"}
    assert set(applied["prefs"]) <= set(LIVE_PREFS)


def test_a_language_set_in_the_file_brings_the_regional_format_of_the_exit_s_country(tmp_path, monkeypatch):
    """The regional format follows the language of the file in the same message, in the country of the exit the launch declared; that
    country is the client's and is never a pref of the browser."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    conn = _Conn()
    monkeypatch.setattr(module.connection, "launch", lambda *a, **kw: conn)
    locale = dataclasses.replace(SessionLocale.of("it-IT"), country="AT")
    prefs = translate_profile_to_prefs(generate_profile(SEED), locale=locale, timezone="Europe/Rome")
    prefs[PERSONA_PREF] = persona_pref(SEED, None, ROME._asdict())
    browser = launch("x", prefs=prefs, env={}, exit=None, seed=SEED)
    try:
        browser._persona_watcher.stop()
        assert "invisible.server" not in (_profile(browser) / "user.js").read_text(encoding="utf-8")
        conn.sent.clear()
        _edit(browser, languages=("de",))
        assert conn.sent[0][1]["prefs"]["juggler.locale.regional"] == "de-AT"
    finally:
        browser.close()


def test_a_context_whose_caller_wrote_the_value_of_the_session_does_not_get_the_next_change_and_one_that_wrote_nothing_does(running):
    browser, conn = running
    own = browser.new_context({"timezoneId": "Europe/Rome", "locale": "it-IT", "geolocation": ROME.as_override()})
    zone = browser.new_context({"timezoneId": "Europe/Rome"})
    bare = browser.new_context({})
    assert own.follows == frozenset() and zone.follows == {"languages", "location"} and bare.follows == {"timezone", "languages", "location"}
    conn.sent.clear()
    _edit(browser, timezone="Asia/Tokyo")
    applied = [params for name, params in conn.sent if name == APPLY_PERSONA_LIVE]
    assert len(applied) == 1 and applied[0]["contexts"] == [{"browserContextId": bare.context_id, "timezoneId": "Asia/Tokyo"}], \
        "saw %r" % (applied,)


def test_a_fixed_value_edited_in_the_file_sends_nothing_to_the_browser(running):
    browser, conn = running
    default = browser.default_context({})
    conn.sent.clear()
    path = _profile(browser) / "persona.json"
    path.write_bytes(_bytes(dataclasses.replace(parse_persona(path.read_bytes()), seed=7)))
    assert browser._persona_watcher.poll() is None
    assert conn.sent == [] and default.follows


def test_a_new_keyboard_reaches_the_pages_that_exist_and_the_ones_made_later_with_no_command(running):
    browser, conn = running

    class _Actions:
        def __init__(self):
            self.keyboard = Keyboard(_KeyConn(), "s", None, acts=None, layout=browser.layout)

    class _Page:
        actions = _Actions()

    context = browser.default_context({})
    context.pages.append(_Page())
    conn.sent.clear()
    _edit(browser, keyboard="0419:00000419;0409:00000409")
    assert browser.layout == "0419:00000419;0409:00000409"
    assert _Page.actions.keyboard.layouts == ["00000419", "00000409"]
    assert conn.sent == []


class _Announces:
    """The lock of a `LiveState`, announcing when a thread other than `owner` asks for it: the one fact a test needs to know the look of the watcher is waiting."""

    def __init__(self, lock, asked, owner):
        self._lock, self._asked, self._owner = lock, asked, owner

    def acquire(self, blocking=True):
        if threading.current_thread() is not self._owner:
            self._asked.set()
        return self._lock.acquire(blocking=blocking)

    def release(self):
        self._lock.release()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()


@pytest.mark.timeout(60)
@pytest.mark.parametrize("make", ["new_context", "default_context"])
def test_a_change_that_comes_while_a_context_is_made_waits_for_it_and_then_reaches_it(running, monkeypatch, make):
    """The fixed interleaving: the change is looked at (its own thread) after the context's options went to the engine and before the context is
    in the list a change is sent to. The change is applied after the context is made, and the context has the new zone: with no lock the change
    went over the contexts that were in the list, the new one was not, and it kept the zone of its options for good."""
    browser, conn = running
    path = _profile(browser) / "persona.json"
    options_sent, watcher_thread, over_inside = browser.apply_context_options, [], []
    settled = threading.Event()
    state = browser.live
    state.exclusive = _Announces(state.exclusive, settled, threading.current_thread())

    def look():
        try:
            browser._persona_watcher.poll()
        finally:
            settled.set()                         # a look that asked for no lock and ended is as settled as one that asks and waits

    def options_then_the_change(context_id, options):
        options_sent(context_id, options)
        path.write_bytes(_bytes(dataclasses.replace(parse_persona(path.read_bytes()), timezone="Asia/Tokyo")))
        thread = threading.Thread(target=look)
        thread.start()
        watcher_thread.append(thread)
        settled.wait()                            # the look has asked for the lock of the state (and waits for it), or it is over: no time, an event
        over_inside.append(any(name == APPLY_PERSONA_LIVE for name, _ in conn.sent))     # whether the change went to the engine while the context was made

    monkeypatch.setattr(browser, "apply_context_options", options_then_the_change)
    context = getattr(browser, make)({})                  # rule 2: a context that wrote its zone is its own, so this one wrote nothing
    watcher_thread[0].join()
    assert over_inside == [False], "the change was applied while the context was being made"
    assert "timezone" in context.follows
    applied = [params for name, params in conn.sent if name == APPLY_PERSONA_LIVE]
    assert len(applied) == 1
    reached = {entry.get("browserContextId") for entry in applied[0]["contexts"] if entry.get("timezoneId") == "Asia/Tokyo"}
    assert context.context_id in reached
    assert browser.live.values.timezone == "Asia/Tokyo"


def test_a_context_that_follows_the_session_after_a_change_of_languages_is_given_the_files_list(running):
    browser, conn = running
    _edit(browser, languages=("it-IT", "en-GB"))          # a list the table gives for no tag
    conn.sent.clear()
    context = browser.new_context({"locale": "it-IT"})
    sent = [params for name, params in conn.sent if name == "Browser.setLocaleOverride"]
    assert sent == [{"browserContextId": context.context_id, "locale": "it-IT, en-GB"}]
    other = browser.new_context({"locale": "de-DE"})
    sent = [params for name, params in conn.sent if name == "Browser.setLocaleOverride"]
    assert sent[-1]["locale"] == SessionLocale.of("de-DE").accept_languages and other.follows == {"timezone", "location"}


def test_closing_the_browser_ends_the_watcher(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(module.connection, "launch", lambda *a, **kw: _Conn())
    prefs = _prefs()
    prefs[PERSONA_PREF] = persona_pref(SEED, None, None)
    browser = launch("x", prefs=prefs, env={}, exit=None)
    thread = browser._persona_watcher._thread
    assert thread.is_alive() and thread.daemon
    browser.close()
    assert not thread.is_alive()


# ── the next start reads the machine from the file ──────────────────────────
def _profile_with_file(tmp_path, **changes):
    values = dataclasses.replace(_values(), **changes)
    write_persona(tmp_path, values)
    return tmp_path


def test_the_next_start_makes_the_machine_the_file_describes_with_a_person_s_edit_of_it(tmp_path):
    profile_dir = _profile_with_file(tmp_path)
    path = profile_dir / "persona.json"
    edited = dict(json.loads(path.read_bytes()), processors=OTHER["processors"], storage_quota_mb=5000, pin={"dark_theme": True})
    path.write_bytes(json.dumps(edited).encode())
    pin = pin_of_profile(profile_dir, None, seed=SEED)
    assert pin == {"dark_theme": True, "hardware.concurrency": OTHER["processors"], "webgl.render_noise_seed": _MACHINE.webgl.render_noise_seed,
                   "hardware.media_enumeration_ms": _MACHINE.hardware.media_enumeration_ms, "hardware.storage_quota_mb": 5000,
                   "hardware.reduced_motion": False, "hardware.reduced_transparency": False,
                   "gpu.renderer": _MACHINE.gpu.renderer, "gpu.vendor": _MACHINE.gpu.vendor}
    machine = generate_profile(SEED, pin=pin)
    assert machine.hardware.concurrency == OTHER["processors"] and machine.hardware.storage_quota_mb == 5000 and machine.dark_theme


def test_a_pin_of_the_caller_wins_over_the_file_and_a_file_of_another_seed_is_not_read(tmp_path):
    profile_dir = _profile_with_file(tmp_path)
    pin = pin_of_profile(profile_dir, {"hardware.storage_quota_mb": 4000}, seed=SEED)
    assert pin["hardware.storage_quota_mb"] == 4000 and pin["hardware.concurrency"] == _MACHINE.hardware.concurrency
    assert pin_of_profile(profile_dir, {"dark_theme": True}, seed=SEED + 1) == {"dark_theme": True}
    assert pin_of_profile(tmp_path / "no-such-profile", None) is None and pin_of_profile(None, {"a": 1}) == {"a": 1}


def test_a_file_that_cannot_be_read_at_the_start_refuses_the_start_naming_the_file_but_a_wrong_session_value_does_not(tmp_path):
    profile_dir = _profile_with_file(tmp_path)
    path = profile_dir / "persona.json"
    doc = json.loads(path.read_bytes())
    path.write_bytes(json.dumps(dict(doc, timezone="Mars/Olympus", languages=[])).encode())    # decided again by every launch
    assert pin_of_profile(profile_dir, None, seed=SEED)["hardware.concurrency"] == _MACHINE.hardware.concurrency
    path.write_bytes(json.dumps(dict(doc, processors=7)).encode())
    with pytest.raises(PersonaFileError, match="persona.json"):
        pin_of_profile(profile_dir, None, seed=SEED)
    path.write_bytes(b"{not json")
    with pytest.raises(PersonaFileError, match="persona.json"):
        read_machine(profile_dir)


def test_the_two_media_features_of_the_file_are_pins_of_the_profile_and_every_pref_is_written_from_its_own_field(tmp_path):
    profile_dir = _profile_with_file(tmp_path, reduced_motion=True, reduced_transparency=False)
    pin = pin_of_profile(profile_dir, None, seed=SEED)
    assert pin["hardware.reduced_motion"] is True and pin["hardware.reduced_transparency"] is False
    machine = generate_profile(SEED, pin=pin)
    prefs = translate_profile_to_prefs(machine, locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
    assert (prefs["ui.prefersReducedMotion"], prefs["ui.prefersReducedTransparency"]) == (1, 0)
    assert (prefs["ui.invertedColors"], prefs["ui.useAccessibilityTheme"]) == (0, 0)
    # nothing is written over the profile's prefs: the live prefs are the profile's own, whole, and the regional format a launch
    # leaves out where it is the first language is said
    values = dataclasses.replace(_values(), reduced_motion=True, reduced_transparency=False)
    assert "juggler.locale.regional" not in prefs
    assert live_prefs(values) == {name: "it-IT" if name == "juggler.locale.regional" else prefs[name] for name in LIVE_PREFS}


def test_the_language_of_firefox_is_written_by_the_locale_of_the_session_and_not_after_it():
    profile = generate_profile(SEED)
    assert translate_profile_to_prefs(profile, locale=SessionLocale(("it-IT", "it", "en-US", "en")), timezone="Europe/Rome"
                                      )["intl.locale.requested"] == "it"
    other = SessionLocale(("it-IT", "it"), firefox_language="de")
    assert translate_profile_to_prefs(profile, locale=other, timezone="Europe/Rome")["intl.locale.requested"] == "de"
    assert other.primary == "it-IT"
    assert live_prefs(dataclasses.replace(_values(), firefox_language="de"))["intl.locale.requested"] == "de"


def _edited_file(**changes):
    """The bytes a launch writes, with the values a person changed in them."""
    doc = json.loads(persona_bytes(_values()))
    doc.update(changes)
    return json.dumps(doc).encode()


@pytest.mark.parametrize("written, build", [("de-DE", "de"), ("it-IT", "it"), ("ja-JP", "ja"), ("es-CO", None)])
def test_a_file_runs_the_build_a_launch_runs_for_the_tag_it_names(written, build):
    """One value and one truth: a tag a person wrote in the file asks the engine for the build a launch for that tag asks for."""
    launched = translate_profile_to_prefs(generate_profile(SEED), locale=SessionLocale.of(written),
                                          timezone="Europe/Rome")["intl.locale.requested"]
    asked = live_prefs(parse_persona(_edited_file(firefox_language=written)))["intl.locale.requested"]
    assert asked == launched and (build is None or asked == build), (written, asked, launched)


def test_a_file_that_names_a_language_no_firefox_speaks_is_refused():
    with pytest.raises(PersonaFileError, match="a Firefox build speaks"):
        parse_persona(_edited_file(firefox_language="sw"))


def test_reading_the_machine_for_the_next_start_holds_no_value_of_the_session_at_all(tmp_path):
    from invisible_core.persona_file import Machine
    profile_dir = _profile_with_file(tmp_path)
    machine = read_machine(profile_dir)
    assert isinstance(machine, Machine) and machine.seed == SEED and machine.processors == _MACHINE.hardware.concurrency
    for name in ("timezone", "languages", "firefox_language", "keyboard", "location"):
        assert not hasattr(machine, name), name
    path = profile_dir / "persona.json"                      # a file that holds nothing usable of the session is read all the same
    path.write_bytes(json.dumps(dict(json.loads(path.read_bytes()), timezone=7, languages="no", keyboard=None)).encode())
    assert read_machine(profile_dir) == machine


def test_the_seed_of_a_profile_is_the_one_its_persona_file_records_then_the_old_record(tmp_path):
    from invisible_core import record_session_seed, resolve_session_seed
    old = tmp_path / "old"
    old.mkdir()
    (old / "invisible-seed.json").write_text(json.dumps({"seed": 99}))
    assert resolve_session_seed(None, old) == 99                                    # the profiles of before the persona file
    profile_dir = _profile_with_file(tmp_path / "new")
    assert resolve_session_seed(None, profile_dir) == SEED
    path = profile_dir / "persona.json"
    path.write_bytes(json.dumps(dict(json.loads(path.read_bytes()), seed=1234)).encode())
    assert resolve_session_seed(None, profile_dir) == 1234                           # a seed written in the file is the machine of the next start
    with pytest.raises(ValueError, match="belongs to seed 1234"):
        resolve_session_seed(SEED, profile_dir)                                       # another seed than the record is still refused
    with pytest.raises(ValueError, match="belongs to seed 1234"):
        record_session_seed(profile_dir, SEED)
    path.write_bytes(json.dumps(dict(json.loads(path.read_bytes()), seed=-3)).encode())
    with pytest.raises(ValueError, match="persona.json"):
        resolve_session_seed(None, profile_dir)


def test_a_machine_value_changed_in_the_file_reaches_the_browser_as_one_typed_pref_and_no_context_field(running):
    browser, conn = running
    browser.default_context({})
    conn.sent.clear()
    _edit(browser, processors=OTHER["processors"], reduced_motion=True)
    assert conn.sent == [(APPLY_PERSONA_LIVE, {"contexts": [], "prefs": {"zoom.stealth.hw_concurrency": OTHER["processors"],
                                                                         "ui.prefersReducedMotion": 1}})]
    assert type(conn.sent[0][1]["prefs"]["zoom.stealth.hw_concurrency"]) is int


def test_a_machine_that_the_change_would_make_impossible_is_refused_and_the_browser_is_told_nothing(running):
    browser, conn = running
    conn.sent.clear()
    path = _profile(browser) / "persona.json"
    path.write_bytes(json.dumps(dict(json.loads(path.read_bytes()), processors=7)).encode())
    assert browser._persona_watcher.poll() is None and conn.sent == []
    assert browser.live.values.processors == _MACHINE.hardware.concurrency


# ── the four accessibility facts, and the adapters' defaults ────────────────
@pytest.mark.parametrize("field, pref", [
    ("reduced_motion", "ui.prefersReducedMotion"), ("reduced_transparency", "ui.prefersReducedTransparency"),
    ("inverted_colors", "ui.invertedColors"), ("accessibility_theme", "ui.useAccessibilityTheme"),
])
def test_each_accessibility_fact_is_a_field_of_the_profile_and_moves_its_own_pref_alone(field, pref):
    prefs = lambda **pin: translate_profile_to_prefs(generate_profile(SEED, pin=pin or None), locale="en-US", timezone="Europe/Rome")
    base, moved = prefs(), prefs(**{"hardware." + field: True})
    assert {k for k in base if base[k] != moved[k]} == {pref} and moved[pref] == 1 and base[pref] == 0
    assert generate_profile(SEED, pin={"hardware." + field: True}).hardware.accessibility_overrides is True
    assert generate_profile(SEED).hardware.accessibility_overrides is False


def test_the_one_flag_the_four_replaced_is_no_longer_a_pin():
    with pytest.raises(ValueError, match="accessibility_overrides"):
        generate_profile(SEED, pin={"hardware.accessibility_overrides": True})


def test_an_adapter_is_given_the_defaults_the_session_declares_now_only_after_a_change(running):
    browser, conn = running
    assert browser.live_defaults() == {}                                   # before a change, the adapter's own defaults are the launch's
    _edit(browser, timezone="Asia/Tokyo", languages=("ja", "en-US"))
    defaults = browser.live_defaults()
    assert defaults["timezoneId"] == "Asia/Tokyo" and defaults["locale"] == "ja" and defaults["geolocation"] == ROME.as_override()
    # rule 2: the three the adapter writes are the caller's own, whatever their value: the context made with them follows nothing
    context = browser.new_context(dict(defaults))
    assert context.follows == frozenset()
    stale = browser.new_context({"timezoneId": "Europe/Rome", "locale": "it-IT"})
    assert "timezone" not in stale.follows and "languages" not in stale.follows


# ── the GPU a page reads ────────────────────────────────────────────────────
def test_the_gpu_a_page_reads_is_one_pref_of_three_lines_and_the_three_old_prefs_are_gone():
    prefs = _prefs()
    assert not [k for k in prefs if k in PERSONA_RECORD_KEYS]
    assert prefs[WEBGL_PERSONA_PREF].split("\n")[0].startswith("renderer=") and prefs[WEBGL_PERSONA_PREF].count("\n") == 2
    gpu = parse_webgl_persona(prefs[WEBGL_PERSONA_PREF])
    assert compose_webgl_persona(gpu["renderer"], gpu["vendor"], gpu["int_params"]) == prefs[WEBGL_PERSONA_PREF]
    for bad in ("", "renderer=a\nvendor=b", "vendor=b\nrenderer=a\nint_params=1|2", "renderer=a\nvendor=b\nint_params=1|2\nx=1",
                "renderer=\nvendor=b\nint_params=1|2", "renderer=a\nrenderer=a\nint_params=1|2"):
        with pytest.raises(ValueError):
            parse_webgl_persona(bad)
    with pytest.raises(ValueError):
        compose_webgl_persona("a\nb", "v", "1|2")


def test_the_pref_holds_the_three_values_of_the_persona_of_the_pool_for_every_persona_of_it():
    """The three values a page reads are the ones the persona's record holds (the pool file's renderer, vendor and integer parameters): the
    prefs of every machine of the pool carry them, whole."""
    for persona in _webgl_personas._gpu_pool():
        pin = {"gpu.renderer": persona["renderer"], "gpu.vendor": persona["vendor"]}
        prefs = translate_profile_to_prefs(generate_profile(SEED, pin=pin), locale="en-US", timezone="Europe/Rome")
        assert parse_webgl_persona(prefs[WEBGL_PERSONA_PREF]) == {
            "renderer": persona["prefs"][PERSONA_RECORD_KEYS[0]], "vendor": persona["prefs"][PERSONA_RECORD_KEYS[1]],
            "int_params": persona["prefs"][PERSONA_RECORD_KEYS[2]]}


#: What a GPU of the pool decides besides the composite, and that holds from the NEXT start: the blocklist outcome of the graphics features of the
#: real device behind the renderer (`gpu.device`) and what its video engine decodes (data/machine/video_decode.json). It is the list of
#: `elenco-vivi.md` («gpu.device con lo stato delle funzioni grafiche»).
GPU_PREFS_FROM_THE_NEXT_START = frozenset({"zoom.stealth.gfx.feature_status", "zoom.stealth.media.decode_support",
                                           "zoom.stealth.media.decoding_info"})


def test_two_gpus_of_the_pool_differ_in_the_prefs_a_running_browser_reads_only_in_the_composite():
    """The composite (`zoom.stealth.webgl.persona`: renderer, vendor, integer parameters) is ALL the GPU a page reads while the browser runs: the
    same machine given any two GPUs of the pool is composed with prefs that differ in it and, from the next start, in the outcome of the
    graphics features and the video decoding of the device. Any other pref that moves with the GPU (the float and shader parameters, the extension lists, WebGL 2,
    the samples) would be a second truth a change of the composite leaves behind, and the change would be seen as two GPUs by a page."""
    base = generate_profile(SEED)
    pool = _webgl_personas._gpu_pool()
    assert len(pool) >= 2

    def composed(persona):
        gpu = next(generate_profile(s, pin={"gpu.renderer": persona["renderer"], "gpu.vendor": persona["vendor"]}).gpu for s in range(SEED, SEED + 400)
                   if _try_profile(s, persona))
        return translate_profile_to_prefs(dataclasses.replace(base, gpu=gpu), locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")

    composites = [composed(p) for p in pool]
    assert not GPU_PREFS_FROM_THE_NEXT_START & set(LIVE_PREFS)
    for i, a in enumerate(composites):
        for b in composites[i + 1:]:
            moved = {k for k in set(a) | set(b) if a.get(k) != b.get(k)}
            assert WEBGL_PERSONA_PREF in moved
            assert moved - {WEBGL_PERSONA_PREF} <= GPU_PREFS_FROM_THE_NEXT_START, sorted(moved - GPU_PREFS_FROM_THE_NEXT_START - {WEBGL_PERSONA_PREF})


def _try_profile(seed, persona):
    try:
        generate_profile(seed, pin={"gpu.renderer": persona["renderer"], "gpu.vendor": persona["vendor"]})
        return True
    except ValueError:
        return False


def test_a_change_of_gpu_is_one_pref_holding_the_three_values_together_and_nothing_of_the_device():
    old = _values()
    change = diff(old, dataclasses.replace(old, gpu=OTHER["gpu"]))
    assert change.fields == ("gpu",) and set(change.prefs) == {WEBGL_PERSONA_PREF}
    assert parse_webgl_persona(change.prefs[WEBGL_PERSONA_PREF]) == OTHER["gpu"]._asdict()
    commands = live_commands(change, [LiveContext(None, frozenset())])
    assert commands == [(APPLY_PERSONA_LIVE, {"contexts": [], "prefs": {WEBGL_PERSONA_PREF: change.prefs[WEBGL_PERSONA_PREF]}})]
    assert not [k for k in change.prefs if "device" in k or "feature_status" in k or "webgpu" in k]


def test_the_renderer_beside_the_parameters_of_another_gpu_is_refused_whole():
    a, b = OTHER_GPUS[0], OTHER_GPUS[-1]
    assert a.int_params != b.int_params or a.vendor != b.vendor
    mixed = dataclasses.replace(_values(), gpu=Gpu(a.renderer, a.vendor, b.int_params if a.int_params != b.int_params else a.int_params + ",1|2"))
    with pytest.raises(PersonaFileError, match="no GPU of the pool"):
        parse_persona(json.dumps(mixed.to_json()).encode())
    unknown = dataclasses.replace(_values(), gpu=Gpu("ANGLE (Nobody, Nothing Direct3D11 vs_5_0 ps_5_0, D3D11)", a.vendor, a.int_params))
    with pytest.raises(PersonaFileError, match="no GPU of the pool"):
        parse_persona(json.dumps(unknown.to_json()).encode())


THREADS = (2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 32)


def _try(values):
    try:
        live_prefs(values)
        return True
    except PersonaFileError:
        return False


def _try_decoder(values):
    return _decoder(values) if _try(values) else None


def test_a_gpu_with_processors_of_another_family_is_refused_whole_and_the_family_is_named_and_with_theirs_it_goes():
    """A GPU of the pool and a thread count that the machine's own family has and the GPU's has not: the file is refused (the invariant
    `family`, over the whole machine), and the same GPU with a count of its family is applied, the two changing in one save. The machine is
    one with a card that decodes AV1: an integrated GPU of another family that does too is a change the browser can take."""
    old = values_of_launch(translate_profile_to_prefs(generate_profile(CARD_SEED), locale=SessionLocale.of("it-IT"), timezone="Europe/Rome"),
                           seed=CARD_SEED)
    gpu, bad = next((g, n) for g in (_persona_gpu(p) for p in _webgl_personas._gpu_pool()) for n in THREADS
                    if g.renderer != old.gpu.renderer and _try(dataclasses.replace(old, processors=n))
                    and not _try(dataclasses.replace(old, gpu=g, processors=n))
                    and any(_try_decoder(dataclasses.replace(old, gpu=g, processors=m)) == _decoder(old) for m in THREADS))
    with pytest.raises(PersonaFileError, match="family"):
        diff(old, dataclasses.replace(old, gpu=gpu, processors=bad))
    with pytest.raises(PersonaFileError, match="family"):
        parse_persona(json.dumps(dataclasses.replace(old, gpu=gpu, processors=bad).to_json()).encode())
    good = next(n for n in THREADS if n != old.processors and _try(dataclasses.replace(old, gpu=gpu, processors=n)))
    change = diff(old, dataclasses.replace(old, gpu=gpu, processors=good))
    assert set(change.fields) == {"gpu", "processors"} and set(change.prefs) == {WEBGL_PERSONA_PREF, "zoom.stealth.hw_concurrency"}


def test_a_gpu_is_taken_while_the_browser_runs_when_a_device_of_it_decodes_av1_as_the_running_one_does():
    """A renderer stands for several devices that do not all decode AV1: the one the seed draws for the new GPU at the next start may decode
    otherwise, and a real machine still reads the new GPU beside the running decoder. The change is taken and only the GPU is sent."""
    old = _values()
    other = next(g for g in OTHER_GPUS if "NVIDIA" in g.renderer)
    assert other not in SAME_DECODER_GPUS, "the case needs a GPU whose device at the next start decodes otherwise"
    change = diff(old, dataclasses.replace(old, gpu=other))
    assert change.fields == ("gpu",) and set(change.prefs) == {WEBGL_PERSONA_PREF}


def test_a_gpu_that_decodes_av1_otherwise_is_refused_while_the_browser_runs_and_is_whole_from_the_next_start(tmp_path):
    """A codec of the machine holds from the next start. This machine's twelve threads admit no device of this Intel GPU that decodes AV1 as
    the running one does, so a page would read the GPU beside a decoder no real machine has with it: the change is refused with the reason,
    the running GPU stays, and the file still holds the new one for the next start."""
    old = _values()
    other = next(g for g in OTHER_GPUS if "Intel(R) HD Graphics Direct3D11" in g.renderer)
    new = dataclasses.replace(old, gpu=other)
    with pytest.raises(PersonaFileError, match="AV1.*next start"):
        diff(old, new)

    path = write_persona(tmp_path, old)
    state, sent, logged = LiveState(old), [], []
    watcher = PersonaWatcher(path, state, sent.append, log=logged.append)
    path.write_bytes(_bytes(dataclasses.replace(new, timezone="Asia/Tokyo")))
    assert watcher.poll() is None and sent == [] and state.values == old
    assert len(logged) == 1 and "AV1" in logged[0] and "the previous values stay" in logged[0]

    next_start = generate_profile(SEED, pin=pin_of_profile(tmp_path, None, seed=SEED))
    assert (next_start.gpu.renderer, next_start.gpu.vendor) == (other.renderer, other.vendor)
    prefs = translate_profile_to_prefs(next_start, locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
    assert tuple(prefs[name] for name in VIDEO_DECODER_PREFS) != _decoder(old)


def test_the_screen_of_the_running_machine_stays_when_its_gpu_changes_and_the_next_start_pins_the_gpu(tmp_path):
    old = _values()
    running = generate_profile(SEED, pin=old.machine_pin())
    for gpu in OTHER_GPUS:
        new = dataclasses.replace(old, gpu=gpu)
        if not _try(new):
            continue
        from invisible_core.persona_file import machine_profile
        kept = machine_profile(new)
        assert (kept.screen.width, kept.screen.height, kept.screen.dpr) == (running.screen.width, running.screen.height, running.screen.dpr)
        assert (kept.gpu.renderer, kept.gpu.vendor) == (gpu.renderer, gpu.vendor)
    write_persona(tmp_path, dataclasses.replace(old, gpu=OTHER["gpu"]))
    pin = pin_of_profile(tmp_path, None, seed=SEED)
    assert (pin["gpu.renderer"], pin["gpu.vendor"]) == (OTHER["gpu"].renderer, OTHER["gpu"].vendor) and "gpu.device" not in pin
    machine = generate_profile(SEED, pin=pin)
    assert (machine.gpu.renderer, machine.gpu.vendor) == (OTHER["gpu"].renderer, OTHER["gpu"].vendor)


def test_the_panel_of_a_running_machine_is_the_same_for_every_gpu_because_no_field_of_the_screen_has_the_gpu_as_a_parent():
    """The screen is drawn from the Mozilla report and StatCounter with no parent (`test_the_screens_of_a_seed_are_the_formula_of_their_sources.py`
    `test_the_screen_has_no_parent`): a machine of seed 5 with any GPU of the pool has the panel, the scale and the taskbar it has with its own."""
    from invisible_core.persona_file import machine_profile
    prefs = translate_profile_to_prefs(generate_profile(5), locale=SessionLocale.of("it-IT"), timezone="Europe/Rome")
    old = values_of_launch(prefs, seed=5)
    running = machine_profile(old)
    accepted = [g for g in OTHER_GPUS if _try(dataclasses.replace(old, gpu=g))]
    assert accepted, "no GPU of the pool is accepted for the machine of seed 5: the test tests nothing"
    for gpu in accepted:
        kept = machine_profile(dataclasses.replace(old, gpu=gpu))
        assert kept.screen == running.screen
        assert (kept.gpu.renderer, kept.gpu.vendor) == (gpu.renderer, gpu.vendor)
