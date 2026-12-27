"""The persona file: what a session declares, written in the profile, and the values a person may change while it runs.

A profile directory holds ``persona.json`` (beside ``invisible-seed.json``, outside ``chrome/``: no content process reads it). It is
written at every launch with the values the launch declared: the seed and the pin that make the machine, the values of the machine a
person may change (below) and the values of the session. While the browser runs the client looks at the file; a change to one of the
values of ``LIVE_FIELDS`` reaches the browser at once, and a change to any other value is not sent: it holds from the NEXT start.

THE VALUES THAT CHANGE WHILE THE BROWSER RUNS (``FIELDS``, the one table: field -> pins of the profile -> prefs):

* of the session, which the core decides again at every launch (from the exit or from the caller) and writes back: ``timezone``,
  ``languages`` (the pages: ``navigator.languages``, ``Accept-Language``, the default locale of ``Intl``), ``firefox_language``
  (``intl.locale.requested``: the build of the tag), ``keyboard`` (the input profiles the client types on), ``location`` (the position
  ``navigator.geolocation`` answers a page that was granted it, null for the exit's own);
* of the machine, which the next start READS back from the file (``pin_of_profile``): ``processors`` (``navigator.hardwareConcurrency``),
  ``canvas_noise_seed`` (ONE seed, ``zoom.stealth.fpp.hw_seed``: the noise of what a page draws with WebGL; canvas 2D and audio carry none),
  ``media_devices_delay_ms`` (how long the first ``enumerateDevices()`` takes: a time of the table with the fake devices, 0 with the real
  ones, which declare none), ``storage_quota_mb`` (``navigator.storage.estimate``),
  ``reduced_motion`` and ``reduced_transparency`` (the two media features), ``voices`` (the ``speechSynthesis`` voices; absent from
  the file unless it was written, and never computed by a change of language), and ``gpu`` (the GPU a page reads: its renderer, its vendor
  and its integer limits, together, as ONE pref, ``zoom.stealth.webgl.persona``).

THE FILE IS LOOKED AT BY ITS BYTES: a look reads it and compares its SHA-256 with the last one, at every look (``PersonaWatcher.poll``), because a
modification time and a size that did not move do not say that two saves inside the clock's resolution were one. The watcher belongs to a client
that holds a connection to the browser (``juggler.instance.launch``, the Playwright wrapper's server); ``launch.build_launch_plan`` starts no browser
connection and watches nothing: a change made while that browser runs holds from the next start.

Everything else the file holds (the seed, the pin, and what the machine's screen, scale, text, theme, fonts, codecs, desktop or
high-contrast settings are) is a constant of the machine: a change to it is not sent, and holds from the next start. ``gpu.device`` (the
device behind the GPU a page reads) and the feature status of the GPU are in that group too.

THE RULES OF A CHANGE, each with the test that holds it (``tests/test_persona_file.py``):

* A file that cannot be read, or that describes a machine no real one is (``_invariants.check_possible`` over the WHOLE machine the
  change makes: threads, family, quota, render seed), is refused as a whole, the previous values stay, and the reason goes to the log
  of the client (never to a page).
* So is a GPU that no real machine reads beside the running video decoder: what the browser declares it decodes is a codec of the machine,
  which holds from the next start, and a renderer stands for several devices that do not all decode AV1. The change is taken when a device
  of the new renderer that the whole machine admits declares what the running one declares, and refused when none does.
* Only the differences of the changeable values are sent, computed from the prefs the core composes for the old and the new values
  (``translate_profile_to_prefs``) and typed as the pref is (int, bool or string): a fixed value that was edited is not in the message.
* One message reaches the engine (``Browser.applyPersonaLive``): the context fields first, then the prefs of a closed list
  (``LIVE_PREFS``), in one task of the browser. A context that has a value of its own (one its caller wrote) is not touched.
* The client's own copy of a value (the keyboard its pages type on) is changed by the client, with no pref.

Nothing is read from the host: every value is the file's, which is the core's declaration or the person's.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import re
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from ._fpforge.declare import Pref
from ._fpforge.draw import check_seed
from ._zone_name import given_zone
from .prefs import NODES
from .prefs.desktop import quota_of_volume_kib
from ._webgl_personas import WEBGL_PERSONA_PREF, _gfx_devices, parse_webgl_persona, persona_for, webgl_persona_of
from ._waits import about_to_wait

#: The file, inside a profile directory.
PERSONA_FILE = "persona.json"

#: The version of the layout of the file: the one that is written and the one that is read (the file has not been published in another).
FORMAT = 1


class FieldSpec(NamedTuple):
    """What a changeable value is in the core: the keys of the profile's pin it is (the machine fields), and the prefs that follow it."""

    pins: Tuple[str, ...]
    prefs: Tuple[str, ...]


def _field(name: str, *pins: str) -> Tuple[str, FieldSpec]:
    """The row of the field `name`: its pin keys, and the prefs whose node says `live=name`."""
    return name, FieldSpec(pins, tuple(n.name for n in NODES if isinstance(n, Pref) and n.live == name))


#: THE TABLE of the values that change while the browser runs: field of the file -> pin keys of the profile -> prefs the browser is told
#: (each pref says its field where it is declared, in `invisible_core.prefs`). ``LIVE_FIELDS``, ``PREF_FIELD`` and ``LIVE_PREFS`` are read
#: from it, and so is the list of the machine's pins the next start reads.
FIELDS: Mapping[str, FieldSpec] = dict((
    _field("timezone"),
    _field("languages"),
    _field("firefox_language"),
    _field("keyboard"),
    _field("location"),
    _field("processors", "hardware.concurrency"),
    _field("canvas_noise_seed", "webgl.render_noise_seed"),
    _field("media_devices_delay_ms", "hardware.media_enumeration_ms"),
    _field("storage_quota_mb", "hardware.storage_quota_mb"),
    _field("reduced_motion", "hardware.reduced_motion"),
    _field("reduced_transparency", "hardware.reduced_transparency"),
    _field("voices", "hardware.voices"),
    _field("gpu", "gpu.renderer", "gpu.vendor"),
))

_NO_ROW = sorted(n.name for n in NODES if isinstance(n, Pref) and n.live and n.live not in FIELDS)
if _NO_ROW:
    raise ValueError("prefs declared live for a field the persona file does not have: %s" % ", ".join(_NO_ROW))

#: THE VALUES that change while the browser runs, and nothing else.
LIVE_FIELDS = tuple(FIELDS)

#: The fields that are values of the machine (every changeable field but the five of the session): the next start reads them back from the file as
#: the pin of the profile (``pin_of_profile``: each one is a field of the profile, the two media features and the GPU among them), and while the
#: browser runs a change of them is sent as the prefs the table names.
MACHINE_FIELDS = tuple(name for name in LIVE_FIELDS if name not in
                       ("timezone", "languages", "firefox_language", "keyboard", "location"))

#: The profile's pin keys that a field of the file stands for: the file's own ``pin`` never holds them (one place for each value).
MACHINE_PINS = frozenset(key for spec in FIELDS.values() for key in spec.pins)

#: The prefs the browser accepts in ``Browser.applyPersonaLive`` (a closed list: the engine refuses any other name), and the value of the file
#: each one follows. Read from ``FIELDS``; the engine's list and this one are the same names (``interfaccia.md`` of the work).
PREF_FIELD: Mapping[str, str] = {pref: name for name, spec in FIELDS.items() for pref in spec.prefs}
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


class PersonaFileError(ValueError):
    """The file cannot be used: unreadable, malformed, or a machine no real one is. The message says which and why."""


class MachineNotDeclared(PersonaFileError):
    """The prefs of a launch hold no value for a field of the machine: they were not composed from a profile (a caller wrote them by hand),
    so there is no machine to describe and no file to write."""


class Location(NamedTuple):
    latitude: float
    longitude: float
    accuracy: float

    def as_override(self) -> Dict[str, float]:
        """The ``geolocation`` object of ``Browser.setGeolocationOverride``: exactly these three keys."""
        return {"latitude": self.latitude, "longitude": self.longitude, "accuracy": self.accuracy}


class Gpu(NamedTuple):
    """The GPU a page reads (``getParameter(RENDERER)``, ``UNMASKED_VENDOR_WEBGL``, the integer limits): the three values that change together, in
    ONE pref (``_webgl_personas.WEBGL_PERSONA_PREF``). The device behind them (``gpu.device``) and the blocklist outcome of the graphics features
    (``zoom.stealth.gfx.feature_status``) are NOT here: they hold from the next start."""

    renderer: str
    vendor: str
    int_params: str

    def as_json(self) -> Dict[str, str]:
        return self._asdict()


@dataclass(frozen=True)
class PersonaValues:
    """Every value the file holds. ``seed`` and ``pin`` make the machine and are fixed while the browser runs; the rest is ``LIVE_FIELDS``.
    Every value of the machine is written by a launch and is there in a file that is read, but the voices: they are written only when the launch
    pinned them, and a ``voices`` that is None was not written (it is not looked at, and stays as it is). ``location`` None is the exit's own."""

    seed: int
    pin: Mapping[str, Any]
    timezone: str
    languages: Tuple[str, ...]
    firefox_language: str
    keyboard: str
    location: Optional[Location]
    processors: int
    canvas_noise_seed: int
    media_devices_delay_ms: int
    storage_quota_mb: int
    reduced_motion: bool
    reduced_transparency: bool
    gpu: Gpu
    voices: Optional[str] = None
    #: The viewport the launch asked for, ``{"width", "height"}`` in CSS pixels, or None: it chooses the screen of the machine
    #: (``generate_profile(seed, viewport=)``), so the machine of these values is made with it (``machine_profile``). It is a fact of the launch,
    #: not of the file: never written, never read, and not part of what two values are compared by (the file a launch writes is read back as the
    #: same values).
    viewport: Optional[Mapping[str, int]] = dataclasses.field(default=None, compare=False)
    #: The country of the exit as the launch knew it, or "": the languages of the file take their regional format from there
    #: (``SessionLocale.regional``). A fact of the launch, as ``viewport`` is: never written, never read, never compared.
    exit_country: str = dataclasses.field(default="", compare=False)

    def live(self) -> Dict[str, Any]:
        """The changeable values, by name."""
        return {name: getattr(self, name) for name in LIVE_FIELDS}

    def with_live_of(self, other: "PersonaValues") -> "PersonaValues":
        """These values with the changeable ones of ``other``: the fixed values stay, and so do the voices ``other`` did not write. The
        position is the one value whose None means something (the exit's own)."""
        changes = {name: getattr(other, name) for name in LIVE_FIELDS
                   if name == "location" or getattr(other, name) is not None}
        return dataclasses.replace(self, **changes)

    @property
    def accept_languages(self) -> str:
        """The list as the prefs take it (``SessionLocale.accept_languages``)."""
        return ", ".join(self.languages)

    def machine_pin(self) -> Dict[str, Any]:
        """The pin of the profile that the machine's values written in the file stand for."""
        return _pins_of(self)

    def to_json(self) -> Dict[str, Any]:
        doc: Dict[str, Any] = {
            "format": FORMAT, "seed": self.seed, "pin": dict(self.pin), "timezone": self.timezone,
            "languages": list(self.languages), "firefox_language": self.firefox_language, "keyboard": self.keyboard,
            "location": None if self.location is None else self.location._asdict(),
        }
        for name in MACHINE_FIELDS:
            value = getattr(self, name)
            if value is None and name == "voices":
                continue
            doc[name] = value.as_json() if isinstance(value, Gpu) else value
        return doc


@dataclass(frozen=True)
class Machine:
    """What a file says of the MACHINE alone: the seed, the pin and the machine's values it holds. The next start reads this and nothing else of
    the file: the session's values (zone, languages, keyboard, position) are decided again by every launch, so a reading for the machine
    has no session value to hold, and none to be mistaken for the session's."""

    seed: int
    pin: Mapping[str, Any]
    processors: int
    canvas_noise_seed: int
    media_devices_delay_ms: int
    storage_quota_mb: int
    reduced_motion: bool
    reduced_transparency: bool
    gpu: Gpu
    voices: Optional[str] = None

    def machine_pin(self) -> Dict[str, Any]:
        """The pin of the profile that the machine's values written in the file stand for."""
        return _pins_of(self)


def _pins_of(machine: Any) -> Dict[str, Any]:
    """The pin of the profile for the machine's values of ``machine`` (a ``Machine`` or ``PersonaValues``) that were written: the GPU pins its
    renderer and its vendor (the integer parameters follow from the persona they name), every other value its one key. The media time 0
    says "real devices, no time declared": it is no time of the table, so it pins nothing."""
    pin: Dict[str, Any] = {}
    for name in MACHINE_FIELDS:
        value = getattr(machine, name)
        if value is None or (name == "media_devices_delay_ms" and value == 0):
            continue
        if isinstance(value, Gpu):
            pin.update({"gpu.renderer": value.renderer, "gpu.vendor": value.vendor})
        else:
            pin[FIELDS[name].pins[0]] = value
    return pin


# ── the values of a launch, and the file ────────────────────────────────────
def values_of_launch(prefs: Mapping[str, Any], *, seed: int, pin: Optional[Mapping[str, Any]] = None,
                     location: Optional[Mapping[str, float]] = None, keyboard: Optional[str] = None,
                     viewport: Optional[Mapping[str, int]] = None) -> PersonaValues:
    """The values a launch declares, read from the prefs it composed (the state the browser really starts with, not a second
    computation of it). The machine's values the file stands for are taken out of the pin (they are written once, in their own field), and
    the voices are written only when the pin named them. Every other value of the machine is written as the prefs have it (a launch with real
    devices has a media time of 0: no time declared, and no pin), so the file a launch writes is a file that is read back as the same values; a pref that is
    missing is a ``MachineNotDeclared``. ``viewport`` is the one the launch asked for (it chose the screen): the values keep it for the machine
    they validate, and the file does not hold it."""
    from ._locale import EXIT_COUNTRY_PREF
    from .juggler.keyboard import KEYBOARD_LAYOUT_PREF, profiles_pref
    pin = dict(pin or {})
    accept = str(prefs.get("intl.accept_languages") or "")
    languages = tuple(t.strip() for t in accept.split(",") if t.strip())
    layout = keyboard or prefs.get(KEYBOARD_LAYOUT_PREF) or profiles_pref(accept)

    def read(name: str, kind: Callable[[Any], Any]) -> Any:
        pref = FIELDS[name].prefs[0]
        if prefs.get(pref) is None:
            raise MachineNotDeclared("the prefs of the launch hold no %s" % pref)
        return kind(prefs[pref])

    if not prefs.get(WEBGL_PERSONA_PREF):
        raise MachineNotDeclared("the prefs of the launch hold no %s" % WEBGL_PERSONA_PREF)
    return PersonaValues(
        seed=check_seed(seed), pin={k: v for k, v in pin.items() if k not in MACHINE_PINS},
        timezone=str(prefs.get("juggler.timezone.override") or ""),
        languages=languages, firefox_language=str(prefs.get("intl.locale.requested") or ""), keyboard=str(layout),
        location=_location_of(location) if location else None,
        processors=read("processors", int), canvas_noise_seed=read("canvas_noise_seed", int),
        media_devices_delay_ms=read("media_devices_delay_ms", int), storage_quota_mb=read("storage_quota_mb", quota_of_volume_kib),
        reduced_motion=read("reduced_motion", bool), reduced_transparency=read("reduced_transparency", bool),
        voices=read("voices", str) if "hardware.voices" in pin else None,
        gpu=Gpu(**parse_webgl_persona(prefs[WEBGL_PERSONA_PREF])),
        viewport=None if viewport is None else dict(viewport),
        exit_country=str(prefs.get(EXIT_COUNTRY_PREF) or ""))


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


def persona_bytes(values: PersonaValues) -> bytes:
    """The bytes of the file for these values, with LF."""
    return (json.dumps(values.to_json(), indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write_persona(profile_dir, values: PersonaValues) -> Path:
    """Write the file at a launch, whole and at once (a reader never sees half of it): to a neighbour, then renamed. Bytes with LF."""
    path = persona_path(profile_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = persona_bytes(values)
    tmp = path.with_name(PERSONA_FILE + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return path


def take_persona(prefs: Mapping[str, Any]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """``(the prefs without the persona key, what it carried)``. The key never reaches ``user.js``; what it carries is
    ``{"seed", "pin", "location"}`` and, when the launch asked for one, ``"viewport"``, as the launcher declared them, or None."""
    rest = dict(prefs)
    raw = rest.pop(PERSONA_PREF, None)
    if raw is None:
        return rest, None
    try:
        carried = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        raise PersonaFileError("the persona the launcher declared cannot be read") from None
    return rest, carried


def persona_pref(seed: int, pin: Optional[Mapping[str, Any]], location: Optional[Mapping[str, float]],
                 viewport: Optional[Mapping[str, int]] = None) -> str:
    """The value of ``PERSONA_PREF`` for a launcher: what the place that writes the file cannot read from the prefs. ``viewport`` is the one
    the launch asked for, ``{"width", "height"}`` in CSS pixels: it chose the screen, and the machine the file validates is made with it
    (``machine_profile``). A launch with no viewport declares what it declared before (no key)."""
    carried: Dict[str, Any] = {"seed": check_seed(seed), "pin": dict(pin or {}), "location": dict(location) if location else None}
    if viewport is not None:
        carried["viewport"] = dict(viewport)
    return json.dumps(carried, sort_keys=True)


# ── the machine a dict of prefs declares, for a launch that composed none ────
#: Written by ``get_default_stealth_prefs`` beside the prefs: what made the machine (the seed, the pin, the viewport) and the names the
#: caller's ``extra_prefs`` wrote over it. A server that is given those prefs and no session composes the rest of the SAME machine from it
#: (the screen it holds a viewport to, the Windows version and the network of the environment), and takes the key out before ``user.js``.
MACHINE_PREF = "invisible.server.machine"
#: The pref every machine declares: a dict that holds it was composed from a seed.
_SEEDED_PREF = "zoom.stealth.fpp.hw_seed"
#: The voices: the language's, unless a ``hardware.voices`` pin holds them, and then they are the machine's.
VOICES_PREF = "zoom.stealth.voices.list"
#: What the session's language and zone write, and not the machine: the only prefs of ``translate_profile_to_prefs`` that change with them.
SESSION_LOCALE_PREFS = frozenset({
    "intl.accept_languages", "intl.locale.requested", "invisible.server.keyboard_layout", "juggler.locale.override",
    "juggler.locale.regional", "invisible.server.exit_country", "juggler.timezone.override", VOICES_PREF})
_REGENERATE = "compose the prefs again with get_default_stealth_prefs of this version of invisible_core (%s)"


def machine_pref(seed: int, pin: Optional[Mapping[str, Any]], viewport: Optional[Mapping[str, int]],
                 extra_prefs: Optional[Mapping[str, Any]] = None) -> str:
    """The value of ``MACHINE_PREF``."""
    return json.dumps({"seed": check_seed(seed), "pin": dict(pin or {}),
                       "viewport": None if viewport is None else dict(viewport),
                       "override": sorted(extra_prefs or {})}, sort_keys=True)


def take_machine(prefs: Mapping[str, Any]) -> Tuple[Dict[str, Any], Optional[Tuple[int, Optional[Dict[str, Any]], Optional[Dict[str, int]]]]]:
    """``(the prefs without the machine key, (seed, pin, viewport))``, or ``(prefs, None)`` for prefs that declare no machine (none of a
    seed). A ``PersonaFileError`` for a machine that cannot be composed again: prefs with a seeded machine and no key, a key that cannot be
    read, or prefs that are not the ones this version composes for that seed, pin and viewport (the names the caller wrote over the
    machine, ``extra_prefs``, excepted). Starts nothing and asks nothing of the network."""
    from . import __version__
    from ._fpforge import generate_profile
    from ._fpforge.profile import VOICES, VOICES_BY_LANGUAGE
    from .prefs import translate_profile_to_prefs
    rest = dict(prefs)
    raw = rest.pop(MACHINE_PREF, None)
    if raw is None:
        if _SEEDED_PREF in rest:
            raise PersonaFileError(
                "these prefs declare a machine drawn from a seed and do not say which one (no %s): %s" % (MACHINE_PREF, _REGENERATE % __version__))
        return rest, None
    try:
        key = json.loads(raw)
        if set(key) != {"seed", "pin", "viewport", "override"}:
            raise ValueError("its fields are %s" % sorted(key))
        seed, pin, viewport, override = check_seed(key["seed"]), key["pin"] or None, key["viewport"], frozenset(key["override"])
        profile = generate_profile(seed, pin=pin, viewport=viewport)
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        raise PersonaFileError("%s cannot be read (%s): %s" % (MACHINE_PREF, exc, _REGENERATE % __version__)) from None
    declared = translate_profile_to_prefs(profile, timezone="UTC")
    of_a_language = not profile.hardware.voices and rest.get(VOICES_PREF) in {VOICES, *VOICES_BY_LANGUAGE.values()}
    session = SESSION_LOCALE_PREFS if of_a_language else SESSION_LOCALE_PREFS - {VOICES_PREF}
    other = sorted(name for name, value in declared.items()
                   if name not in override and name not in session and rest.get(name) != value)
    if other:
        raise PersonaFileError(
            "these prefs are not the machine %s names (%d prefs differ, the first %s): %s"
            % (MACHINE_PREF, len(other), other[0], _REGENERATE % __version__))
    return rest, (seed, pin, viewport)


def values_from_declaration(prefs: Mapping[str, Any], carried: Optional[Mapping[str, Any]], *,
                            seed: Optional[int] = None, keyboard: Optional[str] = None) -> Optional[PersonaValues]:
    """The values of a launch from its prefs and what the launcher carried (``take_persona``); None when there is no seed to
    declare, or the prefs hold no machine (a launch that composed no session, or prefs a caller wrote by hand: nothing is written, since a
    file with no value of the machine is a file the next start cannot read). None too when the machine the prefs declare is one the reader refuses."""
    carried = carried or {}
    which = carried.get("seed", seed)
    if which is None:
        return None
    check_seed(which)
    try:
        values = values_of_launch(prefs, seed=which, pin=carried.get("pin"), location=carried.get("location"), keyboard=keyboard,
                                  viewport=carried.get("viewport"))
    except MachineNotDeclared:
        return None
    except (ValueError, TypeError) as exc:
        return _refused_declaration("a pref of the machine holds a value of no type the file has: %s" % exc)
    # The file a launch writes is a file the next start reads: the machine of these values goes through the reader's own checks (each value of
    # the machine, then the machine whole, ``machine_profile``). Prefs a caller wrote by hand can say a machine that is none (a thread count no
    # processor has, 0 beside the fake devices): no file is written for it, as for prefs that hold no machine, and the reason is said once.
    try:
        _machine_of(json.loads(json.dumps(values.to_json())))
        machine_profile(values)
    except (PersonaFileError, ValueError) as exc:
        return _refused_declaration(str(exc))
    return values


def _refused_declaration(reason: str) -> None:
    print("invisible_core: no persona file is written, the machine these prefs declare is not one a start can make again: %s" % reason,
          file=sys.stderr)
    return None


def _machine_value(name: str, value: Any) -> Any:
    """A value of the machine as the file writes it, or a PersonaFileError: its type, and the set of values the core already has for it
    (the table of the thread counts, the table of the media delay, the voices of the languages). The rest of its domain is the invariants'
    (``check_possible``, over the whole machine: even, family, quota)."""
    from ._fpforge.generate import TABLES
    from ._fpforge.profile import VOICES, VOICES_BY_LANGUAGE
    if name in ("reduced_motion", "reduced_transparency"):
        if type(value) is not bool:
            raise PersonaFileError("%s must be true or false, got %r" % (name, value))
        return value
    if name == "gpu":
        if not isinstance(value, dict) or set(value) != {"renderer", "vendor", "int_params"} or not all(
                isinstance(v, str) and v for v in value.values()):
            raise PersonaFileError("gpu must be exactly {renderer, vendor, int_params}, each a text, got %r" % (value,))
        _check_antialiasing(value["int_params"])
        persona = persona_for(value["renderer"], value["vendor"])
        if persona is None or webgl_persona_of(persona) != "renderer=%s\nvendor=%s\nint_params=%s" % (
                value["renderer"], value["vendor"], value["int_params"]):
            raise PersonaFileError("gpu: no GPU of the pool declares this renderer, this vendor and these integer parameters together "
                                   "(the three are one persona, and a name beside the parameters of another GPU is what a page tells apart)")
        return Gpu(**value)
    if name == "voices":
        _check_voice_records(value)
        if not isinstance(value, str) or value not in {VOICES, *VOICES_BY_LANGUAGE.values()}:
            raise PersonaFileError("voices must be the voices of one language of the table (`voices_for`), got %r" % (value,))
        return value
    if type(value) is not int:
        raise PersonaFileError("%s must be a whole number, got %r" % (name, value))
    if name == "processors":
        known = {o.value for options in TABLES["threads"].options.values() for o in options}
        if value not in known:
            raise PersonaFileError("processors %r is a thread count no processor of the table has (%s)" % (value, sorted(known)))
    elif name == "media_devices_delay_ms":
        # 0 is what a launch with real devices writes (the `fake_media_devices` nodes of `prefs.media`: no time declared); `_check_media_devices` says whether it fits the pin
        if value != 0 and value not in {o.value for o in TABLES["media_enumeration_ms"].rows([])}:
            raise PersonaFileError("media_devices_delay_ms %r is not 0 (real devices) or a time of the table of the first enumeration" % (value,))
    return value


#: ``MAX_SAMPLES`` (0x8D57), the most samples a multisampled WebGL2 renderbuffer has: the antialiasing a page can ask for.
MAX_SAMPLES_ENUM = "36183"


def _check_antialiasing(int_params: str) -> None:
    """The integer parameters of a GPU hold ``36183|M`` (``MAX_SAMPLES``) with M a power of two from 4 to 32: the antialiasing of a GPU with a
    Direct3D 11 device. 32 is the ceiling of ANGLE on Direct3D 11 (`renderer11_utils.cpp:121-142`); the set 4, 8, 16, 32 is a choice of the product
    (the pool declares 8 and 16, the retail measured 8; 4 and 32 are allowed and not measured). A GPU with no such entry, or another M, is refused whole."""
    samples = [part.partition("|")[2] for part in int_params.split(",") if part.partition("|")[0] == MAX_SAMPLES_ENUM]
    if len(samples) != 1:
        raise PersonaFileError("gpu: the integer parameters hold %d entries %s|M (MAX_SAMPLES), and a GPU holds exactly one" % (len(samples), MAX_SAMPLES_ENUM))
    try:
        m = int(samples[0])
    except ValueError:
        m = 0
    if m not in (4, 8, 16, 32):
        raise PersonaFileError("gpu: %s|%s is not a power of two from 4 to 32 (the antialiasing of a Windows GPU)" % (MAX_SAMPLES_ENUM, samples[0]))


def _check_voice_records(value: Any) -> None:
    """A voice list no Windows retail gives is refused with the reason, before the table is looked at: an empty list, and a record that is the
    default voice (``default`` 1) or not a local one (``localService`` 0). The SAPI service of Firefox registers every voice local
    (``dom/media/webspeech/synth/windows/SapiService.cpp:315-316``, ``AddVoice(..., true, true)``) and sets no default voice."""
    if not isinstance(value, str) or not value:
        raise PersonaFileError("voices must be the voices of one language of the table (`voices_for`), and not an empty list, got %r" % (value,))
    for record in value.split(","):
        fields = record.split("|")
        if len(fields) != 4:
            continue  # the table decides what a record is
        if fields[2] != "0":
            raise PersonaFileError("voices: %r is the default voice, and no Windows retail has one (default is 0)" % (record,))
        if fields[3] != "1":
            raise PersonaFileError("voices: %r is not a local voice, and every voice of a Windows retail is (localService is 1)" % (record,))


def _check_media_devices(pin: Mapping[str, Any], delay_ms: int) -> None:
    """The media time and the devices of the pin are one machine: real devices (``hardware.fake_media_devices`` false in the pin) declare no time,
    0, and the fake ones, which every pin without that key keeps, have a time of the table of the first enumeration (never 0). A pair that is not
    one is no machine: the engine would ask the host's audio for the one, and would wait a time no real device has for the other."""
    from ._fpforge.profile import FAKE_MEDIA_DEVICES
    real = pin.get("hardware.fake_media_devices", FAKE_MEDIA_DEVICES) is False
    if real and delay_ms != 0:
        raise PersonaFileError("media_devices_delay_ms %r is a time of the fake devices, and the pin declares the real ones, which declare no "
                               "time (0)" % (delay_ms,))
    if not real and delay_ms == 0:
        raise PersonaFileError("media_devices_delay_ms 0 declares real devices, and the pin keeps the fake ones (the engine would ask the "
                               "host's audio)")


_BASE_KEYS = frozenset(("format", "seed", "pin", "timezone", "languages", "firefox_language", "keyboard", "location"))
_OPTIONAL_KEYS = frozenset(("voices",))


def _json_doc(data: bytes) -> Dict[str, Any]:
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PersonaFileError("the persona file is not JSON: %s" % exc) from None
    if not isinstance(doc, dict):
        raise PersonaFileError("the persona file must hold one object")
    if doc.get("format") != FORMAT:
        raise PersonaFileError("format %r is not the format this core reads (%s)" % (doc.get("format"), FORMAT))
    machine = frozenset(MACHINE_FIELDS) - _OPTIONAL_KEYS
    allowed = _BASE_KEYS | frozenset(MACHINE_FIELDS)
    unknown = sorted(set(doc) - allowed)
    missing = sorted((_BASE_KEYS | machine) - set(doc))
    if unknown or missing:
        raise PersonaFileError("the persona file has %s%s%s" % (
            "unknown keys %s" % unknown if unknown else "", " and " if unknown and missing else "",
            "no %s" % missing if missing else ""))
    return doc


def _machine_of(doc: Mapping[str, Any]) -> Machine:
    """The seed, the pin and the machine's values of a document whose keys were checked, or a PersonaFileError saying which is wrong."""
    try:
        seed = check_seed(doc["seed"])
    except ValueError as exc:
        raise PersonaFileError("seed: %s" % exc) from None
    pin = doc["pin"]
    if not isinstance(pin, dict) or not all(isinstance(k, str) for k in pin):
        raise PersonaFileError("pin must be an object of names and values")
    stood_for = sorted(set(pin) & MACHINE_PINS)
    if stood_for:
        raise PersonaFileError("pin names %s, which the file holds in their own fields" % stood_for)
    machine = {name: _machine_value(name, doc[name]) for name in MACHINE_FIELDS if name in doc}
    if "media_devices_delay_ms" in machine:
        _check_media_devices(pin, machine["media_devices_delay_ms"])
    return Machine(seed, dict(pin), **machine)


def parse_persona(data: bytes) -> PersonaValues:
    """The values in the bytes of a file, or a ``PersonaFileError`` saying what is wrong. A machine no real one is (the
    seed, the pin and the machine's values refused by ``_invariants.check_possible``) is refused here, with the invariant it breaks."""
    doc = _json_doc(data)
    machine = _machine_of(doc)
    zone = doc["timezone"]
    if not isinstance(zone, str) or not zone:
        raise PersonaFileError("timezone must be an IANA zone name")
    try:
        zone = given_zone(zone)     # the spelling a context that follows the file is given
    except ValueError as exc:
        raise PersonaFileError(str(exc)) from None
    languages = doc["languages"]
    if (not isinstance(languages, list) or not languages
            or not all(isinstance(t, str) and _TAG.match(t) for t in languages)):
        raise PersonaFileError("languages must be a non-empty list of language tags, got %r" % (languages,))
    firefox = doc["firefox_language"]
    from ._locale import _has_a_build
    if not isinstance(firefox, str) or not _TAG.match(firefox) or not _has_a_build(firefox):
        raise PersonaFileError("firefox_language must be the tag of a language a Firefox build speaks (such as \"de\" or \"es-MX\"), "
                               "got %r" % (firefox,))
    keyboard = doc["keyboard"]
    _check_keyboard(keyboard)
    location = None if doc["location"] is None else _location_of(doc["location"])
    values = PersonaValues(machine.seed, dict(machine.pin), zone, tuple(languages), firefox, keyboard, location,
                           **{name: getattr(machine, name) for name in MACHINE_FIELDS})
    live_prefs(values)          # the machine is made, and the invariants read over it whole
    return values


# ── the next start ──────────────────────────────────────────────────────────
def read_machine(profile_dir) -> Optional[Machine]:
    """The machine a profile's persona file describes (the seed, the pin and the machine's values), or None when the profile has none. A
    file that cannot be read is a ``PersonaFileError`` naming the file: the next start does not guess what the person meant. The session's
    values in it are not read at all (see ``Machine``); the machine they make is validated whole by ``generate_profile`` when the start
    makes it, with the values as the pin."""
    path = persona_path(profile_dir)
    if not path.is_file():
        return None
    try:
        return _machine_of(_json_doc(path.read_bytes()))
    except (OSError, PersonaFileError) as exc:
        raise PersonaFileError("%s: %s; fix it, or delete it to start the profile again with the seed it records" % (path, exc)) from None


def recorded_seed(profile_dir) -> Optional[int]:
    """The seed the persona file of a profile records, or None when there is no file: the seed is the file's first, and
    ``invisible-seed.json`` (the profiles of before it) the next. A seed that is not one is refused, as the other file refuses it."""
    path = persona_path(profile_dir)
    if not path.is_file():
        return None
    try:
        return check_seed(json.loads(path.read_bytes().decode("utf-8"))["seed"])
    except (OSError, UnicodeDecodeError, KeyError, TypeError, ValueError) as exc:
        raise PersonaFileError("%s: %s; fix it, or use a new profile directory" % (path, exc)) from None


def pin_of_profile(profile_dir, caller_pin: Optional[Mapping[str, Any]] = None, *,
                   seed: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """The pin a start makes the profile with: what the profile's persona file holds (its pin and the values of the machine it stands for,
    the person's edits among them), and the pin the caller gave, which wins. The file of another seed than ``seed`` describes another
    machine and is not read. None when there is nothing to pin."""
    merged: Dict[str, Any] = {}
    if profile_dir is not None:
        values = read_machine(profile_dir)
        if values is not None and (seed is None or values.seed == seed):
            merged.update(values.pin)
            merged.update(values.machine_pin())
    merged.update(caller_pin or {})
    return merged or (dict(caller_pin) if caller_pin is not None else None)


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


def machine_profile(values: PersonaValues):
    """The profile of the machine these values describe: the seed and the pin, and the values of the machine the file holds as pins. A pin
    makes ``generate_profile`` read the invariants (``check_possible``) over the WHOLE machine, so a thread count that no processor of the
    GPU's family has, a quota over the cap or a seed no one measured clean is a ValueError here. The device behind a GPU is the seed's own
    draw for that GPU (it holds from the next start), so a GPU with processors of another family is refused here, as a start would refuse it.
    No field of the screen has the GPU as a parent, so a new GPU leaves the screen of the running machine as it is. The viewport the launch asked
    for chose that screen, so the machine is made with it: without it the seed and the pin draw another screen than the one the launch declared."""
    from ._fpforge import generate_profile
    _check_media_devices(values.pin, values.media_devices_delay_ms)
    pin = {**values.pin, **values.machine_pin()}
    return generate_profile(values.seed, pin=pin or None, viewport=values.viewport)


#: What the browser declares its video decoder takes: it comes from the device behind the GPU, and like every codec it holds from the next start.
_VIDEO_DECODER_PREFS = ("zoom.stealth.media.decode_support", "zoom.stealth.media.decoding_info")


def live_prefs(values: PersonaValues) -> Dict[str, Any]:
    """The prefs of ``LIVE_PREFS`` for these values, out of ``_composed_prefs``."""
    prefs = _composed_prefs(values)
    return {name: prefs[name] for name in LIVE_PREFS}


def _composed_prefs(values: PersonaValues) -> Dict[str, Any]:
    """Every pref for these values, from the composition the launch uses (``translate_profile_to_prefs``) and nothing after
    it: the zone through ``prefs.session.asked`` (refuses a name that is not an IANA zone), the language lists and the language of Firefox through
    ``prefs.session`` (the session's locale carries both), and the machine's values through the profile they pin (each pref is written by
    ``prefs`` from its own field). The voices follow the file only when it wrote them: a change of language never gives the pref a new
    value of its own (``diff`` sends the prefs of the fields that changed)."""
    from ._locale import SessionLocale
    from .prefs import translate_profile_to_prefs
    try:
        profile = machine_profile(values)
        locale = SessionLocale(tuple(values.languages), firefox_language=values.firefox_language,
                               country=values.exit_country or None)
        prefs = translate_profile_to_prefs(profile, locale=locale, timezone=values.timezone)
    except (ValueError, KeyError, TypeError) as exc:
        raise PersonaFileError(str(exc)) from None
    # A change says the regional format also where a launch leaves it out: the browser holds the one of the languages before it.
    prefs.setdefault("juggler.locale.regional", locale.regional)
    return prefs


# ── a change ────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class LiveChange:
    """What differs between two sets of values, among the changeable ones and only them."""

    fields: Tuple[str, ...]
    prefs: Mapping[str, Any]
    values: PersonaValues
    #: The effective position of a context that follows the session: the file's, else the exit's own (``default_location``).
    location: Optional[Location] = None

    def __bool__(self) -> bool:
        return bool(self.fields)


def _read_beside(values: PersonaValues, running: Mapping[str, Any]) -> bool:
    """Whether a real machine reads the GPU of ``values`` beside the video decoder ``running`` declares: a device of that renderer that the
    whole machine takes (``check_possible``: its processors belong to the device's family) and that declares the same."""
    for device in _gfx_devices()[values.gpu.renderer]:
        try:
            prefs = _composed_prefs(dataclasses.replace(values, pin={**values.pin, "gpu.device": device["label"]}))
        except PersonaFileError:
            continue
        if all(prefs[name] == running[name] for name in _VIDEO_DECODER_PREFS):
            return True
    return False


def diff(applied: PersonaValues, new: PersonaValues, *, default_location: Optional[Location] = None) -> LiveChange:
    """The change from ``applied`` to ``new``. The machine it is computed for is the applied one (its seed and its pin: a fixed value that
    was edited is not looked at) with the changeable values of ``new``, validated whole (``check_possible``): a change that makes an
    impossible machine is refused with the invariant it breaks. Of the changeable values, only a field that differs is named, and only
    the prefs of those fields whose value (composed for each of the two) differs are in the message. A value ``new`` did not write is
    not a change. A GPU that no device of the machine can read beside the running video decoder is refused: the decoder holds from the next
    start."""
    effective = applied.with_live_of(new)
    fields = tuple(name for name in LIVE_FIELDS if getattr(applied, name) != getattr(effective, name))
    old_prefs, new_prefs = _composed_prefs(applied), _composed_prefs(effective)
    if any(old_prefs[name] != new_prefs[name] for name in _VIDEO_DECODER_PREFS) and not _read_beside(effective, old_prefs):
        raise PersonaFileError("no device behind the GPU %r decodes AV1 as %r does on this machine, and what the browser decodes holds from "
                               "the next start: the GPU stays while this browser runs" % (effective.gpu.renderer, applied.gpu.renderer))
    prefs = {name: new_prefs[name] for name in LIVE_PREFS
             if PREF_FIELD[name] in fields and new_prefs[name] != old_prefs[name]}
    return LiveChange(fields=fields, prefs=prefs, values=effective, location=effective.location or default_location)


# ── the contexts ────────────────────────────────────────────────────────────
class LiveContext(NamedTuple):
    """A context the change may reach: its id (None is the default context) and the values it follows from the session. A field the
    context's caller wrote when it was born is the caller's and is not in ``follows`` (``follows()``)."""

    context_id: Optional[str]
    follows: FrozenSet[str]


def follows(options: Mapping[str, Any]) -> FrozenSet[str]:
    """Which of ``timezone``, ``languages`` and ``location`` a context follows, from the options it was born with. One rule: a field present in
    those options was written by the caller and is the caller's, whatever its value (also the very value the session has); a field that is
    absent follows the session. (The other fields of the table are not per context: the keyboard is the client's, the language of Firefox and
    the machine's values are the browser's.) A value of its own is never touched by a change. A context behind a proxy of its own has the
    zone, the language and the position of THAT exit (`_udp_exit.own_proxy_context`), never the session's: it follows nothing."""
    if options.get("proxy"):
        return frozenset()
    out = set()
    if not (options.get("timezoneId") or options.get("timezone_id")):
        out.add("timezone")
    if not options.get("locale"):
        out.add("languages")
    if not options.get("geolocation"):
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
        #: ⛔ THE ONE LOCK OF "MAKE A CONTEXT" AND "APPLY A CHANGE". A context is made from the values the session declares (``follows``, then
        #: its options) and is put in the list a change walks (``contexts.append``); a change is sent to the contexts of that list, and the
        #: values are accepted after it. A change that came between two of these steps found a context that was not in the list yet (it kept the
        #: old values for good) or took values that were already the new ones for a context whose options were the old ones. The client that
        #: makes contexts holds it from ``follows`` to ``append``, and the watcher holds it from the send to ``accept`` (``PersonaWatcher.poll``).
        self.exclusive = threading.RLock()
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
        """The values the session declares now, in the names of a context's options (``timezoneId``, ``locale``, ``geolocation``). The same
        values the launch's own defaults carry: the zone, the first language and the position. A caller that writes them into the options of a
        context has written them (``follows``): the context is its own."""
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
    """Looks at the file of a profile and hands a valid change of the changeable values to ``apply``.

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

        ⛔ THE WHOLE LOOK IS UNDER ``state.exclusive``: the read of the file, the comparison of the digest, the parse, the ``diff`` and, last, the
        send and the ``accept``. A look that read and compared outside the lock worked on a base a command of the client could move before
        the look came to apply (a context made, a change of exit written by ``rewrite``), and a command that held the values and called
        ``poll`` found the change it was waiting for already taken by a look that had not applied it yet. The lock is re-entrant: a caller
        that holds the values may call ``poll`` and sees the change applied before it goes on.

        ⛔ THE BYTES ARE READ AT EVERY LOOK, not only when the modification time moved: two saves inside the resolution of the file
        system's clock, with the same size (a value changed for another of the same length), leave the same time and the same size,
        and a look that trusted them missed the second one (measured: the same test failed in one run in three). The file is a few
        hundred bytes; the SHA-256 of what was read last is what says whether it changed."""
        with self.state.exclusive:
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

    def rewrite(self, values: PersonaValues) -> None:
        """Write the file of the profile with ``values`` (the values the session holds now, for example after the exit moved the zone and the
        position) and take the digest of the bytes written as the last one looked at: the next look does not read them as an edit of a person.
        Under ``state.exclusive``, so a look is never between the write and the digest."""
        with self.state.exclusive:
            write_persona(self.path.parent, values)
            self._digest = hashlib.sha256(persona_bytes(values)).hexdigest()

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
            about_to_wait()
            thread.join(timeout=5.0)
