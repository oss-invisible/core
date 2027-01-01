"""A frame of another site says what it logged before it was listened to, on the real engine.

Such a frame is born dormant and nothing it does wakes it: the engine keeps what it logs. ``Page.takePastMessages`` wakes
it and says its console messages and errors on ``Runtime.console`` and ``Page.uncaughtError``, marked ``late`` and with
their age, before it answers. A document says them once.

Needs a firefox binary of the engine of the round: ``INVPW_BINARY_PATH=<firefox>``.
"""
from __future__ import annotations

import http.server
import os
import threading

import pytest

from _udp_gateway import HANG_GUARD

pytestmark = pytest.mark.e2e

SEED = 42
#: The frame is asked for by another name of the same server, so it is a frame of another site.
TOP = """<!doctype html><title>top</title><iframe src="http://localhost:%d/inner"></iframe>"""
INNER = """<!doctype html><title>inner</title><script>console.log('past-line'); throw new Error('past-error')</script>"""


class _Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = (INNER if self.path == "/inner" else TOP % self.server.server_port).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield "http://127.0.0.1:%d" % server.server_port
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
    launched = launch(path, prefs=prefs, profile_dir=str(tmp_path_factory.mktemp("past") / "p"),
                      env=build_launch_env(prefs, exit_has_no_ipv4=False), headless=True, seed=SEED, exit=None)
    try:
        yield launched
    finally:
        launched.close()


@pytest.fixture()
def context(browser):
    made = browser.new_context()
    try:
        yield made
    finally:
        made.close()


def _of_the_frame(heard):
    """(its console lines, its errors) among what was heard."""
    lines = [p for m, p in heard if m == "Runtime.console" and p["args"] and p["args"][0].get("value") == "past-line"]
    errors = [p for m, p in heard if m == "Page.uncaughtError" and "past-error" in p["message"]]
    return lines, errors


def test_a_frame_of_another_site_says_what_it_had_logged_when_it_is_asked(context, site):
    page = context.new_page()
    heard = []
    said = threading.Condition()

    def hear(method, params, session):
        if session == page.session and method in ("Runtime.console", "Page.uncaughtError"):
            with said:
                heard.append((method, params))
                said.notify_all()

    page.conn.add_listener(hear)
    page.lifecycle.goto(site, until="load")

    page.send("Page.takePastMessages", {})
    with said:
        assert said.wait_for(lambda: all(_of_the_frame(heard)), HANG_GUARD), "the engine never said them"
    lines, errors = _of_the_frame(heard)
    assert [p.get("late") for p in lines + errors] == [True, True], (lines, errors)
    assert all(p["age"] >= 0 for p in lines + errors)

    page.send("Page.takePastMessages", {})
    assert _of_the_frame(heard) == (lines, errors), "a document says what it had logged once"
