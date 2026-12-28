"""At every message of a page the lifecycle looks for the frames that are owed a
quiet (`Lifecycle._settle`), and it built the two lists of them before looking
at how many requests were in flight. While a page loads there are almost always
some, so the lists were built to be thrown away, once per message (F545).

What is asserted is how many times the frames are read, never a time, and that
the quiets are still given once the requests end.
"""
from __future__ import annotations

import pytest

from _listening import Listening
from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.lifecycle import IDLE_QUIET, Lifecycle

pytestmark = pytest.mark.unit

MESSAGES = 1000


class FakeConnection(Listening, EventListeners):
    def send(self, method, params=None, session=None, timeout=30):
        return None


class CountedFrames(dict):
    reads = 0

    def values(self):
        self.reads += 1
        return super().values()


def _loaded():
    c = FakeConnection()
    v = Lifecycle(c, "S1")
    v.context_listens(("networkIdle",))
    for method, params in (("Page.frameAttached", {"frameId": "F1"}),
                           ("Page.eventFired", {"frameId": "F1", "name": "load"})):
        c.dispatch_event(method, params, "S1")
    return c, v


def _hold(c, count):
    for i in range(count):
        c.dispatch_event("Network.requestWillBeSent", {"requestId": f"held{i}"}, "S1")


def _messages(c):
    """MESSAGES network messages, one request after the other."""
    for i in range(MESSAGES // 2):
        c.dispatch_event("Network.requestWillBeSent", {"requestId": f"R{i}"}, "S1")
        c.dispatch_event("Network.requestFinished", {"requestId": f"R{i}"}, "S1")


@pytest.mark.parametrize("in_flight, lists_per_message", [
    # More than two: neither quiet can be given.
    (3, 0),
    # One: networkidle cannot, networkidle2 can, and it needs its two lists.
    (1, 2),
])
def test_only_a_quiet_the_requests_in_flight_allow_reads_the_frames(in_flight, lists_per_message):
    c, v = _loaded()
    _hold(c, in_flight)
    v.frames = CountedFrames(v.frames)
    _messages(c)
    assert v.frames.reads == lists_per_message * MESSAGES


def test_the_quiets_are_still_given_once_the_requests_end():
    c, v = _loaded()
    _hold(c, 3)
    _messages(c)
    for i in range(3):
        c.dispatch_event("Network.requestFinished", {"requestId": f"held{i}"}, "S1")
    v.wait_for_state("F1", "networkidle", timeout=IDLE_QUIET * 4)
    v.wait_for_state("F1", "networkidle2", timeout=IDLE_QUIET * 4)
