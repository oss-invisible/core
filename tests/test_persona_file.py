"""The persona file: five values change while the browser runs, every other value waits for the next start.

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
import tempfile

import pytest

from invisible_core import generate_profile, translate_profile_to_prefs
from invisible_core._locale import SessionLocale
from invisible_core.juggler import instance as module
from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.instance import launch
from invisible_core.juggler.keyboard import KEYBOARD_LAYOUT_PREF, Keyboard
from invisible_core import persona_file as pf
from invisible_core.persona_file import (APPLY_PERSONA_LIVE, LIVE_FIELDS, LIVE_PREFS, PERSONA_PREF, PREF_FIELD, SET_GEOLOCATION,
                                         LiveContext, LiveState, Location, PersonaFileError, PersonaWatcher, diff, follows,
                                         live_commands, live_prefs, parse_persona, persona_pref, take_persona, values_of_launch,
                                         write_persona)

pytestmark = pytest.mark.unit

SEED = 42
ROME = Location(41.9, 12.5, 4000.0)


def _prefs(languages="it-IT", zone="Europe/Rome"):
    profile = generate_profile(SEED)
    return translate_profile_to_prefs(profile, locale=SessionLocale.of(languages), timezone=zone)


def _values(**changes):
    values = values_of_launch(_prefs(), seed=SEED, location=ROME._asdict())
    return dataclasses.replace(values, **changes) if changes else values


def _bytes(values):
    return (json.dumps(values.to_json()) + "\n").encode("utf-8")


# ── the five, one list ──────────────────────────────────────────────────────
def test_the_five_are_one_list_and_every_pref_of_the_message_belongs_to_one_of_them():
    assert LIVE_FIELDS == ("timezone", "languages", "firefox_language", "keyboard", "location")
    assert set(PREF_FIELD.values()) <= set(LIVE_FIELDS)
    assert set(live_prefs(_values())) == set(LIVE_PREFS)
    assert not {"seed", "pin"} & set(LIVE_FIELDS)


def test_the_file_a_launch_writes_holds_every_declared_value(tmp_path):
    values = _values()
    path = write_persona(tmp_path, values)
    assert path.name == "persona.json" and path.parent == tmp_path
    doc = json.loads(path.read_bytes())
    assert set(doc) == {"format", "seed", "pin"} | set(LIVE_FIELDS)
    assert doc["seed"] == SEED and doc["timezone"] == "Europe/Rome"
    assert doc["languages"] == ["it-IT", "it", "en-US", "en"] and doc["keyboard"] == "0410:00000410"
    assert doc["location"] == ROME._asdict()
    assert parse_persona(path.read_bytes()) == values
    assert b"\r" not in path.read_bytes() and not list(tmp_path.glob("*.tmp"))


# ── a change: the five and nothing else ─────────────────────────────────────
@pytest.mark.parametrize("field, value", [
    ("timezone", "Asia/Tokyo"),
    ("languages", ("ja", "en-US")),
    ("firefox_language", "ja"),
    ("keyboard", "0411:00000411"),
    ("location", Location(35.0, 139.0, 2000.0)),
])
def test_a_change_names_only_the_field_that_changed_and_sends_only_its_prefs(field, value):
    old = _values()
    change = diff(old, dataclasses.replace(old, **{field: value}))
    assert change.fields == (field,)
    assert set(change.prefs) == {name for name, owner in PREF_FIELD.items() if owner == field}
    assert set(change.prefs) <= set(LIVE_PREFS)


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
    assert set(apply_params["prefs"]) == {"intl.accept_languages", "juggler.locale.override", "juggler.timezone.override"}
    assert "browserContextId" not in commands[1][1] and commands[2][1]["browserContextId"] == "c1"
    assert commands[1][1]["geolocation"] == {"latitude": 35.0, "longitude": 139.0, "accuracy": 2000.0}
    # the keyboard is the client's own: no command and no pref
    assert not any("keyboard" in json.dumps(params) for _, params in commands)


def test_a_context_that_has_a_value_of_its_own_is_not_touched():
    old = _values()
    own_zone = follows({"timezoneId": "America/New_York", "locale": "it-IT"}, old)
    assert own_zone == {"languages", "location"}
    own_all = follows({"timezoneId": "America/New_York", "locale": "de-DE", "geolocation": {"latitude": 1.0, "longitude": 2.0, "accuracy": 3.0}}, old)
    assert own_all == frozenset()
    session_values = follows({"timezoneId": "Europe/Rome", "locale": "it-IT", "geolocation": ROME.as_override()}, old)
    assert session_values == {"timezone", "languages", "location"}
    new = dataclasses.replace(old, timezone="Asia/Tokyo", languages=("ja",), location=Location(35.0, 139.0, 2000.0))
    commands = live_commands(diff(old, new), [LiveContext("own", own_all), LiveContext("zone", own_zone)])
    sent_to = [params.get("browserContextId") for name, params in commands if name == SET_GEOLOCATION]
    assert sent_to == ["zone"]
    entries = commands[0][1]["contexts"]
    assert entries == [{"browserContextId": "zone", "locale": "ja"}]


def test_a_context_behind_a_proxy_of_its_own_follows_nothing_because_its_values_are_its_exit_s():
    assert follows({"proxy": {"server": "socks5://127.0.0.1:1"}}, _values()) == frozenset()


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

    def with_(**kw):
        return json.dumps(dict(base, **kw)).encode()

    return {
        "garbage": b"{not json",
        "an array": b"[1]",
        "an unknown key": with_(colour="red"),
        "a missing key": json.dumps({k: v for k, v in base.items() if k != "keyboard"}).encode(),
        "a format that is not read": with_(format=2),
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


# ── the keyboard of the client ──────────────────────────────────────────────
class _KeyConn:
    def __init__(self):
        self.sent = []

    def send(self, method, params=None, session=None, timeout=30):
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

    def send(self, method, params=None, session=None, timeout=30):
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
    default = browser.default_context({"timezoneId": "Europe/Rome", "locale": "it-IT", "geolocation": ROME.as_override()})
    own = browser.new_context({"timezoneId": "America/New_York", "locale": "it-IT"})
    assert default.follows == {"timezone", "languages", "location"} and own.follows == {"languages", "location"}
    conn.sent.clear()
    _edit(browser, timezone="Asia/Tokyo", languages=("ja", "en-US"), location=Location(35.0, 139.0, 2000.0))
    names = [name for name, _ in conn.sent]
    assert names == [APPLY_PERSONA_LIVE, SET_GEOLOCATION, SET_GEOLOCATION]
    applied = conn.sent[0][1]
    assert applied["contexts"] == [{"timezoneId": "Asia/Tokyo", "locale": "ja, en-US"},
                                   {"browserContextId": own.context_id, "locale": "ja, en-US"}]
    assert applied["prefs"] == {"intl.accept_languages": "ja, en-US", "juggler.locale.override": "ja, en-US",
                                "juggler.timezone.override": "Asia/Tokyo"}
    assert set(applied["prefs"]) <= set(LIVE_PREFS)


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
