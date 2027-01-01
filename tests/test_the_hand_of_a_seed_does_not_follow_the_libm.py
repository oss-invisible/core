"""The hand of a seed is the same bytes whatever the C library of the machine says for ``erf``.

``math.erf`` is the C library's. glibc 2.39 and glibc 2.43 answer one float apart for about one input in thirteen, so
a quantile found on it moved by the last bits between two images of the same system, and the hand of a seed with it:
two digests of the same commit on two Linux jobs. ``_floats.erf`` is computed in decimal and rounded once.
"""
from __future__ import annotations

import math

import pytest

from invisible_core import _floats
from invisible_core.juggler import _motion

pytestmark = pytest.mark.unit

RANKS = [(i + 0.5) / 100 for i in range(100)]


def _quantiles():
    getattr(_motion._normal_quantile, "cache_clear", lambda: None)()
    return [_motion._normal_quantile(u) for u in RANKS]


@pytest.mark.parametrize("towards", [math.inf, -math.inf], ids=["above", "below"])
def test_the_quantiles_of_a_seed_do_not_follow_the_erf_of_the_c_library(monkeypatch, towards):
    said = _quantiles()
    theirs = math.erf
    monkeypatch.setattr(math, "erf", lambda x: math.nextafter(theirs(x), towards))
    assert _quantiles() == said


@pytest.mark.parametrize("x, rounded", [
    (0.0, 0.0),
    (0.5, 0.5204998778130465),
    (1.0, 0.8427007929497149),
    (-0.5576174179448127, -0.5696483897746981),  # glibc 2.39 says -0.569648389774698 here
    (6.0, 1.0),
    (-8.0, -1.0),
])
def test_the_error_function_is_the_correctly_rounded_one(x, rounded):
    assert _floats.erf(x) == rounded


def test_the_error_function_follows_the_c_library_within_a_float():
    for i in range(-60, 61):
        x = i / 10.0
        assert abs(_floats.erf(x) - math.erf(x)) <= 2 * math.ulp(math.erf(x)), x
