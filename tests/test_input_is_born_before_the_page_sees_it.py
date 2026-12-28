"""Every key and mouse event carries the latency the session's machine adds
between its birth and the page's handler ([B299]).

Measured on retail Windows Firefox with a real keyboard and mouse: a handler
reads `event.timeStamp`, on the 15.625 ms clock tick, 9 to 11 ms below its
`performance.now()` at the median. Ours were equal, born at their dispatch, and a tracker that keeps only events
from the past dropped 25 keys of 30. The core draws the number per event from
the session seed (`InputLatency`) and the engine takes it from firefox-45.
"""
from __future__ import annotations

import random

import pytest

from invisible_core.juggler._behaviour import InputLatency, PageActs
from invisible_core.juggler._motion import REPORT_PERIOD_MS
from invisible_core.juggler.actions import Actions
from invisible_core.juggler.keyboard import Keyboard
from invisible_core.prefs import _BASELINE

pytestmark = pytest.mark.unit

#: Retail Windows Firefox 159 with real input, performance.now() - event.timeStamp in ms at the 10th, 50th and 90th
#: percentile: the range over keys, buttons, click, wheel and pointerrawupdate (oss-invisible/MouseMoveCoalescing,
#: study/device-cadence, run 51601809454).
RETAIL_AGE_MS = ((2.0, 4.0), (9.0, 11.0), (15.0, 18.0))
#: The clock tick Windows stamps input on, which the engine floors the birth of our events to.
TICK_MS = 15.625
#: Our own dispatch, event born at its delivery: 0 to 1 ms at the median (the same run).
OUR_DISPATCH_MS = (0.0, 1.0)


class _Fake:
    def __init__(self):
        self.sent = []

    def send(self, method, params, **kw):
        self.sent.append((method, dict(params)))
        return {}


def test_one_seed_is_one_machine_and_two_seeds_are_two():
    assert InputLatency.from_seed(7) == InputLatency.from_seed(7)
    assert InputLatency.from_seed(7) != InputLatency.from_seed(8)
    assert InputLatency.from_seed(7).draw(3) == InputLatency.from_seed(7).draw(3)


def test_the_engine_is_given_the_period_the_hand_reports_on():
    assert _BASELINE["zoom.stealth.input.report_period_ms"] == REPORT_PERIOD_MS


def check_an_event_is_as_old_as_on_retail(latency, seed):
    """What a page reads of one session's events against retail: the delivery the client declares, the part of a tick
    the engine floors away, our own dispatch."""
    waits = random.Random(seed)
    draws = [latency.draw(n) for n in range(4000)]
    ages = sorted(d + waits.uniform(0.0, TICK_MS) + waits.uniform(*OUR_DISPATCH_MS) for d in draws)
    for share, (low, high) in zip((0.1, 0.5, 0.9), RETAIL_AGE_MS):
        age = ages[int(share * (len(ages) - 1))]
        assert low <= age <= high, (share, age)
    assert min(draws) > 0.0 and max(draws) <= 30.0  # 0 is no birth for the engine


@pytest.mark.parametrize("seed", [1, 42, 4300, 987654])
def test_with_the_tick_of_the_engine_an_event_is_as_old_as_on_retail(seed):
    check_an_event_is_as_old_as_on_retail(InputLatency.from_seed(seed), seed)


#: The medians of the delivery the client declared while the engine did not floor the birth to the tick: each session
#: drew one between these two, so that the whole age was the delivery.
DELIVERY_MEDIANS_WITHOUT_THE_TICK_MS = (6.0, 11.0)


@pytest.mark.parametrize("median_ms", DELIVERY_MEDIANS_WITHOUT_THE_TICK_MS)
def test_the_age_check_rejects_the_delivery_declared_before_the_engine_floored_the_birth(median_ms):
    """Known-bad: that delivery plus the tick of the engine makes every event older than on retail."""
    old = InputLatency(seed=1, median_ms=median_ms, sigma=0.375)
    with pytest.raises(AssertionError):
        check_an_event_is_as_old_as_on_retail(old, 1)


def test_every_key_event_carries_a_latency_when_the_session_has_one():
    c = _Fake()
    kb = Keyboard(c, "S", acts=PageActs(1), latency=InputLatency.from_seed(42))
    kb.press("a", dwell_ms=0)
    keys = [p for m, p in c.sent if m == "Page.dispatchKeyEvent"]
    assert [p["type"] for p in keys] == ["keydown", "keyup"]
    assert all(0.2 <= p["latency"] <= 30.0 for p in keys), keys
    assert keys[0]["latency"] != keys[1]["latency"]


def test_without_a_latency_no_key_event_carries_one():
    c = _Fake()
    kb = Keyboard(c, "S", acts=PageActs(1))
    kb.press("a", dwell_ms=0)
    assert all("latency" not in p for m, p in c.sent)


def test_every_mouse_event_carries_a_latency_when_humanising_is_on():
    c = _Fake()
    actions = Actions(c, "S", None, None, acts=PageActs(1), session_seed=42)
    actions._mouse_event("mousemove", (10, 20))
    actions._mouse_event("mousedown", (10, 20), button=0, buttons=1,
                         click_count=1)
    mouse = [p for m, p in c.sent if m == "Page.dispatchMouseEvent"]
    assert len(mouse) == 2
    assert all(0.2 <= p["latency"] <= 30.0 for p in mouse), mouse
    # The keyboard of the same page draws from the same machine.
    assert actions.keyboard.latency == actions.input_latency


def test_with_humanising_off_no_mouse_event_carries_one():
    c = _Fake()
    actions = Actions(c, "S", None, None, acts=PageActs(1))
    actions._mouse_event("mousemove", (10, 20))
    assert all("latency" not in p for m, p in c.sent)


def test_every_wheel_event_carries_a_latency_when_humanising_is_on():
    # [B301]: the wheel was born at its dispatch, 0 to 2 ms before the page's
    # handler, where a real wheel is 6 to 14 ms (retail Windows Firefox 151,
    # SendInput) and the keys and moves of firefox-45 are 4 to 22.
    c = _Fake()
    actions = Actions(c, "S", None, None, acts=PageActs(1), session_seed=42)
    actions.wheel(0, 100)
    actions.wheel(0, 100)
    wheel = [p for m, p in c.sent if m == "Page.dispatchWheelEvent"]
    assert len(wheel) == 2
    assert all(0.2 <= p["latency"] <= 30.0 for p in wheel), wheel
    assert wheel[0]["latency"] != wheel[1]["latency"]


def test_with_humanising_off_no_wheel_event_carries_one():
    c = _Fake()
    actions = Actions(c, "S", None, None, acts=PageActs(1))
    actions.wheel(0, 100)
    assert all("latency" not in p for m, p in c.sent)
