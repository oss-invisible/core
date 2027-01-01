"""The utility world of a frame is waited for as long as the command that needs it, not 10 s.

`InjectedScript.context_id` had a bound of its own: a command with 30 s, or with `timeout=0`, failed after 10 s with
"the utility world (__ctx_aux__) has not been born". A host whose CPU is full makes a world later than that: the
pressure test of many browsers in one process read it 11 times in 6240 rounds, every time with the CPU at 100%.
The stock driver has no limit of its own on this wait (`Frame.context` in `frames.ts`, `progress.race` in the
actions): the command's timeout ends it, and a command with no limit (Playwright's `timeout=0`, None here) is not ended.

The clock and the sleeps of the wait are the test's, so no case waits for real: the world is born at second 12 of a
clock that only the sleeps move.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from invisible_core.juggler import deadline as deadline_module
from invisible_core.juggler import waiting
from invisible_core.juggler.actions import Actions, ElementNotActionable
from invisible_core.juggler.keyboard import Hand
from invisible_core.juggler.connection import EventListeners, TargetClosedError
from invisible_core.juggler.injected import UTILITY_WORLD, InjectedScript

pytestmark = pytest.mark.unit

S = "S1"
F = "mainframe-1"
BORN_AT = 12.0


class _Engine(EventListeners):
    def __init__(self):
        super().__init__()
        self.said = []

    def send(self, method, params=None, session=None, timeout=None):
        self.said.append(method)
        if method == "Runtime.evaluate":
            return {"result": {"objectId": "script"}}
        if method == "Runtime.callFunction":
            return {"result": {"objectId": "element"}}
        return {}

    def post(self, method, params=None, session=None, on_done=None):
        self.said.append(method)                    # a world asked for: the clock makes it

    def world(self, context):
        self.dispatch_event("Runtime.executionContextCreated",
                            {"executionContextId": context, "auxData": {"frameId": F, "name": UTILITY_WORLD}}, S)


class _Host:
    """A clock that only the sleeps of a wait move, one second at most for each, and what happens at which second."""

    def __init__(self, monkeypatch):
        self.now = 0.0
        self.engine = _Engine()
        self.inj = InjectedScript(self.engine, S)
        self._due = [(BORN_AT, lambda: self.engine.world("c1"))]
        host = self

        class Sleeps:
            def __init__(self, condition):
                pass

            def sleep(self, seconds):
                host.sleep(1.0 if seconds is None else min(1.0, seconds))

        monkeypatch.setattr(deadline_module, "time", SimpleNamespace(monotonic=lambda: self.now))
        monkeypatch.setattr(waiting, "Sleeps", Sleeps)

    def at(self, second, what):
        self._due.append((second, what))

    def never_born(self):
        del self._due[:]

    def sleep(self, seconds):
        self.now += seconds
        assert self.now <= 100.0, "the wait does not end"
        for due in [each for each in self._due if each[0] <= self.now]:
            self._due.remove(due)
            due[1]()

    def actions(self):
        actions = Actions.__new__(Actions)
        actions.c = self.engine
        actions.session = S
        actions.inj = self.inj
        actions.lifecycle = SimpleNamespace(main_frame=F)
        actions.hand = Hand()
        return actions


@pytest.fixture
def host(monkeypatch):
    return _Host(monkeypatch)


def _wait_for(actions, timeout, state="attached"):
    return actions.wait_for_selector("#late", state=state, timeout=timeout)


def _act_on(actions, timeout, run=lambda f, element, point: element):
    return actions._retry("#late", run, states=[], needs_point=False, timeout=timeout)


def _call(host, timeout, **how):
    return host.inj.call(F, "(injected) => null", timeout=timeout, **how)


def _outcome(run):
    """What `run` returns, or the timeout it ends with."""
    try:
        return run()
    except TimeoutError as ran_out:
        return ran_out


ACTIONS = [pytest.param(_wait_for, id="wait_for_selector"), pytest.param(_act_on, id="an-action")]


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("timeout", [30.0, None], ids=["30s", "no-limit"])
def test_a_world_born_after_12_seconds_serves_a_command_that_has_the_time(host, action, timeout):
    ended = _outcome(lambda: action(host.actions(), timeout))
    assert ended == "element", ended
    assert host.now == BORN_AT


@pytest.mark.parametrize("action", ACTIONS)
def test_an_action_of_5_seconds_ends_at_5_seconds_and_names_itself(host, action):
    with pytest.raises(TimeoutError) as raised:
        action(host.actions(), 5.0)
    assert host.now == 5.0
    assert isinstance(raised.value, ElementNotActionable), raised.value
    assert "'#late'" in str(raised.value)
    assert "in 5s" in str(raised.value)
    assert "utility world" in str(raised.value)


def test_a_wait_for_hidden_does_not_succeed_because_no_world_was_born(host):
    with pytest.raises(TimeoutError) as raised:
        _wait_for(host.actions(), 5.0, state="hidden")
    assert host.now == 5.0
    assert isinstance(raised.value, ElementNotActionable), raised.value


@pytest.mark.parametrize("action", ACTIONS)
def test_a_page_that_closes_while_the_world_is_awaited_is_the_error(host, action):
    host.at(3.0, host.inj.detach)
    with pytest.raises(TargetClosedError):
        action(host.actions(), 30.0)
    assert host.now == 3.0


@pytest.mark.parametrize("timeout", [30.0, None], ids=["30s", "no-limit"])
def test_a_call_waits_for_the_world_with_its_own_time(host, timeout):
    ended = _outcome(lambda: _call(host, timeout, by_value=False))
    assert ended == "element", ended
    assert host.now == BORN_AT


def test_a_call_of_5_seconds_ends_at_5_seconds(host):
    with pytest.raises(TimeoutError, match="utility world.*in 5s"):
        _call(host, 5.0)
    assert host.now == 5.0


def test_a_context_asked_with_no_time_said_waits_as_long_as_a_call(host):
    ended = _outcome(lambda: host.inj.context_id(F))
    assert ended == "c1", ended
    assert host.now == BORN_AT


def test_a_check_of_where_a_click_landed_is_a_no_when_no_world_comes(host):
    host.never_born()
    host.engine.world("c1")
    actions = host.actions()

    def run(f, element, point):
        # the page navigates under the click: the check asks the next document's world, which does not come
        host.engine.dispatch_event("Runtime.executionContextDestroyed", {"executionContextId": "c1"}, S)
        return actions._click_reached(f, "#late", False, 0)

    ended = _outcome(lambda: _act_on(actions, 5.0, run))
    assert ended is False, ended


#: The messages of one look for `#late` in a world that is there: the InjectedScript built in it, and the query.
_ONE_LOOK = ["Runtime.evaluate", "Runtime.callFunction"]


def _born(host):
    host.never_born()
    host.engine.world("c1")


def test_with_the_world_born_the_wait_for_it_sends_nothing_and_does_not_sleep(host):
    _born(host)
    assert host.inj.context_id(F) == "c1"
    assert host.engine.said == []
    assert host.now == 0.0


@pytest.mark.parametrize("action, said", [pytest.param(_wait_for, _ONE_LOOK, id="wait_for_selector"),
                                          pytest.param(_act_on, _ONE_LOOK + ["Runtime.disposeObject"], id="an-action")])
def test_with_the_world_born_a_command_sends_the_browser_the_messages_of_one_look_and_no_more(host, action, said):
    _born(host)
    assert action(host.actions(), 30.0) == "element"
    assert host.engine.said == said
    assert host.now == 0.0


@pytest.mark.parametrize("action", ACTIONS)
def test_a_world_born_late_is_asked_for_once(host, action):
    ended = _outcome(lambda: action(host.actions(), 30.0))
    assert ended == "element", ended
    assert host.engine.said.count("Runtime.ensureExecutionContext") == 1, host.engine.said


#: What reads or builds in the frame's utility world, and waits for that world to be born.
_WAIT_FOR_THE_UTILITY_WORLD = ("context_id", "_script", "handle", "adopt", "json_value_in")


def test_every_internal_call_that_waits_for_the_utility_world_says_how_long():
    """A call that does not say it gets the default of 30 s, whatever time its command has."""
    root = Path(__file__).resolve().parents[1] / "src" / "invisible_core"
    found = []
    seen = 0
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            # `(self.a if x else self.b)(frame)` calls either: every attribute in what is called counts
            named = [part for part in ast.walk(node.func) if isinstance(part, ast.Attribute)
                     and part.attr in _WAIT_FOR_THE_UTILITY_WORLD and _is_the_injected_script(part.value, path.name)]
            if not named:
                continue
            seen += 1
            if not any(keyword.arg == "timeout" for keyword in node.keywords):
                found.append("%s line %d: %s" % (path.name, node.lineno, named[0].attr))
    assert seen >= 6, "the check reads %d calls: it no longer looks where they are" % seen
    assert not found, "a wait for the utility world that does not say how long:\n  " + "\n  ".join(found)


def _is_the_injected_script(receiver, module):
    """`self` inside `injected.py`, `inj` or `injected` (`self.inj`, `page.injected`) anywhere."""
    name = receiver.attr if isinstance(receiver, ast.Attribute) else getattr(receiver, "id", None)
    return name in ("inj", "injected") or (name == "self" and module == "injected.py")
