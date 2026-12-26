"""A wait of a page says where the engine decided it: `decided` of `Lifecycle.goto`, `state_wait` and `new_navigation_wait`.

A consumer that relays the engine to a client of its own owes that client the reply of a call where the engine decided it: after the
events the engine sent up to there, before the ones it sent later. The thread that waits wakes when it wakes, behind whatever the reader
has read meanwhile, so the reader judges the wait itself: once every listener of a message has heard it, and before it reads the next.
"""
from __future__ import annotations

import threading

import pytest

from invisible_core.juggler.connection import EventListeners, ProtocolError, TargetClosedError
from invisible_core.juggler.deadline import Deadline
from invisible_core.juggler.lifecycle import Lifecycle

# The limit only ends a hang: a wait that nothing ends is a failure, never an outcome.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

SESSION = "S1"
LOAD = ("Page.eventFired", {"frameId": "F1", "name": "load"})


def started(navigation):
    return ("Page.navigationStarted", {"frameId": "F1", "navigationId": navigation})


def committed(navigation):
    return ("Page.navigationCommitted", {"frameId": "F1", "navigationId": navigation, "url": "http://x/" + navigation})


class Page(EventListeners):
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
        self.add_listener(lambda method, params, session: self.heard.append(method))
        self.say(("Page.frameAttached", {"frameId": "F1"}), started("N1"), committed("N1"), LOAD)
        del self.heard[:]

    def send(self, method, params=None, session=None, timeout=30):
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
    """`set_content`: the state the frame already had is not the effect of the command until the console marker has been read."""
    page = Page()
    opened = []
    wait = page.lifecycle.state_wait("F1", "load", decided=page.decided, ready=lambda: bool(opened))
    wait.arm()
    page.say(("Page.ready", {}))
    assert "decided" not in page.heard
    opened.append(True)
    page.say(("Page.ready", {}))
    assert page.heard[-2:] == ["Page.ready", "decided"]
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
    wait = page.lifecycle.state_wait("F1", "load", navigation="N2", timeout=0.2, decided=page.decided)
    wait.arm()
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
    assert heard_it.wait(30)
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


def test_the_caller_takes_no_answer_the_reader_has_not_given():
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
    given = []
    caller = threading.Thread(target=lambda: given.append(wait.result()), daemon=True)
    caller.start()
    page.say(started("N2"), committed("N2"))
    reader = threading.Thread(target=page.say, args=(LOAD,), daemon=True)
    reader.start()
    assert heard_it.wait(30)
    # Whatever wakes it now, the load is not yet said to every listener.
    with page.lifecycle._cv:
        page.lifecycle._cv.notify_all()
    caller.join(0.2)
    assert caller.is_alive() and given == []
    go_on.set()
    reader.join()
    caller.join()
    assert given == ["N2"] and page.heard[-1] == "decided"
