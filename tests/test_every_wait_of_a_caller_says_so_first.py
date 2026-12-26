"""Every wait of the client says so first, through `juggler.waiting.about_to_wait`, on the thread that is about to wait.

The wrapper orders the replies of its client among the events: it keeps a place for the reply of a call where the engine answered the
call's last command, and gives it up before the call waits for anything. It can only do that when the client tells it. A wait that does
not is a place held across it, so the first test reads every source of the client for one.
"""
from __future__ import annotations

import ast
import pathlib
import threading

import pytest

from invisible_core.juggler import _stroke, connection, injected
from invisible_core.juggler.deadline import Deadline

# The limit only ends a hang: a wait that nothing ends is a failure, never an outcome.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

CLIENT = pathlib.Path(connection.__file__).parent
#: The names a wait is called by in the client.
WAITS = {"sleep", "wait", "_wait", "wait_for", "WaitForSingleObject"}
#: The waits that say nothing themselves, by file and function, with the reason. A wait is added to the client with its saying, not here.
UNSAID = {
    ("connection.py", "_run"): "the thread of the connection's clock: no call runs on it",
    ("connection.py", "send_placed"): "`PendingReply.wait`, which says it itself",
    ("_stroke.py", "finish"): "`PendingReply.wait`, which says it itself",
    ("injected.py", "result"): "a reply that is already there: the line above raises when it is not",
    ("actions.py", "_stroking"): "the clock of a stroke: `Stroke.hold_until` says it before it calls it",
}


def _called(node: ast.Call) -> str:
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _is_wait(node: ast.Call) -> bool:
    if _called(node) != "join":
        return _called(node) in WAITS
    # A thread's `join` takes nothing, a `timeout` or a number; a joined string always has an argument that is not a number.
    return (all(k.arg == "timeout" for k in node.keywords)
            and all(isinstance(a, ast.Constant) and isinstance(a.value, (int, float)) for a in node.args))


def _waits_of(source: pathlib.Path):
    """(function, line of the wait, whether an `about_to_wait` of that function stands before it), for every wait of a module."""
    for function in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        calls, todo = [], list(function.body)
        while todo:
            node = todo.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue                       # read on its own
            if isinstance(node, ast.Call):
                calls.append(node)
            todo.extend(ast.iter_child_nodes(node))
        said = [c.lineno for c in calls if _called(c) == "about_to_wait"]
        for call in calls:
            if _is_wait(call):
                yield function.name, call.lineno, any(line < call.lineno for line in said)


def test_every_wait_of_the_client_says_so_before_it_waits():
    silent, exempted = [], set()
    for source in sorted(CLIENT.glob("*.py")):
        for function, line, said in _waits_of(source):
            if said:
                continue
            if (source.name, function) in UNSAID:
                exempted.add((source.name, function))
            else:
                silent.append("%s:%d in %s" % (source.name, line, function))
    assert not silent, "a wait of the client that no consumer hears of: %s" % ", ".join(silent)
    assert exempted == set(UNSAID), "an exemption no wait needs: %s" % sorted(set(UNSAID) - exempted)


@pytest.fixture
def told(monkeypatch):
    """What the hook was told, as (for_reply, thread); `then` is run by the hook, before the wait it announces."""
    from invisible_core.juggler import waiting

    class Told(list):
        then = staticmethod(lambda: None)

    heard = Told()

    def hook(for_reply: bool) -> None:
        heard.append((for_reply, threading.current_thread()))
        heard.then()

    monkeypatch.setattr(waiting, "about_to_wait", hook)
    return heard


def test_a_reply_that_has_not_arrived_is_said_before_it_is_waited_for(told):
    ready, box = threading.Event(), []

    def the_reply_arrives() -> None:
        box.append(({"result": {"n": 1}}, 7))
        ready.set()

    told.then = the_reply_arrives              # said after the wait, the wait would end by its bound
    reply = connection.PendingReply(None, "Page.dispatchKeyEvent", 1, ready, box)
    assert reply.wait(None) == ({"n": 1}, 7)
    assert told == [(True, threading.current_thread())]


def test_a_reply_that_is_already_there_is_no_wait(told):
    ready = threading.Event()
    ready.set()
    reply = connection.PendingReply(None, "Page.dispatchKeyEvent", 1, ready, [({"result": {}}, 7)])
    assert reply.wait(None) == ({}, 7)
    assert told == []


def _page_without_a_world() -> injected.InjectedScript:
    script = injected.InjectedScript.__new__(injected.InjectedScript)
    script._contexts_changed = threading.Condition()
    script.contexts, script._gone = {}, set()
    return script


def test_a_world_the_engine_has_not_made_is_said_before_it_is_waited_for(told):
    script = _page_without_a_world()

    def the_engine_makes_it() -> None:
        with script._contexts_changed:          # free only once the caller sleeps: the hook ran before the wait
            script.contexts[("frame", "utility")] = "context"
            script._contexts_changed.notify_all()

    told.then = lambda: threading.Thread(target=the_engine_makes_it, daemon=True).start()
    assert script._world("frame", "utility", Deadline(None)) == "context"
    assert told == [(False, threading.current_thread())]


def test_a_world_that_is_there_is_no_wait(told):
    script = _page_without_a_world()
    script.contexts[("frame", "utility")] = "context"
    assert script._world("frame", "utility", Deadline(None)) == "context"
    assert told == []


def test_the_pause_of_a_hand_is_said_before_it_and_only_when_there_is_one(told):
    steps = []
    told.then = lambda: steps.append("said")
    stroke = _stroke.Stroke(None, None, now=lambda: 100.0, wait=lambda seconds: steps.append("waited %.3f" % seconds))
    stroke.hold_until(0.0)
    assert (steps, told) == ([], [])
    stroke.hold_until(20.0)
    assert steps == ["said", "waited 0.020"]
    assert told == [(False, threading.current_thread())]
