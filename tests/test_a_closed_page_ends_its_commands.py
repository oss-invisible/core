"""A command waiting for a page that closes under it ends at once, with TargetClosedError.

The known-bad input: `window.close()` inside the click being dispatched. The engine detaches the target and does not answer
`Page.dispatchMouseEvent`; 5 s later it answers that "the page did not handle mouse event", which the caller got as the
outcome of a click that did what it was for. Playwright's client ends what a session waits for when the session is disposed.

No browser starts here: the pipes are `os.pipe()` pairs whose browser end the test holds. Every wait is on an event (the
command read from the pipe, the end of the thread that sent it); the limit of the module only bounds a hang.
"""
from __future__ import annotations

import json
import os
import threading

import pytest

from invisible_core.juggler.connection import Connection, TargetClosedError

pytestmark = pytest.mark.timeout(60)

GONE = "Target page, context or browser has been closed"


class _Browser:
    def __init__(self) -> None:
        self.to_r, to_w = os.pipe()
        from_r, self.from_w = os.pipe()
        self.connection = Connection(to_w, from_r, None)

    def says(self, message: dict) -> None:
        os.write(self.from_w, json.dumps(message).encode() + b"\0")

    def detaches(self, session: str) -> None:
        self.says({"method": "Browser.detachedFromTarget",
                   "params": {"sessionId": session, "targetId": "t-" + session}})

    def reads(self) -> dict:
        """The next command the client wrote: it blocks until there is one."""
        data = b""
        while not data.endswith(b"\0"):
            data += os.read(self.to_r, 65536)
        return json.loads(data[:-1])

    def release(self) -> None:
        os.close(self.from_w)
        self.connection._reader.join()
        self.connection.close()
        os.close(self.to_r)


@pytest.fixture
def browser():
    b = _Browser()
    yield b
    b.release()


def _ended(t: threading.Thread) -> None:
    """The end of the thread that sent. The bound is only for a command nobody ever answers: it must fail here, by name,
    and not by the limit of the module, which on Windows ends the process with no result."""
    t.join(30)
    assert not t.is_alive(), "the command is still waiting"


def _in_flight(browser: _Browser, session: str) -> tuple:
    """A command of `session` that has left and waits for its reply."""
    caught: list = []

    def call():
        try:
            caught.append(browser.connection.send("Page.dispatchMouseEvent", session=session, timeout=None))
        except BaseException as failure:      # noqa: BLE001 - the type is the point
            caught.append(failure)

    t = threading.Thread(target=call, daemon=True)
    t.start()
    assert browser.reads()["sessionId"] == session
    return t, caught


def test_a_command_waiting_for_a_page_that_is_detached_ends_with_target_closed(browser):
    t, caught = _in_flight(browser, "closing")
    browser.detaches("closing")
    _ended(t)
    assert type(caught[0]) is TargetClosedError and str(caught[0]) == GONE, caught


def test_a_command_sent_after_the_detach_is_refused_at_once(browser):
    t, _ = _in_flight(browser, "closing")
    browser.detaches("closing")
    _ended(t)
    with pytest.raises(TargetClosedError) as after:
        browser.connection.send("Page.dispatchMouseEvent", session="closing")
    assert str(after.value) == GONE


def test_the_other_pages_keep_waiting(browser):
    other, caught = _in_flight(browser, "open")
    browser.detaches("closing")
    # the reader takes the messages in order: the detach is done when this reply is delivered
    browser.says({"id": 1, "result": {"landing": None}})
    _ended(other)
    assert caught == [{"landing": None}]
