"""An action is one loop with one limit, and the client's hand moves inside it.

The pointer used to walk before the action: the action's questions to the page then fell between the pointer that arrives and the button that
goes down, and a busy page read them as a pause (F602). The caller's limit was looked at between two turns of the loop, while the replies were
waited for without one (F634, F661). And a document replaced while the hand was on its way was the caller's error (F598).

No browser starts here: the real `Actions` over the clock and the engine of `_stroke_fakes.py`. The page is what each test says it is."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from _stroke_fakes import Clock, Engine
from invisible_core.juggler import _behaviour, _pacing, _reach_by_wheel
from invisible_core.juggler import actions as actions_module
from invisible_core.juggler import deadline as deadline_module
from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler._pacing import Ev
from invisible_core.juggler.actions import Actions, ElementNotActionable
from invisible_core.juggler.connection import ProtocolError, ReplyTimeout
from invisible_core.juggler.deadline import within
from invisible_core.juggler.injected import CHECK_BOX_JS, ContextDestroyed

pytestmark = pytest.mark.unit

MAIN, CHILD = "main", "child"


class _Engine(Engine):
    """The fake of the strokes, whose replies end with the time of the command as `PendingReply.wait` does."""

    def send_async(self, method, params, session=None):
        reply = super().send_async(method, params, session)
        clock, wait = self.clock, reply.wait

        def timed(timeout=None):
            limit = within(timeout)
            if limit is not None and reply.ready_at > clock.t + limit:
                clock.t += limit
                raise ReplyTimeout("%s: no response in %.0fs" % (method, limit))
            return wait(timeout)
        reply.wait = timed
        reply.done = lambda: clock.t >= reply.ready_at
        return reply


class _Page:
    """A document with one element, at `left`; `looks` are the questions of a hand that is moving."""

    main_frame = MAIN

    def __init__(self, clock):
        self.clock, self.left, self.covered, self.behind, self.slow = clock, 300.0, None, False, 0.0
        self.log, self.values, self.worlds, self.states_asked, self.on_look = [], [], 0, [], lambda: None

    # the engine's side of the page
    def answer(self, method, params):
        if method == "Page.getContentQuads":
            l, t = self.left, 200.0
            return {"quads": [{"p1": {"x": l, "y": t}, "p2": {"x": l + 100, "y": t}, "p3": {"x": l + 100, "y": t + 40},
                               "p4": {"x": l, "y": t + 40}}]}
        if method == "Page.dispatchMouseEvent":
            self.log.append(params["type"])
            if "landsOn" in params:
                on = self.left <= params["x"] <= self.left + 100
                return {"landing": {"type": params["type"], "landed": on, "kept": True, "on": "" if on else "<html>"}}
        return {}

    # the injected script's
    def context_id(self, frame, timeout=None):
        return "context"

    def _script(self, frame, timeout=None):
        return "context", "script"

    def query_selector(self, frame, selector, strict=False):
        return "element"

    def element_states(self, frame, element, states, unless_hidden=False, lands_on=None):
        self.states_asked.append(list(states))
        if unless_hidden and self.behind and "stable" in states:
            return {"ok": False, "hidden": True}
        return {"ok": True}

    def element_state(self, frame, element, state):
        return False

    def call_raw_async(self, context, declaration, args, **kw):
        self.log.append("look")
        self.on_look()
        ready, x = self.clock.t + self.slow, args[2]["value"]
        said = ("done" if self.left <= x <= self.left + 100 else "the element moved") if declaration == CHECK_BOX_JS else (
            self.covered or ("done" if self.left <= x <= self.left + 100 else "<html>"))
        return SimpleNamespace(done=lambda: self.clock.t >= ready, result=lambda: {"value": said})

    def call(self, frame, declaration, *args, **kw):
        if declaration == _reach_by_wheel.BOXES_JS:
            return [{"left": 0.0, "top": 0.0, "width": 1280.0, "height": 720.0, "wheel": True, "up": 0.0, "down": 0.0}]
        if declaration == CHECK_BOX_JS:
            return "done" if self.left <= args[1] <= self.left + 100 else "the element moved"
        if "injected.fill" in declaration:
            if self.worlds:
                self.worlds -= 1
                raise ContextDestroyed("Execution context was destroyed")
            self.values.append(args[1])
            return "done"
        return "done" if "focusNode" in declaration else {"objectId": "control"} if "retarget" in declaration else ""

    def check_hit_target(self, frame, element, point):
        return self.covered or "done"

    def scroll_into_view(self, frame, element, rect=None):
        self.log.append(("scroll", rect))

    def scroll_element(self, frame, element, align):
        self.log.append(("align", align))

    def evaluate(self, frame, expression, **kw):
        return {"w": 1280, "h": 720}

    def border_widths(self, frame, element):
        return 0.0, 0.0

    def bounding_box(self, frame, element):
        return {"x": self.left, "y": 200.0, "width": 100.0, "height": 40.0}

    def dispose(self, frame, element):
        pass


class _Cursor:
    """A client's own hand: a path of ten reports, 16 ms apart, straight to the point, and no question on the way."""

    def __init__(self, actions):
        self.actions, self.chosen, self.walks = actions, 0, []

    def choose(self, frame, element, position, force):
        self.chosen += 1
        if self.actions.inj.covered and not force:
            raise actions_module.WrongHitTarget(self.actions.inj.covered)
        return None

    def walk(self, point):
        (x0, y0), (x, y) = self.actions.position, point
        self.walks.append(point)
        return self.actions.walk([Ev(16.0 * i, x0 + (x - x0) * i / 10, y0 + (y - y0) * i / 10) for i in range(1, 11)], emit_last=False)

    def wheel_hand(self):
        return _reach_by_wheel.Hand(self.actions.glide_to, self.actions.hand_plan, 1.5)


@pytest.fixture
def made(monkeypatch):
    clock = Clock()
    for module in (actions_module, _pacing, deadline_module):
        monkeypatch.setattr(module, "time", clock)
    page = _Page(clock)
    engine = _Engine(clock, answer=page.answer)
    actions = Actions(engine, "S", page, page, acts=PageActs(1), session_seed=7, motion_budget_s=1.5)
    actions.position = (20.0, 30.0)
    actions.cursor = _Cursor(actions)
    return actions, page, engine, clock


def _mouse(engine):
    return [p for _t, m, p in engine.sent if m == "Page.dispatchMouseEvent"]


def test_the_press_leaves_before_the_last_move_is_answered(made):
    """F602: the page is busy for 3 s from the last move on."""
    actions, _page, engine, _clock = made
    engine.late = {i: 3000.0 for i in range(6, 40)}
    actions.click("#b")
    mouse = _mouse(engine)
    press = [p["type"] for p in mouse].index("mousedown")
    assert len({p["stroke"] for p in mouse}) == 1, "the path, the pause and the press are one stroke"
    assert 0 < mouse[press]["at"] - mouse[press - 1]["at"] < 2500.0
    first_wait = next(i for i, (what, _t) in enumerate(engine.log) if what == "wait" and i > engine.log.index(("send", engine.sent[-1][0])))
    assert [what for what, _t in engine.log[:first_wait]].count("send") == len(engine.sent), "an event waited for the page"


def test_the_hand_starts_some_time_after_the_answer(made):
    """F584: 20 to 60 ms, and only before the first event of the gesture."""
    actions, _page, engine, _clock = made
    actions.click("#b")
    mouse = _mouse(engine)
    asked = max(t for t, m, _p in engine.sent if m == "Page.getContentQuads")
    first = next(t for t, m, _p in engine.sent if m == "Page.dispatchMouseEvent")
    assert 20.0 <= (first - asked) * 1000.0 - 16.0 <= 75.0
    assert mouse[1]["at"] - mouse[0]["at"] == pytest.approx(16.0, abs=0.1)


@pytest.mark.parametrize("force", [False, True])
def test_a_target_that_moves_while_the_hand_is_on_its_way_is_reached_where_it_is(made, force):
    actions, page, engine, _clock = made

    def moves():
        page.left, page.on_look = 700.0, lambda: None
    page.on_look = moves
    actions.click("#b", force=force)
    press = next(p for p in _mouse(engine) if p["type"] == "mousedown")
    assert 700.0 <= press["x"] <= 800.0
    assert len(actions.cursor.walks) == 2 and [p["type"] for p in _mouse(engine)].count("mousedown") == 1
    assert not [line for line in page.log if line[0] == "align"], "a page that moved its element is not scrolled for it"


def test_a_position_outside_the_element_is_pressed_with_force(made):
    actions, _page, engine, _clock = made
    actions.click("#b", force=True, position={"x": 250.0, "y": 5.0})
    assert [(p["type"], p["x"]) for p in _mouse(engine)][-2:] == [("mousedown", 550.0), ("mouseup", 550.0)]


def test_a_covered_element_is_not_walked_to(made):
    actions, page, engine, _clock = made
    page.covered = "<div id=banner>"
    with pytest.raises(ElementNotActionable, match="banner"):
        actions.click("#b", timeout=2.0)
    assert _mouse(engine) == [] and ("align", "end") in page.log


def test_the_limit_ends_the_action_on_a_page_that_does_not_answer_and_nothing_is_pressed_twice(made):
    """F634: a page whose `mousedown` takes 40 s, and 1.5 s to click it. The hand's own time is not the caller's."""
    actions, page, engine, clock = made
    answer = page.answer

    def busy(method, params):
        if params.get("type") == "mousedown":
            engine.late = {i: 40000.0 for i in range(len(engine.sent) - 1, 200)}
        return answer(method, params)
    engine.answer = busy
    began = clock.t
    with pytest.raises(ElementNotActionable, match="did not answer in time"):
        actions.click("#b", timeout=1.5)
    assert [p["type"] for p in _mouse(engine)].count("mousedown") == 1
    assert 1.4 <= clock.t - began <= 1.5 + 2.5


def test_the_time_of_the_hand_is_not_the_callers(made):
    """A limit shorter than the path and the pause, and a page that takes 300 ms to hear the press: it is clicked, as by Playwright."""
    actions, page, engine, _clock = made
    answer = page.answer

    def slow(method, params):
        if params.get("type") == "mousedown":
            engine.late = {i: 800.0 for i in range(len(engine.sent) - 1, 200)}
        return answer(method, params)
    engine.answer = slow
    actions.click("#b", timeout=0.9)
    with pytest.raises(ElementNotActionable, match="did not answer in time"):
        actions.click("#b", timeout=0.4)


def test_a_page_late_to_answer_is_asked_while_the_hand_is_still_on_its_way(made, monkeypatch):
    """The element moves as the hand sets off, the page takes 150 ms to answer and the pause before the press is 30: a look that leaves
    with the pause comes back too late, and the press goes where the element was."""
    actions, page, engine, _clock = made
    monkeypatch.setattr(_behaviour, "plan_press_settle", lambda persona, nonce: 30.0)
    page.slow, walk = 0.15, actions.cursor.walk

    def moved_as_it_sets_off(point):
        if not actions.cursor.walks:
            page.left = 700.0
        return walk(point)
    actions.cursor.walk = moved_as_it_sets_off
    actions.click("#b")
    press = [p["x"] for p in _mouse(engine) if p["type"] == "mousedown"]
    assert len(press) == 1 and 700.0 <= press[0] <= 800.0


def test_an_element_under_another_is_pressed_on_with_force(made):
    actions, page, engine, _clock = made
    page.covered = "<div id=banner>"
    actions.click("#b", force=True)
    assert len(actions.cursor.walks) == 1 and [p["type"] for p in _mouse(engine)][-2:] == ["mousedown", "mouseup"]


@pytest.mark.parametrize("handle", [None, "E"])
def test_a_node_of_a_document_that_left_is_looked_for_in_the_next(made, handle):
    """F598: asked of the next document, the engine does not know the object. A selector starts over; a handle names that one."""
    actions, page, engine, _clock = made
    scrolled = []

    def scroll(frame, element, rect=None):
        scrolled.append(element)
        if len(scrolled) == 1:
            raise ProtocolError("Page.scrollIntoViewIfNeeded: Cannot find object with id = 7")
    page.scroll_into_view = scroll
    if handle is None:
        actions.click("#b")
        assert [p["type"] for p in _mouse(engine)].count("mousedown") == 1
    else:
        with pytest.raises(ProtocolError, match="Cannot find object"):
            actions.click("<element>", element_id=handle)
        assert _mouse(engine) == []


@pytest.mark.parametrize("action, sent", [("fill", 1)])
def test_a_document_that_leaves_during_the_action_is_started_over_in_the_next(made, action, sent):
    """F598."""
    actions, page, _engine, _clock = made
    page.worlds = 1
    actions.fill("#t", "z")
    assert page.values == ["z"] * sent


@pytest.mark.parametrize("verdict, done", [({"landed": False, "on": "another document"}, True),
                                           ({"landed": False, "kept": False, "on": "<html>"}, True),
                                           ({"landed": False, "kept": True, "on": "<html>"}, False), (None, True)])
def test_a_hover_that_came_onto_its_element_is_done_when_the_element_leaves(made, verdict, done):
    """F641: the `mouseover` takes away the frame of the element; the last move then lands on what was under it. None is a dialog. An
    element that is still there and not under the pointer is come to again."""
    actions, page, engine, _clock = made
    answer, moves = page.answer, []

    def leaves(method, params):
        if method == "Page.dispatchMouseEvent":
            moves.append(params)
            assert "landsOn" in params
            if len(moves) == 10:
                return {"landing": dict(verdict, type="mousemove")} if verdict else {}
        return answer(method, params)
    engine.answer = leaves
    actions.hover("#b")
    assert len(actions.cursor.walks) == (1 if done else 2)


def test_a_hover_whose_element_moved_before_the_hand_came_onto_it_comes_again(made):
    actions, page, engine, _clock = made
    walk = actions.cursor.walk

    def moved_as_it_sets_off(point):
        page.left = 700.0
        return walk(point)
    actions.cursor.walk = moved_as_it_sets_off
    actions.hover("#b")
    assert len(actions.cursor.walks) == 2 and 700.0 <= _mouse(engine)[-1]["x"] <= 800.0
    assert not [line for line in page.log if line[0] == "align"]


@pytest.mark.parametrize("handle", [None, "E"])
def test_a_press_that_never_reached_the_page_is_pressed_again_by_whoever_asked(made, handle):
    """A dialog the path opened (`mouseover`): the engine sends neither the press nor its release."""
    actions, page, engine, _clock = made
    answer, pressed = page.answer, []

    def under_a_dialog(method, params):
        if params.get("type") == "mousedown":
            pressed.append(params)
        if params.get("type") in ("mousedown", "mouseup") and len(pressed) == 1:
            return {"refused": True}
        return answer(method, params)
    engine.answer = under_a_dialog
    actions.click("#b", element_id=handle, force=handle is None)
    assert len(pressed) == 2


def test_the_keys_of_a_click_go_down_once_the_pointer_is_there(made):
    """F619: held for the whole path they would have to repeat. And the page is not waited for between a key and the button."""
    actions, _page, engine, _clock = made
    engine.late = {i: 3000.0 for i in range(6, 60)}
    actions.click("#b", modifiers=["Shift"])
    sent = [(p["type"], p["at"]) for _t, m, p in engine.sent if m.startswith("Page.dispatch")]
    kinds = [kind for kind, _at in sent]
    assert kinds[-4:] == ["keydown", "mousedown", "mouseup", "keyup"] and "keydown" not in kinds[:-4]
    instants = [at for _kind, at in sent]
    assert instants == sorted(instants) and sent[-1][1] - sent[-4][1] < 500.0


def test_a_picture_waits_for_its_element_and_wakes_no_page(made):
    """F625: one loop, with what stock asks; a page behind is left there and is not asked to stand still."""
    actions, page, engine, _clock = made
    assert actions.into_view("<element>", states=("visible", "stable"), element_id="E")["width"] == 100.0
    assert page.states_asked == [["visible", "stable"]]
    assert ("scroll", None) in page.log, "the whole element, not a point of it"
    page.behind, page.states_asked[:] = True, []
    actions.into_view("<element>", states=("visible", "stable"), element_id="E")
    assert page.states_asked == [["visible", "stable"], ["visible"]]
    assert not [m for _t, m, _p in engine.sent if m == "Page.bringToFront"] and _mouse(engine) == []


def test_an_element_of_a_frame_the_scroll_cannot_show_is_not_waited_to_stand_still(made):
    actions, page, _engine, _clock = made
    page.left = -9000.0
    actions.into_view("<element>", states=("visible", "stable"), element_id="E", frame_id=CHILD)
    assert page.states_asked == [["visible"]]
    page.left, page.states_asked[:] = 300.0, []
    actions.into_view("<element>", states=("visible", "stable"), element_id="E", frame_id=CHILD)
    assert page.states_asked == [["visible"], ["stable"]]
