"""The prefs a Mozilla rollout sets on every user are declared at launch, and each record is read again for a new Firefox."""
from __future__ import annotations

from pathlib import Path

import pytest

from _retail_scripts import load
from invisible_core._fpforge.generate import generate_profile
from invisible_core.prefs import network, translate_profile_to_prefs

_ROOT = Path(__file__).resolve().parent.parent
served = load("port_release").served


@pytest.mark.parametrize("pref", ["network.http.happy_eyeballs_enabled", "dom.fetch.streaming_upload"])
def test_a_session_is_born_with_the_pref_of_the_rollout(pref):
    assert translate_profile_to_prefs(generate_profile(1), timezone="America/New_York").get(pref) is True


def test_the_pref_of_a_rollout_that_became_the_default_is_left_to_the_engine():
    # Compression dictionaries were a rollout while StaticPrefList.yaml left network.http.dictionaries.enable off outside Nightly
    # (FIREFOX_159_0_RELEASE: @IS_NIGHTLY_BUILD@). At FIREFOX_162_0_2_RELEASE it is true in every build, so the engine holds the value.
    prefs = translate_profile_to_prefs(generate_profile(1), timezone="America/New_York")
    assert "network.http.dictionaries.enable" not in prefs


def test_every_rollout_is_to_everybody_and_was_read_for_the_firefox_of_the_engine():
    version = served(_ROOT)
    assert network.ROLLOUTS
    for rollout in network.ROLLOUTS:
        assert rollout.buckets == 10000, rollout.slug
        assert rollout.read_for == version, (
            "the engine is Firefox %s and %s was read for %s: read %s again, then change value, buckets, targeting, read_on and read_for, "
            "or take the row out when the rollout ended or the value is the engine's default" % (version, rollout.slug, rollout.read_for, rollout.url))
