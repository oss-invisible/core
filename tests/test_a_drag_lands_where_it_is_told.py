"""A drag lands on the points it is given, at both ends.

⛔ THE DEFECT. `drag_and_drop` took no point, so both ends were the exact centre of
their element: a press and a release on a pixel no hand hits twice, and the same
pixel in every install. A client that gave an offset (`sourcePosition`,
`targetPosition`) had it dropped without a word.
"""
from __future__ import annotations

import pytest

from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler.actions import Actions

pytestmark = pytest.mark.unit

#: The box of each end, as `Page.getContentQuads` answers it: left, top, width, height.
BOXES = {"#source": (10.0, 20.0, 100.0, 40.0), "#target": (300.0, 200.0, 80.0, 60.0)}


class _Fake:
    def __init__(self):
        self.sent = []
        self.boxes = dict(BOXES)

    def send(self, method, params, **kw):
        self.sent.append((method, dict(params)))
        if method == "Page.getContentQuads":
            x, y, w, h = self.boxes[params["objectId"]]
            return {"quads": [{"p1": {"x": x, "y": y}, "p2": {"x": x + w, "y": y},
                               "p3": {"x": x + w, "y": y + h}, "p4": {"x": x, "y": y + h}}]}
        return {}


class _Lifecycle:
    main_frame = "F"


class _Injected:
    def context_id(self, frame, timeout=None):
        return "context"

    def query_selector(self, frame, selector, strict=False):
        return selector

    def element_states(self, frame, element, states, unless_hidden=False):
        return {"ok": True}

    def check_hit_target(self, frame, element, point):
        return "done"

    def border_widths(self, frame, element):
        return 0.0, 0.0

    def dispose(self, frame, element):
        pass

    def evaluate(self, frame, expression, **kw):
        return {"w": 1000, "h": 800}

    def scroll_into_view(self, frame, element, rect=None):
        pass


def _actions():
    c = _Fake()
    return Actions(c, "S", _Lifecycle(), _Injected(), acts=PageActs(1)), c


def _buttons(c):
    return [(p["type"], p["x"], p["y"]) for m, p in c.sent
            if m == "Page.dispatchMouseEvent" and p["type"] in ("mousedown", "mouseup")]


def test_each_end_is_pressed_and_released_at_its_offset():
    a, c = _actions()
    a.drag_and_drop("#source", "#target", source_position={"x": 7, "y": 9},
                    target_position={"x": 61, "y": 13})
    assert _buttons(c) == [("mousedown", 17.0, 29.0), ("mouseup", 361.0, 213.0)]


def test_without_an_offset_both_ends_are_the_centre():
    a, c = _actions()
    a.drag_and_drop("#source", "#target")
    assert _buttons(c) == [("mousedown", 60.0, 40.0), ("mouseup", 340.0, 230.0)]


def test_a_target_that_moved_after_the_press_gets_the_offset_in_its_new_box():
    a, c = _actions()
    press = c.send

    def send(method, params, **kw):
        if method == "Page.dispatchMouseEvent" and params["type"] == "mousedown":
            c.boxes["#target"] = (500.0, 400.0, 80.0, 60.0)
        return press(method, params, **kw)

    c.send = send
    a.drag_and_drop("#source", "#target", target_position={"x": 61, "y": 13})
    assert _buttons(c)[-1] == ("mouseup", 561.0, 413.0)


def test_a_trial_resolves_both_ends_and_sends_no_event():
    a, c = _actions()
    a.drag_and_drop("#source", "#target", trial=True,
                    source_position={"x": 7, "y": 9}, target_position={"x": 61, "y": 13})
    assert [m for m, _ in c.sent if m == "Page.dispatchMouseEvent"] == []
    assert [p["objectId"] for m, p in c.sent if m == "Page.getContentQuads"] == [
        "#source", "#source", "#target", "#target"]


class _Appears(_Injected):
    """The target is not there for the first two turns of the loop."""

    def __init__(self):
        self.asked = 0

    def query_selector(self, frame, selector, strict=False):
        if selector == "#target":
            self.asked += 1
            if self.asked < 3:
                return None
        return selector


def test_a_chooser_is_asked_for_the_point_once_the_end_is_there():
    c = _Fake()
    a = Actions(c, "S", _Lifecycle(), _Appears(), acts=PageActs(1))
    asked = []

    def aim(frame, element):
        asked.append((frame, element))
        return {"x": 5, "y": 6}

    a.drag_and_drop("#source", "#target", source_position=aim, target_position=aim)
    assert asked == [("F", "#source"), ("F", "#target")]
    assert _buttons(c) == [("mousedown", 15.0, 26.0), ("mouseup", 305.0, 206.0)]


def test_a_chooser_is_asked_only_after_the_end_is_scrolled_into_view():
    c = _Fake()
    c.boxes["#target"] = (300.0, 2000.0, 80.0, 60.0)

    class _Scrolls(_Injected):
        def scroll_into_view(self, frame, element, rect=None):
            c.boxes[element] = (300.0, 200.0, 80.0, 60.0)

    a = Actions(c, "S", _Lifecycle(), _Scrolls(), acts=PageActs(1))
    seen = []

    def aim(frame, element):
        seen.append(c.boxes[element])
        return {"x": 5, "y": 6}

    a.drag_and_drop("#source", "#target", target_position=aim)
    assert seen == [(300.0, 200.0, 80.0, 60.0)]
    assert _buttons(c)[-1] == ("mouseup", 305.0, 206.0)


def test_a_chooser_that_names_no_point_gets_the_centre():
    a, c = _actions()
    a.drag_and_drop("#source", "#target", target_position=lambda frame, element: None)
    assert _buttons(c)[-1] == ("mouseup", 340.0, 230.0)


def test_a_source_that_appears_late_is_pressed_where_the_chooser_says():
    class _Late(_Injected):
        asked = 0

        def query_selector(self, frame, selector, strict=False):
            if selector == "#source":
                self.asked += 1
                if self.asked < 3:
                    return None
            return selector

    c = _Fake()
    a = Actions(c, "S", _Lifecycle(), _Late(), acts=PageActs(1))
    a.drag_and_drop("#source", "#target", source_position=lambda frame, element: {"x": 5, "y": 6})
    assert _buttons(c)[0] == ("mousedown", 15.0, 26.0)


def test_the_steps_of_a_drag_are_a_straight_line_to_the_target():
    a, c = _actions()
    a.drag_and_drop("#source", "#target", steps=4)
    events = [p for m, p in c.sent if m == "Page.dispatchMouseEvent"]
    pressed = next(i for i, p in enumerate(events) if p["type"] == "mousedown")
    assert [(p["type"], p["x"], p["y"]) for p in events[pressed + 1:]] == [
        ("mousemove", 130.0, 87.5), ("mousemove", 200.0, 135.0), ("mousemove", 270.0, 182.5), ("mousemove", 340.0, 230.0),
        ("mouseup", 340.0, 230.0)]

