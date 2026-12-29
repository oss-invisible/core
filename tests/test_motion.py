"""Statistical tests for the cursor motion planner.

Everything here runs offline, on the trajectory function itself, with plain
arithmetic - no browser, no network, no filesystem. That is the whole point of
having the generator in Python: its statistics can be asserted in CI.

The file also carries a faithful copy of the *legacy in-engine* generator (the
one that lives in the browser and expands a single mousemove into a Bezier path
of its own). It is here for one reason: a gate that has only ever printed PASS
is not a gate.

TWO CONVENTIONS THIS FILE ENFORCES STRUCTURALLY
-----------------------------------------------
**One assertion, used twice.** Every check that a known-bad generator can be
*fed* is factored into a named ``check_*`` function, and that same function is
called both by the forward test and by a ``..._rejects_...`` test that requires
it to raise. Writing the assertion once for each arm is how the two arms drift
apart and how a check quietly stops discriminating.

**A rate that must not be exactly zero is asserted as a BAND, and the band is
proved at both ends.** "This never happens" is itself a signature. A generator
whose paths backtrack in 0.000% of cases, or repeat a device pixel in 0.000% of
cases, is exactly as recognisable as one that always drifts +0.5 px: both are an
exact invariant shared by every install. So those checks assert a plausible
interval and have TWO known-bad arms - one that never does the thing, one that
does it far too much.

WHICH CHECKS DISCRIMINATE, AND AGAINST WHAT
-------------------------------------------
There are two known-bad generators in play and they are not the same thing. The
LEGACY one is the in-engine expander transcribed below. The PREVIOUS one is the
revision of ``_motion`` before the first of these tests - the state an
independent verification measured, which had fixed the legacy's drift and
introduced its own defects. Where a check only rejects one of the two, this
table says which.

A third one is ONE STROKE: the revision before the reach and its corrections
(2026-12), a single bell of speed along a curve that lands on the target. The
bands it is outside of are set on people, with the functions of this file
(SapiMouse: 120 people, 23,000 movements).

    assert_zero_mean                  legacy jitter is drawn with mu = 1, so
                                      its mean residual is ~ +0.50 px
    check_both_axes_carry_noise       legacy jitters y only; sd(x) is exactly 0.
                                      Rejects PREVIOUS on axis-ALIGNED
                                      movements, where its travel-normal tremor
                                      left sd(x) at exactly 0 - and passes it on
                                      a diagonal, correctly, because there the
                                      tremor did reach both axes. The check is
                                      run on all three orientations for exactly
                                      that reason.
    check_tremor_is_two_dimensional   legacy displacements are all parallel to
                                      one screen axis, so the cloud has one
                                      eigenvalue. Rejects PREVIOUS on every
                                      orientation: sd(along)/sd(across) was
                                      7.1e-14.
    check_prediction_error_is_a_hand_s
                                      BOTH ends, on the whole pixels a page is
                                      sent at 60 Hz: a perfectly smooth movement
                                      is predicted too well (rounding alone) and
                                      one with 3 px of white noise too badly
    check_every_waypoint_is_displaced rejects PREVIOUS, which displaced a random
                                      SUBSET and so left 36% of the interior
                                      waypoints sitting exactly on the analytic
                                      curve.
    check_peak_distribution           legacy's median peak sits at ~2% of the
                                      movement; also rejects a peak position
                                      that is the same number every time. Does
                                      NOT reject PREVIOUS: its profile was
                                      already bell-shaped and already per
                                      movement. This check guards that, it did
                                      not repair it. Rejects ONE STROKE, whose
                                      peak is at 0.44 (people: 0.31)
    check_detour_is_a_hand_s          BOTH ends: legacy travels ~4.3x the
                                      straight-line distance on a sub-50 px move,
                                      and ONE STROKE 1.01x, a ruler
    check_width_is_a_hand_s           BOTH ends: ONE STROKE goes 3 px off the
                                      straight line on 300 px, where people go
                                      29, and legacy 40 px off it on 20
    check_the_reach_does_not_stretch  ONE STROKE has the same share of the way
                                      left at half time at every distance
    check_the_bow_does_not_tell_the_landing
                                      rejects one angle for the bow and for the
                                      miss, with which a path opens like a
                                      trumpet. Does NOT reject ONE STROKE (0.78)
    check_the_tremor_remembers_itself rejects independent draws, which every
                                      revision before 2026-12 had
    check_a_held_button_steadies_the_hand
                                      rejects one width for moves and drags
    check_a_nudge_is_short            rejects a start-up time that a nudge pays
                                      in full
    check_duration_grows_with_distance
                                      legacy takes 1003 ms for 25 px and
                                      1003 ms for 1200 px
    check_backtrack_rate              a strictly monotone planner - which
                                      PREVIOUS was, 0.000000 on every one of
                                      12000 paths
    check_backtracking_is_a_hand_s    BOTH ends, on every length, read as a page
                                      reads a movement: the monotone planner,
                                      ONE STROKE and legacy on one side, and a
                                      pointer that dithers all the way
    check_no_repeated_pixel           the legacy generator (8% of events, and a
                                      3+ run on EVERY movement); a mouse reports
                                      a change
    check_a_hand_spreads_its_shapes   a bow that is the same share of the travel
                                      at every length
    check_two_seeds_are_not_one_hand  every seed handed the same style

Two checks do NOT discriminate against either generator, and naming them is the
point of this list:

  * the implied-speed envelope. Legacy's median mean-speed is ~495 px/s and its
    maximum ~1270 px/s - both comfortably inside a human envelope. It passes.
    That check is a plausibility floor and ceiling, not a discriminator, and it
    has no known-bad arm.
  * the velocity-profile spread. Measured as an arc-length profile, the legacy
    generator varies a great deal (interior sd 0.03-0.14) because its control
    knots are random, so it passes that check too. What is actually frozen in
    the legacy generator is its time MAP, and that is a different quantity;
    ``test_legacy_velocity_profile_is_effectively_frozen`` pins the time map
    directly and is the known-bad evidence for this property.

Everything else here is structural - endpoints exact, provable bounding box,
step-count envelope, module purity, seed reproducibility, style ranges. The
legacy generator has no seed, no style and no per-session anything, so there is
nothing to feed those; they are absent from the list above and claim no
known-bad arm.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import functools
import math
import random
from pathlib import Path

import invisible_core.juggler._motion as _motion_module
from invisible_core.seedmix import fnv1a

import pytest

from invisible_core.juggler._motion import (
    MAX_DURATION_MS,
    MAX_STEPS,
    MIN_DURATION_MS,
    STOP_SHORTEST_MS,
    CursorMotion,
    MotionStyle,
    Waypoint,
    _plan,
    style_for_seed,
    total_ms,
)

pytestmark = pytest.mark.unit


# ════════════════════════════════════════════════════════════════════
# helpers
# ════════════════════════════════════════════════════════════════════


def _mean(vals) -> float:
    vals = list(vals)
    return sum(vals) / len(vals) if vals else 0.0


def _sd(vals) -> float:
    vals = list(vals)
    if len(vals) < 2:
        return 0.0
    m = _mean(vals)
    return math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))


def _pct(vals, q: float) -> float:
    s = sorted(vals)
    assert s
    return s[min(len(s) - 1, int(q * len(s)))]


def _mean_se(vals: list[float]) -> tuple[float, float]:
    """Sample mean and standard error of the mean."""
    n = len(vals)
    assert n > 1
    return _mean(vals), _sd(vals) / math.sqrt(n)


def _corr(a: list[float], b: list[float]) -> float:
    sa, sb = _sd(a), _sd(b)
    if sa <= 1e-12 or sb <= 1e-12:
        # One of the two directions carries no spread at all: the cloud is a
        # line, which is the most rank-1 a cloud can be.
        return 1.0
    cov = _mean(x * y for x, y in zip(a, b)) - _mean(a) * _mean(b)
    return cov / (sa * sb)


# ════════════════════════════════════════════════════════════════════
# the checks, as functions
# ════════════════════════════════════════════════════════════════════
#
# Each of these is the ONE definition of a property. The forward test calls it
# on our generator's output; the matching known-bad test calls the very same
# function on the legacy generator's output inside ``pytest.raises``. Writing
# the assertion twice - once for each arm - is how the two arms drift apart and
# how a check quietly stops discriminating, so it is written once.


def assert_zero_mean(vals: list[float], tol: float, label: str) -> None:
    """The noise must be centred on zero.

    Two conditions, both must hold:
      * |mean| below an absolute tolerance in pixels (``tol``), and
      * |mean| below 5 standard errors, so the test tightens automatically as
        the sample grows instead of going quiet.
    """
    m, se = _mean_se(vals)
    assert abs(m) < tol, f"{label}: mean {m:+.4f} px exceeds tolerance {tol} px (n={len(vals)})"
    assert abs(m) < 5.0 * se, (
        f"{label}: mean {m:+.4f} px is {abs(m) / se:.1f} standard errors from zero (n={len(vals)})"
    )


def assert_in_band(value: float, lo: float, hi: float, label: str) -> None:
    """A rate that must be neither exactly zero nor implausibly large.

    Both ends are load-bearing. Below ``lo`` the behaviour never happens, which
    is an exact invariant a detector can key on; above ``hi`` it happens so
    often that the pointer stops reading as a hand.
    """
    assert lo <= value <= hi, f"{label}: {value:.6f} outside the plausible band [{lo}, {hi}]"


AXIS_NOISE_SD_MIN = 0.05


def check_both_axes_carry_noise(dx: list[float], dy: list[float]) -> None:
    """Noise confined to one screen axis leaves the other on an exact curve.

    A path whose x is analytic can have its control polygon solved from a
    handful of samples, so "there is noise" is not enough: it has to reach both
    screen axes. Note this is fed axis-ALIGNED movements too. A tremor applied
    along the travel normal passes on a diagonal and fails on a horizontal one,
    because there the normal *is* the y axis - the legacy break, restricted.
    """
    assert _sd(dx) > AXIS_NOISE_SD_MIN, f"x carries no noise at all (sd={_sd(dx):.6f})"
    assert _sd(dy) > AXIS_NOISE_SD_MIN, f"y carries no noise at all (sd={_sd(dy):.6f})"
    assert len({round(v, 12) for v in dx}) > 200, "x takes almost no distinct values"
    assert len({round(v, 12) for v in dy}) > 200, "y takes almost no distinct values"
    assert_zero_mean(dx, 0.05, "x noise")
    assert_zero_mean(dy, 0.05, "y noise")


def check_tremor_is_two_dimensional(movements: list[list[tuple[float, float]]]) -> None:
    """The displacement cloud of one movement must be an ellipse, not a line.

    ``movements`` is one list of ``(along, across)`` displacement pairs per
    movement, in travel coordinates. Noise injected on a single direction makes
    every displacement in a movement parallel to one vector: the covariance has
    one non-negligible eigenvalue. Two ways that shows up, and both are checked
    because they catch different bugs -

      * the spread ratio collapses (a tremor applied only across the travel has
        sd(along) = 0, so the ratio is floating-point dust), and
      * the correlation goes to 1 (a tremor applied along one fixed SCREEN axis
        has spread on both travel components, but they are the same number
        twice, scaled).
    """
    ratios: list[float] = []
    corrs: list[float] = []
    for res in movements:
        if len(res) < 10:
            continue
        along = [p[0] for p in res]
        across = [p[1] for p in res]
        sa, sc = _sd(along), _sd(across)
        ratios.append(sa / sc if sc > 1e-12 else 0.0)
        corrs.append(abs(_corr(along, across)))
    assert len(ratios) > 50, f"sample too small: {len(ratios)} movements"
    assert 0.20 < _pct(ratios, 0.5) < 2.5, f"median sd(along)/sd(across) = {_pct(ratios, 0.5):.4e}"
    assert _pct(ratios, 0.05) > 0.15, f"p05 of the spread ratio {_pct(ratios, 0.05):.4e}"
    assert _pct(ratios, 0.95) < 3.0, f"p95 of the spread ratio {_pct(ratios, 0.95):.4e}"
    assert _sd(ratios) > 0.05, "the anisotropy is one fixed constant"
    assert _pct(corrs, 0.5) < 0.35, f"median |corr(along, across)| = {_pct(corrs, 0.5):.4f}"
    assert _pct(corrs, 0.95) < 0.80, f"p95 |corr(along, across)| = {_pct(corrs, 0.95):.4f}"


# SapiMouse: the 104 participants whose reports come 15 to 19 ms apart (60 Hz; 41 of them have enough vertical ones),
# their movements of 400 to 900 px within 15 degrees of the horizontal, within 15 of the vertical and between 15 and 45:
# the 10th and the 90th percentile over participants of the median |centred cubic prediction error| of each
# participant's reports, on the whole pixels a page is sent.
PREDICTION_ERROR_OF_PEOPLE_PX = {
    "horizontal": {"x": (0.833, 1.872), "y": (0.458, 0.846)},
    "vertical": {"x": (0.500, 1.178), "y": (0.638, 1.506)},
    "diagonal": {"x": (0.771, 1.618), "y": (0.583, 1.034)},
}


def check_prediction_error_is_a_hand_s(direction: str, medians_by_axis: dict[str, list[float]]) -> None:
    """A cubic through four reports recovers the fifth as badly as with a person's, no better and no worse.

    ``medians_by_axis`` maps "x" / "y" to one median |predicted - observed| in px per hand. Checked per AXIS and not
    pooled: a tremor applied along the travel normal leaves the *other* screen axis smooth whenever the movement is
    axis-aligned, and pooling the two axes hides that behind the noisy one.
    """
    for axis, medians in medians_by_axis.items():
        low, high = PREDICTION_ERROR_OF_PEOPLE_PX[direction][axis]
        median = _pct(medians, 0.5)
        assert low <= median, f"{direction} {axis}: the median hand is predicted within {median:.3f} px, people {low}"
        assert median <= high, f"{direction} {axis}: the median hand is predicted within {median:.3f} px, people {high}"


PREDICTION_ERROR_MIN_PX = 0.05


def check_not_predictable(errors_by_axis: dict[str, list[float]]) -> None:
    """A cubic through four waypoints must not recover the fifth.

    ``errors_by_axis`` maps "x" / "y" to |predicted - observed| in px, one entry
    per predictable point. Checked per AXIS and not pooled, which is the whole
    point: a tremor applied along the travel normal leaves the *other* screen
    axis analytic whenever the movement is axis-aligned, and pooling the two
    axes hides that behind the noisy one. Measured on the previous generator,
    a horizontal movement gave a median x error of 0.025 px against 0.265 px on
    y - the pooled median stayed comfortably above any threshold that the x
    figure alone would have failed.
    """
    for axis, errors in errors_by_axis.items():
        assert len(errors) > 200, f"{axis}: sample too small ({len(errors)})"
        median = _pct(errors, 0.5)
        assert median > PREDICTION_ERROR_MIN_PX, (
            f"{axis}: median prediction error {median:.3e} px - that axis is a formula"
        )
        precise = sum(1 for v in errors if v < 1e-6) / len(errors)
        assert precise < 0.01, (
            f"{axis}: {precise:.1%} of points predicted to floating-point precision"
        )


def check_every_waypoint_is_displaced(clean: int, total: int) -> None:
    """Displacing a random SUBSET is the same break in a slower form.

    If only a fraction p of the waypoints are moved then 1-p of the emitted
    points lie exactly on the analytic curve. Four of those solve it, and every
    other clean point then confirms the solution for free - the displaced ones
    can simply be discarded as outliers.
    """
    assert total > 2_000, f"sample too small: {total}"
    assert clean == 0, f"{clean} of {total} interior waypoints carry exactly zero noise"


def check_peak_distribution(peaks: list[float], per_session: list[float]) -> None:
    """Where the speed peaks: the whole distribution, not just its centre.

    A hand accelerates and then decelerates; it does not start at full speed. A
    profile whose maximum is the first step implies infinite initial
    acceleration, which is what an ease-out easing does. But a generator that
    peaks at exactly 0.44 every single time is a constant with extra steps, so
    the spread is asserted too - within a session and between sessions.

    The peak belongs to the reach, and the corrections come after it, so it is in
    the first half: 0.31 of the movement in people, 4.6% of them before 0.10. One
    stroke over the whole movement has it at 0.44.
    """
    assert len(peaks) > 200, f"sample too small: {len(peaks)}"
    median = _pct(peaks, 0.5)
    assert 0.25 < median < 0.65, f"median peak-speed position {median:.3f}"
    early = sum(1 for p in peaks if p < 0.10) / len(peaks)
    assert early < 0.05, f"{early:.1%} of movements peak in the first 10%"
    late = sum(1 for p in peaks if p > 0.90) / len(peaks)
    assert late < 0.05, f"{late:.1%} of movements peak in the last 10%"
    assert _sd(peaks) > 0.03, f"peak position sd {_sd(peaks):.4f} - effectively fixed"
    assert _pct(peaks, 0.95) - _pct(peaks, 0.05) > 0.10, "the peak position has no spread"
    assert _sd(per_session) > 0.015, (
        f"per-session mean peak sd {_sd(per_session):.4f} - the profile is not per-seed"
    )


# The way of a movement over the straight line between its ends, as a page reads it (the last point of each 60 Hz
# frame), for the people of SapiMouse (movements that end on a press), by length: 8-50, 50-400 and 400-1200 px.
# DETOUR_MEDIANS: over every movement, the 90th in a hundred of the medians of the people.
# DETOUR_AIMED_BANDS: over the aimed movements (WANDER), which is what every movement of the client is, the 5th and the
# 95th in a hundred of the medians of the people with 10 movements or more in the length, on one half of them; the other
# half gives 1.006-1.032, 1.021-1.136 and 1.031-1.112. Study: MouseMoveCoalescing 7eec8ce,
# scripts/pointer_shape/hands_people.py.
DETOUR_MEDIANS = {"short": 6.143, "mid": 1.700, "long": 1.159}
DETOUR_AIMED_BANDS = {"short": (1.006, 1.045), "mid": (1.027, 1.131), "long": (1.031, 1.097)}
# The longest way: the 99th in a hundred of their movements is 82.7, 12.74 and 3.0 times the line in the three
# lengths, people wandering before they aim; the strictest of the three holds for every length.
DETOUR_MAX = 3.0


def check_detour_is_a_hand_s(buckets: dict[str, list[float]]) -> None:
    """Nobody travels several times the distance in order to move a little, and nobody draws with a ruler.

    Padding measured in fixed pixels does the first on short movements; a bow and
    a miss measured as fractions of the travel do not. A stroke that lands on its
    target does the second.
    """
    for name, vals in buckets.items():
        assert vals, f"{name} bucket is empty - the check would pass vacuously"
        worst = max(vals)
        assert worst < DETOUR_MAX, f"{name}: detour {worst:.2f}x the straight line"
        median = _pct(vals, 0.5)
        assert median <= DETOUR_MEDIANS[name], f"{name} bucket median detour {median:.3f}"
        aimed = [v for v in vals if v < WANDER]
        assert aimed, f"{name} bucket has no aimed movement"
        assert_in_band(_pct(aimed, 0.5), *DETOUR_AIMED_BANDS[name], label=f"{name} bucket median detour, aimed")


# A movement wanders when its way is this many times its straight distance or more: it starts, turns and comes back
# near, so its length says little about it. What people's movements measure below is measured on the others.
WANDER = 1.34


# How far from the straight line between its ends a movement goes, px, by its
# length: 8 of 10 movements of 120 people are between these two (SapiMouse; the
# ones that wander (WANDER) are left out).
WIDTH_BANDS = {
    (12, 25): (0.7, 2.6),
    (50, 100): (2.2, 14.0),
    (200, 400): (15.0, 65.0),
    (800, 1200): (39.0, 150.0),
}


def check_width_is_a_hand_s(widths: dict[tuple[int, int], list[float]]) -> None:
    """The typical movement of every length is as wide as people's.

    A share of the way, on every length: a fixed amount of pixels is several
    times the distance on a nudge, and a stroke that lands on its target is a
    ruler on a sweep.
    """
    assert set(widths) == set(WIDTH_BANDS)
    for band, vals in widths.items():
        assert len(vals) >= 200, f"sample too small: {len(vals)}"
        assert_in_band(_pct(vals, 0.5), *WIDTH_BANDS[band], label="median width on %d-%d px" % band)


def check_the_reach_does_not_stretch(left: dict[tuple[int, int], list[float]]) -> None:
    """The longer the way, the smaller the part of it left at half of the time.

    A reach lasts about as long at every distance, and what a longer movement
    adds is corrections: people have 46% of the way left on 50-100 px and 14% on
    800-1200. One stroke stretched over the movement leaves the same share on both.
    """
    near, far = _pct(left[50, 100], 0.5), _pct(left[800, 1200], 0.5)
    assert_in_band(far, 0.04, 0.25, label="share of a long way left at half of the time")
    assert near > 1.8 * far, f"left at half of the time: {near:.3f} of a short way, {far:.3f} of a long one"


def check_the_bow_does_not_tell_the_landing(same: list[bool]) -> None:
    """``same`` says of each movement if at 90% of the way it is on the side it was on at half of it.

    People: 0.77 and 0.78 of the movements of 200 to 1200 px (SapiMouse, and
    33,000 movements of 10 other people, Balabit). More is a path that opens like
    a trumpet; 0.5 would be an end that knows nothing of the way there.
    """
    assert len(same) >= 1_000, f"sample too small: {len(same)}"
    assert_in_band(_mean(same), 0.66, 0.82, label="movements that end on the side they bowed to")


def check_the_tremor_remembers_itself(per_session: list[float]) -> None:
    """Where the hand is at one event decides where it can be at the next one, 10 ms later.

    ``per_session`` is the correlation of the tremor of two consecutive events,
    one number per seed. Independent draws give 0, a pointer that zigzags at the
    rate of its events; 1 would be a drift. How long it remembers is the seed's.
    """
    assert min(per_session) > 0.25, f"a tremor that forgets: {min(per_session):.3f}"
    assert max(per_session) < 0.97, f"a tremor that drifts: {max(per_session):.3f}"
    assert _sd(per_session) > 0.03, "every session has the same tremor"


def check_a_held_button_steadies_the_hand(shares: list[float]) -> None:
    """``shares`` is, for each seed, how wide its drags are over how wide its moves are.

    People: 0.59 at the median, half of them between 0.45 and 0.69 (120 people,
    3,800 drags against 15,500 moves of the same lengths).
    """
    assert_in_band(_pct(shares, 0.5), 0.45, 0.69, label="width of a drag over that of a move")
    assert max(shares) < 0.95, f"a hand as wide with the button down: {max(shares):.2f}"
    assert _sd(shares) > 0.05, "every session is steadied by the same share"


def check_a_nudge_is_short(durations: list[float]) -> None:
    """``durations`` are of movements of 10 px. People take 88 ms for 6 px and 130 for 14."""
    assert len(durations) >= 200, f"sample too small: {len(durations)}"
    assert_in_band(_pct(durations, 0.5), 65.0, 155.0, label="median duration of a nudge, ms")


def check_duration_grows_with_distance(means: list[float]) -> None:
    """Fitts, not a constant second.

    ``means`` is the mean duration at increasing distances. A constant makes
    implied speed scale with distance, which is backwards.
    """
    assert all(a < b for a, b in zip(means, means[1:])), means
    assert means[-1] > 1.8 * means[0], means


# Backtracking must be neither exactly zero nor large; two consecutive events on
# one pixel do not happen. Numbers and sources in the module docstring of ``_motion``.
#
#   backtracking: the share of the steps of a movement that take the pointer
#     away from its end. The end of a movement is short corrections, and a part
#     of each goes back. By length, read on both sides as a page reads a
#     movement (the last point of each 60 Hz frame), and without the movements
#     that wander (WANDER): a movement of the client is always aimed. SapiMouse,
#     120 people, those with 5 movements or more in a length: the p10 of the
#     share of their movements that are aimed bounds ours from below (a pointer
#     that dithers only makes movements that wander), and the p10 and p90 of
#     the means of the people bound our mean. The p90 of the p95 of each person
#     with 20 movements or more bounds our p95; under 200 px one length has too
#     few such people, so the three short lengths share the value of 20-200 px.
#     A previous version of our own planner measured exactly 0.000000 on all
#     12000 paths of a 300-seed sweep, because monotone progress was imposed by
#     construction.
#   duplicates: SapiMouse, 120 people: 2.9% of the pairs of consecutive Move
#     events less than 100 ms apart share a position over the whole set, the
#     median and the upper quartile of the people are 0.
BACKTRACK_BY_LENGTH = {
    # length in px: (share aimed at least, mean at least, mean at most, p95 at most)
    (20, 50): (0.32, 0.000, 0.036, 0.298),
    (50, 100): (0.10, 0.000, 0.071, 0.298),
    (100, 200): (0.19, 0.017, 0.136, 0.298),
    (200, 400): (0.39, 0.050, 0.143, 0.460),
    (400, 700): (0.62, 0.068, 0.167, 0.491),
    (700, 1000): (0.80, 0.072, 0.179, 0.492),
}


def check_backtrack_rate(fractions: list[float], per_session: list[float]) -> None:
    """Movements that go back at all, and each session in its own way."""
    assert len(fractions) > 1_000, f"sample too small: {len(fractions)}"
    share = sum(1 for b in fractions if b > 0) / len(fractions)
    assert_in_band(share, 0.45, 0.75, label="share of paths that backtrack at all")
    # No session may be the one that never does it: "this install never
    # overshoots" is a per-install invariant, which is the thing being fixed.
    assert min(per_session) > 0.0, "some session never backtracks on any movement"
    assert _sd(per_session) > 0.002, "the backtracking rate is not a per-session property"


def check_backtracking_is_a_hand_s(by_length: dict[tuple[int, int], list[float | None]]) -> None:
    """On every length, as many movements are aimed and as much of them goes back as of people's."""
    assert set(by_length) == set(BACKTRACK_BY_LENGTH)
    for length, moves in by_length.items():
        aimed, low, high, p95 = BACKTRACK_BY_LENGTH[length]
        assert len(moves) >= 500, f"sample too small on {length[0]}-{length[1]} px: {len(moves)}"
        vals = [v for v in moves if v is not None]
        assert len(vals) >= aimed * len(moves), (
            f"{len(vals)} of {len(moves)} movements are aimed on {length[0]}-{length[1]} px - the pointer wanders"
        )
        assert_in_band(_mean(vals), low, high, label=f"mean backtracking on {length[0]}-{length[1]} px")
        assert _pct(vals, 0.95) <= p95, (
            f"p95 backtracking {_pct(vals, 0.95):.4f} on {length[0]}-{length[1]} px - the pointer dithers"
        )


def check_no_repeated_pixel(fractions: list[float]) -> None:
    """No event reports the pixel of the one before it."""
    assert len(fractions) > 1_000, f"sample too small: {len(fractions)}"
    assert max(fractions) == 0.0, f"a path repeats a pixel on {max(fractions):.4f} of its events"


# How much one hand's shapes differ from one another, and two hands' from each other, in people: aimed movements
# (WANDER) of one length (within 20%) towards one quarter of the circle (half at 100 and 800 px, any at 50), turned so
# that the start to the end is the x axis and taken at fixed shares of the way. A draw takes 16 people and 3 movements
# of each; "within" is the mean distance between two movements of one person, "ratio" the mean distance between two
# people over it. Each band is the 5th to the 95th percentile of the draws of one half of the people of SapiMouse.
# Study: MouseMoveCoalescing 7eec8ce, scripts/pointer_shape/shape_bands.py.
SECTORS_BY_LENGTH = {50: 1, 100: 2, 200: 4, 400: 4, 600: 4, 800: 2}
#: The other half: .053-.070, .075-.101, .090-.120, .085-.117, .076-.109, .072-.101.
WITHIN_BANDS = {50: (0.043, 0.060), 100: (0.077, 0.095), 200: (0.090, 0.119), 400: (0.087, 0.122),
                600: (0.080, 0.113), 800: (0.073, 0.105)}
#: The other half: 0.926-1.227 and 0.955-1.184. At 50 px the two halves do not agree (1.044-1.251 against
#: 0.940-1.042), so the ratio says nothing there.
RATIO_BANDS = {200: (0.937, 1.145), 600: (0.954, 1.175)}
#: Two installs are never more alike than two people: the low end of the 95% interval of the ratio over every person
#: with all their movements, at 600 px (1.048, 1.031..1.068; the other half 1.052, 1.035..1.068). Hands of one style
#: give 1.
TWO_HANDS_FLOOR = 1.03


def check_a_hand_spreads_its_shapes(within: float, dist: float) -> None:
    assert_in_band(within, *WITHIN_BANDS[dist], label=f"distance between two shapes of one hand at {dist:.0f} px")


def check_two_hands_differ_as_people_do(ratio: float, dist: float) -> None:
    assert_in_band(ratio, *RATIO_BANDS[dist], label=f"two hands over one hand at {dist:.0f} px")


def check_two_seeds_are_not_one_hand(ratio: float, dist: float) -> None:
    assert ratio >= TWO_HANDS_FLOOR, (
        f"at {dist:.0f} px two seeds differ only {ratio:.3f}x what two movements of one seed differ"
    )


# ════════════════════════════════════════════════════════════════════
# measurement helpers
# ════════════════════════════════════════════════════════════════════


def _endpoints(rng: random.Random, w: int = 1280, h: int = 720):
    return (
        rng.uniform(0, w),
        rng.uniform(0, h),
        rng.uniform(0, w),
        rng.uniform(0, h),
    )


def _radial(rng: random.Random, dist: float, w: int = 1280, h: int = 720):
    """A movement of a chosen length in a random direction."""
    x0, y0 = rng.uniform(0, w), rng.uniform(0, h)
    a = rng.uniform(0, 2 * math.pi)
    return x0, y0, x0 + math.cos(a) * dist, y0 + math.sin(a) * dist


def _axis(x0, y0, x1, y1):
    d = math.hypot(x1 - x0, y1 - y0)
    ux, uy = (x1 - x0) / d, (y1 - y0) / d
    return ux, uy, -uy, ux


def _cumulative_length(path: list[Waypoint]) -> list[float]:
    cum = [0.0]
    for i in range(1, len(path)):
        cum.append(cum[-1] + math.hypot(path[i].x - path[i - 1].x, path[i].y - path[i - 1].y))
    return cum


def _arc_profile(path: list[Waypoint], fracs: list[float]) -> list[float]:
    """Fraction of the total travel completed at each fraction of the duration.

    This is the velocity profile in the only form a detector can see it: the
    cumulative distance curve resampled on a common time axis.
    """
    total_t = path[-1].t_ms
    cum = _cumulative_length(path)
    total_s = cum[-1]
    if total_t <= 0 or total_s <= 0:
        return [0.0 for _ in fracs]
    out = []
    for f in fracs:
        target = f * total_t
        j = 1
        while j < len(path) - 1 and path[j].t_ms < target:
            j += 1
        t0, t1 = path[j - 1].t_ms, path[j].t_ms
        w = 0.0 if t1 <= t0 else (target - t0) / (t1 - t0)
        out.append((cum[j - 1] + (cum[j] - cum[j - 1]) * w) / total_s)
    return out


def _peak_speed_fraction(path: list[Waypoint], n: int = 24) -> float:
    """Where in the movement the cursor is fastest, as a fraction of duration.

    Read off the arc-length profile resampled onto a uniform time grid rather
    than off raw consecutive events. A detector aggregating a movement does the
    same, and it is the honest thing to measure: the per-event ratio ``ds / dt``
    is dominated by the sampling jitter in ``dt``, so an argmax over raw events
    mostly locates the shortest interval and not the fastest instant.
    """
    profile = _arc_profile(path, [i / n for i in range(n + 1)])
    best, at = -1.0, 0.5
    for i in range(1, len(profile)):
        v = profile[i] - profile[i - 1]
        if v > best:
            best, at = v, (i - 0.5) / n
    return at


def _path_length(path: list[Waypoint]) -> float:
    return _cumulative_length(path)[-1]


def _max_bow_fraction(path: list[Waypoint]) -> float:
    """Largest perpendicular excursion off the straight line, over the distance."""
    x0, y0 = path[0].x, path[0].y
    x1, y1 = path[-1].x, path[-1].y
    d = math.hypot(x1 - x0, y1 - y0)
    if d <= 0:
        return 0.0
    nx, ny = -(y1 - y0) / d, (x1 - x0) / d
    return max(abs((w.x - x0) * nx + (w.y - y0) * ny) for w in path) / d


def backtrack_fraction(path, x0, y0, x1, y1) -> float:
    ux, uy, _, _ = _axis(x0, y0, x1, y1)
    proj = [(w.x - x0) * ux + (w.y - y0) * uy for w in path]
    if len(proj) < 2:
        return 0.0
    return sum(1 for a, b in zip(proj, proj[1:]) if b < a - 1e-9) / (len(proj) - 1)


def duplicate_fraction(keys) -> float:
    keys = list(keys)
    if len(keys) < 2:
        return 0.0
    return sum(1 for a, b in zip(keys, keys[1:]) if a == b) / (len(keys) - 1)


def longest_duplicate_run(keys) -> int:
    best = run = 1
    keys = list(keys)
    for a, b in zip(keys, keys[1:]):
        run = run + 1 if a == b else 1
        best = max(best, run)
    return best


def _tremor_residuals(seed, style, index, pts):
    """The tremor injected into one movement, as (along, across, dx, dy) px.

    Generated twice from the same PRNG stream, once with the tremor on and once
    off; the tremor is the last thing drawn, so the control polygon, the
    schedule and the strokes are identical and the difference is exactly the
    injected noise.
    """
    x0, y0, x1, y1 = pts
    ux, uy, nx, ny = _axis(x0, y0, x1, y1)
    seeded = fnv1a(seed, "motion:move:%d" % index) & 0x7FFFFFFF
    a = _plan(random.Random(seeded), x0, y0, x1, y1, style, with_jitter=True)
    b = _plan(random.Random(seeded), x0, y0, x1, y1, style, with_jitter=False)
    # The duplicate filter can drop different points on the two runs; compare by
    # time stamp.
    by_t = {round(w.t_ms, 9): w for w in b}
    out = []
    for w in a:
        c = by_t.get(round(w.t_ms, 9))
        if c is None:
            continue
        dx, dy = w.x - c.x, w.y - c.y
        out.append((dx * ux + dy * uy, dx * nx + dy * ny, dx, dy))
    return out


@contextlib.contextmanager
def _every_report():
    """The generator with every report of the mouse kept, moved or not.

    Used when the *injected* noise is what is under test rather than the emitted
    stream. The pixel filter drops a waypoint precisely when it landed back on the
    pixel already reported, which correlates with the sign of the along-travel
    component - so measuring on the emitted stream would measure the filter's
    selection on top of the noise itself.
    """
    kept = _motion_module._collapse_duplicate_pixels
    _motion_module._collapse_duplicate_pixels = lambda raw: [
        Waypoint(x, y, t - raw[max(i - 1, 0)][2], t) for i, (x, y, t) in enumerate(raw)]
    try:
        yield
    finally:
        _motion_module._collapse_duplicate_pixels = kept


def _neville(nodes: list[float], vals: list[float], at: float) -> float:
    """Value at ``at`` of the polynomial interpolating (nodes, vals)."""
    c = list(vals)
    n = len(nodes)
    for k in range(1, n):
        for i in range(n - k):
            c[i] = ((at - nodes[i + k]) * c[i] + (nodes[i] - at) * c[i + 1]) / (
                nodes[i] - nodes[i + k]
            )
    return c[0]


def _at_60_hz(movement) -> list[tuple[int, int, float]]:
    """What a page is sent once a frame at 60 Hz: the last (x, y, ms) of each frame on whole pixels, when it moved."""
    out: list[tuple[int, int, float]] = []
    frame = 1000.0 / 60.0
    i, last = 0, None
    for n in range(int(movement[-1][2] / frame) + 2):
        while i < len(movement) and movement[i][2] <= n * frame + 1e-9:
            last, i = movement[i], i + 1
        if last is None:
            continue
        pixel = (round(last[0]), round(last[1]))
        if not out or out[-1][:2] != pixel:
            out.append((*pixel, n * frame))
    return out


def _minimum_jerk(x0, y0, x1, y1, noise_px: float, rng: random.Random) -> list[tuple[float, float, float]]:
    """A straight minimum jerk movement of 700 ms reported every 8 ms, each report moved by ``noise_px`` of white noise."""
    out = []
    steps = int(700.0 // 8.0)
    for i in range(steps + 1):
        u = i / steps
        s = u ** 3 * (10.0 - 15.0 * u + 6.0 * u * u)
        out.append((x0 + (x1 - x0) * s + rng.gauss(0.0, noise_px), y0 + (y1 - y0) * s + rng.gauss(0.0, noise_px), 8.0 * i))
    return out


def centred_prediction_errors(points, axis: int) -> list[float]:
    """|predicted - observed| for every point predictable from 4 neighbours.

    ``points`` is a sequence of ``(x, y, parameter)``. For each interior point a
    cubic is interpolated through the two samples on either side - "a low-degree
    curve fitted to a handful of waypoints" - and used to predict the one in the
    middle. A detector needs nothing but the observed event stream to run it.
    """
    out = []
    for i in range(2, len(points) - 2):
        idx = (i - 2, i - 1, i + 1, i + 2)
        nodes = [points[j][2] for j in idx]
        if len(set(nodes)) < 4:
            continue
        out.append(
            abs(_neville(nodes, [points[j][axis] for j in idx], points[i][2]) - points[i][axis])
        )
    return out


_DIVERGENCE_FRACS = [i / 20.0 for i in range(1, 20)]


def _resample_by_arclength(path: list[Waypoint], fracs: list[float]):
    """Positions at fixed fractions of the travelled length.

    Divergence is measured on this rather than on a time axis on purpose. Fine
    timing does not survive dispatch - the scheduler quantises short sleeps - so
    a difference that lives only in the schedule is a difference a detector
    never sees. What it does see is the shape.
    """
    cum = _cumulative_length(path)
    total = cum[-1]
    if total <= 0:
        return [(path[0].x, path[0].y)] * len(fracs)
    out = []
    for f in fracs:
        target = f * total
        j = 1
        while j < len(path) - 1 and cum[j] < target:
            j += 1
        s0, s1 = cum[j - 1], cum[j]
        w = 0.0 if s1 <= s0 else (target - s0) / (s1 - s0)
        out.append(
            (
                path[j - 1].x + (path[j].x - path[j - 1].x) * w,
                path[j - 1].y + (path[j].y - path[j - 1].y) * w,
            )
        )
    return out


def _aimed_movement(motion, rng: random.Random, count: int, lengths, angles):
    """The next movement of ``motion`` that is aimed (WANDER), of such a length and direction, and the index after it."""
    while True:
        d, angle = rng.uniform(*lengths), rng.uniform(*angles)
        x0, y0 = rng.uniform(200.0, 1700.0), rng.uniform(150.0, 900.0)
        path = motion.path(x0, y0, x0 + d * math.cos(angle), y0 + d * math.sin(angle), index=count)
        count += 1
        straight = math.hypot(path[-1].x - path[0].x, path[-1].y - path[0].y)
        if straight > 0 and _path_length(path) < WANDER * straight:
            return path, count


def _turned_shape(path: list[Waypoint]):
    """The points turned on the x axis, the distance 1, at fixed shares of the way travelled."""
    x0, y0 = path[0].x, path[0].y
    d = math.hypot(path[-1].x - x0, path[-1].y - y0)
    ux, uy = (path[-1].x - x0) / d, (path[-1].y - y0) / d
    turned = [Waypoint(((w.x - x0) * ux + (w.y - y0) * uy) / d, ((w.y - y0) * ux - (w.x - x0) * uy) / d, 0.0, 0.0)
              for w in path]
    return _resample_by_arclength(turned, _DIVERGENCE_FRACS)


def shape_spread(style_for, dist: int, n_seeds: int = 40, n_moves: int = 9) -> tuple[float, float]:
    """``(within, ratio)`` of the shapes of aimed movements of about ``dist`` px, over ``n_seeds`` hands.

    ``style_for`` maps a seed to the style it should use, which is how the known-bad is built: hand every seed the same
    style and the ratio collapses to 1, because then nothing about the shape depends on the session.
    """
    sectors = SECTORS_BY_LENGTH[dist]
    turn = 2.0 * math.pi / sectors
    hands = []
    for seed in range(n_seeds):
        motion, rng, count, hand = CursorMotion(seed, style=style_for(seed)), random.Random(seed), 0, []
        for k in range(sectors):
            mine = []
            for _ in range(n_moves):
                path, count = _aimed_movement(motion, rng, count, (0.8 * dist, 1.2 * dist), (k * turn, (k + 1) * turn))
                mine.append(_turned_shape(path))
            hand.append(mine)
        hands.append(hand)

    def between(a, b):
        return sum(map(math.dist, a, b)) / len(a)

    within, cross = [], []
    for k in range(sectors):
        for a in range(n_seeds):
            within += [between(hands[a][k][i], hands[a][k][j]) for i in range(n_moves) for j in range(i + 1, n_moves)]
            for b in range(a + 1, n_seeds):
                cross += [between(p, q) for p in hands[a][k] for q in hands[b][k]]
    return _mean(within), _mean(cross) / _mean(within)


@functools.lru_cache(maxsize=None)
def _spread_of_the_seeds(dist: int) -> tuple[float, float]:
    return shape_spread(lambda _s: None, dist)


def bow_spread_between_hands(n_seeds: int = 30, n_moves: int = 10) -> float:
    """The relative sd across hands of each hand's mean bow, on aimed movements of 600-1000 px.

    The bow of a movement is its largest excursion off the straight line, over the distance.
    """
    means = []
    for seed in range(n_seeds):
        motion, rng, count, bows = CursorMotion(seed), random.Random(seed), 0, []
        for _ in range(n_moves):
            path, count = _aimed_movement(motion, rng, count, (600.0, 1000.0), (0.0, 2.0 * math.pi))
            x0, y0 = path[0].x, path[0].y
            dx, dy = path[-1].x - x0, path[-1].y - y0
            bows.append(max(abs((w.x - x0) * dy - (w.y - y0) * dx) for w in path) / (dx * dx + dy * dy))
        means.append(_mean(bows))
    return _sd(means) / _mean(means)


# ════════════════════════════════════════════════════════════════════
# the known-bad reference: the legacy in-engine generator
# ════════════════════════════════════════════════════════════════════


def _js_round(x: float) -> int:
    """JS Math.round: halves go toward +Infinity (Python's round() is banker's)."""
    return int(math.floor(x + 0.5))


def _legacy_bezier(ctrl, t):
    n = len(ctrl) - 1
    x = y = 0.0
    for i, (px, py) in enumerate(ctrl):
        c = math.comb(n, i) * (t**i) * ((1 - t) ** (n - i))
        x += px * c
        y += py * c
    return x, y


def legacy_curve(rng: random.Random, x0, y0, x1, y1):
    """Faithful transcription of the legacy in-engine trajectory generator.

    Returns ``(base, jittered)``: the clean Bezier samples and the same samples
    after the legacy jitter pass, so the noise can be differenced out exactly.

    Every literal below is a literal in the original: an 80 px knot box, exactly
    two knots, a curve resolution of Chebyshev(dx, dy), a 0.5 jitter probability
    and - the bug this file exists to catch - a Gaussian with mu = 1, applied to
    y and to nothing else.
    """
    left, right = min(x0, x1) - 80, max(x0, x1) + 80
    down, up = min(y0, y1) - 80, max(y0, y1) + 80
    knots = [
        (left + rng.random() * (right - left), down + rng.random() * (up - down))
        for _ in range(2)
    ]
    ctrl = [(x0, y0), *knots, (x1, y1)]
    n_pts = max(int(abs(x0 - x1)), int(abs(y0 - y1)), 2)
    base = [_legacy_bezier(ctrl, i / (n_pts - 1)) for i in range(n_pts)]
    jit = list(base)
    for i in range(1, len(jit) - 1):
        if rng.random() < 0.5:
            jit[i] = (jit[i][0], jit[i][1] + _js_round(rng.gauss(1.0, 1.0)))
    return base, jit


def legacy_step_indices(n_curve: int, total_len: float, max_time_s: float = 1.5):
    """The legacy time mapping: one fixed ease-out quadratic, no random input."""
    max_steps = max(4, int(max_time_s * 100))
    target = min(max_steps, max(4, int(total_len**0.25 * 20)))
    out = []
    for i in range(target):
        t = i / (target - 1)
        e = -t * (t - 2)  # ease-out quad, the same one for every movement ever
        out.append(min(n_curve - 1, int(e * (n_curve - 1))))
    return out


# Measured wall time of one legacy movement, of any length: 1.003 s. The legacy
# generator spends its budget on a fixed number of evenly-spaced sleeps, so the
# implied duration does not depend on how far the pointer went.
LEGACY_TOTAL_MS = 1003.0


def legacy_path(rng: random.Random, x0, y0, x1, y1, max_time_s: float = 1.5) -> list[Waypoint]:
    """The legacy generator's output in the same shape ours produces.

    Exists so the known-bad arms can feed the very same ``check_*`` functions
    the forward tests use, instead of re-deriving each property from the legacy
    data with a second copy of the assertion.
    """
    base, jit = legacy_curve(rng, x0, y0, x1, y1)
    total_len = sum(
        math.hypot(base[i][0] - base[i - 1][0], base[i][1] - base[i - 1][1])
        for i in range(1, len(base))
    )
    idx = legacy_step_indices(len(jit), total_len, max_time_s)
    dt = LEGACY_TOTAL_MS / max(len(idx) - 1, 1)
    return [
        Waypoint(jit[j][0], jit[j][1], 0.0 if i == 0 else dt, i * dt)
        for i, j in enumerate(idx)
    ]


# ════════════════════════════════════════════════════════════════════
# 1. per-seed, not constant
# ════════════════════════════════════════════════════════════════════


def test_same_seed_is_byte_identical():
    """Seed reproducibility is a documented property of this package."""
    a = CursorMotion(20260726)
    b = CursorMotion(20260726)
    for _ in range(25):
        pa = a.path(11.0, 23.0, 940.0, 512.0)
        pb = b.path(11.0, 23.0, 940.0, 512.0)
        assert pa == pb


def test_movement_streams_are_independent():
    """Movement n is the same path whether or not movements 0..n-1 happened."""
    m = CursorMotion(7)
    seq = [m.path(0.0, 0.0, 500.0, 400.0) for _ in range(5)]
    m2 = CursorMotion(7)
    assert m2.path(0.0, 0.0, 500.0, 400.0, index=3) == seq[3]
    assert m2.count == 0  # explicit index does not advance the counter


def test_different_seeds_draw_different_styles():
    styles = [style_for_seed(s) for s in range(200)]
    assert len({tuple(sorted(vars(s).items())) for s in styles}) == 200
    # No field may be degenerate: every one of them must actually vary.
    for field in MotionStyle.__dataclass_fields__:
        vals = {getattr(s, field) for s in styles}
        assert len(vals) > 1, f"{field} is constant across seeds"


def test_shape_family_differs_between_seeds():
    """Two installs must not share a shape.

    Each seed is summarised by five features a detector could estimate from an
    event stream: duration, event count, how far the path bows off the straight
    line, where the speed peaks, and how much sideways noise there is. Across
    seeds those features must have real spread - the whole point of drawing them
    from the seed.
    """
    fixed = [(120.0, 140.0, 900.0, 520.0), (900.0, 520.0, 300.0, 180.0)]
    feats: dict[str, list[float]] = {
        "duration": [],
        "events": [],
        "peak": [],
        "wiggle": [],
    }
    for seed in range(30):
        m = CursorMotion(seed)
        dur, ev, peak, wig = [], [], [], []
        for i in range(30):
            x0, y0, x1, y1 = fixed[i % 2]
            p = m.path(x0, y0, x1, y1)
            dur.append(total_ms(p))
            ev.append(len(p))
            peak.append(_peak_speed_fraction(p))
            wig.append(_sd([r[1] for r in _tremor_residuals(seed, m.style, i, (x0, y0, x1, y1))]))
        for k, v in zip(feats, (dur, ev, peak, wig)):
            feats[k].append(_mean(v))

    def spread(v):
        return _sd(v) / abs(_mean(v))

    # Relative sd across seeds. These are lower bounds chosen well under the
    # observed values so the test is about "the family moves", not about
    # freezing today's exact numbers.
    assert spread(feats["duration"]) > 0.10
    assert spread(feats["events"]) > 0.15
    # The bow, measured as it was on people: 30 of them, 10 movements each, 5th to 95th percentile of the resampled
    # people of one half of SapiMouse (the other half gives 0.229-0.348). Study: MouseMoveCoalescing 7eec8ce,
    # scripts/pointer_shape/bow_band.py.
    assert_in_band(bow_spread_between_hands(), 0.195, 0.300, label="relative sd of the bow across hands")
    assert spread(feats["peak"]) > 0.03
    assert spread(feats["wiggle"]) > 0.20


# ════════════════════════════════════════════════════════════════════
# 2. the tremor: zero-mean, two-dimensional, and on every waypoint
# ════════════════════════════════════════════════════════════════════

# Tolerance: 0.01 px. At the sample size below the standard error of the mean is
# under 0.002 px, so 0.01 px is a comfortable ceiling and still 50x tighter than
# the legacy generator's systematic +0.50 px.
ZERO_MEAN_TOL_PX = 0.01


def _tremor_corpus(unfiltered: bool):
    rng = random.Random(4242)
    along: list[float] = []
    across: list[float] = []
    for seed in range(12):
        style = style_for_seed(seed)
        for i in range(220):
            pts = _endpoints(rng)
            if math.hypot(pts[2] - pts[0], pts[3] - pts[1]) < 30:
                continue
            with _every_report() if unfiltered else contextlib.nullcontext():
                residuals = _tremor_residuals(seed, style, i, pts)
            for a, c, _dx, _dy in residuals:
                along.append(a)
                across.append(c)
    return along, across


def test_tremor_is_zero_mean_on_both_components():
    """Neither component may carry a systematic drift.

    Measured with the duplicate filter off, so this is the mean of the noise the
    generator injects and not the mean of what survives a downstream filter -
    see ``_every_report``.
    """
    along, across = _tremor_corpus(unfiltered=True)
    assert len(across) > 100_000, f"sample too small: {len(across)}"
    assert_zero_mean(across, ZERO_MEAN_TOL_PX, "across-travel tremor")
    assert_zero_mean(along, ZERO_MEAN_TOL_PX, "along-travel tremor")


def test_the_emitted_stream_is_also_unbiased():
    """And the same must hold for what actually goes on the wire."""
    along, across = _tremor_corpus(unfiltered=False)
    for label, vals in (("across", across), ("along", along)):
        m, _ = _mean_se(vals)
        assert abs(m) < ZERO_MEAN_TOL_PX, f"emitted {label} mean {m:+.5f} px"


def test_zero_mean_check_rejects_the_legacy_generator():
    """The known-bad input. The legacy jitter uses mu = 1, not 0.

    Half the intermediate points get round(gauss(1, 1)) added to y, so the mean
    residual is about +0.5 px on every path it has ever produced. If this test
    ever stops failing, the check above has stopped checking anything.
    """
    rng = random.Random(20260726)
    resid: list[float] = []
    for _ in range(400):
        x0, y0, x1, y1 = _endpoints(rng)
        base, jit = legacy_curve(rng, x0, y0, x1, y1)
        resid.extend(j[1] - b[1] for j, b in zip(jit, base))
    assert len(resid) > 100_000
    assert _mean(resid) > 0.4, f"legacy y-bias should be ~+0.5 px, measured {_mean(resid):+.4f}"
    with pytest.raises(AssertionError):
        assert_zero_mean(resid, ZERO_MEAN_TOL_PX, "legacy jitter")


def _axis_noise(pts, seed: int = 3, n: int = 120):
    style = style_for_seed(seed)
    dx, dy = [], []
    with _every_report():
        for i in range(n):
            for _a, _c, ddx, ddy in _tremor_residuals(seed, style, i, pts):
                dx.append(ddx)
                dy.append(ddy)
    return dx, dy


@pytest.mark.parametrize(
    "label,pts",
    [
        ("horizontal", (100.0, 400.0, 800.0, 400.0)),
        ("vertical", (400.0, 100.0, 400.0, 600.0)),
        ("diagonal", (100.0, 120.0, 800.0, 460.0)),
    ],
)
def test_jitter_reaches_both_screen_axes(label, pts):
    dx, dy = _axis_noise(pts)
    check_both_axes_carry_noise(dx, dy)


def test_both_axes_check_rejects_the_legacy_generator():
    """Known-bad for ``check_both_axes_carry_noise``.

    The legacy jitter only ever touches y, so its x residual is not merely
    small, it is the single value 0.0 - every x it emits lies on an analytic
    cubic. The check has to reject that, and it is the same function the
    forward test runs, so it cannot reject it there and pass here.
    """
    rng = random.Random(99)
    dx: list[float] = []
    dy: list[float] = []
    for _ in range(60):
        x0, y0, x1, y1 = _endpoints(rng)
        base, jit = legacy_curve(rng, x0, y0, x1, y1)
        dx.extend(j[0] - b[0] for j, b in zip(jit, base))
        dy.extend(j[1] - b[1] for j, b in zip(jit, base))
    assert {round(v, 12) for v in dx} == {0.0}
    with pytest.raises(AssertionError):
        check_both_axes_carry_noise(dx, dy)


def _tremor_movements(n_seeds: int = 20, per_seed: int = 30):
    rng = random.Random(1001)
    out = []
    for seed in range(n_seeds):
        style = style_for_seed(seed)
        for i in range(per_seed):
            pts = _radial(rng, rng.uniform(60, 900))
            out.append([(r[0], r[1]) for r in _tremor_residuals(seed, style, i, pts)])
    return out


def test_the_tremor_is_not_rank_one():
    check_tremor_is_two_dimensional(_tremor_movements())


def test_the_rank_check_rejects_a_tremor_on_a_single_direction():
    """Known-bad: the tremor as it was - drawn once and applied across travel.

    Every displacement in a movement is then a multiple of one vector, so
    sd(along) is 0 and the spread ratio is floating-point dust. Measured on the
    previous implementation: 9.53e-14 over 318 movements.
    """
    rng = random.Random(1001)
    movements = []
    for _ in range(80):
        n = rng.randint(20, 60)
        movements.append([(0.0, rng.gauss(0.0, 0.4)) for _ in range(n)])
    with pytest.raises(AssertionError):
        check_tremor_is_two_dimensional(movements)


def test_the_rank_check_rejects_the_legacy_generator():
    """Known-bad: the legacy tremor is applied to y and to nothing else.

    In travel coordinates that gives spread on both components - but they are
    the same number twice, scaled by the direction of travel, so the cloud is
    still a line and the correlation is 1 to floating point.
    """
    rng = random.Random(515)
    movements = []
    for _ in range(120):
        x0, y0, x1, y1 = _endpoints(rng)
        if math.hypot(x1 - x0, y1 - y0) < 60:
            continue
        _ux, _uy, nx, ny = _axis(x0, y0, x1, y1)
        ux, uy = _ux, _uy
        base, jit = legacy_curve(rng, x0, y0, x1, y1)
        movements.append(
            [
                ((j[0] - b[0]) * ux + (j[1] - b[1]) * uy, (j[0] - b[0]) * nx + (j[1] - b[1]) * ny)
                for b, j in zip(base, jit)
            ]
        )
    with pytest.raises(AssertionError):
        check_tremor_is_two_dimensional(movements)


PREDICTION_MOVES = [
    ("horizontal", (100.0, 400.0, 800.0, 400.0)),
    ("vertical", (400.0, 100.0, 400.0, 600.0)),
    ("diagonal", (100.0, 120.0, 800.0, 460.0)),
]


def _prediction_medians(hands) -> dict[str, list[float]]:
    """One median error per axis for each hand: ``hands`` yields the movements of one hand as (x, y, ms) triples."""
    medians: dict[str, list[float]] = {"x": [], "y": []}
    for movements in hands:
        errors: dict[str, list[float]] = {"x": [], "y": []}
        for movement in movements:
            reports = _at_60_hz(movement)
            for axis, name in ((0, "x"), (1, "y")):
                errors[name].extend(centred_prediction_errors(reports, axis))
        for name, values in errors.items():
            assert len(values) > 200, f"{name}: sample too small ({len(values)})"
            medians[name].append(_pct(values, 0.5))
    return medians


# F502.
@pytest.mark.parametrize("direction,pts", PREDICTION_MOVES)
def test_the_pointer_is_as_hard_to_predict_as_a_hand(direction, pts):
    def hand(seed):
        motion = CursorMotion(seed, style=style_for_seed(seed))
        return [[(w.x, w.y, w.t_ms) for w in motion.path(*pts, index=i)] for i in range(30)]

    check_prediction_error_is_a_hand_s(direction, _prediction_medians(hand(seed) for seed in range(40)))


@pytest.mark.parametrize("noise_px", [0.0, 3.0], ids=["smooth", "white-noise"])
@pytest.mark.parametrize("direction,pts", PREDICTION_MOVES)
def test_the_prediction_check_rejects_what_no_hand_draws(direction, pts, noise_px):
    """Known-bad at both ends: a minimum jerk movement with no tremor at all, and the same one with white noise."""
    rng = random.Random(77)
    movements = [_minimum_jerk(*pts, noise_px=noise_px, rng=rng) for _ in range(30)]
    with pytest.raises(AssertionError, match="the median hand is predicted within"):
        check_prediction_error_is_a_hand_s(direction, _prediction_medians([movements]))


@pytest.mark.parametrize(
    "label,pts",
    [
        ("horizontal", (100.0, 400.0, 800.0, 400.0)),
        ("vertical", (400.0, 100.0, 400.0, 600.0)),
        ("diagonal", (100.0, 120.0, 800.0, 460.0)),
    ],
)
def test_waypoints_are_not_predictable_from_their_neighbours(label, pts):
    style = style_for_seed(3)
    errors: dict[str, list[float]] = {"x": [], "y": []}
    for i in range(60):
        path = CursorMotion(3, style=style).path(*pts, index=i)
        points = [(w.x, w.y, w.t_ms) for w in path]
        for axis, name in ((0, "x"), (1, "y")):
            errors[name].extend(centred_prediction_errors(points, axis))
    check_not_predictable(errors)


def test_the_prediction_check_rejects_the_legacy_generator():
    """Known-bad: every legacy x is predicted to floating-point dust.

    x there is a cubic polynomial sampled at a uniform parameter, and the cubic
    through any four of those samples IS that polynomial - so four events give
    the control polygon and every remaining event for free.
    """
    rng = random.Random(77)
    errors: dict[str, list[float]] = {"x": [], "y": []}
    for _ in range(30):
        x0, y0, x1, y1 = _endpoints(rng)
        if abs(x1 - x0) < 200:
            continue
        base, jit = legacy_curve(rng, x0, y0, x1, y1)
        points = [(p[0], q[1], float(i)) for i, (p, q) in enumerate(zip(base, jit))]
        errors["x"].extend(centred_prediction_errors(points, 0))
        errors["y"].extend(centred_prediction_errors(points, 1))
    assert _pct(errors["x"], 0.5) < 1e-6, (
        f"legacy median x prediction error {_pct(errors['x'], 0.5):.3e} px"
    )
    with pytest.raises(AssertionError):
        check_not_predictable(errors)


def _clean_waypoint_counts(jitter_probability: float | None = None):
    """(clean, total) interior waypoints carrying exactly zero displacement.

    ``jitter_probability`` builds the known-bad: it simulates a tremor pass that
    only displaces a random subset, which is what the generator used to do.
    """
    rng = random.Random(808)
    clean = total = 0
    for seed in range(6):
        style = style_for_seed(seed)
        for i in range(30):
            pts = _radial(rng, rng.uniform(50, 900))
            with _every_report():
                residuals = _tremor_residuals(seed, style, i, pts)
            for _a, _c, dx, dy in residuals[1:-1]:
                total += 1
                if jitter_probability is not None and rng.random() >= jitter_probability:
                    clean += 1
                elif jitter_probability is None and dx == 0.0 and dy == 0.0:
                    clean += 1
    return clean, total


def test_no_interior_waypoint_sits_exactly_on_the_underlying_curve():
    check_every_waypoint_is_displaced(*_clean_waypoint_counts())


def test_the_displacement_coverage_check_rejects_a_random_subset():
    """Known-bad: displace only some waypoints, as the previous pass did.

    At the probability the generator used, 45% of every emitted path lay exactly
    on the analytic curve.
    """
    clean, total = _clean_waypoint_counts(jitter_probability=0.55)
    assert clean > 0.3 * total
    with pytest.raises(AssertionError):
        check_every_waypoint_is_displaced(clean, total)


def _tremor_memory(change=lambda style: style) -> list[float]:
    """The correlation of the tremor of two consecutive events, for each of 24 seeds."""
    out = []
    for seed in range(24):
        style = change(style_for_seed(seed))
        now, then = [], []
        for i in range(25):
            with _every_report():
                residuals = _tremor_residuals(seed, style, i, (100.0, 120.0, 800.0, 460.0))
            across = [c for _a, c, _dx, _dy in residuals][1:-1]
            now += across[1:]
            then += across[:-1]
        out.append(_corr(now, then))
    return out


def test_the_tremor_remembers_itself():
    check_the_tremor_remembers_itself(_tremor_memory())


def test_the_memory_check_rejects_independent_draws():
    """Known-bad: the same tremor with no memory, which is what every event had before 2026-12."""
    white = _tremor_memory(lambda style: dataclasses.replace(style, tremor_tau_ms=1e-3))
    assert abs(_mean(white)) < 0.05, f"independent draws should not be correlated: {_mean(white):.3f}"
    with pytest.raises(AssertionError):
        check_the_tremor_remembers_itself(white)


# ════════════════════════════════════════════════════════════════════
# 3. a velocity profile that varies, and peaks in the reach
# ════════════════════════════════════════════════════════════════════

_PROFILE_FRACS = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]


def test_velocity_profile_varies_between_movements_of_equal_length():
    """Two identical-length movements must not share a timing profile."""
    m = CursorMotion(5150)
    profs = [_arc_profile(m.path(200.0, 200.0, 700.0, 500.0), _PROFILE_FRACS) for _ in range(400)]
    # No two movements produce the same profile.
    assert len({tuple(round(v, 6) for v in p) for p in profs}) == len(profs)
    # And the spread is real, not floating-point dust. The legacy generator's
    # timing map has NO random input at all (see the known-bad test below); its
    # only variation is floor() quantisation, sd <= 0.0057.
    sds = [_sd([p[k] for p in profs]) for k in range(len(_PROFILE_FRACS))]
    # The first and last decile are pinned near 0 and 1 for any profile, so the
    # meaningful comparison is the interior.
    assert min(sds[1:-1]) > 0.008, f"profile barely varies: sds={['%.4f' % s for s in sds]}"
    assert max(sds) > 0.030, f"profile barely varies: sds={['%.4f' % s for s in sds]}"


def test_legacy_velocity_profile_is_effectively_frozen():
    """Known-bad: the legacy time mapping takes no random input whatsoever."""
    profs = []
    for n_curve in range(400, 460):  # the only thing that can change it
        idx = legacy_step_indices(n_curve, 900.0)
        profs.append(tuple(round(i / (n_curve - 1), 4) for i in idx))
    sds = [_sd([p[k] for p in profs]) for k in range(1, len(profs[0]) - 1)]
    assert max(sds) < 0.01, "legacy profile was supposed to be frozen"


def test_the_speed_peak_lands_in_the_reach_and_is_a_distribution():
    rng = random.Random(31337)
    peaks: list[float] = []
    per_session: list[float] = []
    for seed in range(16):
        m = CursorMotion(seed)
        local = [_peak_speed_fraction(m.path(*_radial(rng, rng.uniform(200, 900)))) for _ in range(45)]
        peaks.extend(local)
        per_session.append(_mean(local))
    check_peak_distribution(peaks, per_session)


def test_peak_position_check_rejects_the_legacy_generator():
    """Known-bad for ``check_peak_distribution``.

    The legacy ease-out quadratic has its maximum at t = 0 - infinite initial
    acceleration - so almost every movement is fastest in its first tenth.
    """
    rng = random.Random(31337)
    peaks: list[float] = []
    per_session: list[float] = []
    for _ in range(8):
        local = []
        for _ in range(50):
            x0, y0, x1, y1 = _endpoints(rng)
            if math.hypot(x1 - x0, y1 - y0) < 200:
                continue
            local.append(_peak_speed_fraction(legacy_path(rng, x0, y0, x1, y1)))
        peaks.extend(local)
        per_session.append(_mean(local))
    assert len(peaks) > 200
    with pytest.raises(AssertionError):
        check_peak_distribution(peaks, per_session)


def test_peak_position_check_rejects_a_frozen_peak():
    """Known-bad, the other way: a peak that is 0.44 every single time.

    Landing in the middle is necessary and not sufficient. An easing with no
    random input passes the median test and is still one constant.
    """
    peaks = [0.4375] * 400
    with pytest.raises(AssertionError):
        check_peak_distribution(peaks, [0.4375] * 16)


def test_profile_endpoints_are_exact():
    m = CursorMotion(11)
    for _ in range(50):
        p = m.path(50.0, 60.0, 640.0, 400.0)
        prof = _arc_profile(p, [0.0, 1.0])
        assert prof[0] == pytest.approx(0.0, abs=1e-9)
        assert prof[1] == pytest.approx(1.0, abs=1e-9)


def _left_at_half_time(path: list[Waypoint]) -> float:
    """How far from its end a movement is at half of its time, over its distance."""
    half, end = total_ms(path) / 2.0, path[-1]
    for a, b in zip(path, path[1:]):
        if b.t_ms >= half:
            f = (half - a.t_ms) / (b.t_ms - a.t_ms)
            return (math.hypot(end.x - a.x - (b.x - a.x) * f, end.y - a.y - (b.y - a.y) * f)
                    / math.hypot(end.x - path[0].x, end.y - path[0].y))
    raise AssertionError("a movement with no half")


def _by_length(make_path, per_band: int = 360):
    """(widest point off the straight line in px, share left at half time), by the length of the movement."""
    rng = random.Random(12)
    widths: dict[tuple[int, int], list[float]] = {}
    left: dict[tuple[int, int], list[float]] = {}
    for band in WIDTH_BANDS:
        for i in range(per_band):
            d = rng.uniform(*band)
            path = make_path(i % 60, rng, *_radial(rng, d))
            if len(path) > 2:
                widths.setdefault(band, []).append(_max_bow_fraction(path) * d)
                left.setdefault(band, []).append(_left_at_half_time(path))
    return widths, left


def test_a_movement_is_as_wide_as_a_hand_s_and_its_reach_does_not_stretch():
    _MOTIONS.clear()
    widths, left = _by_length(_ours)
    check_width_is_a_hand_s(widths)
    check_the_reach_does_not_stretch(left)


def test_the_width_and_the_reach_checks_reject_one_stroke_that_lands_on_its_target():
    """Known-bad for both, and the state this planner was in: 1.2, 3 and 9 px wide where people are 4, 27 and 65."""
    widths, left = _by_length(_one_stroke)
    with pytest.raises(AssertionError):
        check_width_is_a_hand_s(widths)
    with pytest.raises(AssertionError):
        check_the_reach_does_not_stretch(left)


def test_the_width_check_rejects_the_legacy_generator():
    """Known-bad, high end: a knot box padded by 80 px makes a movement of 20 px tens of pixels wide."""
    widths, _ = _by_length(_legacy)
    assert _pct(widths[12, 25], 0.5) > WIDTH_BANDS[12, 25][1]
    with pytest.raises(AssertionError):
        check_width_is_a_hand_s(widths)


def _across_at(path: list[Waypoint], share: float) -> float:
    """How far to one side of the straight line a movement is when it first gets ``share`` of the way."""
    axis = _motion_module._Axis.between(path[0].x, path[0].y, path[-1].x, path[-1].y)
    for w in path:
        dx, dy = w.x - axis.from_x, w.y - axis.from_y
        if dx * axis.ux + dy * axis.uy >= share * axis.dist:
            return dx * axis.nx + dy * axis.ny
    raise AssertionError("a movement that does not get there")


def _ends_on_the_side_of_its_bow(make_path, n_seeds: int = 200) -> list[bool]:
    rng = random.Random(55)
    out = []
    for i in range(10 * n_seeds):
        path = make_path(i % n_seeds, rng, *_radial(rng, rng.uniform(200.0, 1200.0)))
        out.append(_across_at(path, 0.5) * _across_at(path, 0.9) > 0.0)
    return out


def test_the_bow_of_a_reach_does_not_tell_where_it_lands():
    _MOTIONS.clear()
    check_the_bow_does_not_tell_the_landing(_ends_on_the_side_of_its_bow(_ours))


def test_the_landing_check_rejects_one_angle_for_the_bow_and_the_miss():
    """Known-bad, high end: with one angle for both, a hand whose bow and miss are its joint's alone always adds the two
    up (0.93 of the movements; 0.72 with its two angles). Nothing is drawn per movement here: with the movement's own
    bow on top, one angle no longer leaves the band (0.74)."""
    def one_angle(session, rng, x0, y0, x1, y1):
        style = style_for_seed(session)
        style = dataclasses.replace(style, miss_angle=style.pivot_angle, pivot_strength=1.0)
        return CursorMotion(session, style=style).path(x0, y0, x1, y1, index=rng.randrange(1000))

    with pytest.raises(AssertionError):
        check_the_bow_does_not_tell_the_landing(_ends_on_the_side_of_its_bow(one_angle))


def _held_shares(held: bool) -> list[float]:
    """For each seed, the typical width of its movements with ``held``, over that of the same ones without a button."""
    rng = random.Random(33)
    out = []
    for seed in range(30):
        m = CursorMotion(seed)
        ends = [_radial(rng, rng.uniform(200.0, 800.0)) for _ in range(30)]
        drag = _pct([_max_bow_fraction(m.path(*e, index=i, held=held)) for i, e in enumerate(ends)], 0.5)
        out.append(drag / _pct([_max_bow_fraction(m.path(*e, index=i)) for i, e in enumerate(ends)], 0.5))
    return out


def test_a_held_button_steadies_the_hand():
    check_a_held_button_steadies_the_hand(_held_shares(True))


def test_the_steadiness_check_rejects_one_width_for_moves_and_drags():
    """Known-bad, and what a drag was: the path of a move."""
    with pytest.raises(AssertionError):
        check_a_held_button_steadies_the_hand(_held_shares(False))


# Where the first stroke of a reach ends, as a page reads it, for the 120 people of SapiMouse (movements that end on a
# press, 80 px or more, aimed (WANDER), the two legs straight and the first within 30 degrees of the end), by length: the share that
# end past the target; of those, the median of how far along and how far to the side, in travels; and how the two go
# together, as a rank correlation. Each with its standard error over the participants (bootstrap) and, last, the one
# the sample of this test adds to it (bootstrap over its seeds).
LANDINGS_OF_PEOPLE = {
    (80, 300): {"past": (0.087, 0.0075, 0.0070), "along": (0.042, 0.0028, 0.0052),
                "across": (0.049, 0.0047, 0.0046), "rank": (0.12, 0.063, 0.076)},
    (300, 800): {"past": (0.157, 0.0061, 0.011), "along": (0.050, 0.0020, 0.0027),
                 "across": (0.042, 0.0014, 0.0054), "rank": (0.08, 0.029, 0.073)},
    (800, 1500): {"past": (0.184, 0.010, 0.0089), "along": (0.043, 0.0022, 0.0020),
                  "across": (0.033, 0.0020, 0.0019), "rank": (0.07, 0.040, 0.066)},
}
#: A difference under this many standard errors is one of sampling.
LANDING_ERRORS = 3.0


def _first_stroke_end(read: list[Waypoint]) -> tuple[float, float, float] | None:
    """(travel, along, across) of where the first stroke of a movement ends, seen from its end: along past it is
    positive. The stroke ends at the first low of the speed, under a fifth of its peak, after the peak; the speed is
    taken every 16 ms, from reports no more than 48 ms apart, and smoothed over three. None for a movement that is
    short, has fewer than 8 reports, wanders (WANDER), or is not two straight legs with the first heading at the end."""
    start, end = read[0], read[-1]
    travel = math.hypot(end.x - start.x, end.y - start.y)
    if len(read) < 8 or travel < 80.0 or _path_length(read) >= WANDER * travel:
        return None
    xs, i, t = [], 0, start.t_ms
    while t <= end.t_ms:
        while i + 1 < len(read) and read[i + 1].t_ms <= t:
            i += 1
        a, b = read[i], read[min(i + 1, len(read) - 1)]
        u = (t - a.t_ms) / (b.t_ms - a.t_ms) if 0.0 < b.t_ms - a.t_ms <= 48.0 else 0.0
        xs.append((a.x + u * (b.x - a.x), a.y + u * (b.y - a.y)))
        t += 16.0
    xs.append((end.x, end.y))
    v = [math.dist(a, b) for a, b in zip(xs, xs[1:])]
    speed = [_mean(v[max(0, i - 1):i + 2]) for i in range(len(v))]
    if len(speed) < 4:
        return None
    peak = max(range(len(speed)), key=speed.__getitem__)
    low = next((j for j in range(peak + 1, len(speed) - 1)
                if speed[j] < 0.2 * speed[peak] and speed[j] <= speed[j + 1]), len(xs) - 1)
    x, y = xs[low]
    ux, uy = (end.x - start.x) / travel, (end.y - start.y) / travel
    first = sum(math.dist(a, b) for a, b in zip(xs[:low + 1], xs[1:low + 1]))
    rest = sum(math.dist(a, b) for a, b in zip(xs[low:], xs[low + 1:]))
    ahead = (x - start.x) * ux + (y - start.y) * uy
    aside = abs((x - start.x) * -uy + (y - start.y) * ux)
    left = math.hypot(x - end.x, y - end.y)
    if (first >= WANDER * math.hypot(x - start.x, y - start.y) or rest >= WANDER * left + 8.0
            or math.degrees(math.atan2(aside, ahead)) > 30.0):
        return None
    return travel, (x - end.x) * ux + (y - end.y) * uy, abs((x - end.x) * -uy + (y - end.y) * ux)


def _landings(make_path, per_seed: int = 40, n_seeds: int = 40) -> dict[tuple[int, int], list[tuple[float, float, float]]]:
    rng = random.Random(77)
    out: dict[tuple[int, int], list[tuple[float, float, float]]] = {}
    for band in LANDINGS_OF_PEOPLE:
        for i in range(per_seed * n_seeds):
            # as even on a short length as on a long one of the band
            d = math.exp(rng.uniform(math.log(band[0]), math.log(band[1])))
            path = make_path(i % n_seeds, rng, *_radial(rng, d))
            r = _first_stroke_end(_as_a_page_reads(path)) if len(path) > 1 else None
            if r:
                out.setdefault(band, []).append(r)
    return out


def _rank_correlation(a: list[float], b: list[float]) -> float:
    def ranks(x):
        out = [0.0] * len(x)
        for r, i in enumerate(sorted(range(len(x)), key=x.__getitem__)):
            out[i] = float(r)
        return out

    return _corr(ranks(a), ranks(b))


def _past_the_end(rows):
    """The four numbers of ``LANDINGS_OF_PEOPLE`` for these landings."""
    past = [(a / d, c / d) for d, a, c in rows if a >= 1.0]
    return {
        "past": len(past) / len(rows),
        "along": _pct([a for a, _ in past], 0.5),
        "across": _pct([c for _, c in past], 0.5),
        "rank": _rank_correlation([a for a, _ in past], [c for _, c in past]),
    }


def check_a_reach_passes_its_end_as_a_hand_s(landings) -> None:
    """How often the first stroke ends past the target, how far along and to the side, and that the two grow together."""
    assert set(landings) == set(LANDINGS_OF_PEOPLE)
    for band, rows in landings.items():
        assert len(rows) >= 600, f"sample too small: {len(rows)}"
        for name, value in _past_the_end(rows).items():
            people, error, ours = LANDINGS_OF_PEOPLE[band][name]
            spread = LANDING_ERRORS * math.hypot(error, ours)
            assert_in_band(value, people - spread, people + spread, label="%s past the end on %d-%d px" % ((name,) + band))


def test_a_reach_passes_its_end_as_a_hand_s():
    _MOTIONS.clear()
    check_a_reach_passes_its_end_as_a_hand_s(_landings(_ours))


def test_the_passing_check_rejects_a_side_stretched_past_the_end():
    """Known-bad: the same landings with the side of the ones past the end stretched, as a hand that passes its end
    would be if it also flew off to the side."""
    _MOTIONS.clear()
    stretched = {band: [(d, a, 3.0 * c if a >= 1.0 else c) for d, a, c in rows]
                 for band, rows in _landings(_ours).items()}
    with pytest.raises(AssertionError):
        check_a_reach_passes_its_end_as_a_hand_s(stretched)


def test_every_correction_leaves_less_than_there_was():
    """What makes the box of ``test_waypoints_stay_inside_a_provable_box`` provable, and the last correction the end of the movement."""
    rng = random.Random(21)
    counts = set()
    for seed in range(40):
        st = style_for_seed(seed)
        for _ in range(60):
            axis = _motion_module._Axis.between(*_endpoints(rng))
            reach = _motion_module._landing(rng, axis, st)
            duration = rng.uniform(MIN_DURATION_MS, 1500.0)
            curve, fixes = _motion_module._draw_strokes(rng, reach, axis, duration, st)
            counts.add(len(fixes))
            assert sum(s.along for s in curve) == pytest.approx(1.0)
            for s in curve + fixes:
                assert 0.0 <= s.start_ms < s.end_ms <= duration + 1e-9
            assert fixes[-1].end_ms == duration
            # none is a jump, and the slow start is the slower of the two strokes along the reach
            for s in fixes:
                assert s.start_ms == 0.0 or s.end_ms - s.start_ms >= 0.5 * st.fix_ms - 1e-9
            slow, fast = (s.along / (s.end_ms - s.start_ms) for s in curve)
            assert slow <= fast

            dx, dy = axis.to_x - reach.to_x, axis.to_y - reach.to_y
            along, across = dx * axis.ux + dy * axis.uy, dx * axis.nx + dy * axis.ny
            left = math.hypot(along, across)
            assert left < st.miss_cap_px
            for s in fixes:
                along, across = along - s.along, across - s.across
                assert math.hypot(along, across) < left
                left = math.hypot(along, across)
            assert left < 1e-9
    assert counts == set(range(1, _motion_module.MAX_FIXES + 1))


def test_a_movement_does_not_start_or_end_with_a_jump():
    """A hand starts from rest and slows down before it presses, so the first event and the last one are short.

    Without the two floors on the length of a stroke in ``_draw_strokes``, one of the two is longer than a tenth of the
    way in 0.9% of the movements (22 of these), up to 312 px in 14 ms. With them it is in 0.07%.
    """
    rng = random.Random(41)
    jumps = 0
    for seed in range(40):
        m = CursorMotion(seed)
        for _ in range(60):
            d = rng.uniform(100.0, 1200.0)
            path = m.path(*_radial(rng, d))
            jumps += max(math.hypot(b.x - a.x, b.y - a.y) for a, b in (path[:2], path[-2:])) > d / 10.0
    assert jumps <= 8, f"{jumps} of 2400 movements start or end with a jump"


# ════════════════════════════════════════════════════════════════════
# 4. the two rates that must not be exactly zero
# ════════════════════════════════════════════════════════════════════


def _rate_corpus(make_path, n_sessions: int = 24, per_session: int = 100):
    """(backtrack fractions, duplicate fractions, runs, per-session means).

    ``make_path`` takes ``(session, rng, x0, y0, x1, y1)`` so both our generator
    and the legacy one can be fed through the identical measurement.
    """
    rng = random.Random(6)
    back: list[float] = []
    dup: list[float] = []
    runs: list[int] = []
    by_session_back: list[float] = []
    by_session_dup: list[float] = []
    for session in range(n_sessions):
        lb, ld = [], []
        for _ in range(per_session):
            x0, y0, x1, y1 = _radial(rng, rng.uniform(20, 1000))
            p = make_path(session, rng, x0, y0, x1, y1)
            if len(p) < 3:
                continue
            keys = [(round(w.x), round(w.y)) for w in p]
            lb.append(backtrack_fraction(p, x0, y0, x1, y1))
            ld.append(duplicate_fraction(keys))
            runs.append(longest_duplicate_run(keys))
        back.extend(lb)
        dup.extend(ld)
        by_session_back.append(_mean(lb))
        by_session_dup.append(_mean(ld))
    return back, dup, runs, by_session_back, by_session_dup


def _backtrack_by_length(make_path, n_sessions: int = 60, per_length: int = 40):
    """The backtracking of each movement, read as a page reads it, under the length it has there; None where the
    movement wanders."""
    rng = random.Random(6)
    by_length: dict[tuple[int, int], list[float | None]] = {length: [] for length in BACKTRACK_BY_LENGTH}
    for session in range(n_sessions):
        for low, high in BACKTRACK_BY_LENGTH:
            for _ in range(per_length):
                p = _as_a_page_reads(make_path(session, rng, *_radial(rng, rng.uniform(low, high))))
                if len(p) < 3:
                    continue
                d = math.hypot(p[-1].x - p[0].x, p[-1].y - p[0].y)
                length = next((k for k in by_length if k[0] <= d < k[1]), None)
                if length is None:
                    continue
                wanders = _path_length(p) >= WANDER * d
                by_length[length].append(None if wanders else backtrack_fraction(p, p[0].x, p[0].y, p[-1].x, p[-1].y))
    return by_length


def _aimed_mean(by_length, length) -> float:
    return _mean([v for v in by_length[length] if v is not None])


_MOTIONS = {}


def _ours(session, _rng, x0, y0, x1, y1):
    m = _MOTIONS.setdefault(session, CursorMotion(session))
    return m.path(x0, y0, x1, y1)


def _legacy(_session, rng, x0, y0, x1, y1):
    return legacy_path(rng, x0, y0, x1, y1)


def _straight(_session, _rng, x0, y0, x1, y1):
    """A strictly monotone path whose every event is a fresh device pixel.

    This is what the planner used to emit: 12000 paths, backtracking fraction
    0.000000 on every one, duplicate fraction exactly 0 on every one. Points are
    spaced ~3 px apart so the reference really does report a fresh device pixel
    every time - otherwise the fixture would fail for its own arithmetic rather
    than demonstrating the property.
    """
    n = max(5, min(40, int(math.hypot(x1 - x0, y1 - y0) / 3.0)))
    return [
        Waypoint(
            x0 + (x1 - x0) * i / (n - 1),
            y0 + (y1 - y0) * i / (n - 1),
            10.0,
            10.0 * i,
        )
        for i in range(n)
    ]


def _one_stroke(_session, rng, x0, y0, x1, y1):
    """One bell of speed along one arc that lands on the target, and on one movement in five a small overshoot at the end:
    what this planner drew before the reach and its corrections, with its tremor."""
    d = math.hypot(x1 - x0, y1 - y0)
    ux, uy, nx, ny = _axis(x0, y0, x1, y1)
    n = max(6, int((140.0 + 125.0 * math.log2(d / 42.0 + 1.0)) / 13.0))
    bow, hump = rng.gauss(0.0, 0.02) * d, (0.03 * d if rng.random() < 0.2 else 0.0)
    out = []
    for i in range(n + 1):
        t = i / n
        s = t * t * t * (10.0 - 15.0 * t + 6.0 * t * t)  # minimum jerk
        noise = 0.35 * math.sin(math.pi * t)
        along = d * s + hump * math.sin(math.pi * max(0.0, t - 0.6) / 0.4) + rng.gauss(0.0, noise)
        across = 4.0 * bow * s * (1.0 - s) + rng.gauss(0.0, noise)
        out.append(Waypoint(x0 + ux * along + nx * across, y0 + uy * along + ny * across, 13.0 if i else 0.0, 13.0 * i))
    return out


def _dithering(_session, rng, x0, y0, x1, y1):
    """A pointer that takes two steps forward and one back, all the way."""
    path = _straight(_session, rng, x0, y0, x1, y1)
    order = [i - 2 * (i // 3) for i in range(3 * len(path) - 6)]
    return [Waypoint(path[k].x, path[k].y, 10.0, 10.0 * i) for i, k in enumerate(order)]


def test_movements_overshoot_and_correct_sometimes_but_not_often():
    _MOTIONS.clear()
    back, _dup, _runs, by_back, _by_dup = _rate_corpus(_ours)
    check_backtrack_rate(back, by_back)
    check_backtracking_is_a_hand_s(_backtrack_by_length(_ours))


def test_no_two_consecutive_events_share_a_pixel():
    _MOTIONS.clear()
    _back, dup, _runs, _by_back, _by_dup = _rate_corpus(_ours)
    check_no_repeated_pixel(dup)


def test_the_points_of_a_movement_are_the_reports_of_the_mouse():
    """One report every REPORT_PERIOD_MS, each at its instant, and only those that moved the pointer.

    The period is the one the engine declares for the mouse
    (`zoom.stealth.input.report_period_ms`, 125 Hz): `getCoalescedEvents()` lists
    the reports that arrived within one frame, and points 9 to 21 ms apart leave
    it at one.
    """
    rng = random.Random(8)
    for seed in range(12):
        style = style_for_seed(seed)
        for i in range(60):
            pts = _endpoints(rng, 1920, 1080)
            seeded = fnv1a(seed, "motion:move:%d" % i) & 0x7FFFFFFF
            sent = _plan(random.Random(seeded), *pts, style)
            # 125 Hz: every point that is sent is at the instant of a report.
            assert all(w.t_ms % 8 == 0 for w in sent), (seed, i, [w.t_ms for w in sent])
            with _every_report():
                every = _plan(random.Random(seeded), *pts, style)
            period = _motion_module.REPORT_PERIOD_MS
            assert [w.t_ms for w in every] == [period * k for k in range(len(every))]
            keys = [(round(w.x), round(w.y)) for w in sent]
            assert all(a != b for a, b in zip(keys, keys[1:]))
            # A report that is not sent had not moved the pointer: it is on the pixel
            # last sent, or on the one the movement ends on.
            moved = {w.t_ms: (round(w.x), round(w.y)) for w in sent}
            last = keys[0]
            for w in every[:-1]:
                if w.t_ms in moved:
                    last = moved[w.t_ms]
                else:
                    assert (round(w.x), round(w.y)) in (last, keys[-1]), (seed, i, w)


def test_the_rate_bands_reject_monotone_progress():
    """Known-bad, low end: a path that never goes back."""
    back, _dup, _runs, by_back, _by_dup = _rate_corpus(_straight, n_sessions=6, per_session=60)
    assert max(back) == 0.0
    with pytest.raises(AssertionError):
        check_backtrack_rate(back, by_back)
    by_length = _backtrack_by_length(_straight)
    assert _aimed_mean(by_length, (700, 1000)) == 0.0
    with pytest.raises(AssertionError):
        check_backtracking_is_a_hand_s(by_length)


def test_the_backtracking_band_rejects_one_stroke_that_lands_on_its_target():
    """Known-bad, low end, and the state this planner was in: on a long movement it almost never came back."""
    by_length = _backtrack_by_length(_one_stroke)
    mean = _aimed_mean(by_length, (700, 1000))
    assert 0.0 < mean < BACKTRACK_BY_LENGTH[700, 1000][1], f"one stroke backtracks {mean:.4f}"
    with pytest.raises(AssertionError):
        check_backtracking_is_a_hand_s(by_length)


def test_the_rate_bands_reject_a_generator_that_does_either_too_much():
    """Known-bad, high end: a pointer that dithers all the way, and the legacy generator, which stalls at the end of each one."""
    by_length = _backtrack_by_length(_dithering)
    # On a short movement it goes back too much; on a long one it never gets there straight enough to be aimed.
    mean = _aimed_mean(by_length, (20, 50))
    assert mean > BACKTRACK_BY_LENGTH[20, 50][2], f"dithering backtracks {mean:.4f}"
    assert all(v is None for v in by_length[700, 1000])
    with pytest.raises(AssertionError):
        check_backtracking_is_a_hand_s(by_length)
    _back, dup, runs, _by_back, _by_dup = _rate_corpus(_legacy, n_sessions=6, per_session=60)
    assert _mean(dup) > 0.050, f"legacy mean duplicate {_mean(dup):.4f}"
    assert min(runs) >= 3, "the legacy tail should stall on every single movement"
    by_length = _backtrack_by_length(_legacy)
    assert _aimed_mean(by_length, (700, 1000)) < BACKTRACK_BY_LENGTH[700, 1000][1]
    with pytest.raises(AssertionError):
        check_backtracking_is_a_hand_s(by_length)
    with pytest.raises(AssertionError):
        check_no_repeated_pixel(dup)


# ════════════════════════════════════════════════════════════════════
# 5. the per-seed difference lives in the shape
# ════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize("dist", [50.0, 200.0, 600.0])
def test_two_sessions_trace_visibly_different_curves(dist):
    within, ratio = _spread_of_the_seeds(int(dist))
    check_a_hand_spreads_its_shapes(within, int(dist))
    if int(dist) in RATIO_BANDS:
        check_two_hands_differ_as_people_do(ratio, int(dist))


@pytest.mark.parametrize("dist", [100, 400, 800])
def test_one_hand_spreads_its_shapes_as_people_do(dist):
    check_a_hand_spreads_its_shapes(_spread_of_the_seeds(dist)[0], dist)


@pytest.mark.parametrize("dist", [50, 200, 800])
def test_the_spread_check_rejects_a_bow_that_only_scales_with_the_travel(dist, monkeypatch):
    """Known-bad: the whole bow at every length, the part each movement draws no wider than the hand's."""
    monkeypatch.setattr(_motion_module, "BOW_HAND", (1.0, 0.0))
    monkeypatch.setattr(_motion_module, "BOW_OWN", (1.0, 0.0))
    with pytest.raises(AssertionError):
        check_a_hand_spreads_its_shapes(shape_spread(lambda _s: None, dist)[0], dist)


def test_two_seeds_are_no_more_alike_than_two_people():
    check_two_seeds_are_not_one_hand(_spread_of_the_seeds(600)[1], 600)


@pytest.mark.parametrize("dist", [50.0, 200.0, 600.0])
def test_the_divergence_check_rejects_a_seed_independent_shape(dist):
    """Known-bad: hand every seed the same style.

    Then the only thing differing between sessions is the per-movement PRNG
    stream - all the variation between movements, none between installs, which
    is the state the generator was in. The ratio must collapse to 1.
    """
    shared = style_for_seed(0)
    _within, ratio = shape_spread(lambda _s: shared, int(dist))
    with pytest.raises(AssertionError):
        check_two_seeds_are_not_one_hand(ratio, dist)


# ════════════════════════════════════════════════════════════════════
# 6. human-plausible output
# ════════════════════════════════════════════════════════════════════


def test_how_unlike_its_corrections_are_in_length_is_the_seed_s():
    """A number of the shape that every hand had alike would tie the hands to one another (page-13). Between the
    120 people of SapiMouse the sd of the log of this one is 0.12 (95% 0.10..0.14), beyond the error of each."""
    own = [getattr(style_for_seed(seed), "fix_spread", None) for seed in range(1000)]
    assert None not in own, "no hand has a number of its own for this: every hand is alike in it"
    logs = [math.log(one) for one in own]
    assert 0.10 <= _sd(logs) <= 0.14, f"sd of the log between seeds {_sd(logs):.3f}"
    assert 0.27 <= math.exp(_pct(logs, 0.5)) <= 0.33, f"median {math.exp(_pct(logs, 0.5)):.3f}"


def test_endpoints_are_exact():
    rng = random.Random(1)
    m = CursorMotion(123)
    for _ in range(300):
        x0, y0, x1, y1 = _endpoints(rng)
        p = m.path(x0, y0, x1, y1)
        assert (p[0].x, p[0].y) == (x0, y0)
        assert (p[-1].x, p[-1].y) == (x1, y1)


def test_the_path_stays_inside_a_corridor_around_the_travel():
    """The replacement for the old strict-monotonicity assertion.

    Progress may now go backwards - see ``check_backtrack_rate`` - but only
    inside a corrective submovement. No waypoint may sit meaningfully before the
    start or beyond the target, which is the property strict monotonicity was
    really there to give. How far a reach can pass its target is what it can miss
    by, a share of the way under the seed's cap.
    """
    rng = random.Random(2)
    for seed in range(6):
        st = style_for_seed(seed)
        m = CursorMotion(seed, style=st)
        for _ in range(80):
            x0, y0, x1, y1 = _radial(rng, rng.uniform(20, 1000))
            d = math.hypot(x1 - x0, y1 - y0)
            ux, uy, _, _ = _axis(x0, y0, x1, y1)
            slack = min(0.9 * d, st.miss_cap_px) + 8.0 * st.tremor_across_px + 1.0
            for w in m.path(x0, y0, x1, y1):
                s = (w.x - x0) * ux + (w.y - y0) * uy
                assert -slack <= s <= d + slack, f"axial position {s:.2f} of {d:.2f}"


def test_waypoints_stay_inside_a_provable_box():
    """A Bezier lies in the convex hull of its control points.

    The knots are offset by at most ``bow_cap_px`` from the line of the reach,
    which ends within ``miss_cap_px`` of the target. A correction never leaves
    more of the miss than there was, so what the corrections have done at any
    instant is at most twice the miss. The tremor adds a Gaussian whose sd is at
    most ``tremor_across_px * (1 + tremor_burst_mult)``; 8 sd is a generous but
    finite envelope. Nothing may leave that box.
    """
    rng = random.Random(3)
    for seed in range(10):
        st = style_for_seed(seed)
        m = CursorMotion(seed, style=st)
        slack = (
            st.bow_cap_px
            + 3.0 * st.miss_cap_px
            + 8.0 * st.tremor_across_px * (1.0 + st.tremor_burst_mult)
            + 1.0
        )
        for _ in range(60):
            x0, y0, x1, y1 = _endpoints(rng)
            p = m.path(x0, y0, x1, y1)
            lo_x, hi_x = min(x0, x1) - slack, max(x0, x1) + slack
            lo_y, hi_y = min(y0, y1) - slack, max(y0, y1) + slack
            for w in p:
                assert lo_x <= w.x <= hi_x
                assert lo_y <= w.y <= hi_y


def _as_a_page_reads(path: list[Waypoint]) -> list[Waypoint]:
    """The movement as a page on a 60 Hz screen gets it: the last point of each frame, whole pixels, and a frame only
    where the pointer moved. One mousemove a frame at most, and people's movements were recorded that way."""
    out: list[Waypoint] = []
    start, i, frame = path[0].t_ms, 0, 0
    last = path[0]
    while i < len(path):
        t = frame * 1000.0 / 60.0
        while i < len(path) and path[i].t_ms - start <= t + 1e-9:
            last = path[i]
            i += 1
        x, y = round(last.x), round(last.y)
        if not out or (x, y) != (out[-1].x, out[-1].y):
            out.append(Waypoint(x, y, 0.0, t))
        frame += 1
    return out


def _detour_buckets(make_path) -> dict[str, list[float]]:
    """Path-length / straight-line ratio, bucketed by movement distance, read as a page reads it."""
    rng = random.Random(4)
    buckets: dict[str, list[float]] = {"short": [], "mid": [], "long": []}
    for _ in range(720):
        d = rng.choice([rng.uniform(8, 50), rng.uniform(50, 400), rng.uniform(400, 1200)])
        x0, y0, x1, y1 = _radial(rng, d)
        p = _as_a_page_reads(make_path(rng, x0, y0, x1, y1))
        if len(p) < 3:
            continue
        buckets["short" if d < 50 else ("mid" if d < 400 else "long")].append(
            _path_length(p) / math.hypot(p[-1].x - p[0].x, p[-1].y - p[0].y)
        )
    return buckets


def test_the_detour_is_a_hand_s_not_a_few_times_and_not_a_ruler_s():
    """Nobody travels 3.9x the distance to move 40 px, or 1.01x every time."""
    motions = [CursorMotion(seed) for seed in range(60)]
    state = {"i": 0}

    def ours(_rng, x0, y0, x1, y1):
        m = motions[state["i"] % len(motions)]
        state["i"] += 1
        return m.path(x0, y0, x1, y1)

    check_detour_is_a_hand_s(_detour_buckets(ours))


def test_detour_check_rejects_the_legacy_generator():
    """Known-bad for ``check_detour_is_a_hand_s``, high end.

    The legacy knot box is padded by a fixed 80 px on every side, so a short
    movement is dominated by the padding: measured mean detour on sub-50 px
    moves is 4.3x, with individual paths over 11x.
    """
    with pytest.raises(AssertionError):
        check_detour_is_a_hand_s(_detour_buckets(legacy_path))


def test_detour_check_rejects_one_stroke_that_lands_on_its_target():
    """Known-bad for ``check_detour_is_a_hand_s``, low end: 1.01x on every sweep is a ruler."""
    buckets = _detour_buckets(lambda rng, *ends: _one_stroke(None, rng, *ends))
    assert _mean(buckets["long"]) < 1.03
    with pytest.raises(AssertionError):
        check_detour_is_a_hand_s(buckets)


def test_step_count_and_duration_stay_inside_the_stated_envelope():
    rng = random.Random(5)
    for seed in range(8):
        m = CursorMotion(seed)
        for _ in range(100):
            x0, y0, x1, y1 = _endpoints(rng, 1920, 1080)
            p = m.path(x0, y0, x1, y1)
            assert 1 <= len(p) <= MAX_STEPS + 1
            if len(p) == 1:  # sub-pixel nudge
                assert total_ms(p) == 0.0
                continue
            assert MIN_DURATION_MS <= total_ms(p) <= MAX_DURATION_MS
            assert p[0].dt_ms == 0.0
            assert all(w.dt_ms > 0.0 for w in p[1:])
            assert all(w.t_ms >= 0.0 for w in p)
    # A long movement that rests: the rest is part of the movement, so the envelope holds with it too.
    rested = 0
    for seed in range(40):
        m = CursorMotion(seed)
        for k in range(40):
            p = m.path(60.0, 80.0 + k, 1860.0, 1000.0 - k)
            assert total_ms(p) <= MAX_DURATION_MS
            rested += max(w.dt_ms for w in p[1:]) >= STOP_SHORTEST_MS
    assert rested >= 40, "%d of 1600 long movements rest, too few to say the envelope holds with a rest" % rested


_DURATION_DISTANCES = (25.0, 100.0, 400.0, 1200.0)


def test_duration_grows_with_distance():
    """Fitts, not a constant second.

    The legacy generator takes ~1.0 s for a 3 px move and ~1.0 s for a 1338 px
    move, which makes implied speed scale with distance - backwards.
    """
    m = CursorMotion(77)
    means = [
        _mean([total_ms(m.path(100.0, 400.0, 100.0 + d, 400.0)) for _ in range(150)])
        for d in _DURATION_DISTANCES
    ]
    check_duration_grows_with_distance(means)


def test_duration_check_rejects_the_legacy_generator():
    """Known-bad for ``check_duration_grows_with_distance``.

    Measured on this transcription: 1003.0 ms at 25 px and 1003.0 ms at
    1200 px. Not "approximately constant" - identical.
    """
    rng = random.Random(77)
    means = [
        _mean([total_ms(legacy_path(rng, 100.0, 400.0, 100.0 + d, 400.0)) for _ in range(40)])
        for d in _DURATION_DISTANCES
    ]
    with pytest.raises(AssertionError):
        check_duration_grows_with_distance(means)


def _nudges(change=lambda style: style) -> list[float]:
    out = []
    for seed in range(120):
        m = CursorMotion(seed, style=change(style_for_seed(seed)))
        out += [total_ms(m.path(400.0, 300.0, 408.0, 306.0)) for _ in range(3)]
    return out


def test_a_nudge_is_short():
    check_a_nudge_is_short(_nudges())


def test_the_nudge_check_rejects_a_start_up_time_paid_in_full():
    """Known-bad: the start-up part of the duration law whole at every distance, as it is on a reach."""
    with pytest.raises(AssertionError):
        check_a_nudge_is_short(_nudges(lambda style: dataclasses.replace(style, tremor_full_px=1e-6)))


def test_implied_speed_stays_in_a_human_envelope():
    """Fast enough to be a person in a hurry, slow enough to be a person.

    Mean speed over a whole movement, in px/s. A hand peaks in the low
    thousands on a big sweep, so a mean in the low thousands is the ceiling and
    anything above it is a hand that does not exist.

    Deliberately has NO known-bad arm: the legacy generator passes this. It is a
    plausibility floor and ceiling, not a discriminator, and saying so is worth
    more than a test that pretends otherwise.
    """
    rng = random.Random(8)
    speeds: list[float] = []
    for seed in range(8):
        m = CursorMotion(seed)
        for _ in range(120):
            x0, y0, x1, y1 = _endpoints(rng)
            d = math.hypot(x1 - x0, y1 - y0)
            if d < 20:
                continue
            speeds.append(d / (total_ms(m.path(x0, y0, x1, y1)) / 1000.0))
    speeds.sort()
    assert speeds[-1] < 3500.0, f"top mean speed {speeds[-1]:.0f} px/s"
    assert 300.0 < speeds[len(speeds) // 2] < 1500.0, f"median {speeds[len(speeds) // 2]:.0f} px/s"


def test_degenerate_moves():
    m = CursorMotion(9)
    same = m.path(300.0, 300.0, 300.0, 300.0)
    assert same == [Waypoint(300.0, 300.0, 0.0, 0.0)]
    sub = m.path(300.0, 300.0, 300.2, 300.1)
    assert len(sub) == 1 and (sub[0].x, sub[0].y) == (300.2, 300.1)
    two = m.path(300.0, 300.0, 302.0, 301.0)
    assert len(two) >= 2
    assert (two[0].x, two[0].y) == (300.0, 300.0)
    assert (two[-1].x, two[-1].y) == (302.0, 301.0)


def test_negative_and_offscreen_coordinates_are_handled():
    m = CursorMotion(10)
    p = m.path(-40.0, 12.0, 2200.0, -300.0)
    assert (p[0].x, p[0].y) == (-40.0, 12.0)
    assert (p[-1].x, p[-1].y) == (2200.0, -300.0)
    assert MIN_DURATION_MS <= total_ms(p) <= MAX_DURATION_MS


# ────────────────────────────────────────────────────────────────────
# style ranges, derived from the source rather than restated
# ────────────────────────────────────────────────────────────────────
#
# An earlier version of this test copied every draw range out of
# ``style_for_seed`` and re-asserted it with ad-hoc padding (the module drew
# bow_frac from 0.008..0.045 and the test allowed 0.005..0.05). Written from
# the same head as the code, on the same day, it could not catch a range
# change: widen a range in the module and the padded copy still passes;
# narrow it and nothing notices either. It restated the numbers, it did not
# check them.
#
# What replaces it is two things that cannot be written from memory:
#
#   * the ranges are PARSED out of ``style_for_seed`` and each field is
#     checked against its own draw call. A range change in the module is a
#     range change in the test, automatically, with no second copy to update.
#     The draws must also FILL the parsed range, which is what catches a value
#     that is drawn wide and then silently clamped narrow somewhere else.
#   * the fields that are not a direct draw (they are computed from locals)
#     are checked as PROPERTIES - orderings, and the mathematical requirement
#     that the Beta speed density have both shape parameters above 1 so speed
#     is zero at both ends. No number from the module appears in them.
#
# Every dataclass field must fall into one of those two arms, so a new field
# cannot be added without a decision about how it is checked.


class _Unsupported(Exception):
    """style_for_seed grew an expression this derivation cannot evaluate."""


_MATH_CONSTS = {"pi": math.pi, "e": math.e, "tau": math.tau}


def _iv(node, env):
    """The interval of values ``node`` can take. Raises on anything unknown.

    Deliberately total-or-loud: an expression this cannot evaluate is a
    failure, not a field that quietly drops out of the check. That is the
    whole failure mode being fixed here.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return (float(node.value), float(node.value))
    if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == "math" and node.attr in _MATH_CONSTS):
        v = _MATH_CONSTS[node.attr]
        return (v, v)
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise _Unsupported(f"unknown name {node.id!r}")
        return env[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        lo, hi = _iv(node.operand, env)
        return (-hi, -lo)
    if isinstance(node, ast.BinOp):
        a, b = _iv(node.left, env), _iv(node.right, env)
        if isinstance(node.op, ast.Add):
            return (a[0] + b[0], a[1] + b[1])
        if isinstance(node.op, ast.Sub):
            return (a[0] - b[1], a[1] - b[0])
        if isinstance(node.op, ast.Mult):
            prods = [x * y for x in a for y in b]
            return (min(prods), max(prods))
        raise _Unsupported(f"binary op {type(node.op).__name__}")
    if isinstance(node, ast.Call):
        fn = node.func
        if isinstance(fn, ast.Attribute) and fn.attr in ("uniform", "randint"):
            return (_iv(node.args[0], env)[0], _iv(node.args[1], env)[1])
        if isinstance(fn, ast.Name) and fn.id in ("min", "max"):
            parts = [_iv(a, env) for a in node.args]
            pick = min if fn.id == "min" else max
            return (pick(p[0] for p in parts), pick(p[1] for p in parts))
        raise _Unsupported(f"call {ast.dump(fn)[:60]}")
    raise _Unsupported(ast.dump(node)[:80])


def _iv_or_tuple(node, env):
    if isinstance(node, ast.Tuple):
        return [_iv(e, env) for e in node.elts]
    return _iv(node, env)


def _scan_assignments(stmts, env, guarded=False):
    """Build the local environment, statement by statement.

    A reassignment inside an ``if`` is hulled with the value it may keep, so a
    guarded correction widens the interval rather than replacing it.
    """
    for st in stmts:
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            name = st.targets[0].id
            try:
                value = _iv_or_tuple(st.value, env)
            except _Unsupported:
                # A local that is not a number - the Random instance itself,
                # say. Skipped rather than fatal, because a FIELD that depends
                # on it still fails loudly: the name will be missing from the
                # environment when the constructor call is evaluated.
                env.pop(name, None)
                continue
            prev = env.get(name)
            if guarded and isinstance(prev, tuple) and isinstance(value, tuple):
                value = (min(prev[0], value[0]), max(prev[1], value[1]))
            env[name] = value
        elif isinstance(st, ast.If):
            _scan_assignments(st.body, env, guarded=True)
            _scan_assignments(st.orelse, env, guarded=True)


def style_bounds():
    """(bounds, exact) derived from the source of ``style_for_seed``.

    ``bounds`` maps every constructor field to the interval it can take - a
    single ``(lo, hi)``, or a list of them for a tuple field. ``exact`` is the
    subset that is a single literal draw, where the interval is not merely
    sound but tight, so those may additionally be required to FILL it.

    Nothing here is a number copied out of the module. Change a range in
    ``style_for_seed`` and this changes with it; add a field and it is covered
    automatically; write an expression this cannot evaluate and the test says
    so by name instead of skipping the field.
    """
    src = Path(_motion_module.__file__)
    fn = next(
        n for n in ast.walk(ast.parse(src.read_text(encoding="utf-8")))
        if isinstance(n, ast.FunctionDef) and n.name == "style_for_seed"
    )
    env: dict[str, object] = {}
    _scan_assignments(fn.body, env)
    call = next(
        n for n in ast.walk(fn)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        and n.func.id == "MotionStyle"
    )
    bounds: dict[str, object] = {}
    exact: dict[str, str] = {}
    for kw in call.keywords:
        if kw.arg is None:
            raise _Unsupported("**kwargs in the MotionStyle call")
        bounds[kw.arg] = _iv_or_tuple(kw.value, env)
        if (isinstance(kw.value, ast.Call) and isinstance(kw.value.func, ast.Attribute)
                and kw.value.func.attr in ("uniform", "randint")):
            exact[kw.arg] = kw.value.func.attr
    return bounds, exact


_STYLE_SEEDS = list(range(400)) + [0, 2**31 - 1, -7]


def test_every_style_field_is_covered_by_a_derived_bound():
    """No field may slip past the range check, whoever adds it."""
    bounds, exact = style_bounds()
    assert set(bounds) == set(MotionStyle.__dataclass_fields__), (
        f"missing: {sorted(set(MotionStyle.__dataclass_fields__) - set(bounds))}; "
        f"stale: {sorted(set(bounds) - set(MotionStyle.__dataclass_fields__))}"
    )
    # If the parser ever stopped recognising the draw form, every field would
    # fall out of `exact` and the fill check below would pass vacuously.
    assert len(exact) > 0.6 * len(bounds), (
        f"only {len(exact)} of {len(bounds)} fields parsed as a direct draw"
    )


def test_every_style_draw_lands_inside_its_own_source_range():
    """Whatever a seed draws must land inside the range the module declares."""
    bounds, _ = style_bounds()
    for seed in _STYLE_SEEDS:
        s = style_for_seed(seed)
        for field, bound in bounds.items():
            value = getattr(s, field)
            pairs = zip(value, bound) if isinstance(bound, list) else [(value, bound)]
            for v, (lo, hi) in pairs:
                assert lo - 1e-9 <= v <= hi + 1e-9, (
                    f"seed {seed}: {field}={v!r} outside [{lo}, {hi}]"
                )


def test_every_direct_style_draw_actually_fills_its_range():
    """A range that is declared wide and used narrow is a fiction.

    Only the fields whose bound is exact - a single literal draw - are asked
    to fill it; a bound derived through ``min()`` and addition is sound but
    not tight, so demanding it be filled would assert something untrue.
    """
    bounds, exact = style_bounds()
    styles = [style_for_seed(seed) for seed in _STYLE_SEEDS]
    for field, kind in exact.items():
        lo, hi = bounds[field]
        values = [getattr(s, field) for s in styles]
        if kind == "randint":
            for v in values:
                assert isinstance(v, int), f"{field}={v!r} is not an int"
            assert min(values) == int(lo) and max(values) == int(hi), (
                f"{field} never draws its endpoints: {min(values)}..{max(values)}"
            )
            continue
        span = hi - lo
        assert min(values) < lo + 0.15 * span, f"{field} never approaches its floor"
        assert max(values) > hi - 0.15 * span, f"{field} never approaches its ceiling"


def test_the_style_bounds_are_derived_and_not_restated():
    """Guard on the guard: the derivation must read the module, not a copy."""
    bounds, _ = style_bounds()
    assert bounds, "no bounds derived at all"
    # Every bound is a real interval, and no field is bounded by (-inf, inf).
    for field, bound in bounds.items():
        for lo, hi in (bound if isinstance(bound, list) else [bound]):
            assert lo <= hi, (field, lo, hi)
            assert math.isfinite(lo) and math.isfinite(hi), (field, lo, hi)


def test_computed_style_fields_satisfy_their_properties():
    """The claims that are properties, stated without restating any number.

    ``ease_a_*`` and ``ease_r_*`` bound the Beta speed density drawn per
    movement, ``v(t) = t^(a-1) (1-t)^(b-1)`` with ``b = a * r``. Those
    requirements are mathematical, not stylistic: both shape parameters above
    1, so speed is zero at both ends instead of infinite acceleration at the
    start, and a speed peak that stays off both ends of the movement for every
    corner of the range a session can draw from.
    """
    lo_hi_pairs = sorted(
        name[:-3] for name in MotionStyle.__dataclass_fields__
        if name.endswith("_lo") and name[:-3] + "_hi" in MotionStyle.__dataclass_fields__
    )
    assert lo_hi_pairs, "no _lo/_hi ranges found - the naming convention moved"

    for seed in _STYLE_SEEDS:
        s = style_for_seed(seed)
        # Any range a session draws from must be a range, not a point or an
        # inversion. Derived from the field names, so a new pair is covered.
        for stem in lo_hi_pairs:
            lo, hi = getattr(s, stem + "_lo"), getattr(s, stem + "_hi")
            assert lo < hi, f"seed {seed}: {stem}_lo={lo} is not below {stem}_hi={hi}"
        for a in (s.ease_a_lo, s.ease_a_hi):
            for rr in (s.ease_r_lo, s.ease_r_hi):
                b = a * rr
                assert a > 1.0 and b > 1.0, (seed, a, b)
                peak = (a - 1.0) / (a + b - 2.0)
                assert 0.20 < peak < 0.70, (seed, a, rr, peak)
        # The knot base positions are the session's characteristic control
        # polygon: sorted, strictly interior, and one per possible knot.
        assert len(s.knot_base) == len(s.bow_base) == 3
        assert list(s.knot_base) == sorted(s.knot_base)
        assert all(0.0 < k < 1.0 for k in s.knot_base)
        assert s.knots <= len(s.knot_base)


# ════════════════════════════════════════════════════════════════════
# 7. pure and offline
# ════════════════════════════════════════════════════════════════════


def test_module_imports_nothing_but_stdlib_arithmetic():
    """No Playwright, no network, no filesystem, no clock.

    Checked on the source rather than at runtime, so a lazily imported module
    inside a function body is caught too.

    ⛔ TWO RELATIVE IMPORTS ARE ALLOWED. `..seedmix`, since 38.34.0: the module
    used to keep its own copy of the seed mixer to stand alone, and that copy
    was one of three (`invisible_core/seedmix.py`). And `.._floats`: the sum
    and the base-2 logarithm that are the same on every Python (`sum()` and
    `math.log2()` are not), kept in one place for every seeded module rather
    than copied into each. What standing alone was protecting is purity, so
    both are held to the same rule below.
    """
    from invisible_core import _floats, seedmix

    src = Path(_motion_module.__file__)
    tree = ast.parse(src.read_text(encoding="utf-8"))
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if (node.level, node.module) not in {(2, "seedmix"), (2, "_floats")}:
                    pytest.fail(f"relative import of {node.module!r} - the module must stand alone")
                continue
            mods.add((node.module or "").split(".")[0])
    assert mods <= {"__future__", "math", "random", "bisect", "dataclasses"}, mods
    mixer = ast.parse(Path(seedmix.__file__).read_text(encoding="utf-8"))
    mixer_mods = {(n.module or "") for n in ast.walk(mixer) if isinstance(n, ast.ImportFrom)}
    mixer_mods |= {a.name for n in ast.walk(mixer) if isinstance(n, ast.Import) for a in n.names}
    assert mixer_mods <= {"__future__"}, mixer_mods
    floats = ast.parse(Path(_floats.__file__).read_text(encoding="utf-8"))
    floats_mods = {(n.module or "").split(".")[0] for n in ast.walk(floats) if isinstance(n, ast.ImportFrom)}
    floats_mods |= {a.name.split(".")[0] for n in ast.walk(floats) if isinstance(n, ast.Import) for a in n.names}
    assert floats_mods <= {"__future__", "math", "decimal", "typing"}, floats_mods
    forbidden = ("open(", "socket", "requests", "urllib", "time.", "os.", "subprocess")
    for path in (src, Path(seedmix.__file__), Path(_floats.__file__)):
        text = path.read_text(encoding="utf-8")
        body = "\n".join(
            line for line in text.splitlines() if not line.lstrip().startswith(("#", "*"))
        )
        for token in forbidden:
            assert token not in body, f"{token!r} has no business in a pure planner ({path.name})"


def test_generation_is_free_of_ambient_state():
    """Two interpreters' worth of global RNG churn must not change the output."""
    random.seed(1)
    a = [CursorMotion(555).path(0.0, 0.0, 800.0, 600.0) for _ in range(5)]
    for _ in range(1000):
        random.random()
    random.seed(999)
    b = [CursorMotion(555).path(0.0, 0.0, 800.0, 600.0) for _ in range(5)]
    assert a == b
