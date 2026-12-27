"""A `goto` that fails on a network error answers once Firefox's error page has taken the frame.

The engine reports the abort first and the error page after it. A client that raised on the abort sent its next command to the document
from before: `reload` right after a failed `goto` loaded `about:blank` again (puppeteer's `test_offline_mode`).

A state machine fed by events, tested by feeding it events. No `goto` here has a time limit: only the event under test can end a wait,
and a wait that nothing ends is the hang that `pytest.mark.timeout` reports.
"""
from __future__ import annotations

import threading

import pytest

from invisible_core.juggler import lifecycle
from invisible_core.juggler.connection import EventListeners, ProtocolError, TargetClosedError
from invisible_core.juggler.lifecycle import Lifecycle, NavigationError

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

URL = "http://h/a"
OFFLINE = "NS_ERROR_OFFLINE"


def committed(frame, navigation, url):
    return ("Page.navigationCommitted", {"frameId": frame, "navigationId": navigation, "url": url})


def started(frame, navigation):
    return ("Page.navigationStarted", {"frameId": frame, "navigationId": navigation})


def aborted(frame, navigation, text):
    return ("Page.navigationAborted", {"frameId": frame, "navigationId": navigation, "errorText": text})


class FakeConnection(EventListeners):
    """`after_navigate` is what the engine says after `Page.navigate`; `before_the_answer` what its page process had already said when it
    answers the round trip that follows a failure."""

    def __init__(self):
        super().__init__()
        self.after_navigate = ()
        self.before_the_answer = ()
        self.on_question = None
        self.questions = 0

    def send(self, method, params=None, session=None, timeout=None):
        if method == "Page.navigate":
            threading.Timer(0.05, self.feed, self.after_navigate).start()
            return {"navigationId": "N1"}
        if method == "Page.describeNode":
            self.questions += 1
            self.feed(*self.before_the_answer)
            if self.on_question:
                self.on_question()
            raise ProtocolError("unknown object")
        return None

    def feed(self, *pairs):
        for method, params in pairs:
            self.dispatch_event(method, params, "S1")


def page(text=OFFLINE):
    c = FakeConnection()
    v = Lifecycle(c, "S1")
    c.feed(("Page.frameAttached", {"frameId": "F1"}), committed("F1", "N0", "http://h/"))
    c.after_navigate = (started("F1", "N1"), aborted("F1", "N1", text))
    return c, v


def failure(v):
    with pytest.raises(NavigationError) as raised:
        v.goto(URL, timeout=None)
    return str(raised.value)


def committed_navigations(v):
    return [navigation for _, navigation, _ in v.frames["F1"]._commits]


def test_goto_raises_after_the_error_page_has_committed():
    c, v = page()
    c.before_the_answer = (started("F1", "N2"),)
    c.on_question = lambda: threading.Timer(0.2, c.feed, (committed("F1", "N2", URL),)).start()
    assert failure(v) == OFFLINE
    assert committed_navigations(v)[-1] == "N2"
    assert v.frames["F1"].url == URL


def test_a_failure_with_no_error_page_is_raised_at_once():
    c, v = page("NS_ERROR_DOWNLOAD")
    assert failure(v) == "NS_ERROR_DOWNLOAD"
    assert c.questions == 1


def test_the_error_page_that_ends_without_a_document_ends_the_wait():
    c, v = page()
    c.before_the_answer = (started("F1", "N2"),)
    c.on_question = lambda: threading.Timer(0.2, c.feed, (aborted("F1", "N2", OFFLINE),)).start()
    assert failure(v) == OFFLINE


def test_a_frame_that_leaves_ends_the_wait_with_the_failure():
    c, v = page()
    c.before_the_answer = (started("F1", "N2"),)
    c.on_question = lambda: threading.Timer(0.2, c.feed, (("Page.frameDetached", {"frameId": "F1"}),)).start()
    assert failure(v) == OFFLINE


def test_the_deadline_of_the_goto_ends_the_wait_with_the_failure(monkeypatch):
    class Over(lifecycle.Deadline):
        over = False

        def passed(self):
            return self.over

    monkeypatch.setattr(lifecycle, "Deadline", Over)
    c, v = page()
    c.before_the_answer = (started("F1", "N2"),)
    c.on_question = lambda: setattr(Over, "over", True)    # the error page never ends: the time of the goto does
    assert failure(v) == OFFLINE


def test_a_page_that_closes_under_the_question_keeps_the_failure():
    c, v = page()

    def closed():
        raise TargetClosedError("the page was closed")

    c.on_question = closed
    assert failure(v) == OFFLINE
