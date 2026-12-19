"""A tagged input command is written at once, and the ENGINE holds it for its instant: the client does not sleep before it.

THE KNOWN-BAD, measured on GitHub runners: `Stroke.send` slept on the client until the instant of each command and only then wrote it.
So the release of a click was written when a sleeping client thread woke up, and a loaded runner wakes it late: the release reached the
page more than 5 s after the press, Gecko's transient user activation had run out, and the file picker of `<input type=file>` never
opened. The engine already holds every tagged command until its planned instant (StrokeBirth, `due()`), so the client has nothing to
wait for: a tagged command that is not `paced` is written at most EARLY_MS (5000) before its instant, never later, and the client sleeps
only for the part of the instant that is further than that.

EARLY_MS stays below the engine's cap on an early wait (MAX_EARLY_WAIT_MS, 10000): a command that waited longer would go out at that
deadline, and `delay=15000` would reach the page at 10 s. 5000 is written here as a number on purpose: this file does not import the
constant it checks.

What does not change: an untagged command (`insertText`, which the engine cannot hold) still leaves at its instant; a `paced` command
(the pointer's `Pacer` owns its clock and drops late events) still leaves at its instant; the call returns at the planned end of the
gesture.

No browser starts here: the real `Actions` and `Keyboard`, over the clock and the engine of `_stroke_fakes.py`. No second of the
wall clock: the fake clock only moves when something sleeps or a reply is waited for.
"""
from __future__ import annotations

import pytest

from _stroke_fakes import Clock, Engine
from invisible_core.juggler import _pacing
from invisible_core.juggler import actions as actions_module
from invisible_core.juggler import keyboard as kb
from invisible_core.juggler._behaviour import InputLatency, PageActs, PointerPersona, TypingPersona, plan_click
from invisible_core.juggler._stroke import Stroke
from invisible_core.juggler.actions import Actions

pytestmark = pytest.mark.unit

POINT = (120.0, 80.0)
EARLY = 5000.0
SEED = 2
LONG_TEXT = "someone.with.a.long.name@example.com and a second sentence"


def _actions(monkeypatch, **engine_kw):
    clock = Clock()
    monkeypatch.setattr(actions_module, "time", clock)
    monkeypatch.setattr(_pacing, "time", clock)
    engine = Engine(clock, **engine_kw)
    return Actions(engine, "S", None, None, acts=PageActs(1), session_seed=7), engine, clock


def _board(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(kb, "time", clock)
    engine = Engine(clock, 5.0)
    board = kb.Keyboard(engine, "s", TypingPersona.from_seed(SEED), acts=PageActs(0), latency=InputLatency.from_seed(SEED))
    return board, engine, clock


def _mouse(engine):
    return [(t, p) for t, m, p in engine.sent if m == "Page.dispatchMouseEvent"]


def _plan(clicks):
    return plan_click(PointerPersona.from_seed(7), clicks, nonce=PageActs(1).next("click"))


def _planned_end(plan):
    return sum(dwell + gap for dwell, gap in plan)


@pytest.mark.parametrize("clicks", [1, 2])
def test_every_press_and_release_of_a_click_is_written_at_once_carrying_its_planned_instant(monkeypatch, clicks):
    a, engine, clock = _actions(monkeypatch)
    start = clock.t
    a._click_at_point(POINT, clicks=clicks)
    sent = _mouse(engine)
    assert [p["type"] for _t, p in sent] == ["mousedown", "mouseup"] * clicks
    ats = [p["at"] for _t, p in sent]
    assert ats[-1] > 0.0 and ats == sorted(ats), "the plan of a click has a dwell: the test is not testing"
    assert [(t - start) * 1000.0 for t, _p in sent] == [0.0] * len(sent), "a command was held on the client's clock before it was written"
    plan = _plan(clicks)
    want, at = [], 0.0
    for dwell, gap in plan:
        want += [at, at + dwell]
        at += dwell + gap
    assert ats == pytest.approx(want)


def test_the_call_does_not_return_before_the_planned_end_of_the_gesture(monkeypatch):
    """The commands are written early, the call is not: it returns at the end of the last gap, as before."""
    a, engine, clock = _actions(monkeypatch)
    start = clock.t
    a._click_at_point(POINT, clicks=2)
    assert (clock.t - start) * 1000.0 >= _planned_end(_plan(2)) - 0.5


def test_a_release_planned_15_s_after_its_press_is_written_10_s_after_it(monkeypatch):
    a, engine, clock = _actions(monkeypatch)
    start = clock.t
    a._click_at_point(POINT, delay_ms=15000)
    (t_down, down), (t_up, up) = _mouse(engine)
    assert (down["type"], up["type"]) == ("mousedown", "mouseup")
    assert (down["at"], up["at"]) == (0.0, 15000.0)
    assert (t_down - start) * 1000.0 == 0.0
    assert (t_up - start) * 1000.0 == pytest.approx(15000.0 - EARLY, abs=0.5), "the release must be written EARLY_MS before its instant"
    assert (clock.t - start) * 1000.0 >= 15000.0 - 0.5, "the call returned before the planned end of the gesture"


def test_a_key_held_15_s_is_released_10_s_after_its_press(monkeypatch):
    board, engine, clock = _board(monkeypatch)
    start = clock.t
    board.press("a", dwell_ms=15000)
    sent = [(t, p) for t, m, p in engine.sent if m == "Page.dispatchKeyEvent"]
    assert [p["type"] for _t, p in sent] == ["keydown", "keyup"]
    assert [p["at"] for _t, p in sent] == [0.0, 15000.0]
    assert [(t - start) * 1000.0 for t, _p in sent] == pytest.approx([0.0, 15000.0 - EARLY], abs=0.5)


def test_every_key_of_a_text_is_written_at_its_instant_less_EARLY_MS_and_never_before_the_start(monkeypatch):
    board, engine, clock = _board(monkeypatch)
    start = clock.t
    board.type(LONG_TEXT)
    sent = [(t, p) for t, m, p in engine.sent if m == "Page.dispatchKeyEvent"]
    ats = [p["at"] for _t, p in sent]
    assert ats == sorted(ats)
    assert ats[-1] > EARLY + 1000.0, "the text must outlast EARLY_MS or the test does not reach the case"
    assert ats[0] < EARLY, "some keys must be written at once or the test does not reach the case"
    for t, p in sent:
        written = (t - start) * 1000.0
        assert written == pytest.approx(max(0.0, p["at"] - EARLY), abs=0.5), "%s %s planned %.0f written %.0f" % (p["type"], p["key"], p["at"], written)
    assert len({p["stroke"] for _t, p in sent}) == 1


def test_a_command_the_engine_cannot_hold_is_still_written_at_its_instant(monkeypatch):
    """`insertText` declares no `stroke` and no `at`: the engine cannot hold it, so the client does, as before."""
    board, engine, clock = _board(monkeypatch)
    start = clock.t
    board.type("a€", delay_ms=8000.0)
    inserts = [(t, p) for t, m, p in engine.sent if m == "Page.insertText"]
    assert len(inserts) == 1, "the euro sign is not on the layout: it goes in as text"
    t, params = inserts[0]
    assert "stroke" not in params and "at" not in params
    keys = [(tt, p) for tt, m, p in engine.sent if m == "Page.dispatchKeyEvent"]
    instant = (t - start) * 1000.0
    assert instant > 8000.0 - 1.0, "the untagged command was written %.0f ms from the start, long before its instant" % instant
    assert instant >= max((tt - start) * 1000.0 for tt, _p in keys)


def test_a_paced_walk_is_unchanged_each_point_leaves_at_its_planned_instant(monkeypatch):
    a, engine, clock = _actions(monkeypatch)
    start = clock.t
    a.glide_to(420.0, 300.0)
    moves = _mouse(engine)
    ats = [p["at"] for _t, p in moves]
    assert len(moves) > 3 and ats[-1] > 0.0 and ats[-1] < EARLY
    for t, p in moves:
        assert (t - start) * 1000.0 == pytest.approx(p["at"], abs=1.0)


@pytest.mark.parametrize("what", ["a click", "a double click", "a key press"])
def test_no_hold_of_the_client_is_taken_between_a_press_and_its_release_when_the_dwell_is_under_EARLY_MS(monkeypatch, what):
    """`hold_until` is the client's hold: a call that does not wait is not one, but a call is what a test of the page watches."""
    held = []
    real = Stroke.hold_until

    def watched(self, at_ms):
        held.append(len(engine.sent))
        return real(self, at_ms)
    monkeypatch.setattr(Stroke, "hold_until", watched)
    if what == "a key press":
        board, engine, clock = _board(monkeypatch)
        board.press("a", dwell_ms=300.0)
        total = 2
    else:
        a, engine, clock = _actions(monkeypatch)
        a._click_at_point(POINT, clicks=2 if what == "a double click" else 1)
        total = 4 if what == "a double click" else 2
    assert len(engine.sent) == total
    assert all(n == total or n == 0 for n in held), "hold_until was called with %s of %d commands written: a hold between a press and its release" % (held, total)
    assert not any(0 < n < total for n in held)
