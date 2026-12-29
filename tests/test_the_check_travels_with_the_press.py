"""The check of the target travels with the press, in one command.

A page that is busy answers a question late. The check of the target used to be
a question of its own, asked after the approach: the press left only after its
answer, so it was born as late as the page was busy, and a page read that wait
as a delay between the pointer arriving and the button going down that no
user's machine adds (the system gives an input its time when the hand moves,
whatever the page is doing).

`Page.dispatchMouseEvent` takes `onlyIf`, a check the engine runs in the
client's world in the turn that arms the landing. So the client writes the move
and the press without reading anything in between, and the engine answers
`refused` when the point is not the element's: nothing was sent, and the rest
of the stroke is refused with it.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from contextlib import contextmanager

import pytest

from invisible_core.juggler._stroke import Stroke
from invisible_core.juggler.actions import Actions, WrongHitTarget
from invisible_core.juggler.connection import ProtocolError, ReplyTimeout
from invisible_core.juggler.injected import ContextDestroyed, InjectedScript

MAIN = "frame-main"
CHILD = "frame-child"
NODE = shutil.which("node")


class _Engine:
    """The browser's side of `Page.dispatchMouseEvent`. A command with `onlyIf`
    runs the check (a verdict from the queue); a refusal sends nothing, and
    nothing else of the same stroke is taken. `log` holds what reached the page,
    with "check" where a check ran."""

    def __init__(self, verdicts=("done",), log=None, fails=None):
        self.verdicts = list(verdicts)
        self.log = [] if log is None else log
        self.sent: list = []
        self.refused: dict = {}
        self.fails = fails

    def send(self, method, params=None, session=None, timeout=None):
        params = dict(params or {})
        self.sent.append((method, params))
        if method != "Page.dispatchMouseEvent":
            return {}
        stroke = params.get("stroke")
        if stroke is not None and stroke in self.refused:
            return {"refused": self.refused[stroke]}
        if "onlyIf" in params:
            if self.fails is not None:
                raise self.fails
            self.log.append("check")
            verdict = self.verdicts.pop(0) if self.verdicts else "done"
            if verdict != "done":
                if stroke is not None:
                    self.refused[stroke] = verdict
                return {"refused": verdict}
        self.log.append(params["type"])
        if "landsOn" in params:
            return {"landing": {"landed": True, "on": "button"}}
        return {}

    def mouse(self) -> list:
        return [p for m, p in self.sent if m == "Page.dispatchMouseEvent"]


class _Injected:
    def __init__(self):
        self.conditions: list = []
        self.asked: list = []

    def hit_target_condition(self, frame, element, point, *, child):
        self.conditions.append((frame, element, point, child))
        return {"executionContextId": "context", "functionDeclaration": "check",
                "returnByValue": True, "args": []}

    def check_hit_target(self, frame, element, point):
        self.asked.append(point)
        return "done"


class _Lifecycle:
    main_frame = MAIN


class _Keyboard:
    def modifier_mask(self):
        return 0

    @contextmanager
    def modifiers_held(self, modifiers):
        yield


def _actions(engine=None, injected=None):
    a = Actions.__new__(Actions)
    a.c = engine or _Engine()
    a.inj = injected or _Injected()
    a.lifecycle = _Lifecycle()
    a.keyboard = _Keyboard()
    a.session = "s"
    a.position = (0.0, 0.0)
    a.pointer_persona = None
    return a


def _click(a, point=(10.0, 20.0), *, frame=MAIN, clicks=1, approach=None, force=False, **kw):
    return a._act_on_target(
        frame, "element", point,
        approach=approach or (lambda: a._approach_to_press(point)),
        commit=lambda: a._click_at_point(point, clicks=clicks),
        force=force, **kw)


def test_the_move_the_check_and_the_press_leave_in_one_stroke():
    a = _actions()
    _click(a)
    assert a.c.log == ["mousemove", "check", "mousedown", "mouseup"]
    assert a.inj.asked == [], "the check was still a question of its own"
    assert a.inj.conditions == [(MAIN, "element", (10.0, 20.0), False)]
    move, down, up = a.c.mouse()
    assert move["stroke"] == down["stroke"] == up["stroke"]
    assert "onlyIf" in down and "onlyIf" not in move and "onlyIf" not in up
    assert down["onlyIf"]["executionContextId"] == "context"


def test_only_the_first_press_of_a_double_click_carries_the_check():
    a = _actions()
    _click(a, clicks=2)
    assert a.c.log == ["mousemove", "check", "mousedown", "mouseup", "mousedown", "mouseup"]
    assert ["onlyIf" in p for p in a.c.mouse()] == [False, True, False, False, False]


def test_a_refused_check_is_a_wrong_target_and_nothing_was_sent():
    a = _actions(_Engine(verdicts=("div#overlay",)))

    with pytest.raises(WrongHitTarget, match="div#overlay"):
        a._act_on_target(MAIN, "element", (10.0, 20.0), approach=lambda: None,
                         commit=lambda: a._mouse_event("mousemove", (10.0, 20.0)),
                         lands=("mousemove",))

    assert a.c.log == ["check"]
    assert a.position == (0.0, 0.0), "the pointer was moved by an event that never left"
    assert a._pointer_at is None
    assert a._stroke is None and a._landing_target is None and a._only_if is None


def test_a_refused_press_leaves_nothing_of_the_click_on_the_page():
    a = _actions(_Engine(verdicts=("div#overlay",)))
    with pytest.raises(WrongHitTarget):
        _click(a, clicks=2)
    assert a.c.log == ["mousemove", "check"]
    assert a.position == (10.0, 20.0), "the move did go out"


def test_a_page_that_did_not_answer_the_check_is_not_a_wrong_target():
    from invisible_core.juggler.actions import _Unanswered

    a = _actions(_Engine(verdicts=("a page that did not answer (dialog)",)))
    with pytest.raises(_Unanswered, match="dialog"):
        _click(a)
    assert not issubclass(_Unanswered, WrongHitTarget)


def _turns_after(failure):
    """A `click` whose first turn raises `failure`: how many turns, and how often the element was scrolled."""
    from test_juggler_actions import _recording_actions

    a, rec = _recording_actions()
    scrolled: list = []
    rec.scroll_element = lambda f, el, align: scrolled.append(align)
    turns: list = []

    def act(*args, **kwargs):
        turns.append(1)
        if len(turns) == 1:
            raise failure
        return "ok"

    a._act_on_target = act
    a.pointer_persona = None
    assert a.click("#b") == "ok"
    return len(turns), len(scrolled)


def test_an_unanswered_check_is_asked_again_without_scrolling_the_element():
    from invisible_core.juggler.actions import _Unanswered

    # The control: a wrong target is a miss, and the next turn scrolls the element.
    assert _turns_after(WrongHitTarget("div")) == (2, 1)
    assert _turns_after(_Unanswered("a page that did not answer (dialog)")) == (2, 0)


def test_force_sends_no_check_and_keeps_the_click_in_one_stroke():
    a = _actions()
    _click(a, force=True)
    assert a.c.log == ["mousemove", "mousedown", "mouseup"]
    assert a.inj.conditions == [] and a.inj.asked == []
    move, down, up = a.c.mouse()
    assert move["stroke"] == down["stroke"] == up["stroke"]
    assert all("onlyIf" not in p and "landsOn" not in p for p in (move, down, up))


def test_a_hover_move_carries_the_check():
    a = _actions()
    point = (10.0, 20.0)
    a._act_on_target(MAIN, "element", point, approach=lambda: a._approach(point, stop_short=True),
                     commit=lambda: a._mouse_event("mousemove", point) or point,
                     lands=("mousemove",))
    assert a.c.log == ["check", "mousemove"]
    assert "onlyIf" in a.c.mouse()[0] and "landsOn" in a.c.mouse()[0]


def test_with_modifiers_the_target_is_still_read_before_the_keys_go_down():
    a = _actions()
    _click(a, modifiers=["Shift"])
    assert a.inj.asked == [(10.0, 20.0)]
    assert a.c.log == ["mousemove", "check", "mousedown", "mouseup"]


def test_the_press_is_not_planned_before_the_end_of_the_approach():
    a = _actions()
    clock = [100.0]

    def approach():
        a._approach((10.0, 20.0))
        clock[0] += 0.06  # the hand takes this long to arrive, on the stroke's own clock

    def advance(left):
        clock[0] += left

    with Stroke.within(a, a.c, a.session, now=lambda: clock[0], wait=advance):
        _click(a, approach=approach, lands=())  # an outer stroke: the landings are read when it ends
    move, down, up = a.c.mouse()
    assert down["at"] >= move["at"] + 50.0, "the press was planned at the start of the stroke"
    assert up["at"] >= down["at"]


def test_the_steps_of_a_line_stay_one_command_at_a_time():
    a = _actions()
    _click(a, point=(30.0, 30.0), approach=lambda: a._approach_to_press((30.0, 30.0), steps=3))
    moves, press = a.c.mouse()[:3], a.c.mouse()[3:]
    assert [p["type"] for p in moves] == ["mousemove"] * 3
    assert all("stroke" not in p for p in moves)
    assert press[0]["stroke"] == press[1]["stroke"]


def test_click_at_writes_the_move_and_the_press_in_one_stroke():
    a = _actions()
    a.click_at(10.0, 20.0)
    move, down, up = a.c.mouse()
    assert move["stroke"] == down["stroke"] == up["stroke"]
    assert all("onlyIf" not in p for p in (move, down, up))


def test_each_half_of_a_drag_is_one_stroke():
    a = _actions()
    points = {"#source": (10.0, 10.0), "#target": (50.0, 60.0)}
    a._retry = lambda selector, run, **kw: run(MAIN, "element", points[selector])

    a.drag_and_drop("#source", "#target")

    sent = a.c.mouse()
    assert [p["type"] for p in sent] == ["mousemove", "mousedown", "mousemove", "mouseup"]
    assert sent[0]["stroke"] == sent[1]["stroke"]
    assert sent[2]["stroke"] == sent[3]["stroke"]
    assert sent[0]["stroke"] != sent[2]["stroke"]
    assert all("onlyIf" not in p for p in sent)


def test_a_frame_below_the_top_is_named_to_the_engine():
    a = _actions()
    _click(a, frame=CHILD)
    assert a.inj.conditions == [(CHILD, "element", (10.0, 20.0), True)]


def _real_injected():
    inj = InjectedScript.__new__(InjectedScript)
    inj._script = lambda frame, timeout=30.0: ("context-of-" + frame, "script")
    inj._forget_context = lambda context: None
    return inj


def test_the_condition_is_the_check_the_client_asks_itself():
    top = _real_injected().hit_target_condition(MAIN, "element", (10, 20), child=False)
    assert top["executionContextId"] == "context-of-" + MAIN
    assert top["returnByValue"] is True
    assert "injected.checkHitTarget(el, {x" in top["functionDeclaration"]
    assert top["args"] == [{"objectId": "script"}, {"objectId": "element"},
                           {"value": 10.0}, {"value": 20.0}]
    assert "originOf" not in top

    below = _real_injected().hit_target_condition(CHILD, "element", (10, 20), child=True)
    assert below["originOf"] == CHILD
    assert below["args"] == top["args"], "the engine adds the origin, the client sends the main frame's point"


@pytest.mark.parametrize("origin, point, expected", [
    ({"x": 20, "y": 40}, (0, 0), (-20, -40)),
    ({"x": 100, "y": 100, "ex": {"x": 2, "y": 0}, "ey": {"x": 0, "y": 2}}, (500, 400), (200, 150)),
    ({"x": 0, "y": 0, "ex": {"x": 8, "y": 0}, "ey": {"x": 0, "y": 8}}, (400, 300), (50, 37.5)),
    ({"x": 0, "y": 0, "ex": {"x": 1, "y": 0}, "ey": {"x": 0.5, "y": 1}}, (275, 150), (200, 150)),
    ({"x": 20, "y": 40, "ex": {"x": 0, "y": 0}, "ey": {"x": 0, "y": 0}}, (50, 60), (30, 20)),
], ids=["shifted", "scaled-up", "scaled-down", "skewed", "flat"])
def test_a_point_is_taken_into_a_frame_the_same_way_in_the_engine(origin, point, expected):
    """The engine runs the condition with the frame's origin as its last
    argument; the client's own `_hit_point` is what it must agree with."""
    assert NODE, "node is not on PATH, and this check cannot run without it"
    condition = _real_injected().hit_target_condition(CHILD, "element", point, child=True)
    script = ("const check = (%s);\n"
              "const injected = {checkHitTarget: (element, p) => [p.x, p.y]};\n"
              "console.log(JSON.stringify(check(injected, 'element', %s, %s, %s)));\n"
              % (condition["functionDeclaration"], point[0], point[1], json.dumps(origin)))
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]

    a = _actions()
    a.inj.frame_origin = lambda frame: origin
    assert tuple(json.loads(done.stdout)) == pytest.approx(expected)
    assert a._hit_point(CHILD, point) == pytest.approx(expected)


def test_a_context_that_went_before_the_check_is_a_destroyed_context():
    inj = _real_injected()
    a = _actions(_Engine(fails=ProtocolError("Failed to find execution context with id = context-of-" + MAIN)), inj)
    with pytest.raises(ContextDestroyed):
        _click(a)


def test_a_check_the_page_never_ran_is_a_timeout():
    said = "the page did not handle the check of the target of an input within 30 s"
    a = _actions(_Engine(fails=ProtocolError(said)), _real_injected())
    with pytest.raises(ReplyTimeout, match="check of the target"):
        _click(a)


def test_another_refusal_of_the_press_stays_what_it_was():
    a = _actions(_Engine(fails=ProtocolError("Protocol error: unknown field onlyIf")), _real_injected())
    with pytest.raises(ProtocolError, match="onlyIf") as raised:
        _click(a)
    assert type(raised.value) is ProtocolError
