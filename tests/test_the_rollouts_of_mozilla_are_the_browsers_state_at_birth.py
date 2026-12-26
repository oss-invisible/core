"""The prefs a Mozilla rollout sets on every user are declared at launch, and each record is read again for a new Firefox."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from invisible_core._fpforge.generate import generate_profile
from invisible_core.prefs import network, translate_profile_to_prefs

_SEAL = Path(__file__).resolve().parent.parent / "src" / "invisible_core" / "seal.json"


@pytest.mark.parametrize("pref", ["network.http.happy_eyeballs_enabled", "network.http.dictionaries.enable"])
def test_a_session_is_born_with_the_pref_of_the_rollout(pref):
    assert translate_profile_to_prefs(generate_profile(1), timezone="America/New_York").get(pref) is True


def test_every_rollout_is_to_everybody_and_was_read_for_the_firefox_of_the_engine():
    version = json.loads(_SEAL.read_text(encoding="utf-8"))["upstream_version"]
    assert network.ROLLOUTS
    for rollout in network.ROLLOUTS:
        assert rollout.buckets == 10000, rollout.slug
        assert rollout.read_for == version, (
            "the engine is Firefox %s and %s was read for %s: read %s again, then change value, buckets, targeting, read_on and read_for, "
            "or take the row out when the rollout ended or the value is the engine's default" % (version, rollout.slug, rollout.read_for, rollout.url))
