"""`goto` fails with the words Playwright's own client uses, and a test id set
on a context reaches the injected script.

Playwright answers a navigation that ran out of time with "Timeout <ms>ms exceeded." and a call log that names the url
and the state it waited for; it answers a frame removed under the navigation with "Frame was detached", at the detach
and not at the deadline; and `selectors.set_test_id_attribute` changes the attribute the strict-mode errors name a node
by. The client carried its own diagnostic sentence, slept the whole bound on a detached frame and always built the
injected script with "data-testid".
"""
from __future__ import annotations

import threading
import time

import pytest

from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.injected import UTILITY_WORLD, FrameDetached, InjectedScript
from invisible_core.juggler.lifecycle import Lifecycle

pytestmark = pytest.mark.unit

S = "S1"
URL = "http://a.test/"
LOG = '  - navigating to "%s", waiting until "%s"'


class _Navigation(EventListeners):
    """A `Page.navigate` that starts in `frame` and never commits."""

    def __init__(self, frame):
        super().__init__()
        self.frame = frame
        self.started = threading.Event()

    def send(self, method, params=None, session=None, timeout=30):
        if method == "Page.navigate":
            self.dispatch_event("Page.navigationStarted",
                                {"frameId": self.frame, "navigationId": "N1"}, S)
            self.started.set()
            return {"navigationId": "N1"}
        return {}


def tree(connection):
    lifecycle = Lifecycle(connection, S)
    connection.dispatch_event("Page.frameAttached", {"frameId": "F1"}, S)
    connection.dispatch_event("Page.frameAttached", {"frameId": "F2", "parentFrameId": "F1"}, S)
    return lifecycle


@pytest.mark.parametrize("until", ["load", "networkidle"])
def test_a_goto_that_runs_out_of_time_answers_as_playwright_does(until):
    lifecycle = tree(_Navigation("F1"))

    with pytest.raises(TimeoutError) as late:
        lifecycle.goto(URL, until=until, timeout=0.3)

    assert str(late.value) == "Timeout 300ms exceeded."
    assert late.value.log == [LOG % (URL, until)]


def test_a_goto_ends_when_its_frame_is_detached():
    connection = _Navigation("F2")
    lifecycle = tree(connection)

    def remove():
        connection.started.wait(5.0)
        connection.dispatch_event("Page.frameDetached", {"frameId": "F2"}, S)

    remover = threading.Thread(target=remove)
    remover.start()
    began = time.monotonic()
    with pytest.raises(Exception) as gone:
        lifecycle.goto(URL, frame_id="F2", timeout=30.0)
    remover.join(5.0)

    assert time.monotonic() - began < 5.0
    assert isinstance(gone.value, FrameDetached), repr(gone.value)
    assert str(gone.value) == "Frame was detached"
    assert gone.value.log == [LOG % (URL, "load")]


def test_a_wait_that_begins_after_the_detach_does_not_sleep():
    connection = _Navigation("F2")
    lifecycle = tree(connection)
    connection.dispatch_event("Page.frameDetached", {"frameId": "F2"}, S)

    began = time.monotonic()
    with pytest.raises(FrameDetached) as gone:
        lifecycle.wait_for_state("F2", "load", timeout=10.0)

    assert time.monotonic() - began < 5.0
    assert str(gone.value) == "Frame was detached"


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
