"""What a key says is read in the keyboard's Windows file for the state the keyboard is in: modifiers, CapsLock, an accent waiting.

The expected values are Windows' (`ToUnicodeEx` on the pinned files of build 26300.9711) reported as Firefox reports them
(widget/windows/KeyboardLayout.cpp; its own cases are in widget/tests/test_keycodes.xhtml). No browser.
"""
from __future__ import annotations

import pytest

from invisible_core.juggler._behaviour import PageActs, TypingPersona, _hand
from invisible_core.juggler.keyboard import Keyboard, UnknownKey, closure_for
from invisible_core.juggler.keylayouts_windows import LAYOUTS

pytestmark = pytest.mark.unit

ES, FR, DE, CH = "0c0a:0000040A", "040c:0000040C", "0407:00000407", "0807:00000807"
AR, IU, BG = "0401:00000401", "045d:0001045D;0409:00000409", "0402:00030402"


class _Fake:
    def __init__(self):
        self.events = []

    def send(self, method, params, **kw):
        self.events.append(("insert", params["text"], "") if method == "Page.insertText"
                           else (params["type"], params["key"], params["code"]))
        return {}


def _run(layout, *acts):
    c = _Fake()
    kb = Keyboard(c, "S", None, acts=PageActs(1), layout=layout)
    for verb, *args in acts:
        getattr(kb, verb)(*args)
    return c.events, kb


def _press(*keys):
    return [("press", key) for key in keys]


def _keys(events, kind="keydown"):
    return [key for t, key, _ in events if t == kind]


@pytest.mark.parametrize("layout, keys, downs, ups", [
    (DE, ["Backquote"], ["Dead"], ["Dead"]),
    (ES, ["Quote", "KeyE"], ["Dead", "é"], ["Dead", "e"]),
    (ES, ["Quote", "Quote", "KeyE"], ["Dead", "´´", "e"], ["Dead", "´", "e"]),                  # test_keycodes.xhtml:4720-4726
    (ES, ["Quote", "KeyQ"], ["Dead", "´q"], ["Dead", "q"]),
    (ES, ["Quote", "Tab", "KeyE"], ["Dead", "´", "e"], ["Dead", "Tab", "e"]),                    # Windows: the accent and a TAB
    (ES, ["Quote", "Enter", "KeyE"], ["Dead", "´", "e"], ["Dead", "Enter", "e"]),
    (ES, ["Quote", "Backspace", "KeyE"], ["Dead", "´", "e"], ["Dead", "Backspace", "e"]),
    (ES, ["Quote", "ArrowLeft", "KeyE"], ["Dead", "ArrowLeft", "é"], ["Dead", "ArrowLeft", "e"]),
    (ES, ["Alt+BracketLeft", "Alt+KeyA"], ["Alt", "Dead", "Alt", "à"], ["Dead", "Alt", "a", "Alt"]),  # test_keycodes.xhtml:4828-4841
    (ES, ["Quote", "Control+a", "KeyE"], ["Dead", "Control", "a", "e"], ["Dead", "a", "Control", "e"]),
    (ES, ["Quote", "Control+Enter", "KeyE"], ["Dead", "Control", "´", "e"], ["Dead", "Enter", "Control", "e"]),
    (ES, ["Quote", "Control+Backspace", "KeyE"], ["Dead", "Control", "´", "e"], ["Dead", "Backspace", "Control", "e"]),
    (ES, ["Quote", "Control+Escape", "KeyE"], ["Dead", "Control", "´", "e"], ["Dead", "Escape", "Control", "e"]),
    (ES, ["Quote", "Control+Tab", "KeyE"], ["Dead", "Control", "Tab", "é"], ["Dead", "Tab", "Control", "e"]),
    (ES, ["Quote", "Control+Shift+Enter", "KeyE"], ["Dead", "Control", "Shift", "Enter", "é"], ["Dead", "Enter", "Shift", "Control", "e"]),
    (ES, ["Quote", "Control+Shift+Backspace", "KeyE"], ["Dead", "Control", "Shift", "Backspace", "é"],
     ["Dead", "Backspace", "Shift", "Control", "e"]),
    (ES, ["Quote", "Control+Shift+Escape", "KeyE"], ["Dead", "Control", "Shift", "Escape", "é"],
     ["Dead", "Escape", "Shift", "Control", "e"]),
    (DE, ["Control+Equal"], ["Control", "´"], ["´", "Control"]),
    (DE, ["AltGraph+Equal"], ["AltGraph", "´"], ["´", "AltGraph"]),
    (AR, ["KeyB"], ["لا"], ["لا"]),
    ("us", ["CapsLock", "KeyA", "Shift+KeyA"], ["CapsLock", "A", "Shift", "a"], ["CapsLock", "A", "a", "Shift"]),
])
def test_a_key_says_what_windows_and_firefox_say_in_that_state(layout, keys, downs, ups):
    events, _ = _run(layout, *_press(*keys))
    assert (_keys(events), _keys(events, "keyup")) == (downs, ups)


def test_the_accent_waiting_is_in_the_release_of_a_key_held_before_it():
    events, _ = _run(ES, ("down", "a"), ("down", "Quote"), ("up", "a"), ("up", "Quote"))
    assert _keys(events, "keyup") == ["á", "Dead"]


@pytest.mark.parametrize("key", ["a", "A", "@"])
def test_a_key_held_while_the_keyboard_changes_is_released(key):
    events, kb = _run("0410:00000410", ("down", key), ("set_layout", "0419:00000419"), ("up", key))
    assert not kb.pressed and not kb.modifiers
    assert sorted(code for t, _, code in events if t == "keydown") == sorted(code for t, _, code in events if t == "keyup")
    assert _keys(events, "keyup")[0] in ("ф", "Ф", "ж"), "the release says what the keyboard active then says"


def test_a_character_with_a_dead_key_is_typed_with_it():
    for verb in ("press", "type"):
        events, _ = _run(FR, (verb, "ê"))
        assert events == [("keydown", "Dead", "BracketLeft"), ("keyup", "Dead", "BracketLeft"), ("keydown", "ê", "KeyE"), ("keyup", "e", "KeyE")]
    events, _ = _run(CH, ("type", "Ä"))
    assert _keys(events) == ["Dead", "Shift", "Ä"]
    with pytest.raises(UnknownKey):  # under a modifier the dead key would be another one
        _run(FR, ("press", "Control+ê"))


def test_capslock_is_turned_over_once_for_a_word_and_comes_back():
    events, kb = _run(IU, ("type", "ᐃᓄᒃᑎᑐᑦ"))
    assert _keys(events) == ["CapsLock", *"ᐃᓄᒃᑎᑐᑦ", "CapsLock"] and not kb.caps
    events, kb = _run(BG, ("press", "Ь"))
    assert _keys(events) == ["CapsLock", "Ь", "CapsLock"] and not kb.caps
    events, kb = _run("us", ("press", "CapsLock"), ("type", "hi"))
    assert _keys(events) == ["CapsLock", "CapsLock", "h", "i", "CapsLock"] and kb.caps


def test_capslock_held_by_the_caller_is_pressed_by_nobody_else():
    events, kb = _run("us", ("down", "CapsLock"), ("type", "hi"), ("up", "CapsLock"))
    assert (_keys(events), _keys(events, "keyup")) == (["CapsLock", "H", "I"], ["H", "I", "CapsLock"]) and kb.caps
    events, kb = _run("us", ("press", "CapsLock+a"))
    assert (_keys(events), _keys(events, "keyup")) == (["CapsLock", "A"], ["A", "CapsLock"]) and kb.caps


def test_a_shift_held_by_the_caller_is_not_pressed_again_to_change_keyboard():
    events, _ = _run("0409:00000409,0419:00000419", ("down", "Shift"), ("type", "ф"), ("up", "Shift"))
    assert [code for t, _, code in events].count("ShiftLeft") == 2, events


def test_a_capital_typed_under_control_holds_no_shift():
    events, _ = _run("us", ("down", "Control"), ("type", "A"), ("up", "Control"))
    assert _keys(events) == ["Control", "a"]


def test_every_character_of_every_keyboard_leaves_it_as_it_was():
    for klid in LAYOUTS:
        for ch in [n for n in closure_for(klid) if len(n) == 1 and n >= " "][::7]:
            events, kb = _run(klid, ("press", ch))
            assert ch in _keys(events), (klid, ch, events)
            assert not kb.pressed and not kb.modifiers and not kb.caps, (klid, ch)


def test_the_hand_before_a_character_is_the_one_of_the_key_pressed_first():
    assert _hand("ê", "fr") == "L" and _hand("ê", "fr", first=True) == "R"
    persona, c = TypingPersona.from_seed(1), _Fake()
    Keyboard(c, "S", persona, acts=PageActs(1), layout=FR).type("ê")
    assert _keys(c.events) == ["Dead", "ê"]
