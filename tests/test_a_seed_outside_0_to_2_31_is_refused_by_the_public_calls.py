"""A seed outside 0 .. 2**31 - 1, or not an int, is refused by the public calls (#419).

A seed is an int in 0 .. 2**31 - 1: `generate_profile`, `resolve_session_seed` and
`record_session_seed` refuse anything else with a ValueError, and accept the two ends. The hand (Juggler) refuses it
the same way, with the same `check_seed`, where the session's seed enters it: the engine's pref, the three personas and
the session of actions.
"""
import re

import pytest

from invisible_core import generate_profile, record_session_seed, resolve_session_seed
from invisible_core.juggler._behaviour import InputLatency, PointerPersona, TypingPersona
from invisible_core.juggler.actions import Actions
from invisible_core.juggler.instance import SESSION_SEED_PREF, take_session_motion
from invisible_core.juggler import PageActs
from invisible_core.session_seed import SEED_FILE

pytestmark = pytest.mark.unit

NOT_A_SEED = [2**31, -1, True, 1.0, "7"]


def _refused(seed):
    """The error `check_seed` raises: a ValueError that says what a seed is and shows the value it was given, so a
    ValueError from anywhere else in the call (a bad path, a wrong profile) does not pass for the refusal."""
    return pytest.raises(ValueError, match=re.escape(f"a seed is an int in 0 .. {2**31 - 1}, not {seed!r}"))


@pytest.mark.parametrize("seed", NOT_A_SEED, ids=repr)
def test_generate_profile_refuses_a_seed_that_is_not_an_int_in_range(seed):
    """Known-bad: `int(seed)` took 2**31, -1, True, 1.0 and "7" as seeds 2**31, -1, 1, 1 and 7."""
    with _refused(seed):
        generate_profile(seed)


@pytest.mark.parametrize("seed", [0, 2**31 - 1])
def test_generate_profile_accepts_the_two_ends_of_the_range(seed):
    assert generate_profile(seed).seed == seed


@pytest.mark.parametrize("seed", NOT_A_SEED, ids=repr)
def test_resolve_session_seed_refuses_a_seed_that_is_not_an_int_in_range(seed):
    """Known-bad: `int(seed)` returned it as it was, or as the int it converts to."""
    with _refused(seed):
        resolve_session_seed(seed)


@pytest.mark.parametrize("seed", NOT_A_SEED, ids=repr)
def test_record_session_seed_refuses_a_seed_that_is_not_an_int_in_range(seed, tmp_path):
    """Known-bad: `int(seed)` wrote it into the profile's record."""
    with _refused(seed):
        record_session_seed(tmp_path / "profile", seed)


@pytest.mark.parametrize("seed", [0, 2**31 - 1])
def test_resolve_session_seed_accepts_the_two_ends_of_the_range(seed):
    assert resolve_session_seed(seed) == seed


@pytest.mark.parametrize("seed", [0, 2**31 - 1])
def test_record_session_seed_accepts_the_two_ends_of_the_range(seed, tmp_path):
    record_session_seed(tmp_path / "profile", seed)
    assert resolve_session_seed(None, tmp_path / "profile") == seed
    assert (tmp_path / "profile" / SEED_FILE).is_file()


@pytest.mark.parametrize("seed", NOT_A_SEED, ids=repr)
def test_a_refused_seed_records_nothing(seed, tmp_path):
    """The refusal comes before the write: a profile directory is not left behind with a seed in it."""
    with _refused(seed):
        record_session_seed(tmp_path / "profile", seed)
    assert not (tmp_path / "profile").exists()


# the hand: the same refusal, where the session's seed enters it

def _actions(seed):
    return Actions(object(), "S", None, None, acts=PageActs(1), session_seed=seed)


@pytest.mark.parametrize("seed", NOT_A_SEED, ids=repr)
def test_the_hand_refuses_a_seed_that_is_not_an_int_in_range_on_every_way_in(seed):
    """Known-bad: `int(seed)` on the pref, and no check in the personas, gave 2**31 and -1 a hand and turned 1.0, "7"
    and True into the hands of seeds 1, 7 and 1."""
    for way_in in (lambda: take_session_motion({SESSION_SEED_PREF: seed}), lambda: PointerPersona.from_seed(seed),
                   lambda: TypingPersona.from_seed(seed), lambda: InputLatency.from_seed(seed),
                   lambda: _actions(seed)):
        with _refused(seed):
            way_in()


@pytest.mark.parametrize("seed", [0, 2**31 - 1])
def test_the_hand_accepts_the_two_ends_of_the_range_on_every_way_in(seed):
    assert take_session_motion({SESSION_SEED_PREF: seed})[1] == seed
    assert PointerPersona.from_seed(seed).seed == seed
    assert TypingPersona.from_seed(seed).seed == seed
    assert InputLatency.from_seed(seed).seed == seed
    assert _actions(seed).session_seed == seed
