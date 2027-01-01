"""Every state of the keyboard, every gesture, on the keyboard files of Windows: four rules instead of hand-picked cases.

The cases written by hand missed, four times, the crossing of two states: an accent waiting and a text, AltGr held and a click, CapsLock
held and a word. Here a `Pc` that knows nothing of the core reads the events a gesture sends, as Windows and Firefox would have made them:
what a key says is the keyboard's file (`cell`, `pairs`) read as `KeyboardLayout::InitNativeKey` reads it, and AltGr is the kernel's
`xxxAltGr` (win32kbase.sys 10.0.26100.10248): the left Control goes down with the right Alt unless a finger is on a Control, and comes up before
it unless a finger is on the left one. The rules:

- text: the text asked for comes out, whatever was left waiting, locked or held (a modifier that makes a shortcut apart);
- key: every `key` is what that key says in that state;
- hand: no event a hand does not make: a key down twice without `repeat`, one up that was not down, a key more than the character takes,
  a finger of the caller lifted for nothing;
- state: afterwards the fingers, CapsLock and the modifiers are the caller's.

One gesture in `EVERY` is run, always the same ones; `EVERY = 1` runs them all (about a minute).
"""
from __future__ import annotations

import collections
import functools
import itertools
import random
import re

import pytest

from invisible_core.juggler import keyboard as core
from invisible_core.juggler import keylayouts_windows as table
from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler._graphemes import graphemes

pytestmark = pytest.mark.unit

EVERY = 12
RU, US = "0419:00000419", "0409:00000409"
FOUR = {"Tab": "\t", "Enter": "\n", "Backspace": "", "Escape": ""}  # what the four that type a control character write in a field


# ── what Windows says ───────────────────────────────────────────────────────
@functools.lru_cache(maxsize=None)
def codes(klid):
    """The keys of this keyboard that may type."""
    return [code for code, number in zip(table.CODES.split(), table.LAYOUTS[klid]["keyCodes"].split()) if number != "0"]


@functools.lru_cache(maxsize=None)
def _file(klid):
    return {bits: dict(zip(table.CODES.split(), row.split("\t"))) for bits, row in table.LAYOUTS[klid]["rows"].items()}


def typed(klid, code, shift, mod, caps):
    """What the file has for a key in a state, a NUL first when it is a dead key."""
    bits = shift + {"Control": 2, "AltGr": 6}.get(mod, 0) + 8 * caps
    return _file(klid).get(bits, _file(klid).get(bits & 7, {})).get(code, "")


@functools.lru_cache(maxsize=None)
def pairs(klid):
    """(dead character, character) -> what the two make, a NUL first when it is dead too."""
    return {(dead, pair[0]): pair[1:] for dead, made in table.LAYOUTS[klid]["accents"].items() for pair in re.findall(".\0?.", made, re.S)}


@functools.lru_cache(maxsize=None)
def cell(klid, code, shift, mod, caps):
    """(the character, is it dead, is it written), as Firefox reads them (`VirtualKey::GetUniChars`): with Control or AltGr a key its file
    gives nothing says what it says without them."""
    own = typed(klid, code, shift, mod, caps)
    return (own.lstrip("\0"), own[:1] == "\0", mod in ("", "AltGr")) if own else (typed(klid, code, shift, "", caps).lstrip("\0"), False, False)


def levels(klid, lock, want, dead=False):
    """The states without Control a character is on, with CapsLock as `lock`: (code, shift, mod)."""
    return [state for state in itertools.product(codes(klid), (0, 1), ("", "AltGr")) if cell(klid, *state, lock) == (want, dead, True)]


@functools.lru_cache(maxsize=None)
def fewest(klid, ch, caps):
    """How many keys go down for a character: those of its level; without one, of its dead key and its key (the longest of the ways a file
    gives); without that either, the same with CapsLock turned over and back. 99 when no key types it."""
    def keys(want, lock, dead=False):
        return min((1 + shift + (mod == "AltGr") for _code, shift, mod in levels(klid, lock, want, dead)), default=99)
    for lock, turn in ((caps, 0), (1 - caps, 2)):
        composed = [keys(dead, lock, True) + keys(own, lock) for (dead, own), made in pairs(klid).items() if made == ch]
        best = min(keys(ch, lock), 99)
        best = best if best < 99 else max((w for w in composed if w < 99), default=99)
        if best < 99:
            return best + turn
    return 99


@functools.lru_cache(maxsize=None)
def characters(klid):
    out = {cell(klid, *state, caps)[0] for state in itertools.product(codes(klid), (0, 1), ("", "AltGr")) for caps in (0, 1)}
    return sorted(ch for ch in out | set(pairs(klid).values()) if len(ch) == 1 and ch >= " " and fewest(klid, ch, 0) < 99)


def written(klid, ch, caps, held):
    """What may come out for a character asked for: itself; with the caller's Shift, for one of the plain level, what its key says with Shift
    (`a` is `A`, `1` is `!`: Playwright's rule)."""
    if held != "Shift":
        return {ch}
    for lock in (caps, 1 - caps):  # the second when CapsLock is turned over for it
        if levels(klid, lock, ch):
            plain = [code for code, shift, mod in levels(klid, lock, ch) if not shift and not mod]
            up = {cell(klid, code, 1, "", lock) for code in plain if not lock or cell(klid, code, 0, "", 0) == cell(klid, code, 0, "", 1)}
            return {"" if dead else c or ch for c, dead, _w in up} or {ch}
    return {ch}


def fits(text, sets):
    return not text if not sets else any(text.startswith(c) and fits(text[len(c):], sets[1:]) for c in sets[0])


class Pc:
    """Windows and Firefox reading the events: what they write, and what in them no keyboard makes."""

    def __init__(self, klid):
        self.klid, self.caps, self.dead, self.dead_keys = klid, 0, "", set()
        self.fingers, self.down = set(), set()  # gafRawKeyState and gafAsyncKeyState: the Control of AltGr is only in the second
        self.text, self.bad, self.presses, self.lifted = "", [], 0, []
        self.asked = False    # the gesture asks for a text, which drops the accent waiting: with free hands the rule of the text judges it
        self.accord = False   # the next ControlLeft is the accord's, a finger, and not the one of AltGr
        self.click = None

    def modifiers(self):
        names = {re.sub("(Left|Right)$", "", code) for code in self.down} & {"Shift", "Control", "Alt", "Meta"}
        altgr = "AltRight" in self.down and table.LAYOUTS[self.klid]["altGr"]
        return names - {"Control", "Alt"} | {"AltGr"} if altgr else names

    def read(self, events, callers=frozenset()):
        faked = False
        for i, (kind, p, board) in enumerate(events):
            if board and board != self.klid:
                self.klid, self.dead, self.dead_keys = board, "", set()
            if kind == "click":
                self.click = (p, self.modifiers())
                continue
            if kind == "Page.insertText":
                self.text += p["text"]
                continue
            code, kind, altgr = p["code"], p["type"], table.LAYOUTS[self.klid]["altGr"]
            fakes = not {"ControlLeft", "ControlRight"} & self.fingers if kind == "keydown" else "ControlLeft" not in self.fingers
            if code == "AltRight" and altgr and fakes != faked:
                self.bad.append(("hand", "the left Control of AltGr", kind))
            after = events[i + 1][1] if i + 1 < len(events) else {}
            faked = code == "ControlLeft" and altgr and fakes and (after.get("code"), after.get("type")) == ("AltRight", kind)
            if faked and kind == "keydown" and self.accord:
                faked = self.accord = False
            if kind == "keydown":
                if p["repeat"] != (code in self.down):
                    self.bad.append(("hand", "repeat", p["repeat"], code))
                if not faked:
                    self.fingers.add(code)
                    self.presses += code not in self.down
                if code == "CapsLock" and code not in self.down:
                    self.caps ^= 1
                mods = self.modifiers()
            else:
                if code not in self.down and not faked:
                    self.bad.append(("hand", "up and it was not down", code))
                if not faked:
                    self.fingers.discard(code)
                    self.lifted += [code] if code in callers else []
                self.down.discard(code)
                mods = self.modifiers()
            want = self._says(p, code, kind, mods)
            if kind == "keydown":
                self.down.add(code)
                if p["text"] not in ("", p["key"]):
                    self.bad.append(("key", "text", p["text"], p["key"]))
            if want != p["key"]:
                self.bad.append(("key", "%s %s under %s" % (kind, code, sorted(mods)), want, p["key"]))

    def _says(self, p, code, kind, mods):
        shift, meta = int("Shift" in mods), "Meta" in mods
        mod = "AltGr" if "AltGr" in mods or {"Control", "Alt"} <= mods else "Control" if "Control" in mods else "Alt" if "Alt" in mods else ""
        if code in codes(self.klid):
            ch, dead, writes = cell(self.klid, code, shift, mod, self.caps)
            shortcut = mod == "Control" or meta  # the engine matches a shortcut by this character: it keeps its own, and the accent is spent
            if self.asked and kind == "keydown" and p["key"] in (ch, "Dead"):
                self.dead, self.dead_keys = "", set()
            waiting = self.dead
            both = pairs(self.klid).get((waiting, ch), waiting + ch) if waiting and ch else ""
            if kind == "keyup":
                return "Dead" if code in self.dead_keys else both.lstrip("\0") if both and not shortcut else ch
            if both and not shortcut:
                if both[0] == "\0":
                    self.dead = both[1:]
                    self.dead_keys.add(code)
                    return "Dead"
                self.dead, self.dead_keys = "", set()
                self.text += both if mod != "Alt" else ""
                return both
            if dead and not both:
                self.dead, self.dead_keys = ch, {code}
                return "Dead"
            if both:
                self.dead, self.dead_keys = "", set()
            elif writes and not meta:
                self.text += ch
            return ch
        if code in FOUR and kind == "keydown":
            # with Control all but Tab, with Control and Shift or with AltGr none (ToUnicodeEx on every file)
            if self.dead and mod != "AltGr" and not (mod == "Control" and (code == "Tab" or shift)):
                dead, self.dead, self.dead_keys = self.dead, "", set()
                self.text += dead
                return dead
            self.text += FOUR[code] if mod == "" and not meta else ""
        return code if code in FOUR else p["key"]


# ── the states and the gestures ─────────────────────────────────────────────
HELD = {"": [], "AltGr": ["AltRight"], "Shift": ["Shift"], "Control": ["Control"], "right Control": ["ControlRight"], "Alt": ["Alt"], "Meta": ["Meta"],
        "Control and Alt": ["Control", "Alt"], "Control, then AltGr": ["Control", "AltRight"], "the A key": ["KeyA"]}


def states(klid):
    """(accent, CapsLock, fingers) -> the caller's gestures that make it."""
    dead = next(((code, shift) for shift in (0, 1) for code in codes(klid) if cell(klid, code, shift, "", 0)[1]), None)
    accents, held = {"": []}, {name: [("down", key) for key in keys] for name, keys in HELD.items()}
    if dead:
        accents["an accent waiting"] = [("press", "Shift+" * dead[1] + dead[0])]
        held["the dead key"] = [("down", dead[0])]
    locks = {"": [], "CapsLock on": [("press", "CapsLock")], "CapsLock held": [("down", "CapsLock")]}
    for (a, accent), (c, lock), (h, fingers) in itertools.product(accents.items(), locks.items(), held.items()):
        yield (a, c, h), lock + fingers + accent


def gestures(klid, held, r):
    """name -> (the calls, the text asked for or None)."""
    groups = collections.defaultdict(list)
    for ch in characters(klid):
        groups[fewest(klid, ch, 0)].append(ch)
    pick = lambda: r.choice(groups[r.choice(sorted(groups))])  # noqa: E731
    one, two, word, code = pick(), pick(), " ".join(pick() for _ in range(4)), r.choice(codes(klid))
    word = word if len(graphemes(word)) == len(word) else one  # a cluster goes in whole, with no key
    address = "in@x" if "@" in characters(klid) else "inx"
    press = lambda *keys: [("press", key) for key in keys]  # noqa: E731
    out = {
        "type": ([("type", word)], word), "type an address": ([("type", address)], address), "type one": ([("type", one)], one),
        "press a character": (press(two), two), "down and up of a character": ([("down", two), ("up", two)], two),
        "type what has no key": ([("type", "\u4e2d")], "\u4e2d"), "Shift+character": (press("Shift+" + one), one),
        "empty a field": (press("Delete"), None), "press a code": (press(code), None), "a code held": ([("down", code), ("down", code), ("up", code)], None),
        "Shift+code": (press("Shift+" + code), None), "Control+code": (press("Control+" + code), None), "Control+character": (press("Control+" + one), None),
        "AltGr+code": (press("AltGraph+" + code), None), "AltGr+character": (press("AltGraph+" + one), None), "Control+Alt+code": (press("Control+Alt+" + code), None),
        "CapsLock+character": (press("CapsLock+" + one), None), "Tab": (press("Tab"), None), "Enter": (press("Enter"), None), "an arrow": (press("ArrowLeft"), None),
        "Control+Enter": (press("Control+Enter"), None), "Control+Shift+Enter": (press("Control+Shift+Enter"), None),
        "no such key": (press("Control+Shift+NoSuchKey"), None), "no such key inside": (press("Control+NoSuchKey+KeyA"), None),
        "a reply that fails": ([("answered", one, two)], None),
        "AltGr held": ([("down", "AltGraph"), ("down", "AltGraph"), ("up", "AltGraph")], None),
        "Control on AltGr": ([("down", "AltGraph"), ("down", "Control"), ("up", "AltGraph"), ("press", "KeyA"), ("up", "Control")], None),
        "AltGr up before the character": ([("down", "AltGraph"), ("down", one), ("up", "AltGraph"), ("up", one)], None),
        "Shift up before the character": ([("down", "Shift"), ("down", two), ("up", "Shift"), ("up", two)], None),
    }
    for mods in ([], ["Shift"], ["Control"], ["Alt", "Shift"]):
        out["click with %s" % mods] = ([("click", mods)], None)
    own = {"AltGr held": ("AltGr",), "AltGr up before the character": ("AltGr",), "Shift up before the character": ("Shift",),
           "Control on AltGr": ("AltGr", "Control,", "Control and")}  # a gesture that lifts the caller's finger itself is no gesture of that state
    return {name: what for name, what in out.items() if not any(w in held + ("," if held == "Control" else "") for w in own.get(name, ()))
            and not (name == "a code held" and held.startswith("the ") and code in (HELD.get(held) or [code]))}


def changes(klid, boards, r):
    """The gestures of a persona with more than one keyboard: a character only another one has, and a keyboard changed under a key held."""
    mine = characters(klid)
    others = [ch for _lang, other in boards if other != klid for ch in characters(other) if ch not in mine and ch > " "]
    one, two, other = r.choice(mine), r.choice(mine), r.choice(others or mine)
    return {"press a character of another keyboard": ([("press", other)], other), "type across keyboards": ([("type", one + other + one)], one + other + one),
            "Control+character of another keyboard": ([("press", "Control+" + other)], None),
            "a keyboard changed under a character": ([("down", two), ("set_layout", RU if klid != "00000419" else US), ("up", two)], None)}


class _Wire:
    def __init__(self):
        self.events, self.keyboard, self.fails = [], None, False

    def send(self, method, params, **kw):
        board = self.keyboard.layout if self.keyboard else None
        self.events.append((method, dict(params), core.LAYOUT_ALIASES.get(board, board)))
        if self.fails and params.get("type") == "keyup":
            self.fails = False
            raise RuntimeError("the page has the key, its reply is an error")
        return {}


def _act(wire, kb, verb, *args):
    if verb == "click":
        with kb.modifiers_held(args[0]):
            wire.events.append(("click", {"mask": kb.modifier_mask()}, None))
    elif verb == "answered":
        wire.fails = True
        with kb.one_command() as answered:
            for key in args:
                kb.press(key)
                answered()
    else:
        getattr(kb, verb)(*args)


def reds(klid, boards, state, setup, name, calls, want):
    """What the four rules say of one gesture in one state, and what was sent."""
    wire = _Wire()
    kb = core.Keyboard(wire, "S", None, acts=PageActs(1), layout=boards or klid)
    wire.keyboard = kb if boards else None
    pc, held = Pc(klid), state[2]
    for call in setup:
        _act(wire, kb, *call)
        pc.read(wire.events)
        del wire.events[:]
    mine, lock, start, presses, sent, refused = frozenset(pc.fingers), pc.caps, pc.text, pc.presses, [], False
    pc.bad, pc.asked = [], want is not None or "character" in name or name == "a reply that fails"
    if name == "AltGr+character" and table.LAYOUTS[klid]["altGr"]:  # AltGr with the key of a character that is not on AltGr is that key, not a text
        ways = levels(klid, lock, calls[0][1][-1]) or levels(klid, 1 - lock, calls[0][1][-1])
        pc.asked = bool(ways) and all(mod for _code, _shift, mod in ways)
    pc.accord = "Control+" in name or name == "no such key inside"
    for call in calls:
        try:
            _act(wire, kb, *call)
        except core.UnknownKey:
            refused = True
        except RuntimeError:
            pass
        sent += wire.events
        pc.read(wire.events, mine)
        del wire.events[:]
        if refused:
            break
    out, text = list(pc.bad), pc.text[len(start):]
    shifted = "Shift" if name == "Shift+character" or held == "Shift" else held
    if want is not None and held in ("", "the A key", "the dead key", "AltGr", "Shift") and not (held == "AltGr" and not table.LAYOUTS[klid]["altGr"]):
        reachable = not boards or kb._intra_switch  # a right-to-left persona changes no keyboard inside a language
        made = {two for _lang, one in boards or [(None, klid)] for two in pairs(one).values()}
        if refused and reachable and not (shifted in ("AltGr", "Shift") and want in made):  # an accent wants free hands
            out.append(("text", "refused"))
        elif not refused and not boards and not fits(text, [written(klid, ch, lock, shifted) | written(klid, ch, 1 - lock, shifted) for ch in want]):
            out.append(("text", "another text", text))
        # a finger on AltGr or Shift while the keyboard changes: no rule for the text, the right Alt is an Alt on a keyboard without AltGr
        elif not refused and boards and held not in ("Shift", "AltGr") and text != want:
            out.append(("text", "another text", text))
        if len(want) == 1 and not held and not boards and name != "Shift+character" and not refused and pc.presses - presses > fewest(klid, want, lock):
            out.append(("hand", "more keys than the character takes", pc.presses - presses, fewest(klid, want, lock)))
    gone = refused and name in ("AltGr up before the character", "Shift up before the character", "a keyboard changed under a character")
    # `press` and `up` leave the key they name up, the caller's own as well: Playwright's contract
    named = {p["code"] for _m, p, _b in sent if p.get("type") == "keydown"} if held.startswith("the ") else set()
    if pc.fingers != mine and not gone and not pc.fingers ^ mine <= named:
        out.append(("state", "fingers", sorted(pc.fingers ^ mine)))
    if pc.caps != lock and name != "CapsLock+character":
        out.append(("state", "CapsLock", pc.caps))
    put_back = {"CapsLock"} | ({"ShiftLeft", "AltRight"} if pc.asked else set()) | (set(pc.lifted) if name.startswith("click") else set()) | named
    if set(pc.lifted) - put_back:
        out.append(("hand", "a finger of the caller lifted", pc.lifted))
    if name.startswith("click"):
        mask = sum(value for m, value in core.MODIFIER_MASK.items() if m in pc.click[1])
        if mask != pc.click[0]["mask"]:
            out.append(("key", "the mask of the click", mask, pc.click[0]["mask"]))
    return out, sent


def sweep(every=1, part=0):
    """(how many gestures, [(red, keyboard, state, gesture, calls, what was sent)])."""
    r, count, found = random.Random(7), 0, []
    sets = {tuple(tuple(p) for p in boards): None for tag, boards in table.LOCALE_KEYBOARDS.items() if tag and len(boards) > 1}
    for klid, boards in [(klid, None) for klid in sorted(table.LAYOUTS)] + [(boards[0][1], boards) for boards in sets]:
        for state, setup in states(klid):
            for name, (calls, want) in (changes(klid, boards, r) if boards else gestures(klid, state[2], r)).items():
                count += 1
                if count % every == part:
                    bad, sent = reds(klid, boards, state, setup, name, calls, want)
                    found += [(red, klid, state, name, calls, [(p.get("type", m), p.get("key", p.get("text")), p.get("code")) for m, p, _b in sent]) for red in bad]
    return count // every, found


def test_every_gesture_in_every_state_is_the_one_of_a_hand_on_a_windows_keyboard(monkeypatch):
    monkeypatch.setattr(core, "closure_for", functools.lru_cache(maxsize=None)(core.closure_for))
    count, found = sweep(EVERY)
    assert count > 15000, "the sweep ran on %d gestures" % count
    assert not found, "%d reds of %d gestures: %s\n%s" % (
        len(found), count, dict(collections.Counter(red[0][0] for red in found)), "\n".join(str(red) for red in found[:8]))
