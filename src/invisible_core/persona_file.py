"""The persona file: what a session declares, written in the profile, and the five values a person may change while it runs.

A profile directory holds ``persona.json`` (beside ``invisible-seed.json``, outside ``chrome/``: no content process reads it). It is
written at every launch with the values the launch declared: the seed and the pin that make the machine, and the five values of
the session. While the browser runs the client looks at the file; a change to one of the FIVE reaches the browser at once, and a
change to any other value is not sent (it is a constant of the machine, and a constant is not made changeable).

THE FIVE (``LIVE_FIELDS``, the one list; the comparison "fixed or changeable" reads nothing else):

* ``timezone``         the IANA zone of the session.
* ``languages``        the languages of the pages: ``navigator.languages``, ``Accept-Language`` and the default locale of ``Intl``.
* ``firefox_language`` the language of Firefox (``intl.locale.requested``).
* ``keyboard``         the input profiles the client types on (Windows' form, LANGID:KLID joined by semicolons).
* ``location``         the position ``navigator.geolocation`` answers a page that was granted it, or null for the exit's own.

THE RULES OF A CHANGE, each with the test that holds it (``tests/test_persona_file.py``):

* A file that cannot be read, or that describes a machine no real one is (``_invariants.check_possible``), is refused as a whole, the
  previous values stay, and the reason goes to the log of the client (never to a page).
* Only the differences of the five are sent, computed from the prefs the core composes for the old and the new values
  (``translate_profile_to_prefs``): a fixed value that was edited is not in the message.
* One message reaches the engine (``Browser.applyPersonaLive``): the context fields first, then the prefs of a closed list
  (``LIVE_PREFS``), in one task of the browser. A context that has a value of its own (one its caller wrote) is not touched.
* The client's own copy of a value (the keyboard its pages type on) is changed by the client, with no pref.

Nothing is read from the host: every value is the file's, which is the core's declaration or the person's.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from ._fpforge.draw import check_seed

#: The file, inside a profile directory.
PERSONA_FILE = "persona.json"

#: The version of the layout of the file.
FORMAT = 1

#: THE FIVE VALUES a person may change while the browser runs, and nothing else. The only list: the diff, the message and the tests read it.
LIVE_FIELDS = ("timezone", "languages", "firefox_language", "keyboard", "location")

#: The prefs the browser accepts in ``Browser.applyPersonaLive`` (a closed list, the engine refuses any other name and every value is a
#: non-empty string), and the value of the five each one follows, in the order the engine writes them. The list is the engine's
#: (``interfaccia.md`` of the work, written by the engine's side): ONE constant here, and nowhere else.
PREF_FIELD: Mapping[str, str] = {
    "juggler.timezone.override": "timezone",
    "juggler.locale.override": "languages",
    "intl.locale.requested": "firefox_language",
    "intl.accept_languages": "languages",
}
LIVE_PREFS = tuple(PREF_FIELD)

#: The Juggler command that carries a change: the context fields first, then the prefs of ``LIVE_PREFS``, in one task of the browser.
APPLY_PERSONA_LIVE = "Browser.applyPersonaLive"

#: The command that already carries a position to a context.
SET_GEOLOCATION = "Browser.setGeolocationOverride"

#: How the launch hands the session's seed, pin and position to the place that writes the file (a client that launches through a
#: server, as the Playwright one does). A key of the composed prefs that is taken out before ``user.js`` is written (`take_persona`):
#: it names no browser pref and never reaches a profile.
PERSONA_PREF = "invisible.server.persona"

_TAG = re.compile(r"^[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8})*$")
_KEYS = frozenset(("format", "seed", "pin") + LIVE_FIELDS)


class PersonaFileError(ValueError):
    """The file cannot be used: unreadable, malformed, or a machine no real one is. The message says which and why."""


class Location(NamedTuple):
    latitude: float
    longitude: float
    accuracy: float

    def as_override(self) -> Dict[str, float]:
        """The ``geolocation`` object of ``Browser.setGeolocationOverride``: exactly these three keys."""
        return {"latitude": self.latitude, "longitude": self.longitude, "accuracy": self.accuracy}


@dataclass(frozen=True)
class PersonaValues:
    """Every value the file holds. ``seed`` and ``pin`` make the machine and are fixed while the browser runs; the rest is
    ``LIVE_FIELDS``."""

    seed: int
    pin: Mapping[str, Any]
    timezone: str
    languages: Tuple[str, ...]
    firefox_language: str
    keyboard: str
    location: Optional[Location] = None

    def live(self) -> Dict[str, Any]:
        """The five, by name."""
        return {name: getattr(self, name) for name in LIVE_FIELDS}

    def with_live_of(self, other: "PersonaValues") -> "PersonaValues":
        """These values with the five of ``other``: the fixed values stay."""
        return PersonaValues(self.seed, self.pin, other.timezone, other.languages, other.firefox_language, other.keyboard,
                             other.location)

    @property
    def accept_languages(self) -> str:
        """The list as the prefs take it (``SessionLocale.accept_languages``)."""
        return ", ".join(self.languages)

    def to_json(self) -> Dict[str, Any]:
        return {
            "format": FORMAT, "seed": self.seed, "pin": dict(self.pin), "timezone": self.timezone,
            "languages": list(self.languages), "firefox_language": self.firefox_language, "keyboard": self.keyboard,
            "location": None if self.location is None else self.location._asdict(),
        }


# ── the values of a launch, and the file ────────────────────────────────────
def values_of_launch(prefs: Mapping[str, Any], *, seed: int, pin: Optional[Mapping[str, Any]] = None,
                     location: Optional[Mapping[str, float]] = None,
                     keyboard: Optional[str] = None) -> PersonaValues:
    """The values a launch declares, read from the prefs it composed (the state the browser really starts with, not a second
    computation of it): the zone, the language lists and the keyboard the client types on."""
    from .juggler.keyboard import KEYBOARD_LAYOUT_PREF, profiles_pref
    accept = str(prefs.get("intl.accept_languages") or "")
    languages = tuple(t.strip() for t in accept.split(",") if t.strip())
    layout = keyboard or prefs.get(KEYBOARD_LAYOUT_PREF) or profiles_pref(accept)
    return PersonaValues(
        seed=check_seed(seed), pin=dict(pin or {}), timezone=str(prefs.get("juggler.timezone.override") or ""),
        languages=languages, firefox_language=str(prefs.get("intl.locale.requested") or ""), keyboard=str(layout),
        location=_location_of(location) if location else None)


def _location_of(value: Any) -> Location:
    if not isinstance(value, Mapping) or set(value) != {"latitude", "longitude", "accuracy"}:
        raise PersonaFileError("location must be null or exactly {latitude, longitude, accuracy}, got %r" % (value,))
    numbers = []
    for name, low, high in (("latitude", -90.0, 90.0), ("longitude", -180.0, 180.0), ("accuracy", 0.0, None)):
        n = value[name]
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n):
            raise PersonaFileError("location.%s must be a finite number, got %r" % (name, n))
        if n < low or (high is not None and n > high) or (name == "accuracy" and n <= 0):
            raise PersonaFileError("location.%s is out of range: %r" % (name, n))
        numbers.append(float(n))
    return Location(*numbers)


def persona_path(profile_dir) -> Path:
    return Path(profile_dir) / PERSONA_FILE


def write_persona(profile_dir, values: PersonaValues) -> Path:
    """Write the file at a launch, whole and at once (a reader never sees half of it): to a neighbour, then renamed. Bytes with LF."""
    path = persona_path(profile_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(values.to_json(), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    tmp = path.with_name(PERSONA_FILE + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return path


def take_persona(prefs: Mapping[str, Any]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """``(the prefs without the persona key, what it carried)``. The key never reaches ``user.js``; what it carries is
    ``{"seed", "pin", "location"}`` as the launcher declared them, or None."""
    rest = dict(prefs)
    raw = rest.pop(PERSONA_PREF, None)
    if raw is None:
        return rest, None
    try:
        carried = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        raise PersonaFileError("the persona the launcher declared cannot be read") from None
    return rest, carried


def persona_pref(seed: int, pin: Optional[Mapping[str, Any]], location: Optional[Mapping[str, float]]) -> str:
    """The value of ``PERSONA_PREF`` for a launcher: what the place that writes the file cannot read from the prefs."""
    return json.dumps({"seed": check_seed(seed), "pin": dict(pin or {}), "location": dict(location) if location else None},
                      sort_keys=True)


def values_from_declaration(prefs: Mapping[str, Any], carried: Optional[Mapping[str, Any]], *,
                            seed: Optional[int] = None, keyboard: Optional[str] = None) -> Optional[PersonaValues]:
    """The values of a launch from its prefs and what the launcher carried (``take_persona``); None when there is no seed to
    declare (a launch that composed no session: nothing is written)."""
    carried = carried or {}
    which = carried.get("seed", seed)
    if which is None:
        return None
    return values_of_launch(prefs, seed=which, pin=carried.get("pin"), location=carried.get("location"), keyboard=keyboard)


def parse_persona(data: bytes) -> PersonaValues:
    """The values in the bytes of a file, or a ``PersonaFileError`` saying what is wrong. A machine no real one is (the seed and the pin
    refused by ``_invariants.check_possible``) is refused here, with the invariant it breaks."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PersonaFileError("the persona file is not JSON: %s" % exc) from None
    if not isinstance(doc, dict):
        raise PersonaFileError("the persona file must hold one object")
    unknown = sorted(set(doc) - _KEYS)
    missing = sorted(_KEYS - set(doc))
    if unknown or missing:
        raise PersonaFileError("the persona file has %s%s%s" % (
            "unknown keys %s" % unknown if unknown else "", " and " if unknown and missing else "",
            "no %s" % missing if missing else ""))
    if doc["format"] != FORMAT:
        raise PersonaFileError("format %r is not the format %d this core reads" % (doc["format"], FORMAT))
    try:
        seed = check_seed(doc["seed"])
    except ValueError as exc:
        raise PersonaFileError("seed: %s" % exc) from None
    pin = doc["pin"]
    if not isinstance(pin, dict) or not all(isinstance(k, str) for k in pin):
        raise PersonaFileError("pin must be an object of names and values")
    zone = doc["timezone"]
    if not isinstance(zone, str) or not zone:
        raise PersonaFileError("timezone must be an IANA zone name")
    languages = doc["languages"]
    if (not isinstance(languages, list) or not languages
            or not all(isinstance(t, str) and _TAG.match(t) for t in languages)):
        raise PersonaFileError("languages must be a non-empty list of language tags, got %r" % (languages,))
    firefox = doc["firefox_language"]
    if not isinstance(firefox, str) or not _TAG.match(firefox):
        raise PersonaFileError("firefox_language must be a language tag, got %r" % (firefox,))
    keyboard = doc["keyboard"]
    _check_keyboard(keyboard)
    location = None if doc["location"] is None else _location_of(doc["location"])
    values = PersonaValues(seed, dict(pin), zone, tuple(languages), firefox, keyboard, location)
    _check_machine(values)
    return values


def _check_keyboard(value: Any) -> None:
    from .juggler.keyboard import _parse_profiles, closure_for
    if not isinstance(value, str) or not value.strip():
        raise PersonaFileError("keyboard must be input profiles as Windows writes them, such as '0410:00000410;0409:00000409'")
    try:
        profiles = _parse_profiles(value)
        for lang, klid in profiles:
            int(lang, 16)
            closure_for(klid)
    except (KeyError, ValueError, TypeError):
        raise PersonaFileError("keyboard %r names an input profile Windows does not have" % (value,)) from None


def _check_machine(values: PersonaValues) -> None:
    """The machine of the seed and the pin is one a real Windows is, and the zone and the languages are ones the prefs accept."""
    from ._fpforge import generate_profile
    try:
        generate_profile(values.seed, pin=dict(values.pin) or None)
    except (ValueError, KeyError, TypeError) as exc:
        raise PersonaFileError("the machine is impossible: %s" % exc) from None
    live_prefs(values)


def live_prefs(values: PersonaValues) -> Dict[str, Any]:
    """The prefs of ``LIVE_PREFS`` for these values, from the composition the launch uses (``translate_profile_to_prefs``): the zone
    through ``_apply_timezone`` (refuses a name that is not an IANA zone), the language lists through ``_apply_locale``, and the
    language of Firefox as the file says it (it is its own value, not the first of the list)."""
    from ._fpforge import generate_profile
    from ._locale import SessionLocale
    from .prefs import translate_profile_to_prefs
    try:
        profile = generate_profile(values.seed, pin=dict(values.pin) or None)
        prefs = translate_profile_to_prefs(profile, locale=SessionLocale(tuple(values.languages)), timezone=values.timezone)
    except (ValueError, KeyError, TypeError) as exc:
        raise PersonaFileError(str(exc)) from None
    prefs["intl.locale.requested"] = values.firefox_language
    return {name: prefs[name] for name in LIVE_PREFS}


# ── a change ────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class LiveChange:
    """What differs between two sets of values, among the five and only them."""

    fields: Tuple[str, ...]
    prefs: Mapping[str, Any]
    values: PersonaValues
    #: The effective position of a context that follows the session: the file's, else the exit's own (``default_location``).
    location: Optional[Location] = None

    def __bool__(self) -> bool:
        return bool(self.fields)


def diff(applied: PersonaValues, new: PersonaValues, *, default_location: Optional[Location] = None) -> LiveChange:
    """The change from ``applied`` to ``new``. A fixed value (the seed, the pin) is not looked at; of the five, only a field that differs
    is named, and only a pref whose value (composed for each of the two) differs is in the message."""
    fields = tuple(name for name in LIVE_FIELDS if getattr(applied, name) != getattr(new, name))
    old_prefs, new_prefs = live_prefs(applied), live_prefs(new)
    prefs = {name: new_prefs[name] for name in LIVE_PREFS if new_prefs[name] != old_prefs[name]}
    return LiveChange(fields=fields, prefs=prefs, values=applied.with_live_of(new),
                      location=new.location or default_location)


# ── the contexts ────────────────────────────────────────────────────────────
class LiveContext(NamedTuple):
    """A context the change may reach: its id (None is the default context) and the values it follows from the session. A value the
    context's caller wrote for it is not in ``follows``."""

    context_id: Optional[str]
    follows: FrozenSet[str]


def follows(options: Mapping[str, Any], live: PersonaValues) -> FrozenSet[str]:
    """Which of ``timezone``, ``languages`` and ``location`` a context follows, from the options it was made with: a context follows the
    session in a field its caller did not write, or wrote as the session's own current value. (The other two of the five are not
    per context.) A value of its own is never touched by a change. A context behind a proxy of its own has the zone, the language and the
    position of THAT exit (`_udp_exit.own_proxy_context`), never the session's: it follows nothing."""
    if options.get("proxy"):
        return frozenset()
    out = set()
    zone = options.get("timezoneId") or options.get("timezone_id")
    if not zone or zone == live.timezone:
        out.add("timezone")
    locale = options.get("locale")
    if not locale or locale == live.languages[0] or locale == live.accept_languages:
        out.add("languages")
    geolocation = options.get("geolocation")
    if not geolocation or (live.location is not None and dict(geolocation) == live.location.as_override()):
        out.add("location")
    return frozenset(out)


def _addressed(context_id: Optional[str], params: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(params)
    if context_id is not None:
        out["browserContextId"] = context_id
    return out


def live_commands(change: LiveChange, contexts: Sequence[LiveContext]) -> List[Tuple[str, Dict[str, Any]]]:
    """The commands that carry ``change`` to the engine, in the order they are sent: ``Browser.applyPersonaLive`` (the fields of the
    contexts that follow the session, then the prefs: the engine applies them in one task) and, for a position, the existing
    ``Browser.setGeolocationOverride`` of each context that follows. Nothing for the keyboard: it is the client's."""
    commands: List[Tuple[str, Dict[str, Any]]] = []
    entries = []
    for context in contexts:
        entry: Dict[str, Any] = {}
        if "timezone" in change.fields and "timezone" in context.follows:
            entry["timezoneId"] = change.values.timezone
        if "languages" in change.fields and "languages" in context.follows:
            entry["locale"] = change.values.accept_languages
        if entry:
            entries.append(_addressed(context.context_id, entry))
    if entries or change.prefs:
        commands.append((APPLY_PERSONA_LIVE, {"contexts": entries, "prefs": dict(change.prefs)}))
    if "location" in change.fields and change.location is not None:
        for context in contexts:
            if "location" in context.follows:
                commands.append((SET_GEOLOCATION, _addressed(context.context_id, {"geolocation": change.location.as_override()})))
    return commands


# ── the state a client shares with its contexts ─────────────────────────────
class LiveState:
    """The values a session declares now: the ones of the launch until a change is applied, then the last accepted. Read by whoever makes
    a context (its defaults follow the session) and written by the watcher only."""

    def __init__(self, values: PersonaValues, default_location: Optional[Location] = None) -> None:
        self._lock = threading.Lock()
        self._values = values
        self.birth = values
        self.default_location = default_location

    @property
    def values(self) -> PersonaValues:
        with self._lock:
            return self._values

    def accept(self, values: PersonaValues) -> None:
        with self._lock:
            self._values = values

    def changed(self) -> bool:
        """Whether a change was applied since the launch."""
        return self.values != self.birth

    def defaults(self) -> Dict[str, Any]:
        """The values a context made now follows, in the names of a context's options (``timezoneId``, ``locale``, ``geolocation``). The
        same values the launch's own defaults carry: the zone, the first language and the position."""
        values = self.values
        out: Dict[str, Any] = {"timezoneId": values.timezone, "locale": values.languages[0]}
        location = values.location or self.default_location
        if location is not None:
            out["geolocation"] = location.as_override()
        return out

    def locale_list(self, options: Mapping[str, Any]) -> Optional[str]:
        """The list a context asking for the session's own language is given when the session's list is not the table's: after a change the
        file's list is the session's, even when it is not the one the first tag gives. None when the context's language is its own, or
        no change was applied (the table's answer, as before)."""
        if not self.changed():
            return None
        locale = options.get("locale")
        values = self.values
        if not locale or locale == values.languages[0] or locale == values.accept_languages:
            return values.accept_languages
        return None


#: The states of the sessions of this process by the token of the session (`process.SessionToken`): a client that makes a context
#: for a session reads the values the session declares now from here. Filled by the place that starts the watcher, emptied when it stops.
_STATES: Dict[str, LiveState] = {}
_STATES_LOCK = threading.Lock()


def register_state(token: str, state: LiveState) -> None:
    if token:
        with _STATES_LOCK:
            _STATES[token] = state


def unregister_state(token: str) -> None:
    with _STATES_LOCK:
        _STATES.pop(token, None)


def state_for(token: str) -> Optional[LiveState]:
    with _STATES_LOCK:
        return _STATES.get(token)


# ── the watcher ─────────────────────────────────────────────────────────────
class PersonaWatcher:
    """Looks at the file of a profile and hands a valid change of the five to ``apply``.

    A poll reads the file and compares the SHA-256 of its bytes with the last one looked at, so a file touched and not changed sends
    nothing and one saved twice inside the clock's resolution is not missed (see ``poll``). The thread is the client's own (a daemon
    thread of the process, no process of its own), started by the place that owns the connection and stopped with it.

    ``apply(change)`` sends the change; if it raises, the values stay as they were and the reason is logged: the person saves the file
    again to try again. The previous values are kept on any refusal.
    """

    def __init__(self, path, state: LiveState, apply: Callable[[LiveChange], None],
                 log: Optional[Callable[[str], None]] = None, interval: float = 1.0) -> None:
        self.path = Path(path)
        self.state = state
        self._apply = apply
        self._log = log or (lambda message: None)
        self.interval = interval
        self._digest: Optional[str] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._remember_file_as_it_is()

    def _remember_file_as_it_is(self) -> None:
        """What is in the file now is what the launch wrote: it is not a change."""
        try:
            self._digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        except OSError:
            self._digest = None

    def poll(self) -> Optional[LiveChange]:
        """One look. The change applied, or None (the file is the same, a fixed value moved, the file was refused, or the engine refused
        the change).

        ⛔ THE BYTES ARE READ AT EVERY LOOK, not only when the modification time moved: two saves inside the resolution of the file
        system's clock, with the same size (a value changed for another of the same length), leave the same time and the same size,
        and a look that trusted them missed the second one (measured: the same test failed in one run in three). The file is a few
        hundred bytes; the SHA-256 of what was read last is what says whether it changed."""
        try:
            data = self.path.read_bytes()
        except OSError:
            return None
        digest = hashlib.sha256(data).hexdigest()
        if digest == self._digest:
            return None
        self._digest = digest
        try:
            new = parse_persona(data)
        except PersonaFileError as exc:
            self._log("persona file refused, the previous values stay: %s" % exc)
            return None
        try:
            change = diff(self.state.values, new, default_location=self.state.default_location)
        except PersonaFileError as exc:
            self._log("persona file refused, the previous values stay: %s" % exc)
            return None
        if not change:
            return None
        try:
            self._apply(change)
        except Exception as exc:  # the engine refused it, or the browser is gone: the values stay
            self._log("persona change not applied, the previous values stay: %s" % exc)
            return None
        self.state.accept(change.values)
        return change

    def start(self) -> "PersonaWatcher":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="persona-file", daemon=True)
            self._thread.start()
        return self

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.poll()
            except Exception as exc:  # a watcher never ends the session
                self._log("persona file watcher: %s" % exc)

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
