"""`_retry` brings a hidden page to the front before it waits for `stable`.

`stable` waits for two animation frames. A page covered by a tab opened after it
is hidden, and its frames come from the inactive refresh driver, one second and
doubling: a click on it costs seconds, and with many covered pages that animate
it outlasted the whole timeout. The engine only chose the tab with the first
input event, which comes after the wait. A user chooses the tab first. A page in
front gets no command: bringing it forward would take the focus from another
page driven at the same time.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from invisible_core.juggler.actions import Actions, ElementNotActionable
from invisible_core.juggler.keyboard import Hand
from invisible_core.juggler.injected import InjectedScript

pytestmark = pytest.mark.unit

_FRONT = ("Page.bringToFront", "S1")
_ASK = ("element_states", True)
_WAIT = ("element_states", False)


class _Lifecycle:
    main_frame = "F1"


class _Connection:
    def __init__(self, log, page):
        self.log = log
        self.page = page

    def post(self, method, params=None, session=None):
        self.log.append((method, session))
        self.page.comes_forward()

    def send(self, method, params=None, *, session=None, timeout=None):
        self.post(method, params, session=session)


class _Page:
    """Answers as the injected script does: `hidden` only when asked to."""

    def __init__(self, log, hidden=False, stays_hidden=False, ok=True,
                 not_ready=0):
        self.not_ready = not_ready
        self.log = log
        self.hidden = hidden
        self.stays_hidden = stays_hidden
        self.ok = ok

    def comes_forward(self):
        self.hidden = self.stays_hidden

    def element_states(self, frame, element, states, unless_hidden=False):
        self.log.append(("element_states", unless_hidden))
        if unless_hidden and self.hidden and "stable" in states:
            return {"ok": False, "hidden": True}
        ready = self.ok and not self.not_ready
        self.not_ready = max(0, self.not_ready - 1)
        return {"ok": True} if ready else {"ok": False, "missing": "enabled"}

    def dispose(self, frame, element):
        pass


def _retry(page=None, **kw):
    log = []
    page = dict(page or {})
    actions = Actions.__new__(Actions)
    actions.session = "S1"
    actions.inj = _Page(log, **page)
    actions.c = _Connection(log, actions.inj)
    actions.hand = Hand()
    actions.keyboard = SimpleNamespace(modifiers=set())
    actions.lifecycle = _Lifecycle()
    kw.setdefault("once", True)
    try:
        actions._retry("<element>", lambda f, el, p: "acted", element_id="E1",
                       needs_point=False, **kw)
    except ElementNotActionable:
        assert not page.get("ok", True)
    return log


def test_a_page_in_front_is_checked_once_and_gets_no_command():
    assert _retry() == [_ASK]


def test_a_hidden_page_is_brought_to_the_front_and_checked_again():
    assert _retry({"hidden": True}) == [_ASK, _FRONT, _WAIT]


def test_a_page_that_stays_hidden_is_waited_on_once_a_turn():
    log = _retry({"hidden": True, "stays_hidden": True, "not_ready": 2},
                 once=False, timeout=None)
    assert log == [_ASK, _FRONT, _WAIT] * 3


def test_a_forced_action_waits_for_nothing_and_brings_nothing_forward():
    assert _retry({"hidden": True}, force=True) == []


def test_states_without_stable_bring_nothing_forward():
    assert _retry({"hidden": True},
                  states=["visible", "enabled", "editable"]) == [_ASK]


@pytest.mark.parametrize("asked", [False, True])
def test_the_question_reaches_the_page_in_the_same_evaluation(asked):
    sent = []
    injected = InjectedScript.__new__(InjectedScript)
    injected.call = lambda frame, function, *args, **kw: sent.append(
        (function, args))
    kw = {"unless_hidden": True} if asked else {}
    injected.element_states("F1", "E1", ["stable"], **kw)
    (function, args), = sent
    assert args == ({"objectId": "E1"}, ["stable"], asked)
    assert "el.ownerDocument.hidden" in function
