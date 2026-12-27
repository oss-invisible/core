"""``Runtime.ensureExecutionContext`` on the real engine: a world the client names is made when it is first asked for.

The engine makes no world of this client at the birth of a document: the document has its main world, and the utility world
and the caller's world are made by the command the first time a command of the client needs one. This drives the command to
the engine: a new document has neither, asking makes the world and says it with its creation event, asking again answers
the same one, and the next document has neither until it is asked again. What a page can read is compared with stock by the
wrapper's e2e.

Needs a firefox binary of the engine of the round: ``INVPW_BINARY_PATH=<firefox>``.
"""
from __future__ import annotations

import http.server
import os
import threading

import pytest

# The limit only bounds a hang (a main world that is never announced): every wait below is on an event.
pytestmark = [pytest.mark.e2e, pytest.mark.timeout(300)]

SEED = 42
DOCUMENT = "<!doctype html><title>worlds</title><p>one</p>"


class _Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        data = DOCUMENT.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield "http://127.0.0.1:%d/" % server.server_port
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    path = os.environ.get("INVPW_BINARY_PATH", "")
    if not path or not os.path.isfile(path):
        pytest.skip("INVPW_BINARY_PATH names no firefox binary")
    from invisible_core import build_launch_env
    from invisible_core._fpforge import generate_profile
    from invisible_core.juggler.instance import launch
    from invisible_core.prefs import compose_session_prefs

    prefs = dict(compose_session_prefs(generate_profile(seed=SEED), locale="en-US", timezone="America/New_York").prefs)
    launched = launch(path, prefs=prefs, profile_dir=str(tmp_path_factory.mktemp("worlds_at_request") / "p"),
                      env=build_launch_env(prefs, exit_has_no_ipv4=False), headless=True, seed=SEED, exit=None)
    try:
        yield launched
    finally:
        launched.close()


def _goto_and_main_world(page, url):
    """Navigate to ``url``, then wait for the event that announces the main world of the new document and return its frame and
    context id.

    The engine says the ``load`` of a document before it has made what announces its worlds: for a document that nothing
    needs, the agents are made when the process is idle after the load. So the main world comes after ``goto`` has returned,
    by itself: nothing is asked for here."""
    injected = page.injected
    before = injected.contexts.get((page.main_frame_id, ""))
    page.lifecycle.goto(url, until="load")
    frame = page.main_frame_id
    with injected._contexts_changed:
        injected._contexts_changed.wait_for(lambda: injected.contexts.get((frame, "")) not in (None, before))
        main = injected.contexts[(frame, "")]
    # A round trip: its reply comes after every event the engine sent before it, so a world made with the main one is in.
    injected.evaluate_raw(main, "1")
    return frame, main


def test_a_world_is_made_when_it_is_asked_for_and_not_before(browser, site):
    from invisible_core.juggler.injected import CALLER_WORLD, UTILITY_WORLD

    context = browser.new_context()
    try:
        page = context.new_page()
        frame, _ = _goto_and_main_world(page, site)
        assert page.injected._worlds_seen(frame) == [""]

        ask = {"frameId": frame, "worldName": UTILITY_WORLD}
        made = page.send("Runtime.ensureExecutionContext", ask)["executionContextId"]
        assert page.injected.context_id(frame) == made          # taken from the creation event
        assert page.send("Runtime.ensureExecutionContext", ask)["executionContextId"] == made
        assert page.injected._worlds_seen(frame) == ["", UTILITY_WORLD]

        of_the_caller = {"frameId": frame, "worldName": CALLER_WORLD, "worldKind": "caller"}
        caller = page.send("Runtime.ensureExecutionContext", of_the_caller)["executionContextId"]
        assert page.injected.caller_context(frame) == caller != made
        assert page.injected.evaluate_in_caller(frame, "document.querySelector('p').textContent") == "one"

        frame, _ = _goto_and_main_world(page, site + "?next")
        assert page.injected._worlds_seen(frame) == [""]
    finally:
        context.close()
