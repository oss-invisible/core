"""Between the pointer arriving and the button going down, a hand waits (B271).

⛔ THE KNOWN-BAD, measured on 2026-10-10 against a person on Firefox 151 on
Windows doing the same login form: fourteen clicks, 46-1063 ms between the last
mousemove and the mousedown, median about 180 ms. The product pressed 8-16 ms
after arriving - one protocol round trip - on 0.29.0, 0.30.0 and 0.31.0.
"""
from __future__ import annotations

import dataclasses
import math
import statistics

import pytest

from invisible_core.juggler import actions as actions_module
from invisible_core.juggler._behaviour import (
    PageActs, PointerPersona, _log_normal, _rng, plan_click, plan_press_settle,
)
from invisible_core.juggler.actions import Actions
from _module_time import own_time

pytestmark = pytest.mark.unit


def test_the_pause_has_the_shape_of_the_measured_hand():
    """Across seeds and draws: no round-trip-sized pause, a median in the
    band a person produced, and a tail - one person paused over a second."""
    draws = [plan_press_settle(PointerPersona.from_seed(s), nonce=n)
             for s in range(40) for n in range(25)]
    assert min(draws) > 15.0, "a pause the size of a protocol round trip"
    assert 120.0 <= statistics.median(draws) <= 280.0, statistics.median(draws)
    assert max(draws) > 600.0, "no tail: every press equally prompt"


def test_the_existing_hand_of_a_seed_does_not_move():
    """Appended fields, own stream: pinned from `origin/main` on 2026-10-10."""
    p = PointerPersona.from_seed(4242)
    got = {k: round(v, 6) for k, v in dataclasses.asdict(p).items()
           if isinstance(v, float) and not k.startswith("press_settle")}
    assert got == {
        'sample_ms': 19.196257, 'fitts_a_ms': 153.487839, 'fitts_b_ms': 133.859506,
        'mt_sigma': 0.258474, 'peak_frac': 0.444423, 'curvature': 0.028779,
        'tremor_px': 1.394632, 'drift_px': 16.160688, 'reposition_px': 357.792079,
        'fidget_scale': 0.911775, 'pause_median_ms': 1643.74295, 'pause_sigma': 0.894945,
        'overshoot_bias': 1.205418, 'aimless_rate': 0.328338,
        'click_dwell_median_ms': 72.743081, 'click_dwell_sigma': 0.384486,
        'dblclick_gap_median_ms': 96.965709}
    assert [(round(a, 6), round(b, 6)) for a, b in plan_click(p, 2, nonce=5)] == [
        (155.713251, 66.45212), (91.186339, 0.0)]


def _unbounded_draw(p, clicks, nonce):
    """The `click` stream as it is drawn, before any pair is drawn again."""
    r = _rng(p.seed, "click", nonce)
    return [(_log_normal(r, p.click_dwell_median_ms, p.click_dwell_sigma),
             0.0 if i == clicks - 1
             else _log_normal(r, p.dblclick_gap_median_ms, 0.30))
            for i in range(clicks)]


@pytest.mark.parametrize("clicks", [2, 3], ids=["double", "triple"])
def test_the_presses_of_a_run_stay_inside_the_double_click_time(clicks):
    """500 ms is GetDoubleClickTime of Windows, 100 of them are left to the
    trips to the engine. A pair already inside keeps the values it had."""
    drawn_again = 0
    for seed in range(1, 20001):
        p = PointerPersona.from_seed(seed)
        old = _unbounded_draw(p, clicks, 1)
        new = plan_click(p, clicks, nonce=1)
        for (dwell, gap), before in zip(new[:-1], old[:-1]):
            assert dwell + gap < 400.0, (seed, dwell, gap)
            if sum(before) < 400.0:
                assert (dwell, gap) == before, seed
            else:
                drawn_again += 1
        assert new[-1] == old[-1], seed
    assert drawn_again, "no seed of the tail in the range: the bound is untested"


def test_a_single_click_is_the_draw_of_its_stream_for_every_seed():
    for seed in range(1, 20001):
        p = PointerPersona.from_seed(seed)
        assert plan_click(p, 1, nonce=1) == _unbounded_draw(p, 1, 1), seed


def test_a_press_already_held_takes_a_wait_that_fits_beside_it():
    """The client that releases before it knows of a second press: the dwell
    is the real one, and only the wait is chosen."""
    drawn_again = 0
    for seed in range(1, 20001):
        p = PointerPersona.from_seed(seed)
        held = plan_click(p, 1, nonce=1)[0][0]
        before = _unbounded_draw(p, 2, 2)[0][1]
        dwell, gap = plan_click(p, 2, nonce=2, held_ms=held)[0]
        shortest = p.dblclick_gap_median_ms * math.exp(-3.0 * 0.3)
        assert dwell == held, seed
        if held + before < 400.0:
            assert gap == before, seed
        elif held + shortest < 400.0:
            assert held + gap < 400.0, (seed, held, gap)
            drawn_again += 1
        else:
            assert gap == shortest, seed
    assert drawn_again, "no seed of the tail in the range: the bound is untested"


@pytest.mark.parametrize("held", [399.0, 450.0, 2000.0])
def test_a_press_held_too_long_gets_the_shortest_wait(held):
    p = PointerPersona.from_seed(122)
    assert plan_click(p, 2, nonce=2, held_ms=held)[0] == (
        held, p.dblclick_gap_median_ms * math.exp(-3.0 * 0.3))


def test_the_client_plan_passes_the_held_press_to_the_hand(monkeypatch):
    persona = PointerPersona.from_seed(7)
    a, _ = _actions(monkeypatch, persona)
    assert a._click_plan(2, held_ms=350.0) == plan_click(
        persona, 2, nonce=PageActs(1).next("click"), held_ms=350.0)


class _Fake:
    def __init__(self, clock):
        self.clock = clock
        self.sent = []

    def send(self, method, params, **kw):
        self.sent.append((self.clock[0], params.get("type")))
        return {}


def _actions(monkeypatch, persona):
    clock = [0.0]
    own_time(monkeypatch, actions_module, sleep=lambda s: clock.__setitem__(0, clock[0] + s))
    c = _Fake(clock)
    a = Actions(c, "S", None, None, acts=PageActs(1))
    a.pointer_persona = persona
    a.engine_approach = False
    a._mouse_event = lambda typ, point, **kw: c.sent.append((clock[0], typ))
    return a, c


def test_click_at_waits_after_the_approach_and_before_the_press(monkeypatch):
    a, c = _actions(monkeypatch, PointerPersona.from_seed(7))
    a.click_at(100, 100)
    types = [t for _, t in c.sent]
    assert types == ["mousemove", "mousedown", "mouseup"], types
    arrived, pressed = c.sent[0][0], c.sent[1][0]
    assert pressed - arrived >= 0.015, "pressed as soon as it arrived"


def test_without_a_hand_there_is_no_pause(monkeypatch):
    a, c = _actions(monkeypatch, None)
    a.click_at(100, 100)
    assert c.sent[1][0] - c.sent[0][0] == 0.0
