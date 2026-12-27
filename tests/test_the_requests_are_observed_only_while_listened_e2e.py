"""The requests of a page are observed only while somebody listens to them, on the real engine.

``Page.setListenedEvents`` and ``Browser.setListenedEvents`` say what the client listens to; with no listener the engine
tells no request. ``Page.takePastRequests`` tells the ones it kept meanwhile, as past ones, and the reply to the command
that turns the listening on says how long the network has been quiet (``quietMs``): a request that ended in any way, before
it left or at a redirect, is not held as running against it. What a site can read is compared with stock by the wrapper's
e2e.

Nothing here is decided by how long the machine takes: a request that has to be running is held by the server until the test
releases it, and that a whole quiet has passed is said by a page opened afterwards reaching its own (`_a_quiet_passes`).

Needs a firefox binary of the engine of the round: ``INVPW_BINARY_PATH=<firefox>``.
"""
from __future__ import annotations

import http.server
import os
import threading

import pytest

from tests._udp_gateway import HANG_GUARD

pytestmark = pytest.mark.e2e

SEED = 42
EVENTS = ["request", "response", "requestFinished", "requestFailed"]

PAGE = "<!doctype html><title>listened</title><script>function go(path) { return fetch(path).then(r => r.text()) }</script>"
# Every request of this page is made as it loads and ends without its bytes: aborted before it leaves, refused by the
# policy of the page as it is asked, and refused at a redirect the network already followed.
BLOCKED = """<!doctype html><title>blocked</title>
<img src="%(other)s/pixel?image"><img src="/hop">
<script>
const stop = new AbortController();
fetch('/aborted', {signal: stop.signal}).catch(() => {});
stop.abort();
fetch('%(other)s/pixel?fetch').catch(() => {});
</script>"""
POLICY = "default-src 'self'; script-src 'unsafe-inline'; img-src 'self'; connect-src 'self'"
LATE_FRAME = """<!doctype html><title>late frame</title><script>
onload = () => { const frame = document.createElement('iframe'); frame.src = '/slow'; document.body.append(frame) }
</script>"""


class _Site(http.server.BaseHTTPRequestHandler):
    asked: list = []
    #: The document of the late frame: asked for, and then held until the test lets it go.
    slow_asked = threading.Event()
    slow_released = threading.Event()

    def do_GET(self):
        type(self).asked.append(self.path)
        other = "http://localhost:%d" % self.server.server_port
        status, headers, body = 200, {"Content-Type": "text/html; charset=utf-8"}, "ok"
        if self.path == "/go":
            body = PAGE
        elif self.path == "/blocked":
            headers["Content-Security-Policy"] = POLICY
            body = BLOCKED % {"other": other}
        elif self.path == "/late-frame":
            body = LATE_FRAME
        elif self.path == "/hop":
            status, headers["Location"] = 302, other + "/pixel?hop"
        elif self.path == "/slow":
            type(self).slow_asked.set()
            type(self).slow_released.wait(HANG_GUARD)
        data = body.encode("utf-8")
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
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
        yield "http://127.0.0.1:%d" % server.server_port
    finally:
        _Site.slow_released.set()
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
    launched = launch(path, prefs=prefs, profile_dir=str(tmp_path_factory.mktemp("listened") / "p"),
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


class _Network(list):
    """Every `Network` event the engine says for `page` from here on."""

    def __init__(self, page):
        super().__init__()
        self._said = threading.Condition()

        def hear(method, params, session):
            if session == page.session and method.startswith("Network."):
                with self._said:
                    self.append((method, params))
                    self._said.notify_all()
        page.conn.add_listener(hear)

    def until(self, said):
        """Returns once what has been heard says `said`, woken by each event."""
        with self._said:
            assert self._said.wait_for(said, HANG_GUARD), "the engine never said it"


def _about(heard, path):
    """The events of the request of `path`, in the order they came."""
    ids = {p["requestId"] for m, p in heard if m == "Network.requestWillBeSent" and p["url"].endswith(path)}
    return [(m, p) for m, p in heard if p.get("requestId") in ids]


def _ended(heard, path):
    return lambda: "Network.requestFinished" in [m for m, _ in _about(heard, path)]


def _a_quiet_passes(context, site):
    """Returns once a page opened from here on has had a whole quiet: at least that long has passed for every page opened before."""
    witness = context.new_page()
    witness.lifecycle.goto(site + "/go", until="load")
    witness.lifecycle.wait_for_state(witness.main_frame_id, "networkidle", timeout=None)


def test_the_requests_of_a_page_are_told_only_while_they_are_listened_to(context, site):
    page = context.new_page()
    heard = _Network(page)
    page.lifecycle.goto(site + "/go", until="load")
    frame = page.main_frame_id

    page.injected.evaluate_in_caller(frame, "go('/unheard')")
    assert _about(heard, "/unheard") == []

    page.send("Page.takePastRequests", {})
    heard.until(_ended(heard, "/unheard"))
    method, request = _about(heard, "/unheard")[0]
    assert method == "Network.requestWillBeSent" and request["late"] is True

    reply = page.send("Page.setListenedEvents", {"events": EVENTS})
    assert reply["quietMs"] >= 0
    page.injected.evaluate_in_caller(frame, "go('/heard')")
    heard.until(_ended(heard, "/heard"))
    assert not _about(heard, "/heard")[0][1].get("late")

    page.send("Page.setListenedEvents", {"events": []})
    page.injected.evaluate_in_caller(frame, "go('/after')")
    page.injected.evaluate_in_caller(frame, "1")
    assert _about(heard, "/after") == []


def test_what_the_context_listens_to_is_told_by_its_pages(context, site):
    context.send("Browser.setListenedEvents", {"events": ["request"]})
    page = context.new_page()
    heard = _Network(page)
    page.lifecycle.goto(site + "/go", until="load")
    page.injected.evaluate_in_caller(page.main_frame_id, "go('/context')")
    heard.until(_ended(heard, "/context"))
    assert not _about(heard, "/context")[0][1].get("late")


def test_a_request_that_ends_without_its_bytes_is_not_held_against_the_quiet(context, site):
    page = context.new_page()
    page.lifecycle.goto(site + "/blocked", until="load")
    assert "/hop" in _Site.asked, "the redirect was never asked for"
    # A whole quiet goes by: one of these requests still held as running would keep the longest quiet of this page under it.
    _a_quiet_passes(context, site)
    assert page.send("Page.setListenedEvents", {"events": EVENTS})["quietMs"] >= 500


def test_networkidle_waits_for_a_frame_that_began_while_nobody_listened(context, site):
    page = context.new_page()
    heard = _Network(page)
    page.lifecycle.goto(site + "/late-frame", until="load")
    frame = page.main_frame_id
    assert _Site.slow_asked.wait(HANG_GUARD), "the frame was never asked for"
    with page.lifecycle.state_wait(frame, "networkidle", timeout=None) as idle:
        # A page opened now has had a whole quiet: what holds this page's is the frame that is still loading.
        _a_quiet_passes(context, site)
        assert "networkidle" not in page.lifecycle.frames[frame].states
        _Site.slow_released.set()
        idle.result()
    assert _ended(heard, "/slow")(), "networkidle came before the document of the frame did"
