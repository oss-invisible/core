"""The retry cycle and the actions, without a browser.

⛔ This is the piece that fails silently: if a condition is checked ONCE
and then acted on, the page can change between the check and the action.
It does not break - it breaks one time in twenty.

Until 38.34.0 this file lived in invisible-playwright, invisible-selenium and
invisible-puppeteer, three copies a few lines apart, testing the copies of
the client each carried. The client is one module here now (decision D85),
and so are its tests. The ones that need a real browser stay in the
Playwright wrapper, whose e2e job has the engine, and run there in both
pointer modes (`engine_approach` False and True).
"""
from __future__ import annotations

import ast
import pathlib
import re
import types
from types import SimpleNamespace

import pytest
from _press_check import PressCheck, engine_check
from _stroke_fakes import Clock

import invisible_core.juggler as juggler
from invisible_core.juggler import keyboard as keyboard_module
from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler.actions import Actions, ElementNotActionable
from invisible_core.juggler.keyboard import Keyboard

pytestmark = pytest.mark.unit


def test_a_lifecycle_without_a_frame_SAYS_SO_instead_of_timing_out():
    class FakeLifecycle:
        main_frame = None
    actions = Actions(None, "S", FakeLifecycle(), None, acts=PageActs(1))
    with pytest.raises(RuntimeError) as e:
        actions.click("#x")
    assert "main frame" in str(e.value)


def test_typing_does_NOT_send_keypress():
    """⛔ Juggler's `_dispatchKeyEvent` only knows `keydown` and `keyup`, and
    raises `Unknown type` on everything else. A `keypress` - which is what
    you would write out of habit - makes the entire typing action fail.

    ⛔ And now it asks the EVENTS instead of the source of `_type`.
    Reading the text of a function ties the test to WHERE the code lives: the
    typing moved into `keyboard.py` and this test went red over a property
    that was still perfectly true. A test that breaks when the code moves
    teaches people to delete it.
    """
    from invisible_core.juggler.keyboard import Keyboard

    class Fake:
        def __init__(self):
            self.types = []

        def send(self, method, params, **kw):
            self.types.append(params.get("type"))
            return {}

    c = Fake()
    Keyboard(c, "S", acts=PageActs(1)).type("ab")
    assert c.types, "no key event"
    assert set(c.types) == {"keydown", "keyup"}, (
        "types Juggler rejects: %r" % sorted(set(c.types)))


class _Fake:
    """A connection that records instead of talking to the browser."""

    def __init__(self):
        self.events = []

    def send(self, method, params, **kw):
        self.events.append(params)
        return {}


def test_the_button_mask_is_NOT_a_shifted_one():
    """⛔ THE KNOWN-BAD INPUT OF THE MASKS, and it comes from a real defect
    that lived in this file.

    `click` wrote `buttons = 1 << button`, which gives 1 for the left button
    - so it looks right - and gets the other two wrong: 2 for the middle and
    4 for the right. Firefox wants them the other way around, read in
    `toButtonsMask2` of the bundle: left 1, RIGHT 2, MIDDLE 4. A right click
    therefore came out declaring the middle button pressed, with the action
    succeeding perfectly and no test able to see it.

    The mutation to reintroduce to try this test: `BUTTON_MASK` set to
    `{0: 1, 1: 2, 2: 4}`.
    """
    from invisible_core.juggler.keyboard import BUTTON_MASK
    assert BUTTON_MASK == {0: 1, 1: 4, 2: 2}, (
        "left 1, right 2, middle 4 - not 1<<button")


def test_the_modifiers_carry_the_FIREFOX_mask():
    """⛔ It is not `1 << index` and it is not Gecko's: Alt 1, Control 2,
    Shift 4, Meta 8, read in `toModifiersMask2`. Juggler translates it itself
    into `nsIDOMWindowUtils.MODIFIER_*`, so sending Gecko's constants from
    here would give wrong modifiers with no error at all."""
    from invisible_core.juggler.keyboard import MODIFIER_MASK
    assert MODIFIER_MASK == {"Alt": 1, "Control": 2, "Shift": 4,
                              "Meta": 8}


def test_the_layout_carries_the_keycode_WITHOUT_location():
    """⛔ `Page.dispatchKeyEvent` wants `keyCodeWithoutLocation`, not
    `keyCode`, and the two differ exactly on the keys that exist twice:
    `ShiftLeft` has 160 and 16. A real Firefox puts 16 in the event."""
    from invisible_core.juggler.keyboard import LAYOUT_CLOSURE
    s = LAYOUT_CLOSURE["ShiftLeft"]
    assert s["keyCode"] == 160 and s["keyCodeWithoutLocation"] == 16
    assert LAYOUT_CLOSURE["Shift"]["code"] == "ShiftLeft"


def test_a_key_that_does_not_exist_never_comes_out_empty():
    """⛔ The defect that made `keyboard.py` come into being.

    The first `_type` sent `code: ""` and `keyCode: 0` for every character:
    the event goes out, the text goes in, the action succeeds and the tests
    pass, while the page reads an empty `event.code` on a key that every
    real Firefox names. A character with no key is inserted instead
    (`Page.insertText`, the only event it sends), and pressing it is refused.
    """
    from invisible_core.juggler.keyboard import Keyboard, UnknownKey
    c = _Fake()
    t = Keyboard(c, "S", acts=PageActs(1))
    t.type(chr(0x4E2D))
    assert [(sorted(e), e["text"]) for e in c.events] == [(["at", "stroke", "text"], chr(0x4E2D))], (
        "a character with no key went out as something other than its text")
    with pytest.raises(UnknownKey):
        t.press(chr(0x4E2D))
    c.events.clear()
    t.press("a")
    assert all(e["code"] and e["keyCode"] for e in c.events), (
        "an event came out with empty code or keyCode: %r" % c.events)


def test_shift_changes_the_key_and_control_removes_the_text():
    """The modifier state is the reason the keyboard is a class. ⛔ And
    `Control+a` must NOT insert an "a": with a modifier other than Shift
    the `text` comes out empty, read in the driver."""
    from invisible_core.juggler.keyboard import Keyboard
    c = _Fake()
    t = Keyboard(c, "S", acts=PageActs(1))
    t.press("Shift+KeyA")
    down = [e for e in c.events
            if e["type"] == "keydown" and e["code"] == "KeyA"]
    assert down[0]["key"] == "A" and down[0]["text"] == "A"

    c.events.clear()
    t.press("Control+KeyA")
    down = [e for e in c.events
            if e["type"] == "keydown" and e["code"] == "KeyA"]
    assert down[0]["key"] == "a" and down[0]["text"] == "", (
        "Control+a inserted the character: %r" % down[0])
    assert not t.modifiers, "a modifier stayed down after the press"


def test_keyup_NEVER_carries_the_text():
    """⛔ Juggler raises `keyup does not support text option` and the typing
    dies halfway through. Read in its `_dispatchKeyEvent`, not deduced."""
    from invisible_core.juggler.keyboard import Keyboard
    c = _Fake()
    Keyboard(c, "S", acts=PageActs(1)).type("aZ1")
    up = [e for e in c.events if e["type"] == "keyup"]
    assert up and all("text" not in e for e in up)


def test_a_bare_string_does_NOT_go_through_the_option_filter():
    """⛔ THE KNOWN-BAD INPUT OF THE OPTIONS, and it comes from a measured
    fault.

    The injected script's filter starts from `matches = true` and narrows it
    only if the criterion carries `valueOrLabel`, `value`, `label` or
    `index`. A bare string has none of those: every option matches and the
    FIRST one is chosen. Measured on a select with A/a and B/b, `["b"]`
    answered `['a']` and left the value at `a` - succeeded, silent, wrong.

    The mutation to reintroduce: passing `list(options)` instead of
    `_normalize_options(options)` in `select_option`.
    """
    from invisible_core.juggler.actions import _normalize_options
    assert _normalize_options(["b"]) == [{"valueOrLabel": "b"}]
    assert _normalize_options([{"value": "b"}]) == [{"value": "b"}]
    assert _normalize_options([{"index": 1}]) == [{"index": 1}]


class _Recorder(PressCheck):
    """A connection and an injected script that answer without a browser:
    enough of both for the retry cycle to reach an action's own body."""

    main_frame = "main"

    def __init__(self, **answers):
        self.answers = answers
        self.sent = []
        self.calls = []
        self.own_task = []
        self.disposed = []

    # the connection
    def send(self, method, params=None, session=None, timeout=None):
        self.sent.append((method, dict(params or {})))
        if method == "Page.dispatchMouseEvent":
            refused = engine_check(params or {})
            if refused is not None:
                return refused
        if method == "Page.getContentQuads":
            return {"quads": [{"p1": {"x": 390, "y": 295}, "p2": {"x": 410, "y": 295},
                               "p3": {"x": 410, "y": 305}, "p4": {"x": 390, "y": 305}}]}
        return {}

    # the injected script
    def evaluate(self, frame, expression, **kw):
        return {"w": 1280, "h": 800}

    def check_hit_target(self, frame, element, point):
        return "done"

    def call(self, frame, declaration, *args, **kw):
        self.calls.append((declaration, args))
        if kw.get("own_task"):
            self.own_task.append(declaration)
        for needle, answer in self.answers.items():
            if "injected.%s(" % needle in declaration:
                return answer
        return "done"

    def border_widths(self, frame, element):
        return (0.0, 0.0)

    def context_id(self, frame, timeout=None):
        return "context"

    def query_selector(self, frame, selector, strict=False):
        return "element"

    def element_states(self, frame, element, states, unless_hidden=False):
        return {"ok": True}

    def scroll_into_view(self, frame, element, rect=None):
        return None

    def scroll_element(self, frame, element, align):
        return None

    def dispose(self, frame, element):
        self.disposed.append(element)


def _recording_actions(**answers):
    rec = _Recorder(**answers)
    a = Actions.__new__(Actions)
    a.lifecycle = rec
    a.inj = rec
    a.c = rec
    a.session = "s"
    a.keyboard = None
    a.position = (0.0, 0.0)  # where `__init__` puts the pointer
    return a, rec


def test_select_option_hands_the_resolved_options_to_the_engine():
    """⛔ THE PAGE ONLY RESOLVES; THE ENGINE SELECTS. `injected.selectOptions`
    answers which option indices were meant, and `Page.selectOptions` selects
    them through the dropdown's own path, so Firefox fires `input`/`change`
    itself (and nothing for an option that was already selected). The
    known-bad input: select in the page and ask the engine for the events,
    which is the command the engine no longer has."""
    a, rec = _recording_actions(
        retarget="the-select", selectOptions={"indices": [2], "values": ["c"]})
    assert a.select_option("#s", ["c"], timeout=2.0) == ["c"]
    assert ("Page.selectOptions",
            {"frameId": "main", "objectId": "the-select", "indices": [2]}) in rec.sent
    assert "Page.dispatchTrustedInputEvents" not in [m for m, _ in rec.sent]


def test_a_select_reached_through_its_label_is_the_one_both_halves_use():
    """[B343]: `select_option` on a `<label for>` selects its control, as
    Playwright's `follow-label` retarget does. The injected script used to
    retarget for its own read while the engine was handed the label, which it
    refused. Now the control is found once, the read and the engine's
    selection both get it, and its reference is released after.

    Known-bad: hand `Page.selectOptions` the element the selector matched."""
    a, rec = _recording_actions(
        retarget="the-select", selectOptions={"indices": [0, 1], "values": ["R", "G"]})
    assert a.select_option("text=Pick a Color", ["R", "G"], timeout=2.0) == ["R", "G"]
    [(_, read_args)] = [(d, args) for d, args in rec.calls if "injected.selectOptions(" in d]
    assert read_args[0] == {"objectId": "the-select"}
    [(_, retarget_args)] = [(d, args) for d, args in rec.calls if "injected.retarget(" in d]
    assert retarget_args[0] == {"objectId": "element"}
    selected = [params for method, params in rec.sent if method == "Page.selectOptions"]
    assert selected == [{"frameId": "main", "objectId": "the-select", "indices": [0, 1]}]
    assert "the-select" in rec.disposed


def test_an_option_named_by_its_node_reaches_the_injected_script_as_a_node():
    """`select_option(element=)`: the injected script compares a node with the
    options of the select by identity, so each node is an argument of its own.

    Known-bad: put the objectId in the list of options. It arrives as an object
    with no `value`, `label` or `index`, which matches every option, and the
    first one is picked."""
    a, rec = _recording_actions(
        retarget="the-select", selectOptions={"indices": [1], "values": ["b"]})
    assert a.select_option("#s", [], elements=["the-option"]) == ["b"]
    [(declaration, args)] = [(d, args) for d, args in rec.calls if "injected.selectOptions(" in d]
    assert args == ({"objectId": "the-select"}, [], {"objectId": "the-option"})
    assert "[...nodes, ...o]" in declaration


def test_an_element_gone_from_the_page_is_retried_and_never_selected():
    """A retarget that finds nothing is a node no longer in the document: the
    retry cycle treats it as a detached node, as it treats the injected
    script's own `error:notconnected`, and the engine is never asked."""
    a, rec = _recording_actions(retarget=None)
    with pytest.raises(Exception, match="detached"):
        a.select_option("#gone", ["R"], timeout=0.5)
    assert "Page.selectOptions" not in [m for m, _ in rec.sent]


def test_a_picked_value_is_committed_by_the_engine():
    """A date, a color or a range is not typed: `injected.fill` answers the
    value it would hold, and the engine commits it with `Page.setUserInput`,
    Firefox's own path for a value a user picks. Nothing is typed and no event
    is requested."""
    a, rec = _recording_actions(fill={"setUserInput": "2026-01-15"})
    a.fill("#d", "2026-01-15", timeout=2.0)
    assert ("Page.setUserInput",
            {"frameId": "main", "objectId": "element",
             "value": "2026-01-15"}) in rec.sent
    assert "Page.dispatchTrustedInputEvents" not in [m for m, _ in rec.sent]


def test_a_click_in_a_frame_asks_the_engine_to_scroll_even_when_the_point_is_inside_the_main_viewport():
    """A frame's element can be out of its own viewport (or its frame out of the parent's) while its point, in the main frame's
    space, is inside the main viewport. The check against the main viewport alone then never scrolls, and the click aims at a place the
    frame does not show. The engine's scrollIntoViewIfNeeded is "only if needed", so a frame's element always asks it."""
    a, rec = _recording_actions()
    scrolled = []
    rec.scroll_into_view = lambda frame, element, rect=None: scrolled.append((frame, element))
    rec.frame_origin = lambda frame: {"x": 0, "y": 0}
    a.click("#x", frame_id="child-frame", timeout=1.0, trial=True)
    assert scrolled and scrolled[0][0] == "child-frame", scrolled


def test_a_click_in_a_frame_asks_for_the_whole_element_not_for_a_point_in_main_frame_pixels():
    """The quad is in the main frame's pixels and the engine reads the rect in the element's frame: under a scaled iframe the two
    differ, and the engine can judge another point, say "in view" and let the click run out of time."""
    a, rec = _recording_actions()
    scrolled = []
    rec.scroll_into_view = lambda frame, element, rect=None: scrolled.append((frame, rect))
    rec.frame_origin = lambda frame: {"x": 0, "y": 0}
    a.click("#x", frame_id="child-frame", trial=True)
    assert scrolled == [("child-frame", None)], scrolled


def test_a_click_in_the_main_frame_asks_the_engine_to_bring_its_point_in_view_every_time():
    """A container that scrolls (overflow auto, scroll, hidden) can hide an element whose point is inside the viewport: the check of
    the point against the viewport alone never scrolled it and the click ran out of time. The engine's command is "only if needed"
    (Playwright's `_performPointerAction` calls it before every click), so it is asked for the main frame too, with the point as a
    rect of size 0 of the element's box: here the centre of the recorder's 20x10 quad."""
    a, rec = _recording_actions()
    scrolled = []
    rec.scroll_into_view = lambda frame, element, rect=None: scrolled.append((frame, rect))
    a.click("#x", trial=True)
    assert scrolled == [("main", {"x": 10.0, "y": 5.0, "width": 0, "height": 0})], scrolled


def test_a_position_is_the_point_the_engine_is_asked_to_bring_in_view():
    a, rec = _recording_actions()
    scrolled = []
    rec.scroll_into_view = lambda frame, element, rect=None: scrolled.append(rect)
    a.click("#x", position={"x": 3, "y": 4}, trial=True)
    assert scrolled == [{"x": 3.0, "y": 4.0, "width": 0, "height": 0}], scrolled


def test_a_new_attempt_after_a_point_on_something_else_turns_the_alignment_as_playwright_does():
    """A point in view can still be under an overlay scrollbar or a sticky header: the engine's "only if needed" scroll moves nothing and
    the same attempt would repeat until the timeout. Playwright's server takes the whole element to the end, the centre and the start on
    the attempts that follow, then asks for the protocol scroll again."""
    a, rec = _recording_actions()
    scrolled = []
    verdicts = ["<html></html>"] * 5 + ["done"]
    rec.check_hit_target = lambda frame, element, point: verdicts.pop(0)
    rec.frame_origin = lambda frame: {"x": 0, "y": 0}
    rec.scroll_into_view = lambda frame, element, rect=None: scrolled.append("protocol")
    rec.scroll_element = lambda frame, element, align: scrolled.append(align)
    a.click("#x", frame_id="child-frame", trial=True)
    assert scrolled == ["protocol", "end", "center", "start", "protocol", "end"]


def test_a_first_attempt_that_hits_scrolls_nothing_of_its_own():
    a, rec = _recording_actions()
    scrolled = []
    rec.scroll_element = lambda frame, element, align: scrolled.append(align)
    a.click("#x", trial=True)
    assert scrolled == []


@pytest.mark.parametrize("act, expected", [
    (lambda a: a.focus("#x"),
     ["(injected, el) => injected.focusNode(el, true)"]),
    (lambda a: a.blur("#x"),
     ["(injected, el) => injected.blurNode(el)"]),
    (lambda a: a.select_text("#x"),
     ["(injected, el) => injected.selectText(el)"]),
    (lambda a: a.press("#x", "Enter"),
     ["(injected, el) => injected.focusNode(el, true)"]),
    (lambda a: a.fill("#d", "2026-01-15"),
     ["(injected, el) => injected.focusNode(el, true)",
      "(injected, el, v) => injected.fill(el, v)"]),
], ids=["focus", "blur", "select_text", "press", "fill"])
def test_a_call_that_moves_the_focus_asks_for_a_task_of_its_own(act, expected):
    """A call made inside the message that carries it runs the page's listeners
    for focus, input and change with no microtask checkpoint between one and the
    next, which no gesture of a user does. These calls ask the engine for a task
    of their own, and no other call of the action does."""
    a, rec = _recording_actions(fill={"setUserInput": "2026-01-15"})
    a.keyboard = types.SimpleNamespace(press=lambda key, dwell_ms=None: None)
    act(a)
    assert rec.own_task == expected


def test_no_declaration_that_moves_the_focus_is_made_inside_the_message():
    """The rule, for the next call that is written: a declaration that focuses,
    blurs, selects or fills is made with `own_task=True`."""
    moves = re.compile(r"injected\.(focusNode|blurNode|selectText|fill)\(|\.(focus|blur|select)\(\)")
    seen, missing = 0, []
    for source in sorted(pathlib.Path(juggler.__file__).parent.rglob("*.py")):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "call"):
                continue
            texts = [a.value for a in node.args if isinstance(a, ast.Constant)
                     and isinstance(a.value, str) and moves.search(a.value)]
            if not texts:
                continue
            seen += 1
            if not any(k.arg == "own_task" and isinstance(k.value, ast.Constant) and k.value.value is True
                       for k in node.keywords):
                missing.append("%s:%d %s" % (source.name, node.lineno, texts[0]))
    assert seen >= 6, "the walk found only %d of the six calls: it no longer reads them" % seen
    assert not missing, "made inside the message: %s" % missing


def _mouse(rec):
    return [(p["type"], p["x"], p["y"], p["modifiers"]) for m, p in rec.sent if m == "Page.dispatchMouseEvent"]


def _with_a_keyboard(**answers):
    """The recorder of above with the real keyboard, so the keys an action presses are on record with its mouse events."""
    a, rec = _recording_actions(**answers)
    a.keyboard = Keyboard(rec, "s", acts=None)
    a.pointer_persona = None  # humanising off: no rest before the press
    return a, rec


def _input(rec):
    """What the engine was sent, in order: `(keydown|keyup, code)` for a key, `(mouse type, mask)` for the pointer."""
    out = []
    for method, p in rec.sent:
        if method == "Page.dispatchKeyEvent":
            out.append((p["type"], p["code"]))
        elif method == "Page.dispatchMouseEvent":
            out.append((p["type"], p["modifiers"]))
    return out


def test_every_move_of_a_hover_carries_the_modifiers_it_was_given():
    a, rec = _with_a_keyboard()
    a.hover("#x", modifiers=["Shift"])
    moves = _mouse(rec)
    assert moves and {(kind, mask) for kind, _x, _y, mask in moves} == {("mousemove", 4)}, moves


@pytest.mark.parametrize("act,mouse", [
    ("hover", ["mousemove"]),
    ("click", ["mousemove", "mousedown", "mouseup"]),
    ("dblclick", ["mousemove", "mousedown", "mouseup", "mousedown", "mouseup"]),
])
def test_the_modifiers_of_an_action_are_keys_pressed_around_it(act, mouse):
    """A mouse event with `ctrlKey` and no `keydown` of Control is what no keyboard produces."""
    a, rec = _with_a_keyboard()
    getattr(a, act)("#x", modifiers=["Shift", "Control"])
    assert _input(rec) == ([("keydown", "ControlLeft"), ("keydown", "ShiftLeft")]
                           + [(kind, 6) for kind in mouse]
                           + [("keyup", "ControlLeft"), ("keyup", "ShiftLeft")])
    assert not a.keyboard.modifiers and not a.keyboard.pressed


def test_a_modifier_the_caller_holds_is_not_pressed_a_second_time():
    a, rec = _with_a_keyboard()
    a.keyboard.down("ShiftRight")
    del rec.sent[:]
    a.click("#x", modifiers=["Shift"])
    assert _input(rec) == [("mousemove", 4), ("mousedown", 4), ("mouseup", 4)]
    assert a.keyboard.pressed == {"ShiftRight"}


def test_a_held_modifier_the_action_does_not_name_is_up_for_the_action_only():
    """Playwright's `ensureModifiers`: exactly the keys named are down while the action runs."""
    a, rec = _with_a_keyboard()
    a.keyboard.down("ShiftRight")
    del rec.sent[:]
    a.click("#x", modifiers=["Alt"])
    assert _input(rec) == [("keydown", "AltLeft"), ("keyup", "ShiftRight"),
                           ("mousemove", 1), ("mousedown", 1), ("mouseup", 1),
                           ("keyup", "AltLeft"), ("keydown", "ShiftRight")]
    assert a.keyboard.pressed == {"ShiftRight"} and a.keyboard.modifiers == {"Shift"}


def test_an_action_that_names_no_modifiers_leaves_the_held_ones_alone():
    a, rec = _with_a_keyboard()
    a.keyboard.down("Control")
    del rec.sent[:]
    a.click("#x")
    assert _input(rec) == [("mousemove", 2), ("mousedown", 2), ("mouseup", 2)]


def test_control_or_meta_is_control_on_windows():
    a, rec = _with_a_keyboard()
    a.click("#x", modifiers=["ControlOrMeta"])
    assert _input(rec) == [("keydown", "ControlLeft"), ("mousemove", 2), ("mousedown", 2), ("mouseup", 2),
                           ("keyup", "ControlLeft")]


def test_a_modifier_that_is_not_one_is_refused_with_no_key_pressed():
    a, rec = _with_a_keyboard()
    with pytest.raises(ValueError, match="Unknown modifier Hyper"):
        a.click("#x", modifiers=["Shift", "Hyper"])
    assert _input(rec) == []


def test_the_keys_come_up_when_the_action_raises():
    a, rec = _with_a_keyboard()
    send = rec.send

    def refuse_the_press(method, params=None, session=None, timeout=None):
        answer = send(method, params, session, timeout)
        if (params or {}).get("type") == "mousedown":
            raise RuntimeError("the press was refused")
        return answer

    rec.send = refuse_the_press
    with pytest.raises(RuntimeError, match="the press was refused"):
        a.click("#x", modifiers=["Control"])
    assert _input(rec)[0] == ("keydown", "ControlLeft") and _input(rec)[-1] == ("keyup", "ControlLeft")
    assert not a.keyboard.modifiers


def test_no_key_goes_down_for_a_target_that_is_covered():
    """Playwright looks at the target before it presses the keys, and sends a covered one no input at all (dom.ts)."""
    a, rec = _with_a_keyboard()
    rec.check_hit_target = lambda frame, element, point: "<div></div>"
    with pytest.raises(ElementNotActionable, match="landed elsewhere"):
        a.click("#x", modifiers=["Control"], once=True)
    assert _input(rec) == []


@pytest.mark.parametrize("act", ["click", "hover"])
def test_a_trial_presses_the_modifiers_and_nothing_else(act):
    a, rec = _with_a_keyboard()
    getattr(a, act)("#x", modifiers=["Alt"], trial=True)
    assert _input(rec) == [("keydown", "AltLeft"), ("keyup", "AltLeft")]


def test_with_a_persona_the_keys_lead_the_action_and_lag_behind_it(monkeypatch):
    a, rec = _with_a_keyboard()
    a.keyboard.persona = object()  # a hand: its timing is the one below
    a.keyboard._plan_shift = lambda runs: [(120.0, 80.0)] * runs
    clock = Clock()
    monkeypatch.setattr(keyboard_module, "time", clock)
    when = []
    send = rec.send

    def timed(method, params=None, session=None, timeout=None):
        if (params or {}).get("type") in ("keydown", "mousemove", "mouseup", "keyup"):
            when.append((params["type"], round((clock.t - 1000.0) * 1000.0), params.get("at")))
        return send(method, params, session, timeout)

    rec.send = timed
    a.click("#x", modifiers=["Control"])
    assert [(kind, t) for kind, t, _at in when] == [("keydown", 0), ("mousemove", 120), ("mouseup", 120), ("keyup", 200)]
    assert when[-1][2] == 80.0, "the release carries its instant, so the engine holds it too"


@pytest.mark.parametrize("act,extra", [("dblclick", {}), ("click", {"clicks": 2})])
def test_the_delay_of_two_clicks_is_waited_between_them_too(act, extra):
    """Playwright's `mouse.click` (input.ts): down, delay, up, delay, down, delay, up."""
    a, rec = _with_a_keyboard()
    getattr(a, act)("#x", delay_ms=50, **extra)
    presses = [(p["type"], p["at"]) for m, p in rec.sent
               if m == "Page.dispatchMouseEvent" and p["type"] != "mousemove"]
    assert presses == [("mousedown", 0.0), ("mouseup", 50.0), ("mousedown", 100.0), ("mouseup", 150.0)]


@pytest.mark.parametrize("act", ["click", "dblclick"])
def test_the_steps_of_a_click_are_a_straight_line_to_the_point(act):
    a, rec = _recording_actions()
    a.keyboard = SimpleNamespace(modifier_mask=lambda: 0)  # no modifier held: a click asks its keyboard
    a.pointer_persona = None  # humanising off: no rest before the press
    getattr(a, act)("#x", steps=4)
    moves = [(x, y) for kind, x, y, _mask in _mouse(rec) if kind == "mousemove"]
    assert moves == [(100.0, 75.0), (200.0, 150.0), (300.0, 225.0), (400.0, 300.0)]

