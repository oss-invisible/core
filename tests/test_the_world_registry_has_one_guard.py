"""The registry of a page's worlds is read and written by two threads.

The reader thread writes it as the engine announces and destroys worlds; the
thread that runs a command forgets a world the engine answered as gone, which
happens right after a navigation, while the worlds of the new document are
arriving. A read right after `goto` answered
`Locator.count: dictionary changed size during iteration`.

The other thread is started from inside the walk of the registry, by the
comparison of a context id, so the two overlap on every run.
"""
from __future__ import annotations

import ast
import inspect
import threading

import pytest
from _closed_world import check_command

from invisible_core.juggler import injected as injected_module
from invisible_core.juggler.connection import EventListeners, ProtocolError
from invisible_core.juggler.injected import (
    _CONTEXT_GONE, CALLER_WORLD, UTILITY_WORLD, InjectedScript)

pytestmark = pytest.mark.unit

S = "S1"
F = "frame-1"


class _Guard:
    """The registry's condition, saying when the other thread reaches it."""

    def __init__(self, condition, other, reached):
        self.condition, self.other, self.reached = condition, other, reached

    def __enter__(self):
        if threading.current_thread() in self.other:
            self.reached.set()
        return self.condition.__enter__()

    def __exit__(self, *exc):
        return self.condition.__exit__(*exc)

    def __getattr__(self, name):
        return getattr(self.condition, name)


class _Meanwhile:
    """Runs `write` on another thread at the first comparison of an id, and
    goes on once that thread has finished or is waiting for the registry."""

    def __init__(self, injected, write):
        self.write = write
        self.reached = threading.Event()
        self.other = []
        self.armed = False
        injected._contexts_changed = _Guard(
            injected._contexts_changed, self.other, self.reached)

    def __call__(self):
        if not self.armed:
            return
        self.armed = False

        def run():
            try:
                self.write()
            finally:
                self.reached.set()

        self.other.append(threading.Thread(target=run))
        self.other[0].start()
        self.reached.wait()

    def join(self):
        assert self.other, "the registry was never walked"
        self.other[0].join()


class _Id(str):
    meanwhile = None

    def __eq__(self, value):
        if self.meanwhile is not None:
            self.meanwhile()
        return str.__eq__(self, value)

    __hash__ = str.__hash__


class _Engine(EventListeners):
    def __init__(self):
        super().__init__()
        self.gone = set()
        #: Called as a command is about to be answered "that world is gone".
        self.refusing = lambda: None

    def send(self, method, params=None, session=None, timeout=None):
        if method == "Runtime.evaluate":
            return {"result": {"objectId": "injected-%s" % params["executionContextId"]}}
        if method == "Runtime.callFunction":
            if params["executionContextId"] in self.gone:
                self.refusing()
                raise ProtocolError(_CONTEXT_GONE[0])
            return {"result": {"value": 3}}
        return {}

    def post(self, method, params=None, session=None, on_done=None):
        check_command(method, params)      # a world asked for: the engine answers with the world's creation event, sent by the test

    def world(self, context, name, frame=F):
        self.dispatch_event("Runtime.executionContextCreated",
                            {"executionContextId": context,
                             "auxData": {"frameId": frame, "name": name}}, S)

    def destroyed(self, context):
        self.dispatch_event("Runtime.executionContextDestroyed",
                            {"executionContextId": context}, S)


def _page():
    engine = _Engine()
    return engine, InjectedScript(engine, S)


def _overlap(injected, write):
    meanwhile = _Meanwhile(injected, write)
    _Id.meanwhile = meanwhile
    meanwhile.armed = True
    return meanwhile


@pytest.fixture(autouse=True)
def _no_hook_left():
    yield
    _Id.meanwhile = None


def test_a_read_answers_while_the_new_documents_worlds_arrive():
    engine, injected = _page()
    old = _Id("c1")
    engine.world(old, UTILITY_WORLD)
    assert injected.count(F, "div") == 3
    engine.gone.add("c1")

    def the_new_document():
        engine.world(_Id("c2-main"), CALLER_WORLD)
        engine.world(_Id("c2"), UTILITY_WORLD)

    meanwhile = _Meanwhile(injected, the_new_document)
    _Id.meanwhile = meanwhile
    engine.refusing = lambda: setattr(meanwhile, "armed", True)
    assert injected.count(F, "div") == 3
    meanwhile.join()
    assert injected.contexts[(F, UTILITY_WORLD)] == "c2"


def test_forgetting_a_dead_world_keeps_the_one_born_meanwhile():
    engine, injected = _page()
    engine.world(_Id("c1"), UTILITY_WORLD)
    meanwhile = _overlap(injected, lambda: engine.world(_Id("c2"), UTILITY_WORLD))
    injected._forget_context("c1")
    meanwhile.join()
    assert injected.contexts.get((F, UTILITY_WORLD)) == "c2"


def test_a_destroyed_world_leaves_while_another_is_forgotten():
    engine, injected = _page()
    engine.world(_Id("c1"), UTILITY_WORLD)
    engine.world(_Id("c2"), CALLER_WORLD)
    meanwhile = _overlap(injected, lambda: injected._forget_context("c2"))
    engine.destroyed("c1")
    meanwhile.join()
    assert engine.handler_errors == []
    assert injected.contexts == {}


#: What the guard may be held around: the registry's own methods and the values
#: compared. Nothing that waits on the engine.
_HELD_MAY_CALL = {
    "self._contexts_changed.notify_all", "sleeping.sleep",
    "self.contexts.items", "self.contexts.pop", "self.contexts.get",
    "self.contexts.clear", "self._handle.items", "self._handle.pop",
    "self._handle.get", "self._gone.pop", "self._gone.popitem",
    "self._gone.move_to_end", "len", "sorted", "FrameDetached",
    "deadline.passed", "deadline.left", "aux.get", "p.get",
    "self._documents.get", "self._documents.pop",
    # the ask for a world that stands: a dict, and a value object that only compares two numbers
    "self._asked.get", "self._asked.pop", "_Ask", "mine.covers",
}
_REGISTRY = ("self.contexts", "self._handle", "self._gone", "self._documents", "self._asked")


def _nodes():
    """Every node of `InjectedScript` outside `__init__`, with whether the
    guard is held there."""
    tree = ast.parse(inspect.getsource(injected_module))
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == "InjectedScript")

    def walk(node, held):
        yield node, held
        if isinstance(node, ast.With) and any(
                ast.unparse(i.context_expr) == "self._contexts_changed"
                for i in node.items):
            held = True
        for child in ast.iter_child_nodes(node):
            yield from walk(child, held)

    for method in cls.body:
        if getattr(method, "name", "__init__") != "__init__":
            yield from walk(method, False)


def test_nothing_that_waits_on_the_engine_runs_under_the_guard():
    called = {ast.unparse(n.func) for n, held in _nodes()
              if held and isinstance(n, ast.Call)}
    assert called, "the guard is never taken"
    assert called - _HELD_MAY_CALL == set()


def test_every_write_and_walk_of_the_registry_holds_the_guard():
    outside = []
    for node, held in _nodes():
        touched = []
        if isinstance(node, (ast.For, ast.comprehension)):
            touched = [ast.unparse(node.iter)]
        elif isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load):
            touched = [ast.unparse(node.value)]
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("pop", "popitem", "clear", "update",
                                  "setdefault", "move_to_end", "items"):
                touched = [ast.unparse(node.func.value)]
        if not held and any(t.startswith(_REGISTRY) for t in touched):
            outside.append("line %d: %s" % (node.lineno, touched[0]))
    assert outside == []
