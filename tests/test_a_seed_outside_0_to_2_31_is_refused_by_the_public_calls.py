"""A seed outside 0 .. 2**31 - 1, or not an int, is refused by the public calls (#419).

A seed is an int in 0 .. 2**31 - 1: `generate_profile`, `resolve_session_seed` and
`record_session_seed` refuse anything else with a ValueError, and accept the two ends.
"""
import pytest

from invisible_core import generate_profile, record_session_seed, resolve_session_seed

pytestmark = pytest.mark.unit

NOT_A_SEED = [2**31, -1, True, 1.0, "7"]


@pytest.mark.parametrize("seed", NOT_A_SEED, ids=repr)
def test_generate_profile_refuses_a_seed_that_is_not_an_int_in_range(seed):
    """Known-bad: `int(seed)` took 2**31, -1, True, 1.0 and "7" as seeds 2**31, -1, 1, 1 and 7."""
    with pytest.raises(ValueError):
        generate_profile(seed)


@pytest.mark.parametrize("seed", [0, 2**31 - 1])
def test_generate_profile_accepts_the_two_ends_of_the_range(seed):
    assert generate_profile(seed).seed == seed


@pytest.mark.parametrize("seed", NOT_A_SEED, ids=repr)
def test_resolve_session_seed_refuses_a_seed_that_is_not_an_int_in_range(seed):
    """Known-bad: `int(seed)` returned it as it was, or as the int it converts to."""
    with pytest.raises(ValueError):
        resolve_session_seed(seed)


@pytest.mark.parametrize("seed", NOT_A_SEED, ids=repr)
def test_record_session_seed_refuses_a_seed_that_is_not_an_int_in_range(seed, tmp_path):
    """Known-bad: `int(seed)` wrote it into the profile's record."""
    with pytest.raises(ValueError):
        record_session_seed(tmp_path / "profile", seed)


@pytest.mark.parametrize("seed", [0, 2**31 - 1])
def test_resolve_session_seed_accepts_the_two_ends_of_the_range(seed):
    assert resolve_session_seed(seed) == seed
