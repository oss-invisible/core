"""A child frame whose document is over without `load` holds no wait that asks
for the children.

A child that calls `window.stop()` after it committed sends no `load` and no
`navigationAborted`: its states stay `commit` and `domcontentloaded`, and a
wait with `children=True` ran to its timeout (measured on firefox-79: 3 rounds
in 42; pyppeteer on Chrome, none in 109).

The mark that closes such a child is its own, never a state: what the child's
document did not send stays unsaid for a wait on the child itself.
"""
from __future__ import annotations

import threading

import pytest

from _listening import Listening
from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.lifecycle import Lifecycle

#: The timeout bounds a hang (a wait that asks its question holding its lock);
#: no outcome here depends on it.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


class StillWaiting(Exception):
    """The wait would block with nothing left that could wake it."""


class FakeConnection(Listening, EventListeners):
    """Answers the one command such a wait sends, `Page.describeNode`, after
    the events the asked frame's process had already said."""

    def __init__(self):
        super().__init__()
        self.asked = []
        self.already_said = {}

    def send(self, method, params=None, session=None, timeout=None):
        assert method == "Page.describeNode"
        self.asked.append(params["frameId"])
        said = self.already_said.pop(params["frameId"], ())
        # From another thread, as the reader does: it needs the wait's lock.
        reader = threading.Thread(target=self._deliver, args=(said,),
                                  daemon=True)
        reader.start()
        reader.join()

    def _deliver(self, said):
        for method, params in said:
            self.dispatch_event(method, params, "S1")


def events(v, *pairs):
    for method, params in pairs:
        v.c.dispatch_event(method, params, "S1")


def attached(frame, parent=None):
    return "Page.frameAttached", {"frameId": frame, "parentFrameId": parent}


def started(frame, navigation):
    return ("Page.navigationStarted",
            {"frameId": frame, "navigationId": navigation})


def committed(frame, navigation):
    return ("Page.navigationCommitted",
            {"frameId": frame, "navigationId": navigation,
             "url": "http://a/%s" % navigation, "name": ""})


def aborted(frame, navigation):
    return ("Page.navigationAborted",
            {"frameId": frame, "navigationId": navigation,
             "errorText": "NS_BINDING_ABORTED"})


def fired(frame, name):
    return "Page.eventFired", {"frameId": frame, "name": name}


def requested(request, frame, navigation=None):
    params = {"requestId": request, "frameId": frame, "method": "GET",
              "url": "http://a/%s" % request}
    if navigation:
        params["navigationId"] = navigation
    return "Network.requestWillBeSent", params


def ended(request, error=None):
    if error:
        return ("Network.requestFailed",
                {"requestId": request, "errorCode": error})
    return "Network.requestFinished", {"requestId": request}


def page():
    """A page whose document `A` has committed."""
    c = FakeConnection()
    v = Lifecycle(c, "S1")
    v.context_listens(("networkIdle",))
    events(v, attached("F1"), started("F1", "A"), committed("F1", "A"))
    block = v._cv.wait

    def block_while_something_can_wake(timeout=None):
        # Every event is delivered before a wait here: only the quiet's own
        # timer could still wake it.
        if not v._settle_pending:
            raise StillWaiting()
        return block(timeout)

    v._cv.wait = block_while_something_can_wake
    return c, v


def stopped_after_its_commit():
    """The order the browser reports, `window.stop()` between the child's
    commit and its `load`."""
    c, v = page()
    events(v,
           attached("C1", "F1"), started("C1", "c1"),
           requested("doc", "C1", "c1"),
           fired("F1", "DOMContentLoaded"),
           committed("C1", "c1"),
           requested("image", "C1"),
           ended("doc"),
           ended("image", "NS_BINDING_ABORTED"),
           fired("F1", "load"),
           fired("C1", "DOMContentLoaded"))
    return c, v


def wait(v, state="load"):
    return v.wait_for_state("F1", state, navigation="A", timeout=None,
                            children=True)


def test_a_child_stopped_before_its_commit_holds_no_wait():
    c, v = page()
    events(v, attached("C1", "F1"), started("C1", "c1"), aborted("C1", "c1"),
           fired("F1", "DOMContentLoaded"))
    assert wait(v, "domcontentloaded") == "A"


def test_a_child_stopped_after_its_commit_holds_no_wait():
    c, v = stopped_after_its_commit()
    assert wait(v) == "A"
    # Nothing is said for the child: a wait on it still waits, as before.
    assert v.frame("C1").states == {"commit", "domcontentloaded"}
    with pytest.raises(StillWaiting):
        v.wait_for_state("C1", "load", timeout=None)


@pytest.mark.parametrize("state", ["networkidle", "networkidle2"])
def test_a_stopped_child_holds_no_quiet(state):
    c, v = stopped_after_its_commit()
    assert wait(v, state) == "A"
    assert state not in v.frame("C1").states


def test_a_child_that_starts_after_its_parents_load_is_waited_for():
    c, v = page()
    events(v, fired("F1", "load"), attached("C1", "F1"), started("C1", "c1"),
           committed("C1", "c1"))
    with pytest.raises(StillWaiting):
        wait(v)
    assert c.asked == []
    events(v, fired("C1", "load"))
    assert wait(v) == "A"


def test_a_stopped_child_that_navigates_again_is_waited_for():
    c, v = stopped_after_its_commit()
    events(v, started("C1", "c2"), committed("C1", "c2"))
    with pytest.raises(StillWaiting):
        wait(v)
    events(v, fired("C1", "load"))
    assert wait(v) == "A"


def test_a_child_still_fetching_after_its_parents_load_is_waited_for():
    """A `loading=lazy` iframe does not hold its parent's `load`."""
    c, v = page()
    events(v, attached("C1", "F1"), started("C1", "c1"),
           requested("doc", "C1", "c1"), committed("C1", "c1"),
           requested("image", "C1"), fired("F1", "load"))
    with pytest.raises(StillWaiting):
        wait(v)
    assert c.asked == []
    events(v, ended("doc"), ended("image"), fired("C1", "load"))
    assert wait(v) == "A"


def test_the_frames_below_a_stopped_child_are_over_with_it():
    c, v = page()
    events(v,
           attached("C1", "F1"), started("C1", "c1"), committed("C1", "c1"),
           attached("C2", "C1"), started("C2", "c2"), committed("C2", "c2"),
           fired("F1", "load"))
    assert wait(v) == "A"


def test_a_child_that_never_started_is_neither_waited_for_nor_asked():
    c, v = page()
    events(v, attached("L1", "F1"), fired("F1", "load"))
    assert wait(v) == "A"
    assert c.asked == []


@pytest.mark.parametrize("holder", ["C1", "F1"])
def test_a_childs_load_on_its_way_is_taken_in_before_the_wait_ends(holder):
    """A frame of another site: its `load` reaches the client after its
    parent's, before its own process answers, or its parent's when Juggler
    held it back with the commit."""
    c, v = page()
    events(v, attached("C1", "F1"), started("C1", "c1"), committed("C1", "c1"),
           fired("F1", "load"))
    c.already_said[holder] = [fired("C1", "load")]
    assert wait(v) == "A"
    assert "load" in v.frame("C1").states
    assert c.asked == ["C1", "F1"]


def test_a_navigation_told_after_the_stop_is_waited_for():
    """The engine says a stop before its cause."""
    c, v = page()
    events(v, attached("C1", "F1"), started("C1", "c1"), aborted("C1", "c1"),
           fired("F1", "load"))
    c.already_said["C1"] = [started("C1", "c2")]
    with pytest.raises(StillWaiting):
        wait(v)
    events(v, committed("C1", "c2"), fired("C1", "load"))
    assert wait(v) == "A"
