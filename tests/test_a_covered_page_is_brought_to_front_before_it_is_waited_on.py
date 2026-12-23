"""`_retry` brings the page to the front before it waits for `stable`.

`stable` waits for two animation frames. A page covered by a tab opened after it
is hidden, and its frames come from the inactive refresh driver, one second and
doubling: a click on it costs seconds, and with many covered pages that animate
it outlasted the whole timeout. The engine only chose the tab with the first
input event, which comes after the wait. A user chooses the tab first.
"""
from __future__ import annotations

import pytest

from invisible_core.juggler.actions import Actions, ElementNotActionable

pytestmark = pytest.mark.unit

_FRONT = ("Page.bringToFront", "S1")
_CHECK = ("element_states", "E1")


class _Lifecycle:
    main_frame = "F1"


class _Connection:
    def __init__(self, log):
        self.log = log

    def post(self, method, params=None, session=None):
        self.log.append((method, session))


class _Injected:
    def __init__(self, log, ok):
        self.log = log
        self.ok = ok

    def element_states(self, frame, element, states):
        self.log.append(("element_states", element))
        return {"ok": True} if self.ok else {"ok": False, "missing": "stable"}

    def dispose(self, frame, element):
        pass


def _retry(ok=True, **kw):
    log = []
    actions = Actions.__new__(Actions)
    actions.session = "S1"
    actions.c = _Connection(log)
    actions.lifecycle = _Lifecycle()
    actions.inj = _Injected(log, ok)
    kw.setdefault("once", True)
    try:
        actions._retry("<element>", lambda f, el, p: "acted", element_id="E1",
                       needs_point=False, **kw)
    except ElementNotActionable:
        assert not ok
    return log


def test_the_page_is_brought_to_the_front_before_the_first_check():
    assert _retry() == [_FRONT, _CHECK]


def test_it_is_brought_to_the_front_again_on_every_turn():
    log = _retry(ok=False, once=False, timeout=0.3)
    assert len(log) >= 4
    assert log == [_FRONT, _CHECK] * (len(log) // 2)


def test_a_forced_action_waits_for_nothing_and_brings_nothing_forward():
    assert _retry(force=True) == []


def test_states_without_stable_wait_for_no_frame_and_bring_nothing_forward():
    assert _retry(states=["visible", "enabled", "editable"]) == [_CHECK]
