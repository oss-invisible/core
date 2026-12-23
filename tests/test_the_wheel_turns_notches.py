"""`Actions.wheel`: a scroll is the notches of a mouse wheel, and every client scrolls through it.

THE KNOWN-BAD: a scroll left as wheel events of any number of pixels (100 px times 0.85 to 1.15, at most 24 of them for any distance),
where a Windows mouse wheel sends one event per notch, in lines, and the page works out the pixels. The engine now takes one notch and
says what it is worth where the pointer is; the core counts them: max(1, round(|d| / worth)), the vertical series before the
horizontal one, at the hand's rhythm, pressed into the caller's budget and never into fewer notches.

No browser starts here: the real `Actions` and `plan_scroll` over the clock and the engine of `_stroke_fakes.py`.
"""
from __future__ import annotations

import pytest

from _stroke_fakes import Clock, Engine
from invisible_core.juggler import _pacing
from invisible_core.juggler import actions as actions_module
from invisible_core.juggler._behaviour import PageActs, PointerPersona, plan_scroll
from invisible_core.juggler.actions import Actions
from test_behaviour import VIEWPORT, _renderer

pytestmark = pytest.mark.unit

#: The `deltaY` of one notch on a retail page (3 lines of 17 CSS px at the system's scroll speed).
WORTH = 102


def _actions(monkeypatch, worth=WORTH, **engine_kw):
    clock = Clock()
    monkeypatch.setattr(actions_module, "time", clock)
    monkeypatch.setattr(_pacing, "time", clock)
    answer = lambda method, params: {"pixels": worth} if method == "Page.dispatchWheelEvent" else {}
    engine = Engine(clock, answer=answer, **engine_kw)
    a = Actions(engine, "S", None, None, acts=PageActs(1), session_seed=7)
    a.position = (640.0, 360.0)
    return a, engine, clock


def _plan(seed=7):
    persona = PointerPersona.from_seed(seed)
    render = _renderer(seed)
    return lambda ticks, series: plan_scroll(seed, persona, (640.0, 360.0), VIEWPORT, ticks=ticks, nonce=2 + series,
                                             render=render)


def _wheels(engine):
    return [(t, p) for t, m, p in engine.sent if m == "Page.dispatchWheelEvent"]


def _notches(engine):
    return [(p["notchX"], p["notchY"]) for _t, p in _wheels(engine)]


def _instants_ms(engine):
    """When each notch reaches the page: a tagged one at its `at`, from the start of its stroke."""
    return [p["at"] for _t, p in _wheels(engine) if "at" in p]


@pytest.mark.parametrize("distance, count", [(300, 3), (1000, 10), (10_000, 98), (15_000, 147)])
def test_a_distance_is_that_many_notches_inside_the_budget(monkeypatch, distance, count):
    a, engine, clock = _actions(monkeypatch)
    start = clock.t
    assert a.wheel(0, distance, plan=_plan(), budget_s=1.5) == count
    assert _notches(engine) == [(0, 1)] * count
    at = _instants_ms(engine)
    gaps = [b - c for c, b in zip(at, at[1:])]
    assert min(gaps) >= _pacing.MIN_NOTCH_GAP_MS - 1e-6
    # 98 gaps of 12 ms fit in 1.5 s; 146 do not, and then the floor wins over the budget.
    assert clock.t - start <= max(1.5, count * _pacing.MIN_NOTCH_GAP_MS / 1000.0) + 0.3


def test_a_short_scroll_keeps_the_hand_s_rhythm(monkeypatch):
    a, engine, clock = _actions(monkeypatch)
    a.wheel(0, 300, plan=_plan(), budget_s=1.5)
    at = _instants_ms(engine)
    assert len(at) == 2 and at[0] >= 55.0 and at[1] - at[0] >= 55.0, at
    sent = [m for _t, m, _p in engine.sent]
    assert sent[0] == "Page.dispatchWheelEvent" and "at" not in engine.sent[0][2], "the first notch is answered alone"


def test_the_pointer_creeps_between_the_notches(monkeypatch):
    a, engine, clock = _actions(monkeypatch)
    a.wheel(0, 1000, plan=_plan(), budget_s=1.5)
    assert any(m == "Page.dispatchMouseEvent" for _t, m, _p in engine.sent)


def test_the_vertical_series_goes_before_the_horizontal_one(monkeypatch):
    a, engine, clock = _actions(monkeypatch)
    assert a.wheel(-200, 300, plan=_plan(), budget_s=1.5) == 5
    assert _notches(engine) == [(0, 1)] * 3 + [(-1, 0)] * 2


@pytest.mark.parametrize("worth, count", [(51, 6), (102, 3), (0, 3)])
def test_the_count_is_of_what_the_page_says_a_notch_is_worth(monkeypatch, worth, count):
    a, engine, clock = _actions(monkeypatch, worth=worth)
    assert a.wheel(0, 300) == count
    assert len(_wheels(engine)) == count


def test_without_a_hand_each_notch_waits_for_the_one_before(monkeypatch):
    a, engine, clock = _actions(monkeypatch)
    a.wheel(0, -300)
    assert _notches(engine) == [(0, -1)] * 3
    assert [k for k, _t in engine.log] == ["send", "wait"] * 3


def test_a_small_distance_is_one_notch_and_none_is_nothing(monkeypatch):
    a, engine, clock = _actions(monkeypatch)
    assert a.wheel(0, 0, plan=_plan()) == 0 and not engine.sent
    assert a.wheel(0, 5) == 1


def test_a_client_with_no_generator_draws_the_hand_of_the_session(monkeypatch):
    a, engine, clock = _actions(monkeypatch)
    monkeypatch.setattr(a, "_viewport", lambda: VIEWPORT)
    plan = a.hand_plan()
    one, five = plan(1, 0), plan(5, 0)
    upto = next(i for i, s in enumerate(one) if s.kind == "wheel") + 1
    assert five[:upto] == one[:upto], "the first notch leaves before the count is known"
    assert a.wheel(0, 1000, plan=plan, budget_s=1.5) == 10
    at = _instants_ms(engine)
    assert min(b - c for c, b in zip(at, at[1:])) >= _pacing.MIN_NOTCH_GAP_MS - 1e-6
    assert any(m == "Page.dispatchMouseEvent" for _t, m, _p in engine.sent)


def test_without_a_hand_there_is_no_plan(monkeypatch):
    a, engine, clock = _actions(monkeypatch)
    a.motion = None
    assert a.hand_plan() is None
