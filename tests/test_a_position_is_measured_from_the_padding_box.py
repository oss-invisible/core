"""`position` starts at the padding box, as in Playwright.

⛔ THE DEFECT. An offset was added to the corner of the quad, which is the BORDER box: on an element with a 20 px border a
`position={x: 5, y: 5}` click landed on the border, where Playwright lands 5 px inside it.
"""
from __future__ import annotations

import pytest

from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler.actions import Actions

pytestmark = pytest.mark.unit


class _Fake:
    def __init__(self):
        self.sent = []

    def post(self, method, params=None, session=None):
        pass

    def send(self, method, params, **kw):
        self.sent.append((method, dict(params)))
        if method == "Page.getContentQuads":
            x, y, w, h = 100.0, 200.0, 140.0, 80.0
            return {"quads": [{"p1": {"x": x, "y": y}, "p2": {"x": x + w, "y": y},
                               "p3": {"x": x + w, "y": y + h}, "p4": {"x": x, "y": y + h}}]}
        return {}


class _Lifecycle:
    main_frame = "F"


class _Injected:
    """An element with a 20 px left border and a 12 px top one."""

    def __init__(self):
        self.scrolled = []

    def query_selector(self, frame, selector, strict=False):
        return selector

    def element_states(self, frame, element, states):
        return {"ok": True}

    def check_hit_target(self, frame, element, point):
        return "done"

    def border_widths(self, frame, element):
        return 20.0, 12.0

    def dispose(self, frame, element):
        pass

    def evaluate(self, frame, expression, **kw):
        return {"w": 1000, "h": 800}

    def scroll_into_view(self, frame, element, rect=None):
        self.scrolled.append(rect)


def _pressed(connection):
    return [(p["x"], p["y"]) for m, p in connection.sent
            if m == "Page.dispatchMouseEvent" and p["type"] == "mousedown"]


def test_the_offset_is_added_to_the_padding_corner():
    c = _Fake()
    a = Actions(c, "S", _Lifecycle(), _Injected(), acts=PageActs(1))
    point = a._center_point("F", "#e", {"x": 5, "y": 7})
    assert point == (125.0, 219.0)


def test_a_click_presses_inside_the_border():
    c = _Fake()
    Actions(c, "S", _Lifecycle(), _Injected(), acts=PageActs(1)).click("#e", position={"x": 5, "y": 7})
    assert _pressed(c) == [(125.0, 219.0)]


def test_without_a_position_the_centre_is_the_border_boxs():
    c = _Fake()
    a = Actions(c, "S", _Lifecycle(), _Injected(), acts=PageActs(1))
    assert a._center_point("F", "#e") == (170.0, 240.0)


def test_the_rect_brought_into_view_is_the_point_in_the_elements_own_box():
    c = _Fake()
    injected = _Injected()
    injected.evaluate = lambda frame, expression, **kw: {"w": 100, "h": 100}
    a = Actions(c, "S", _Lifecycle(), injected, acts=PageActs(1))
    a.click("#e", position={"x": 5, "y": 7}, trial=True)
    assert injected.scrolled[0] == {"x": 25.0, "y": 19.0, "width": 0, "height": 0}


def test_a_link_on_two_lines_is_measured_from_the_box_of_both():
    """The first line starts at x=120, the second at x=0: the box of the element starts at (0, 0)."""
    def quad(x, y, w, h):
        return {"p1": {"x": x, "y": y}, "p2": {"x": x + w, "y": y},
                "p3": {"x": x + w, "y": y + h}, "p4": {"x": x, "y": y + h}}

    class _Wrapped(_Fake):
        def post(self, method, params=None, session=None):
            pass

        def send(self, method, params, **kw):
            if method == "Page.getContentQuads":
                return {"quads": [quad(120.0, 0.0, 60.0, 20.0), quad(0.0, 20.0, 100.0, 20.0)]}
            return super().send(method, params, **kw)

    injected = _Injected()
    injected.border_widths = lambda frame, element: (0.0, 0.0)
    a = Actions(_Wrapped(), "S", _Lifecycle(), injected, acts=PageActs(1))
    assert a._center_point("F", "#e", {"x": 5, "y": 25}) == (5.0, 25.0)
    assert a._center_point("F", "#e") == (150.0, 10.0)
