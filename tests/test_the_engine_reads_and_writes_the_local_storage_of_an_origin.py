"""The engine's ``Browser.setLocalStorage`` and ``Browser.getLocalStorage`` on the real browser: the parent process writes the
localStorage of an origin and reads it back, with no page made and nothing requested (``storage_state`` and ``set_storage_state`` of
the Playwright wrapper use them). This is the case that drives the two commands to the engine."""
from __future__ import annotations

import os

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.usefixtures("_the_key_of_the_tests")]

SEED = 42
ORIGIN = "http://storage.test"


def _binary() -> str:
    path = os.environ.get("INVPW_BINARY_PATH", "")
    if not path or not os.path.isfile(path):
        pytest.skip("INVPW_BINARY_PATH names no firefox binary")
    return path


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    from invisible_core import build_launch_env
    from invisible_core._fpforge import generate_profile
    from invisible_core.juggler.instance import launch
    from invisible_core.prefs import compose_session_prefs

    binary = _binary()
    profile = generate_profile(seed=SEED)
    prefs = dict(compose_session_prefs(profile, locale="en-US", timezone="America/New_York").prefs)
    launched = launch(binary, prefs=prefs, profile_dir=str(tmp_path_factory.mktemp("storage") / "p"),
                      env=build_launch_env(prefs, exit_has_no_ipv4=False), headless=True, seed=SEED, exit=None)
    try:
        yield launched
    finally:
        launched.close()


def _read(context) -> dict:
    answer = context.send("Browser.getLocalStorage", {"origins": [ORIGIN]})
    return {entry["name"]: entry["value"]
            for origin in answer["origins"] if origin["origin"] == ORIGIN
            for entry in origin["localStorage"]}


def test_the_engine_reads_and_writes_the_local_storage_of_an_origin(browser):
    written, other = browser.new_context(), browser.new_context()
    try:
        for entries in ({"a": "1", "b": "2"}, {"c": "3"}):   # the second write replaces the first: cleared, then written
            written.send("Browser.setLocalStorage", {"origins": [
                {"origin": ORIGIN, "localStorage": [{"name": k, "value": v} for k, v in entries.items()]}]})
            assert _read(written) == entries
        assert _read(other) == {}, "the storage of one context is read from another"
    finally:
        written.close()
        other.close()
