"""`Lifecycle.wait_for_new_navigation`: the frame's NEXT navigation, of either
kind, after a mark taken before the command.

⛔ B290: history has same-document entries (a hash, a `pushState`), and going
to one starts no navigation, so a wait for a new navigation id never ended:
`go_back` to a hash entry waited out its whole timeout and raised, in the
three clients, where Playwright and pyppeteer answer null at once and
Marionette ends its wait on `hashchange`. Measured on invisible-playwright
0.35.2: 8.0 s and a TimeoutError for `go_back(timeout=8000)`, the same for
`go_forward`.

A state machine fed by events, tested by feeding it events.
"""
from __future__ import annotations

import threading
import time

import pytest

from invisible_core.juggler.lifecycle import Lifecycle, NavigationError, NavigationMark
from invisible_core.juggler.connection import EventListeners

pytestmark = pytest.mark.unit


class FakeConnection(EventListeners):
    def send(self, method, params=None, session=None, timeout=30):
        return None


def loaded_frame():
    c = FakeConnection()
    v = Lifecycle(c, "S1")
    for method, params in (
            ("Page.frameAttached", {"frameId": "F1"}),
            ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N1"}),
            ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N1",
                                          "url": "http://x/"}),
            ("Page.eventFired", {"frameId": "F1", "name": "load"})):
        c.dispatch_event(method, params, "S1")
    return c, v


def later(c, delay, *pairs):
    def run():
        time.sleep(delay)
        for method, params in pairs:
            c.dispatch_event(method, params, "S1")
    threading.Thread(target=run, daemon=True).start()


def test_the_mark_is_the_navigation_the_same_document_count_and_the_documents():
    c, v = loaded_frame()
    assert v.mark("F1") == NavigationMark("N1", 0, commits=1, heard=4)
    c.dispatch_event("Page.sameDocumentNavigation",
                     {"frameId": "F1", "url": "http://x/#a"}, "S1")
    assert v.mark("F1") == NavigationMark("N1", 1, commits=1, heard=5)


def test_a_same_document_navigation_ends_the_wait_at_once():
    c, v = loaded_frame()
    since = v.mark("F1")
    later(c, 0.1, ("Page.sameDocumentNavigation",
                   {"frameId": "F1", "url": "http://x/#a"}))
    began = time.monotonic()
    assert v.wait_for_new_navigation("F1", since, "load", timeout=10) is None
    assert time.monotonic() - began < 2.0


def test_a_new_document_is_waited_for_until_its_state():
    c, v = loaded_frame()
    since = v.mark("F1")
    later(c, 0.1,
          ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N2"}),
          ("Page.navigationCommitted", {"frameId": "F1", "navigationId": "N2",
                                        "url": "http://x/2"}))
    later(c, 0.4, ("Page.eventFired", {"frameId": "F1", "name": "load"}))
    began = time.monotonic()
    assert v.wait_for_new_navigation("F1", since, "load", timeout=10) == "N2"
    assert time.monotonic() - began >= 0.35, "answered before the new load"


def test_without_a_state_the_answer_is_the_start():
    c, v = loaded_frame()
    since = v.mark("F1")
    later(c, 0.1, ("Page.navigationStarted", {"frameId": "F1", "navigationId": "N2"}))
    assert v.wait_for_new_navigation("F1", since, None, timeout=10) == "N2"


def test_no_navigation_is_a_timeout():
    c, v = loaded_frame()
    since = v.mark("F1")
    with pytest.raises(TimeoutError, match="no new navigation on frame F1"):
        v.wait_for_new_navigation("F1", since, "load", timeout=0.3)


def _nav(kind, navigation, **more):
    return ("Page.navigation" + kind, dict({"frameId": "F1", "navigationId": navigation}, **more))


def _committed(navigation, url="about:blank"):
    return _nav("Committed", navigation, url=url)


HISTORY = ["reload", "go_back", "go_forward"]
LOAD = ("Page.eventFired", {"frameId": "F1", "name": "load"})


def judged(c, v, since, messages, **how):
    """The wait as the server takes it (`new_navigation_wait` with `decided`), read by the reader after each of `messages`, one at a
    time and with no clock: what was said, the number of messages heard at each decision (0: at the command's reply), and the wait."""
    said, heard = [], []
    wait = v.new_navigation_wait("F1", since, "load", decided=lambda: said.append(len(heard)), **how)
    wait.arm()
    for method, params in messages:
        heard.append(method)
        c.dispatch_event(method, params, "S1")
    return said, wait


@pytest.mark.parametrize("command", HISTORY)
def test_a_navigation_replaced_before_it_commits_decides_nothing(command):
    """The browser's own order for a `reload` of the error page of an offline
    load (Firefox 77 on Windows): two navigations start and only the second
    commits, after a commit without an id. The three commands wait in
    `new_navigation_wait`."""
    c, v = loaded_frame()
    c.dispatch_event(*_nav("Started", "nav-64"), "S1")
    c.dispatch_event(*_nav("Aborted", "nav-64", errorText="NS_ERROR_OFFLINE"), "S1")
    since = v.mark("F1")
    messages = (_nav("Started", "nav-42949672961"), _nav("Started", "nav-42949672962"),
                ("Page.navigationCommitted", {"frameId": "F1", "url": "about:blank"}),
                _committed("nav-42949672962"), LOAD)
    said, wait = judged(c, v, since, messages)
    assert said == [len(messages)]
    assert wait.result() == "nav-42949672962"


@pytest.mark.parametrize("command", HISTORY)
def test_the_abort_of_a_replaced_navigation_decides_nothing(command):
    c, v = loaded_frame()
    since = v.mark("F1")
    messages = (_nav("Started", "N2"), _nav("Started", "N3"), _nav("Aborted", "N2", errorText="NS_BINDING_ABORTED"),
                _committed("N3"), LOAD)
    said, wait = judged(c, v, since, messages)
    assert said == [len(messages)]
    assert wait.result() == "N3"


@pytest.mark.timeout(60)  # only bounds a hang: the wait has no deadline, so nothing but the abort can end it
@pytest.mark.parametrize("becomes", ["a download", "a 204"])
def test_a_navigation_that_ends_with_no_document_ends_the_wait_at_once(becomes):
    c, v = loaded_frame()
    since = v.mark("F1")
    _, wait = judged(c, v, since, (_nav("Started", "N2"), _nav("Aborted", "N2", errorText="NS_BINDING_ABORTED")),
                     timeout=None)
    with pytest.raises(NavigationError, match="NS_BINDING_ABORTED"):
        wait.result()


def test_a_navigation_that_never_commits_is_named_by_the_timeout():
    c, v = loaded_frame()
    since = v.mark("F1")
    c.dispatch_event(*_nav("Started", "N2"), "S1")
    wait = v.new_navigation_wait("F1", since, "load")
    wait.deadline._start -= wait.deadline.seconds  # all of its time is gone
    with pytest.raises(TimeoutError, match="N2 started and has neither committed nor been aborted"):
        wait.result()


MOVE = ("Page.sameDocumentNavigation", {"frameId": "F1", "url": "http://x/#moved"})


@pytest.mark.parametrize("first, then", [
    ((MOVE,), (_nav("Started", "N2"), _committed("N2"), LOAD)),
    ((_nav("Started", "N2"), MOVE), (_committed("N2"), LOAD)),
    ((_nav("Started", "N2"), _committed("N2"), MOVE), (LOAD,)),
], ids=["before its start", "while it loads", "after its commit"])
def test_a_reload_is_not_answered_by_a_move_of_the_page(first, then):
    """`reload` asks for a new document: a `pushState` or a hash change of the
    page being left, in `beforeunload`, `pagehide` or a timer, decides
    nothing."""
    c, v = loaded_frame()
    since = v.mark("F1")
    said, wait = judged(c, v, since, first + then, new_document=True)
    assert said == [len(first + then)]
    assert wait.result() == "N2"


def test_a_move_of_the_new_document_does_not_end_a_go_back():
    """The first of the two decides: a router that calls `replaceState` as it
    boots is the new document moving, not a same-document history entry."""
    c, v = loaded_frame()
    since = v.mark("F1")
    for method, params in (_nav("Started", "N2"), _committed("N2"), MOVE, LOAD):
        c.dispatch_event(method, params, "S1")
    assert v.wait_for_new_navigation("F1", since, "load") == "N2"


def test_a_move_before_the_commit_ends_a_go_back():
    c, v = loaded_frame()
    since = v.mark("F1")
    for method, params in (_nav("Started", "N2"), MOVE, _committed("N2"), LOAD):
        c.dispatch_event(method, params, "S1")
    assert v.wait_for_new_navigation("F1", since, "load") is None


def test_the_reader_decides_a_reload_on_its_document_not_on_a_move():
    """The wait as the server's `reload` takes it (`new_navigation_wait`), read
    by the reader at the end of each message."""
    c, v = loaded_frame()
    said = []
    wait = v.new_navigation_wait("F1", v.mark("F1"), "load", new_document=True,
                                 decided=lambda: said.append("decided"))
    wait.arm()
    for method, params in (MOVE, _nav("Started", "N2"), MOVE):
        c.dispatch_event(method, params, "S1")
    assert said == []
    c.dispatch_event(*_committed("N2"), "S1")
    c.dispatch_event(*LOAD, "S1")
    assert said == ["decided"]
    assert wait.result() == "N2"


def a_goto_over_a_command(command, messages, *, started=("N2",), earlier=()):
    """A history command's wait, the navigations in `started` its own, and a `goto` sent over it: the engine reports `messages` before it
    answers the goto's `Page.navigate` with N3. A callable among them is called there with the command's wait, and `earlier` are the
    messages the page sent before the command was marked. Returns the number of messages heard at each decision of that wait by the
    reader, and the wait."""
    c, v = loaded_frame()
    for message in earlier:
        c.dispatch_event(*message, "S1")
    since = v.mark("F1")
    heard, said = [], []
    wait = v.new_navigation_wait("F1", since, "load", new_document=command == "reload",
                                 decided=lambda: said.append(len(heard)))
    wait.arm()
    for navigation in started:
        c.dispatch_event(*_nav("Started", navigation), "S1")

    def engine(method, params=None, session=None, **bound):
        if method != "Page.navigate":
            return None
        for message in messages:
            if callable(message):
                message(wait)
                continue
            heard.append(message)
            c.dispatch_event(*message, "S1")
        return {"navigationId": "N3"}

    c.send = engine
    v.goto("http://y/", frame_id="F1")
    return said, wait


GOTO_STARTED = _nav("Started", "N3")
GOTO_COMMITTED = _committed("N3", "http://y/")
STOPPED = _nav("Aborted", "N2", errorText="NS_BINDING_ABORTED")


@pytest.mark.parametrize("command", HISTORY)
def test_a_history_command_stopped_by_a_goto_raises_before_the_gotos_document(command):
    """The engine reports the goto's navigation before it says that it stopped the command's: the command raises there, and the goto's
    document, committed afterwards, is not its answer."""
    ended = []

    def read(wait):
        try:
            ended.append(wait.result())
        except NavigationError as error:
            ended.append(str(error))

    a_goto_over_a_command(command, (GOTO_STARTED, STOPPED, read, GOTO_COMMITTED, LOAD))
    assert ended == ["NS_BINDING_ABORTED"]


@pytest.mark.parametrize("command", HISTORY)
def test_a_goto_that_commits_before_the_abort_is_told_interrupts_the_command(command):
    said, wait = a_goto_over_a_command(command, (GOTO_STARTED, GOTO_COMMITTED, STOPPED, LOAD))
    assert said == [2]
    with pytest.raises(NavigationError, match='is interrupted by another navigation to "http://y/"'):
        wait.result()


@pytest.mark.parametrize("command", HISTORY)
def test_a_command_that_committed_before_the_goto_keeps_its_document(command):
    said, wait = a_goto_over_a_command(command, (_committed("N2"), LOAD, GOTO_STARTED, GOTO_COMMITTED, LOAD))
    assert said == [2]
    assert wait.result() == "N2"


@pytest.mark.parametrize("command", HISTORY)
def test_a_goto_with_no_navigation_of_the_command_before_it_takes_nothing(command):
    """The command's navigation was never reported started: the goto's is the first after the mark, and nothing was taken from it."""
    said, wait = a_goto_over_a_command(command, (GOTO_STARTED, GOTO_COMMITTED, LOAD), started=())
    assert said == [3]
    assert wait.result() == "N3"


#: The navigations a page had before the command: one stopped by another goto, then many that committed.
EARLIER = ((_nav("Started", "E0"), _nav("Aborted", "E0", errorText="NS_ERROR_EARLIER"))
           + tuple(message for n in range(1, 40) for message in (_nav("Started", "E%d" % n), _committed("E%d" % n))))


@pytest.mark.parametrize("command", HISTORY)
def test_a_goto_takes_the_navigation_of_the_command_among_many_earlier_ones(command):
    """The command's navigations are the ones started after its mark, whatever the frame did before it."""
    said, wait = a_goto_over_a_command(command, (GOTO_STARTED, STOPPED, GOTO_COMMITTED, LOAD), earlier=EARLIER)
    with pytest.raises(NavigationError) as error:
        wait.result()
    assert "NS_BINDING_ABORTED" in str(error.value)
