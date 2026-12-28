"""A wait on the commit reaches the real engine as `Page.setEarlySignals`, also when the client is the package.

The core takes the version of the browser from the connection, so a client that builds its own pages on the core (the
package) asks for the signals without saying anything. A test of the core alone does not show that: the one here goes
through the package and counts the command on the pipe.

Needs a firefox binary of the engine of the round: `INVPW_BINARY_PATH=<firefox>`. The second case needs the package
installed too.
"""
from __future__ import annotations

import os

import pytest

from invisible_core.juggler import connection
from invisible_core.juggler.connection import ProtocolError

pytestmark = [pytest.mark.e2e, pytest.mark.usefixtures("_the_key_of_the_tests")]

SEED = 4262
DOCUMENT = "data:text/html,<p>here</p>"


@pytest.fixture(scope="module")
def binary():
    path = os.environ.get("INVPW_BINARY_PATH", "")
    if not path or not os.path.isfile(path):
        pytest.skip("INVPW_BINARY_PATH names no firefox binary")
    return path


def test_the_engine_turns_the_signals_on_and_off_and_refuses_a_frame_it_does_not_have(binary, tmp_path):
    from invisible_core import build_launch_env
    from invisible_core._fpforge import generate_profile
    from invisible_core.juggler.instance import launch
    from invisible_core.prefs import compose_session_prefs

    prefs = dict(compose_session_prefs(generate_profile(seed=SEED), locale="en-US", timezone="America/New_York").prefs)
    browser = launch(binary, prefs=prefs, profile_dir=str(tmp_path / "p"),
                     env=build_launch_env(prefs, exit_has_no_ipv4=False), headless=True, seed=SEED, exit=None)
    try:
        page = browser.new_context().new_page()

        def ask(frame_id, enabled):
            browser.conn.send("Page.setEarlySignals", {"frameId": frame_id, "enabled": enabled},
                              session=page.session, timeout=30)

        ask(page.main_frame_id, True)
        ask(page.main_frame_id, False)
        with pytest.raises(ProtocolError, match="Failed to find frame"):
            ask("no-such-frame", True)
    finally:
        browser.close()


def test_a_goto_to_the_commit_through_the_package_asks_for_the_signals(binary, monkeypatch):
    package = pytest.importorskip("invisible_playwright")
    asked: list = []
    refused: list = []
    post = connection.Connection.post

    def recording(self, method, params=None, session=None, on_done=None):
        if method != "Page.setEarlySignals":
            return post(self, method, params, session=session, on_done=on_done)
        asked.append(params["enabled"])

        def heard(reply):
            try:
                reply.outcome()
            except Exception as refusal:
                refused.append(str(refusal))
            on_done(reply)

        return post(self, method, params, session=session, on_done=heard)

    monkeypatch.setattr(connection.Connection, "post", recording)
    with package.InvisiblePlaywright(seed=SEED, binary_path=binary, headless=True) as browser:
        page = browser.new_page()
        del asked[:]
        page.goto(DOCUMENT, wait_until="commit")
        # A round trip on the same pipe: the replies of the two commands are in before this one.
        assert page.evaluate("1 + 1") == 2
        assert asked == [True, False]
    assert refused == []
