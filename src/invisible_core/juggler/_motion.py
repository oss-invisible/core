"""Cursor motion planning - per-session mouse trajectories, in pure Python.

Why this lives here and not in the engine
-----------------------------------------
The trajectory the cursor follows between two points is a *shape*, and a shape
built out of hardcoded constants is an invariant: it is byte-for-byte the same
curve family for every movement, of every session, of every install of this
package. Anything that can be measured once can then be recognised forever, and
worse, it links every account a single user runs. So every number that decides
what a path looks like is drawn from the session seed instead of being written
in the source: the arm geometry, the number of control knots, the easing, the
duration law, the sampling interval, the tremor and its anisotropy, how far and
to which side a reach misses, how the hand corrects it, and how often two events
land on the same device pixel.

Two seeds therefore produce measurably different *families* of paths, not just
different samples from one family. The same seed reproduces byte-identical
paths, because seed-reproducibility is a documented property of this package
and callers rely on it (``InvisiblePlaywright(seed=42)``).

Design notes worth keeping
--------------------------
* **Noise is zero-mean.** Tremor is drawn from ``gauss(0, sigma)``. A non-zero
  mean puts a systematic drift on every waypoint of every path ever produced,
  which is both a bug and a signature.
* **Noise is genuinely two-dimensional.** Tremor has an *along-travel* and an
  *across-travel* component with independent draws and their own scales, so the
  displacement covariance of a movement has two non-negligible eigenvalues. A
  tremor applied on a single direction is rank-1: every displacement in the
  movement is parallel to one vector, which is a one-line test to detect. It
  also leaves a whole screen axis noiseless whenever the movement happens to be
  horizontal or vertical, and an exactly noiseless axis lies on an analytic
  curve that can be solved from a handful of samples and used to predict the
  rest of the stream.
* **What the mouse adds is white, and grows with the speed.** On SapiMouse the
  error of a cubic through the four reports around one has the autocorrelation of
  independent noise on the points (-0.79, 0.37, -0.09 at 8 ms), not that of a
  slow swing of the hand, and it grows from a third of a pixel at rest to 1.5 px
  at 40 px a report (2.6 px once a frame). It is put on each report where the
  report is born, from the instant the sensor is read at and from the count of
  pixels it reads, both zero for a mouse at rest. How much of it there is comes
  from the seed, log-normally: people are not all as hard to predict.
* **Every interior waypoint is displaced.** Not a random subset: a subset means
  a knowable fraction of the emitted points sit *exactly* on the underlying
  analytic curve, which is the same break in a slower form.
* **Tremor remembers itself.** A hand is a mass: where it is at one event
  decides where it can be 10 ms later. Independent draws make the pointer zigzag
  at the rate of the events, which no arm does. The noise is exponentially
  correlated, over a time drawn from the seed, and exact for uneven intervals.
* **A movement is a reach and its corrections** (Meyer et al. 1988). A hand
  throws the pointer near the target in one fast stroke and brings it home with
  slower ones. MEASURED on 23,000 movements of 120 people (SapiMouse, 2026-12):
  the reach lasts about as long at every distance and ends at 91% of the way, 5%
  of it to one side; what a longer movement adds is corrections. One stroke
  stretched over the whole movement, landing on the target, gave a path ten
  times straighter than theirs and a speed without a tail. So the reach misses
  on every movement, by an amount and on a side that come from the seed. Some
  land past the target and are pulled back: a generator whose axial progress is
  monotone in 100.000% of its paths is as recognisable as one that always drifts
  the same way. The corrections overlap, so the pointer does not stop between
  two of them, except in the movements where the hand rests: it stops, looks
  and starts again, most often after a reach that passed its end. One
  correction then waits for the strokes before it, and the reports come 100 ms
  or more apart (``_rest_ms``).
* **A hand that holds a button down is steadier.** On 3,800 drags of the same
  people the path is 0.59 times as wide as on their moves, and from 0.39 to 0.82
  between one person and another. How much is drawn from the seed.
* **The speed of a stroke is bell-shaped and drawn per movement.** Speed is zero
  at both ends, peaks somewhere near the middle, and the peak position is random
  per movement inside a per-seed sub-range. A single fixed easing is an
  invariant even when the positions differ; an easing that starts at maximum
  speed also implies infinite initial acceleration, which no hand does.
* **Duration follows a Fitts-style law**, so a long movement takes longer than a
  short one. A constant duration makes implied speed scale with distance, which
  is backwards. The part that does not depend on the difficulty, getting the
  hand going, fades out on a nudge: people take 130 ms for 10-20 px, 400 ms for
  a hundred and 630 ms for a thousand.
* **The points are the reports of the mouse.** A mouse reports on its own
  period (`REPORT_PERIOD_MS`, the value the engine reads too) and only when it
  has moved: every point sits on a multiple of the period, and a point on the
  pixel already reported is not sent. In SapiMouse (120 users, browser mouse
  events, https://ms.sapientia.ro/~manyi/sapimouse/sapimouse.zip) the share of
  consecutive move events that repeat a position is 0 for the median user and
  for the upper quartile.
* **The per-seed difference lives in the SHAPE.** Fine timing does not survive
  dispatch (a scheduler quantises short sleeps), so a generator whose sessions
  differ only in tempo differs in nothing observable. The arm geometry below -
  a per-seed pivot direction that decides which way a stroke bows, given its
  direction on screen - is what makes two seeds trace visibly different curves
  between the same two points.

The module is pure: no Playwright, no network, no filesystem, no clock. Every
property it claims is verifiable with arithmetic alone - which is exactly what
lets ``tests/test_motion.py`` check its statistics without launching a browser.
"""

from __future__ import annotations

import math
import random
from bisect import bisect_left
from dataclasses import dataclass

from .._floats import erf as exact_erf, exact_sum, log as exact_log, log2 as exact_log2
from ..seedmix import fnv1a

__all__ = [
    "MotionStyle",
    "Waypoint",
    "CursorMotion",
    "style_for_seed",
    "MIN_STEPS",
    "MAX_STEPS",
    "REPORT_PERIOD_MS",
    "MIN_DURATION_MS",
    "MAX_DURATION_MS",
    "SAMPLE_FLOOR_MS",
]


#: How unevenly one seed's mouse reports against another's: log-normal. With the spread of the two sds it multiplies, the
#: seeds differ by about as much as the participants of SapiMouse do. The median is the highest that keeps the exits from
#: a 42x20 box in people's band: at 1.5 the prediction error would be people's and the pointer would leave the box in 9
#: movements of 100 instead of 6.4.
REPORT_NOISE_MEDIAN = 1.2
REPORT_NOISE_SIGMA = 0.2

#: The report period of the mouse, in ms: 125 Hz, the default rate of a USB mouse. The points of a movement are sampled
#: on it, and the engine groups the points of a frame by it (`zoom.stealth.input.report_period_ms`, which
#: `prefs/desktop.py` declares without loading this package; a test holds the two equal).
REPORT_PERIOD_MS = 8


# ───────────────────────── hard bounds ─────────────────────────
# These are deliberately NOT per-seed: they are the envelope inside which every
# seed must land, and the tests assert them. A generator that is unpredictable
# but implausible is worse than a constant one.
MIN_STEPS = 2
MIN_DURATION_MS = 40.0
MAX_DURATION_MS = 2000.0
MAX_STEPS = int(MAX_DURATION_MS) // REPORT_PERIOD_MS

#: The fastest two pointer events can legitimately be apart: one report period. Below this is a rate the mouse does not have.
SAMPLE_FLOOR_MS = float(REPORT_PERIOD_MS)

#: The most corrections one movement can have. A safety limit, not part of the shape.
MAX_FIXES = 5
#: The number of corrections varies between the movements of one hand, more than the room left for them
#: says: what one takes is log-normal around the hand's `fix_ms`. How widely differs between hands: the sd of
#: the log is itself log-normal over the seeds, around FIX_SPREAD_MEDIAN, FIX_SPREAD_SIGMA being how far people
#: are from one another (0.12, 95% 0.10..0.14, beyond the 0.07 of error of each one's own; SapiMouse, 120
#: people, 23,000 movements).
FIX_SPREAD_MEDIAN = 0.3
FIX_SPREAD_SIGMA = 0.12

# ───────────────────────── where a reach lands ─────────────────────────
# Fitted to the people of SapiMouse: on half of the participants, checked on the other half. Whether the reach passes its
# end, how far along and how far to the side are one draw, because in a hand the two lengths go together, more so on a
# short travel, and both shrink against the travel as it grows. ``at = ln(D / 300)``, D held to LANDING_D, and a pair is
# (value at 300 px, change per unit of ``at``). The coefficients are not the raw ones of the people: what the curve, the
# corrections, the tremor and the page's frames add to a path was taken off, so that the path read from a page lands as
# theirs do.
LANDING_D = (80.0, 1500.0)
#: A movement of the client is always aimed: its way is under this many times the line between its ends (SapiMouse, where
#: a longer way is a hand that wanders before it aims). A reach whose landing alone would make the way longer is not a
#: reach, and is drawn again: what is left are people's aimed movements, on which the landing is checked.
AIMED_WAY = 1.34
#: The log-odds of passing the end.
PAST_ODDS = (-1.083, -0.235)


@dataclass(frozen=True)
class _Miss:
    """The reaches that pass their end, or those that stop short of it.

    The spreads inside one hand and the tie of the two lengths differ between people by less than the error of each
    one's own (SapiMouse, sd of the logs of the two spreads 0.00..0.07 beyond an error of 0.15..0.25, of the tie
    0.05..0.08 beyond 0.11..0.16), so they are of every hand. The level of each length differs, and is the seed's."""

    along: tuple[float, float]  # median of ln(|along| / D)
    along_sd: tuple[float, float]  # between the movements of one hand
    across: tuple[float, float]  # median of ln(across / D)
    across_sd: tuple[float, float]
    together: tuple[float, float]  # correlation of the two
    hand_along: float  # sd of the median of ln |along| between hands
    hand_across: float  # the same, across
    hand_together: float  # correlation of those two between hands


PAST_MISS = _Miss(along=(-1.740, -0.980), along_sd=(1.324, -0.295), across=(-2.042, -1.003),
                  across_sd=(1.273, -0.332), together=(0.530, -0.231),
                  hand_along=0.17, hand_across=0.16, hand_together=0.50)
SHORT_MISS = _Miss(along=(-1.652, -0.330), along_sd=(1.201, 0.035), across=(-2.825, -0.235),
                   across_sd=(1.295, -0.073), together=(0.335, 0.181),
                   hand_along=0.27, hand_across=0.18, hand_together=0.58)
#: The sd of the log-odds of passing the end between hands.
PAST_HAND = 0.43

# ───────────────────────── how wide one hand's shapes spread ─────────
# Fitted to the aimed movements of SapiMouse at 50, 100, 200, 400 and 800 px: the mean distance between two movements
# of one hand and of two hands, shapes turned on the line from start to end, and the typical distance off that line. Half
# of the participants gave the four numbers below, the other half checked them. A share of the bow that rises with the
# travel as D^2 / (D^2 + knee^2), as (share at a long travel, knee px): BOW_HAND of the part that is the same at every
# movement of a hand, BOW_OWN of the part each movement draws. Under the shortest travel the landing was read at, the
# miss shrinks in proportion to the travel. Neither is read under SHORTEST_FIT, the shortest travel fitted: below it the
# two shares and the shrink stay what they are there.
SHORTEST_FIT = 50.0
BOW_HAND = (0.86, 165.0)
BOW_OWN = (4.5, 100.0)


def _by_travel(pair: tuple[float, float], dist: float) -> float:
    share, knee = pair
    dist = max(dist, SHORTEST_FIT)
    return share * (dist * dist / (dist * dist + knee * knee))

# ───────────────────────── where a hand rests ─────────────────────────
# A hand stops, looks and starts again: a rest of 100 ms or more near the end, one of the movement's own strokes done and
# the next not begun. Fitted to the same half of the people of SapiMouse (a movement's last rest, within 20 px or a fifth
# of its length of its end).
#: The log-odds of one hand resting: (value at 1 px, change per unit of ln D). The median hand rests in .09 of its
#: movements around 20 px, .12 around 200, .15 around 500 and .19 around 1000.
STOP_ODDS = (-2.981, 0.204)
#: The sd of those log-odds between hands.
STOP_HAND = 0.66
#: Added to them by how the reach landed. People rest after .22 of the reaches that passed their end, .16 of those short
#: of it and .07 of those on it, against .16 of all; these terms are set where the generator, read the same way, comes to
#: .24, .19 and .01, against .15.
STOP_PAST, STOP_SHORT, STOP_ON = 0.05, 0.02, -0.40
#: The share of movements whose strokes already rest that long with no rest drawn, read on the strokes themselves.
STOP_IN_STROKES = 0.045
#: The share of the rests that come farther from the end than 20 px or a fifth of the length, after a reach that landed
#: far from it, read on the strokes: the odds above are of the rests nearer than that, so this many more are drawn.
STOP_FAR = 0.33
#: The share of the rests that are at the end of the reach; the others are after one of the corrections.
STOP_AT_REACH = 0.38
#: How long: the shortest rest, then a log-normal over it. The median rest of a hand is log-normal between hands around
#: the first value with the sd of its log the second; between the movements of one hand the sd of the log of the time
#: over the shortest is the third. Nothing over STOP_LONGEST_MS is one movement.
STOP_SHORTEST_MS, STOP_LONGEST_MS = 100.0, 1000.0
STOP_MEDIAN_MS = 145.0
STOP_HAND_MS, STOP_SPREAD_MS = 0.14, 1.08
#: Sets the stream of the rest apart from the one of the movement it is forked from.
_REST_STREAM = 0x5E57

# Below this the movement is a sub-pixel nudge and gets a single waypoint.
_EPS = 1e-9


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


# ───────────────────────── per-session style ─────────────────────────


def _normal_quantile(u: float) -> float:
    """The z a standard normal stays below with probability ``u``: bisection on the error function of ``_floats``. Not the C
    library's, whose last bit differs from machine to machine and would take the hand of a seed with it."""
    lo, hi = -8.0, 8.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if 0.5 * (1.0 + exact_erf(mid / math.sqrt(2.0))) < u else (lo, mid)
    return lo


@dataclass(frozen=True)
class MotionStyle:
    """The shape parameters of one session. All of it is drawn from the seed.

    Every field below replaces something that used to be a literal. The ranges
    are picked so that two installs are very unlikely to share a shape, while
    every single sample still reads as a hand moving a mouse.
    """

    # ── control polygon ────────────────────────────────────────────────
    # Number of interior control knots -> Bezier degree 2..4. 1 = a flick that
    # barely curves, 3 = a lazy arcing sweep. Above 3 the curve starts folding
    # back on itself and no hand does that.
    knots: int
    # Where those knots sit along the travel, as fractions. This is a per-SEED
    # base position, not a fresh uniform draw per movement: a session that
    # re-rolled the whole control polygon every time would have all its
    # between-movement variation and no between-session variation, which is the
    # opposite of what is wanted. ``knot_wobble`` is the per-movement spread
    # around the base.
    knot_base: tuple[float, ...]
    knot_wobble: float
    # Per-knot bow magnitude, order 1, per-seed. Signs may differ between knots,
    # which is what turns a plain arc into a gentle S.
    bow_base: tuple[float, ...]
    # Sideways bow scale: a fraction of the travel, plus a small absolute term
    # that keeps short movements from collapsing onto the straight line (if the
    # bow is purely proportional then every session draws the same near-straight
    # 40 px stroke and short movements carry no per-session information at all).
    # A padding measured purely *in pixels* instead makes short moves detour
    # several times their own distance, which is the giveaway it looks like; the
    # knee below fades the absolute term out under ~1 knee-length.
    bow_frac: float
    bow_abs_px: float
    bow_knee_px: float
    # Arm geometry. A stroke pivots about a joint, so which way it bows is not a
    # free coin flip per movement - it follows from the direction of travel
    # relative to the pivot. ``pivot_angle`` is where that joint sits for this
    # session; ``pivot_strength`` is how much of the bow it dictates, the rest
    # being drawn per movement. This is the field that makes two seeds trace
    # different curves between the SAME two points.
    pivot_angle: float
    pivot_strength: float
    # Handedness of the leftover random part (signed mean, in sd units). Kept
    # well under 1 sd so the sign still flips regularly.
    bow_bias: float
    # Absolute limit on the bow, so a full-screen sweep cannot sail off-screen.
    # Also gives a provable bound on the path box via the Bezier convex hull.
    # Soft, because a clamp would pile the wide bows of the sweeps on one value.
    bow_cap_px: float
    # Below this distance the movement is a flick and uses a single knot.
    short_move_px: float
    # ── timing ─────────────────────────────────────────────────────────
    # Duration law  T = a * gain + b * log2(dist / w + 1), a Fitts law whose
    # intercept has the gain of the tremor (``_reach_gain``): whole on a reach,
    # little on a nudge. The intercept holds the slow start and the reach itself,
    # which last about as long at every distance, so it is above the classic
    # 100..250 ms and the slope is below the classic 100..200 ms per bit.
    target_w_px: float
    fitts_a_ms: float
    fitts_b_ms: float
    # Per-movement multiplicative spread on that duration - nobody moves at a
    # constant tempo all session.
    dur_jitter: float
    # Velocity profile family, of every stroke. Speed density is
    # t^(a-1) * (1-t)^(b-1) with a drawn in [ease_a_lo, ease_a_hi] and b = a * r,
    # r in [ease_r_lo, ease_r_hi], both redrawn per movement. Keeping a,b > 1
    # forces zero speed at both ends (no infinite initial acceleration); the
    # ranges keep the speed peak, which sits at (a-1)/(a+b-2), between roughly
    # 0.14 and 0.68 of the stroke - never at the very first step, never at the
    # last.
    ease_a_lo: float
    ease_a_hi: float
    ease_r_lo: float
    ease_r_hi: float
    # ── tremor ─────────────────────────────────────────────────────────
    # sd of the across-travel component in px, and the along/across ratio. Both
    # components are drawn independently for every interior waypoint, so the
    # displacement cloud of one movement is an ellipse rather than a line.
    tremor_across_px: float
    tremor_aniso: float
    # Distance at which the tremor reaches full amplitude, and the start-up time
    # of the duration law its full length. A short nudge is a placement, not a
    # reach: it carries less tremor in absolute terms. Without
    # this the tremor is a fixed number of pixels, so a 10 px move ends up
    # travelling half as far again as the straight line - the same "detour
    # several times the distance" tell that a pixel-sized bow produces.
    tremor_full_px: float
    # Occasional larger flicker on top of the base tremor: probability and the
    # multiple of the base sd it adds. This is what gives the residual the
    # heavy tail a hand has, without a subset of points being left noiseless.
    tremor_burst_p: float
    tremor_burst_mult: float
    # Exponent of the sin() window that scales the tremor along the movement.
    # The window vanishes at both ends, which is both realistic (you are precise
    # where you aim) and what keeps the endpoints exact.
    tremor_shape: float
    # How long the tremor remembers itself, as the time in which its correlation
    # falls to 1/e.
    tremor_tau_ms: float
    # ── what the mouse adds ────────────────────────────────────────────
    # A report does not read the hand at the report's own instant: sd of how far
    # off it is, which moves the point along the travel by the speed times it.
    read_lag_ms: float
    # sd along the travel of the point of a report that is one pixel from its
    # neighbours, and the across/along ratio of it; both grow with the square
    # root of the speed. Everything here is zero for a mouse at rest.
    count_noise_px: float
    count_noise_aniso: float
    # Where this seed's mouse stands among mice for how uneven it is, 0..1: ``report_noise`` is born from it.
    noise_rank: float
    # Where this seed's hand stands among hands for how unlike its corrections are in length: ``fix_spread`` is born from it.
    fix_spread_rank: float
    # Where this seed's hand stands among hands for how often it rests and for how long: see ``_rest_ms``.
    stop_rank: float
    stop_ms_rank: float
    # ── the reach and its corrections ───────────────────────────────────
    # Where the reach lands, see ``_landing``. The three ranks say where this
    # seed's hand stands among hands, 0..1: for how often it passes its end, for
    # how far along it lands and for how far to the side. ``miss_angle``
    # decides the side of the miss as ``pivot_angle`` does the side of the bow,
    # and it is a draw of its own: with one angle for the two they always add up,
    # and the path opens like a trumpet. The cap is a soft limit on the whole miss.
    past_rank: float
    aside_rank: float
    miss_angle: float
    miss_cap_px: float
    long_rank: float
    reach_ms: float
    reach_jitter: float
    # Before the reach the pointer is already creeping: the typical share of the
    # duration it does so, and of the way that takes.
    creep_time: float
    creep_way: float
    # One correction: how long it takes, what share of the miss it leaves behind
    # on average, and how much of the stroke before it can still be running when it
    # starts.
    fix_ms: float
    fix_miss: float
    fix_overlap: float
    # With a button down: the share of the bow and of the miss that is left. A
    # drag is a little wider than this share of a move, because the cap of the
    # miss and the tremor stay as they are.
    held_share: float

    def __post_init__(self) -> None:
        # Two values the ranks give, born once with the style and read from it. Derived, so not fields of their own.
        # ``report_noise``: this seed's mouse against the client's, it multiplies ``read_lag_ms`` and
        # ``count_noise_px``. Log-normal over the seeds, ``noise_rank`` being its quantile.
        object.__setattr__(self, "report_noise",
                           REPORT_NOISE_MEDIAN * math.exp(REPORT_NOISE_SIGMA * _normal_quantile(self.noise_rank)))
        # ``fix_spread``: how widely the time one correction takes differs between this seed's movements, the sd of
        # its log. Log-normal over the seeds, ``fix_spread_rank`` being its quantile.
        object.__setattr__(self, "fix_spread",
                           FIX_SPREAD_MEDIAN * math.exp(FIX_SPREAD_SIGMA * _normal_quantile(self.fix_spread_rank)))
        # The z of the two ranks of how it rests.
        object.__setattr__(self, "stop_z", _normal_quantile(self.stop_rank))
        object.__setattr__(self, "stop_ms_z", _normal_quantile(self.stop_ms_rank))
        # The z of the three ranks of where its reaches land.
        object.__setattr__(self, "past_z", _normal_quantile(self.past_rank))
        object.__setattr__(self, "long_z", _normal_quantile(self.long_rank))
        object.__setattr__(self, "aside_z", _normal_quantile(self.aside_rank))


def style_for_seed(seed: int) -> MotionStyle:
    """Draw one session's shape parameters from the session seed."""
    # int31, as this generator always seeded: see `seedmix`.
    r = random.Random(fnv1a(seed, "motion:style") & 0x7FFFFFFF)

    # Three base knot positions, one per possible knot, kept apart so a 3-knot
    # session gets an early/middle/late polygon rather than three coincident
    # points. Sorted, and strictly inside (0, 1).
    knot_base = (
        r.uniform(0.12, 0.38),
        r.uniform(0.38, 0.62),
        r.uniform(0.62, 0.88),
    )
    # First knot always bows one way; the later ones may bow back, which is what
    # produces a gentle S instead of a plain arc for some sessions.
    bow_base = (
        r.uniform(0.55, 1.45),
        r.uniform(-0.70, 1.45),
        r.uniform(-0.70, 1.45),
    )

    # Velocity-profile family: a sub-window of the plausible range, so two
    # sessions do not merely draw different samples, they draw from different
    # sub-ranges. Width is itself random.
    a_lo = r.uniform(2.69, 3.12)
    a_hi = a_lo + r.uniform(1.68, 1.91)
    r_lo = r.uniform(0.874, 1.19)
    r_hi = r_lo + r.uniform(0.531, 1.46)

    creep_time = r.uniform(0.108, 0.368)
    creep_way = r.uniform(0.335, 0.871)

    return MotionStyle(
        knots=r.randint(1, 3),
        knot_base=knot_base,
        knot_wobble=r.uniform(0.02, 0.07),
        bow_base=bow_base,
        bow_frac=r.uniform(0.13, 0.262),
        bow_abs_px=r.uniform(3.42, 14.4),
        bow_knee_px=r.uniform(30.0, 90.0),
        pivot_angle=r.uniform(0.0, 2.0 * math.pi),
        pivot_strength=r.uniform(0.55, 0.82),
        bow_bias=r.uniform(-0.35, 0.35),
        bow_cap_px=r.uniform(140.0, 300.0),
        short_move_px=r.uniform(40.0, 90.0),
        target_w_px=r.uniform(28.0, 56.0),
        fitts_a_ms=r.uniform(215.0, 510.0),
        fitts_b_ms=r.uniform(45.4, 144.0),
        dur_jitter=r.uniform(0.183, 0.223),
        ease_a_lo=a_lo,
        ease_a_hi=a_hi,
        ease_r_lo=r_lo,
        ease_r_hi=r_hi,
        tremor_across_px=r.uniform(0.201, 0.727),
        tremor_aniso=r.uniform(0.35, 0.95),
        tremor_full_px=r.uniform(70.0, 190.0),
        tremor_burst_p=r.uniform(0.028, 0.112),
        tremor_burst_mult=r.uniform(1.5, 2.8),
        tremor_shape=r.uniform(0.60, 1.60),
        past_rank=r.uniform(0.01, 0.99),
        miss_cap_px=r.uniform(127.0, 255.0),
        long_rank=r.uniform(0.01, 0.99),
        reach_ms=r.uniform(290.0, 402.0),
        reach_jitter=r.uniform(0.372, 0.62),
        creep_time=creep_time,
        creep_way=creep_way,
        fix_ms=r.uniform(227.0, 505.0),
        fix_miss=r.uniform(0.58, 2.43),
        fix_overlap=r.uniform(0.238, 0.806),
        tremor_tau_ms=r.uniform(20.0, 80.0),
        held_share=r.uniform(0.20, 0.70),
        aside_rank=r.uniform(0.01, 0.99),
        miss_angle=r.uniform(0.0, 2.0 * math.pi),
        read_lag_ms=r.uniform(0.4, 1.0),
        count_noise_px=r.uniform(0.2, 0.4),
        count_noise_aniso=r.uniform(0.1, 0.5),
        # The last draws of the list, so that they move no other trait of a seed; a new one goes after them.
        # No seed is past the 1st or 99th in a hundred.
        noise_rank=r.uniform(0.01, 0.99),
        fix_spread_rank=r.uniform(0.01, 0.99),
        stop_rank=r.uniform(0.01, 0.99),
        stop_ms_rank=r.uniform(0.01, 0.99),
    )


# ───────────────────────── geometry helpers ─────────────────────────


def _bezier_point(ctrl: list[tuple[float, float]], t: float) -> tuple[float, float]:
    """De Casteljau. Degree is 2..4 here, so the O(n^2) form is free."""
    pts = ctrl
    while len(pts) > 1:
        pts = [
            (
                pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t,
                pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t,
            )
            for i in range(len(pts) - 1)
        ]
    return pts[0]


def _arc_table(
    ctrl: list[tuple[float, float]], n: int
) -> tuple[list[float], list[float]]:
    """Sample the curve uniformly in t and return (t values, cumulative length)."""
    ts = [i / (n - 1) for i in range(n)]
    pts = [_bezier_point(ctrl, t) for t in ts]
    cum = [0.0]
    for i in range(1, n):
        cum.append(cum[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
    return ts, cum


def _t_at_arclen(ts: list[float], cum: list[float], s: float) -> float:
    """Invert the arc-length table: linear interpolation between samples."""
    total = cum[-1]
    if total <= _EPS:
        return 0.0
    s = _clamp(s, 0.0, total)
    j = bisect_left(cum, s)
    if j <= 0:
        return ts[0]
    if j >= len(cum):
        return ts[-1]
    span = cum[j] - cum[j - 1]
    f = 0.0 if span <= _EPS else (s - cum[j - 1]) / span
    return ts[j - 1] + (ts[j] - ts[j - 1]) * f


def _profile_table(a: float, b: float, n: int = 65) -> list[float]:
    """Cumulative (normalised) distance profile for a Beta-shaped speed density.

    Speed density  v(t) = t^(a-1) * (1-t)^(b-1)  with a, b > 1: zero at both
    ends, single interior peak at (a-1)/(a+b-2). Integrating gives a monotone
    S(t) with S(0)=0 and S(1)=1 exactly.
    """
    ts = [i / (n - 1) for i in range(n)]
    dens = [(t ** (a - 1.0)) * ((1.0 - t) ** (b - 1.0)) for t in ts]
    cum = [0.0]
    for i in range(1, n):
        cum.append(cum[-1] + 0.5 * (dens[i] + dens[i - 1]) * (ts[i] - ts[i - 1]))
    total = cum[-1]
    if total <= _EPS:  # unreachable for a,b > 1, but never divide by zero
        return [i / (n - 1) for i in range(n)]
    out = [c / total for c in cum]
    out[-1] = 1.0
    return out


def _profile_at(table: list[float], u: float) -> float:
    """Interpolate the cumulative profile at u in [0, 1]."""
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    x = u * (len(table) - 1)
    i = int(x)
    if i >= len(table) - 1:
        return table[-1]
    return table[i] + (table[i + 1] - table[i]) * (x - i)


# ───────────────────────── the path ─────────────────────────


@dataclass(frozen=True)
class Waypoint:
    """One synthetic mousemove.

    ``dt_ms`` is how long to wait *before* dispatching this point (0 for the
    first); ``t_ms`` is the same schedule expressed as elapsed time from the
    start of the movement, for callers that prefer to correct their own drift.
    """

    x: float
    y: float
    dt_ms: float
    t_ms: float


@dataclass(frozen=True)
class _Axis:
    """The straight line from start to end, and the frame built on it.

    Every stage below places points as "so far along the travel, so far to the
    side of it", so the unit tangent and normal are computed once here rather
    than being threaded through six signatures as four loose floats.
    """

    from_x: float
    from_y: float
    to_x: float
    to_y: float
    dist: float
    ux: float
    uy: float
    nx: float
    ny: float

    @classmethod
    def between(cls, from_x: float, from_y: float,
                to_x: float, to_y: float) -> "_Axis":
        dx, dy = to_x - from_x, to_y - from_y
        dist = math.hypot(dx, dy)
        ux, uy = dx / dist, dy / dist
        return cls(float(from_x), float(from_y), float(to_x), float(to_y),
                   dist, ux, uy, -uy, ux)

    def at(self, along: float, across: float) -> tuple[float, float]:
        return (self.from_x + self.ux * along + self.nx * across,
                self.from_y + self.uy * along + self.ny * across)


@dataclass(frozen=True)
class _Stroke:
    """One submovement: a way in the frame of the travel, covered between two instants."""

    start_ms: float
    end_ms: float
    along: float
    across: float
    waits: bool = False  # the hand rests before it, see ``_rest_ms``

    def done_at(self, prof: list[float], tm: float) -> float:
        """The share of this stroke that is behind the pointer at ``tm``."""
        return _profile_at(prof, (tm - self.start_ms) / (self.end_ms - self.start_ms))


# ── the stages, in the order _plan calls them ─────────────────────────────
#
# THE ORDER IS PART OF THE CONTRACT. Every stage draws from the same rng, so
# moving one past another changes every path for every seed - and `with_jitter`
# differencing depends specifically on the tremor drawing the same numbers whether
# it is shown or not, so that switching it off leaves the rest of the stream
# untouched and the two runs can be subtracted point by point. Extracting these
# was checked against 576 recorded cases and 16135 waypoints for bit-identical
# output.

def _swing(axis: _Axis, angle: float) -> float:
    """Which way an arm that turns about a joint at ``angle`` throws a stroke along ``axis``, -1..1."""
    return -(math.cos(angle) * axis.nx + math.sin(angle) * axis.ny)


def _reach_gain(axis: _Axis, st: MotionStyle) -> float:
    """How much of a reach this movement is: 1 from ``tremor_full_px`` on, less on a nudge."""
    return min(1.0, math.sqrt(axis.dist / st.tremor_full_px))


def _near_gain(dist: float, floor: float = 0.0) -> float:
    """The share left of a length of the hand on a travel under the shortest one the landing was read at.

    In proportion to the travel, or to ``floor`` under it. Across the travel the tremor follows the miss, floor
    SHORTEST_FIT: it is what makes a short movement as wide as a hand's. Along the travel the tremor and the count
    noise of the reports have no floor: with one, an aimed movement of 8-50 px goes a longer way than people's
    (SapiMouse, MouseMoveCoalescing 7eec8ce). The count noise across the travel keeps its size.
    """
    return min(1.0, max(dist, floor) / LANDING_D[0])


def _landing(rng: random.Random, axis: _Axis, st: MotionStyle, share: float = 1.0) -> _Axis:
    """The straight line of the reach: from the start to where it lands, which is near the target and not on it.

    ``share`` is what is left of the miss: less than 1 with a button down."""
    at = exact_log(_clamp(axis.dist, *LANDING_D) / 300.0)

    def by_length(pair: tuple[float, float]) -> float:
        return pair[0] + pair[1] * at

    odds = math.exp(-(by_length(PAST_ODDS) + PAST_HAND * st.past_z))
    while True:
        past = rng.random() < 1.0 / (1.0 + odds)
        miss = PAST_MISS if past else SHORT_MISS
        # With D held to LANDING_D the spreads stay over 0.7 and the correlation in 0..0.85.
        z1, z2 = rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0)
        rho, tie = by_length(miss.together), miss.hand_together
        along = math.exp(by_length(miss.along) + by_length(miss.along_sd) * z1 + miss.hand_along * st.long_z)
        across = math.exp(by_length(miss.across)
                          + by_length(miss.across_sd) * (rho * z1 + math.sqrt(1.0 - rho * rho) * z2)
                          + miss.hand_across * (tie * st.long_z + math.sqrt(1.0 - tie * tie) * st.aside_z))
        side = (st.pivot_strength * _swing(axis, st.miss_angle)
                + (1.0 - st.pivot_strength) * rng.gauss(st.bow_bias, 1.0))
        if not past:
            # No draw puts the landing behind the start.
            along = -along / math.sqrt(math.sqrt(1.0 + along * along * along * along))
        # The way there and from there to the end, in shares of D.
        if math.hypot(1.0 + along, across) + math.hypot(along, across) < AIMED_WAY:
            break
    scale = share * axis.dist * _near_gain(axis.dist, SHORTEST_FIT)
    along *= scale
    across = math.copysign(across, side) * scale
    # A limit and not a clamp, of a high order: it leaves the tail people have and stops only what is far past it.
    wide = math.hypot(along, across) / st.miss_cap_px
    size = math.sqrt(math.sqrt(1.0 + wide * wide * wide * wide))
    return _Axis.between(axis.from_x, axis.from_y,
                         *axis.at(axis.dist + along / size, across / size))


def _control_polygon(rng: random.Random, axis: _Axis, st: MotionStyle,
                     share: float = 1.0) -> list[tuple[float, float]]:
    """Knots near their per-seed axial positions, displaced across the travel.

    How far, and on which side, is mostly decided by the session's arm
    geometry: a stroke swinging about a joint at ``pivot_angle`` bows away from
    that joint, so the same two endpoints give one session a left-hand arc and
    another a right-hand one. That is deterministic given the direction of
    travel, which is exactly why it separates sessions instead of averaging out
    over movements. ``share`` is what is left of the bow, as in ``_landing``.
    """
    swing = _swing(axis, st.pivot_angle)
    hand = st.pivot_strength * swing + (1.0 - st.pivot_strength) * st.bow_bias  # the same at every movement
    amp_scale = (st.bow_frac * share * axis.dist
                 + st.bow_abs_px * axis.dist / (axis.dist + st.bow_knee_px))

    whole, own = _by_travel(BOW_HAND, axis.dist) * hand, _by_travel(BOW_OWN, axis.dist) * (1.0 - st.pivot_strength)

    n_knots = 1 if axis.dist < st.short_move_px else st.knots
    axial = sorted(
        _clamp(st.knot_base[j] + rng.gauss(0.0, st.knot_wobble), 0.04, 0.96)
        for j in range(n_knots)
    )
    ctrl = [(axis.from_x, axis.from_y)]
    for j, u in enumerate(axial):
        mag = st.bow_base[j]
        amp = amp_scale * mag * (whole + own * rng.gauss(0.0, 1.0))
        amp /= math.hypot(1.0, amp / st.bow_cap_px)
        # Written as (ux * dist) * u, NOT ux * (dist * u), and not via
        # ``axis.at``. Floating-point multiplication is not associative, so the
        # two group differently in the last bit - which is enough to change a
        # rounded pixel and, through it, every downstream draw. Caught by a
        # 576-case golden comparison during the extraction of these stages,
        # having looked exactly like a safe tidy-up.
        ctrl.append((axis.from_x + axis.ux * axis.dist * u + axis.nx * amp,
                     axis.from_y + axis.uy * axis.dist * u + axis.ny * amp))
    ctrl.append((axis.to_x, axis.to_y))
    return ctrl


def _movement_duration(rng: random.Random, axis: _Axis, st: MotionStyle,
                       target_w: float | None) -> float:
    """Fitts, fed the WIDTH of the thing being hit.

    The generator cannot derive that width from two points. Until 2026-07-26 it
    always used the per-seed default, so a stroke to a 20 px control and one to
    a 200 px control took the same time - the law was implemented and then fed
    a constant. The planner knows the box; passing it is giving the model a
    fact, not taking over its pacing.
    """
    w = float(target_w) if target_w and target_w > 0 else st.target_w_px
    bits = exact_log2(axis.dist / w + 1.0)
    # Log-normal spread, not Gaussian-with-a-floor: strictly positive so it
    # needs no clamp (a clamp piles probability mass on one exact value), and
    # measured human movement times are right-skewed anyway.
    duration = (st.fitts_a_ms * _reach_gain(axis, st) + st.fitts_b_ms * bits) * math.exp(
        rng.gauss(0.0, st.dur_jitter))
    return _clamp(duration, MIN_DURATION_MS, MAX_DURATION_MS)


def _sample_times(duration: float) -> list[float]:
    """When each sample is taken: every report of the mouse, from the start to the report that ends the movement.

    The mouse reports on its own period and not when the hand likes, so every instant is a multiple of
    `REPORT_PERIOD_MS` and the movement ends on a report: `duration` is rounded to a whole number of periods, at least
    `MIN_STEPS` of them.
    """
    n = max(MIN_STEPS, min(MAX_STEPS, round(duration / REPORT_PERIOD_MS)))
    return [float(i * REPORT_PERIOD_MS) for i in range(n + 1)]


def _small_share(rng: random.Random, typical: float) -> float:
    """A part of a whole: most often under ``typical``, now and then well over it, never a half."""
    x = rng.expovariate(1.0 / typical)
    return x / (1.0 + 2.0 * x)


def _rest_share(past: float, dist: float, st: MotionStyle) -> float:
    """The share of this hand's movements of ``dist`` px that rest, when the reach lands ``past`` px past the end."""
    side = STOP_PAST if past >= 1.0 else STOP_SHORT if past <= -1.0 else STOP_ON
    odds = STOP_ODDS[0] + STOP_ODDS[1] * exact_log(max(dist, 1.0)) + side + STOP_HAND * st.stop_z
    return 1.0 / (1.0 + math.exp(-odds))


def _rest_ms(rng: random.Random, reach: _Axis, axis: _Axis, st: MotionStyle) -> float:
    """How long the hand rests during this movement, 0 for one without a rest."""
    past = (reach.to_x - axis.to_x) * axis.ux + (reach.to_y - axis.to_y) * axis.uy
    drawn = _rest_share(past, axis.dist, st)
    if rng.random() >= (drawn - STOP_IN_STROKES) / (1.0 - STOP_IN_STROKES) / (1.0 - STOP_FAR):
        return 0.0
    median = STOP_MEDIAN_MS * math.exp(STOP_HAND_MS * st.stop_ms_z) - STOP_SHORTEST_MS
    over = max(median, 1.0) * math.exp(rng.gauss(0.0, STOP_SPREAD_MS))
    return min(STOP_SHORTEST_MS + over, STOP_LONGEST_MS)


def _draw_strokes(rng: random.Random, reach: _Axis, axis: _Axis, duration: float,
                  st: MotionStyle, rest_rng: random.Random | None = None) -> tuple[list[_Stroke], list[_Stroke]]:
    """The strokes of the movement on its clock: the two along the reach, and the corrections.

    The reach has a length of its own, so what grows with the duration is the
    number of corrections. The strokes along the reach carry shares of its
    curve; a correction carries pixels.

    With ``rest_rng``, one correction waits for everything before it to end, at
    the end of the reach or after an earlier correction, and ``rest_rng`` draws
    which. The movement then ends after ``duration`` if too little of it is left.
    """
    creep = duration * _small_share(rng, st.creep_time)
    room = duration - creep
    length = st.reach_ms * math.exp(rng.gauss(0.0, st.reach_jitter))
    length *= room / math.hypot(length, room)  # however short the movement, some of it is left to the corrections
    slow = _small_share(rng, st.creep_way)
    # It lasts into the reach, and long enough not to be the faster of the two.
    curve = [_Stroke(0.0, creep + length * max(rng.random(), slow / (1.0 - slow)), slow, 0.0),
             _Stroke(creep, creep + length, 1.0 - slow, 0.0)]

    dx, dy = axis.to_x - reach.to_x, axis.to_y - reach.to_y
    along, across = dx * axis.ux + dy * axis.uy, dx * axis.nx + dy * axis.ny
    room -= length
    each = st.fix_ms * math.exp(rng.gauss(0.0, st.fix_spread))  # what one correction takes in this movement
    n = max(1, min(MAX_FIXES, int(room / each + rng.random())))
    parts = [math.exp(rng.gauss(0.0, st.reach_jitter)) for _ in range(n)]
    total = exact_sum(parts)
    fixes = []
    start, stop = creep, creep + length
    # The correction the rest comes before: the first one, or one of the later ones.
    waits = 0
    if rest_rng is not None:
        waits = 1 if n == 1 or rest_rng.random() < STOP_AT_REACH else 2 + int(rest_rng.random() * (n - 1))
    rest_at, late = 0.0, 0.0
    for i, part in enumerate(parts, 1):
        over = rng.random()  # drawn with or without a rest, so that the rest moves no other draw
        if i == waits:
            rest_at = start = stop
        else:
            start = stop - st.fix_overlap * over * (stop - start)
        if i < n:
            stop += room * part / total
            # It stops short more often than it crosses over, a little off the
            # line, and never leaves more than there was.
            k, q = rng.gauss(st.fix_miss, st.fix_miss), rng.gauss(0.0, st.fix_miss)
            size = math.hypot(1.0, math.hypot(k, q))
            left = (along * k - across * q) / size, (across * k + along * q) / size
        else:
            stop, left = duration + late, (0.0, 0.0)
        if i == waits and stop - rest_at < 0.5 * st.fix_ms:
            # A correction after a rest cannot start over the stroke before it: it takes its time after.
            late += rest_at + 0.5 * st.fix_ms - stop
            stop = rest_at + 0.5 * st.fix_ms
        # With little time left a correction starts earlier, over the stroke
        # before it, and does not become a jump: a hand slows down before it presses.
        start = max(rest_at, min(start, stop - 0.5 * st.fix_ms))
        fixes.append(_Stroke(start, stop, along - left[0], across - left[1], i == waits))
        along, across = left
    return curve, fixes


def _sample_curve(ctrl: list[tuple[float, float]], times: list[float],
                  axis: _Axis, prof: list[float], curve: list[_Stroke],
                  fixes: list[_Stroke], pace: float = 1.0) -> list[tuple[float, float, float]]:
    """Walk the curve by ARC LENGTH, not by parameter, and add the corrections.

    Sampling a Bezier at even parameter steps clusters points where the curve
    is tightly wound; the velocity profile is only a velocity profile if the
    distance covered follows it.

    The report at ``tm`` reads the strokes at ``tm * pace``.
    """
    n_arc = max(24, min(240, int(axis.dist / 3.0) + 8))
    ts, cum = _arc_table(ctrl, n_arc)
    length = cum[-1]

    raw: list[tuple[float, float, float]] = []
    last = len(times) - 1
    for i, tm in enumerate(times):
        if i == 0:
            raw.append((axis.from_x, axis.from_y, 0.0))
            continue
        if i == last:
            raw.append((axis.to_x, axis.to_y, tm))
            continue
        way = exact_sum(s.along * s.done_at(prof, tm * pace) for s in curve)
        px, py = _bezier_point(ctrl, _t_at_arclen(ts, cum, way * length))
        for s in fixes:
            w = s.done_at(prof, tm * pace)
            px += axis.ux * s.along * w + axis.nx * s.across * w
            py += axis.uy * s.along * w + axis.ny * s.across * w
        raw.append((px, py, tm))
    return raw


def _arrival_ms(raw: list[tuple[float, float, float]]) -> float:
    """The first report of the last stay on the pixel the path ends on."""
    end = (round(raw[-1][0]), round(raw[-1][1]))
    i = len(raw) - 1
    while i > 1 and (round(raw[i - 1][0]), round(raw[i - 1][1])) == end:
        i -= 1
    return raw[i][2]


def _apply_tremor(rng: random.Random, raw: list[tuple[float, float, float]],
                  axis: _Axis, st: MotionStyle, duration: float) -> None:
    """Two independent components on every interior waypoint, in place.

    Drawn whether `with_jitter` shows it or not, so both runs share the rng stream
    and can be differenced point by point. That is how the zero-mean property and
    the tremor covariance are measured at all.
    """
    reach_px = st.tremor_across_px * _reach_gain(axis, st)
    across_px = reach_px * _near_gain(axis.dist, SHORTEST_FIT)
    along_px = reach_px * _near_gain(axis.dist) * st.tremor_aniso
    a_off, c_off = rng.gauss(0.0, 1.0), rng.gauss(0.0, 1.0)
    before = 0.0
    for i in range(1, len(raw) - 1):
        px, py, tm = raw[i]
        keep = math.exp(-(tm - before) / st.tremor_tau_ms)
        fresh = math.sqrt(1.0 - keep * keep)
        before = tm
        a_off = keep * a_off + fresh * rng.gauss(0.0, 1.0)
        c_off = keep * c_off + fresh * rng.gauss(0.0, 1.0)
        if rng.random() < st.tremor_burst_p:
            a_off += fresh * rng.gauss(0.0, st.tremor_burst_mult)
            c_off += fresh * rng.gauss(0.0, st.tremor_burst_mult)
        w = math.sin(math.pi * (tm / duration)) ** st.tremor_shape
        raw[i] = (px + axis.ux * a_off * along_px * w + axis.nx * c_off * across_px * w,
                  py + axis.uy * a_off * along_px * w + axis.ny * c_off * across_px * w, tm)


def _apply_report_noise(rng: random.Random, path: list[tuple[float, float, float]],
                        clean: list[tuple[float, float, float]], st: MotionStyle) -> None:
    """What the mouse adds to every interior report of ``path``, in place: white, and growing with the speed.

    A report reads the sensor at an instant of its own, so its point is where the hand was a little before or after
    the report's time; and the counts of a report come out more unevenly the more of them there are. The speed is
    the one of ``clean``, the path without the tremor. LAST of the drawing stages.

    It never takes a report farther past the end, along the way from the first point to the last, than the report
    already was: a movement passes its target where the hand passed it, not where a report was read. What would go
    farther is mirrored back, so that no reports pile up on the line through the end.
    """
    (sx, sy, _), (tx, ty, _) = clean[0], clean[-1]
    length = math.hypot(tx - sx, ty - sy)
    ax, ay = ((tx - sx) / length, (ty - sy) / length) if length > 0.0 else (0.0, 0.0)
    near = _near_gain(length)
    for i in range(1, len(path) - 1):
        vx = (clean[i + 1][0] - clean[i - 1][0]) / 2.0
        vy = (clean[i + 1][1] - clean[i - 1][1]) / 2.0
        late = rng.gauss(0.0, st.read_lag_ms * st.report_noise) / REPORT_PERIOD_MS
        speed = math.hypot(vx, vy)
        sd = st.count_noise_px * st.report_noise * math.sqrt(speed)
        along, across = rng.gauss(0.0, sd * near), rng.gauss(0.0, sd * st.count_noise_aniso)
        ux, uy = (vx / speed, vy / speed) if speed > 0.0 else (0.0, 0.0)
        px, py, tm = path[i]
        nx, ny = px + vx * late + ux * along - uy * across, py + vy * late + uy * along + ux * across
        over = (nx - tx) * ax + (ny - ty) * ay - max((px - tx) * ax + (py - ty) * ay, 0.0)
        if over > 0.0:
            nx, ny = nx - 2.0 * ax * over, ny - 2.0 * ay * over
        path[i] = (nx, ny, tm)


def _moved(raw: list[tuple[float, float, float]]) -> list[int]:
    """Which reports moved the pointer: a point on the pixel already reported is not sent.

    The last one is always among them, replacing a point that had already reached its pixel.
    """
    kept: list[int] = []
    keys: list[tuple[int, int]] = []
    for i, (px, py, _tm) in enumerate(raw):
        key = (round(px), round(py))
        if keys and key == keys[-1]:
            if i != len(raw) - 1:
                continue
            # The endpoint is not negotiable: drop the point it repeats.
            kept.pop()
            keys.pop()
        kept.append(i)
        keys.append(key)
    return kept


def _collapse_duplicate_pixels(raw: list[tuple[float, float, float]]) -> list[Waypoint]:
    """The waypoints of the reports that moved the pointer, see ``_moved``.

    The final waypoint always carries the exact endpoint.
    """
    out: list[Waypoint] = []
    prev_t = 0.0
    for i in _moved(raw):
        px, py, tm = raw[i]
        out.append(Waypoint(px, py, tm - prev_t, tm))
        prev_t = tm
    return out


def _plan(
    rng: random.Random,
    from_x: float,
    from_y: float,
    to_x: float,
    to_y: float,
    st: MotionStyle,
    *,
    with_jitter: bool = True,
    target_w: float | None = None,
    held: bool = False,
) -> list[Waypoint]:
    """Build one path, as a pipeline of the stages above.

    ``rng`` supplies every per-movement draw, and the stage order is the draw
    order - see the note above the stages before reordering anything. The rest
    draws from a stream of its own, so a movement without one is what it would be
    if no hand ever rested.

    ``with_jitter=False`` returns the same path with the tremor switched off
    and nothing else changed: same control polygon, same schedule, same
    strokes.
    """
    # Sub-pixel move: a single event at the target. Anything else would emit
    # several mousemoves that all land on the same device pixel.
    if (math.hypot(to_x - from_x, to_y - from_y) < _EPS
            or (round(from_x) == round(to_x) and round(from_y) == round(to_y))):
        return [Waypoint(float(to_x), float(to_y), 0.0, 0.0)]

    axis = _Axis.between(from_x, from_y, to_x, to_y)
    share = st.held_share if held else 1.0

    reach = _landing(rng, axis, st, share)
    ctrl = _control_polygon(rng, reach, st, share)
    fork = random.Random()
    fork.setstate(rng.getstate())
    rest_rng = random.Random(fork.getrandbits(64) ^ _REST_STREAM)
    rest = _rest_ms(rest_rng, reach, axis, st)
    times = _sample_times(min(_movement_duration(rng, axis, st, target_w), MAX_DURATION_MS - rest))
    duration = times[-1]
    ease_a = rng.uniform(st.ease_a_lo, st.ease_a_hi)
    prof = _profile_table(ease_a, ease_a * rng.uniform(st.ease_r_lo, st.ease_r_hi))
    curve, fixes = _draw_strokes(rng, reach, axis, duration, st, rest_rng if rest > 0.0 else None)
    if fixes[-1].end_ms > duration:
        times = _sample_times(fixes[-1].end_ms)
        duration = times[-1]

    raw = _sample_curve(ctrl, times, axis, prof, curve, fixes)
    # A hand gets to the pixel before it has finished moving, and a mouse says nothing about what is left: the movement's
    # time is the one up to the last report, so the strokes run on the slower clock that brings them there at its end.
    # Sent at the end instead, it made movements end on a rest of 100 ms and a step of 1 px far more often than people's.
    pace = _arrival_ms(raw) / duration
    if pace < 1.0:
        raw = _sample_curve(ctrl, times, axis, prof, curve, fixes, pace)
    shaken = list(raw)
    _apply_tremor(rng, shaken, axis, st, duration)
    path = list(shaken if with_jitter else raw)
    _apply_report_noise(rng, path, raw, st)
    if rest > 0.0:
        rest_at = next(f.start_ms for f in fixes if f.waits)
        path = _hold_still(path, shaken, rest_at / min(pace, 1.0), rest)
    return _collapse_duplicate_pixels(path)


def _hold_still(path: list[tuple[float, float, float]], hand: list[tuple[float, float, float]], at: float,
                rest: float) -> list[tuple[float, float, float]]:
    """The samples after ``at`` come later, so that the report after it is ``rest`` ms after the one before.

    A mouse at rest says nothing: it reads the same point at every report until the hand moves again, and none of
    those is sent. The reports around the end of a stroke are already apart, so what is added is the rest less their
    gap. The gap is read on ``hand``, the samples with their tremor whether or not it is sent, so that the schedule is
    the same either way. Never past the longest movement.
    """
    moved = _moved(hand)
    gap = next((hand[i][2] - hand[j][2] for j, i in zip(moved, moved[1:]) if hand[i][2] > at), None)
    if gap is None:
        return path
    still = round((rest - gap) / REPORT_PERIOD_MS)
    still = max(0, min(still, int((MAX_DURATION_MS - path[-1][2]) / REPORT_PERIOD_MS)))
    cut = exact_sum(t <= at for _x, _y, t in path)
    x, y, last = path[cut - 1]
    return (path[:cut]
            + [(x, y, last + REPORT_PERIOD_MS * k) for k in range(1, still + 1)]
            + [(px, py, t + REPORT_PERIOD_MS * still) for px, py, t in path[cut:]])


class CursorMotion:
    """Per-session cursor path generator.

    ``CursorMotion(seed)`` fixes the session's shape family; each call to
    :meth:`path` draws one movement from it. The n-th movement of a given seed
    is always the same path, and each movement has its own independent PRNG
    stream, so inserting or removing a movement does not perturb the others.
    """

    __slots__ = ("_seed", "_style", "_count")

    def __init__(self, seed: int, *, style: MotionStyle | None = None) -> None:
        self._seed = int(seed)
        self._style = style if style is not None else style_for_seed(self._seed)
        self._count = 0

    @property
    def seed(self) -> int:
        return self._seed

    @property
    def style(self) -> MotionStyle:
        return self._style

    @property
    def count(self) -> int:
        """How many movements have been generated on this instance."""
        return self._count

    def reset(self) -> None:
        """Rewind the movement counter (a fresh page/context starts over)."""
        self._count = 0

    def path(
        self,
        from_x: float,
        from_y: float,
        to_x: float,
        to_y: float,
        *,
        index: int | None = None,
        target_w: float | None = None,
        held: bool = False,
    ) -> list[Waypoint]:
        """Waypoints from (from_x, from_y) to (to_x, to_y), inclusive of both.

        Pass ``index`` to address a specific movement of the session without
        advancing the counter (used by the tests; also handy for replay).
        ``held`` is for a movement made with a button down.
        """
        if index is None:
            index = self._count
            self._count += 1
        rng = random.Random(
            fnv1a(self._seed, "motion:move:%d" % int(index)) & 0x7FFFFFFF)
        return _plan(rng, from_x, from_y, to_x, to_y, self._style,
                     target_w=target_w, held=held)


def total_ms(path: list[Waypoint]) -> float:
    """Wall time the whole movement is scheduled to take."""
    return path[-1].t_ms if path else 0.0
