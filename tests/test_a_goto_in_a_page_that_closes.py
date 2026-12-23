"""A `goto` in flight when its page closes ends with TargetClosedError, as Playwright's does; a `goto` stopped for any
other reason keeps its own error.

The known-bad input, measured with `window.close()` while a slow document was loading: the engine sends
`Page.navigationAborted` (NS_BINDING_ABORTED) and `Browser.detachedFromTarget` right after it, in that order, and the
caller got the abort as the error of its `goto`.

No browser starts here: the engine is a double that sends the events in the measured order and answers the one command
asked after an abort as the engine does (the page that is there refuses it, the page that closed never answers and the
detach ends it, which `test_a_closed_page_ends_its_commands.py` holds on the connection).
"""
from __future__ import annotations

import threading

import pytest

from invisible_core.juggler import lifecycle
from invisible_core.juggler.connection import (
    EventListeners, ProtocolError, ReplyTimeout, TargetClosedError)
from invisible_core.juggler.deadline import Deadline
from invisible_core.juggler.lifecycle import Lifecycle, NavigationError, NavigationInterrupted

pytestmark = pytest.mark.timeout(60)

S = "S1"
F = "mainframe-11"
OURS = "nav-7"
URL = "http://127.0.0.1/slow"


class _Engine(EventListeners):
    def __init__(self, page_closes: bool, events) -> None:
        super().__init__()
        self.page_closes = page_closes
        self.events = events
        self.asked: list = []
        self.silent = False      # the page stays and never answers the question
        self.bound = object()    # the limit the question was sent with

    def send_placed(self, method, params=None, session=None, timeout=None):
        place = self.delivered      # the reply's place, read before any event of the navigation is sent
        result = self.send(method, params, session, timeout)
        if method == "Page.navigate":
            threading.Thread(target=self._emit, daemon=True).start()
        return result, place

    def send(self, method, params=None, session=None, timeout=None):
        self.asked.append(method)
        if method == "Page.navigate":
            return {"navigationId": OURS}
        assert method == "Page.describeNode" and session == S, (method, session)
        self.bound = timeout
        if self.silent:
            raise ReplyTimeout("no reply")
        if self.page_closes:
            raise TargetClosedError("Target page, context or browser has been closed")
        raise ProtocolError("no such object")

    def _emit(self) -> None:
        for method, params in self.events:
            self.dispatch_event(method, params, S)


def _goto(page_closes: bool, events):
    engine = _Engine(page_closes, events)
    life = Lifecycle(engine, S)
    engine.dispatch_event("Page.frameAttached", {"frameId": F}, S)
    return engine, lambda: life.goto(URL, frame_id=F, timeout=None)


_STARTED = ("Page.navigationStarted", {"frameId": F, "navigationId": OURS})
_ABORTED = ("Page.navigationAborted", {"frameId": F, "navigationId": OURS, "errorText": "NS_BINDING_ABORTED"})


def test_a_goto_whose_page_closes_ends_with_target_closed():
    _, goto = _goto(True, [_STARTED, _ABORTED])
    with pytest.raises(TargetClosedError):
        goto()


def test_a_goto_stopped_in_a_page_that_stays_keeps_its_abort():
    engine, goto = _goto(False, [_STARTED, _ABORTED])
    with pytest.raises(NavigationError) as error:
        goto()
    assert str(error.value) == "NS_BINDING_ABORTED"
    assert engine.asked == ["Page.navigate", "Page.describeNode"]


def test_a_goto_interrupted_by_another_navigation_asks_nothing_more():
    engine, goto = _goto(False, [
        _STARTED,
        ("Page.navigationStarted", {"frameId": F, "navigationId": "nav-8"}),
        ("Page.navigationCommitted", {"frameId": F, "navigationId": "nav-8", "url": "http://127.0.0.1/other"})])
    with pytest.raises(NavigationInterrupted):
        goto()
    assert engine.asked == ["Page.navigate"]


class _Spent(Deadline):
    """A deadline that has little left, whatever the clock says."""

    def left(self, floor: float = 0.0):
        return None if self.seconds is None else LEFT


LEFT = 7.0


@pytest.mark.parametrize("timeout, bound", [(30.0, LEFT), (None, None)])
def test_a_page_that_does_not_answer_keeps_the_abort_within_the_gotos_deadline(monkeypatch, timeout, bound):
    monkeypatch.setattr(lifecycle, "Deadline", _Spent)
    engine = _Engine(False, [_STARTED, _ABORTED])
    engine.silent = True
    life = Lifecycle(engine, S)
    engine.dispatch_event("Page.frameAttached", {"frameId": F}, S)
    with pytest.raises(NavigationError) as error:
        life.goto(URL, frame_id=F, timeout=timeout)
    assert str(error.value) == "NS_BINDING_ABORTED"
    assert engine.bound == bound
