"""A launch into a profile that does not exist yet leaves the Nimbus stores of a returning release user in it.

The regression (oss-invisible/playwright#651): a new profile had none of the state every release user has, so the prefs of
the rollouts Remote Settings enrolls them in (`network.http.happy_eyeballs_enabled`, `network.http.dictionaries.enable`)
reached the running browser from the network, in the middle of a session, instead of at startup from the profile.

From the outside, as a launch is: start the browser on a new profile directory (the connection to it is replaced by a stop,
so no browser runs), then read the profile. `ExperimentStoreData.json` is the file Firefox reads at startup to restore the
active rollouts; it holds one enrollment per rollout of data/retail/nimbus_rollouts.json `selected`. Both launch paths (the Juggler launch and the launch plan), each into its own new directory.
"""
from __future__ import annotations

import json

import pytest

from invisible_core import _retail

pytestmark = pytest.mark.unit


class _Stop(Exception):
    """Raised where the browser would be started."""


def _stop(*args, **kwargs):
    raise _Stop


def _launch_juggler(profile):
    from invisible_core.juggler import instance

    with pytest.raises(_Stop):
        instance.launch("firefox", prefs={instance.SESSION_SEED_PREF: 9}, profile_dir=str(profile))


def _launch_plan(profile, monkeypatch):
    """The plan of a launch, with what needs a network, a binary or a fingerprint replaced as the other launch tests do."""
    from _exit_support import an_exit

    import invisible_core._fpforge as _fp
    import invisible_core._geo as _geo
    import invisible_core._proxy as _proxy
    import invisible_core.download as _dl
    import invisible_core.launch as launch
    import invisible_core.prefs as _prefs
    from invisible_core._geo import SessionGeo
    from invisible_core._locale import decide_session_locale

    monkeypatch.setattr(_dl, "ensure_binary", lambda ver=None: "/fake/firefox")
    monkeypatch.setattr(_geo, "prepare_session_geo", lambda tz, proxy, locale="auto", **kw: SessionGeo(
        "America/New_York", an_exit("198.51.100.4"), locale=decide_session_locale("en-US")))
    monkeypatch.setattr(_fp, "generate_profile", lambda seed, pin=None: object())
    monkeypatch.setattr(_prefs, "translate_profile_to_prefs", lambda fp, **kw: {"a.b": 1})
    monkeypatch.setattr(_proxy, "configure_proxy", lambda proxy, prefs: None)
    launch.build_launch_plan(777, profile_dir=profile, timezone="auto", locale="auto")


def test_a_launch_into_a_new_profile_writes_the_experiment_store_of_every_selected_rollout(tmp_path, monkeypatch):
    from invisible_core.juggler import instance

    monkeypatch.setattr(instance.connection, "launch", _stop)
    slugs = [r["slug"] for r in _retail.table("nimbus_rollouts")["selected"]]
    assert slugs, "the table selects no rollout"
    for path, launch in (("juggler", lambda profile: _launch_juggler(profile)),
                         ("plan", lambda profile: _launch_plan(profile, monkeypatch))):
        profile = tmp_path / path
        assert not profile.exists()
        launch(profile)
        store = profile / "ExperimentStoreData.json"
        assert store.is_file(), f"{path}: a new profile has no Nimbus experiment store: the rollouts reach the browser from the network"
        data = json.loads(store.read_text(encoding="utf-8"))
        assert list(data) == slugs, path
        assert all(data[slug]["active"] is True and data[slug]["isRollout"] is True for slug in slugs), path
