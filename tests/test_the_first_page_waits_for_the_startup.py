"""The first window of a session is opened by Firefox at the end of its startup, and the first command that needs it waits.

⛔ Every launch passed `-silent`, so Firefox opened no window and the first page of the session was born before the startup
had finished: a page read it (redirects, XHR, what a third visit of a document loads). The launch line now ends with
`about:blank`, so Firefox finishes its startup on its own window, and `Browser.enable` is answered only then, one to two
seconds later. Those are not paid inside the launch: the command is written there and waited on by the first command that
needs its answer, under the same deadline, `launch(timeout=)`.

The browser is the fake of `test_a_launch_has_one_deadline`, with two things the engine does: a context command before the
answer of `Browser.enable` is refused, and the pages that exist are announced before that answer. Its startup ends when a
command starts to wait for it, so no verdict here depends on how long anything takes.
"""
from __future__ import annotations

import json
import os
import threading

import pytest

from invisible_core import generate_profile
from invisible_core.juggler import connection, instance
from invisible_core.juggler.connection import NUL, ProtocolError, ReplyTimeout
from invisible_core.juggler.deadline import Deadline
from invisible_core.prefs import compose_session_prefs

from test_a_launch_has_one_deadline import _Browser, _launch

# Only against a hang: an engine that is never answered would be waited on for ever.
pytestmark = pytest.mark.timeout(60)


class _Engine(_Browser):
    def __init__(self, silent=(), **kw):
        super().__init__(**kw)
        self.argv = []
        self.enabled = False
        self.silent = set(silent)                 # commands it never answers
        self.answer_enable = threading.Event()    # set when somebody starts to wait for `Browser.enable`
        self.answered = []                        # commands whose answer was written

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
        if method in self.silent:
            return
        if method == "Browser.enable":
            self.answer_enable.wait()
        result = {}
        if method in self.refuses:
            self.answered.append(method)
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
        self.answered.append(method)
        self._write(from_w, {"id": msg["id"], "result": result})


class _Files:
    removed = False

    def remove(self):
        self.removed = True


def _session(monkeypatch, engine, files=None, deadline=None):
    """The launch and the `Browser` over it, and the list of the waits for `Browser.enable`, filled as they start."""
    conn = _launch(monkeypatch, engine)
    if deadline is not None:
        conn._startup = deadline
    waits = []
    wait = connection.PendingReply.wait

    def noted(reply, *args, **kwargs):
        if reply.method == "Browser.enable":
            waits.append(reply.method)
            engine.answer_enable.set()
        return wait(reply, *args, **kwargs)

    monkeypatch.setattr(connection.PendingReply, "wait", noted)
    browser, failed = None, None
    try:
        browser = instance.Browser(conn, "151.0", files=files)
    except (ReplyTimeout, ProtocolError) as exc:
        conn.close()
        failed = exc
    assert browser is not None, "the launch waited for Browser.enable, and failed on it: %s" % failed
    return browser, waits


@pytest.mark.unit
def test_the_launch_line_ends_with_a_page_of_its_own_and_has_no_silent(monkeypatch):
    engine = _Engine()
    conn = _launch(monkeypatch, engine)
    try:
        assert "-silent" not in engine.argv
        assert engine.argv[-1] == "about:blank"
    finally:
        conn.close()


@pytest.mark.unit
def test_the_launch_does_not_wait_for_the_end_of_the_startup(monkeypatch):
    engine = _Engine()
    browser, waits = _session(monkeypatch, engine)
    try:
        assert not waits, "the launch waited for the end of the browser's startup"
        browser.new_context()
        assert engine.methods.index("Browser.enable") < engine.methods.index("Browser.createBrowserContext")
    finally:
        browser.close()


@pytest.mark.unit
@pytest.mark.parametrize("first", ["new_context", "default_context"])
def test_a_startup_past_the_deadline_is_told_by_the_first_command_that_waited(monkeypatch, first):
    engine = _Engine(silent=("Browser.enable",))
    browser, _ = _session(monkeypatch, engine, deadline=Deadline(0))   # nothing is left of the launch's timeout
    with pytest.raises(ReplyTimeout, match="Timeout 0ms exceeded while the browser was starting") as caught:
        getattr(browser, first)()
    assert isinstance(caught.value, TimeoutError)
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
    browser.wait_reaped()
    assert files.removed, "the session's directories were left behind"
    browser.close()


@pytest.mark.unit
def test_a_close_before_the_first_context_waits_for_the_startup(monkeypatch):
    engine = _Engine()
    browser, waits = _session(monkeypatch, engine)
    assert not waits, "the launch waited for the end of the browser's startup"
    browser.close()
    assert waits, "close did not wait for the end of the startup"
    assert "Browser.enable" in engine.answered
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


def test_a_session_never_restores_the_tabs_of_a_browser_that_was_killed():
    """The launch has a window now: a profile whose browser was killed would load its tabs again in it, which no client is told of."""
    profile = generate_profile(42)
    prefs = compose_session_prefs(profile, timezone="America/New_York").prefs
    assert prefs.get("browser.sessionstore.resume_from_crash") is False
    own = compose_session_prefs(profile, timezone="America/New_York",
                                extra_prefs={"browser.sessionstore.resume_from_crash": True}).prefs
    assert own["browser.sessionstore.resume_from_crash"] is True
