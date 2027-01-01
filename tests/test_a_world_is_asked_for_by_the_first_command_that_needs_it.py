"""The worlds of this package are made when a command first needs one, not at the birth of every document.

`InjectedScript._world` asks the engine with `Runtime.ensureExecutionContext` when it has no context for the frame, and
takes the context from its creation event, as it takes every other. The reply is read for one thing: a refusal, which
would otherwise leave the wait asleep until its bound.

No browser starts here. The engine is a double that records what it is asked; the two tests of `Connection.post` hold
the browser's ends of two pipes. No wait here has seconds: "nothing more was asked" is read once the waiter is asleep on
the registry again (`_Registry`), and the mark of the module bounds a hang.
"""
from __future__ import annotations

import json
import os
import threading

import pytest

from _closed_world import check_command

from invisible_core.juggler.connection import Connection, EventListeners, Interrupted, ProtocolError, TargetClosedError
from invisible_core.juggler.injected import CALLER_WORLD, UTILITY_WORLD, FrameDetached, InjectedScript

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

S = "S1"
F = "subframe-7"
ASK = "Runtime.ensureExecutionContext"

WAITS = [("context_id", UTILITY_WORLD, {}), ("caller_context", CALLER_WORLD, {"worldKind": "caller"})]


class _Reply:
    """What `on_done` is handed: `outcome` raises the refusal, or gives the result."""

    def __init__(self, error=None):
        self.error = error

    def closed(self):
        return False

    def outcome(self):
        if self.error is not None:
            raise self.error
        return {"executionContextId": "in the reply, never taken from it"}, 1


class _Registry(threading.Condition):
    """The guard of the registry, saying each time a waiter goes to sleep on it: what the last event was to make it do is done."""

    def __init__(self):
        super().__init__()
        self._asleep = threading.Semaphore(0)
        self._page_went = False

    def wait(self, timeout=None):
        assert not self._page_went, "the wait goes to sleep again after its page went"
        self._asleep.release()      # with the lock held: the next event is written only after the waiter is waiting
        return super().wait(timeout)

    def settled(self):
        self._asleep.acquire()

    def page_went(self):
        """Said once the page is closed: every waiter is woken and none may sleep again, so a wait the close did not
        end fails here and never hangs."""
        with self:
            self._page_went = True
            self.notify_all()


def _injected(engine):
    injected = InjectedScript(engine, S)
    injected._contexts_changed = _Registry()
    return injected


class _Engine(EventListeners):
    def __init__(self):
        super().__init__()
        self.asked = []             # (method, params, session)
        self.answer = []            # the `on_done` of each ask
        self.sent = []
        self._arrived = threading.Semaphore(0)

    def post(self, method, params=None, session=None, on_done=None):
        if on_done is None:
            self.sent.append((method, dict(params or {})))
            return
        check_command(method, params)
        self.asked.append((method, dict(params or {}), session))
        self.answer.append(on_done)
        self._arrived.release()

    def send(self, method, params=None, session=None, timeout=None):
        self.sent.append((method, dict(params or {})))
        return {"result": {"value": "ran"}}

    def heard(self):
        """One more ask has arrived."""
        self._arrived.acquire()

    def silent(self):
        assert not self._arrived.acquire(blocking=False), "the world was asked for again"

    def document(self, *, frame=F, context="main-1"):
        self._world(frame, context, "")

    def made(self, name, context, *, frame=F):
        self._world(frame, context, name)

    def attach(self, frame=F):
        self.dispatch_event("Page.frameAttached", {"frameId": frame}, S)

    def _world(self, frame, context, name):
        self.dispatch_event("Runtime.executionContextCreated",
                            {"executionContextId": context, "auxData": {"frameId": frame, "name": name}}, S)

    def detach(self, frame=F):
        self.dispatch_event("Page.frameDetached", {"frameId": frame}, S)


class _Waiting:
    """One wait for a world on a thread of its own, and what it ended with."""

    def __init__(self, call):
        self.got, self.error = None, None

        def run():
            try:
                self.got = call()
            except BaseException as exc:   # noqa: BLE001 - the test reads what came out
                self.error = exc

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def ended(self):
        self.thread.join()
        return self


@pytest.mark.parametrize("wait, world, kind", WAITS)
def test_a_missing_world_is_asked_for_and_taken_from_its_event(wait, world, kind):
    engine = _Engine()
    inj = _injected(engine)
    engine.document()
    waiting = _Waiting(lambda: getattr(inj, wait)(F, timeout=None))
    engine.heard()
    inj._contexts_changed.settled()
    assert engine.asked == [(ASK, dict(kind, frameId=F, worldName=world), S)]
    engine.answer[0](_Reply())
    inj._contexts_changed.settled()
    assert waiting.thread.is_alive(), "the reply alone ended the wait: the context comes from its event"
    engine.made(world, "c7")
    assert waiting.ended().got == "c7"
    engine.silent()


@pytest.mark.parametrize("wait, world, kind", WAITS)
def test_a_world_that_is_there_is_not_asked_for(wait, world, kind):
    engine = _Engine()
    inj = InjectedScript(engine, S)
    engine.document()
    engine.made(world, "c1")
    assert getattr(inj, wait)(F, timeout=None) == "c1"
    assert engine.asked == []


def test_it_is_asked_again_for_each_new_document_of_the_frame_and_not_otherwise():
    engine = _Engine()
    inj = _injected(engine)
    engine.document(context="main-1")
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    inj._contexts_changed.settled()
    engine.document(frame="another", context="main-9")
    inj._contexts_changed.settled()
    engine.made(CALLER_WORLD, "of-the-other-world")
    inj._contexts_changed.settled()
    engine.silent()
    engine.document(context="main-2")
    engine.heard()
    inj._contexts_changed.settled()
    engine.silent()
    assert len(engine.asked) == 2
    engine.made(UTILITY_WORLD, "c2")
    assert waiting.ended().got == "c2"


@pytest.mark.parametrize("refusal", [
    ASK + ": Failed to find frame with id = " + F,
    ASK + ": root of frame " + F + " unknown, retry",
])
def test_a_frame_between_two_documents_keeps_its_wait(refusal):
    engine = _Engine()
    inj = _injected(engine)
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    inj._contexts_changed.settled()
    engine.answer[0](_Reply(ProtocolError(refusal)))
    inj._contexts_changed.settled()
    engine.silent()
    assert waiting.thread.is_alive(), waiting.error
    engine.document()
    engine.heard()
    engine.made(UTILITY_WORLD, "c1")
    assert waiting.ended().got == "c1"


@pytest.mark.parametrize("refusal", [
    ProtocolError(ASK + ": no such command"),
    TargetClosedError("Target page, context or browser has been closed"),
])
def test_any_other_refusal_ends_the_wait_with_it(refusal):
    engine = _Engine()
    inj = _injected(engine)
    engine.document()
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    engine.answer[0](_Reply(refusal))
    assert waiting.ended().error is refusal


@pytest.mark.parametrize("wait, world, kind", WAITS)
def test_two_waits_for_one_world_send_one_ask_and_both_get_it(wait, world, kind):
    engine = _Engine()
    inj = _injected(engine)
    engine.document()
    first = _Waiting(lambda: getattr(inj, wait)(F, timeout=None))
    second = _Waiting(lambda: getattr(inj, wait)(F, timeout=None))
    engine.heard()
    inj._contexts_changed.settled()
    inj._contexts_changed.settled()
    engine.silent()
    engine.made(world, "c7")
    assert first.ended().got == "c7" and second.ended().got == "c7"
    assert len(engine.asked) == 1


def test_two_waits_for_one_world_both_end_with_the_refusal_of_their_one_ask():
    engine = _Engine()
    inj = _injected(engine)
    engine.document()
    first = _Waiting(lambda: inj.context_id(F, timeout=None))
    second = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    inj._contexts_changed.settled()
    inj._contexts_changed.settled()
    refusal = ProtocolError(ASK + ": no such command")
    engine.answer[0](_Reply(refusal))
    assert first.ended().error is refusal and second.ended().error is refusal
    assert len(engine.asked) == 1


def test_a_true_refusal_is_given_to_a_later_wait_with_nothing_sent_until_the_next_document():
    engine = _Engine()
    inj = _injected(engine)
    engine.document()
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    refusal = ProtocolError(ASK + ": no such command")
    engine.answer[0](_Reply(refusal))
    assert waiting.ended().error is refusal
    with pytest.raises(ProtocolError) as again:
        inj.context_id(F, timeout=None)
    assert again.value is refusal
    engine.silent()
    engine.document(context="main-2")
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    engine.made(UTILITY_WORLD, "c2")
    assert waiting.ended().got == "c2"


@pytest.mark.parametrize("ending", [
    Interrupted("Page.dialogOpened", {}),
    TargetClosedError("Target page, context or browser has been closed"),
    ProtocolError(ASK + ": Failed to find frame with id = " + F),
])
def test_a_reply_that_only_ends_a_wait_does_not_stand_for_the_next_one(ending):
    engine = _Engine()
    inj = _injected(engine)
    engine.document()
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    inj._contexts_changed.settled()
    engine.answer[0](_Reply(ending))
    later = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    engine.made(UTILITY_WORLD, "c1")
    assert later.ended().got == "c1", later.error
    waiting.ended()


def test_a_frame_that_left_and_came_back_is_asked_again():
    engine = _Engine()
    inj = _injected(engine)
    engine.document()
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    engine.detach()
    assert isinstance(waiting.ended().error, FrameDetached)
    engine.attach()
    engine.document()
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    engine.made(UTILITY_WORLD, "c2")
    assert waiting.ended().got == "c2", waiting.error


def test_an_ask_sent_before_the_first_document_stands_for_it():
    engine = _Engine()
    inj = _injected(engine)
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    inj._contexts_changed.settled()
    engine.document()
    inj._contexts_changed.settled()
    engine.silent()
    engine.made(UTILITY_WORLD, "c1")
    assert waiting.ended().got == "c1"


def test_an_ask_that_could_not_be_sent_leaves_nothing_behind():
    engine = _Engine()
    inj = _injected(engine)
    engine.document()
    send, broken = engine.post, TargetClosedError("Target page, context or browser has been closed")

    def post(method, params=None, session=None, on_done=None):
        raise broken

    engine.post = post
    with pytest.raises(TargetClosedError) as raised:
        inj.context_id(F, timeout=None)
    assert raised.value is broken
    engine.post = send
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    engine.made(UTILITY_WORLD, "c1")
    assert waiting.ended().got == "c1", waiting.error


def test_a_frame_that_left_is_not_asked_for():
    engine = _Engine()
    inj = InjectedScript(engine, S)
    engine.document()
    engine.detach()
    with pytest.raises(FrameDetached):
        inj.context_id(F, timeout=None)
    assert inj.json_value_in(F, "utility", "object-1") is None
    assert engine.asked == []


def test_the_value_of_an_object_on_a_frame_without_the_world_asks_for_it():
    engine = _Engine()
    inj = InjectedScript(engine, S)
    engine.document()
    waiting = _Waiting(lambda: inj.json_value_in(F, "caller", "object-1"))
    engine.heard()
    engine.made(CALLER_WORLD, "c1")
    assert waiting.ended().got == "ran", waiting.error
    assert [p["executionContextId"] for m, p in engine.sent if m == "Runtime.callFunction"] == ["c1"]


def test_releasing_an_element_makes_no_world():
    engine = _Engine()
    inj = InjectedScript(engine, S)
    engine.document()
    inj.dispose(F, "element-1")
    assert engine.asked == [] and engine.sent == []
    engine.made(UTILITY_WORLD, "c1")
    inj.dispose(F, "element-2")
    assert engine.sent == [("Runtime.disposeObject", {"executionContextId": "c1", "objectId": "element-2"})]


class _Browser:
    """A connection over two pipes whose browser ends the test holds."""

    def __init__(self):
        self.to_r, to_w = os.pipe()
        from_r, self.from_w = os.pipe()
        self.connection = Connection(to_w, from_r, None)
        self._read = b""

    def read_one(self):
        while b"\0" not in self._read:
            self._read += os.read(self.to_r, 65536)
        message, self._read = self._read.split(b"\0", 1)
        return json.loads(message)

    def writes(self, message):
        os.write(self.from_w, json.dumps(message).encode() + b"\0")

    def release(self):
        os.close(self.from_w)
        self.connection._reader.join()
        self.connection.close()
        os.close(self.to_r)


@pytest.fixture
def browser():
    b = _Browser()
    yield b
    b.release()


def test_a_posted_command_that_asks_for_its_reply_is_told_it(browser):
    heard, told = [], threading.Event()

    def on_done(reply):
        heard.append(reply)
        told.set()

    browser.connection.post(ASK, {"frameId": F, "worldName": UTILITY_WORLD}, on_done=on_done)
    sent = browser.read_one()
    browser.writes({"id": sent["id"], "error": {"message": "refused"}})
    told.wait()
    with pytest.raises(ProtocolError, match="refused"):
        heard[0].outcome()


def test_it_does_not_go_through_what_a_consumer_put_in_place_of_send_async(browser):
    """A consumer that follows the replies of its calls wraps `send_async` on the connection: this command answers none."""
    def of_a_consumer(*args, **kwargs):
        raise AssertionError("post(on_done=) went through the instance's send_async")

    browser.connection.send_async = of_a_consumer
    browser.connection.post(ASK, {"frameId": F, "worldName": UTILITY_WORLD}, on_done=lambda reply: None)
    assert browser.read_one()["method"] == ASK


def test_a_wait_for_a_world_ends_when_its_page_goes(browser):
    """A page that closed, or whose process crashed, detaches its session: the ask ends with the error that every command
    of a closed page gets, and the wait with it."""
    inj = InjectedScript(browser.connection, S)
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    assert browser.read_one()["method"] == ASK
    browser.writes({"method": "Browser.detachedFromTarget", "params": {"sessionId": S, "targetId": "t1"}})
    assert isinstance(waiting.ended().error, TargetClosedError), waiting.error


def _closed_by_the_client(inj, engine):
    inj.detach()


def _closed_by_the_engine(inj, engine):
    engine.dispatch_event("Browser.detachedFromTarget", {"sessionId": S, "targetId": "t1"}, None)


@pytest.mark.parametrize("close", [_closed_by_the_client, _closed_by_the_engine])
@pytest.mark.parametrize("reply", [None, ProtocolError(ASK + ": Failed to find frame with id = " + F)])
def test_an_answered_ask_still_ends_its_wait_when_the_page_goes(reply, close):
    """The main frame of a page that closes is told by no `Page.frameDetached`: an ask the engine had answered (the world
    made, or the closing frame refused as between two documents) left the wait to run out its bound."""
    engine = _Engine()
    inj = _injected(engine)
    engine.document()
    waiting = _Waiting(lambda: inj.context_id(F, timeout=None))
    engine.heard()
    engine.answer[0](_Reply(reply))
    close(inj, engine)
    inj._contexts_changed.page_went()
    assert isinstance(waiting.ended().error, TargetClosedError), waiting.error


def test_a_page_that_is_gone_is_not_asked_for_a_world():
    engine = _Engine()
    inj = _injected(engine)
    inj.detach()
    inj._contexts_changed.page_went()
    with pytest.raises(TargetClosedError):
        inj.context_id(F, timeout=None)
    engine.silent()


def test_a_document_that_changed_after_the_world_was_made_is_the_vanished_world_it_was():
    """The ask answered, the frame navigated, the call was sent to the world of the document that left: it is
    `ContextDestroyed`, the read is made again, and the new world is asked for once."""
    engine = _Engine()
    inj = _injected(engine)
    engine.document(context="main-1")
    answered = engine.send

    def send(method, params=None, session=None, timeout=None):
        if params["executionContextId"] == "c1":
            engine.document(context="main-2")
            raise ProtocolError(method + ": Failed to find execution context with id = c1")
        return answered(method, params, session, timeout)

    engine.send = send
    waiting = _Waiting(lambda: inj.evaluate(F, "1", timeout=None))
    engine.heard()
    engine.made(UTILITY_WORLD, "c1")
    engine.heard()
    engine.made(UTILITY_WORLD, "c2")
    assert waiting.ended().got == "ran", waiting.error
    assert [params["worldName"] for _, params, _ in engine.asked] == [UTILITY_WORLD, UTILITY_WORLD]


@pytest.mark.parametrize("old_end", ["never said", "said after the new document"])
def test_a_new_document_of_a_frame_leaves_no_world_of_the_one_before(old_end):
    """A frame that changes process has the end of its old worlds said by another process than the one of its new
    document: later, or never. A named world is announced again only when it is asked for, so the entry of the old one
    stayed, and the caller's code, sent once, went to a dead context: `Execution context was destroyed` for an
    `evaluate` made after the navigation of the frame had been told."""
    engine = _Engine()
    inj = _injected(engine)
    engine.document(context="main-1")
    engine.made(CALLER_WORLD, "caller-1")
    engine.made(UTILITY_WORLD, "utility-1")
    engine.made(CALLER_WORLD, "caller-of-another-frame", frame="another")
    engine.document(context="main-2")
    assert inj._worlds_seen(F) == [""], "a world of the document the frame left is still held"
    assert inj.caller_context("another") == "caller-of-another-frame"
    ran = _Waiting(lambda: inj.evaluate_in_caller(F, "1", timeout=None))
    engine.heard()
    engine.made(CALLER_WORLD, "caller-2")
    assert ran.ended().error is None
    assert engine.sent[-1][1]["executionContextId"] == "caller-2"
    if old_end == "said after the new document":
        for context in ("caller-1", "utility-1", "main-1"):
            engine.dispatch_event("Runtime.executionContextDestroyed", {"executionContextId": context}, S)
        assert inj.caller_context(F) == "caller-2"
        engine.silent()
