"""A context-level init script runs once in each document of the real engine: in a page already open, after a reload; in a page opened
afterwards; in a frame of another site of both; and not at all once removed.

The client put it in the context's list and also in the list of each page already open, so those pages ran it twice. The engine gives the
context's list to every page and frame by itself (`tests/test_a_context_init_script_runs_once.py` proves what the client sends).

Needs a firefox binary of the engine of the round: `INVPW_BINARY_PATH=<firefox>`.
"""
from __future__ import annotations

import http.server
import json
import os
import threading

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.usefixtures("_the_key_of_the_tests")]

SEED = 4261
SCRIPT = "(window.__runs = window.__runs || []).push('init');"
#: The page's own script reads what ran before it and writes it on the document, where any world reads it.
DOCUMENT = "<!doctype html><script>document.documentElement.dataset.runs = JSON.stringify(window.__runs || [])</script>"


class _Site(http.server.BaseHTTPRequestHandler):
    """`/top` on 127.0.0.1 with a frame on localhost: two sites, so the frame has a process of its own."""

    def do_GET(self):
        body = DOCUMENT
        if self.path == "/top":
            body += '<iframe src="http://localhost:%d/frame"></iframe>' % self.server.server_port
        data = body.encode("utf-8")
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
        yield "http://127.0.0.1:%d/top" % server.server_port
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
    launched = launch(path, prefs=prefs, profile_dir=str(tmp_path_factory.mktemp("init_script") / "p"),
                      env=build_launch_env(prefs, exit_has_no_ipv4=False), headless=True, seed=SEED, exit=None)
    try:
        yield launched
    finally:
        launched.close()


def runs(page):
    """What ran before the page's own script, in the top document and in its frame."""
    top = page.main_frame_id
    frames = [top] + [fid for fid, frame in list(page.lifecycle.frames.items()) if frame.parent == top]
    assert len(frames) == 2, "the page has not its one frame: %r" % (frames,)
    return [json.loads(page.injected.evaluate_in_caller(fid, "document.documentElement.dataset.runs")) for fid in frames]


def test_a_script_of_the_context_runs_once_in_every_document(browser, site):
    context = browser.new_context()
    try:
        existing = context.new_page()                       # a page open BEFORE the script
        existing.lifecycle.goto(site, until="load", children=True)
        context.add_init_script(SCRIPT)
        mark = existing.lifecycle.mark(existing.main_frame_id)
        existing.send("Page.reload")
        existing.lifecycle.wait_for_new_navigation(existing.main_frame_id, mark, children=True)
        assert runs(existing) == [["init"], ["init"]], "the page already open, reloaded"
        later = context.new_page()                          # and one opened after it
        later.lifecycle.goto(site, until="load", children=True)
        assert runs(later) == [["init"], ["init"]], "the page opened after the script"
        context.remove_init_script(SCRIPT)
        for page in (existing, later):
            page.lifecycle.goto(site, until="load", children=True)
            assert runs(page) == [[], []], "after the script was removed"
    finally:
        context.close()
