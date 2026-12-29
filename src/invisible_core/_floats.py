"""Float arithmetic whose result does not depend on the Python version or on the C library.

The same seed has to give the same bytes on every machine, and "every machine" includes every
Python the package supports and every C library under it. Four functions of the standard library
do not keep that promise, and all sit on the path from a seed to a number a page can read:

* ``sum()`` of floats. Python 3.12 added compensated summation to it; 3.11 adds left to right.
  The two differ in the last bit as soon as the terms differ in size, which a list of log-normal
  step durations always does.
* ``math.log2()``. Measured on 3.11.17: 138 of 3000 results are not the correctly rounded value;
  on 3.12 and 3.13, 2 of 3000. The Fitts-law duration of a pointer movement is one such result.
* ``math.log()``. It is the C library's: on 3.12 on Windows 19 of 200,000 results between 1 and
  2000 are not the correctly rounded value, and another library need not miss on the same ones. Where
  a reach lands and how often a hand rests are logarithms of a length.
* ``math.erf``. It is the C library's: glibc 2.39 and glibc 2.43 answer one float apart for about
  one input in thirteen, and the Windows runtime differently again. The hand of a session takes
  two of its quantiles from it.

All four are replaced here by an answer that is the exactly rounded one everywhere:
``math.fsum`` is exact by construction, and the two logarithms and the error function are computed
in decimal and rounded once. A result that is the correctly rounded value is the same value everywhere.

Everything else the seed's arithmetic uses - ``+ - * /``, ``math.exp``, ``math.sqrt``,
``math.hypot``, ``**``, the whole ``random`` API - was measured identical on 3.11, 3.12, 3.13
and 3.14 (tests/test_floats_are_version_independent.py keeps that on record).
"""
from __future__ import annotations

import math
from decimal import Context, Decimal
from typing import Iterable, Union

_CONTEXT = Context(prec=60)
_LN2 = _CONTEXT.ln(Decimal(2))
_ERF_CONTEXT = Context(prec=40)
_PI = Decimal("3.14159265358979323846264338327950288419716939937510582")
_TWO_OVER_ROOT_PI = _ERF_CONTEXT.divide(Decimal(2), _ERF_CONTEXT.sqrt(_PI))


def exact_sum(values: Iterable[Union[int, float]]) -> Union[int, float]:
    """The exactly rounded sum. A list of integers (counts, booleans) stays an integer and
    stays the integer ``sum`` gives; anything with a float in it is summed with ``math.fsum``."""
    items = list(values)
    if all(isinstance(v, int) for v in items):
        return sum(items)
    return math.fsum(items)


def log2(x: float) -> float:
    """The correctly rounded base-2 logarithm, on every Python version.

    Outside the domain it is ``math.log2`` itself, so a zero, a negative, a NaN or an infinity
    raises or answers exactly as before."""
    x = float(x)
    if not (x > 0.0) or math.isinf(x):
        return math.log2(x)
    return float(_CONTEXT.divide(_CONTEXT.ln(Decimal(x)), _LN2))


def log(x: float) -> float:
    """The correctly rounded natural logarithm, on every machine.

    Outside the domain it is ``math.log`` itself, as for :func:`log2`."""
    x = float(x)
    if not (x > 0.0) or math.isinf(x):
        return math.log(x)
    return float(_CONTEXT.ln(Decimal(x)))


def erf(x: float) -> float:
    """The correctly rounded error function, on every machine.

    From the series whose terms are all of one sign, so nothing cancels:
    ``erf(x) = 2/sqrt(pi) * exp(-x*x) * sum((2*x*x)**n * x / (1*3*5*...*(2*n+1)))``.
    From 6 on the distance from 1 is under half a float step, so the answer is 1 or -1."""
    x = float(x)
    if math.isnan(x):
        return x
    if abs(x) >= 6.0:
        return math.copysign(1.0, x)
    c = _ERF_CONTEXT
    exact = Decimal(x)
    square = c.multiply(exact, exact)
    twice = c.add(square, square)
    term = total = exact
    n = 0
    while True:
        n += 1
        term = c.divide(c.multiply(term, twice), Decimal(2 * n + 1))
        grown = c.add(total, term)
        if grown == total:
            return float(c.multiply(c.multiply(_TWO_OVER_ROOT_PI, c.exp(c.minus(square))), total))
        total = grown
