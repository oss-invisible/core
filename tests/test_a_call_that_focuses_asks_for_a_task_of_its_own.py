"""`call(own_task=True)` sends `inATaskOfItsOwn`, and only to an engine whose protocol declares it.

An engine refuses a parameter it does not declare, so the mirror of its
protocol (`protocol.py`) decides: the field is in the mirror, or the call goes
as it did before.
"""
from __future__ import annotations

import pytest

from invisible_core.juggler.injected import InjectedScript
from invisible_core.juggler.protocol import COMMANDS

from _closed_world import check_command

_FIELDS = COMMANDS["Runtime.callFunction"]["params"]["fields"]
_DECLARATION = "(injected, el) => injected.focusNode(el, true)"


def _sent(monkeypatch, *, declared: bool, **kw) -> dict:
    """The params of the one command `call` sends, with the mirror declaring the field or not."""
    if declared:
        monkeypatch.setitem(_FIELDS, "inATaskOfItsOwn", {"k": "Optional", "of": {"k": "Boolean"}})
    else:
        monkeypatch.delitem(_FIELDS, "inATaskOfItsOwn", raising=False)
    sent = []

    class Connection:
        def add_listener(self, listener):
            pass

        def send(self, method, params=None, session=None, timeout=None):
            sent.append((method, dict(params or {})))
            return {"result": {"value": "done"}}

    injected = InjectedScript(Connection(), "s")
    injected._script = lambda frame_id, *, timeout=None: ("context", "script")
    assert injected.call("main", _DECLARATION, {"objectId": "element"}, **kw) == "done"
    [(method, params)] = sent
    assert method == "Runtime.callFunction"
    check_command(method, params)
    return params


def test_a_call_that_asks_for_its_own_task_carries_the_field(monkeypatch):
    assert _sent(monkeypatch, declared=True, own_task=True)["inATaskOfItsOwn"] is True


def test_an_engine_that_does_not_declare_the_field_is_not_sent_it(monkeypatch):
    assert "inATaskOfItsOwn" not in _sent(monkeypatch, declared=False, own_task=True)


@pytest.mark.parametrize("declared", [True, False])
def test_a_call_that_does_not_ask_never_carries_it(monkeypatch, declared):
    assert "inATaskOfItsOwn" not in _sent(monkeypatch, declared=declared)
