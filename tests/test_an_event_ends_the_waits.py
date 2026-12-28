"""An event a session was told to end its waits on ends them: the calls still
waiting for their reply, and the lifecycle's waits that began before it.

It is Marionette's rule for dialogs, which invisible_selenium asks for:
`MarionetteCommandsParent.sendQuery` races every content query against
`#deferredDialogOpened`, and the navigation wait ends on `onPromptOpened`.
Measured on retail Firefox 151 with geckodriver 0.37.1 (2026-10-13):
`execute_script("alert('hi'); return 5")` answers None in 0.4 s with the
alert open, and `get()` of a page that alerts while it loads returns in
0.05 s. Until this rule existed the same calls waited out their whole timeout
(the script timeout, 30 s; the page load timeout, 300 s).
"""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import Future

import pytest

from invisible_core.juggler.connection import (
    Connection, EventListeners, Interrupted, ReplyTimeout)
from invisible_core.juggler._behaviour import PageActs, Step
from invisible_core.juggler import waiting
from invisible_core.juggler._stroke import Stroke
from invisible_core.juggler.actions import Actions
from invisible_core.juggler.lifecycle import Lifecycle

pytestmark = pytest.mark.unit


def _dialogs(method, params):
    return method == "Page.dialogOpened" and params.get("type") != "beforeunload"


def _pipes():
    to_r, to_w = os.pipe()
    from_r, from_w = os.pipe()
    return Connection(to_w, from_r), to_r, from_w


def _later(later, fd, delay, *messages):
    data = b"".join(json.dumps(m).encode() + b"\x00" for m in messages)
    later(delay, os.write, fd, data)


def _dialog(session, kind="alert"):
    return {"method": "Page.dialogOpened", "sessionId": session,
            "params": {"dialogId": "D1", "type": kind, "message": "hi"}}


def test_a_dialog_ends_the_call_its_session_is_waiting_on(later):
    c, _to_r, from_w = _pipes()
    c.end_waits_when("S1", _dialogs)
    _later(later, from_w, 0.2, _dialog("S1"))
    began = time.monotonic()
    with pytest.raises(Interrupted) as caught:
        c.send("Runtime.callFunction", {}, session="S1", timeout=3)
    assert time.monotonic() - began < 2
    assert caught.value.method == "Page.dialogOpened"
    assert caught.value.params["message"] == "hi"
    # The reply that comes once the dialog is answered is nobody's, and the
    # next command gets its own.
    _later(later, from_w, 0.1, {"id": 1, "result": {"late": True}},
           {"id": 2, "result": {"mine": True}})
    assert c.send("Runtime.evaluate", {}, session="S1", timeout=3) == {"mine": True}


def test_the_subscribers_have_the_event_before_the_call_wakes(later):
    c, _to_r, from_w = _pipes()
    c.end_waits_when("S1", _dialogs)
    seen = []
    c.add_listener(lambda method, params, session: seen.append(method))
    _later(later, from_w, 0.2, _dialog("S1"))
    with pytest.raises(Interrupted):
        c.send("Runtime.callFunction", {}, session="S1", timeout=3)
    assert seen == ["Page.dialogOpened"]


@pytest.mark.parametrize("event", [_dialog("S2"), _dialog("S1", "beforeunload")],
                         ids=["another-session", "not-in-the-rule"])
def test_an_event_outside_the_rule_ends_nothing(later, event):
    c, _to_r, from_w = _pipes()
    c.end_waits_when("S1", _dialogs)
    _later(later, from_w, 0.1, event)
    _later(later, from_w, 0.4, {"id": 1, "result": {"answered": True}})
    assert c.send("Runtime.callFunction", {}, session="S1",
                  timeout=3) == {"answered": True}


def test_without_a_rule_a_dialog_ends_nothing_and_the_rule_comes_off(later):
    c, _to_r, from_w = _pipes()
    _later(later, from_w, 0.1, _dialog("S1"))
    _later(later, from_w, 0.3, {"id": 1, "result": {"answered": True}})
    assert c.send("Runtime.callFunction", {}, session="S1",
                  timeout=3) == {"answered": True}
    c.end_waits_when("S1", _dialogs)
    c.end_waits_when("S1", None)
    _later(later, from_w, 0.1, _dialog("S1"))
    with pytest.raises(ReplyTimeout):
        c.send("Runtime.callFunction", {}, session="S1", timeout=0.5)


class FakeConnection(EventListeners):
    def send(self, method, params=None, session=None, timeout=30):
        return None


def _page():
    c = FakeConnection()
    v = Lifecycle(c, "S1")
    c.dispatch_event("Page.frameAttached", {"frameId": "F1"}, "S1")
    c.dispatch_event("Page.navigationStarted",
                     {"frameId": "F1", "navigationId": "N1"}, "S1")
    c.end_waits_when("S1", _dialogs)
    return c, v


def test_a_dialog_ends_a_lifecycle_wait_that_began_before_it(later):
    c, v = _page()
    later(0.2, c.dispatch_event, "Page.dialogOpened", _dialog("S1")["params"], "S1")
    began = time.monotonic()
    with pytest.raises(Interrupted):
        v.wait_for_state("F1", "load", timeout=3)
    assert time.monotonic() - began < 2


def test_a_dialog_from_before_the_wait_does_not_end_it():
    c, v = _page()
    c.dispatch_event("Page.dialogOpened", _dialog("S1")["params"], "S1")
    with pytest.raises(TimeoutError) as caught:
        v.wait_for_state("F1", "load", timeout=0.3)
    assert not isinstance(caught.value, Interrupted)


def test_a_dialog_from_before_the_mark_does_not_end_the_wait():
    c, v = _page()
    c.dispatch_event("Page.dialogOpened", _dialog("S1")["params"], "S1")
    since = v.mark("F1")
    with pytest.raises(TimeoutError) as caught:
        v.wait_for_new_navigation("F1", since, timeout=0.3)
    assert not isinstance(caught.value, Interrupted)


def test_a_dialog_after_the_mark_ends_the_wait_for_the_new_document_too():
    # The navigation has started by the time the wait looks: the wait for its
    # document measures from the mark, not from when it began.
    c, v = _page()
    since = v.mark("F1")
    c.dispatch_event("Page.dialogOpened", _dialog("S1")["params"], "S1")
    c.dispatch_event("Page.navigationStarted",
                     {"frameId": "F1", "navigationId": "N2"}, "S1")
    with pytest.raises(Interrupted):
        v.wait_for_new_navigation("F1", since, timeout=0.5)


def test_a_dialog_after_the_mark_ends_the_wait_for_the_next_navigation():
    c, v = _page()
    since = v.mark("F1")
    c.dispatch_event("Page.dialogOpened", _dialog("S1")["params"], "S1")
    began = time.monotonic()
    with pytest.raises(Interrupted):
        v.wait_for_new_navigation("F1", since, timeout=3)
    assert time.monotonic() - began < 1


# ── a gesture: the commands it writes without waiting (`_stroke.Stroke`) ──────
# A hand's path or a typed text goes on while the dialog is up. What it writes then has nobody to answer it until the dialog is
# dealt with, and the sweep at the event cannot reach it: it was not waiting yet.
def _say(fd, *messages):
    os.write(fd, b"".join(json.dumps(m).encode() + b"\x00" for m in messages))


def _ends_by_itself(c, call):
    """What `call` raises, run on a thread of its own: it must end by itself."""
    ended = Future()

    def run():
        try:
            call()
        except BaseException as failure:  # noqa: BLE001 - read by the test
            ended.set_result([failure])
        else:
            ended.set_result([])

    threading.Thread(target=run, daemon=True).start()
    try:
        return ended.result(timeout=5)              # raises: the call waits for a reply nobody will send
    finally:
        if not ended.done():
            c.close()                               # wakes it, so that the run goes on


def _no_reply_comes_from_now_on(monkeypatch, waited: list):
    """The dialog has been read, so a reply that is not in yet never comes: where a thread is about to wait for one, the call fails
    instead of waiting for ever. Each such wait is also written in `waited`: a gesture raises only its first failure, so the list
    is what says that none was made."""
    said = waiting.about_to_wait

    def nothing_to_wait_for(for_a_reply):
        if for_a_reply:
            waited.append(for_a_reply)
            raise AssertionError("the call waits for a reply that nobody sends while the dialog is up")
        said(for_a_reply)

    monkeypatch.setattr(waiting, "about_to_wait", nothing_to_wait_for)


_AFTER = {"method": "Runtime.console", "sessionId": "S1", "params": {}}


def _reads_past(c):
    """The wait for the reader to be past what is written before `_AFTER`. It handles one message at a time, to the end: when the
    listener of `_AFTER` runs, the dialog written before it has ended the waits."""
    seen = Future()

    def listener(method, params, session):
        if method == _AFTER["method"] and not seen.done():
            seen.set_result(None)
    c.add_listener(listener)
    return lambda: seen.result(timeout=5)           # raises: the event never reached the connection


def test_a_dialog_ends_the_wait_for_what_a_gesture_wrote_after_it(monkeypatch):
    c, to_r, from_w = _pipes()
    c.end_waits_when("S1", _dialogs)
    stroke = Stroke(c, "S1")
    stroke.send("Page.dispatchWheelEvent", {}, 0.0)
    read = _reads_past(c)
    _say(from_w, _dialog("S1"), _AFTER)
    read()
    assert stroke._sent[0][0].done()                # the sweep has been
    waited: list = []
    _no_reply_comes_from_now_on(monkeypatch, waited)
    stroke.send("Page.dispatchMouseEvent", {}, 0.0)

    raised = _ends_by_itself(c, stroke.finish)

    assert waited == [], "the gesture waits for the reply of what it wrote after the dialog"
    assert [type(failure) for failure in raised] == [Interrupted]
    assert raised[0].method == "Page.dialogOpened" and raised[0].params["message"] == "hi"
    # Both left as ever: what the browser and the page get does not change.
    wire = os.read(to_r, 65536).split(b"\x00")
    assert [json.loads(one)["method"] for one in wire if one] == ["Page.dispatchWheelEvent", "Page.dispatchMouseEvent"]


def test_a_gesture_that_starts_after_the_dialog_waits_for_its_replies(later):
    c, _to_r, from_w = _pipes()
    c.end_waits_when("S1", _dialogs)
    read = _reads_past(c)
    _say(from_w, _dialog("S1"), _AFTER)
    read()                                          # the dialog has been read
    stroke = Stroke(c, "S1")
    answered = []
    stroke.send("Page.dispatchMouseEvent", {}, 0.0, on_result=answered.append)
    _later(later, from_w, 0.1, {"id": 1, "result": {"handled": True}})

    assert _ends_by_itself(c, stroke.finish) == []
    assert answered == [{"handled": True}]


def test_a_dialog_the_first_notch_opens_ends_the_wheel_turn():
    """`Actions.wheel` sends its first notch on its own and only then starts the stroke of the others: the dialog that notch opens can
    be read before that stroke is born, and it ends the turn all the same."""
    c, to_r, from_w = _pipes()
    c.end_waits_when("S1", _dialogs)
    actions = Actions(c, "S1", None, None, acts=PageActs(1), session_seed=7)
    drawn = []
    read = _reads_past(c)

    def plan(count, number):
        drawn.append(count)
        if len(drawn) == 2:                         # the series itself: the first notch has been answered
            read()
            assert c.endings("S1")[0] == 1
        return [Step(0.0, 0.0, 1.0, "wheel") for _ in range(count)]

    def engine():                                   # answers the first notch, then the page's dialog is up
        os.read(to_r, 65536)
        _say(from_w, {"id": 1, "result": {"pixels": 102}}, _dialog("S1"), _AFTER)

    threading.Thread(target=engine, daemon=True).start()

    raised = _ends_by_itself(c, lambda: actions.wheel(0, 300, plan=plan))

    assert [type(failure) for failure in raised] == [Interrupted]
    assert drawn == [3, 3]                          # it was turning three notches when the dialog came


def _a_gesture_the_dialog_cuts():
    c, to_r, from_w = _pipes()
    c.end_waits_when("S1", _dialogs)
    actions = Actions(c, "S1", None, None, acts=PageActs(1), session_seed=7)
    read = _reads_past(c)

    def dialog():                                   # up, and read, while no command of the gesture is waiting
        _say(from_w, _dialog("S1"), _AFTER)
        read()
        assert c.endings("S1")[0] == 1

    def answer_the_first():
        os.read(to_r, 65536)
        _say(from_w, {"id": 1, "result": {}})

    return c, actions, dialog, answer_the_first


def test_a_dialog_in_the_pause_before_a_press_ends_the_click(monkeypatch):
    """A click is the way there, the hand's pause and the press: the press is a stroke born after the dialog was read, and nobody
    answers it."""
    c, actions, dialog, answer_the_first = _a_gesture_the_dialog_cuts()
    waited: list = []

    def settle(*args, **kwargs):
        dialog(*args, **kwargs)
        _no_reply_comes_from_now_on(monkeypatch, waited)

    actions._settle_before_press = settle
    threading.Thread(target=answer_the_first, daemon=True).start()

    raised = _ends_by_itself(c, lambda: actions.click_at(10, 10))

    assert waited == [], "the click waits for the reply of the press, which the dialog was read before"
    assert [type(failure) for failure in raised] == [Interrupted]


def test_a_dialog_on_the_way_there_ends_the_move():
    """Every event of a straight line waits for its own reply: one written after the dialog was read gets none."""
    c, actions, dialog, answer_the_first = _a_gesture_the_dialog_cuts()
    line = actions._mouse_event

    def one_event(*args, **kwargs):
        line(*args, **kwargs)
        if c.endings("S1")[0] == 0:
            dialog()                                # between the first event of the line and the second

    actions._mouse_event = one_event
    threading.Thread(target=answer_the_first, daemon=True).start()

    raised = _ends_by_itself(c, lambda: actions.move(100, 100, steps=3))

    assert [type(failure) for failure in raised] == [Interrupted]


def test_a_dialog_before_the_check_of_the_target_ends_the_click():
    """Between the way there and the press the target is asked again, on its own: the command goes out after the dialog."""
    c, actions, dialog, _ = _a_gesture_the_dialog_cuts()

    def checked(*args, **kwargs):                   # what `_retry` runs for a click, up to the check
        dialog()
        return c.send("Runtime.callFunction", {}, session="S1", timeout=None)

    actions._retry = checked

    raised = _ends_by_itself(c, lambda: actions.click("#there"))

    assert [type(failure) for failure in raised] == [Interrupted]


def test_the_next_gesture_after_the_dialog_waits_for_its_replies():
    c, actions, dialog, answer_the_first = _a_gesture_the_dialog_cuts()
    dialog()
    threading.Thread(target=answer_the_first, daemon=True).start()

    assert _ends_by_itself(c, lambda: actions.move(10, 10)) == []
