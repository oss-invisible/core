"""Before a click, a hover or a check of a hand, an element out of view is brought in with the mouse wheel (F394).

THE KNOWN-BAD: the engine's own scroll moved the page with no `wheel` event at all, before the pointer had gone anywhere, and a page
that listens to both reads a scroll no hand made. `actions.cursor` (the Playwright client) and `engine_approach` (Selenium and
puppeteer) give the action a hand; what the wheel cannot move is scrolled by the engine as before.

No browser starts here: the real `Actions` over the clock and the engine of `_stroke_fakes.py`, with a document that scrolls.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from _stroke_fakes import Clock, Engine
from invisible_core.juggler import _pacing, _reach_by_wheel
from invisible_core.juggler import actions as actions_module
from invisible_core.juggler._behaviour import PageActs, ReachRhythm
from invisible_core.juggler._reach_by_wheel import decide, shown
from invisible_core.juggler.actions import Actions

pytestmark = pytest.mark.unit

WIDTH, HEIGHT = 1280, 720
#: The `deltaY` of one notch on a retail page (3 lines of 17 CSS px at the system's scroll speed).
WORTH = 102


class Page:
    """A document `room` px longer than its viewport, holding one box; a wheel notch scrolls it by `WORTH`."""

    main_frame = "main"

    def __init__(self, top: float, room: float) -> None:
        self.top, self.room, self.done = top, room, 0.0
        #: Where the box stood each time the engine was asked to scroll to it.
        self.asked = []

    def box_top(self) -> float:
        return self.top - self.done

    # the connection's answers
    def answer(self, method, params):
        if method == "Page.getContentQuads":
            left, top = 400.0, self.box_top()
            return {"quads": [{"p1": {"x": left, "y": top}, "p2": {"x": left + 100, "y": top},
                               "p3": {"x": left + 100, "y": top + 40}, "p4": {"x": left, "y": top + 40}}]}
        if method == "Page.dispatchWheelEvent":
            self.done = max(0.0, min(self.done + params["notchY"] * WORTH, self.room))
            return {"pixels": WORTH}
        return {}

    # the injected script
    def call(self, frame, declaration, *args, **kw):
        if declaration == _reach_by_wheel.BOXES_JS:
            return [{"left": 0.0, "top": 0.0, "width": float(WIDTH), "height": float(HEIGHT), "wheel": True,
                     "up": self.done, "down": self.room - self.done}]
        if declaration == _reach_by_wheel.SPOT_JS:
            return 0
        return "done"

    def context_id(self, frame, timeout=None):
        return "context"

    def query_selector(self, frame, selector, strict=False):
        return "element"

    def _script(self, frame, timeout=None):
        return "context", "script"

    def call_raw_async(self, context, declaration, args, **kw):
        """The look of a hand's pause, answered at once."""
        return SimpleNamespace(done=lambda: True, result=lambda: {"value": "done"})

    def element_states(self, frame, element, states, unless_hidden=False, lands_on=None):
        return {"ok": True}

    def element_state(self, frame, element, state):
        # unchecked before the click, checked after it
        self.reads = getattr(self, "reads", 0) + 1
        return self.reads > 1

    def evaluate(self, frame, expression, **kw):
        return 1.0 if expression == "window.devicePixelRatio" else {"w": WIDTH, "h": HEIGHT}

    def check_hit_target(self, frame, element, point):
        return "done"

    def border_widths(self, frame, element):
        return (0.0, 0.0)

    def scroll_into_view(self, frame, element, rect=None):
        self.asked.append(self.box_top())

    def scroll_element(self, frame, element, align):
        self.asked.append(self.box_top())

    def dispose(self, frame, element):
        pass


def _actions(monkeypatch, *, top=1500.0, room=2000.0, seed=7, engine_approach=True):
    clock = Clock()
    for module in (actions_module, _pacing):
        monkeypatch.setattr(module, "time", clock)
    page = Page(top, room)
    engine = Engine(clock, answer=page.answer)
    a = Actions(engine, "S", page, page, acts=PageActs(1), session_seed=seed, motion_budget_s=1.5,
                engine_approach=engine_approach)
    return a, engine, page, clock


class _Cursor:
    """A client's own cursor (`Actions.cursor`), which writes down what had gone out when it was asked to walk."""

    def __init__(self, actions, engine):
        self.actions, self.engine, self.walked = actions, engine, []

    def choose(self, frame, element, position, force):
        return None

    def walk(self, point):
        self.walked.append((_types(self.engine), *point))
        return 0

    def wheel_hand(self):
        return _reach_by_wheel.Hand(self.actions.glide_to, self.actions.hand_plan, 1.5)


def _wheels(engine):
    return [p for _t, m, p in engine.sent if m == "Page.dispatchWheelEvent"]


def _types(engine):
    return [p.get("type", m) for _t, m, p in engine.sent if m.startswith("Page.dispatch")]


def _in_view(top: float) -> bool:
    return 0 <= top + 20 < HEIGHT


@pytest.mark.parametrize("gesture", ["click", "hover", "check"])
def test_an_element_below_the_view_is_reached_with_the_wheel(monkeypatch, gesture):
    a, engine, page, _clock = _actions(monkeypatch)
    getattr(a, gesture)("#far")
    assert _wheels(engine) and all((p["notchX"], p["notchY"]) == (0, 1) for p in _wheels(engine))
    assert _in_view(page.box_top())
    # the engine is only asked about a point the wheel has already brought in: it has nothing to move
    assert page.asked and all(map(_in_view, page.asked)), page.asked
    sent = _types(engine)
    after = sent[len(sent) - sent[::-1].index("Page.dispatchWheelEvent"):]
    assert gesture == "hover" or "mousedown" in after, sent


def test_an_element_above_the_view_is_reached_with_the_wheel_turned_back(monkeypatch):
    a, engine, page, _clock = _actions(monkeypatch, top=100.0)
    page.done = 1200.0
    a.click("#up")
    assert _wheels(engine) and all(p["notchY"] == -1 for p in _wheels(engine))
    assert _in_view(page.box_top())


def test_a_page_the_wheel_cannot_move_is_scrolled_by_the_engine(monkeypatch):
    a, engine, page, _clock = _actions(monkeypatch, room=0.0)
    page.scroll_into_view = lambda frame, element, rect=None: setattr(page, "done", 1200.0)
    a.click("#far")
    assert _wheels(engine) == []
    assert "mousedown" in _types(engine)


@pytest.mark.parametrize("gesture", ["click", "hover", "check"])
def test_a_client_that_draws_its_own_cursor_turns_the_wheel_and_then_walks_onto_the_element(monkeypatch, gesture):
    """The wheel is part of the action, and the client's path comes after it: one walk, onto the element where it is now."""
    a, engine, _page, _clock = _actions(monkeypatch, engine_approach=False)
    a.cursor = _Cursor(a, engine)
    getattr(a, gesture)("#far")
    (before, _x, y), = a.cursor.walked
    assert "Page.dispatchWheelEvent" in before and 0 <= y < HEIGHT
    sent = _types(engine)
    assert sent[len(before):] == (["mousemove"] if gesture == "hover" else ["mousemove", "mousedown", "mouseup"]), sent


def test_an_element_in_view_is_walked_onto_with_no_wheel(monkeypatch):
    a, engine, _page, _clock = _actions(monkeypatch, top=100.0, engine_approach=False)
    a.cursor = _Cursor(a, engine)
    a.click("#near")
    assert len(a.cursor.walked) == 1 and _wheels(engine) == []


def test_a_drag_turns_the_wheel_until_the_button_goes_down(monkeypatch):
    """The press of a drag is reached as a click is; with the button held the target is scrolled to as before."""
    a, engine, page, _clock = _actions(monkeypatch)
    answer = engine.answer

    def pressed(method, params):
        if params.get("type") == "mousedown":
            page.done = 0.0  # back under the held button: the target is out of view again
        return answer(method, params)

    engine.answer = pressed
    page.scroll_into_view = lambda frame, element, rect=None: setattr(page, "done", 1200.0)
    a.drag_and_drop("#far", "#far")
    sent = _types(engine)
    press = sent.index("mousedown")
    assert "Page.dispatchWheelEvent" in sent[:press], sent
    assert "Page.dispatchWheelEvent" not in sent[press:], sent
    assert sent[-1] == "mouseup", sent


@pytest.mark.parametrize("how", ["trial", "no hand", "a client that walks its own cursor"])
def test_what_is_no_gesture_of_a_hand_turns_no_wheel(monkeypatch, how):
    a, engine, page, _clock = _actions(monkeypatch, seed=None if how == "no hand" else 7,
                                       engine_approach=how != "a client that walks its own cursor")
    page.scroll_into_view = lambda frame, element, rect=None: setattr(page, "done", 1200.0)
    a.click("#far", trial=how == "trial")
    assert _wheels(engine) == []


@pytest.mark.parametrize("seed", [1, 7, 99, 4242, 31337])
def test_the_series_of_a_reach_keeps_a_fingers_pace(monkeypatch, seed):
    a, engine, _page, _clock = _actions(monkeypatch, top=10_000.0, room=20_000.0, seed=seed)
    a.click("#far")
    at = [p["at"] for p in _wheels(engine) if "at" in p]
    assert len(at) > 80
    gaps = [later - earlier for earlier, later in zip(at, at[1:])]
    # groups of a few notches with a pause between them, no two waits held at one value
    assert min(gaps) >= ReachRhythm.NOTCH_MS - 1e-6
    assert max(gaps) >= ReachRhythm.PAUSE_MS - 1e-6
    assert len({round(g, 1) for g in gaps}) > 20, gaps
    # ten thousand px, from the first notch to the last, in less than 3.5 s
    assert at[-1] < 3500.0


def _box(left, top, width, height, up=0.0, down=0.0, wheel=True):
    return {"left": left, "top": top, "width": width, "height": height, "up": up, "down": down, "wheel": wheel}


VIEW = _box(0, 0, WIDTH, HEIGHT, down=2000.0)


def test_a_point_in_view_needs_no_wheel():
    assert decide([dict(VIEW)], (400.0, 300.0), 0.5) is None


def test_the_document_turns_until_the_point_is_the_asked_way_down_the_view():
    assert decide([dict(VIEW)], (400.0, 1500.0), 0.5) == (0, 1500.0 - HEIGHT / 2)


def test_the_outer_box_turns_before_the_inner_one():
    inner = _box(100, 900, 400, 200, down=600.0)
    level, dy = decide([inner, dict(VIEW)], (200.0, 1200.0), 0.5)
    assert level == 1 and dy > 0


def test_a_box_the_wheel_does_not_move_is_left_to_the_engine():
    assert decide([_box(0, 0, WIDTH, HEIGHT, down=2000.0, wheel=False)], (400.0, 1500.0), 0.5) == (0, None)


def test_each_box_shows_only_what_the_ones_around_it_show():
    inner, outer = _box(0, 600, 300, 400), _box(0, 0, WIDTH, HEIGHT)
    assert shown([inner, outer]) == [(0, 600, 300, HEIGHT), (0, 0, WIDTH, HEIGHT)]


def test_the_boxes_of_an_element_of_a_nested_frame_are_those_of_every_frame_above():
    """A frame scrolled out of view inside another frame has a place in the main frame's viewport all the same: without the
    boxes of the frame between, the wheel turned the main page and the frame stayed out of view."""
    disposed = []

    def box(width, height):
        return {"left": 0.0, "top": 0.0, "width": width, "height": height, "wheel": True, "up": 100.0, "down": 100.0}

    viewports = {("inner", "element"): box(400.0, 300.0), ("mid", "iframe-inner"): box(900.0, 400.0),
                 ("main", "iframe-mid"): box(1280.0, 720.0), ("main", None): box(1280.0, 720.0)}
    injected = SimpleNamespace(
        call=lambda frame, declaration, node: [viewports[frame, node and node["objectId"]]],
        frame_origin=lambda frame: {"inner": {"x": 310.0, "y": -280.0}, "mid": {"x": 10.0, "y": 200.0}}[frame],
        query_selector_all=lambda frame, selector: {"mid": ["other", "iframe-inner"], "main": ["iframe-mid"]}[frame],
        dispose=lambda frame, element: disposed.append((frame, element)))
    content = {"iframe-inner": "inner", "iframe-mid": "mid"}
    connection = SimpleNamespace(
        send=lambda method, params, **kw: {"contentFrameId": content.get(params["objectId"])})
    lifecycle = SimpleNamespace(main_frame="main", frames={"inner": SimpleNamespace(parent="mid"),
                                                            "mid": SimpleNamespace(parent="main")})
    actions = SimpleNamespace(inj=injected, c=connection, session="S", lifecycle=lifecycle)
    found = _reach_by_wheel.Reach(actions, None, "inner", None, None)._levels("element")
    levels = found[0]
    assert len(levels) == 3, "a frame above the element's is not in the boxes"
    # The point stands above the viewport of the middle frame: that is the box the wheel turns.
    level, dy = _reach_by_wheel.decide(levels, (400.0, -100.0), 0.5)
    assert (level, dy < 0) == (1, True)
    assert [(frame, node) for frame, node, _index, _origin in found[1]] == [
        ("inner", "element"), ("mid", "iframe-inner"), ("main", "iframe-mid")]
    assert disposed == [("mid", "other")]


@pytest.mark.parametrize("frame, asked", [("main", [("visible", "stable"), "scroll"]),
                                          ("child", [("visible",), "scroll", ("stable",)])])
def test_a_frames_element_is_asked_to_stand_still_once_it_is_in_view(monkeypatch, frame, asked):
    """A frame scrolled out of its parent draws from the throttled refresh driver: `stable`, two frames, waited for more
    than the action had."""
    a, _engine, page, _clock = _actions(monkeypatch, top=100.0, engine_approach=False)
    log = []

    def states(frame_id, element, wanted, unless_hidden=False):
        log.append(tuple(wanted))
        return {"ok": True}

    page.element_states = states
    page.scroll_into_view = lambda frame_id, element, rect=None: log.append("scroll")
    a._retry("#far", lambda f, element, point: point, frame_id=frame, states=["visible", "stable"])
    assert log == asked


@pytest.mark.parametrize("seed", [1, 7, 99, 4242, 31337])
def test_the_hand_holds_still_from_the_last_notch_of_a_reach(monkeypatch, seed):
    a, _engine, _page, _clock = _actions(monkeypatch, seed=seed)
    paced = ReachRhythm(seed, 1).plan(a.hand_plan())
    for series in range(10):
        steps = paced(8, series)
        assert sum(step.kind == "wheel" for step in steps) == 8
        assert steps[-1].kind == "wheel", steps[-4:]


def test_the_box_is_waited_on_by_the_frames_of_the_page_until_it_stands():
    # the scroll begins three looks late, then runs for two
    points = iter([(1.0, 100.0), (1.0, 100.0), (1.0, 100.0), (1.0, 60.0), (1.0, 40.0), (1.0, 40.0)])
    asked = []
    actions = SimpleNamespace(
        inj=SimpleNamespace(evaluate=lambda frame, expression, **kw: asked.append((frame, expression))),
        lifecycle=SimpleNamespace(main_frame="main"), _center_point=lambda *a: next(points))
    deadline = SimpleNamespace(left=lambda: None, passed=lambda: False)
    reach = _reach_by_wheel.Reach(actions, SimpleNamespace(sleep=lambda seconds: None), "child", None, deadline)
    try:
        got = reach._settled("element", (1.0, 100.0))
    except TypeError:    # a wait that takes no start: a box that has not begun to move looks like one that stands
        got = reach._settled("element")
    assert got == (1.0, 40.0), got
    assert len(asked) == 6
    assert all(frame == "main" and "requestAnimationFrame" in expression for frame, expression in asked)
