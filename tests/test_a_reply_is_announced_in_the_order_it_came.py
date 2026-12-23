"""An event loop learns the replies in the order the browser wrote them.

The known-bad input, measured by the Puppeteer port on 2026-12-23: two commands answered in the same write are delivered by the
reader in order, but the two threads waiting in `send` wake in either order (a `waitForFunction` poll ended before the `evaluate`
sent after it: 185 of 200 rounds on Linux, 200 of 200 on Windows; pyppeteer on the same replies: 0). The order exists only on the
reader thread, so the caller is told there: `PendingReply.add_done_callback`.

No browser starts here: the two pipes are `os.pipe()` pairs whose browser ends the test holds.
"""
from __future__ import annotations

import json
import os
import threading

import pytest

from invisible_core.juggler.connection import (Connection, Interrupted, ProtocolError, ReplyTimeout, TargetClosedError)
from invisible_core.juggler.injected import ContextDestroyed, InjectedScript


#: A bound that is armed and never passes here: what the test reads is that the end of the wait takes it away
NEVER = threading.TIMEOUT_MAX

#: a hang is a failure with the stack of the test, never an outcome
pytestmark = pytest.mark.timeout(60)


class _Browser:
    def __init__(self) -> None:
        self.to_r, to_w = os.pipe()
        from_r, self.from_w = os.pipe()
        self.connection = Connection(to_w, from_r, None)
        self.gone = False
        # the browser reads what it is sent: a pipe nobody reads fills after a few KB and the next write blocks
        self.drain = threading.Thread(target=self._drain, daemon=True)
        self.drain.start()

    def _drain(self) -> None:
        while os.read(self.to_r, 65536):
            pass

    def writes(self, *messages: dict) -> None:
        """All of them in ONE write, which is how two replies reach the reader together."""
        os.write(self.from_w, b"".join(json.dumps(m).encode() + b"\0" for m in messages))

    def goes_away(self) -> None:
        if not self.gone:
            self.gone = True
            os.close(self.from_w)

    def release(self) -> None:
        self.goes_away()
        self.connection._reader.join()
        self.connection.close()
        self.drain.join()
        os.close(self.to_r)


@pytest.fixture
def browser():
    b = _Browser()
    yield b
    b.release()


class _Heard:
    """What the callbacks were told: (name, outcome, thread), and an Event set at `expected` calls."""

    def __init__(self, expected: int) -> None:
        self.calls: list = []
        self.expected = expected
        self.all = threading.Event()

    def on(self, name: str):
        def done(reply):
            try:
                outcome = reply.wait(0)[0]
            except BaseException as failure:  # noqa: BLE001 - the type is the point
                outcome = failure
            self.calls.append((name, outcome, threading.current_thread()))
            if len(self.calls) >= self.expected:
                self.all.set()
        return done

    def wait(self) -> list:
        assert self.all.wait(), self.calls
        return self.calls


def test_the_callbacks_are_called_in_the_order_of_the_replies_and_on_the_reader(browser):
    conn = browser.connection
    rounds = 50
    heard = _Heard(rounds * 2)
    for i in range(rounds):
        first = conn.send_async("A.first")
        second = conn.send_async("A.second")
        first.add_done_callback(heard.on("first%d" % i))
        second.add_done_callback(heard.on("second%d" % i))
        # answered in the reverse of the order they were written
        browser.writes({"id": second._msg_id, "result": {}}, {"id": first._msg_id, "result": {}})
    calls = heard.wait()
    assert [c[0] for c in calls] == [n for i in range(rounds) for n in ("second%d" % i, "first%d" % i)]
    assert {c[2] for c in calls} == {conn._reader}


def test_a_callback_added_after_the_reply_is_called_at_once_and_once(browser):
    reply = browser.connection.send_async("A.b")
    browser.writes({"id": reply._msg_id, "result": {"n": 1}})
    assert reply.wait()[0] == {"n": 1}
    heard = _Heard(1)
    reply.add_done_callback(heard.on("late"))
    assert [(c[0], c[1], c[2]) for c in heard.calls] == [("late", {"n": 1}, threading.current_thread())]


def test_a_callback_that_raises_costs_neither_the_next_one_nor_the_reader(browser):
    conn = browser.connection
    first = conn.send_async("A.first")
    second = conn.send_async("A.second")

    def raises(_):
        raise SystemExit("the caller's mistake")

    heard = _Heard(1)
    first.add_done_callback(raises)
    second.add_done_callback(heard.on("second"))
    browser.writes({"id": first._msg_id, "result": {}}, {"id": second._msg_id, "result": {}})
    assert heard.wait()[0][1] == {}
    assert any("the caller's mistake" in e for e in conn.handler_errors), conn.handler_errors
    after = conn.send_async("A.after")
    browser.writes({"id": after._msg_id, "result": {}})
    assert after.wait()[0] == {}


def test_a_closed_pipe_a_gone_page_an_interruption_and_a_timeout_reach_the_callback(browser):
    conn = browser.connection
    conn.end_waits_when("paused", lambda method, params: method == "Page.dialogOpened")
    heard, closed = _Heard(3), _Heard(1)
    conn.send_async("A.slow").add_done_callback(heard.on("timeout"), timeout=0)
    conn.send_async("A.gone", session="page").add_done_callback(heard.on("gone"), timeout=NEVER)
    conn.send_async("A.paused", session="paused").add_done_callback(heard.on("interrupted"))
    conn.send_async("A.open").add_done_callback(closed.on("closed"))
    browser.writes({"method": "Page.dialogOpened", "params": {}, "sessionId": "paused"},
                   {"method": "Browser.detachedFromTarget", "params": {"sessionId": "page"}})
    first = list(heard.wait())                          # these three end while the pipe is open
    open_call = conn.send_async("A.also_open")
    assert not open_call.closed()
    browser.goes_away()
    outcomes = {name: outcome for name, outcome, _ in first + closed.wait()}
    assert isinstance(outcomes["timeout"], ReplyTimeout), outcomes
    assert isinstance(outcomes["gone"], TargetClosedError), outcomes
    assert isinstance(outcomes["interrupted"], Interrupted), outcomes
    assert isinstance(outcomes["closed"], TargetClosedError), outcomes
    # which wait ended with the pipe, told without building its error
    conn._reader.join()
    assert open_call.closed()
    assert not conn._pending and not conn._callbacks and not conn.deadlines()._due


@pytest.mark.parametrize("name", ["evaluate_raw_async", "call_raw_async"])
def test_a_command_of_a_context_answers_as_its_blocking_twin_does(browser, name):
    injected = InjectedScript(browser.connection, "page")
    command = injected.evaluate_raw_async if name == "evaluate_raw_async" else (
        lambda context, source: injected.call_raw_async(context, source, []))
    heard: list = []
    done = threading.Event()

    def answered(reply: dict) -> object:
        pending = command("c1", "1")
        with pytest.raises(RuntimeError):
            pending.result()

        def read(p):
            try:
                heard.append(p.result())
            except Exception as failure:  # noqa: BLE001 - the type is the point
                heard.append(failure)
            done.set()

        done.clear()
        pending.add_done_callback(read, timeout=NEVER)
        browser.writes(dict(reply, id=pending._reply._msg_id))
        assert done.wait()
        return heard[-1]

    assert answered({"result": {"result": {"value": 1}}}) == {"value": 1}
    gone = answered({"error": {"message": "Failed to find execution context with id = c1"}})
    assert isinstance(gone, ContextDestroyed), gone
    other = answered({"error": {"message": "no such method"}})
    assert type(other) is ProtocolError, other


def test_a_reply_read_before_send_returns_is_announced_in_its_place(browser):
    """The reply of the last command written can be read before the writing thread has come back from the write."""
    conn = browser.connection
    heard = _Heard(2)
    first = conn.send_async("A.first", on_done=heard.on("first"))
    write = conn._write

    def write_and_be_answered(msg):
        written = write(msg)
        browser.writes({"id": msg["id"], "result": {}}, {"id": first._msg_id, "result": {}})
        heard.wait()
        return written

    conn._write = write_and_be_answered
    conn.send_async("A.second", on_done=heard.on("second"), timeout=NEVER)
    assert [c[0] for c in heard.calls] == ["second", "first"]
    assert {c[2] for c in heard.calls} == {conn._reader}
    assert not conn._callbacks and not conn.deadlines()._due


def test_a_command_that_does_not_leave_raises_and_its_callback_is_not_called(browser):
    conn = browser.connection
    heard = _Heard(1)

    def broken(msg):
        raise OSError("no pipe")

    conn._write = broken
    with pytest.raises(OSError):
        conn.send_async("A.broken", on_done=heard.on("broken"), timeout=NEVER)
    assert not heard.calls and not conn._pending and not conn._callbacks and not conn.deadlines()._due


def test_a_command_of_a_context_takes_its_callback_with_the_command(browser):
    injected = InjectedScript(browser.connection, "page")
    conn = browser.connection
    heard: list = []
    done = threading.Event()
    write = conn._write

    def write_and_be_answered(msg):
        written = write(msg)
        browser.writes({"id": msg["id"], "result": {"result": {"value": 1}}})
        assert done.wait()
        return written

    def read(remote):
        heard.append(remote.result())
        done.set()

    conn._write = write_and_be_answered
    injected.evaluate_raw_async("c1", "1", on_done=read, timeout=NEVER)
    assert heard == [{"value": 1}]
