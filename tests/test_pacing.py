"""The delivery discipline, driven by a clock that does what the test says.

⛔ WHY THIS FILE EXISTS. These rules used to be a loop inside `_cursor._dispatch`
and were only ever exercised through it. They now live in `_pacing` so the
server's drag can obey them too, and an extraction is exactly the kind of change
that keeps every existing test green while quietly altering a decision. So the
decisions are asserted here directly, against a clock the test owns.

Every test below drives the pacer by hand, which is what the two real drivers do
- one with `await`, one without - so a rule proved here is proved for both.
"""
from __future__ import annotations

import math

import pytest

from invisible_core.juggler._pacing import (
    DONE, EMIT, SLEEP, Ev, Pacer, drive,
)

pytestmark = pytest.mark.unit


class Clock:
    """A clock that only moves when something asks it to.

    ``drift`` is how much LONGER than requested every sleep takes, which is the
    real behaviour this discipline exists for: Windows quantises a short sleep
    to the system tick, so a 12 ms request comes back at 16.7.
    """

    def __init__(self, drift: float = 0.0) -> None:
        self.t = 0.0
        self.drift = drift

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds + self.drift


def run(evs, clock, *, emit_last=True, min_gap_ms=8.0):
    """Walk a pacer to the end, returning what was emitted and when."""
    pacer = Pacer(evs, emit_last=emit_last, min_gap_ms=min_gap_ms)
    out = []
    while True:
        what, arg = pacer.step(clock.now())
        if what == DONE:
            break
        if what == SLEEP:
            clock.sleep(arg)
            continue
        assert what == EMIT
        out.append((arg, clock.now()))
        pacer.emitted(clock.now())
    assert pacer.delivered == len(out)
    return out


def plan(*t_ms):
    return [Ev(t, float(i), float(i)) for i, t in enumerate(t_ms)]


# ── on a machine that keeps up ──────────────────────────────────────────────

def test_a_machine_that_keeps_up_delivers_the_whole_plan():
    evs = plan(0, 20, 40, 60, 80)
    out = run(evs, Clock())
    assert [ev.t_ms for ev, _ in out] == [0, 20, 40, 60, 80]


def test_the_events_arrive_when_the_plan_said_they_would():
    out = run(plan(0, 20, 40), Clock())
    assert [round(at * 1000.0, 3) for _, at in out] == [0.0, 20.0, 40.0]


def test_an_empty_plan_asks_for_nothing():
    assert run([], Clock()) == []
    assert drive([], lambda x, y: None) == 0


# ── on a machine that does not ──────────────────────────────────────────────

def test_a_late_machine_drops_the_overtaken_points_rather_than_sending_them_late():
    """⛔ ASSERTED WITH NO MINIMUM GAP, so that this rule is the only one that
    can do the dropping.

    Its first version left the gap at its real value and stayed green when the
    supersession test was removed: on a late machine the min-gap rule drops the
    same events for its own reason, so the two are indistinguishable unless one
    of them is switched off. A mutation survived and said so.
    """
    out = run(plan(0, 10, 20, 30, 40, 50, 60), Clock(drift=0.025), min_gap_ms=0.0)
    assert len(out) < 7, "nothing was dropped, so the drift did not reach it"
    assert [ev.t_ms for ev, _ in out] == sorted(ev.t_ms for ev, _ in out)


def test_a_late_machine_still_keeps_the_stream_in_order_under_the_real_floor():
    out = run(plan(0, 10, 20, 30, 40, 50, 60), Clock(drift=0.025))
    assert [ev.t_ms for ev, _ in out] == sorted(ev.t_ms for ev, _ in out)


def _steps(out):
    pts = [(ev.x, ev.y) for ev, _ in out]
    return [((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            for (x0, y0), (x1, y1) in zip(pts, pts[1:])]


def test_a_hopelessly_late_machine_slows_the_hand_down_instead_of_teleporting_it():
    """⛔ THE KNOWN-BAD INPUT OF [B214]. Dropping overtaken points had no
    ceiling in SPACE: on a loaded machine nearly every point was overtaken, the
    destination survived, and one event carried 89% of an 820 px journey with
    a timestamp exactly where the plan put it. The plan's timing was honoured
    and the pointer teleported.

    The reach rule: an event may be dropped only while the one after it lies
    within twice the plan's largest step of the last position sent. Past that
    the event goes out LATE, and the plan overruns - which is asserted too,
    because it is the price and a test that hid it would be lying about the
    trade. To watch this fail, make `_droppable` ignore `_reach`.
    """
    evs = [Ev(10.0 * i, float(i), 0.0) for i in range(40)]   # steps of 1 px
    clock = Clock(drift=0.2)                                  # 200 ms late, every time
    out = run(evs, clock, min_gap_ms=0.0)
    assert out[-1][0] is evs[-1]
    assert max(_steps(out)) <= 2.0 + 1e-9, (
        "one event carried %.1f px of a plan whose largest step is 1 px"
        % max(_steps(out)))
    assert len(out) >= 20, "fewer than every other point survived: %d" % len(out)
    assert clock.now() > evs[-1].t_ms / 1000.0, (
        "the plan did not overrun, so nothing was sent late - the reach rule "
        "did not engage and the ceiling above held by accident")


def test_one_overslept_sample_is_still_dropped_and_the_plan_still_ends_on_time():
    """⛔ THE OTHER HALF, so the reach rule cannot be 'never drop'. The timer
    case - one sample overslept by the system tick - merges two steps into one,
    and that is within reach: it is dropped as before and the plan keeps its
    absolute deadlines. To watch this fail, set the reach to the plan's largest
    step instead of twice it: every drop then becomes a late send."""
    # 25 ms late on a 10 ms plan: every sleep overshoots the NEXT deadline
    # too, so every other event is overtaken - the same input as the
    # supersession test above, which must keep dropping.
    evs = [Ev(10.0 * i, float(i), 0.0) for i in range(7)]
    clock = Clock(drift=0.025)
    out = run(evs, clock, min_gap_ms=0.0)
    assert len(out) < 7, "nothing was dropped"
    assert max(_steps(out)) <= 2.0 + 1e-9
    last_planned = evs[-1].t_ms / 1000.0
    assert clock.now() - last_planned <= 0.025 * 2, (
        "the plan overran: %.3f s past its last deadline" % (clock.now() - last_planned))


@pytest.mark.parametrize("after", [[Ev(264, 430, 219)], []], ids=["and on", "and ends"])
def test_a_point_dropped_between_two_on_one_pixel_leaves_one_report(after):
    """A mouse that has not moved by a pixel reports nothing: Firefox on Windows drops such a message. The plan goes away from a
    pixel and comes back to it (the one of seed 4251 to a button); a machine 16 ms late drops the point between, and the pixel
    would reach the page twice in a row. On time, all of them go."""
    evs = [Ev(224, 433, 218), Ev(240, 433, 217), Ev(248, 433, 218)] + after
    assert [(ev.x, ev.y) for ev, _ in run(evs, Clock())] == [(ev.x, ev.y) for ev in evs]
    assert [(ev.x, ev.y) for ev, _ in run(evs, Clock(drift=0.016))] == [(433, 218)] + [(ev.x, ev.y) for ev in after]


def test_the_reach_covers_the_same_time_when_the_plan_is_sampled_more_often():
    """⛔ A ceiling counted in samples shrinks when the samples get closer. At
    the report period, two steps are 16 ms of movement: a machine that wakes
    18 ms late then sends nearly every overtaken point late and the movement
    stretches, 208 ms past a plan of 312. Three steps are the 24 ms the plan
    covered in two before."""
    evs = [Ev(8.0 * i, float(i), 0.0) for i in range(40)]    # steps of 1 px
    clock = Clock(drift=0.018)
    out = run(evs, clock)
    assert max(_steps(out)) <= 3.0 + 1e-9
    late = clock.now() - evs[-1].t_ms / 1000.0
    assert late <= 2 * 0.018, "the plan overran by %.3f s" % late


def test_the_reach_is_measured_from_where_the_pointer_actually_is():
    """The first drops happen before anything has been sent, and the pointer
    is not at the plan's first point: it is at the ORIGIN the driver knows.
    Measured from the first point instead, the first jump is one step longer
    than the rule allows. To watch this fail, ignore `origin`."""
    # Three points already due when the pacer takes its first step - a driver
    # pre-empted before it could start - at 1, 2, 3 px from an origin at 0.
    # A point that has been WAITED for is committed and never dropped, so
    # the origin can only matter for points that are due on arrival.
    evs = [Ev(0.0, 1.0, 0.0), Ev(0.0, 2.0, 0.0), Ev(0.0, 3.0, 0.0),
           Ev(10.0, 4.0, 0.0), Ev(20.0, 5.0, 0.0)]
    with_origin = Pacer(evs, min_gap_ms=0.0, origin=(0.0, 0.0))
    what, first = with_origin.step(0.0)
    assert what == EMIT
    # From the origin, 2 px is within reach (two steps) and 3 px is not: the
    # first point is dropped, the second goes. Measured from the first point
    # instead, 3 px is within reach too and the pointer's first report would
    # be a 3 px jump from where it really is.
    assert (first.x, first.y) == (2.0, 0.0), (
        "the first event sent is %r: measured from the plan's first point, "
        "not from the origin" % ((first.x, first.y),))


def _creeping_under_the_wheel(notches):
    """The pointer creeps a pixel between the notches of the wheel it turns, as the plan of a scroll draws it (`_behaviour`): each notch
    carries the position the plan has reached."""
    evs = [Ev(0.0, 0.0, 0.0)]
    for i in range(notches):
        evs.append(Ev(10.0 * i + 5.0, float(i), 0.0, "wheel", 0.0, 1.0))
        evs.append(Ev(10.0 * i + 10.0, float(i + 1), 0.0))
    return evs


def test_a_wheel_notch_is_not_where_the_pointer_is():
    """⛔ A notch turns the wheel where the pointer is and moves nothing. Counted as a position sent, it let a late machine drop every
    move behind it, each one next to a notch, and the pointer stayed put until one move carried it across the whole path. [F534] To
    watch this fail, let `emitted` take `_ref` from a notch.
    """
    evs = _creeping_under_the_wheel(30)
    out = run(evs, Clock(drift=0.2), min_gap_ms=0.0)
    planned = [ev for ev in evs if not ev.is_wheel]
    moves = [ev for ev, _ in out if not ev.is_wheel]
    assert len(moves) < len(planned), "nothing was dropped, so the reach rule was never asked"
    reach = Pacer(evs)._reach
    far = max(min(math.dist((p.x, p.y), (m.x, m.y)) for m in moves) for p in planned)
    assert far <= reach + 1e-9, "a point of the path lies %.1f px from any move sent, the reach is %.1f" % (far, reach)


def test_no_move_beyond_the_reach_while_the_wheel_turns():
    """⛔ A move may be skipped only while the next MOVE lies within reach: a notch between the two carries no part of the path.
    Measured to the notch instead, the move that went out after it could be one step longer than the reach. To watch this fail, let
    `_droppable` compare with the event after it, whatever it is.
    """
    evs = _creeping_under_the_wheel(30)
    out = run(evs, Clock(drift=0.2), min_gap_ms=0.0)
    moves = [(ev, at) for ev, at in out if not ev.is_wheel]
    assert len(moves) < 31, "nothing was dropped, so the reach rule was never asked"
    reach = Pacer(evs)._reach
    assert max(_steps(moves)) <= reach + 1e-9, "one move carried %.1f px, the reach is %.1f" % (max(_steps(moves)), reach)


def test_the_destination_is_never_dropped():
    """⛔ A movement that stops short of where it was asked to go is a worse
    defect than one sample fewer - and on an element-targeted action it is the
    difference between clicking the thing and clicking past it."""
    evs = plan(0, 10, 20, 30, 40)
    out = run(evs, Clock(drift=0.5))
    assert out[-1][0] is evs[-1]


def test_lateness_does_not_accumulate_because_the_deadlines_are_absolute():
    """⛔ THE KNOWN-BAD INPUT FOR THE DEADLINE RULE. To watch it fail, make the
    deadline relative - `t0 = now` at the top of each step instead of once -
    and every overslept event then pushes the next one out by the same amount,
    so a plan of 10 events lands minutes from where it was drawn."""
    clock = Clock(drift=0.004)
    out = run(plan(0, 50, 100, 150, 200), clock)
    last_planned = out[-1][0].t_ms / 1000.0
    # One drift at the end is the cost of the last sleep; a per-event pile-up
    # would be five of them.
    assert clock.now() - last_planned <= 0.0045 * 2


def test_a_wait_that_comes_back_a_fraction_late_costs_no_report():
    """The points of a movement are one report apart, which is the floor: a wait that comes back late leaves the next point
    that much short of the floor, and it goes all the same instead of being held back or dropped."""
    class Jitter(Clock):
        waits = 0

        def sleep(self, seconds: float) -> None:
            self.waits += 1
            self.t += seconds + (0.0002, 0.0006)[self.waits % 2]

    evs = [Ev(8.0 * i, float(i), 0.0) for i in range(40)]
    out = run(evs, Jitter())
    assert len(out) == len(evs), "%d of %d reports went out" % (len(out), len(evs))
    times = [at for _, at in out]
    assert min(b - a for a, b in zip(times, times[1:])) >= 0.007
    assert times[-1] - evs[-1].t_ms / 1000.0 <= 0.0006 + 1e-9, "the lateness accumulated"


def test_two_events_are_never_sent_at_one_instant():
    """That is an event rate no device reports, and it is as visible as being
    late was. The plan below asks for a rate no machine can serve."""
    out = run(plan(0, 1, 2, 3, 4, 5, 6, 40), Clock(drift=0.012))
    times = [at for _, at in out]
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert all(g >= 0.008 - 1e-9 for g in gaps), gaps


def test_waiting_for_an_instant_commits_to_it():
    """⛔ THE KNOWN-BAD INPUT OF THE EXTRACTION ITSELF, and the one a careless
    split loses. Having slept until an event's deadline, the pacer must not then
    decide that event has been overtaken: the wait has already been paid, and
    dropping it now spends the time and sends nothing.

    To watch it fail, delete the `self._phase = self._GAP` assignment before the
    SLEEP return in the deadline branch, so the next step re-runs the
    supersession test on an event it has already waited for.
    """
    # The sleep overshoots past the NEXT event's deadline, so on re-entry a
    # phase-less pacer would find this one superseded and drop it.
    clock = Clock(drift=0.030)
    out = run(plan(10, 12, 400), clock)
    assert out[0][0].t_ms == 10, (
        "the event we waited for was then dropped as superseded: %r"
        % [ev.t_ms for ev, _ in out])


# ── what is never droppable ─────────────────────────────────────────────────

def test_a_wheel_notch_survives_a_machine_that_drops_everything_else():
    """It carries a delta nobody else will send: drop it and the page is
    scrolled to the wrong place, not merely scrolled less smoothly."""
    evs = [Ev(0, 0, 0), Ev(5, 1, 1), Ev(6, 0, 0, "wheel", 0.0, -120.0),
           Ev(7, 2, 2), Ev(200, 3, 3)]
    out = run(evs, Clock(drift=0.05))
    assert any(ev.is_wheel for ev, _ in out)


def test_a_notch_nobody_can_carry_is_reported_dropped_and_does_not_space_the_next():
    """A driver with no wheel emitter must not leave the pacer believing an
    event went out at that instant."""
    evs = [Ev(0, 0, 0, "wheel", 0.0, -120.0), Ev(1, 1.0, 1.0)]
    pacer = Pacer(evs, min_gap_ms=8.0)
    clock = Clock()
    what, arg = pacer.step(clock.now())
    while what == SLEEP:
        clock.sleep(arg)
        what, arg = pacer.step(clock.now())
    assert arg.is_wheel
    pacer.dropped()
    moved = []
    while True:
        what, arg = pacer.step(clock.now())
        if what == DONE:
            break
        if what == SLEEP:
            clock.sleep(arg)
            continue
        moved.append(arg)
        pacer.emitted(clock.now())
    assert [ev.x for ev in moved] == [1.0], (
        "the move was spaced away from an event that never went out")
    assert pacer.delivered == 1


def test_the_last_event_can_be_withheld_on_request():
    """`emit_last=False` is how an approach stops one sample short and lets the
    action itself place the final event on the point it computed."""
    out = run(plan(0, 20, 40), Clock(), emit_last=False)
    assert [ev.t_ms for ev, _ in out] == [0, 20]


# ── the synchronous driver ──────────────────────────────────────────────────

def test_the_synchronous_driver_obeys_the_same_rules(monkeypatch):
    """It is the server's, and it has to be the pacer's decisions it carries
    out, not its own."""
    clock = Clock()

    sent = []
    delivered = drive(plan(0, 20, 40, 60), lambda x, y: sent.append((x, y)),
                      now=clock.now, sleep=clock.sleep)
    assert delivered == len(sent) == 4
    assert round(clock.now() * 1000.0, 3) == 60.0


def test_the_synchronous_driver_drops_what_the_pacer_drops():
    clock = Clock(drift=0.025)
    sent = []
    delivered = drive(plan(0, 10, 20, 30, 40, 50, 60),
                      lambda x, y: sent.append((x, y)),
                      now=clock.now, sleep=clock.sleep)
    assert delivered == len(sent) < 7
