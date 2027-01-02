"""The prefs a Mozilla rollout sets on every user are declared at launch, each record is read again for a new Firefox, and the
launch does not ask Firefox to read them before its first window."""
from __future__ import annotations

from pathlib import Path

import pytest

from _exit_support import a_session_without_a_proxy
from _retail_scripts import load
from invisible_core._fpforge.generate import generate_profile
from invisible_core.juggler import connection
from invisible_core.prefs import network, translate_profile_to_prefs

_ROOT = Path(__file__).resolve().parent.parent
served = load("port_release").served


@pytest.mark.parametrize("pref", ["network.http.happy_eyeballs_enabled"])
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


class _Stop(Exception):
    pass


def test_a_profile_never_started_is_launched_without_first_startup(monkeypatch, tmp_path):
    # -first-startup is the flag of Firefox's installer: Firefox then runs FirstStartup, and with it the enrollment in the
    # rollouts, before its first window. A profile made on an installed Firefox starts without it.
    seen = []

    def spawn(executable, argv, env):
        seen.append(list(argv))
        raise _Stop

    monkeypatch.setattr(connection, "_spawn_windows", spawn)
    monkeypatch.setattr(connection, "_spawn_posix", spawn)
    with pytest.raises(_Stop):
        connection.launch("firefox", str(tmp_path), proxy_command=a_session_without_a_proxy())
    assert len(seen) == 1 and "-first-startup" not in seen[0], "a new profile was launched with -first-startup: %r" % (seen,)
