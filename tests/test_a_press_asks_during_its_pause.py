"""A hand presses at its instant: the look at the press goes during the pause, and is not waited for."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from invisible_core.juggler import _behaviour
from invisible_core.juggler import actions as actions_module
from invisible_core.juggler._behaviour import PageActs
from invisible_core.juggler.actions import Actions, ActionMissed, WrongHitTarget, _PressAgain
from invisible_core.juggler.connection import ProtocolError
from invisible_core.juggler.injected import ContextDestroyed, EvaluationError

MAIN = "main"


def _reply(value="done", *, late=False, raises=None):
    def result():
        assert not late, "a reply that is not in was waited for"
        if raises is not None:
            raise raises
        return {"value": value}
    return SimpleNamespace(done=lambda: not late, result=result)


class _Page:
    """The injected script and the connection in one: the looks in the order given, the verdicts of the engine by event."""

    def __init__(self, looks=(), verdicts=None, origins=((0, 0),), late_origin=False) -> None:
        self.looks, self.verdicts, self.log = list(looks), verdicts or {}, []
        self.origins, self.late_origin = list(origins), late_origin

    def _origin(self):
        x, y = self.origins.pop(0) if len(self.origins) > 1 else self.origins[0]
        return {"x": x, "y": y}

    def frame_origin(self, frame):
        return self._origin()

    def frame_transformed(self, frame):
        return False

    def border_widths(self, frame, element):
        return (0.0, 0.0)

    def _script(self, frame, timeout=None):
        return "context", "script"

    def call_raw_async(self, context, declaration, args, **kw):
        self.log.append("look")
        return self.looks.pop(0) if self.looks else _reply()

    def send_async(self, method, params=None, session=None, **kw):
        if method == "Page.dispatchMouseEvent":
            answer = self.send(method, params)
            return SimpleNamespace(done=lambda: True, wait=lambda timeout: (answer, 0))
        at = self._origin()
        return SimpleNamespace(done=lambda: not self.late_origin, wait=lambda timeout: (at, 0))

    def send(self, method, params=None, **kw):
        self.log.append(params["type"])
        answer = self.verdicts.get(params["type"])
        if answer is None:
            return {"landing": {"type": params["type"], "landed": True, "kept": True, "on": ""}}
        return answer


def _actions(page: _Page, monkeypatch) -> Actions:
    monkeypatch.setattr(_behaviour, "plan_press_settle", lambda persona, nonce: 20.0)
    a = Actions.__new__(Actions)
    a.lifecycle = SimpleNamespace(main_frame=MAIN)
    a.inj = a.c = page
    a.keyboard = SimpleNamespace(modifier_mask=lambda: 0)
    a.session = "s"
    a.pointer_persona = object()
    a.acts = PageActs(1)
    a.position = (0.0, 0.0)
    return a


def _click(a: Actions, frame=MAIN, again=False):
    def commit():
        a._mouse_event("mousedown", (10.0, 20.0))
        a._mouse_event("mouseup", (10.0, 20.0))
        return "ok"
    return a._act_on_target(frame, "element", (10.0, 20.0), approach=a._settle_before_press, commit=commit, again=again)


def test_two_looks_go_in_the_pause_and_the_press_follows(monkeypatch):
    page = _Page()
    assert _click(_actions(page, monkeypatch)) == "ok"
    assert page.log == ["look", "look", "mousedown", "mouseup"]


@pytest.mark.parametrize("looks", [[_reply("<div>")], [_reply(), _reply("<div>")]])
def test_a_no_in_by_the_end_of_the_pause_stops_the_finger(monkeypatch, looks):
    page = _Page(looks)
    with pytest.raises(WrongHitTarget, match="div"):
        _click(_actions(page, monkeypatch))
    assert "mousedown" not in page.log


def test_a_page_late_to_answer_is_pressed_on_time(monkeypatch):
    page = _Page([_reply(late=True), _reply(late=True)])
    assert _click(_actions(page, monkeypatch)) == "ok"
    assert page.log[-2:] == ["mousedown", "mouseup"]


@pytest.mark.parametrize("gone", [ContextDestroyed("gone"),
                                  ProtocolError("Runtime.callFunction: Cannot find object with id = 7")])
def test_a_document_that_left_is_not_pressed_on(monkeypatch, gone):
    page = _Page([_reply(raises=gone)])
    with pytest.raises(EvaluationError, match="notconnected"):
        _click(_actions(page, monkeypatch))
    assert "mousedown" not in page.log


def test_the_document_of_a_frame_that_left_is_pressed_all_the_same(monkeypatch):
    """A person does not see a frame load again under the finger: the press goes, and where it lands says."""
    page = _Page([_reply(raises=ContextDestroyed("gone")), _reply(raises=ContextDestroyed("gone"))])
    assert _click(_actions(page, monkeypatch), frame="child") == "ok"
    assert page.log == ["look", "look", "mousedown", "mouseup"]


def test_another_error_of_the_look_is_not_swallowed(monkeypatch):
    page = _Page([_reply(raises=ProtocolError("Runtime.callFunction: something else"))])
    with pytest.raises(ProtocolError, match="something else"):
        _click(_actions(page, monkeypatch))


@pytest.mark.parametrize("late", [False, True])
def test_a_frame_the_page_moved_is_a_no(monkeypatch, late):
    page = _Page(origins=[(0, 0), (0, 30)], late_origin=late)
    a = _actions(page, monkeypatch)
    if late:
        assert _click(a, frame="child") == "ok"
    else:
        with pytest.raises(WrongHitTarget, match="moved"):
            _click(a, frame="child")
        assert "mousedown" not in page.log


def test_a_press_the_engine_did_not_send_is_pressed_again(monkeypatch):
    page = _Page(verdicts={"mousedown": {"refused": True}, "mouseup": {}})
    with pytest.raises(_PressAgain):
        _click(_actions(page, monkeypatch), again=True)


def test_a_press_the_engine_did_not_send_is_an_error_where_it_cannot_be_again(monkeypatch):
    page = _Page(verdicts={"mousedown": {"refused": True}, "mouseup": {}})
    with pytest.raises(ActionMissed):
        _click(_actions(page, monkeypatch))


def test_a_press_heard_whose_release_the_document_did_not_hear_is_done(monkeypatch):
    page = _Page(verdicts={"mouseup": {"landing": {"type": "mouseup", "landed": False, "on": "another document"}}})
    assert _click(_actions(page, monkeypatch)) == "ok"
