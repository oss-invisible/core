"""`hover` moves beside the point first only for a hand that stood still in this action, and then as a hand: two instants.

THE KNOWN-BAD: a client walked its cursor onto the element and the last point of the path was under a pixel from the target; `hover` took
that for a hand that had not moved and sent one more move beside the point, at the same instant as the move back onto it. A page reads the
extra `mousemove` and two movements with one timestamp.

No browser starts here: the real `Actions` over the clock and the engine of `_stroke_fakes.py`.
"""
from __future__ import annotations

import pytest

from _stroke_fakes import Clock, Engine
from invisible_core.juggler import _pacing
from invisible_core.juggler import actions as actions_module
from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler._motion import REPORT_PERIOD_MS
from invisible_core.juggler.actions import Actions

pytestmark = pytest.mark.unit

POINT = (170.0, 120.0)


class _Page:
    """What `_step_aside` asks of a page: its scale."""

    def evaluate(self, frame, expression):
        return 1.0


def _hovering(monkeypatch, *, session_seed):
    clock = Clock()
    monkeypatch.setattr(actions_module, "time", clock)
    monkeypatch.setattr(_pacing, "time", clock)
    engine = Engine(clock)
    page = Actions(engine, "S", None, None, acts=PageActs(1), session_seed=session_seed)
    page.lifecycle = type("Lifecycle", (), {"main_frame": "main"})()
    page.inj = _Page()
    monkeypatch.setattr(page, "hit_target", lambda f, element, point: "done")
    monkeypatch.setattr(page, "_retry", lambda selector, run, **how: run("main", "E", how["position"]))
    return page, engine


def _moves(engine):
    return [(t, (p["x"], p["y"])) for t, method, p in engine.sent if method == "Page.dispatchMouseEvent"]


@pytest.mark.parametrize("session_seed", [4242, None])
def test_a_path_that_ended_half_a_pixel_away_is_not_followed_by_a_step_aside(monkeypatch, session_seed):
    page, engine = _hovering(monkeypatch, session_seed=session_seed)
    page._mouse_event("mousemove", (170.5, 120.0))
    del engine.sent[:]
    page.hover("#x", position=POINT, walked=True)
    assert [at for _t, at in _moves(engine)] == [POINT]


def test_a_hand_that_stood_still_moves_beside_and_back_at_two_instants_a_report_apart(monkeypatch):
    page, engine = _hovering(monkeypatch, session_seed=4242)
    page.hover("#x", position=POINT)
    del engine.sent[:]
    page.hover("#x", position=POINT)
    (left, beside), (back, onto) = _moves(engine)
    assert beside != POINT and onto == POINT
    # The clock of the doubles is in seconds; the period of the mouse in milliseconds.
    assert (back - left) * 1000.0 >= REPORT_PERIOD_MS - 1e-6 >= _pacing.MIN_EVENT_INTERVAL_MS - 1e-6


def test_without_a_persona_the_hand_jumps_beside_and_back(monkeypatch):
    page, engine = _hovering(monkeypatch, session_seed=None)
    page.hover("#x", position=POINT)
    del engine.sent[:]
    page.hover("#x", position=POINT)
    assert [at != POINT for _t, at in _moves(engine)] == [True, False]


def test_a_second_attempt_is_a_hand_that_stood_still(monkeypatch):
    """Covered at the first attempt: the walk reached the cover, and a move onto the same pixel would reach nobody."""
    page, engine = _hovering(monkeypatch, session_seed=4242)
    verdicts = iter(["covered by a banner"])
    monkeypatch.setattr(page, "hit_target", lambda f, element, point: next(verdicts, "done"))

    def twice(selector, run, **how):
        with pytest.raises(actions_module.WrongHitTarget):
            run("main", "E", how["position"])
        assert [at for _t, at in _moves(engine)] == [], "the first attempt has the walk's events: no step aside"
        return run("main", "E", how["position"])

    monkeypatch.setattr(page, "_retry", twice)
    page._mouse_event("mousemove", (170.5, 120.0))
    del engine.sent[:]
    page.hover("#x", position=POINT, walked=True)
    (_, beside), (_, onto) = _moves(engine)
    assert beside != POINT and onto == POINT
