"""The identity seed of the session is declared to the engine as ``zoom.stealth.ids.seed``, a string, in every launch.

The values a stock browser draws once at its first start and stores in its profile (identifiers of its own services, the
enrolment records it keeps) have no file here: a launch writes nothing of the kind into the profile
(``test_a_launch_writes_no_state_of_the_profile.py``), and the engine derives them from the seed it is given. This test is the
seed's half: the core writes ``str(profile.seed)`` next to ``zoom.stealth.fpp.hw_seed`` (``prefs._apply_ids_seed``), for the
prefs a session is composed with and for the ``user.js`` the launch plan writes, and a different seed gives a different value.
"""
from __future__ import annotations

import re

import pytest

from _exit_support import fake_measure_exit
from invisible_core import _fpforge, _geo, build_launch_plan, prefs

pytestmark = pytest.mark.unit

PREF = "zoom.stealth.ids.seed"
SEEDS = (1, 42, 1561645783, 2147483647)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_composed_prefs_carry_the_seed_as_a_string(seed):
    composed = prefs.compose_session_prefs(_fpforge.generate_profile(seed=seed), timezone="Europe/Rome").prefs
    assert composed.get(PREF) == str(seed), "the pref is %r for seed %d" % (composed.get(PREF), seed)
    assert isinstance(composed[PREF], str)


def test_two_seeds_give_two_values():
    values = {prefs.compose_session_prefs(_fpforge.generate_profile(seed=s), timezone="Europe/Rome").prefs[PREF] for s in SEEDS}
    assert len(values) == len(SEEDS)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_user_js_of_a_launch_plan_holds_it(monkeypatch, tmp_path, seed):
    monkeypatch.setattr(_geo, "measure_exit", fake_measure_exit("203.0.113.7"))
    build_launch_plan(seed, profile_dir=tmp_path, binary_path="firefox", timezone="Europe/Rome", locale="en-US")
    text = (tmp_path / "user.js").read_text(encoding="utf-8")
    assert re.search(r'^user_pref\("%s", "%d"\);$' % (re.escape(PREF), seed), text, re.M), "user.js has no %s = %d" % (PREF, seed)
