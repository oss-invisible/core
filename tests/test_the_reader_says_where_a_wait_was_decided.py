"""A wait of a page says where the engine decided it: `decided` of `Lifecycle.goto`, `state_wait` and `new_navigation_wait`.

A consumer that relays the engine to a client of its own owes that client the reply of a call where the engine decided it: after the
events the engine sent up to there, before the ones it sent later. The thread that waits wakes when it wakes, behind whatever the reader
has read meanwhile, so the reader judges the wait itself: once every listener of a message has heard it, and before it reads the next.
"""
from __future__ import annotations

import functools
import math
import threading
from types import SimpleNamespace

import pytest

from _listening import Listening
from invisible_core.juggler import waiting
from invisible_core.juggler.connection import Connection, EventListeners, ProtocolError, TargetClosedError
from invisible_core.juggler.deadline import Deadline
from invisible_core.juggler.lifecycle import Interrupted, Lifecycle

# The limit only ends a hang: a wait that nothing ends is a failure, never an outcome.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

SESSION = "S1"
LOAD = ("Page.eventFired", {"frameId": "F1", "name": "load"})


def started(navigation, frame="F1"):
    return ("Page.navigationStarted", {"frameId": frame, "navigationId": navigation})


def committed(navigation, frame="F1"):
    return ("Page.navigationCommitted", {"frameId": frame, "navigationId": navigation, "url": "http://x/" + navigation})


def loaded(frame):
    return ("Page.eventFired", {"frameId": frame, "name": "load"})


def attached(frame, parent):
    return ("Page.frameAttached", {"frameId": frame, "parentFrameId": parent})


def requested(request, url, **more):
    return ("Network.requestWillBeSent", dict(requestId=request, frameId="F1", url=url, method="GET", **more))


def aborted(navigation, frame="F1"):
    return ("Page.navigationAborted", {"frameId": frame, "navigationId": navigation, "errorText": "NS_BINDING_ABORTED"})


@pytest.fixture
def resumed(monkeypatch):
    """The waits the generator of which was resumed, in order."""
    # Imported here: the other tests of this file then collect on code that has no `Wait`, and fail where they call it.
    from invisible_core.juggler.lifecycle import Wait

    waits = []
    resume = Wait._resume

    def counted(wait):
        waits.append(wait)
        resume(wait)

    monkeypatch.setattr(Wait, "_resume", counted)
    return waits


class Page(Listening, EventListeners):
    """A loaded page, and `heard`: what a listener registered after the lifecycle's (the consumer's own, which says the events to
    its client) and `decided` said, in the order they said it."""

    def __init__(self):
        super().__init__()
        self.heard = []
        #: What `send` runs before it answers, and what it answers, by method.
        self.before_the_reply = {}
        self.replies = {}
        self.asked_by = []
        self.lifecycle = Lifecycle(self, SESSION)
        self.lifecycle.context_listens(("networkIdle",))
        self.add_listener(lambda method, params, session: self.heard.append(method))
        self.say(("Page.frameAttached", {"frameId": "F1"}), started("N1"), committed("N1"), LOAD)
        del self.heard[:]

    def send(self, method, params=None, session=None, timeout=None):
        self.asked_by.append((method, threading.current_thread()))
        self.say(*self.before_the_reply.get(method, ()))
        reply = self.replies.get(method)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def say(self, *events):
        for method, params in events:
            self.dispatch_event(method, params, SESSION)

    def decided(self):
        self.heard.append("decided")


def test_it_is_decided_after_every_listener_of_its_message_and_before_the_next():
    page = Page()
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided)
    wait.arm()
    assert "decided" not in page.heard
    page.say(started("N2"), committed("N2"), LOAD, ("Page.ready", {}))
    assert page.heard == ["Page.navigationStarted", "Page.navigationCommitted", "Page.eventFired", "decided", "Page.ready"]
    assert wait.result() == "N2"
    page.say(LOAD)
    assert page.heard.count("decided") == 1


def test_an_answer_that_is_there_at_the_reply_of_the_command_is_decided_at_the_reply():
    """`goto`, with the whole navigation said before the reply of `Page.navigate`."""
    page = Page()
    page.before_the_reply["Page.navigate"] = (started("N2"), committed("N2"), LOAD)
    page.replies["Page.navigate"] = {"navigationId": "N2"}
    answer = page.lifecycle.goto("http://x/N2", frame_id="F1", decided=page.decided)
    page.say(("Page.ready", {}))
    assert answer["landed"] == "N2"
    assert page.heard == ["Page.navigationStarted", "Page.navigationCommitted", "Page.eventFired", "decided", "Page.ready"]


def test_a_goto_answered_after_the_reply_is_decided_by_the_event_that_answers_it():
    page = Page()
    page.replies["Page.navigate"] = {"navigationId": "N2"}
    sent = threading.Event()
    armed = page.send_placed

    def send_placed(*args, **kwargs):
        try:
            return armed(*args, **kwargs)
        finally:
            sent.set()

    page.send_placed = send_placed

    def reader():
        sent.wait()
        page.say(started("N2"), committed("N2"), LOAD, ("Page.ready", {}))

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert page.lifecycle.goto("http://x/N2", frame_id="F1", decided=page.decided)["landed"] == "N2"
    thread.join()
    assert page.heard == ["Page.navigationStarted", "Page.navigationCommitted", "Page.eventFired", "decided", "Page.ready"]


def test_the_next_navigation_is_decided_the_same_way():
    """History (`new_navigation_wait`): made before the command, armed by its reply."""
    page = Page()
    since = page.lifecycle.mark("F1")
    wait = page.lifecycle.new_navigation_wait("F1", since, "load", decided=page.decided)
    page.send_placed("Page.goBack", session=SESSION, on_done=wait.arm)
    page.say(started("N2"), committed("N2"), LOAD)
    assert page.heard[-2:] == ["Page.eventFired", "decided"]
    assert wait.result() == "N2"


def test_a_state_no_command_was_sent_for_is_read_once_and_then_left_to_the_reader():
    page = Page()
    over = page.lifecycle.state_wait("F1", "load", decided=page.decided)
    over.look()
    assert over.result() == "N1" and page.heard == []
    page.say(started("N2"), committed("N2"))
    wait = page.lifecycle.state_wait("F1", "load", decided=page.decided)
    wait.look()
    page.say(LOAD)
    assert page.heard[-2:] == ["Page.eventFired", "decided"]
    assert wait.result() == "N2"


def test_the_reader_does_not_judge_a_wait_before_it_is_ready():
    """`set_content`: the state the frame already had is not the effect of the command. A listener of the console marker opens the
    document again and then opens the gate, both in that message."""
    page = Page()
    opened = []

    def console(method, params, session):
        if method == "Runtime.console":
            page.lifecycle.document_opened("F1")
            opened.append(True)

    page.add_listener(console)
    wait = page.lifecycle.state_wait("F1", "commit", decided=page.decided, ready=lambda: bool(opened))
    wait.arm()
    page.say(("Page.ready", {}))
    assert "decided" not in page.heard
    page.say(("Runtime.console", {}))
    assert page.heard[-2:] == ["Runtime.console", "decided"]
    assert wait.result() == "N1"


@pytest.mark.parametrize("told_first", [False, True])
def test_a_page_that_goes_away_decides_its_waits_when_the_consumer_says(told_first):
    page = Page()
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided)
    wait.arm()
    if told_first:
        # The consumer has news of the end to send first (the page's `close`).
        page.lifecycle.detach(judge=False)
        page.heard.append("close")
        assert "decided" not in page.heard
        page.lifecycle.judge()
        assert page.heard == ["close", "decided"]
    else:
        page.lifecycle.detach()
        assert page.heard == ["decided"]
    with pytest.raises(TargetClosedError):
        wait.result()


def test_a_wait_that_ends_on_its_deadline_was_decided_by_nothing():
    page = Page()
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided)
    wait.arm()
    wait._until._start -= wait._until.seconds  # the reader has the wait; now all of its seconds are gone
    with pytest.raises(TimeoutError):
        wait.result()
    page.say(started("N2"), committed("N2"), LOAD)
    assert "decided" not in page.heard


def test_a_wait_bounded_by_a_deadline_reads_what_is_left_of_it():
    """`set_content` makes the wait before its command: the time the command takes is not given to the wait a second time."""
    page = Page()
    deadline = Deadline(30.0)
    deadline._start -= 20.0  # twenty of its seconds are gone before the wait is first read
    with page.lifecycle.state_wait("F1", "load", navigation="N2", timeout=None, deadline=deadline) as wait:
        wait.look()
        assert wait._until.seconds <= 10.0


def test_a_command_s_reply_is_where_a_wait_counts_what_interrupts_it():
    """What ended the page's waits while the command ran is not counted against the wait the command's reply arms."""
    page = Page()
    page.end_waits_when(SESSION, lambda method, params: method == "Page.dialogOpened")
    with page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided) as wait:
        page.say(("Page.dialogOpened", {"dialogId": "d1", "type": "alert", "message": "x"}))
        wait.arm()
        page.say(started("N2"), committed("N2"), LOAD)
        assert page.heard[-1] == "decided"
        assert wait.result() == "N2"


def test_a_wait_the_reader_has_is_not_read_again_by_who_looks_at_it():
    """`look` after `arm`, while the message that decides is still being heard: the reader's answer stands."""
    page = Page()
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided)
    wait.arm()
    heard_it, go_on = threading.Event(), threading.Event()

    def slow(method, params, session):
        if method == "Page.eventFired":
            heard_it.set()
            go_on.wait()

    page.add_listener(slow)
    page.say(started("N2"), committed("N2"))
    reader = threading.Thread(target=page.say, args=(LOAD,), daemon=True)
    reader.start()
    heard_it.wait()
    wait.look()
    go_on.set()
    reader.join()
    assert page.heard[-1] == "decided"
    assert wait.result() == "N2"


def test_a_wait_that_ends_with_the_connection_was_decided_by_nothing():
    page = Page()
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided)
    wait.arm()
    page.announce_closed()
    page.lifecycle.detach()
    with pytest.raises(Exception):
        wait.result()
    assert page.heard == []


def test_a_command_that_failed_arms_nothing():
    page = Page()
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided)

    class Failed:
        def outcome(self):
            raise ProtocolError("Page.goBack: refused")

    wait.arm(Failed())
    page.say(started("N2"), committed("N2"), LOAD)
    wait.drop()
    assert "decided" not in page.heard


def test_the_engine_is_asked_on_the_caller_s_thread_and_never_by_the_reader():
    """A navigation that was stopped is judged after the page's process has answered a command (`_ask_the_page`): the reader cannot
    send one, it would wait for itself, so the wait is handed back to the thread that waits."""
    page = Page()
    page.replies["Page.describeNode"] = ProtocolError("unknown object")
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided)
    wait.arm()
    reader = threading.Thread(target=page.say, args=(
        started("N2"), ("Page.navigationAborted",
                        {"frameId": "F1", "navigationId": "N2", "errorText": "NS_BINDING_ABORTED"})), daemon=True)
    reader.start()
    reader.join()
    assert page.asked_by == []
    with pytest.raises(Exception, match="NS_BINDING_ABORTED"):
        wait.result()
    assert page.asked_by == [("Page.describeNode", threading.current_thread())]
    assert "decided" not in page.heard


def test_the_caller_takes_no_answer_the_reader_has_not_given(monkeypatch):
    """A waiter that wakes while a message is still being heard by the other listeners would answer before them."""
    page = Page()
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided)
    wait.arm()
    heard_it, go_on = threading.Event(), threading.Event()

    def slow(method, params, session):
        if method == "Page.eventFired":
            heard_it.set()
            go_on.wait()

    page.add_listener(slow)
    cv, given, sleeps = page.lifecycle._cv, [], []

    def call():
        given.append(wait.result())
        with cv:
            cv.notify_all()

    caller = threading.Thread(target=call, daemon=True)
    sleep = waiting.Sleeps.sleep

    def said(sleeping, seconds):
        if threading.current_thread() is caller:
            sleeps.append(seconds)
            cv.notify_all()
        sleep(sleeping, seconds)

    monkeypatch.setattr(waiting.Sleeps, "sleep", said)
    caller.start()
    page.say(started("N2"), committed("N2"))
    reader = threading.Thread(target=page.say, args=(LOAD,), daemon=True)
    reader.start()
    heard_it.wait()
    # Whatever wakes it now, the load is not yet said to every listener: it has looked again once it goes back to sleep.
    with cv:
        before = len(sleeps)
        cv.notify_all()
        cv.wait_for(lambda: len(sleeps) > before or given)
    assert given == []
    go_on.set()
    reader.join()
    caller.join()
    assert given == ["N2"] and page.heard[-1] == "decided"


def armed(lifecycle, frame, state="load", **more):
    """A wait of the reader's for the next navigation of `frame`, which nothing said so far ends."""
    wait = lifecycle.state_wait(frame, state, navigation="N9", decided=lambda: None, **more)
    wait.arm()
    return wait


def test_a_message_that_changes_nothing_resumes_no_wait(resumed):
    page = Page()
    alone, with_frames = armed(page.lifecycle, "F1"), armed(page.lifecycle, "F1", children=True)
    assert resumed == [alone, with_frames]
    del resumed[:]
    page.say(("Page.ready", {}), ("Runtime.console", {}), ("Page.linkClicked", {"phase": "before"}),
             ("Page.frameAttached", {"frameId": "F1"}), started("N1"), LOAD,
             requested("r1", "http://x/image"), ("Network.responseReceived", {"requestId": "r1", "status": 200}),
             ("Network.requestFinished", {"requestId": "r1"}),
             ("Network.requestWillBeSent", {"requestId": "r2", "method": "OPTIONS"}))
    page.dispatch_event(*started("N2"), "another session")
    assert resumed == []


def test_a_message_of_a_frame_resumes_the_waits_on_it_and_those_above_that_wait_for_it(resumed):
    page = Page()
    other = Lifecycle(page, "S2")
    other.context_listens(("networkIdle",))
    page.say(attached("F2", "F1"), attached("F3", "F1"))
    page.dispatch_event(*attached("G1", None), "S2")
    main, main_and_below = armed(page.lifecycle, "F1"), armed(page.lifecycle, "F1", children=True)
    one, sibling = armed(page.lifecycle, "F2"), armed(page.lifecycle, "F3")
    elsewhere = armed(other, "G1")
    del resumed[:]
    page.say(started("N2", "F2"))
    assert resumed == [main_and_below, one]
    del resumed[:]
    page.say(started("N3", "F3"))
    assert resumed == [main_and_below, sibling]
    del resumed[:]
    page.say(started("N2"))
    assert resumed == [main, main_and_below]
    del resumed[:]
    page.dispatch_event(*started("N4", "G1"), "S2")
    assert resumed == [elsewhere]


HTTP = requested("h1", "http://x/N2", navigationId="N2")
UPGRADED = requested("h2", "https://x/N2", navigationId="N2", redirectedFrom="h1")


@pytest.mark.parametrize("before, message", [
    ((), started("N2")),
    ((started("N2"),), committed("N2")),
    ((started("N2"),), aborted("N2")),
    ((), ("Page.sameDocumentNavigation", {"frameId": "F1", "url": "http://x/N1#a"})),
    ((), ("Page.frameDetached", {"frameId": "F1"})),
    ((started("N2"),), HTTP),
    ((started("N2"), HTTP, UPGRADED), ("Network.responseReceived", {"requestId": "h2", "status": 200})),
    ((started("N2"), HTTP, UPGRADED), ("Network.requestFailed", {"requestId": "h2", "errorCode": "NS_ERROR_FAILURE"})),
    ((), ("Page.dialogOpened", {"dialogId": "d1", "type": "alert", "message": "x"})),
], ids=["started", "committed", "aborted", "same-document", "detached", "request", "response", "failed", "dialog"])
def test_every_change_a_wait_reads_resumes_it(resumed, before, message):
    page = Page()
    page.end_waits_when(SESSION, lambda method, params: method == "Page.dialogOpened")
    page.say(*before)
    wait = armed(page.lifecycle, "F1")
    del resumed[:]
    page.say(message)
    assert resumed == [wait]


def test_a_dialog_ends_the_wait_at_its_message():
    page = Page()
    page.end_waits_when(SESSION, lambda method, params: method == "Page.dialogOpened")
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", decided=page.decided)
    wait.arm()
    page.say(("Page.dialogOpened", {"dialogId": "d1", "type": "alert", "message": "x"}))
    assert page.heard == ["Page.dialogOpened", "decided"]
    with pytest.raises(Interrupted):
        wait.result()


def test_a_navigation_asked_after_is_read_at_the_next_message(resumed):
    """`goto` reads how many addresses have been asked of its frame since its own: the call that asks changes it."""
    page = Page()
    wait = armed(page.lifecycle, "F1")
    page.replies["Page.navigate"] = ProtocolError("Page.navigate: refused")
    with pytest.raises(ProtocolError):
        page.lifecycle.goto("http://x/N3", frame_id="F1")
    del resumed[:]
    page.say(("Page.ready", {}))
    assert resumed == [wait]


def family(page):
    """F1 > F2, a new document under the main frame's, still loading."""
    page.say(started("N2"), committed("N2"), attached("F2", "F1"), started("N3", "F2"), committed("N3", "F2"))


def waiting_for_the_frames_below(page, frame, **more):
    wait = page.lifecycle.state_wait(frame, "load", children=True, decided=page.decided, timeout=None, **more)
    wait.arm()
    assert wait in page.lifecycle._watches
    return wait


@pytest.mark.parametrize("last", [loaded("F3"), ("Page.frameDetached", {"frameId": "F3"}),
                                  ("Page.frameDetached", {"frameId": "F2"})], ids=["load", "detach", "detach-above"])
def test_a_wait_for_the_frames_below_is_decided_by_the_message_of_one_of_them(last):
    page = Page()
    family(page)
    page.say(LOAD, loaded("F2"), attached("F3", "F2"), started("N4", "F3"), committed("N4", "F3"))
    wait = waiting_for_the_frames_below(page, "F1")
    page.say(last)
    assert page.heard[-2:] == [last[0], "decided"]
    assert wait.result() == "N2"


def test_a_stopped_frame_below_ends_the_wait_once_it_fetches_nothing():
    page = Page()
    page.replies["Page.describeNode"] = ProtocolError("unknown object")
    family(page)
    page.say(("Network.requestWillBeSent", {"requestId": "r1", "frameId": "F2", "url": "http://x/i", "method": "GET"}), LOAD)
    wait = waiting_for_the_frames_below(page, "F1")
    page.say(("Network.requestFinished", {"requestId": "r1"}))
    # The reader has read it again, and handed it to its caller to ask the frame's process.
    assert page.lifecycle._watches == []
    assert wait.result() == "N2"


def test_the_load_of_a_document_above_ends_what_a_frame_between_waits_for(resumed):
    page = Page()
    family(page)
    page.say(loaded("F2"), attached("F3", "F2"), started("N4", "F3"), committed("N4", "F3"))
    between = waiting_for_the_frames_below(page, "F2")
    del resumed[:]
    page.say(LOAD)
    assert resumed == [between] and page.lifecycle._watches == []


def held_clock(page, monkeypatch):
    """The page's one timer of silence, kept here for the test to run."""
    timers = []
    page.lifecycle._clock.cancel(page.lifecycle)
    page.lifecycle._settle_pending = False
    monkeypatch.setattr(page.lifecycle._clock, "set", lambda key, delay, fn: timers.append(fn))
    return timers


@pytest.mark.parametrize("below", [False, True], ids=["its-frame", "a-frame-below"])
def test_the_clock_of_the_silence_decides_the_waits_it_gives_the_quiet_to(monkeypatch, below):
    """networkidle comes with no message."""
    page = Page()
    timers = held_clock(page, monkeypatch)

    def silent(since):
        page.lifecycle._last_activity = page.lifecycle._last_crowded = since

    silent(math.inf)
    page.say(("Page.ready", {}))
    if below:
        # The main frame has had its quiet before the frame below it loads.
        silent(0)
        timers.pop()()
        page.say(attached("F2", "F1"), started("N3", "F2"), committed("N3", "F2"), loaded("F2"))
    wait = page.lifecycle.state_wait("F1", "networkidle", children=below, decided=page.decided)
    wait.arm()
    assert "decided" not in page.heard
    silent(0)
    timers.pop()()
    assert page.heard[-1] == "decided"
    assert wait.result() == "N1"


def test_a_quiet_given_at_a_message_of_something_else_decides_at_that_message(monkeypatch):
    page = Page()
    held_clock(page, monkeypatch)
    page.lifecycle._last_activity = page.lifecycle._last_crowded = math.inf
    wait = page.lifecycle.state_wait("F1", "networkidle", decided=page.decided)
    wait.arm()
    page.lifecycle._last_activity = page.lifecycle._last_crowded = 0
    page.say(("Page.ready", {}))
    assert page.heard == ["Page.ready", "decided"]


def quiet(page, since):
    """Say when the page's network was last busy: `0` is long quiet enough, `math.inf` is not quiet yet."""
    page.lifecycle._last_activity = page.lifecycle._last_crowded = since


@pytest.mark.parametrize("taken", ["before-the-message", "during-the-message"])
def test_the_clock_of_the_silence_answers_no_wait_while_a_message_of_the_page_is_being_heard(monkeypatch, taken):
    """The clock fires between the page's listeners: a wait answered then would be answered before what they have still to say."""
    page = Page()
    held_clock(page, monkeypatch)
    quiet(page, math.inf)
    waits = []

    def take():
        waits.append(page.lifecycle.state_wait("F1", "networkidle", decided=page.decided))
        waits[0].look()

    def halfway(method, params, session):
        if taken == "during-the-message":
            take()
        quiet(page, 0)
        page.lifecycle._settle_later()
        page.heard.append("heard")

    if taken == "before-the-message":
        take()
    page.add_listener(halfway)
    page.say(("Runtime.console", {}))
    assert page.heard == ["Runtime.console", "heard", "decided"]
    assert waits[0].result() == "N1"


def test_the_clock_of_the_silence_answers_by_itself_once_the_message_has_been_heard(monkeypatch):
    """Nobody waiting at the end of a message leaves it just as heard: the clock answers a wait taken after it."""
    page = Page()
    held_clock(page, monkeypatch)
    quiet(page, math.inf)
    page.say(("Runtime.console", {}))
    wait = page.lifecycle.state_wait("F1", "networkidle", decided=page.decided)
    wait.look()
    quiet(page, 0)
    page.lifecycle._settle_later()
    assert page.heard[-1] == "decided"
    assert wait.result() == "N1"


@pytest.mark.parametrize("end", ["page", "connection"])
def test_the_end_of_a_page_or_of_the_connection_ends_every_wait(end):
    page = Page()
    page.say(attached("F2", "F1"))
    waits = [armed(page.lifecycle, "F1"), armed(page.lifecycle, "F1", children=True), armed(page.lifecycle, "F2")]
    if end == "page":
        page.lifecycle.detach()
        assert page.lifecycle._watches == []
    else:
        page.announce_closed()
    for wait in waits:
        with pytest.raises(TargetClosedError):
            wait.result()


def test_a_command_nobody_asks_about_reaches_send_async_as_it_always_did():
    """A stand-in for `send_async` written for the three arguments it was always called with, as a consumer's tests have, is handed no
    `on_done`."""
    class Reply:
        def wait(self, timeout):
            return {"ok": True}, 3

    pipe = SimpleNamespace(send_async=lambda method, params=None, session=None: Reply())
    pipe.send_placed = functools.partial(Connection.send_placed, pipe)
    assert Connection.send_placed(pipe, "Page.reload") == ({"ok": True}, 3)
    assert Connection.send(pipe, "Page.reload") == {"ok": True}
