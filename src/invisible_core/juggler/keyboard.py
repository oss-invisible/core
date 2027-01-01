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

**And the layout is not here**: the non-printable keys live in `keylayout.py`,
the printable keys of every layout in `keylayouts_windows.py`, generated on
Windows by `scripts/gen_windows_keylayouts.py`. Here there is only how a name is
resolved, which is the algorithm of `buildLayoutClosure` read in the driver
and rewritten.
"""
from __future__ import annotations

import contextlib
import threading
import time
from typing import Optional

from .. import _floats
from . import waiting
from ._graphemes import graphemes
from ._stroke import Stroke
from .deadline import Deadline
from .keylayout import LAYOUT
from .keylayouts_windows import LOCALE_KEYBOARDS, LOCALE_KLID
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

#: The driver's aliases: a convenient name pointing at a physical key.
ALIASES = {"ShiftLeft": ["Shift"], "ControlLeft": ["Control"],
           "AltLeft": ["Alt"], "MetaLeft": ["Meta"], "Enter": ["\n", "\r"]}

#: ⛔ Three keys where Firefox disagrees with the generic layout. Read in
#: `kFirefoxKeyOverrides`: without this, `AudioVolumeMute` comes out with the
#: wrong `code`.
FIREFOX_OVERRIDES = {
    "AudioVolumeMute": {"code": "VolumeMute", "keyCodeWithoutLocation": 181},
    "AudioVolumeDown": {"code": "VolumeDown", "keyCodeWithoutLocation": 182},
    "AudioVolumeUp": {"code": "VolumeUp", "keyCodeWithoutLocation": 183},
}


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


def _layout_table(layout: str) -> dict:
    """The bundle's table with the printable keys of this Windows layout in
    place of the US ones: `key`/`shiftKey`/`altGrKey`/`shiftAltGrKey` and
    Firefox's `keyCode` on Windows (59 for `;`, not Chromium's 186). Keys the
    bundle has no entry for (IntlBackslash, IntlRo, NumpadComma) are added;
    `AltRight` is `AltGraph` on a layout that has AltGr, as Firefox reports it."""
    win = WINDOWS_LAYOUTS[LAYOUT_ALIASES.get(layout, layout)]
    table = {}
    for code, d in LAYOUT.items():
        if code == "AltGraph" and win["hasAltGr"]:
            continue  # not a DOM code: Firefox on Windows reports AltRight as AltGraph
        w = win["keys"].get(code)
        if w is None:
            table[code] = dict(d)
            continue
        e = {k: v for k, v in d.items() if k not in ("key", "shiftKey", "shiftKeyCode",
                                                      "keyCode", "keyCodeWithoutLocation")}
        e["keyCode"] = w["keyCode"]
        for level in ("key", "shiftKey", "altGrKey", "shiftAltGrKey"):
            if w.get(level):
                e[level] = w[level]
        e.setdefault("key", "")
        table[code] = e
    for code, w in win["keys"].items():
        if code not in table:
            table[code] = {k: v for k, v in w.items() if k != "dead"}
    if win["hasAltGr"]:
        table["AltRight"] = dict(table["AltRight"], key="AltGraph")
    return table


def _build_closure(layout: str = "us") -> dict:
    """The name -> description dict, in the same shape as the driver.

    A key is reachable by `code` (`KeyA`), by `key` if it is a single
    character (`a`), by its shifted form (`A`), and by aliases (`Shift`).
    ⛔ A key with `location` does NOT get entered by `key`: `NumpadEnter`
    must not respond to the name `Enter`, or `press("Enter")` would end up
    on the numpad.
    """
    out: dict = {}
    table = _layout_table(layout)
    for code, d in table.items():
        key = d.get("key") or ""
        descr = {
            "key": key,
            "keyCode": d.get("keyCode") or 0,
            "keyCodeWithoutLocation": d.get("keyCodeWithoutLocation")
                                      or d.get("keyCode") or 0,
            "code": code,
            "text": d.get("text") or "",
            "location": d.get("location") or 0,
        }
        if len(key) == 1:
            descr["text"] = key
        shifted = None
        if d.get("shiftKey"):
            shifted = dict(descr)
            shifted["key"] = d["shiftKey"]
            shifted["text"] = d["shiftKey"]
            if d.get("shiftKeyCode"):
                shifted["keyCode"] = d["shiftKeyCode"]
        altgr = shift_altgr = None
        if d.get("altGrKey"):
            altgr = dict(descr, key=d["altGrKey"], text=d["altGrKey"])
        if d.get("shiftAltGrKey"):
            shift_altgr = dict(descr, key=d["shiftAltGrKey"], text=d["shiftAltGrKey"])
        out[code] = dict(descr, shifted=shifted, altgr=altgr, shift_altgr=shift_altgr)
        for alias in ALIASES.get(code, []):
            out[alias] = descr
        if key == "AltGraph":
            out["AltGraph"] = descr  # the name Playwright gives the key
        if d.get("location"):
            continue
        # ⛔ THE CHARACTER RESOLVES LIKE ITS KEY, shifted form included. It
        # used to point at the description WITHOUT it, so with Shift held
        # `press("2")` sent `key: "2"` with `shiftKey: true` - Shift on Digit2
        # is `@` on every keyboard - while `press("Digit2")` sent `@` (B270).
        if len(descr["key"]) == 1:
            out.setdefault(descr["key"], dict(descr, shifted=shifted))
        # ⛔ AND A CHARACTER THAT ONLY EXISTS WITH SHIFT SAYS SO: `@`, `!`,
        # `A` are typed with Shift down, and `down` holds it for them
        # whoever forgot to (see `down`).
        if shifted:
            out.setdefault(shifted["key"],
                           dict(shifted, shifted=None, needs_shift=True))
        # ⛔ AND A CHARACTER THAT ONLY EXISTS WITH ALTGR SAYS SO: `@` on an
        # Italian keyboard is AltGr+ò, `{` on it is AltGr+Shift+è; `down`
        # and `press` hold AltGraph (and Shift) for them.
        if altgr:
            out.setdefault(altgr["key"], dict(altgr, shifted=None, needs_altgr=True))
        if shift_altgr:
            out.setdefault(shift_altgr["key"],
                           dict(shift_altgr, shifted=None, needs_shift=True,
                                needs_altgr=True))
    return out


def closure_for(layout: str) -> dict:
    """The closure of a layout (KLID or alias), built on EVERY call: nothing is kept, so what a keyboard costs is
    seen where it is built. (The one built at import is :data:`LAYOUT_CLOSURE`, a constant.)"""
    return _build_closure(LAYOUT_ALIASES.get(layout, layout))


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


#: What `Hand.take` says when it brought the page to the front.
CAME = "the page was behind, and has come to the front"
#: And when another command of the context had the hand: while it was waited for, or still when the time of this one ran out.
BUSY = "another command of the context had the hand"
#: How long the hand stays with a command after the last thing it did, in seconds, when another page asks for it. A limit, not a step: a
#: command gives the hand back itself, as its page answers; this is for a page that does not.
SILENT_S = 5.0
#: The same, after the last event of a command: nothing of it follows, and the engine has sent that event at its instant.
LAST_S = 0.25


class Hand:
    """One person's hand, for the pages of one context: which command has it, and which page it brought to the front last.

    ⛔ THE PAGES OF A CONTEXT WORK ONE AT A TIME, AS A PERSON USES THEM. Each page had a hand of its own, and two of them at work took the
    front from each other at every event (F612): a `blur` and a `focus` for each point of a path. Contexts are other people: each has its
    own hand and waits for nobody. The keyboard stays each page's own, as Playwright has it.

    A command takes the hand as it begins to act (`take`), never while it waits for its element, and keeps it to its end (`kept`): the
    walk, the pause and the press are one turn, and so are the focus, the pause and the text. Turns are given in the order asked.

    A gesture made of several commands is one gesture too (`mouse.down`, the moves, `mouse.up`): while a page keeps a button or a
    key down, the hand stays with it between its commands, no longer than `SILENT_S` past the last instant it planned."""

    def __init__(self):
        #: The session of the page that is in front, as far as this hand knows: the last page it went to. Anything else, as after a
        #: birth, names no page: the next command that starts brings its own.
        self.front = None
        self.came = None        # a page that came to the front and has had no input event since: its first key waits (F606)
        self._page = None       # the page the one who has the hand took it for
        self.down: dict = {}            # session -> whether that page keeps a button or a key down (`Actions.__init__`)
        self._turn = threading.Condition()       # re-entrant: `take` lets go of the one whose time is over
        self._line: list = []           # the threads that want the hand, in order: the first has it. Or a page's session, left with it
        self.keeping: dict = {}         # the threads inside `kept`, each with the time of its command (`Actions._retry`)
        self._free_at = 0.0             # when the one who has it is taken to have left

    @contextlib.contextmanager
    def kept(self):
        """The hand taken inside this block stays with this thread until its end; a block inside a block is the outer one."""
        me = threading.get_ident()
        if me in self.keeping:
            yield
            return
        self.keeping[me] = None
        try:
            yield
        finally:
            self.keeping.pop(me, None)
            self.let_go()

    def take(self, page=None, deadline=None, release=False) -> str:
        """The hand comes to this thread, and with it to the front comes `page` (what has its `session` and its connection; None: a page
        about to be born). Not for a `release`, which goes to what is in front. Empty when that changed nothing; else why what was read of the
        page before may not hold any more. TimeoutError when it did not come before `deadline`, or before the time of the command."""
        me, how = threading.get_ident(), ""
        deadline = deadline or self.keeping.get(me) or Deadline(None)
        with self._turn:
            if self._line[:1] == [getattr(page, "session", None)]:
                self._line[0] = me          # the hand was left with this page
            fresh = me not in self._line
            if fresh:
                self._line.append(me)
            sleeps = waiting.Sleeps(self._turn)
            while self._line[0] != me:
                if time.monotonic() >= self._free_at or not self.down.get(self._line[0], lambda: True)():
                    self.let_go(self._line[0])
                elif deadline.passed():
                    self._line.remove(me)
                    raise TimeoutError(BUSY)
                else:
                    how = BUSY
                    sleeps.sleep(deadline.until(self._free_at))
            self._free_at, self._page = time.monotonic() + SILENT_S, getattr(page, "session", None)
        if page is not None and not release and (fresh or self.front == ""):     # a popup born in the middle of a command stays in front
            if self.front not in (None, page.session):
                page.c.send("Page.bringToFront", {}, session=page.session, timeout=deadline.left())
                self.came, how = page.session, CAME
            self.front = page.session
        return how

    def let_go(self, thread=None) -> None:
        """This thread, or `thread`, has the hand no more: it goes to the one that asked for it first, or stays with its page when
        this thread lets go and something of that page is down. Nothing when it had none."""
        own, thread = thread is None, thread or threading.get_ident()
        with self._turn:
            if thread in self._line:
                self._line.remove(thread)
                self._line[:0] = [self._page] if own and self.down.get(self._page, bool)() else []
                self._free_at = time.monotonic() + SILENT_S
                self._turn.notify_all()

    def ends_at(self, instant: float, held) -> None:
        """An input event of the running command is due at `instant` (`time.monotonic`). `held`: something of it is still to follow, as
        after an event of a gesture, or a key its page keeps down."""
        with self._turn:
            self.came = None
            if self._line[:1] == [threading.get_ident()]:
                self._free_at = instant + (SILENT_S if held else LAST_S)
                self._turn.notify_all()


class Keyboard:
    """The state of modifiers and pressed keys, plus the four verbs.

    STATE is the reason this is a class and not three functions:
    `press("Shift+a")` must send `A` and not `a`, and to know that it must
    remember that Shift is down between Shift's keydown and `a`'s.
    """

    def __init__(self, connection, session: str, persona=None, *, acts,
                 latency=None, layout="us", hand=None):
        self.c = connection
        self.session = session
        self.modifiers: set = set()
        self.pressed: set = set()
        #: The codes `down` pressed Shift for on its own (see `down`), so `up`
        #: of the same key releases it; the same for AltGraph.
        self._implicit_shift: set = set()
        self._implicit_altgr: set = set()
        #: The codes `down` sent as the lowercase key of a shortcut (see `_shortcut_letter`), so `up` of the same
        #: name releases that key even if Control was let go first.
        self._lowered: set = set()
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
        self.hand = hand or Hand()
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
        closures = [closure_for(l) for l in layouts]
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
        self._closures = closures
        self._languages = languages
        self._current = current
        self._active = 0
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

    @property
    def _closure(self) -> dict:
        return self._closures[self._active]

    def _reachable(self, board: int, current: dict) -> bool:
        """Whether a user can make `board` active: always, unless switching
        inside a language has no shortcut (the open right-to-left case), when
        only each language's active keyboard is reachable."""
        return self._intra_switch or current[self.profiles[board][0]] == board

    def _keyboard_of(self, name: str, active: int, current: Optional[dict] = None) -> Optional[int]:
        """Which keyboard `name` is typed on with `active` the active one: the
        active one if it has it, else the reachable one that does in the fewest
        presses, as a user goes (back to Armenian, a letter both Armenian
        keyboards have is typed on the one Armenian was left on), Windows' order
        breaking a tie; None when none has it."""
        current = self._current if current is None else current
        if name in self._closures[active]:
            return active
        best = None
        for i, closure in enumerate(self._closures):
            if name in closure and self._reachable(i, current):
                alt, ctrl, _a, _c = self._steps(i, active, current)
                if best is None or alt + ctrl < best[0]:
                    best = (alt + ctrl, i)
        return None if best is None else best[1]

    def _switch_for(self, name: str) -> None:
        """Make active the keyboard `name` is typed on, when it is another."""
        self._switch_to(self._keyboard_of(name, self._active))

    def _chord(self, first: str) -> None:
        """`first` + left Shift, pressed and released with this hand's timing:
        Windows switches once both are up, and the page sees both keys
        (widget/windows hands every key message it gets to the page)."""
        lead_ms, lag_ms = self._plan_shift(1)[0]
        self.down(first)
        self._hold(lead_ms)
        self.down("ShiftLeft")
        self._hold(self._dwell_ms())
        self.up("ShiftLeft")
        self._hold(lag_ms)
        self.up(first)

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
        for _ in range(alt):
            self._chord("AltLeft")
        for _ in range(ctrl):
            self._chord("ControlLeft")

    def _shortcut_letter(self, key: str, held=()) -> str:
        """A capital letter under Control or Meta (and no Shift) is that letter's own key, lowercase.

        ⛔ `press("Control+A")` IS Control+A, NOT Control+Shift+A. The name `A`
        is a character that only exists with Shift (`needs_shift`), and the
        floor of B270 held Shift for it, so the browser got Control+Shift+A:
        `Control+A` did not select all, `Control+C` did not copy, on every
        field of every page, while `Control+a` worked. A hand that presses the
        select-all shortcut does not hold Shift, and the key reports `key: "a"`
        (a capital would need Shift or CapsLock). `Control+Shift+A` is still
        what it says: with Shift held, by the caller or by `held`, nothing
        changes. Only A-Z; any other character that needs Shift is a symbol and
        keeps its Shift.

        ⛔ WHATEVER KEYBOARD IS ACTIVE: the lowercase name then resolves as it
        does when it is asked for by itself, on the keyboard that has it (the
        switch of the hand) or as `UnknownKey` where none has it (F618).
        """
        if len(key) != 1 or not (key.isascii() and key.isupper()):
            return key
        names = set(self.modifiers)
        for m in held:
            try:
                names.add(self.describe(m)["key"])
            except UnknownKey:
                pass  # the press raises for it where it sends the key
        if "Shift" in names or not names & {"Control", "Meta"}:
            return key
        return key.lower()

    def describe(self, key: str) -> dict:
        name = "Control" if key == "ControlOrMeta" else key
        d = self._closure.get(name)
        if d is None:
            raise UnknownKey(
                "unknown key: %r. Valid names are the layout's `code` "
                "values (KeyA, Digit1, Enter), a single character, or an "
                "alias (Shift, Control, Alt, Meta)." % key)
        shift, altgr = "Shift" in self.modifiers, "AltGraph" in self.modifiers
        if altgr and shift and d.get("shift_altgr"):
            d = d["shift_altgr"]
        elif altgr and d.get("altgr"):
            d = d["altgr"]
        elif shift and d.get("shifted"):
            d = d["shifted"]
        d = dict(d)
        # ⛔ With a modifier other than Shift held down, `text` does NOT
        # come out: `Control+a` does not write an "a" into the field. Read
        # in the driver, and without this line a `press("Control+a")` would
        # insert the character. AltGraph is the other exception: it is how
        # a European keyboard reaches `@`, `[`, `{`.
        if self.modifiers - {"Shift", "AltGraph"}:
            d["text"] = ""
        d.update(FIREFOX_OVERRIDES.get(d["key"], {}))
        return d

    def modifier_mask(self) -> int:
        m = 0
        for name in self.modifiers:
            m |= MODIFIER_MASK.get(name, 0)
        return m

    def needs_shift(self, key: str) -> bool:
        """True for a character that only exists with Shift down (`A`, `@`,
        `!`) - by name, never by key code: `Digit2` is a key, `@` is what Shift
        makes of it."""
        d = self._closure.get(key)
        return bool(d and d.get("needs_shift"))

    def needs_altgr(self, key: str) -> bool:
        """True for a character that only exists with AltGr down on this
        keyboard (`@` on an Italian one, `[` on a German one)."""
        d = self._closure.get(key)
        return bool(d and d.get("needs_altgr"))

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
        before = self._modifier_codes()
        target = {key: before.get(key) or [key] for key in ACTION_MODIFIERS if key in wanted}
        lead_ms, lag_ms = self._plan_shift(1)[0] if target != before else (0.0, 0.0)
        try:
            self._turn_modifiers(target, after_ms=lead_ms)
            yield
        except BaseException:
            # What failed is the error the caller gets; a page that is gone has no key left to release.
            with contextlib.suppress(Exception):
                self._turn_modifiers(before, before_ms=lag_ms)
            raise
        self._turn_modifiers(before, before_ms=lag_ms)

    def _modifier_codes(self) -> dict:
        """The keys of the four modifiers that are down, `{"Control": ["ControlRight"]}`."""
        held: dict = {}
        for code in sorted(self.pressed):
            key = (self._closure.get(code) or {}).get("key")
            if key in ACTION_MODIFIERS and key in self.modifiers:
                held.setdefault(key, []).append(code)
        return held

    def _turn_modifiers(self, target: dict, *, before_ms: float = 0.0, after_ms: float = 0.0) -> None:
        """Release and press until the keys of the four modifiers down are those of `target`, in one stroke, in Playwright's order:
        `before_ms` pass before the first event and `after_ms` after the last."""
        held = self._modifier_codes()
        turns = []
        for key in ACTION_MODIFIERS:
            down, wanted = held.get(key, []), target.get(key, [])
            turns += [(self.up, code) for code in down if code not in wanted]
            turns += [(self.down, code) for code in wanted if code not in down]
        if not turns:
            return
        with self._stroking() as stroke:
            if before_ms:
                stroke.hold_until(before_ms)
                self._due(before_ms)
            for turn, code in turns:
                turn(code)
            if after_ms:
                stroke.hold_until(self._at + after_ms)

    # ── the verbs ────────────────────────────────────────────────────────────
    @contextlib.contextmanager
    def _stroking(self, release: bool = False):
        """The stroke this event goes out in: the one running (a `type`, a `press`), or its own, ended with the event."""
        with self.hand.kept():
            self.hand.take(self, release=release)
            came, whole = self.hand.came == self.session, self._stroke is None
            if whole:
                self._at, self._mark, self._last = 0.0, None, None
            with Stroke.within(self, self.c, self.session, now=_now, wait=_wait) as stroke:
                if whole and came and self.persona is not None:
                    # A person who comes back to a page puts the hands on the keyboard before the first key (F606).
                    from ._behaviour import plan_hesitation
                    ms = plan_hesitation(self.persona, "front", self.acts.next("front"))
                    stroke.hold_until(ms)
                    self._due(ms)
                yield stroke
                if whole:
                    self.hand.ends_at(stroke.t0 + self._at / 1000.0, self.pressed)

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
        self.hand.ends_at(self._stroke.t0 + self._at / 1000.0, True)    # before `send`, which may wait for its instant
        self._stroke.send(method, params, self._at)

    def down(self, key: str) -> None:
        with self._stroking():
            self._down(key)

    def _down(self, key: str) -> None:
        # ⛔ A CHARACTER THAT ONLY EXISTS WITH SHIFT IS NEVER SENT WITHOUT IT
        # (B270). `press` and `type` hold Shift themselves, with the timing of
        # this hand; this is the floor under every other way in - a raw
        # `keyboard.down("@")` - so no path can send `@` with `shiftKey:
        # false`, which no keyboard produces. Released by `up` of the same key.
        asked = key
        key = self._shortcut_letter(key)
        self._switch_for(key)  # first: the entry is the one of the keyboard the key is pressed on
        entry = self._closure.get(key)
        if entry:
            # The entry of `_lowered` is for the `down` that made it: a new `down` of the same key that is not a shortcut
            # (a bare capital, pressed later) clears what an earlier `down` that was never closed left behind.
            if key != asked:
                self._lowered.add(entry["code"])
            else:
                self._lowered.discard(entry["code"])
        if self.needs_altgr(key) and "AltGraph" not in self.modifiers:
            self.down("AltGraph")
            self._implicit_altgr.add(self._closure[key]["code"])
        if self.needs_shift(key) and "Shift" not in self.modifiers:
            self.down("Shift")
            self._implicit_shift.add(self._closure[key]["code"])
        d = self.describe(key)
        repeat = d["code"] in self.pressed
        self.pressed.add(d["code"])
        if d["key"] in MODIFIERS:
            self.modifiers.add(d["key"])
        text = d["text"]
        # ⛔ Enter: Gecko generates the text. Sending it explicitly inserts
        # it twice. Read in `RawKeyboardImpl3.keydown`.
        if text == "\r":
            text = ""
        params = self._born({"type": "keydown", "key": d["key"], "code": d["code"],
                             "keyCode": d["keyCodeWithoutLocation"],
                             "location": d["location"], "repeat": repeat,
                             "text": text})
        self._emit("Page.dispatchKeyEvent", params)

    def up(self, key: str) -> None:
        with self._stroking(release=True):
            self._up(key)

    def _up(self, key: str) -> None:
        lower = key.lower()
        if (len(key) == 1 and key.isascii() and key.isupper()
                and self._closure.get(lower, {}).get("code") in self._lowered):
            self._lowered.discard(self._closure[lower]["code"])
            key = lower
        d = self.describe(key)
        if d["key"] in MODIFIERS:
            self.modifiers.discard(d["key"])
        self.pressed.discard(d["code"])
        # ⛔ NO `text` here: Juggler raises `keyup does not support text
        # option` and typing dies halfway through.
        params = self._born({"type": "keyup", "key": d["key"], "code": d["code"],
                             "keyCode": d["keyCodeWithoutLocation"],
                             "location": d["location"], "repeat": False})
        self._emit("Page.dispatchKeyEvent", params)
        if d["code"] in self._implicit_shift:
            self._implicit_shift.discard(d["code"])
            self.up("Shift")
        if d["code"] in self._implicit_altgr:
            self._implicit_altgr.discard(d["code"])
            self.up("AltGraph")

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
        # ⛔ A FINAL KEY THAT ONLY EXISTS WITH SHIFT GETS SHIFT, with this
        # hand's lead and release (B270): `press("@")` used to send `@` with
        # `shiftKey: false`.
        # ⛔ AND ONE THAT ONLY EXISTS WITH ALTGR GETS ALTGRAPH the same way:
        # `press("@")` on an Italian keyboard is AltGr+ò, `press("{")` is
        # AltGr+Shift+è. Each held modifier has its own lead and release.
        final = self._shortcut_letter(final, held)
        self._switch_for(final)
        holds = [m for m, needed in (("AltGraph", self.needs_altgr(final)),
                                     ("Shift", self.needs_shift(final)))
                 if needed and m not in self.modifiers and m not in held]
        timings = self._plan_shift(len(holds))
        for m in held:
            self.down(m)
        try:
            for m, (lead_ms, _) in zip(holds, timings):
                self.down(m)
                self._hold(lead_ms)
            try:
                self.down(final)
                self._hold(dwell_ms)
                self.up(final)
                released = self._at
            finally:
                for m, (_, lag_ms) in reversed(list(zip(holds, timings))):
                    self._hold(lag_ms)
                    self.up(m)
        finally:
            for m in reversed(held):
                self.up(m)
        return released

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
        # The keyboard each character is typed on, decided before the first
        # key: the Shift runs below depend on it.
        boards, active, current = [], self._active, dict(self._current)
        for ch in units:
            board = self._keyboard_of(ch, active, current) if len(ch) == 1 else None
            boards.append(board)
            if board is not None and board != active:
                _a, _c, active, current = self._steps(board, active, current)
        # ⛔ A RUN OF CHARACTERS THAT ONLY EXIST WITH SHIFT IS TYPED UNDER ONE
        # SHIFT, the way a hand types `ABC` or `!!` (B270). Shift goes down
        # its lead before the run's first key and comes up its lag after the
        # run's last; both are taken out of the gaps around the run, so the
        # per-key rhythm `plan_typing` drew stays what it was. A gap too
        # short for one of them is shared between the two, in their
        # proportion, so Shift never falls on the letter beside it (F607).
        shifted = [board is not None
                   and bool(self._closures[board][ch].get("needs_shift"))
                   and "Shift" not in self.modifiers
                   for ch, board in zip(units, boards)]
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
