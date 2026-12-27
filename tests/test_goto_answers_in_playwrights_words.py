"""`goto` fails with the words Playwright's own client uses, and a test id set
on a context reaches the injected script.

Playwright answers a navigation that ran out of time with "Timeout <ms>ms exceeded." and a call log that names the url
and the state it waited for; it answers a frame removed under the navigation with "Frame was detached", at the detach
and not at the deadline; and `selectors.set_test_id_attribute` changes the attribute the strict-mode errors name a node
by. The client carried its own diagnostic sentence, slept the whole bound on a detached frame and always built the
injected script with "data-testid".
"""
from __future__ import annotations

import pytest

from _listening import Listening
from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.injected import UTILITY_WORLD, FrameDetached, InjectedScript
from invisible_core.juggler.lifecycle import Lifecycle

pytestmark = pytest.mark.unit

S = "S1"
URL = "http://a.test/"
LOG = '  - navigating to "%s", waiting until "%s"'


class _Navigation(Listening, EventListeners):
    """A `Page.navigate` that starts in `frame` and never commits."""

    def __init__(self, frame):
        super().__init__()
        self.frame = frame

    def send(self, method, params=None, session=None, timeout=None):
        if method == "Page.navigate":
            self.dispatch_event("Page.navigationStarted",
                                {"frameId": self.frame, "navigationId": "N1"}, S)
            return {"navigationId": "N1"}
        return {}


class _OneSleep:
    """The lifecycle's condition, with what happens while the waiter sleeps played by the test: no clock and no thread.

    `meanwhile` runs when the wait goes to sleep and has to wake it; a sleep that nothing wakes fails the test."""

    def __init__(self, condition, meanwhile):
        self.condition, self.meanwhile = condition, meanwhile
        self.slept = self.woken = False

    def wait(self, timeout=None):
        assert not self.slept, "the wait went back to sleep for a frame that is gone"
        self.slept, self.woken = True, False
        self.meanwhile()
        assert self.woken, "the wait is asleep and nothing woke it"
        return True

    def notify_all(self):
        self.woken = True
        self.condition.notify_all()

    def __enter__(self):
        return self.condition.__enter__()

    def __exit__(self, *exc):
        return self.condition.__exit__(*exc)

    def __getattr__(self, name):
        return getattr(self.condition, name)


def tree(connection):
    lifecycle = Lifecycle(connection, S)
    lifecycle.context_listens(("networkIdle",))
    connection.dispatch_event("Page.frameAttached", {"frameId": "F1"}, S)
    connection.dispatch_event("Page.frameAttached", {"frameId": "F2", "parentFrameId": "F1"}, S)
    return lifecycle


def detach(connection):
    connection.dispatch_event("Page.frameDetached", {"frameId": "F2"}, S)


@pytest.mark.parametrize("until", ["load", "networkidle"])
def test_a_goto_that_runs_out_of_time_answers_as_playwright_does(until):
    lifecycle = tree(_Navigation("F1"))

    # A budget of nothing: the deadline has passed by the first look, whatever the load of the machine.
    with pytest.raises(TimeoutError) as late:
        lifecycle.goto(URL, until=until, timeout=0)

    assert str(late.value) == "Timeout 0ms exceeded."
    assert late.value.log == [LOG % (URL, until)]


def test_a_goto_ends_when_its_frame_is_detached():
    connection = _Navigation("F2")
    lifecycle = tree(connection)
    lifecycle._cv = sleep = _OneSleep(lifecycle._cv, lambda: detach(connection))

    with pytest.raises(FrameDetached) as gone:
        lifecycle.goto(URL, frame_id="F2", timeout=None)

    assert sleep.slept, "the goto ended before its frame was detached"
    assert str(gone.value) == "Frame was detached"
    assert gone.value.log == [LOG % (URL, "load")]


def test_a_wait_that_begins_after_the_detach_does_not_sleep():
    connection = _Navigation("F2")
    lifecycle = tree(connection)
    detach(connection)
    lifecycle._cv = sleep = _OneSleep(lifecycle._cv, lambda: None)

    with pytest.raises(FrameDetached) as gone:
        lifecycle.wait_for_state("F2", "load", timeout=None)

    assert not sleep.slept
    assert str(gone.value) == "Frame was detached"


def test_a_frame_that_goes_to_another_site_under_its_goto_is_not_detached():
    """An iframe that leaves for another site changes process: the new one announces the frame again, same id, and
    re-sends the navigation. Nothing says `frameDetached`, and the goto ends on the new document."""
    connection = _Navigation("F2")
    lifecycle = tree(connection)

    def move():
        for method, params in (
                ("Page.frameAttached", {"frameId": "F2", "parentFrameId": "F1"}),
                ("Page.navigationStarted", {"frameId": "F2", "navigationId": "N1"}),
                ("Page.navigationCommitted", {"frameId": "F2", "navigationId": "N1", "url": URL}),
                ("Page.eventFired", {"frameId": "F2", "name": "load"})):
            connection.dispatch_event(method, params, S)

    lifecycle._cv = sleep = _OneSleep(lifecycle._cv, move)

    lifecycle.goto(URL, frame_id="F2", timeout=None)

    assert sleep.slept, "the goto answered before its frame moved"
    assert lifecycle.frames["F2"].url == URL


class _Scripts(EventListeners):
    """Answers every build of the injected script, and keeps its source."""

    def __init__(self):
        super().__init__()
        self.built = []

    def send(self, method, params=None, session=None, timeout=None):
        if method == "Runtime.evaluate":
            self.built.append(params["expression"])
            return {"result": {"objectId": "script-%d" % len(self.built)}}
        return {}


def test_the_injected_script_is_built_with_the_test_id_attribute_of_the_context():
    connection = _Scripts()
    injected = InjectedScript(connection, S)
    connection.dispatch_event("Runtime.executionContextCreated",
                              {"executionContextId": "c1",
                               "auxData": {"frameId": "F1", "name": UTILITY_WORLD}}, S)

    first = injected._script("F1")
    assert '"testIdAttributeName": "data-testid"' in connection.built[-1]

    injected.set_test_id_attribute("data-custom-id")
    second = injected._script("F1")

    assert '"testIdAttributeName": "data-custom-id"' in connection.built[-1]
    assert second != first
    assert injected._script("F1") == second
    assert len(connection.built) == 2
