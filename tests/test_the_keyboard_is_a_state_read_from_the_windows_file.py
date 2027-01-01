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
    def __init__(self, fails_on=None):
        self.events, self.texts, self.at, self.sent, self.fails_on = [], [], [], [], fails_on

    def send(self, method, params, **kw):
        if self.fails_on and params.get("key") == self.fails_on:
            self.fails_on = None
            raise RuntimeError("the page did not answer")
        if params.get("type") == "keydown":
            self.texts.append((params["code"], params["text"]))
        if "type" in params:
            self.sent.append("-+"[params["type"] == "keydown"] + params["code"] + " again" * bool(params["repeat"]))
        self.at.append(params.get("at"))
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
    (DE, ["AltGraph+Equal"], ["Control", "AltGraph", "´"], ["´", "Control", "AltGraph"]),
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


def test_the_text_asked_is_the_text_typed_with_capslock_on():
    """The way of typing a character is read on the row of the state as it is: with CapsLock on, `H` is the key alone and `h` is Shift
    and the key. Five keys for a word in capitals after CapsLock, as on retail (53063210978); no CapsLock is pressed for them."""
    events, kb = _run("us", ("press", "CapsLock"), ("type", "HELLO"))
    assert _keys(events) == ["CapsLock", *"HELLO"] and kb.caps
    events, kb = _run("us", ("down", "CapsLock"), ("type", "HI"), ("up", "CapsLock"))
    assert (_keys(events), _keys(events, "keyup")) == (["CapsLock", "H", "I"], ["H", "I", "CapsLock"]) and kb.caps
    events, kb = _run("us", ("down", "CapsLock"), ("type", "hi"), ("up", "CapsLock"))
    assert _keys(events) == ["CapsLock", "Shift", "h", "i"] and kb.caps
    events, kb = _run("us", ("press", "CapsLock+A"))
    assert (_keys(events), _keys(events, "keyup")) == (["CapsLock", "A"], ["A", "CapsLock"]) and kb.caps
    events, kb = _run("us", ("press", "CapsLock+a"))
    assert _keys(events) == ["CapsLock", "Shift", "a"] and kb.caps and not kb.modifiers


def test_a_finger_on_capslock_lifts_and_presses_it_again_for_a_character_of_the_other_side():
    events, kb = _run(BG, ("down", "CapsLock"), ("type", "ь"))
    assert events[1:] == [("keyup", "CapsLock", "CapsLock"), ("keydown", "CapsLock", "CapsLock"), ("keydown", "ь", "KeyA"), ("keyup", "ь", "KeyA"),
                          ("keyup", "CapsLock", "CapsLock"), ("keydown", "CapsLock", "CapsLock")], events
    assert kb.caps and kb.pressed == {"CapsLock"}


@pytest.mark.parametrize("verb", ["type", "press"])
def test_a_text_asked_for_does_not_compose_with_an_accent_left_waiting(verb):
    """A character is a text, a `code` is a key: the `e` asked for is an `e`, the key of `e` is `é`."""
    for text in ("in@x",) if verb == "type" else "in@x":
        c = _Fake()
        kb = Keyboard(c, "S", None, acts=PageActs(1), layout=ES)
        kb.press("Quote")
        getattr(kb, verb)(text)
        assert [text for _code, text in c.texts if text] == list(text), c.events
    events, _ = _run(ES, ("press", "Quote"), ("press", "KeyE"))
    assert _keys(events) == ["Dead", "é"]


def test_capslock_turned_for_a_command_that_fails_is_turned_back():
    """A client reads the replies between the pieces of one command (`one_command`, `answered`): the failure comes out inside it."""
    c = _Fake(fails_on="Ь")
    kb = Keyboard(c, "S", None, acts=PageActs(1), layout=BG)
    with pytest.raises(RuntimeError):
        with kb.one_command() as answered:
            kb.press("Ь")
            answered()
    assert _keys(c.events).count("CapsLock") == 2 and _keys(c.events)[-1] == "CapsLock" and not kb.caps, c.events


# The row of retail, `AltRight+q` on the German keyboard, 5 of 5 (53063210978) and 20 of 20 (53073882039): down ControlLeft, down
# AltRight, the key, up ControlLeft, up AltRight, the two keys of AltGr with one time stamp.
def test_altgr_is_the_two_keys_windows_makes_of_it():
    c = _Fake()
    Keyboard(c, "S", TypingPersona.from_seed(1), acts=PageActs(1), layout=DE).press("@")
    assert [e for e in c.events] == [("keydown", "Control", "ControlLeft"), ("keydown", "AltGraph", "AltRight"), ("keydown", "@", "KeyQ"),
                                     ("keyup", "@", "KeyQ"), ("keyup", "Control", "ControlLeft"), ("keyup", "AltGraph", "AltRight")]
    assert c.at[0] == c.at[1] and c.at[4] == c.at[5] and c.at[1] < c.at[2] < c.at[3] < c.at[4], c.at
    assert c.texts == [("ControlLeft", ""), ("AltRight", ""), ("KeyQ", "@")]


# The kernel of Windows (`xxxAltGr`, win32kbase.sys 10.0.26100.10248): down, the left Control unless a finger is on a Control; up, unless one is on
# the left Control. It reads the fingers (`gafRawKeyState`), where its own Control is not.
@pytest.mark.parametrize("acts, sent", [
    ([("down", "AltGraph"), ("down", "AltGraph"), ("up", "AltGraph")],
     ["+ControlLeft", "+AltRight", "+ControlLeft again", "+AltRight again", "-ControlLeft", "-AltRight"]),
    ([("down", "Control"), ("press", "@"), ("up", "Control")], ["+ControlLeft", "+AltRight", "+KeyQ", "-KeyQ", "-AltRight", "-ControlLeft"]),
    ([("down", "ControlRight"), ("press", "@"), ("up", "ControlRight")],
     ["+ControlRight", "+AltRight", "+KeyQ", "-KeyQ", "-ControlLeft", "-AltRight", "-ControlRight"]),
    ([("down", "AltGraph"), ("down", "Control"), ("up", "AltGraph"), ("press", "KeyA"), ("up", "Control")],
     ["+ControlLeft", "+AltRight", "+ControlLeft again", "-AltRight", "+KeyA", "-KeyA", "-ControlLeft"]),
])
def test_the_control_of_altgr_is_an_event_of_altgr_and_no_finger_s(acts, sent):
    c = _Fake()
    kb = Keyboard(c, "S", None, acts=PageActs(1), layout=DE)
    for verb, key in acts:
        getattr(kb, verb)(key)
    assert c.sent == sent and not kb.pressed


@pytest.mark.parametrize("names, during", [([], []), (["Shift"], ["ShiftLeft"]), (["Control"], ["ControlLeft"])])
def test_an_action_s_modifiers_touch_no_key_of_an_altgr_the_caller_holds(names, during):
    c = _Fake()
    kb = Keyboard(c, "S", None, acts=PageActs(1), layout=DE)
    kb.down("AltGraph")
    del c.sent[:]
    with kb.modifiers_held(names):
        assert kb.modifier_mask() == (4 if names == ["Shift"] else 0), "with AltGr down a click reads no ctrlKey and no altKey"
    assert [key.split()[0] for key in c.sent] == ["+" + key for key in during] + ["-" + key for key in during]
    assert kb.pressed == {"AltRight"}


@pytest.mark.parametrize("held, text, page", [
    ("Shift", "in@x", "IN@X"),     # as in Playwright a character of the plain level is its capital; the finger lifts for the @, which Shift would lose
    ("AltGraph", "en@x", "en@x"),  # AltGr and the key of e are the euro: the finger lifts for what is not on AltGr
])
def test_a_text_comes_out_whatever_the_caller_s_fingers_are_on(held, text, page):
    c = _Fake()
    kb = Keyboard(c, "S", None, acts=PageActs(1), layout=DE)
    kb.down(held)
    kb.type(text)
    assert "".join(text for _code, text in c.texts) == page and kb.modifiers == {held}


def test_altgr_with_the_key_of_a_character_is_what_the_file_gives_the_two():
    events, kb = _run(DE, ("press", "AltGraph+e"))
    assert _keys(events) == ["Control", "AltGraph", "€"] and not kb.pressed


def test_a_shortcut_leaves_the_control_the_caller_holds_and_a_bad_name_sends_nothing():
    events, kb = _run("us", ("down", "Control"), ("press", "Control+c"))
    assert events == [("keydown", "Control", "ControlLeft"), ("keydown", "c", "KeyC"), ("keyup", "c", "KeyC")] and kb.modifiers == {"Control"}
    c = _Fake()
    kb = Keyboard(c, "S", None, acts=PageActs(1))
    with pytest.raises(UnknownKey):
        kb.press("Control+NoSuchKey+a")
    assert not c.events and not kb.pressed


@pytest.mark.parametrize("key, text", [("Control+Alt+KeyQ", "@"), ("Control+Alt+KeyK", ""), ("Control+KeyQ", ""), ("Alt+KeyQ", "")])
def test_under_control_or_alt_a_key_writes_only_what_its_file_gives_altgr(key, text):
    c = _Fake()
    Keyboard(c, "S", None, acts=PageActs(1), layout=DE).press(key)
    assert dict(c.texts)[key[-4:]] == text


def test_a_keyboard_without_altgr_has_the_right_alt():
    for name in ("AltRight", "AltGraph"):
        events, kb = _run("us", ("press", name))
        assert events == [("keydown", "Alt", "AltRight"), ("keyup", "Alt", "AltRight")], events


def test_a_shift_held_by_the_caller_is_not_pressed_again_to_change_keyboard():
    events, _ = _run("0409:00000409,0419:00000419", ("down", "Shift"), ("type", "ф"), ("up", "Shift"))
    assert [code for t, _, code in events].count("ShiftLeft") == 2, events


def test_a_modifier_stays_while_another_key_that_holds_it_is_down():
    """Windows has one Shift and one Control for their two keys, and the AltGr of a German keyboard puts the left Control beside a right
    one the caller holds: releasing one of the two leaves the modifier down."""
    for layout, held, then, stays in (("us", "ShiftRight", "ShiftLeft", "Shift"), (DE, "ControlRight", "@", "Control")):
        _events, kb = _run(layout, ("down", held), ("press", then))
        assert kb.modifiers == {stays}, (held, then, kb.modifiers)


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
