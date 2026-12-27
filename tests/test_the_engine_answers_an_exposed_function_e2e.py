"""``Browser.addBinding`` and ``Page.addBinding`` on the real engine: the function a client exposes, called, answered and removed.

The engine makes the function in the page itself (no script of the client runs there), says each call with ``Page.bindingCalled`` and
settles the promise of the call with ``Runtime.deliverBindingResult``; ``removeBinding`` takes the name away. This drives each command to
the engine. What a page can read of such a function, compared with stock, is proved by the wrapper's e2e.

Needs a firefox binary of the engine of the round: ``INVPW_BINARY_PATH=<firefox>``.
"""
from __future__ import annotations

import http.server
import os
import queue
import threading

import pytest

pytestmark = pytest.mark.e2e

SEED = 42
#: The third call carries back what the page got from the first two, so the test waits on the calls themselves.
DOCUMENT = """<!doctype html><title>binding</title><script>
setTimeout(async () => {
  const answer = await askContext('context', 1);
  const refused = await askPage('page').then(() => 'no error', error => [error instanceof Error, error.name, error.message]);
  askPage(String(askContext), answer, refused);
}, 0);
</script>"""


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
    launched = launch(path, prefs=prefs, profile_dir=str(tmp_path_factory.mktemp("exposed_function") / "p"),
                      env=build_launch_env(prefs, exit_has_no_ipv4=False), headless=True, seed=SEED, exit=None)
    try:
        yield launched
    finally:
        launched.close()


def test_an_exposed_function_is_called_answered_and_removed(browser, site):
    context = browser.new_context()
    try:
        context.send("Browser.addBinding", {"name": "askContext"})
        page = context.new_page()
        calls = queue.Queue()
        page.on_event(lambda method, params: calls.put(params) if method == "Page.bindingCalled" else None)
        page.send("Page.addBinding", {"name": "askPage"})
        page.lifecycle.goto(site, until="load")

        def answer(call, **what):
            page.send("Runtime.deliverBindingResult",
                      dict(what, executionContextId=call["executionContextId"], seq=call["seq"]))

        first = calls.get()
        assert (first["name"], first["args"], first["address"]) == ("askContext", [{"s": "context"}, {"n": 1}], site)
        answer(first, result="from the client")
        second = calls.get()
        assert (second["name"], second["args"]) == ("askPage", [{"s": "page"}])
        answer(second, error={"name": "TypeError", "message": "refused by the client"})

        source, got, refused = calls.get()["args"]
        assert " ".join(source["s"].split()) == "function askContext() { [native code] }"
        assert got == {"s": "from the client"}
        assert refused["a"] == [{"b": True}, {"s": "TypeError"}, {"s": "refused by the client"}]

        context.send("Browser.removeBinding", {"name": "askContext"})
        page.send("Page.removeBinding", {"name": "askPage"})
        left = page.injected.evaluate_in_caller(page.main_frame_id, "typeof window.askContext + ' ' + typeof window.askPage")
        assert left == "undefined undefined"
    finally:
        context.close()
