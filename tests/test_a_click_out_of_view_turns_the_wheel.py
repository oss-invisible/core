"""A hand that clicks an element out of view brings it in by turning the wheel (F394).

THE DEFECT: the engine's own scroll brought the element in and the page got no `wheel` event, so a page that listens to
`scroll` and to `wheel` read a scroll no hand made.

Its own file, with only what was there before the fix in its imports, so that it runs on the code before and fails there by
assertion. The rest of the reach is in `test_the_wheel_brings_an_element_into_view.py`.

No browser starts here: the real `Actions` over the clock and the engine of `_stroke_fakes.py`, with a document that scrolls.
"""
from __future__ import annotations

import sys
import types

import pytest

from _stroke_fakes import Clock, Engine
from invisible_core.juggler import _pacing
from invisible_core.juggler import actions as actions_module
from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler.actions import Actions

pytestmark = pytest.mark.unit

WIDTH, HEIGHT = 1280, 720
#: The `deltaY` of one notch on a retail page (3 lines of 17 CSS px at the system's scroll speed).
WORTH = 102
#: Where the box stands in a document 2,000 px longer than its viewport: below the view.
TOP, ROOM = 1500.0, 2000.0


def _reach():
    """The module of the wheel's reach, or None: the code before the fix has none and asks the page nothing of it."""
    return sys.modules.get("invisible_core.juggler._reach_by_wheel")


class Page:
    main_frame = "main"

    def __init__(self) -> None:
        self.done = 0.0

    def box_top(self) -> float:
        return TOP - self.done

    def answer(self, method, params):
        if method == "Page.getContentQuads":
            left, top = 400.0, self.box_top()
            return {"quads": [{"p1": {"x": left, "y": top}, "p2": {"x": left + 100, "y": top},
                               "p3": {"x": left + 100, "y": top + 40}, "p4": {"x": left, "y": top + 40}}]}
        if method == "Page.dispatchWheelEvent":
            self.done = max(0.0, min(self.done + params["notchY"] * WORTH, ROOM))
            return {"pixels": WORTH}
        return {}

    def call(self, frame, declaration, *args, **kw):
        reach = _reach()
        if reach is not None and declaration == reach.BOXES_JS:
            return [{"left": 0.0, "top": 0.0, "width": float(WIDTH), "height": float(HEIGHT), "wheel": True,
                     "up": self.done, "down": ROOM - self.done}]
        if reach is not None and declaration == reach.SPOT_JS:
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
        return types.SimpleNamespace(done=lambda: True, result=lambda: {"value": "done"})

    def element_states(self, frame, element, states, unless_hidden=False, lands_on=None):
        return {"ok": True}

    def evaluate(self, frame, expression, **kw):
        return 1.0 if expression == "window.devicePixelRatio" else {"w": WIDTH, "h": HEIGHT}

    def check_hit_target(self, frame, element, point):
        return "done"

    def border_widths(self, frame, element):
        return (0.0, 0.0)

    def scroll_into_view(self, frame, element, rect=None):
        """The engine's own scroll: it puts an element out of view in the middle of it."""
        if not 0 <= self.box_top() < HEIGHT:
            self.done = max(0.0, min(TOP - HEIGHT / 2, ROOM))

    def scroll_element(self, frame, element, align):
        self.scroll_into_view(frame, element)

    def dispose(self, frame, element):
        pass


def test_a_click_on_an_element_out_of_view_turns_the_wheel(monkeypatch):
    clock = Clock()
    for module in (actions_module, _pacing):
        monkeypatch.setattr(module, "time", clock)
    page = Page()
    engine = Engine(clock, answer=page.answer)
    Actions(engine, "S", page, page, acts=PageActs(1), session_seed=7, motion_budget_s=1.5,
            engine_approach=True).click("#far")
    sent = [method for _t, method, _p in engine.sent]
    assert "Page.dispatchWheelEvent" in sent, "the element was brought into view with no wheel event"
