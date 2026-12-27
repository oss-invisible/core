"""Every wait of the core says so first, through `juggler.waiting.about_to_wait`, on the thread that is about to wait.

The wrapper orders the replies of its client among the events: it keeps a place for the reply of a call where the engine answered the
call's last command, and gives it up before the call waits for anything. It can only do that when the core tells it: a wait that does
not is a place held across it, and everything the engine says after is held back with it, for every page. A call of a consumer can
wait anywhere in the core (a context with a proxy of its own waits for the exchange with that proxy, a launch for a download), so the
first test reads every source of the core for a wait, but the tools of the repository and of the release, which no session runs.
"""
from __future__ import annotations

import ast
import pathlib
import threading
from types import SimpleNamespace

import pytest

from invisible_core._udp_exit import FINAL_VALUES, ExitCache, UdpVerdict
from invisible_core.juggler import _stroke, connection, injected, instance, lifecycle
from invisible_core.juggler.connection import EventListeners
from invisible_core.juggler.deadline import Deadline

# The limit only ends a hang: a wait that nothing ends is a failure, never an outcome.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]

CLIENT = pathlib.Path(connection.__file__).parent
CORE = CLIENT.parent
#: The names a wait is called by, beside a thread's `join`, a queue's `get` and a process run to its end (`_is_wait`).
WAITS = {"sleep", "wait", "_wait", "wait_for", "WaitForSingleObject", "result", "acquire", "communicate", "recv", "select",
         "getaddrinfo", "create_connection", "connect", "connect_in_turn", "urlopen", "request", "wait_procs"}
#: `subprocess.<name>` waits for the end of the process.
RUN_TO_THE_END = {"run", "call", "check_call", "check_output"}
#: The methods of `Lifecycle` that give a `Wait`.
LIFECYCLE_WAITS = {"state_wait", "new_navigation_wait"}
#: The modules no session of a browser runs: the tools of the repository and of the release, and what only the tests import.
TOOLS = ("claims.py", "english.py", "hooks.py", "install_job.py", "release.py", "testing/", "way_in.py")
_PENDING = "`PendingReply.wait`, which says it itself"
_LIFECYCLE = "`Wait.result`, which says it itself"
_PROBE = "a connection of a probe of the exit, on the thread of the probe: the call waits for the probe and says it (`_geo`, the joins)"
_EXCHANGE = "the exchange with the proxy: on its own thread, or under `measure_udp_exit`, which says it first"
#: The waits that say nothing themselves, by file and function, with the reason. A wait is added to the core with its saying, not here.
UNSAID = {
    ("juggler/connection.py", "_run"): "the thread of the connection's clock: no call runs on it",
    ("juggler/connection.py", "send_placed"): _PENDING,
    ("juggler/_stroke.py", "finish"): _PENDING,
    ("juggler/injected.py", "add_init_script"): _PENDING,
    ("juggler/injected.py", "remove_init_script"): _PENDING,
    ("process.py", "end"): "`EngineTree._wait`, which says it itself",
    ("juggler/actions.py", "_stroking"): "the clock of a stroke: `Stroke.hold_until` says it before it calls it",
    ("juggler/lifecycle.py", "result"): "takes the condition back after the question, which said its own wait; the reader holds it only to write",
    ("juggler/lifecycle.py", "wait_for_new_navigation"): _LIFECYCLE,
    ("juggler/lifecycle.py", "wait_for_state"): _LIFECYCLE,
    ("juggler/lifecycle.py", "_goto"): _LIFECYCLE,
    ("_cached_asset.py", "ensure_once"): "`Flight.wait`, which says it itself",
    ("_geo.py", "_open_tunnel"): _PROBE,
    ("_geo.py", "_open_through_socks"): _PROBE,
    ("_geo.py", "_connect_with_backup"): _PROBE,
    ("_geo.py", "_connect_to_port_80"): _PROBE,
    ("_geo.py", "_read_head"): _PROBE,
    ("_geo.py", "_bind_refused_the_family"): _PROBE,
    ("_geo.py", "_new_conn"): _PROBE,
    ("_udp_exit.py", "connect_in_turn"): "the connection of the exchange, or of a probe: who waits for it has said it",
    ("_udp_exit.py", "_read"): _EXCHANGE,
    ("_udp_exit.py", "probe_udp_exit"): _EXCHANGE,
    ("_udp_exit.py", "result"): "`UdpVerdict.wait`, which says it itself",
    ("persona_file.py", "_run"): "the thread that watches the persona file: no call runs on it",
    ("pin.py", "_run_installer"): "the installer of a core that does not match, run from the first line of a consumer's import: no session yet",
}


def _called(node: ast.Call) -> str:
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _is(node: ast.AST, value: object) -> bool:
    return isinstance(node, ast.Constant) and node.value is value


def _is_wait(node: ast.Call) -> bool:
    name = _called(node)
    if name == "join":
        # A thread's `join` takes nothing, a `timeout` or a number; a joined string always has an argument that is not a number.
        return (all(k.arg == "timeout" for k in node.keywords)
                and all(isinstance(a, ast.Constant) and isinstance(a.value, (int, float)) for a in node.args))
    if name == "get":
        # A queue's `get` takes nothing, or how long. A dict's names a key, and a context variable is a constant, in capitals.
        return (isinstance(node.func, ast.Attribute) and not node.args
                and all(k.arg in ("block", "timeout") for k in node.keywords)
                and not ast.unparse(node.func.value).split(".")[-1].isupper())
    if name in RUN_TO_THE_END and isinstance(node.func, ast.Attribute) and ast.unparse(node.func.value) == "subprocess":
        return True
    if name == "acquire" and any(k.arg == "blocking" and _is(k.value, False) for k in node.keywords):
        return False
    # `wait(0)` and `WaitForSingleObject(handle, 0)` read what is there and wait for nothing.
    last = node.args[-1] if node.args and name in ("wait", "WaitForSingleObject") else None
    if isinstance(last, ast.Constant) and last.value == 0:
        return False
    return name in WAITS


def _waits_of(source: pathlib.Path):
    """(function, line of the wait, whether it is said), for every wait of a module. Said: an `about_to_wait` of that function stands
    before it, or it is the `sleep` of a `waiting.Sleeps` made in that function, which says it itself, or the `result` of a wait of the
    lifecycle made there (`with ... as wait`), which says it itself when it sleeps (`Wait.result`)."""
    for function in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        calls, sleeps, lifecycle_waits, todo = [], set(), set(), list(function.body)
        while todo:
            node = todo.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue                       # read on its own
            if isinstance(node, ast.Call):
                calls.append(node)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and _called(node.value) == "Sleeps":
                sleeps.update(ast.unparse(target) for target in node.targets)
            if isinstance(node, ast.withitem) and isinstance(node.context_expr, ast.Call) \
                    and _called(node.context_expr) in LIFECYCLE_WAITS and node.optional_vars is not None:
                lifecycle_waits.add(ast.unparse(node.optional_vars))
            todo.extend(ast.iter_child_nodes(node))
        said = [c.lineno for c in calls if _called(c) == "about_to_wait"]
        for call in calls:
            if _is_wait(call):
                receiver = ast.unparse(call.func.value) if isinstance(call.func, ast.Attribute) else None
                slept = _called(call) == "sleep" and receiver in sleeps
                awaited = _called(call) == "result" and receiver in lifecycle_waits
                yield function.name, call.lineno, slept or awaited or any(line < call.lineno for line in said)


def _sources():
    """(name in the core, path) of every source a session can run; `juggler/waiting.py` and `_waits.py` are the saying itself."""
    for source in sorted(CORE.rglob("*.py")):
        name = source.relative_to(CORE).as_posix()
        if not name.startswith(TOOLS) and name not in ("juggler/waiting.py", "_waits.py"):
            yield name, source


def test_every_wait_of_the_core_says_so_before_it_waits():
    silent, exempted = [], set()
    for name, source in _sources():
        for function, line, said in _waits_of(source):
            if said:
                continue
            if (name, function) in UNSAID:
                exempted.add((name, function))
            else:
                silent.append("%s:%d in %s" % (name, line, function))
    assert not silent, "a wait of the core that no consumer hears of: %s" % ", ".join(silent)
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


def test_the_measurement_of_the_exit_of_a_proxy_is_said_before_it_starts(told):
    """A context with a proxy of its own is measured after the engine has made it, with the place of the reply taken."""
    heard_by_then = []

    def measure():
        heard_by_then.append(list(told))
        raise LookupError("measured")

    with pytest.raises(LookupError):
        ExitCache().exit_for({"server": "socks5://127.0.0.1:1080"}, measure)
    assert heard_by_then == [[(False, threading.current_thread())]]


def test_a_verdict_of_the_udp_exit_is_said_before_it_is_waited_for(told):
    verdict = UdpVerdict()
    told.then = lambda: verdict.finish(FINAL_VALUES[0])    # said after the wait, the wait would end by its bound
    assert verdict.wait() == FINAL_VALUES[0]
    assert told == [(False, threading.current_thread())]


def _connection_with_no_pipe() -> connection.Connection:
    """The real class with the state a wait for a reply reads, and no browser behind it."""
    conn = connection.Connection.__new__(connection.Connection)
    conn._lock, conn._callbacks, conn._deadlines, conn.delivered, conn.handler_errors = threading.Lock(), {}, None, 0, []
    conn._gesture = threading.local()
    return conn


def test_a_reply_that_has_not_arrived_is_said_before_it_is_waited_for(told):
    ready, box = threading.Event(), []

    def the_reply_arrives() -> None:
        box.append(({"result": {"n": 1}}, 7))
        ready.set()

    told.then = the_reply_arrives              # said after the wait, the wait would end by its bound
    reply = connection.PendingReply(_connection_with_no_pipe(), "Page.dispatchKeyEvent", 1, ready, box)
    assert reply.wait(None) == ({"n": 1}, 7)
    assert told == [(True, threading.current_thread())]


def test_the_reply_can_be_there_when_the_hook_hears_of_its_wait(told):
    """The reader has its own thread: the reply and its callbacks can come between the look at the reply and the call of the hook.
    What a consumer did for that reply in its callback is then done when the hook runs, and the hook must not undo it."""
    conn = _connection_with_no_pipe()
    the_reader, happened = [], []

    class Looked(threading.Event):
        def is_set(self) -> bool:
            said = super().is_set()
            while the_reader:               # what the reader does right after the look
                the_reader.pop()()
            return said

    ready, box = Looked(), []
    reply = connection.PendingReply(conn, "Page.dispatchKeyEvent", 1, ready, box)
    reply.add_done_callback(lambda _: happened.append("callback"))
    the_reader.append(lambda: conn._settle(1, ready, box, {"result": {}}))
    told.then = lambda: happened.append("hook")
    assert reply.wait(None) == ({}, 0)
    assert happened == ["callback", "hook"] and told == [(True, threading.current_thread())]


def test_a_reply_that_is_already_there_is_no_wait(told):
    ready = threading.Event()
    ready.set()
    reply = connection.PendingReply(_connection_with_no_pipe(), "Page.dispatchKeyEvent", 1, ready, [({"result": {}}, 7)])
    assert reply.wait(None) == ({}, 7)
    assert told == []


def _page_without_a_world() -> injected.InjectedScript:
    script = injected.InjectedScript.__new__(injected.InjectedScript)
    script._contexts_changed = threading.Condition()
    script.contexts, script._gone, script._documents, script._asked = {}, set(), {}, {}
    script._page_gone = False
    # the ask for the world goes out and the test is the engine that makes it
    script.c, script.session = SimpleNamespace(post=lambda *args, **kwargs: None), "S1"
    return script


def test_a_world_the_engine_has_not_made_is_said_before_it_is_waited_for(told):
    script = _page_without_a_world()

    def the_engine_makes_it() -> None:
        with script._contexts_changed:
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


#: The `with` blocks the hook may be called in, by file and context, with the reason. Every other one may hold a lock.
NO_LOCK = {("_pacing.py", "fine_timer()"): "the resolution of the Windows timer, no lock"}


def test_no_hook_is_called_under_a_lock():
    """A consumer that gives up a place delivers messages, and what is delivered may need any lock of the client."""
    held, exempted = set(), set()
    for _, source in _sources():
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if not isinstance(node, (ast.With, ast.AsyncWith)):
                continue
            said = ["%s:%d" % (source.name, call.lineno) for call in ast.walk(node)
                    if isinstance(call, ast.Call) and _called(call) == "about_to_wait"]
            locks = [(source.name, ast.unparse(item.context_expr)) for item in node.items]
            if said and all(lock in NO_LOCK for lock in locks):
                exempted.update(locks)
            else:
                held.update(said)
    assert not held, "the hook of the waits is called inside a `with`: %s" % ", ".join(sorted(held))
    assert exempted == set(NO_LOCK), "an exemption no call needs: %s" % sorted(set(NO_LOCK) - exempted)


# The waits on a lock or a condition of the client, each as the state it needs: (the lock, what ends the wait, the wait, its answer).

class _Counted(threading.Condition):
    """A condition that counts the times it was slept on, and does not sleep: the loop reads the state again, so a wait that should
    not have slept is told by the count and never by the time it takes."""

    def __init__(self) -> None:
        super().__init__()
        self.slept = 0

    def wait(self, timeout=None):
        self.slept += 1
        return True


def _output(exited: bool):
    output = connection.ProcessOutput.__new__(connection.ProcessOutput)
    output._cv, output._ready, output._eof = _Counted(), False, False
    return output, SimpleNamespace(poll=lambda: 0 if exited else None)


def _ready_line():
    output, process = _output(exited=False)
    return output._cv, lambda: setattr(output, "_ready", True), lambda: output.wait_for_ready(process, None), True


def _last_lines_of_a_browser_that_exited():
    output, process = _output(exited=True)
    return output._cv, lambda: setattr(output, "_eof", True), lambda: output.wait_for_ready(process, None), False


def _end_of_the_output():
    output, _ = _output(exited=False)
    return output._cv, lambda: setattr(output, "_eof", True), output.settle, None


def _session_of_a_new_page():
    browser = instance.Browser.__new__(instance.Browser)
    browser._sessions_ready, browser._sessions, browser._detached, browser._conn_gone = _Counted(), {}, set(), False
    return browser._sessions_ready, lambda: browser._sessions.update(T="S"), lambda: browser.session_for("T", None), "S"


def _world_of_a_frame():
    script = _page_without_a_world()
    script._contexts_changed = _Counted()
    return (script._contexts_changed, lambda: script.contexts.update({("frame", "utility"): "context"}),
            lambda: script._world("frame", "utility", Deadline(None)), "context")


class _Navigates(EventListeners):
    def send_placed(self, method, params=None, session=None, timeout=None):
        return {"navigationId": None}, 0


def _page():
    engine = _Navigates()
    page = lifecycle.Lifecycle(engine, "S1")
    engine.dispatch_event("Page.frameAttached", {"frameId": "F1"}, "S1")
    page._cv = _Counted()
    return page, page.frames["F1"]


def _page_ready():
    page, _ = _page()
    return page._cv, lambda: setattr(page, "ready", True), lambda: page.wait_for_page_ready(None), None


def _main_frame():
    page, _ = _page()
    page.main_frame = None
    return page._cv, lambda: setattr(page, "main_frame", "F1"), lambda: page.wait_for_main_frame(None), "F1"


def _navigation_start():
    page, frame = _page()
    return page._cv, lambda: setattr(frame, "navigation", "N1"), lambda: page.wait_for_navigation_start("F1", None, None), "N1"


def _new_navigation():
    page, frame = _page()
    since = lifecycle.NavigationMark(None, 0, 0)
    return (page._cv, lambda: setattr(frame, "navigation", "N1"),
            lambda: page.wait_for_new_navigation("F1", since, None, None), "N1")


def _action_signals():
    page, _ = _page()
    page._link_clicks = 1
    since = lifecycle.NavigationMark(None, 0, 0)
    return page._cv, lambda: setattr(page, "_link_clicks", 0), lambda: page.wait_for_action_signals("F1", since, None), None


def _load_state():
    page, frame = _page()

    def loaded() -> None:
        frame.navigation = "N1"
        frame.states.add("load")

    return page._cv, loaded, lambda: page.wait_for_state("F1", "load", timeout=None), "N1"


def _same_document():
    page, frame = _page()
    return (page._cv, lambda: setattr(frame, "same_document", 1), lambda: page.goto("http://x/#a", timeout=None),
            {"navigationId": None, "landed": None, "url": ""})


class _Replies(EventListeners):
    """A connection whose replies arrive when the test says so."""

    def __init__(self) -> None:
        super().__init__()
        self.ready, self.box = threading.Event(), []

    def send_async(self, method, params=None, session=None):
        return connection.PendingReply(_connection_with_no_pipe(), method, 1, self.ready, self.box)

    def send(self, method, params=None, session=None, timeout=None):
        return self.send_async(method, params, session).wait(timeout)[0]

    def arrives(self) -> None:
        self.box.append(({"result": {}}, 1))
        self.ready.set()


def _init_script_added():
    engine = _Replies()
    script = injected.InjectedScript(engine, "S1")
    return script._scripts_lock, engine.arrives, lambda: script.add_init_script("a"), None


def _init_script_removed():
    engine = _Replies()
    script = injected.InjectedScript(engine, "S1")
    script._init_scripts.append("a")
    return script._scripts_lock, engine.arrives, lambda: script.remove_init_script("a"), None


def _another_thread_changes(lock, change) -> bool:
    """True when a thread that is not the waiting one took `lock`, without waiting for it, and made `change` under it. Without the lock
    the change is made too: a wait that holds it then ends by the state, and the test says why."""
    taken = []

    def run() -> None:
        taken.append(lock.acquire(blocking=False))
        change()
        if taken[0]:
            if isinstance(lock, threading.Condition):
                lock.notify_all()
            lock.release()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join()
    return taken == [True]


@pytest.mark.parametrize("state, for_reply", [
    (_ready_line, False), (_last_lines_of_a_browser_that_exited, False), (_end_of_the_output, False),
    (_session_of_a_new_page, False), (_world_of_a_frame, False), (_page_ready, False), (_main_frame, False),
    (_navigation_start, False), (_new_navigation, False), (_action_signals, False), (_load_state, False),
    (_same_document, False), (_init_script_added, True), (_init_script_removed, True),
], ids=lambda value: value.__name__.strip("_") if callable(value) else "")
def test_the_hook_runs_with_the_lock_free_and_what_changes_meanwhile_is_seen_at_once(told, state, for_reply):
    lock, change, wait, answer = state()
    free = []
    told.then = lambda: free.append(_another_thread_changes(lock, change))
    assert wait() == answer
    assert free == [True], "another thread could not take the lock while the wait was being said"
    assert getattr(lock, "slept", 0) == 0, "the wait slept on a state that had changed while the lock was free"
    assert told == [(for_reply, threading.current_thread())]


# The gate of the values of the persona file (`Browser._values_held`).

def _browser_with_the_gate(gate) -> instance.Browser:
    browser = instance.Browser.__new__(instance.Browser)
    browser.live = None if gate is None else SimpleNamespace(exclusive=gate)
    return browser


class _HeldByAnother:
    """A lock somebody else holds: it is given back when the thread under test waits for it, and `steps` keeps the order."""

    def __init__(self, steps) -> None:
        self.lock, self.steps = threading.Lock(), steps
        self.lock.acquire()

    def acquire(self, blocking=True):
        if not blocking:
            self.steps.append("tried")
            return self.lock.acquire(blocking=False)
        self.steps.append("waited")
        self.lock.release()                      # the other one is done
        return self.lock.acquire()

    def release(self):
        self.lock.release()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()


def test_a_gate_held_by_another_is_said_before_it_is_waited_for(told):
    steps = []
    told.then = lambda: steps.append("said")
    gate = _HeldByAnother(steps)
    with _browser_with_the_gate(gate)._values_held():
        assert gate.lock.locked()
    assert not gate.lock.locked()
    assert steps == ["tried", "said", "waited"] and told == [(False, threading.current_thread())]


def test_a_gate_that_is_free_or_the_threads_own_is_no_wait(told):
    gate = threading.RLock()
    browser = _browser_with_the_gate(gate)
    with browser._values_held():
        with browser._values_held():
            assert not _another_thread_takes(gate)
    assert _another_thread_takes(gate)
    with _browser_with_the_gate(None)._values_held():
        pass
    assert told == []


def _another_thread_takes(lock) -> bool:
    taken = []

    def run() -> None:
        taken.append(lock.acquire(blocking=False))
        if taken[0]:
            lock.release()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join()
    return taken == [True]


def test_the_gate_of_the_values_stays_held_across_the_commands_it_guards(told):
    """The first exception written at `about_to_wait`: the wait of a command sent with the gate held is said with it held, and the
    consumer never asks for the gate in the hook."""
    browser = _browser_with_the_gate(threading.RLock())
    browser.conn = engine = _Replies()
    free = []

    def the_hook() -> None:
        free.append(_another_thread_takes(browser.live.exclusive))
        engine.arrives()

    told.then = the_hook
    with browser._values_held():
        browser.context_send("Browser.setInitScripts", {"browserContextId": "C1", "scripts": []})
    assert free == [False] and told == [(True, threading.current_thread())]


def test_a_call_never_takes_the_gate_of_the_values_without_saying_its_wait():
    """A plain `with` on the gate, or a plain `acquire`, waits for it without a word: the client takes it with `waiting.held`."""
    plain = []
    for source in sorted(CLIENT.glob("*.py")):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.With, ast.AsyncWith)):
                plain += ["%s:%d" % (source.name, node.lineno) for item in node.items
                          if ast.unparse(item.context_expr).endswith(".exclusive")]
            elif isinstance(node, ast.Call) and ast.unparse(node.func).endswith(".exclusive.acquire"):
                plain.append("%s:%d" % (source.name, node.lineno))
    assert not plain, "the gate of the values is waited for without a word: %s" % ", ".join(plain)
