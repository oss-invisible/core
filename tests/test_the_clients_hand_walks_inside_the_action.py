"""The client's own cursor walks inside the action, after the checks and before the press.

A person looks, moves, presses. A client that draws its own pointer path used to
walk before calling the action, so the core's checks (is it visible, has it
stopped, is it in view, where is it now) ran between the end of the path and the
press: a page that was busy answered them late, and it read a gap between the
pointer arriving and the button going down that no user's machine adds.

`Actions.walking(hand)` moves the path inside the action. `hand.choose` picks
the point once the checks passed, told the action's own point, `hand.walk` draws the path to it, and from
there to the press the page is asked nothing: the check of the target travels
with the press itself (`onlyIf`).
"""
from __future__ import annotations

import pytest

from invisible_core.juggler._pacing import Ev
from invisible_core.juggler.actions import Actions, WrongHitTarget
from test_juggler_actions import _Recorder
from test_the_check_travels_with_the_press import _Keyboard


class _Page(_Recorder):
    """`_Recorder` with one ordered record of what was asked of the page ("states", "quad", "scroll", "value", "check") and of the
    mouse events it took, in the order they happened. An event of a refused stroke is not taken and is not recorded."""

    def __init__(self, verdicts=(), checked=False):
        super().__init__()
        self.log = []
        self.verdicts = list(verdicts)
        self.checked = checked

    def send(self, method, params=None, session=None, timeout=None):
        if method == "Page.getContentQuads":
            self.log.append("quad")
        reply = super().send(method, params, session=session, timeout=timeout)
        if method == "Page.dispatchMouseEvent" and "refused" not in reply:
            self.log.append(params["type"])
        return reply

    def element_states(self, frame, element, states, unless_hidden=False):
        self.log.append("states")
        return {"ok": True}

    def element_state(self, frame, element, state):
        return self.checked

    def scroll_element(self, frame, element, align):
        self.log.append("scroll")

    def scroll_into_view(self, frame, element, rect=None):
        self.log.append("scroll")

    def evaluate(self, frame, expression, **kw):
        self.log.append("value")
        return super().evaluate(frame, expression, **kw)

    def check_hit_target(self, frame, element, point):
        self.log.append("check")
        return self.verdicts.pop(0) if self.verdicts else "done"

    def mouse(self):
        return [p for m, p in self.sent if m == "Page.dispatchMouseEvent"]


class _Hand:
    """A client's cursor: `offset` is what it chooses (None: the action's own point) and `path` the events it walks before the point
    it is given (None: it stands where it presses, and sends nothing)."""

    def __init__(self, actions, page, offset=None, path=((100.0, 100.0), (300.0, 250.0))):
        self.actions, self.page, self.offset, self.path = actions, page, offset, path
        self.asked, self.walked_to = [], []

    def choose(self, frame, element, point, position, force):
        self.page.log.append("choose")
        self.asked.append((frame, element, point, position, force))
        return self.offset

    def walk(self, point):
        self.page.log.append("walk")
        self.walked_to.append(point)
        if self.path is None:
            return None
        events = [Ev(8.0 * n, x, y) for n, (x, y) in enumerate(self.path, 1)] + [Ev(8.0 * (len(self.path) + 1), *point)]
        clock = [0.0]  # the pacer's: it moves only when the walk sleeps, so no event is ever late
        return self.actions.walk(events, emit_last=False, now=lambda: clock[0],
                                 sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds))


def _actions(**how):
    page = _Page(**{k: how.pop(k) for k in ("verdicts", "checked") if k in how})
    a = Actions.__new__(Actions)
    a.lifecycle = a.inj = a.c = page
    a.session = "s"
    a.keyboard = _Keyboard()
    a.position = (0.0, 0.0)
    a.pointer_persona = None
    return a, page, _Hand(a, page, **how)


def test_the_path_is_walked_after_the_checks_and_nothing_is_asked_before_the_press():
    a, page, hand = _actions()
    with a.walking(hand):
        a.click("#x")
    chosen, walk, down = page.log.index("choose"), page.log.index("walk"), page.log.index("mousedown")
    assert {"states", "scroll", "quad"} <= set(page.log[:chosen]), page.log
    assert chosen < walk < down
    assert [seen for seen in page.log[walk + 1:down] if seen != "mousemove"] == ["check"], page.log
    assert "value" not in page.log[walk:], page.log
    events = page.mouse()
    assert [e["type"] for e in events] == ["mousemove"] * 3 + ["mousedown", "mouseup"]
    assert len({e["stroke"] for e in events}) == 1, "the path and the press did not leave as one gesture"
    assert hand.asked == [("main", "element", (400.0, 300.0), None, False)] and hand.walked_to == [(400.0, 300.0)]


def test_the_point_the_hand_chooses_is_the_one_pressed():
    a, page, hand = _actions(offset={"x": 5.0, "y": 2.0})
    with a.walking(hand):
        a.click("#x")
    down = next(e for e in page.mouse() if e["type"] == "mousedown")
    assert (down["x"], down["y"]) == hand.walked_to[0] == (395.0, 297.0)


def test_the_hand_is_told_the_callers_point_and_may_leave_it():
    a, page, hand = _actions()
    with a.walking(hand):
        a.click("#x", position={"x": 3.0, "y": 4.0}, force=True)
    assert hand.asked == [("main", "element", (393.0, 299.0), {"x": 3.0, "y": 4.0}, True)]
    assert hand.walked_to == [(393.0, 299.0)]
    assert "check" not in page.log


def test_a_hand_that_stands_on_the_point_sends_no_move():
    a, page, hand = _actions(path=None)
    a.click("#x")
    del page.sent[:], page.log[:]
    with a.walking(hand):
        a.click("#x")
    assert [e["type"] for e in page.mouse()] == ["mousedown", "mouseup"]


def test_a_hand_that_stands_somewhere_else_still_gets_the_move_onto_the_point():
    a, page, hand = _actions(path=None)
    with a.walking(hand):
        a.click("#x")
    assert [e["type"] for e in page.mouse()] == ["mousemove", "mousedown", "mouseup"]


def test_a_refused_press_looks_and_walks_again():
    a, page, hand = _actions(verdicts=["<div> intercepts pointer events"])
    with a.walking(hand):
        a.click("#x")
    assert len(hand.asked) == len(hand.walked_to) == 2
    assert page.log.count("mousedown") == 1


def test_a_hand_that_finds_the_actions_own_point_covered_looks_again_before_it_walks():
    a, page, hand = _actions()
    covered, chosen = ["<div> intercepts pointer events"], hand.choose

    def choose(frame, element, point, position, force):
        offset = chosen(frame, element, point, position, force)
        if covered:
            raise WrongHitTarget(covered.pop())
        return offset

    hand.choose = choose
    with a.walking(hand):
        a.click("#x")
    assert len(hand.asked) == 2 and len(hand.walked_to) == 1
    assert page.log.count("mousedown") == 1


def test_a_trial_neither_chooses_nor_walks():
    a, page, hand = _actions()
    with a.walking(hand):
        a.click("#x", trial=True)
    assert hand.asked == hand.walked_to == [] and page.mouse() == []


def test_a_box_already_checked_is_walked_to_and_not_pressed():
    a, page, hand = _actions(checked=True)
    with a.walking(hand):
        a.check("#x")
    assert hand.walked_to == [(400.0, 300.0)]
    assert [e["type"] for e in page.mouse()] == ["mousemove", "mousemove"]


def test_a_hover_walks_and_moves_onto_the_point_once():
    a, page, hand = _actions()
    with a.walking(hand):
        a.hover("#x")
    events = page.mouse()
    assert [(e["x"], e["y"]) for e in events] == [(100.0, 100.0), (300.0, 250.0), (400.0, 300.0)]
    assert ["onlyIf" in e for e in events] == [False, False, True]


def test_a_tap_is_walked_to_by_the_hand_and_is_the_one_it_was_without_it():
    a, page, hand = _actions()
    a.tap("#x")
    assert page.mouse() == []
    with a.walking(hand):
        a.tap("#x")
    assert hand.walked_to == [(400.0, 300.0)]
    assert [(e["x"], e["y"]) for e in page.mouse()] == [(100.0, 100.0), (300.0, 250.0), (400.0, 300.0)]
    sent = [m for m, _ in page.sent if m in ("Page.dispatchMouseEvent", "Page.dispatchTapEvent")]
    assert sent == ["Page.dispatchTapEvent", *["Page.dispatchMouseEvent"] * 3, "Page.dispatchTapEvent"]


@pytest.mark.parametrize("action", ["click", "dblclick", "hover"])
def test_outside_the_block_the_action_is_the_one_it_was(action):
    a, page, hand = _actions()
    with a.walking(hand):
        pass
    getattr(a, action)("#x")
    assert hand.asked == hand.walked_to == []
    assert [e["type"] for e in page.mouse()][0] == "mousemove"
    assert sum(e["type"] == "mousemove" for e in page.mouse()) == 1
