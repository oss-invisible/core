"""The first window of a session is opened by Firefox at the end of its startup, and the first command that needs it waits.

⛔ Every launch passed `-silent`, so Firefox opened no window and the first page of the session was born before the startup
had finished: a page read it (redirects, XHR, what a third visit of a document loads). The launch line now ends with
`about:blank`, so Firefox finishes its startup on its own window, and `Browser.enable` is answered only then, one to two
seconds later. Those are not paid inside the launch: the command is written there and waited on by the first command that
needs its answer, under the same deadline, `launch(timeout=)`.

The browser is the fake of `test_a_launch_has_one_deadline`, with two things the engine does: a context command before the
answer of `Browser.enable` is refused, and the pages that exist are announced before that answer.
"""
from __future__ import annotations

import json
import os
import time

import pytest

from invisible_core.juggler import connection, instance
from invisible_core.juggler.connection import NUL, ProtocolError, ReplyTimeout

from test_a_launch_has_one_deadline import _Browser, _launch


class _Engine(_Browser):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.argv = []
        self.enabled = False
        self.exited_at_enable = False

    def spawn(self, executable, argv, env):
        self.argv = list(argv)
        return super().spawn(executable, argv, env)

    def _write(self, from_w, msg):
        with self._exit_lock:
            if not self._exited:
                os.write(from_w, json.dumps(msg).encode() + NUL)

    def _attach(self, from_w, target, session, context=None):
        info = {"targetId": target, "type": "page"}
        if context:
            info["browserContextId"] = context
        self._write(from_w, {"method": "Browser.attachedToTarget",
                             "params": {"sessionId": session, "targetInfo": info}})

    def _answer(self, from_w, msg):
        method = msg["method"]
        self.params[method] = msg.get("params")
        self.methods.append(method)
        time.sleep(self.answers.get(method, 0.0))
        result = {}
        if method in self.refuses:
            return self._write(from_w, {"id": msg["id"], "error": {"message": "refused here"}})
        if method == "Browser.enable":
            # The window of the launch, which exists when the startup ends.
            self._attach(from_w, "T-launch", "S-launch")
            self._write(from_w, {"method": "Page.frameAttached", "params": {"frameId": "F1"},
                                 "sessionId": "S-launch"})
            self.enabled = True
        elif method == "Browser.createBrowserContext":
            if not self.enabled:
                return self._write(from_w, {"id": msg["id"],
                                            "error": {"message": "Browser domain is not enabled"}})
            self._attach(from_w, "T-asked", "S-asked", "CTX")
            result = {"browserContextId": "CTX"}
        self._write(from_w, {"id": msg["id"], "result": result})


class _Files:
    removed = False

    def remove(self):
        self.removed = True


def _session(monkeypatch, engine, ready_timeout=10.0, files=None):
    """The launch and the `Browser` over it, and how long the two took."""
    started = time.monotonic()
    conn = _launch(monkeypatch, engine, ready_timeout=ready_timeout)
    try:
        browser = instance.Browser(conn, "151.0", files=files)
    except (ReplyTimeout, ProtocolError) as exc:
        conn.close()
        pytest.fail("the launch waited for Browser.enable: %s" % exc)
    return browser, time.monotonic() - started


@pytest.mark.unit
def test_the_launch_line_ends_with_a_page_of_its_own_and_has_no_silent(monkeypatch):
    engine = _Engine()
    conn = _launch(monkeypatch, engine, ready_timeout=3.0)
    try:
        assert "-silent" not in engine.argv
        assert engine.argv[-1] == "about:blank"
    finally:
        conn.close()


@pytest.mark.unit
def test_the_launch_does_not_wait_for_the_end_of_the_startup(monkeypatch):
    engine = _Engine(answers={"Browser.enable": 1.5})
    browser, took = _session(monkeypatch, engine)
    try:
        assert took < 1.0, "the launch took %.2f s with Browser.enable answered after 1.5 s" % took
        browser.new_context()
        assert engine.methods.index("Browser.enable") < engine.methods.index("Browser.createBrowserContext")
    finally:
        browser.close()


@pytest.mark.unit
@pytest.mark.parametrize("first", ["new_context", "default_context"])
def test_a_startup_past_the_deadline_is_told_by_the_first_command_that_waited(monkeypatch, first):
    engine = _Engine(answers={"Browser.enable": 30.0})
    started = time.monotonic()
    browser, _ = _session(monkeypatch, engine, ready_timeout=1.5)
    with pytest.raises(ReplyTimeout, match="Timeout 1500ms exceeded while the browser was starting") as caught:
        getattr(browser, first)()
    assert isinstance(caught.value, TimeoutError)
    assert time.monotonic() - started < 3.0
    assert engine.process.poll() is not None, "the browser was left running"
    browser.close()   # already said: closing what is closed says nothing


@pytest.mark.unit
@pytest.mark.parametrize("first", ["new_context", "default_context", "close"])
def test_a_startup_the_engine_refuses_is_told_and_the_browser_is_closed(monkeypatch, first):
    engine = _Engine(refuses=("Browser.enable",))
    files = _Files()
    browser, _ = _session(monkeypatch, engine, files=files)
    with pytest.raises(ProtocolError, match="Browser.enable: refused here"):
        getattr(browser, first)()
    assert engine.process.poll() is not None, "the browser was left running"
    browser.wait_reaped(timeout=10)
    assert files.removed, "the session's directories were left behind"
    browser.close()


@pytest.mark.unit
def test_a_close_before_the_first_context_waits_for_the_startup(monkeypatch):
    engine = _Engine(answers={"Browser.enable": 1.0})
    browser, _ = _session(monkeypatch, engine)
    started = time.monotonic()
    browser.close()
    assert time.monotonic() - started > 0.5, "close did not wait for the end of the startup"
    assert engine.process.poll() is not None


@pytest.mark.unit
def test_the_window_of_the_launch_is_not_a_page_of_the_session(monkeypatch):
    engine = _Engine()
    browser, _ = _session(monkeypatch, engine)
    try:
        browser.new_context()
        assert browser.targets_in("CTX") == ["T-asked"]
        assert browser.targets_in(None) == []
        # And nothing is kept for it: it will never have a reader.
        assert browser.replay("S-launch", lambda *a: None) == 0
    finally:
        browser.close()
