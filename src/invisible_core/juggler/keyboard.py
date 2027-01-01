"""The keyboard: from a key name to the four fields Juggler demands.

⛔ THIS FILE EXISTS BECAUSE `Page.dispatchKeyEvent` DOES NOT FORGIVE A WRONG
FIELD SILENTLY - IT FORGIVES IT TOO MUCH. It wants `key`, `code`, `keyCode`
and `location` together, and if `code` is empty and `keyCode` is zero the
event still fires: the character shows up in the field, the action succeeds,
the tests pass, and the page reads `event.code === ""` on a key that on every
real Firefox has a physical name. It is a tell that lives in the fields
nobody looks at because the action worked.

The first draft of `_type` in `actions.py` sent exactly that:
`code: ""`, `keyCode: 0`, for every character.

**THREE DETAILS READ IN THE DRIVER'S CODE, not deduced** (`coreBundle.js`,
`RawKeyboardImpl3`), and each one changes the bytes that go out:

1. The `keyCode` field carries **`keyCodeWithoutLocation`**, not `keyCode`.
   They differ exactly on the keys that exist twice: `ShiftLeft` has
   `keyCode` 160 and `keyCodeWithoutLocation` 16, and 16 is what a real
   Firefox puts in the event.
2. For Enter, `text` must be set to an **empty string**, not to `"\\r"`:
   Gecko generates the character. Sending it explicitly inserts it twice.
3. `keyup` NEVER carries `text`. With `text` Juggler raises
   `keyup does not support text option` and typing dies halfway through.

**And the keys are not here**: the ones that type no character live in
`keylayout.py`, the others in `keylayouts_windows.py`, generated from the keyboard
files of Windows by `scripts/gen_windows_keylayouts.py`. Here there is what a hand
presses for a name (`closure_for`), and the state a keyboard has (`Keyboard`).
"""
from __future__ import annotations

import contextlib
import re
import time
from typing import Optional

from .. import _floats
from . import waiting
from ._graphemes import graphemes
from ._stroke import Stroke
from .keylayout import LAYOUT
from .keylayouts_windows import CODES, LOCALE_KEYBOARDS, LOCALE_KLID
from .keylayouts_windows import LAYOUTS as WINDOWS_LAYOUTS

#: The four that count as modifiers, in the driver's order.
MODIFIERS = ("Alt", "AltGraph", "Control", "Meta", "Shift")

#: ⛔ Firefox's mask is NOT Gecko's and is NOT `1 << index`: read in
#: `toModifiersMask2` of the bundle. Juggler translates it itself into
#: `nsIDOMWindowUtils.MODIFIER_*`, so these are the numbers that belong here.
MODIFIER_MASK = {"Alt": 1, "Control": 2, "Shift": 4, "Meta": 8}
#: The modifiers an action's `modifiers=` can name, in the order their keys are pressed (`kModifiers` in Playwright's input.ts).
ACTION_MODIFIERS = ("Alt", "Control", "Meta", "Shift")

#: ⛔ And this is YET ANOTHER encoding, for the `buttons` field: read in
#: `toButtonsMask2`. **Right and middle are swapped** relative to the
#: button number (`button`: 0 left, 1 middle, 2 right). Writing
#: `1 << button` looks right, gives 1 for the left one - and gets the other
#: two wrong.
BUTTON_MASK = {0: 1, 1: 4, 2: 2}

#: The other names of a key: the driver's aliases, and Control for `ControlOrMeta`, the persona being Windows.
ALIASES = {"ShiftLeft": ["Shift"], "ControlLeft": ["Control", "ControlOrMeta"],
           "AltLeft": ["Alt"], "MetaLeft": ["Meta"], "Enter": ["\n", "\r"]}


def _now() -> float:
    """The clock every key's time is read from: the module's `time`, looked up at each call, so a test can stand a clock in its place."""
    return time.monotonic()


def _wait(seconds: float) -> None:
    waiting.about_to_wait(False)
    time.sleep(seconds)


def _within(room: float, ms: float, other: float) -> float:
    """How much of the gap `room` one time of a Shift run takes: the whole of `ms` when it fits, else its share of the gap, `ms`
    against `other`, the run's other time."""
    return ms if ms <= room else room * ms / (ms + other)


class UnknownKey(ValueError):
    """The name is not in the layout. ⛔ It is REJECTED instead of inventing
    an empty event: a `keyCode: 0` does not fail, it lies."""


#: The persona's keyboards, as Windows writes its input profiles: LANGID:KLID
#: joined by semicolons, the language's first (`profiles_for`). Declared once, with the session's language and country,
#: by `prefs.session`; server-only: `instance.launch` and the wrapper's
#: server take it out of the prefs before the profile is written, and hand it
#: to every page's keyboard.
KEYBOARD_LAYOUT_PREF = "invisible.server.keyboard_layout"

#: A layout is named by its Windows keyboard identifier (KLID). These short
#: names stay as aliases of the most used ones.
US = "00000409"
LAYOUT_ALIASES = {"us": US, "it": "00000410", "de": "00000407", "fr": "0000040C",
           "es": "0000040A", "br": "00000416", "uk": "00000809"}
#: The primary languages (LANGID & 0x3ff) whose system is written right to
#: left, as win32kbase's RIMIsDefaultUILanguageRTL lists them (26300.9711):
#: Arabic, Hebrew, Urdu, Persian, Sindhi, Syriac, Pashto, Divehi, Uyghur,
#: Dari, Central Kurdish; and four whole LANGIDs.
_RTL_PRIMARY = {0x01, 0x0D, 0x20, 0x29, 0x59, 0x5A, 0x63, 0x65, 0x80, 0x8C, 0x92}
_RTL_LANGIDS = {0x0846, 0x0850, 0x0860, 0x7C46, 0x7C50}


def _row_of_tag(tag: str) -> Optional[str]:
    """The locale of Windows a tag reads: its own, else its language's."""
    if tag in LOCALE_KLID:
        return tag
    lang = tag.split("-")[0]
    return lang if lang in LOCALE_KLID else None


def _row_for(languages, region: Optional[str]) -> Optional[str]:
    """The row of Microsoft's table a session's keyboard comes from (see
    `layout_for`), or None for the US keyboard nothing named."""
    if isinstance(languages, str):
        languages = [t.strip() for t in languages.split(",") if t.strip()]
    if not languages:
        return None
    parts = languages[0].replace("_", "-").split("-")
    lang = parts[0].lower()
    reg = (region or next((x for x in parts[1:] if len(x) == 2), "")).upper()
    if reg and "%s-%s" % (lang, reg) in LOCALE_KLID:
        return "%s-%s" % (lang, reg)
    row = _row_of_tag(languages[0]) or _row_of_tag(lang)
    if row:
        return row
    if reg:
        from .._locale import _COUNTRY_FIREFOX_BUILDS
        for build, _share in _COUNTRY_FIREFOX_BUILDS.get(reg, ()):
            row = ("%s-%s" % (build.split("-")[0], reg)
                   if "%s-%s" % (build.split("-")[0], reg) in LOCALE_KLID
                   else _row_of_tag(build))
            if row:
                return row
    return None


def layout_for(languages, region: Optional[str] = None) -> str:
    """The keyboard (KLID) of a session, from its first language and its region.

    The order is that of a real Windows install, by Microsoft's table of default
    input profiles: the keyboard of the language in that country (German in
    Switzerland types on the Swiss keyboard); else the keyboard of the language
    (German -> German); for a language Windows has no profile for (Asturian,
    Sardinian...), the keyboard of the country's main language, which is what
    its speakers have; else the US keyboard. An IME language types Latin text
    through the keyboard under its IME. Nothing here reads the host."""
    row = _row_for(languages, region)
    return LOCALE_KLID[row] if row else US


def profiles_for(languages, region: Optional[str] = None) -> list:
    """Every input profile the session's Windows has, in Windows' order, as
    (LANGID, KLID): what Windows installs with the language in that country,
    the keyboards-to-install of its locale (locale.nls). Russian has Russian
    and English US; Persian has Persian, Persian (Standard) and English US;
    Armenian has two Armenian keyboards and Russian. A user types a character
    the active keyboard lacks by switching to one that has it."""
    row = _row_for(languages, region)
    if not row:
        return [("0409", US)]
    return [tuple(p) for p in LOCALE_KEYBOARDS[row]]


def layouts_for(languages, region: Optional[str] = None) -> list:
    """The KLIDs of `profiles_for`, in order, once each."""
    out = []
    for _lang, klid in profiles_for(languages, region):
        if klid not in out:
            out.append(klid)
    return out


def profiles_pref(languages, region: Optional[str] = None) -> str:
    """`profiles_for` as Windows writes it: LANGID:KLID joined by semicolons."""
    return ";".join("%s:%s" % p for p in profiles_for(languages, region))


def _typed(types: dict, bits: int) -> str:
    """What a key types for these modifiers, the bits of a row of `keylayouts_windows`: a NUL first when it is a dead key, "" when
    nothing."""
    return types.get(bits, types.get(bits & 7, ""))


def _turns(d: dict, caps: bool) -> bool:
    """Whether CapsLock, now `caps`, has to be turned over for this way of typing: its row is on the other side of the lock and the key
    says something else there. A key asked for by its `code` has no row of its own and never turns it."""
    bits = d.get("bits", 8 * caps)
    return _typed(d["types"], bits) != _typed(d["types"], bits & 7 | 8 * caps)


def _counting(held) -> set:
    """The modifiers that count: with AltGraph down, Control and Alt do not (`ModifierKeyState::Update`, KeyboardLayout.cpp), and the
    Control that goes down with AltGr is one of them."""
    return set(held) - {"Control", "Alt"} if "AltGraph" in held else set(held)


def _accents(layout: str) -> dict:
    """A dead character and the one after it -> what they make, a NUL first when that is dead too."""
    return {dead + pair[0]: pair[1:] for dead, pairs in WINDOWS_LAYOUTS[LAYOUT_ALIASES.get(layout, layout)]["accents"].items()
            for pair in re.findall(".\0?.", pairs, re.S)}


def closure_for(layout: str, caps: bool = False) -> dict:
    """name -> the key a hand presses for it, on a layout (KLID or alias), with CapsLock on or off. Built on EVERY call: nothing is
    kept, so what a keyboard costs is seen where it is built. (The one built at import is :data:`LAYOUT_CLOSURE`, a constant.)

    A key is named by its `code` (`KeyA`), by its aliases (`Shift`) and by every character it takes to type. ⛔ A CHARACTER SAYS HOW IT
    IS TYPED: with Shift (`needs_shift`: `A`, `@`, B270), with AltGr (`@` on an Italian keyboard), after a dead key
    (`before`: `ê` on a French one); `bits` is the row it is on, CapsLock included. A dead key is named by its character with a NUL before it.
    Of several ways the first is the one with the fewest keys as CapsLock stands: a level, then a dead key, then CapsLock turned over.
    On a keyboard with AltGr (`altGr`, its file's KLLF_ALTGR) the right Alt is AltGraph, and Windows puts the left Control `with` it.
    ⛔ A key of the numpad is NOT named by what it types: `press("Enter")` must not end up on `NumpadEnter`."""
    win = WINDOWS_LAYOUTS[LAYOUT_ALIASES.get(layout, layout)]
    rows = {bits: row.split("\t") for bits, row in win["rows"].items()}
    out: dict = {}
    keys = [{"code": code, "key": "", "keyCode": int(number), "keyCodeWithoutLocation": int(number), "location": 0,
             "types": {bits: row[i] for bits, row in rows.items()}}
            for i, (code, number) in enumerate(zip(CODES.split(), win["keyCodes"].split())) if number != "0"]
    for d in keys:
        out[d["code"]] = d
    for name, d in LAYOUT.items():
        d = {"code": name, "keyCodeWithoutLocation": d["keyCode"], "location": 0, **d}
        d["types"] = {0: d["key"], 1: d["key"]} if len(d["key"]) == 1 else {1: d.get("shiftKey", "")}
        out[name] = out[d["code"]] = d
    if win["altGr"]:
        out["AltRight"] = dict(out["AltRight"], key="AltGraph", **{"with": "ControlLeft"})
    out["AltGraph"] = out["AltRight"]
    for code, names in ALIASES.items():
        out.update(dict.fromkeys(names, out[code]))

    def characters(*sides):
        for bits in sides:
            for d in keys:
                typed = _typed(d["types"], bits)
                if len(typed.lstrip("\0")) == 1:
                    row = bits & 7 if typed == _typed(d["types"], bits & 7) else bits  # CapsLock is in it only where it counts
                    out.setdefault(typed, dict(d, key=typed, bits=row, needs_shift=bool(bits & 1)))
    def composed():
        levels = dict(out)
        for (dead, base), made in _accents(layout).items():
            if "\0" + dead in levels and base in levels and made[0] != "\0":
                out.setdefault(made, dict(levels[base], key=made, before="\0" + dead))

    sides = [bits ^ 8 * caps for bits in (0, 1, 6, 7)]
    characters(*sides)
    composed()
    characters(*(bits ^ 8 for bits in sides))
    composed()  # what takes a dead key or a base from the other side of the lock: CapsLock is turned for it
    return out


#: The US keyboard's closure: what a session with no layout of its own types on.
LAYOUT_CLOSURE = closure_for("us")


def _parse_profiles(layout) -> list:
    """(LANGID, KLID) pairs from Windows' form, KLIDs joined by commas (each its
    own language, numbered), or a list of either."""
    if isinstance(layout, str):
        layout = [x.strip() for x in layout.replace(";", ",").split(",") if x.strip()] or ["us"]
    out = []
    for n, item in enumerate(layout):
        if isinstance(item, (tuple, list)):
            lang, klid = item
        elif ":" in item:
            lang, klid = item.split(":", 1)
        else:
            lang, klid = "%04x" % (0xF000 + n), item
        out.append((lang.lower(), klid if klid in LAYOUT_ALIASES else klid.upper()))
    return out


class Keyboard:
    """The state of a keyboard, plus the four verbs.

    STATE is the reason this is a class and not three functions, and it is the
    one Windows and Firefox keep (widget/windows/KeyboardLayout.cpp): the keys
    down with the modifiers among them, CapsLock, and the accent a dead key left
    waiting for the next character. What a key says is read from them and from
    the keyboard active at that moment, when it goes down and when it comes up
    (`_says`): nothing about a key is remembered but its name and what was
    pressed for it.
    """

    def __init__(self, connection, session: str, persona=None, *, acts,
                 latency=None, layout="us"):
        self.c = connection
        self.session = session
        #: The keys a finger is on: `code` -> (the name it was pressed by, the modifiers pressed for it with how long each stays after it,
        #: the key). The release of a name is the release of its key, whatever is active or held by then (F629).
        #: ⛔ AND THE KEYS THE PAGE SEES DOWN ARE `_seen`. Windows keeps the two apart as well (`gafRawKeyState` and `gafAsyncKeyState`,
        #: win32kbase): the left Control of AltGr is no finger's, it is an event of the AltGr key (`_send`).
        self._held: dict = {}
        self._seen: set = set()
        self.pressed = self._held.keys()
        #: CapsLock, and whether it was turned over for a character: it goes back at the end of the command (`_stroking`).
        self.caps = self._turned = False
        #: The input profiles this persona has (`profiles_for`), the first one
        #: active: which key a character is, and with which modifiers. Windows'
        #: own form (LANGID:KLID joined by semicolons), or KLIDs joined by
        #: commas (each its own language), or a list; "us" when nothing says.
        #:
        #: ⛔ A CHARACTER THE ACTIVE KEYBOARD LACKS IS TYPED ON ONE THAT HAS
        #: IT, with its key events, switched to as a user switches: left Alt +
        #: left Shift to the next input language, Ctrl + Shift to the next
        #: keyboard of the same language (msctf's defaults with no Toggle
        #: values). Windows keeps one active keyboard per language, and so does
        #: this class. Only a character no keyboard has is inserted as text.
        self._set_profiles(layout)
        #: ⛔ THE RHYTHM HAS AN OWNER NOW, and this is it.
        #:
        #: A keypress used to be two protocol messages back to back, so a page
        #: saw `keydown` and `keyup` about 2.4 ms apart and two characters
        #: about 5 ms apart, against the 60-250 ms a hand produces. No probe is
        #: needed to collect that: a site only has to listen, and a password
        #: field is where the listening is already installed.
        #:
        #: The persona is DRAWN FROM THE SESSION SEED and computed by the
        #: wrapper, not here: this class obeys a plan, it does not invent one.
        #: `None` means no rhythm, which is what a caller who turned humanising
        #: off asked for.
        self.persona = persona
        #: One stream per typed string, so two `type()` calls in a session do
        #: not replay the same intervals. Without it a page could match the
        #: sequence of gaps between two form fields.
        #:
        #: ⛔ THE PAGE'S `acts`, NOT A COUNTER OF ITS OWN. This was an integer
        #: starting at 0 in every keyboard, and there is one keyboard per page,
        #: so the first string typed in every tab of a session had the same
        #: intervals. `Actions` hands in its page's numbering, and it is
        #: required for the reason given there: a default is how a page would
        #: quietly be numbered as the first one again.
        self.acts = acts
        #: How long after its birth each key reaches the page
        #: (`_behaviour.InputLatency`, [B299]), drawn per key event; None
        #: sends none, and the engine hands the key over as it is born.
        self.latency = latency
        #: ⛔ THE STROKE THE KEY EVENTS GO OUT IN (`_stroke.Stroke`), None outside one. Each event carries its planned instant and is
        #: written at once, or EARLY_MS before it when that is further (`_stroke.Stroke.send`): the engine holds it for the instant, and
        #: its reply is collected when the stroke ends, so the schedule is never the engine's replies. `_at` is the instant
        #: (ms from the start of the stroke) of the last event sent and `_last` that event, `(type, code)`. `_mark` is the instant
        #: somebody has set for the next one, None while nobody has: `_hold` and `_due` set it, they do not sleep, and `_emit`,
        #: which empties it, gives the hand's time to an event that has none.
        self._stroke = None
        self._at = 0.0
        self._mark = None
        self._last = None

    def _set_profiles(self, layout) -> None:
        """The input profiles of the persona and everything derived from them, in one place: the constructor and
        :meth:`set_layout` both come through here, so a keyboard changed while the session runs is the keyboard a new
        one would be built as. Nothing is assigned until every part is built, so a layout that cannot be built leaves the
        keyboard as it was."""
        profiles = _parse_profiles(layout)
        layouts = [klid for _lang, klid in profiles]
        built = {(board, False): closure_for(l) for board, l in enumerate(layouts)}
        languages = list(dict.fromkeys(lang for lang, _klid in profiles))
        #: The active keyboard of each language, as Windows remembers it.
        current = {lang: next(i for i, (l, _k) in enumerate(profiles) if l == lang) for lang in languages}
        #: ⛔ AN OPEN CASE, DECLARED: a right-to-left system. msctf gives the
        #: switch between keyboards of one language no shortcut when
        #: SM_MIDEASTENABLED is set, and what sets it is not yet known (the
        #: bit of gpsi->dwSRVIFlags; win32k's RTL test reads the UI language).
        #: Until it is, a persona whose language is written right to left
        #: never switches keyboard inside a language: a character only another
        #: keyboard of the same language has is inserted as text.
        first = int(profiles[0][0], 16)
        self.profiles = profiles
        self.layouts = layouts
        self._built = built
        self._languages = languages
        self._current = current
        self._active = 0
        self._accent = ("", "")  # the dead character waiting and the code of its key; a keyboard just loaded has none
        self._intra_switch = not ((first & 0x3FF) in _RTL_PRIMARY or first in _RTL_LANGIDS)

    def set_layout(self, layout) -> None:
        """The persona's keyboards, changed while the session runs (the persona file, `persona_file`): the next key is typed on
        the new first keyboard, as when a user changes the input language of their Windows. The keys held and the modifiers
        stay as they are: a key down when the layout changes is released as it was pressed."""
        self._set_profiles(layout)

    # ── the resolution ──────────────────────────────────────────────────────
    @property
    def layout(self) -> str:
        """The active keyboard."""
        return self.layouts[self._active]

    def _board(self, board: int, caps: bool) -> dict:
        """The keys of keyboard `board` with CapsLock as `caps`, built the first time they are asked for."""
        if (board, caps) not in self._built:
            self._built[board, caps] = closure_for(self.layouts[board], caps)
        return self._built[board, caps]

    @property
    def _fingers(self) -> dict:
        """`code` -> the key a finger is on, as the active keyboard has it: the right Alt is AltGr on a keyboard that has one. An AltGr stays
        one, or its left Control would never come up."""
        return {code: d if "with" in d else self._closure.get(code, d) for code, (_name, _holds, d) in self._held.items()}

    @property
    def modifiers(self) -> set:
        """The modifiers a finger is on. One stays while any of its keys is down, as `GetKeyState` has one Shift for the two."""
        return {d["key"] for d in self._fingers.values()} & set(MODIFIERS)

    @property
    def _closure(self) -> dict:
        return self._board(self._active, self.caps)

    def _reachable(self, board: int, current: dict) -> bool:
        """Whether a user can make `board` active: always, unless switching
        inside a language has no shortcut (the open right-to-left case), when
        only each language's active keyboard is reachable."""
        return self._intra_switch or current[self.profiles[board][0]] == board

    def _keyboard_of(self, name: str, active: int, current: Optional[dict], caps: bool) -> Optional[int]:
        """Which keyboard `name` is typed on with `active` the active one: the
        active one if it has it, else the reachable one that does in the fewest
        presses, as a user goes (back to Armenian, a letter both Armenian
        keyboards have is typed on the one Armenian was left on), Windows' order
        breaking a tie; None when none has it."""
        current = self._current if current is None else current
        if name in self._board(active, caps):
            return active
        best = None
        for i in range(len(self.layouts)):
            if name in self._board(i, caps) and self._reachable(i, current):
                alt, ctrl, _a, _c = self._steps(i, active, current)
                if best is None or alt + ctrl < best[0]:
                    best = (alt + ctrl, i)
        return None if best is None else best[1]

    def _chord(self, first: str) -> None:
        """`first` + left Shift, pressed and released with this hand's timing:
        Windows switches once both are up, and the page sees both keys
        (widget/windows hands every key message it gets to the page)."""
        lead_ms, lag_ms = self._plan_shift(1)[0]
        was = first in self._held, "ShiftLeft" in self._held
        for code, down, ms in ((first, True, lead_ms), ("ShiftLeft", True, self._dwell_ms()), ("ShiftLeft", was[1], lag_ms), (first, was[0], None)):
            self._put(code, down, ms)

    def _put(self, code: str, down: bool, ms: Optional[float] = None) -> None:
        """This key goes down, or comes up, and the next event is `ms` later; nothing when it is so already.

        ⛔ WHAT THE HAND NEEDS OTHERWISE IT PUTS, AND THEN PUTS BACK AS THE CALLER HAD IT: Shift and AltGr for a character, CapsLock, the
        keys of an action, the two that change keyboard. A key the caller's finger is on is pressed by nobody else."""
        if (code in self._held) != down:
            (self.down if down else self.up)(code)
            if ms is not None:
                self._hold(ms)

    def _steps(self, board: int, active: int, current: dict) -> tuple:
        """(Alt+Shift presses, Ctrl+Shift presses) from `active` to `board`, and
        the state after: languages step forward in their order, the keyboards
        of one language in theirs, and a language comes back on the keyboard it
        was left on."""
        lang = self.profiles[board][0]
        alt = 0
        if lang != self.profiles[active][0]:
            order = self._languages
            alt = (order.index(lang) - order.index(self.profiles[active][0])) % len(order)
            active = current[lang]
        ctrl = 0
        if active != board:
            own = [i for i, (l, _k) in enumerate(self.profiles) if l == lang]
            ctrl = (own.index(board) - own.index(active)) % len(own)
        current = dict(current, **{lang: board})
        return alt, ctrl, board, current

    def _switch_to(self, board: Optional[int]) -> None:
        """Make keyboard `board` the active one, the way a user does: left Alt
        + left Shift until its language, then Ctrl + Shift until the keyboard.
        Nothing is sent when it is already the active one."""
        if board is None or board == self._active:
            return
        alt, ctrl, self._active, self._current = self._steps(board, self._active, self._current)
        self._accent = ("", "")
        for _ in range(alt):
            self._chord("AltLeft")
        for _ in range(ctrl):
            self._chord("ControlLeft")

    def _find(self, name: str, held, active: Optional[int] = None, current: Optional[dict] = None, caps: Optional[bool] = None) -> tuple:
        """The keyboard `name` is typed on with the modifiers `held` down and CapsLock as `caps` (as it is now), and the key a hand
        presses there; (None, None) when there is none.

        ⛔ A LETTER UNDER CONTROL OR META IS ITS OWN KEY, CAPITAL OR NOT, AND NO SHIFT IS HELD FOR IT. `press("Control+A")` is Control+A,
        not Control+Shift+A: with the Shift of B270 `Control+A` did not select all and `Control+C` did not copy, on every field of every
        page. `Control+Shift+A` is still what it says. Only A-Z, whatever keyboard is active (F618); a symbol keeps its Shift.
        ⛔ A CHARACTER THAT TAKES A DEAD KEY IS TYPED WITH FREE HANDS: under a modifier the dead key would be another one."""
        caps = self.caps if caps is None else caps
        held = _counting(held)
        letter = len(name) == 1 and name.isascii() and name.isalpha() and "Shift" not in held and held & {"Control", "Meta"}
        name = name.lower() if letter else name
        board = self._keyboard_of(name, self._active if active is None else active, current, caps)
        d = self._board(board, caps)[name] if board is not None else None
        if d is None or "before" in d and held:
            return None, None
        return board, self._board(board, caps)[d["code"]] if letter else d

    def _caps_after(self, board: int, d: dict, caps: bool) -> bool:
        """How CapsLock stands once `d` of keyboard `board` is typed with it as `caps`: its dead key first, then the key."""
        caps ^= "before" in d and _turns(self._board(board, caps)[d["before"]], caps)
        return caps ^ _turns(d, caps)

    def _key(self, name: str, held) -> dict:
        """The key a hand presses for `name`, with its keyboard made the active one."""
        board, d = self._find(name, held)
        if d is None:
            raise UnknownKey(
                "unknown key: %r. Valid names are the layout's `code` "
                "values (KeyA, Digit1, Enter), a single character, or an "
                "alias (Shift, Control, Alt, Meta)." % name)
        self._switch_to(board)
        return d

    def _says(self, d: dict, down: bool) -> tuple:
        """`key` of this key as it goes down or comes up now, and the text it writes: what Windows reads in the keyboard's file for the
        state, as Firefox reports it (`KeyboardLayout::InitNativeKey`). Under Meta it writes nothing, and under Control or Alt only
        what the file gives AltGr, or Control+Alt, on that key.

        With Control or AltGr, a key its file gives nothing says what it does without them, and a dead key there is a character
        (`VirtualKey::GetUniChars`). With an accent waiting, the next key that types says what the two make, or both, and nothing
        waits any more; so do the four that type a control character, which then are the accent and not themselves (Windows sends the
        accent's character with theirs, and Firefox takes the printable one). A key that types nothing (an arrow, a modifier, Control+Tab)
        leaves it waiting. Coming up, only the key of the accent still waiting is `Dead`, and no accent is spent."""
        held, types = _counting(self.modifiers), d["types"]
        side = ("Shift" in held) + 8 * self.caps
        altgr = "AltGraph" in held or {"Alt", "Control"} <= held
        shortcut = "Meta" in held or "Control" in held and not altgr
        cell = _typed(types, side + (6 if altgr else 2 * ("Control" in held)))
        typed = cell or _typed(types, side).lstrip("\0")
        writes = "Meta" not in held and (not held & {"Alt", "Control"} or altgr and bool(cell))
        accent, code = self._accent
        if not down and code == d["code"]:
            return "Dead", ""
        # What these four type in every keyboard file: with Control all but Tab, with Control and Shift or with AltGr none.
        control = (down and not altgr and d["key"] in ("Enter", "Backspace", "Escape", "Tab")
                   and ("Control" not in held or d["key"] != "Tab" and "Shift" not in held))
        if accent and (typed or control):
            # A key with a character keeps it under Control or Meta, and the accent is spent: a shortcut is matched by that character, and
            # the engine has no other to match (F627).
            typed = typed.lstrip("\0")
            if control or not shortcut:
                both = accent + typed
                typed = _accents(self.layout).get(both[:2], both[:2]) + both[2:]
            if down:
                self._accent = ("", "")
        if down and typed[:1] == "\0":
            self._accent = (typed[1:], d["code"])
            return "Dead", ""
        typed = typed.lstrip("\0")
        return typed or d["key"], typed if writes else ""

    def modifier_mask(self) -> int:
        m = 0
        for name in _counting(self.modifiers):
            m |= MODIFIER_MASK.get(name, 0)
        return m

    # ── the modifiers of an action ───────────────────────────────────────────
    @contextlib.contextmanager
    def modifiers_held(self, names):
        """For the time of one action: the keys of its `modifiers=` pressed as a user presses them, and the keys as before afterwards.

        ⛔ A MOUSE EVENT WITH `ctrlKey` AND NO `keydown` OF CONTROL IS WHAT NO KEYBOARD PRODUCES, and a page listens to both. So a
        modifier asked of an action is a key that goes down and comes up, and the mask of every mouse event is read from what the
        keyboard holds (`modifier_mask`): there is no second count of it.

        As Playwright's `ensureModifiers` (input.ts, asked by dom.ts for every pointer action): exactly the keys named are down
        while the block runs, so a modifier already down and named stays down and is not pressed again, and one already down that
        is not named comes up for the block and goes down again after it. `None` changes nothing. `ControlOrMeta` is Control, the
        persona being Windows. The keys come back as they were when the block raises too.

        With a persona the first key goes down its lead before the action starts and comes up its lag after the action ends, the
        timing of the same hand's Shift (`_plan_shift`); without one there is no wait, as with humanising off everywhere else."""
        if names is None:
            yield
            return
        wanted = set()
        for name in names:
            key = "Control" if name == "ControlOrMeta" else name
            if key not in ACTION_MODIFIERS:
                raise ValueError("Unknown modifier %s" % name)
            wanted.add(key)
        fingers = lambda: {code: d["key"] for code, d in self._fingers.items() if d["key"] in ACTION_MODIFIERS}  # noqa: E731
        before = fingers()
        target = {code for code, key in before.items() if key in wanted} | {key + "Left" for key in wanted - set(before.values())}
        lead_ms, lag_ms = self._plan_shift(1)[0] if target != before.keys() else (0.0, 0.0)
        try:
            self._turn_modifiers(target ^ before.keys(), after_ms=lead_ms)
            yield
        except BaseException:
            # What failed is the error the caller gets; a page that is gone has no key left to release.
            with contextlib.suppress(Exception):
                self._turn_modifiers(fingers().keys() ^ before.keys(), before_ms=lag_ms)
            raise
        self._turn_modifiers(fingers().keys() ^ before.keys(), before_ms=lag_ms)

    def _turn_modifiers(self, codes: set, *, before_ms: float = 0.0, after_ms: float = 0.0) -> None:
        """Each of these keys goes the other way, in one stroke, in Playwright's order, which is the one of the names: `before_ms` pass
        before the first event and `after_ms` after the last."""
        if not codes:
            return
        with self._stroking() as stroke:
            if before_ms:
                stroke.hold_until(before_ms)
                self._due(before_ms)
            for code in sorted(codes):
                self._put(code, code not in self._held)
            if after_ms:
                stroke.hold_until(self._at + after_ms)

    # ── the verbs ────────────────────────────────────────────────────────────
    @contextlib.contextmanager
    def _stroking(self):
        """The stroke this event goes out in: the one running (a `type`, a `press`), or its own, ended with the event. A CapsLock turned
        over for a character of the command goes back at its end."""
        whole = self._stroke is None
        if whole:
            self._at, self._mark, self._last = 0.0, None, None
        with Stroke.within(self, self.c, self.session, now=_now, wait=_wait) as stroke:
            try:
                yield stroke
            finally:
                if whole and self._turned:  # what failed is still the error the caller gets: the stroke keeps what these two answer
                    self._turn_caps()

    def _turn_caps(self) -> None:
        """Press CapsLock for a character, or back. A finger the caller has on it lifts and presses it again."""
        self._turned = not self._turned
        for _ in range(2):
            self._put("CapsLock", "CapsLock" not in self._held)

    def _emit(self, method: str, params: dict) -> None:
        """Send one key event, or one inserted text, at its instant of the stroke.

        ⛔ TWO EVENTS OF ONE COMMAND NEVER SHARE AN INSTANT, AND THIS IS THE ONE PLACE THAT GIVES AN INSTANT (F607). The instant is the
        time somebody set since the event before (`_hold`, zero included, or `_due` with an instant not yet past); when nobody did,
        it is the hand's: the release of the key that has just gone down takes its dwell, a key that goes down and a text put in
        take the lead, another key coming up takes the lag. It used to be "not before the event sent last", so wherever no time was
        set (a caller's modifiers, Shift and AltGr around `down("@")`, after a keyboard switch) or the planned one had passed, the
        two events fell on one instant. Only the first event of a stroke goes out at once.

        The hand's times come from a stream of their own, `typing-chord`, drawn only where one is needed: from the streams of `type`
        a modifier alone would move the numbers of every text typed after it. Without a persona they are zero."""
        kind, code = params.get("type"), params.get("code")
        if self._mark is None and self._last is not None:
            if kind == "keyup" and self._last == ("keydown", code):
                self._hold(self._dwell_ms("typing-chord"))
            else:
                lead_ms, lag_ms = self._plan_shift(1, "typing-chord")[0]
                self._hold(lag_ms if kind == "keyup" else lead_ms)
        if self._mark is not None:
            self._at = self._mark
        self._mark, self._last = None, (kind, code)
        self._stroke.send(method, params, self._at)

    def down(self, key: str) -> None:
        with self._stroking():
            self._down(key)

    def _down(self, name: str, *, timed: bool = False) -> None:
        """The key of `name` goes down, after what the character needs: its dead key, CapsLock on its side, AltGr and Shift.

        ⛔ A CHARACTER IS A TEXT ASKED FOR, A `code` IS A KEY. The text that comes out is the one asked, so an accent the caller left
        waiting is dropped, with no event, and only a key asked for by its `code` composes with it.
        ⛔ A CHARACTER THAT ONLY EXISTS WITH SHIFT IS NEVER SENT WITHOUT IT (B270), by any way in: no keyboard makes `@` with `shiftKey:
        false`. What is pressed for the key is released with it (`_up`). `timed`: a press of this hand, with the times of its Shift
        (`_tap`); without, the caller's `down`, with those `_emit` gives."""
        d = self._key(name, self.modifiers)
        if len(name) == 1:
            self._accent = ("", "")
        code, bits, before = d["code"], d.get("bits", 8 * self.caps), self._held.get(d["code"])
        if timed or not before or before[0] != name:  # else the caller's `down` again: the key repeats by itself
            if "before" in d:
                dwell_ms, gap_ms = self._plan([d["before"], name], "typing-chord")[0]
                self._due(self._tap(d["before"], dwell_ms) + gap_ms)
            if _turns(d, self.caps):
                self._turn_caps()
        # A finger the caller has on Shift or AltGr stays for a `code` and for a shortcut. For a character whose row is without it, it lifts
        # for the time the key goes down; but Shift and a character of the plain level are its capital, as in Playwright (`1` is `!`).
        fingers, held, holds, lifts = self._fingers, self.modifiers, [], []
        free = "bits" in d and not held & {"Control", "Alt", "Meta"}
        for m, bit, own in (("AltGraph", 6, "AltRight"), ("Shift", 1, "ShiftLeft")):
            if bits & bit and m not in held:
                holds.append(own)
            elif free and not bits & bit and (m == "AltGraph" or bits or not d["types"].get(1)):
                lifts += [finger for finger, key in fingers.items() if key["key"] == m]
        timings = self._plan_shift(len(holds)) if timed else [(None, None)] * len(holds)
        for other in lifts:
            self._put(other, False)
        for other, (lead_ms, _) in zip(holds, timings):
            self._put(other, True, lead_ms)
        d = self._closure[code]
        self._held[code] = (name, (before[1] if before else []) + [(other, lag_ms) for other, (_, lag_ms) in zip(holds, timings)], d)
        if code == "CapsLock" and not before:
            self.caps = not self.caps
        self._send("keydown", d)
        for other in lifts:
            self._put(other, True)

    def up(self, key: str) -> None:
        with self._stroking():
            self._up(key)

    def _up(self, name: str) -> float:
        """The key pressed by `name` comes up, then what was pressed for it. Gives the instant the key came up."""
        code = next((code for code, held in self._held.items() if held[0] == name), None)
        if code is None:
            code = self._key(name, self.modifiers)["code"]
        d = self._fingers.get(code) or self._closure[code]
        _name, holds, _d = self._held.pop(code, (name, [], d))
        self._send("keyup", d)
        released = self._at
        for other, lag_ms in reversed(holds):
            if lag_ms is not None:
                self._hold(lag_ms)
            self._put(other, False)
        return released

    def _tap(self, name: str, dwell_ms: float) -> float:
        """The key of `name` down for `dwell_ms`, with this hand's times. Gives the instant it came up."""
        self._down(name, timed=True)
        self._hold(dwell_ms)
        return self._up(name)

    def _send(self, kind: str, d: dict) -> None:
        # ⛔ `text` IS WHAT THE KEY WRITES, OR NOTHING (`_says`): any other text goes in as a composition. Nothing for Enter (Gecko makes
        # the character: sent, it went in twice), and none at all on a `keyup`, where Juggler raises `keyup does not support text option`
        # and typing dies halfway through.
        # ⛔ ALTGR IS ONE KEY THAT SENDS TWO EVENTS, as the kernel of Windows makes them (`xxxAltGr`, win32kbase.sys 10.0.26100.10248): the left
        # Control's before its own, at the same instant; going down unless a finger is on a Control, coming up unless one is on the left.
        pair = d.get("with")
        if pair and pair not in self._held and (kind == "keyup" or "Control" not in self.modifiers):
            self._send(kind, self._closure[pair])
            self._hold(0)
        key, text = self._says(d, kind == "keydown")
        params = self._born({"type": kind, "key": key, "code": d["code"], "keyCode": d["keyCodeWithoutLocation"],
                             "location": d["location"], "repeat": kind == "keydown" and d["code"] in self._seen})
        if kind == "keydown":
            params["text"] = text
        (self._seen.add if kind == "keydown" else self._seen.discard)(d["code"])
        self._emit("Page.dispatchKeyEvent", params)

    def _born(self, params: dict) -> dict:
        """A key event's (or an inserted text's) parameters with its latency, when the session has
        one: the engine creates the event, waits that long and hands it
        over, so the page's handler runs after the event's birth as it does
        for a real keyboard ([B299]).

        The draw is the one `_behaviour.born` makes, in the same order."""
        if self.latency is not None:
            params["latency"] = self.latency.draw(self.acts.next("latency"))
        return params

    def _hold(self, ms: float) -> None:
        """Keep a key (or Shift) down `ms` milliseconds: the next event is `ms` after the one sent last, zero included, which is a
        time too.

        ⛔ ON THE PLAN, NOT ON ANY REPLY. The engine answers a key event after it has held it for its `latency` (PageAgent
        `_dispatchKeyEvent`), and a loaded host answers later still; the hold counts from the instant the event was PLANNED, and
        nothing here sleeps: the instant is carried by the command, and the engine holds it until it comes."""
        self._due(self._at + ms, held=True)

    def _due(self, planned_ms: float, held: bool = False) -> None:
        """The next event is at `planned_ms` after the start of the stroke, and no sooner.

        The instant is absolute (the start of the stroke plus the plan), so what an earlier reply cost is not paid again: no reply is
        waited for. An instant not after the last event sent sets no time, and the next event takes the hand's (`_emit`); `held`
        is a time the caller sets whatever its value (`_hold`)."""
        if held or planned_ms > self._at:
            self._mark = planned_ms if self._mark is None else max(self._mark, planned_ms)

    def press(self, key: str, *, dwell_ms: Optional[float] = None) -> None:
        """`press("a")`, `press("Enter")`, `press("Control+Shift+KeyA")`.

        The modifiers are held down for the whole final key and released
        in reverse order, the way a hand would, each event at the hand's time
        from the one before (`_emit`).

        ⛔ `dwell_ms` IS HOW LONG THE KEY STAYS DOWN, and the unit is in the
        name on purpose: see the note on `type`. Zero was the only value this
        could produce before, which put `keyup` one protocol round trip after
        `keydown` - about 2.4 ms, where a finger takes 60-120.

        It applies to the FINAL key only. A modifier is held across the whole
        press by construction, so giving it a dwell of its own would be a
        second statement about the same duration.
        """
        with self._stroking():
            self._press(key, dwell_ms)

    def _press(self, key: str, dwell_ms: Optional[float]) -> float:
        """`press` inside the running stroke. Gives the instant the final key came up, from which `type` counts its next one."""
        pieces = key.split("+")
        final, held = pieces[-1], pieces[:-1]
        # ⛔ A trailing `+` is the plus key, not a separator: `press("+")`
        # must work. `"+".split("+")` gives `["", ""]`, so the empty piece
        # has to be put back in place instead of raising
        # "unknown key: ''".
        if final == "" and held:
            final, held = "+", held[:-1]
        # ⛔ `None` means "ask the hand", not "zero". Playwright's own
        # `keyboard.press(key, delay=)` IS this number - it documents it as the
        # wait between keydown and keyup - so a caller who passes it overrides
        # the persona for that press, and a caller who passes nothing gets the
        # session's hand rather than a pipe round trip.
        if dwell_ms is None:
            dwell_ms = self._dwell_ms()
        # The keyboard is switched before the modifiers go down, and a name no keyboard has is refused before anything is sent. A finger the
        # caller has on one of them neither presses it again nor lifts it.
        keys = [(m, self._key(m, ())) for m in held]
        d = self._key(final, self.modifiers | {m["key"] for _name, m in keys})
        if "AltGraph" in [m["key"] for _name, m in keys] and not d.get("bits", 0) & 6:
            final = d["code"]  # AltGr with the key of `q` is what the file gives the two, `@` on a German keyboard
        held = [m for m, d in keys if d["code"] not in self._held]
        for m in held:
            self.down(m)
        try:
            return self._tap(final, dwell_ms)
        finally:
            for m in reversed(held):
                self.up(m)

    def type(self, text: str, *, delay_ms: float = 0.0) -> None:
        """One key per character, with the rhythm of a hand.

        ⛔ A CHARACTER THE LAYOUT HAS NO KEY FOR IS INSERTED IN ITS PLACE, and
        the keys around it are still pressed, as Playwright's `keyboard.type`
        and pyppeteer's do, character by character. Its key is never faked:
        typing something with no key would mean sending `code: ""`, which is
        exactly the defect this file exists to not have. Until 44.39.0 the
        whole text was refused here, and of the three callers one inserted
        all of it without a key event ("café" typed with no keystroke at all)
        and two raised to the user: `page.type("#i", "café")` failed.

        ⛔ THE UNIT IS IN THE NAME, AND IT IS A FIX. The parameter used to be
        called `delay` and was handed straight to `time.sleep`, which takes
        SECONDS, while the public API documents it in MILLISECONDS. On the one
        path that actually forwarded it - the ElementHandle one - `type("abc",
        delay=100)` therefore slept for five minutes instead of 0.3 seconds.
        The six paths that dropped the value were accidentally protected from
        the bug the seventh had.

        ⛔ AND THE CALLER'S VALUE IS AN OVERRIDE, NOT THE DEFENCE. Without a
        persona this class used to emit keys as fast as the pipe allows, so the
        only thing standing between a caller and an inhuman rhythm was a
        parameter they had to know to pass - and every install that passed
        `delay=100` would have shared one flat rhythm, which is a key that
        links them. The persona is per-session and is what runs when nobody
        asks for anything.
        """
        # ⛔ BY GRAPHEME CLUSTER, NOT BY CODE POINT (`_graphemes`). A flag, an
        # emoji with its variation selector or a letter with a combining mark
        # used to be one insert per code point - several compositions, which
        # Lexical kept as "🇿🇦🇦" - where a picker or an IME commits the
        # cluster once. A cluster of one character is what it always was;
        # every longer one has no key and goes in whole.
        units = graphemes(text)
        # The plan draws one (dwell, gap) per unit; a cluster stands in as its
        # first code point, which has no key, as it had none before either.
        plan = self._plan("".join(u[0] for u in units))
        # The key of each character and its keyboard, decided before the first
        # key: the Shift runs below depend on them.
        boards, keys, active, current, caps = [], [], self._active, dict(self._current), self.caps
        for ch in units:
            board, d = self._find(ch, self.modifiers, active, current, caps) if len(ch) == 1 else (None, None)
            boards.append(board)
            keys.append(d or {})
            if d:
                caps = self._caps_after(board, d, caps)
            if board is not None and board != active:
                _a, _c, active, current = self._steps(board, active, current)
        # ⛔ A RUN OF CHARACTERS THAT ONLY EXIST WITH SHIFT IS TYPED UNDER ONE
        # SHIFT, the way a hand types `ABC` or `!!` (B270). Shift goes down
        # its lead before the run's first key and comes up its lag after the
        # run's last; both are taken out of the gaps around the run, so the
        # per-key rhythm `plan_typing` drew stays what it was. A gap too
        # short for one of them is shared between the two, in their
        # proportion, so Shift never falls on the letter beside it (F607).
        # A character that takes a dead key is no part of a run: its dead key goes down first, without this Shift.
        shifted = [bool(d.get("needs_shift")) and "before" not in d and "Shift" not in self.modifiers for d in keys]
        # A run ends where the keyboard changes: the switch is pressed with
        # Shift up.
        starts = [s and (i == 0 or not shifted[i - 1] or boards[i - 1] != boards[i])
                  for i, s in enumerate(shifted)]
        ends = [s and (i == len(units) - 1 or not shifted[i + 1]
                       or boards[i + 1] != boards[i])
                for i, s in enumerate(shifted)]
        waits = [delay_ms if delay_ms else gap for _dwell, gap in plan]
        timing = iter(self._plan_shift(_floats.exact_sum(starts)))
        lead_at, lag_at = {}, {}
        for i in range(len(units)):
            if starts[i]:
                lead, lag = next(timing)
                # Before the first key of the text there is no gap to stay inside: the text starts with Shift.
                lead_at[i] = _within(waits[i - 1], lead, lag) if i else lead
            if ends[i]:
                lag_at[i] = _within(waits[i], lag, lead) if i < len(units) - 1 else lag
        # ⛔ EVERY EVENT CARRIES ITS PLANNED TIME FROM THE START OF THE ACTION, the engine holds it until then, and none waits for the reply of
        # another. The engine holds the reply of a key event for its `latency` (about 11 ms, PageAgent `_dispatchKeyEvent`) and a loaded
        # host answers later still (1.7 s, measured, with the page already holding the key): sending the next key behind that reply
        # made every key after it late, and what a page read as the rhythm was the host's. A key goes down the plan's gap after the
        # release of the key before it and comes up its `dwell` later; a Shift run's Shift goes down `lead` before its first key and
        # up `lag` after the last keyup. The instants are the stroke's (`_stroke.Stroke`): each command carries its own, and the
        # replies are collected when the text is typed.
        # ⛔ COUNTED FROM THE RELEASE THAT WAS SENT, NOT FROM THE START OF THE TEXT (F607): what the plan does not hold (a keyboard
        # switch, AltGr with its lead and lag) makes the text later once, there, and the keys after it keep their gaps. Counted from
        # the start, the late keys were given instants already past and fell on the event before them.
        with self._stroking():
            released = 0.0
            for i, ch in enumerate(units):
                dwell_ms = plan[i][0]
                if i:
                    self._due(released + waits[i - 1] - lead_at.get(i, 0.0))
                self._switch_to(boards[i])
                if starts[i]:
                    self.down("Shift")
                    self._hold(lead_at[i])
                if boards[i] is not None:
                    released = self._press(ch, dwell_ms)
                else:
                    self.insert_text(ch)
                    released = self._at + dwell_ms
                if ends[i]:
                    self._hold(lag_at[i])
                    self.up("Shift")

    def _dwell_ms(self, act: str = "typing") -> float:
        """How long ONE key stays down, for a press that is not part of typed
        text. Zero without a persona, which is what turning humanising off
        means."""
        if self.persona is None:
            return 0.0
        return self._plan("x", act)[0][0]

    def _plan(self, text: str, act: str = "typing"):
        """One `(dwell_ms, gap_ms)` per character, from the session's persona.

        ⛔ Falls back to no rhythm rather than to a made-up one. A default
        constant here would be the shared invariant the persona exists to
        remove, and it would be invisible: every install would type alike and
        nothing would report it.
        """
        if self.persona is None:
            return [(0.0, 0.0)] * len(text)
        from ._behaviour import plan_typing
        return plan_typing(text, self.persona, nonce=self.acts.next(act),
                           layout=self.layout, act=act)

    @contextlib.contextmanager
    def one_command(self):
        """The keys of the calls made inside are one command: one stroke, so the times of `_emit` hold from one call to the next, a
        modifier alone included, and the client sleeps for none of them. Gives `answered()`, which reads the replies of what has
        been sent and raises the first failure: a client calls it after each piece, before it writes the next."""
        with self._stroking() as stroke:
            yield stroke.finish

    def _plan_shift(self, runs: int, act: str = "typing-shift"):
        """One `(lead_ms, lag_ms)` per run typed under Shift, from the
        session's persona; no timing without one, which is what turning
        humanising off means. Its own act stream, so drawing it moves no
        number `_plan` draws."""
        if self.persona is None or runs == 0:
            return [(0.0, 0.0)] * runs
        from ._behaviour import plan_shift
        return plan_shift(self.persona, runs, nonce=self.acts.next(act), act=act)

    def insert_text(self, text: str) -> None:
        """The text goes in without key events. This is what is needed for
        a character that is not on the layout."""
        # Born as a key is: it carries the latency of the session and the instant of its stroke, so its composition events are
        # created with the keys of the plan and not at their delivery, and the engine holds it in the page's one order of input.
        with self._stroking():
            self._emit("Page.insertText", self._born({"text": text}))
