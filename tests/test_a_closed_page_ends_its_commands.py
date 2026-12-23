"""A command waiting for a page that closes under it ends at once, with TargetClosedError.

The known-bad input: `window.close()` inside the click being dispatched. The engine detaches the target and does not answer
`Page.dispatchMouseEvent`; 5 s later it answers that "the page did not handle mouse event", which the caller got as the
outcome of a click that did what it was for. Playwright's client ends what a session waits for when the session is disposed.

No browser starts here: the pipes are `os.pipe()` pairs whose browser end the test holds.
"""
from __future__ import annotations

import json
import os
import threading
import time

import pytest

from invisible_core.juggler.connection import (Connection, ReplyTimeout,
                                               TargetClosedError)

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

    def release(self) -> None:
        os.close(self.from_w)
        self.connection._reader.join(5)
        self.connection.close(timeout=5)
        os.close(self.to_r)


@pytest.fixture
def browser():
    b = _Browser()
    yield b
    b.release()


def _in_flight(conn: Connection, session: str) -> tuple:
    caught: list = []

    def call():
        try:
            caught.append(conn.send("Page.dispatchMouseEvent", session=session, timeout=10))
        except BaseException as failure:      # noqa: BLE001 - the type is the point
            caught.append(failure)

    before = len(conn._pending)
    t = threading.Thread(target=call)
    t.start()
    deadline = time.monotonic() + 5
    while len(conn._pending) == before and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(conn._pending) > before, "the command never went out"
    return t, caught


def test_a_command_waiting_for_a_page_that_is_detached_ends_with_target_closed(browser):
    t, caught = _in_flight(browser.connection, "closing")
    browser.detaches("closing")
    t.join(timeout=5)
    assert not t.is_alive(), "the command waited for a reply nobody will send"
    assert type(caught[0]) is TargetClosedError and str(caught[0]) == GONE, caught


def test_a_command_sent_after_the_detach_is_refused_at_once(browser):
    t, _ = _in_flight(browser.connection, "closing")
    browser.detaches("closing")
    t.join(timeout=5)
    with pytest.raises(TargetClosedError) as after:
        browser.connection.send("Page.dispatchMouseEvent", session="closing", timeout=5)
    assert str(after.value) == GONE


def test_the_other_pages_and_the_browser_session_keep_waiting(browser):
    other, caught = _in_flight(browser.connection, "open")
    browser.detaches("closing")
    with pytest.raises(ReplyTimeout):
        browser.connection.send("Browser.getInfo", timeout=0.3)
    assert other.is_alive(), caught
    browser.says({"id": 1, "result": {"landing": None}})
    other.join(timeout=5)
    assert caught == [{"landing": None}]
