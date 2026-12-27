"""The requests of a page are observed only while somebody listens to them.

The engine reports a page's requests only while the client says it listens (`Page.setListenedEvents`). With no listener no
`Network` event arrives, so a networkidle judged all the same would be a silence nobody heard. Known-bad input: a lifecycle
that judges every page from its birth.
"""

from __future__ import annotations

import time

from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.lifecycle import IDLE_QUIET, Lifecycle

S = "S1"


class _Answer:
    def __init__(self, quiet_ms):
        self.quiet_ms = quiet_ms

    def outcome(self):
        return {"quietMs": self.quiet_ms}, 0


class _Engine(EventListeners):
    """Records what it is told to listen to; the reply to the command that turns the listening on is the test's (`answer`)."""

    def __init__(self):
        super().__init__()
        self.told = []
        self.pending = []

    def send(self, method, params=None, session=None, timeout=30):
        return None

    def send_async(self, method, params=None, session=None, on_done=None, timeout=None):
        assert method == "Page.setListenedEvents", method
        self.told.append(params["events"])
        if on_done is not None:
            self.pending.append(on_done)

    def answer(self, quiet_ms=0):
        self.pending.pop(0)(_Answer(quiet_ms))

    def say(self, event, **params):
        self.dispatch_event(event, params, S)


def _loaded():
    engine = _Engine()
    page = Lifecycle(engine, S)
    engine.say("Page.frameAttached", frameId="F1")
    engine.say("Page.eventFired", frameId="F1", name="load")
    return engine, page


def _states(page):
    return page.frames["F1"].states


def _request(engine, request, late):
    engine.say("Network.requestWillBeSent", requestId=request, frameId="F1", method="GET", url="http://a/" + request, late=late)


def test_the_engine_is_told_the_union_of_the_listeners_and_only_when_it_changes():
    engine, page = _loaded()
    one, two = object(), object()
    page.listen(one, ("request",))
    page.listen(two, ("request",))
    page.listen(two, ("response",))
    page.listen(one, ())
    page.listen(two, ())
    page.listen(two, ())
    assert engine.told == [["request"], ["request", "response"], ["response"], []]


def test_with_nobody_listening_no_networkidle_comes():
    engine, page = _loaded()
    time.sleep(IDLE_QUIET * 2)
    assert "networkidle" not in _states(page)
    assert "networkidle2" not in _states(page)
    assert engine.told == []


def test_a_page_that_was_quiet_while_unheard_has_its_quiets_at_the_reply():
    engine, page = _loaded()
    page.listen(object(), ("request",))
    assert "networkidle" not in _states(page)
    engine.answer(quiet_ms=int(IDLE_QUIET * 1000))
    assert {"networkidle", "networkidle2"} <= _states(page)


def test_a_page_not_yet_quiet_is_judged_from_the_reply_on():
    engine, page = _loaded()
    page.listen(object(), ("request",))
    time.sleep(IDLE_QUIET * 2)
    assert "networkidle" not in _states(page), "judged before the engine reported anything"
    engine.answer(quiet_ms=0)
    began = time.monotonic()
    page.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 6)
    assert time.monotonic() - began > IDLE_QUIET * 0.5


def test_a_request_still_running_when_the_listening_starts_holds_networkidle():
    """The engine says the requests it saw while nobody listened before it answers the command."""
    engine, page = _loaded()
    page.listen(object(), ("request",))
    _request(engine, "r1", late=True)
    engine.answer(quiet_ms=0)
    time.sleep(IDLE_QUIET * 2)
    assert "networkidle" not in _states(page)
    engine.say("Network.requestFinished", requestId="r1")
    page.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 6)


def test_a_request_told_late_breaks_no_silence():
    engine, page = _loaded()
    page.listen(object(), ("request",))
    engine.answer(quiet_ms=0)
    heard_from = page._last_activity, page._last_crowded
    time.sleep(IDLE_QUIET * 0.1)
    for request in ("r1", "r2", "r3"):
        _request(engine, request, late=True)
    for request in ("r1", "r2", "r3"):
        engine.say("Network.requestFinished", requestId=request, late=True)
    assert (page._last_activity, page._last_crowded) == heard_from
    assert page.inflight == 0


def test_a_wait_on_networkidle_listens_for_as_long_as_it_lasts():
    engine, page = _loaded()
    with page.state_wait("F1", "networkidle", timeout=5):
        assert engine.told == [["networkIdle"]]
    assert engine.told == [["networkIdle"], []]


def test_what_the_context_listens_to_observes_the_page_and_is_not_sent_again():
    engine, page = _loaded()
    page.context_listens(("request",))
    assert engine.told == []
    page.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 6)
    assert engine.told == [["networkIdle"], []]
    assert engine.pending == [], "the wait asked for a reply of its own"
