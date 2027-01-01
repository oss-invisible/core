"""A persona types on the keyboard of its language, with Firefox's key codes on Windows.

⛔ KNOWN-BAD. One table, the US layout extracted from the driver bundle with
Chromium's key codes, for every persona. A persona with an Italian locale typed
`ò` with no key event at all (`insertText`, the fallback for a character the
US layout has no key for), `@` as Shift+Digit2 where an Italian keyboard sends
AltGr+ò, `z` on `KeyZ` where a German keyboard has it on `KeyY`; and every
persona sent `keyCode` 186 for `;`, 187 for `=`, 189 for `-`, where Firefox on
Windows sends 59, 61 and 173 (`widget/windows/KeyboardLayout.cpp`,
`ConvertNativeKeyCodeToDOMKeyCode`: the key code of an OEM key comes from the
character it produces). A page's key listener reads all of this without a probe.

The tables come from the layouts Windows ships, read through the calls
Firefox's widget uses (`scripts/gen_windows_keylayouts.py`); the layout is
chosen from the session's language (`layout_for`).
"""
from __future__ import annotations

import pytest

from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler.keyboard import (
    LAYOUT_CLOSURE, Keyboard, closure_for, layout_for,
)
from invisible_core.juggler.keylayouts_windows import CODES, LAYOUTS

pytestmark = pytest.mark.unit


class _Fake:
    def __init__(self):
        self.events = []

    def send(self, method, params, **kw):
        if method == "Page.insertText":
            self.events.append(("insert", params["text"]))
        else:
            self.events.append((params["type"], params["key"], params["code"],
                                params["keyCode"]))
        return {}


def _kb(layout="us"):
    c = _Fake()
    return c, Keyboard(c, "S", None, acts=PageActs(1), layout=layout)


def _downs(events):
    return [(k, code, kc) for t, k, code, *rest in
            [e for e in events if e[0] != "insert"] for kc in [rest[0]] if t == "keydown"]


# ── the layout is the language's ───────────────────────────────────────────

def test_the_layout_follows_the_first_language_tag():
    assert layout_for(["it-IT", "it", "en-US", "en"]) == "00000410"
    assert layout_for("de-DE,de,en-US,en") == "00000407"
    assert layout_for(["fr-FR"]) == "0000040C"
    assert layout_for(["es-ES"]) == "0000040A"
    assert layout_for(["pt-BR", "pt"]) == "00000416"
    assert layout_for(["en-GB", "en"]) == "00000809"
    assert layout_for(["en-US", "en"]) == "00000409"
    assert layout_for([]) == "00000409"


# ── an Italian persona ─────────────────────────────────────────────────────

def test_an_italian_persona_has_a_key_for_o_grave():
    c, kb = _kb("it")
    kb.type("ò")
    assert c.events == [("keydown", "ò", "Semicolon", 192), ("keyup", "ò", "Semicolon", 192)], (
        "known-bad: insertText with no key event: %r" % c.events)


def test_an_italian_persona_reaches_at_with_altgr():
    c, kb = _kb("it")
    kb.press("@")
    assert c.events == [("keydown", "Control", "ControlLeft", 17),      # AltGr is two keys on Windows
                        ("keydown", "AltGraph", "AltRight", 18),
                        ("keydown", "@", "Semicolon", 192),
                        ("keyup", "@", "Semicolon", 192),
                        ("keyup", "Control", "ControlLeft", 17),
                        ("keyup", "AltGraph", "AltRight", 18)], (
        "known-bad: Shift+Digit2, the US way: %r" % c.events)
    assert kb.modifiers == set()


def test_altgr_and_shift_together_for_a_brace():
    c, kb = _kb("it")
    kb.press("{")  # AltGr+Shift+è on an Italian keyboard
    downs = _downs(c.events)
    assert [k for k, _, _ in downs] == ["Control", "AltGraph", "Shift", "{"]
    assert downs[-1][1] == "BracketLeft"
    assert [e[1] for e in c.events if e[0] == "keyup"] == ["{", "Shift", "Control", "AltGraph"]


def test_typed_text_mixes_plain_shift_and_altgr_keys():
    c, kb = _kb("it")
    kb.type("a@é")  # é is Shift+è on an Italian keyboard
    downs = _downs(c.events)
    assert downs == [("a", "KeyA", 65),
                     ("Control", "ControlLeft", 17), ("AltGraph", "AltRight", 18), ("@", "Semicolon", 192),
                     ("Shift", "ShiftLeft", 16), ("é", "BracketLeft", 59)]
    assert kb.modifiers == set() and kb.pressed == set()


def test_a_character_the_italian_keyboard_composes_is_still_inserted():
    """`~` on an Italian keyboard is AltGr+ì only as a dead key on some
    layouts, and `ê` needs a dead key everywhere: inserted, not faked."""
    c, kb = _kb("it")
    kb.type("ê")
    assert c.events == [("insert", "ê")]


# ── other keyboards ────────────────────────────────────────────────────────

def test_a_german_persona_has_z_and_y_swapped():
    c, kb = _kb("de")
    kb.type("zy")
    assert _downs(c.events) == [("z", "KeyY", 90), ("y", "KeyZ", 89)]


def test_a_french_persona_types_on_azerty():
    c, kb = _kb("fr")
    kb.type("a")
    assert _downs(c.events) == [("a", "KeyQ", 65)]
    c, kb = _kb("fr")
    kb.type("é")  # a plain key on AZERTY (Digit2), no Shift
    assert _downs(c.events) == [("é", "Digit2", 50)]


def test_a_british_persona_has_pound_on_three_and_at_on_quote():
    c, kb = _kb("uk")
    kb.type("£@")
    downs = _downs(c.events)
    assert ("£", "Digit3", 51) in downs and ("@", "Quote", 222) in downs
    assert "AltGraph" not in [k for k, _, _ in downs]


def test_a_brazilian_persona_has_c_cedilla_as_a_key():
    c, kb = _kb("br")
    kb.type("ç")
    assert _downs(c.events) == [("ç", "Semicolon", 59)]


# ── the US keyboard, Firefox's numbers ─────────────────────────────────────

def test_the_us_keyboard_sends_firefox_s_key_codes():
    c, kb = _kb("us")
    kb.type(";=-")
    assert _downs(c.events) == [(";", "Semicolon", 59), ("=", "Equal", 61), ("-", "Minus", 173)], (
        "known-bad: Chromium's 186/187/189: %r" % c.events)


def test_the_us_keyboard_is_the_default_and_the_module_closure():
    c, kb = _kb()
    # The core keeps no closure between two builds, so the default keyboard's is built again and EQUAL to the module's
    # constant (the one built at import), not the same object.
    assert kb.layout == "us" and kb._closure == LAYOUT_CLOSURE and kb._closure is not LAYOUT_CLOSURE
    kb.press("@")
    assert _downs(c.events) == [("Shift", "ShiftLeft", 16), ("@", "Digit2", 50)]


#: Playwright's own record of the US keyboard (`USKeyboardLayout`), in the order of `CODES`: the key, the key with Shift, the `keyCode`.
BUNDLE_US = ("`\t\\\t[\t]\t,\t0\t1\t2\t3\t4\t5\t6\t7\t8\t9\t=\ta\tb\tc\td\te\tf\tg\th\ti\tj\tk\tl\tm\tn\to\tp\tq\tr\ts\tt\tu\tv\tw\tx\ty\tz\t-\t.\t'\t;\t/\t ".split("\t"),
             '~\t|\t{\t}\t<\t)\t!\t@\t#\t$\t%\t^\t&\t*\t(\t+\tA\tB\tC\tD\tE\tF\tG\tH\tI\tJ\tK\tL\tM\tN\tO\tP\tQ\tR\tS\tT\tU\tV\tW\tX\tY\tZ\t_\t>\t"\t:\t?\t'.split("\t"),
             [int(n) for n in '192 220 219 221 188 48 49 50 51 52 53 54 55 56 57 187 65 66 67 68 69 70 71 72 73 74 75 76 77 78 79 80 81 82 83 84 85 86 87 88 89 90 189 190 222 186 191 32'.split()])


def test_the_windows_us_table_agrees_with_the_bundle_on_every_character():
    """The generator reads the US layout file's bytes; the bundle's US table is
    the independent record of the same keyboard. They may
    differ only in `keyCode`, on the three keys where Firefox and Chromium do."""
    us, codes = LAYOUTS["00000409"], CODES.split()
    different_keycodes = set()
    for code, plain, shifted, w_plain, w_shifted, w_number in zip(
            codes, *(us["rows"][bits].split("\t") for bits in (0, 1)), *BUNDLE_US):
        assert plain == w_plain, code
        if code != "Space":
            assert shifted == w_shifted, code
        if closure_for("us")[code]["keyCode"] != w_number:
            different_keycodes.add(code)
    assert len(BUNDLE_US[0]) == len(BUNDLE_US[2]) == 48 and set(codes[48:]) == {"IntlBackslash", "IntlRo", "IntlYen", "NumpadComma"}
    assert different_keycodes == {"Semicolon", "Equal", "Minus"}


def test_every_layout_keeps_the_keys_that_do_not_move():
    for name in LAYOUTS:
        cl = closure_for(name)
        assert cl["Enter"]["code"] == "Enter" and cl["Shift"]["code"] == "ShiftLeft"
        assert cl["Space"]["keyCode"] == 32 and cl["Digit1"]["keyCode"] == 49
        # The right Alt is the one key there is for the name: AltGr where its file says so, Alt elsewhere.
        assert (cl["AltGraph"]["code"], cl["AltGraph"]["key"]) == ("AltRight", "AltGraph" if LAYOUTS[name]["altGr"] else "Alt")
