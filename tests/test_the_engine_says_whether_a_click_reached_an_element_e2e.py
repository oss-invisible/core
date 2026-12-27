"""``Page.clickLandedOn`` on the real engine: has a click the page had since the ``since``th reached this element?

The client asks it after a press whose element the page took away, before it says the click missed
(``tests/test_a_press_the_page_took_the_element_from_is_not_lost.py`` proves what the client does with each answer). This is the case
that drives the command to the engine: a click on one of two buttons, then the question for each; a click on the other, then again.

Needs a firefox binary of the engine of the round: ``INVPW_BINARY_PATH=<firefox>``.
"""
from __future__ import annotations

import http.server
import os
import threading

import pytest

pytestmark = pytest.mark.e2e

SEED = 42
#: The first button's text is in a child, so the event's target is inside the element asked about, not the element itself.
DOCUMENT = "<!doctype html><button id=first><span>first button</span></button> <button id=second>second button</button>"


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
    launched = launch(path, prefs=prefs, profile_dir=str(tmp_path_factory.mktemp("click_reached") / "p"),
                      env=build_launch_env(prefs, exit_has_no_ipv4=False), headless=True, seed=SEED, exit=None)
    try:
        yield launched
    finally:
        launched.close()


def test_the_engine_says_whether_a_click_reached_an_element(browser, site):
    context = browser.new_context()
    try:
        page = context.new_page()
        page.lifecycle.goto(site, until="load")
        top = page.main_frame_id
        first = page.injected.query_selector(top, "#first")
        second = page.injected.query_selector(top, "#second")

        def reached(element, since):
            return page.send("Page.clickLandedOn", {"frameId": top, "objectId": element, "since": since})["landed"]

        assert reached(first, 0) is False, "the page has had no click"
        page.actions.click("#first")
        assert reached(first, 0) is True
        assert reached(second, 0) is False, "the click was not on this button"
        assert reached(first, 1) is False, "the page has had no click after the first"
        page.actions.click("#second")
        assert reached(second, 1) is True
        assert reached(first, 1) is False, "the second click was not on this button"
    finally:
        context.close()
