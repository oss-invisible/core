"""The connection to Juggler: the pipe, with no Node in between.

THE CONTRACT, read from `juggler/pipe/nsRemoteDebuggingPipe.cpp` and not
guessed:

  - messages are JSON delimited by a ZERO BYTE, not a newline
    (`ReaderLoop` accumulates until it finds `'\\0'`);
  - on POSIX the descriptors are **hardwired to 3 and 4**: `const int
    readFD = 3; const int writeFD = 4;`. They are not negotiated;
  - on Windows there are NO descriptors: they are HANDLEs read from the
    environment, `GetEnvironmentVariableA("PW_PIPE_READ", ...)` plus
    `atoi`, so the value must be passed in DECIMAL and the handle must be
    made inheritable;
  - the names are from the BROWSER's point of view: its `PW_PIPE_READ` is
    what IT reads from, i.e. where WE write.

⛔ And the flag `-juggler-pipe` must appear on the command line, or on
Windows the handles never get armed at all and the pipe breaks at the
launcher -> parent transition.

⛔ THE READINESS SIGNAL DOES NOT TRAVEL OVER THE PIPE. The browser prints
`Juggler listening to the pipe` on stdout, and that line comes out of a
`dump()` that a `MOZILLA_OFFICIAL` build disables: a disabled `dump()`
RETURNS SUCCESSFULLY without writing. The fix lives in the Firefox source
(`30-upstream-playwright-patches.md`), not here. Anyone reading a long
timeout at launch should look there first.

State: first piece. Opens the connection, sends commands, receives
responses and events. Not yet a client: no lifecycle, no frames, no
actionability.
"""
from __future__ import annotations

import contextlib
import errno
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import weakref
from typing import Any, Callable, Dict, Optional, Tuple

from .. import _engine_env, _linux_deps, environment, tracking
from .._proxy import ProxyEndpoint, clean_cause, without_credentials
from .._offloop import off_the_loop
from .. import process as _process_module
from ..process import TOKEN_VAR, TREE_REFRESH, EngineTree, Reaper, SessionToken, register_tree
from . import _profile, waiting
from .deadline import Deadline

NUL = b"\x00"
_READY = "Juggler listening to the pipe"


class ProtocolError(RuntimeError):
    """The browser refused a command. Carries its message, not ours.

    ⛔ `checkScheme` is CLOSED WORLD: an undeclared field is not ignored,
    it is rejected, and it happens at RUNTIME. The browser's message is
    the only thing that says which field.
    """


class ReplyTimeout(ProtocolError, TimeoutError):
    """The browser did not answer a command within the bound it was sent with.

    A ProtocolError still, so whoever catches the wider class keeps catching
    it, and a TimeoutError, because that is what it is: the absence of an
    answer, where a refusal is the engine's answer. Until 41.35.0 both came
    out as ProtocolError, and the three clients' launch reported a proxy
    command that had not been answered in its fixed 10 s as "the engine
    refused the proxy" (firefox-41 gate, Linux, under load).
    """


class Interrupted(Exception):
    """A wait ended by an event its session was told to end waits on
    (`Connection.end_waits_when`): a call that was still waiting for its
    reply, or a lifecycle wait that began before the event arrived.

    Not a ProtocolError: the browser refused nothing, and the command may
    still be running in the page. It is how Marionette ends a command when a
    dialog opens (`MarionetteCommandsParent.sendQuery` races every content
    query against `#deferredDialogOpened`), which invisible_selenium asks
    for; the reply that comes after is dropped like any reply nobody waits
    for. `method` and `params` are the event that ended the wait.

    Not the `Interrupted` that 39.34.0 removed: that one was the polled
    `abort` of the landing question after a click ([B230]), which the engine
    now answers inside the dispatch."""

    def __init__(self, method: str, params: dict) -> None:
        super().__init__("%s ended the wait" % method)
        self.method = method
        self.params = params


class TargetClosedError(Exception):
    """The thing a call was aimed at is gone: a disposed object, or the
    browser itself, whose pipe has closed.

    ⛔ THE CLASS NAME IS THE CONTRACT, not decoration. `reply_error` puts
    `type(failure).__name__` in the error payload, and `_helper.parse_error`
    turns that exact string into the fork's `TargetClosedError` on the client
    - which is the ONLY thing `_page.py`'s `close()` swallows:

        except Exception as e:
            if is_target_closed_error(e): return

    Anything else propagates. So closing a page whose context was closed first
    - `context.close()` cascades, then a fixture teardown calls `page.close()`,
    which is an ordinary shape and not a misuse - raised a hard error here on
    2026-08-28, the day closed pages started being disposed at all.

    ⛔ AND IT LIVES HERE, ONE LAYER DOWN FROM WHERE IT WAS BORN, BECAUSE A
    CLOSED PIPE IS A CLOSED TARGET TOO. Until 0.15.0 the dispatcher raised
    this for a disposed guid, while the connection answered a pipe that had
    closed with a nameless error - `the pipe closed`, `the pipe is closed` -
    which `parse_error` turned into the fork's plain `Error`. The same fact,
    the browser is gone, reached a caller as two different classes, and the
    caller that had to tell "the page refused" from "the browser died" (the
    AIHawk server's retry) was reduced to matching the sentences. Measured
    2026-09-14. One class, raised by both layers, and exported from the
    public API so a caller can catch the TYPE.
    """


class ProcessOutput:
    """The browser's stdout and stderr, read for the WHOLE life of the process
    by ONE reader, keeping the last lines.

    ⛔ WHY IT EXISTS, measured on 2026-09-25 ([B229]). The two streams go into
    one pipe, and it used to be read only until the readiness line and never
    again. A pipe has a fixed buffer - the Windows default, since it is created
    with size 0 - so once Firefox had written a buffer's worth after startup,
    its next write BLOCKED, and so did whichever of its threads was writing.
    Forced with `devtools.console.stdout.content`: a page logging 2 KB still
    answered, one logging 8 KB never answered again, with 5085 bytes sitting
    unread in the pipe. The browser stayed alive and silent, with no error
    anywhere. Ordinary browsing on Windows writes little (76 bytes over ten
    real sites), which is why it went unseen: it is a clock that runs out in
    long sessions, on Linux where GTK and fontconfig talk, or with any log on.

    ⛔ ONE READER, NOT A SECOND ONE ADDED AFTER THE FIRST. Readiness is a
    question asked of this object (`wait_for_ready`), not a loop of its own on
    the same stream: two readers of one pipe split its lines between them.

    The kept lines are the only account of why a browser stopped. They were
    already what a failed STARTUP printed; now the same lines are there when
    the pipe closes in the middle of a session (`Connection.send`).
    """

    KEEP = 200

    def __init__(self, stream) -> None:
        import collections
        self._stream = stream
        self._lines = collections.deque(maxlen=self.KEEP)
        self._cv = threading.Condition()
        self._ready = False
        self._eof = False
        self._thread = threading.Thread(target=self._pump, daemon=True,
                                        name="browser-output")
        self._thread.start()

    def _pump(self) -> None:
        try:
            for raw in iter(self._stream.readline, b""):
                # ⛔ NO CREDENTIAL IS KEPT: the engine dumps the params of a command it refuses, proxy password included,
                # and these lines go into every message about a browser that stopped.
                text = without_credentials(raw.decode("utf-8", "replace").rstrip("\r\n"))
                with self._cv:
                    if text.strip():
                        self._lines.append(text)
                    if _READY in text:
                        self._ready = True
                    self._cv.notify_all()
        except (OSError, ValueError):
            pass
        finally:
            # ⛔ THE STREAM IS CLOSED BY THE THREAD THAT READS IT, once it has stopped reading: nobody else owns it (it was
            # left open, one pipe per launch), and on Windows a close from another thread waits for the read in flight.
            # Before `_eof`, so whoever waited for the end of the output finds the pipe released.
            try:
                self._stream.close()
            except OSError:
                pass
            with self._cv:
                self._eof = True
                self._cv.notify_all()

    def wait_for_ready(self, process, timeout: Optional[float]) -> bool:
        """True when the readiness line arrived within `timeout`. False when it
        did not, or when the process exited first - in which case whatever it
        managed to print is drained before answering, because the last line
        before an exit is usually the one that says why.

        `timeout=None` waits without a bound of its own: the line arrives, or
        the process exits. It is what a caller's "no limit" (Playwright's
        `launch(timeout=0)`) asks for."""
        deadline = Deadline(timeout)
        sleeping = waiting.Sleeps(self._cv)
        with self._cv:
            while not self._ready and not self._eof:
                if process.poll() is not None:
                    self._drain_locked()
                    break
                if deadline.passed():
                    break
                sleeping.sleep(deadline.slice(0.05))
            return self._ready

    #: How long the browser's last lines are waited for once it has gone.
    DRAIN = 1.0

    def _drain_locked(self) -> None:
        drain = time.monotonic() + self.DRAIN
        sleeping = waiting.Sleeps(self._cv)
        while not self._eof and time.monotonic() < drain:
            sleeping.sleep(0.05)

    def settle(self) -> None:
        """Wait, up to `DRAIN`, for the browser's output to end.

        ⛔ THE BROWSER'S LAST LINE TRAVELS ON ANOTHER PIPE. A browser that
        refuses and exits prints the reason on its output and closes both
        pipes at once, and nothing orders the two readers: the connection's
        reader can wake a waiting command before this one has read the line
        that says why. Reading the tail at that moment answers "the pipe
        closed" with the reason still in flight (a5, 2026-10-21: an
        undeclared pref refused during `Browser.newPage`)."""
        with self._cv:
            self._drain_locked()

    def tail(self, n: int = 15) -> list:
        with self._cv:
            return list(self._lines)[-n:]


class DeadlineClock:
    """ONE long-lived thread that calls each registered function when its deadline comes, for everything a connection has to do LATER.

    ⛔ WHY IT IS ONE THREAD STARTED ONCE, AND NOT A `threading.Timer` PER NEED. A listener runs on the connection's reader thread, and
    `Thread.start` does not return until the new thread is running (`self._started.wait()`): on Windows under load that wait is
    milliseconds, measured as 75% of the reader's delay, and each millisecond the reader is late moves the quiet that `networkidle` is
    measured from (7 misses in 400 with four browsers at once; none in 400 when the start did not wait). The rule is that no thread is
    started on the reader: the thread that serves the deadlines is made and started in `Connection.__init__`, BEFORE the reader thread
    exists, so a listener on the reader can build a page (`Lifecycle`) at any time and only writes a deadline and wakes it.

    A deadline belongs to a key (the lifecycle that asked): setting it again moves it, `cancel` takes it away. The function is called
    OUTSIDE this lock, on this thread, one at a time, in the order of the deadlines; one that raises does not stop the others.
    """

    def __init__(self) -> None:
        self._cv = threading.Condition()
        self._due: dict = {}
        self._stopped = False
        self._thread = threading.Thread(target=self._run, daemon=True, name="juggler-deadlines")
        self._thread.start()

    def set(self, key: Any, delay: float, fn: Callable[[], None]) -> None:
        """Call `fn()` in `delay` seconds, in place of what `key` had pending."""
        with self._cv:
            if self._stopped:
                return
            self._due[key] = (time.monotonic() + delay, fn)
            self._cv.notify()

    def cancel(self, key: Any) -> None:
        with self._cv:
            self._due.pop(key, None)

    def stop(self) -> None:
        """No deadline is called from now on and the thread ends."""
        with self._cv:
            self._stopped = True
            self._due.clear()
            self._cv.notify()

    def join(self, timeout: Optional[float] = None) -> None:
        """Wait for the thread to end after `stop` (never from the thread itself: a deadline that closes its connection)."""
        if threading.current_thread() is not self._thread:
            waiting.about_to_wait(False)
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        while True:
            with self._cv:
                while True:
                    if self._stopped:
                        return
                    if not self._due:
                        self._cv.wait()
                        continue
                    key = min(self._due, key=lambda k: self._due[k][0])
                    when, fn = self._due[key]
                    left = when - time.monotonic()
                    if left > 0:
                        self._cv.wait(left)
                        continue
                    del self._due[key]
                    break
            try:
                fn()
            except Exception:
                pass


class _Answered:
    """What `on_done` gets from a stand-in connection, whose `send` has already answered: a `PendingReply` whose reply is in."""

    def __init__(self, result: Any, place: int) -> None:
        self._reply = result, place

    def outcome(self) -> tuple:
        return self._reply


class EventListeners:
    """Who is subscribed to a connection's events, and how one is delivered.

    ⛔ ONE IMPLEMENTATION, USED BY THE REAL CONNECTION AND BY THE FAKES. The
    tests stand a stub connection in front of `Lifecycle` and `InjectedScript`,
    and if that stub carried its own idea of what subscribing means, the tests
    would be measuring the stub. Inheriting it is what makes a green test say
    something about the code that ships.
    """

    def __init__(self) -> None:
        #: The subscribers, in the order they registered.
        #:
        #: ⛔ A LIST, BECAUSE THE CHAIN OF CLOSURES IT REPLACES WAS RECURSIVE
        #: AND UNBOUNDED. Every subscriber used to capture the previous
        #: `on_event` and install itself, so delivering one event called the
        #: whole chain nested: the Python stack depth WAS the number of
        #: subscribers. Nothing ever unsubscribed either, and a page registers
        #: three (Lifecycle, InjectedScript, PageDispatcher), so the chain grew
        #: by 3 per page for the life of the browser. Measured 2026-08-28: page
        #: 0 sat at 4 links, page 325 at 979, and just past there the default
        #: recursion limit of 1000 was crossed and EVERY event began raising
        #: RecursionError. The read loop correctly refuses to die on a raising
        #: handler, so the failure was silent: commands still got their
        #: replies, `Browser.attachedToTarget` was never recorded, and
        #: `new_page` timed out after 20s waiting for a session, forever after.
        #: Playwright's own suite hit it at 63% and every one of the ~150 tests
        #: past that point failed identically.
        self._listeners: list = []
        #: Those that hear each event after all of the above have (`add_listener(last=True)`).
        self._last_listeners: list = []
        self._listeners_lock = threading.Lock()
        #: Every exception a listener raised, as "method: message". Bounded at
        #: 32 so a handler that raises on every event cannot eat memory.
        #: ⛔ READ THIS IN A TEST. An empty event list plus an empty
        #: `handler_errors` means the browser sent nothing; an empty event list
        #: with entries HERE means your handler is broken, and those are two
        #: completely different bugs that used to look identical.
        self.handler_errors: list = []
        #: How many events have been dispatched, so the one being delivered
        #: is number `delivered`. A command's reply has a place in the same
        #: stream (`send_placed`), and that place is what tells an event the
        #: browser sent after handling the command from one it sent before.
        self.delivered = 0
        #: Who is told when the connection ends (`add_close_listener`), and
        #: whether it has. ⛔ A WAIT ON AN EVENT HAS NO REPLY FOR A CLOSED
        #: PIPE TO ANSWER: a session attaching, a main frame, a load state.
        #: With a limit of its own such a wait ended late; with none - the
        #: clients wait as long as the library they stand in for does - it
        #: would outlive the browser. So the end is told to it, like a reply.
        self._close_listeners: list = []
        self.gone = False
        #: session -> which of its events end its waits (`end_waits_when`)
        self._ends_waits: dict = {}
        self._deadlines: Optional[DeadlineClock] = None
        self._deadlines_lock = threading.Lock()

    def deadlines(self) -> DeadlineClock:
        """The connection's ONE thread of deadlines (`DeadlineClock`).

        ⛔ A `Connection` has it BEFORE its reader exists (`Connection.__init__` calls `start_deadlines`), so a `Lifecycle` built by a
        listener ON the reader (the wrapper and the client build the page inside `Browser.attachedToTarget`, so that its listeners exist
        before the session's next event is delivered) only uses it: nothing is created and nothing is started on the reader. A stand-in
        connection (no reader, never closed) makes it here, on its first page, and the clock ends when the connection is collected."""
        clock = self._deadlines
        if clock is None:
            clock = self.start_deadlines()
        return clock

    def start_deadlines(self) -> DeadlineClock:
        """Make and start the clock once (under a lock, so two callers share it). Ends with `announce_closed` or the collection."""
        with self._deadlines_lock:
            if self._deadlines is None:
                clock = DeadlineClock()
                weakref.finalize(self, clock.stop)
                self._deadlines = clock
            return self._deadlines

    def end_waits_when(self, session: str,
                       predicate: Optional[Callable[[str, dict], bool]]) -> None:
        """From now on, an event of `session` for which `predicate(method,
        params)` is true ends every wait of that session that is still on:
        the calls waiting for their reply (`Connection`), and the lifecycle's
        waits that began before the event (`Lifecycle`). Each raises
        `Interrupted`. None takes the rule away.

        ⛔ ONE RULE PER SESSION, KEPT HERE AND ASKED BY BOTH. The calls and
        the lifecycle end on the same events because they read the same
        predicate, not two copies of it; and it is kept with the event
        delivery, which the test fakes share, so a fake answers it as the
        connection does."""
        with self._listeners_lock:
            if predicate is None:
                self._ends_waits.pop(session, None)
            else:
                self._ends_waits[session] = predicate

    def ends_waits(self, session: Optional[str], method: str,
                   params: dict) -> bool:
        """Does this event end the waits of its session (`end_waits_when`)?"""
        predicate = self._ends_waits.get(session) if session else None
        return bool(predicate and predicate(method, params))

    def add_close_listener(self, fn) -> None:
        """Call `fn()` once, when the connection ends. Registered after the
        end, it is called at once: a waiter that subscribes late must not
        wait for news that has already gone by."""
        with self._listeners_lock:
            if fn not in self._close_listeners:
                self._close_listeners.append(fn)
            told = self.gone
        if told:
            fn()

    def remove_close_listener(self, fn) -> None:
        with self._listeners_lock:
            try:
                self._close_listeners.remove(fn)
            except ValueError:
                pass

    def announce_closed(self) -> None:
        """Tell every close listener that the connection has ended, once, each
        one isolated from the others' failures as events are."""
        with self._listeners_lock:
            if self.gone:
                return
            self.gone = True
            listeners = list(self._close_listeners)
            clock = self._deadlines
        if clock is not None:
            clock.stop()
        for fn in listeners:
            try:
                fn()
            except Exception as failure:
                if len(self.handler_errors) < 32:
                    self.handler_errors.append("closed: %s" % failure)

    def send_placed(self, method: str, params: Optional[dict] = None,
                    session: Optional[str] = None,
                    timeout: Optional[float] = 30.0, on_done: Optional[Callable] = None) -> tuple:
        """`send`, and the number of events dispatched before its reply.

        The connection reads both from one stream and knows the reply's place
        exactly (`Connection.send_placed`). A stand-in that has only `send`
        answers with what it has dispatched when `send` returns: its events
        sent from inside `send` count as before the reply."""
        result = self.send(method, params, session=session, timeout=timeout)
        if on_done is not None:
            on_done(_Answered(result, self.delivered))
        return result, self.delivered

    def startup_post(self, method: str, params: Optional[dict] = None,
                     on_done: Optional[Callable[[Any], None]] = None) -> Callable[[], Any]:
        """`Connection.startup_post` for a stand-in, whose `startup_send` has the answer at once."""
        result = self.startup_send(method, params)
        if on_done is not None:
            on_done(_Answered(result, self.delivered))
        return lambda: result

    def add_listener(self, fn, *, last: bool = False) -> None:
        """Subscribe to every event. Registering twice is a no-op, not two
        deliveries: a handler called twice for one event announces a frame
        twice, and that reads as the browser having sent it twice.

        `last=True`: `fn` hears each event once every subscriber without it has, whenever they registered. It is for whoever judges
        what the event has CHANGED, after all of them have said it upward (`Lifecycle._heard_by_all`)."""
        with self._listeners_lock:
            into = self._last_listeners if last else self._listeners
            if fn not in into:
                into.append(fn)

    def remove_listener(self, fn) -> None:
        """Unsubscribe. ⛔ CALLING THIS IS NOT OPTIONAL HOUSEKEEPING: it is
        the half of the fix that keeps the list from growing without bound,
        and a subscriber that forgets it leaks for the life of the browser -
        which is the defect this registry exists to close, reintroduced."""
        with self._listeners_lock:
            for held in (self._listeners, self._last_listeners):
                try:
                    held.remove(fn)
                except ValueError:
                    pass

    def dispatch_event(self, method: str, params: dict,
                       session: Optional[str]) -> None:
        """Deliver one event to every subscriber, iteratively.

        ⛔ ONE LISTENER'S FAILURE MUST NOT COST THE OTHERS THEIR EVENT. In the
        chain this replaces, a subscriber that raised took every subscriber
        BELOW it down with the same event, because the delivery to the rest
        was the last statement of the one that raised. Here each call is
        isolated: the failure is recorded and the loop carries on.
        """
        self.delivered += 1
        for held in (self._listeners, self._last_listeners):
            with self._listeners_lock:
                subscribers = list(held)
            for fn in subscribers:
                try:
                    fn(method, params, session)
                except Exception as failure:
                    if len(self.handler_errors) < 32:
                        self.handler_errors.append("%s: %s" % (method, failure))


#: `sys.platform == "win32"`, a name of its own so that a test can stand on either side.
_IS_WINDOWS = sys.platform == "win32"
#: The longest profile folder, in UTF-16 units of its full path, that Firefox on Windows starts with. With one more
#: it exits with code 1 about two seconds in and prints nothing that says why. Measured on 2026-12-23, halving the
#: length until both sides held 3 times out of 3: retail Firefox 159.0 and this engine (firefox-77) give the same
#: number on Windows builds 20348 and 26100, headed, with ASCII paths (oss-invisible/playwright run 51393131038).
_WINDOWS_PROFILE_PATH_LIMIT = 208
#: How long a write that failed with EINVAL on Windows waits for the proof that the engine is gone (seconds).
_GONE_WAIT = 1.0
#: The most the error of a closed pipe waits for the browser's exit, to name its exit code (seconds). The wait ends with the
#: process; past this the message says what is known without the code.
_EXIT_CODE_WAIT = 1.0


def _is_a_closed_pipe(exc: OSError) -> bool:
    """A write that failed because the other end of the pipe is closed: EPIPE (`BrokenPipeError`) everywhere. On Windows also
    ERROR_BROKEN_PIPE (109) and ERROR_NO_DATA (232), the two codes a pipe says it by. Off Windows also ECONNRESET: the command pipe
    is a socket pair there (`_spawn_posix`), and a peer that left with data unread answers the next write with it. NOT EINVAL: on
    Windows a pipe whose reader is gone can also come out as EINVAL, but so does a descriptor that is not valid or a count out of
    range, and a bare errno cannot tell them apart (`Connection._engine_is_gone` can)."""
    if isinstance(exc, BrokenPipeError) or exc.errno == errno.EPIPE:
        return True
    if _IS_WINDOWS:
        return getattr(exc, "winerror", None) in (109, 232)
    return exc.errno == errno.ECONNRESET


#: Seconds `launch` waits for an engine that did not answer its first command to leave once its pipe is closed, before ending it:
#: it never finished starting, so it is not a browser that is exiting (`process.BROWSER_EXIT_LIMIT` is for those).
STARTUP_CLOSE_WAIT = 5.0

#: What a command of a page that is gone raises: the words Playwright's own client uses, on every client of this core.
TARGET_GONE = "Target page, context or browser has been closed"


def _no_response(method: str, timeout: float) -> "ReplyTimeout":
    return ReplyTimeout(
        "%s: no response in %.0fs. If this is the FIRST command, "
        "look at the readiness signal before the pipe."
        % (method, timeout))


class PendingReply:
    """The reply of a command already written (`Connection.send_async`), waited on whenever the caller chooses."""

    __slots__ = ("_connection", "method", "_msg_id", "_ready", "_box")

    def __init__(self, connection: "Connection", method: str, msg_id: int, ready: threading.Event, box: list) -> None:
        self._connection = connection
        self.method = method
        self._msg_id = msg_id
        self._ready = ready
        self._box = box

    def done(self) -> bool:
        """Whether the reply, or what ends the wait for it, is in: `wait(0)` then answers without waiting."""
        return self._ready.is_set()

    def closed(self) -> bool:
        """Whether the wait ended because the pipe closed. `wait` then builds its error with the browser's last lines, which can
        take `ProcessOutput.DRAIN` and `_EXIT_CODE_WAIT`: a caller that must not wait (an event loop) calls it from a thread
        of its own."""
        return self._ready.is_set() and "closed" in self._box[0][0]

    def add_done_callback(self, fn: Callable[["PendingReply"], None], timeout: Optional[float] = None) -> None:
        """Call ``fn(self)`` once, when the wait for this reply ends: the reply, an engine error, an interruption, a page that
        left, a closed pipe, or ``timeout`` seconds without any of them. ``fn`` then reads the outcome with ``wait(0)``, which
        raises what `send` raises.

        ⛔ ``fn`` RUNS ON THE READER THREAD, in the order the replies came: the one place where that order exists (a thread per
        caller woken by an Event loses it). That order holds for the callbacks in place when the reply is read, so a caller that
        needs it passes ``fn`` to `send_async` (``on_done``), not here. So it must never block, and never call `send` (the reader would wait for itself):
        hand the news to the thread or loop that wants it (`loop.call_soon_threadsafe`). What it raises is recorded in
        `handler_errors` and stops neither the reader nor the other callbacks. A timeout calls it from the connection's clock
        (`DeadlineClock`), and a callback added after the wait ended is called at once, on the caller's thread."""
        conn = self._connection
        with conn._lock:
            # ⛔ THE EVENT, NOT `_pending`: the reader takes the entry out before it settles it, and `_settle` sets the event and
            # takes the callbacks in one hold of this lock, so each callback is called once, by it or here
            waiting = not self._ready.is_set()
            if waiting:
                conn._callbacks.setdefault(self._msg_id, []).append((fn, self))
        if not waiting:
            conn._call_back(fn, self)
        elif timeout is not None:
            conn.deadlines().set(("reply", self._msg_id), timeout, lambda: conn._expire(self._msg_id, timeout))

    def wait(self, timeout: Optional[float] = 30.0) -> tuple:
        """The result and the place of the reply (see `Connection.send_placed`), raising what `send` raises.

        ``timeout=None`` waits without a bound of its own: it still ends, because a closed pipe wakes every waiter at once with
        TargetClosedError."""
        self._connection._cut_the_gesture(self._msg_id)
        ready = self._ready
        if not ready.is_set():
            waiting.about_to_wait(True)
        if not ready.wait(timeout):
            self._connection._expire(self._msg_id, timeout)
            raise _no_response(self.method, timeout)
        return self.outcome()

    def outcome(self) -> tuple:
        """What `wait` gives, or raises, for a reply that is in. It never waits, so a callback of the reader may call it (``on_done``):
        of a reply that is not in, it raises IndexError."""
        conn, method = self._connection, self.method
        response, place = self._box[0]
        if "timeout" in response:
            raise _no_response(method, response["timeout"])
        if "closed" in response:
            raise conn._closed_error(method)
        if "gone" in response:
            raise TargetClosedError(TARGET_GONE)
        if "interrupted" in response:
            raise Interrupted(*response["interrupted"])
        if "error" in response:
            e = response["error"]
            # The engine quotes the params of a command it refuses, and the params of the proxy commands hold its password.
            raise ProtocolError("%s: %s" % (method, without_credentials(str(e.get("message", e)))))
        return response.get("result"), place


class Connection(EventListeners):
    """A pipe to an already-launched Firefox."""

    def __init__(self, to_browser, from_browser, process=None):
        super().__init__()
        # ⛔ EACH END HAS ONE OWNER, AND IS RELEASED ONCE. These are fd
        # NUMBERS, and the process hands a released number to the next pipe it
        # opens - another browser's, when one process drives several. Through
        # 47.39.0 `close` closed both numbers on every call, and the Playwright
        # driver calls it twice (`Browser.close` and the server's shutdown
        # hook), so the second call closed another Firefox's pipe and its
        # launch died with EISDIR. The write end belongs to `_write_lock`:
        # `close` releases it there and sets it to -1, and `_write` refuses a
        # -1. The read end belongs to the reader thread, the only one that
        # reads it: it releases it when the pipe ends, which is what closing
        # the write end makes the browser do.
        self._to_browser = to_browser      # where WE write
        self._from_browser = from_browser  # where WE read
        self._process = process
        self._next_id = 0
        #: msg id -> (woken when the reply is in, the reply's box, session)
        self._pending: dict[int, tuple] = {}
        #: session -> (how many events ended its waits, the last one's method, its params), under `_lock` as `_pending` is
        self._endings: dict = {}
        #: `gesture`: `of` is (session, its count of endings as the gesture began) on a thread that is inside one
        self._gesture = threading.local()
        #: msg id -> [(fn, its PendingReply)] of `PendingReply.add_done_callback`, under `_lock` as `_pending` is
        self._callbacks: dict[int, list] = {}
        #: the sessions of the targets the browser has detached: nothing sent there is ever answered
        self._ended_sessions: set = set()
        self._lock = threading.Lock()
        # ⛔ ONE WRITER AT A TIME ON THE PIPE. `send` used to write outside
        # `_lock`, which was fine while every command came from one thread.
        # The screencast acknowledges frames from the READER thread (see
        # `post`) while the caller's thread is dispatching input, and two
        # `os.write` calls interleaving on one pipe splice two JSON messages
        # into one unparseable line - a failure that shows up as the browser
        # ignoring a command, not as an error here.
        self._write_lock = threading.Lock()
        self._closed = False
        #: What follows the browser's exit (`close`): the launch's `process.Reaper`, or None before the close, and for
        #: a connection that has no process of its own.
        self.reaper: Optional[Reaper] = None
        self._close_lock = threading.Lock()
        self._error: Optional[BaseException] = None
        #: The browser's own output, when this connection launched it. Read
        #: here only to say why the pipe closed.
        self.output: Optional[ProcessOutput] = None
        #: Whether the browser printed its readiness line, from `launch`.
        self.ready_seen = True
        #: The launch's deadline, from `launch`; no limit for a connection
        #: that `launch` did not make. Read by `startup_send`.
        self._startup = Deadline(None)
        # ⛔ THE CLOCK BEFORE THE READER: no thread is ever started on the reader (see `DeadlineClock`), and a page may be built on it.
        self.start_deadlines()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    # ── reading ─────────────────────────────────────────────────────────────
    def _read_loop(self) -> None:
        # What has been read of the message whose NUL has not come, joined once, when it does.
        pieces: list = []
        try:
            while not self._closed:
                chunk = os.read(self._from_browser, 65536)
                if not chunk:
                    break
                # One split per read: cutting one message at a time from the front copied all the rest again for each.
                messages = chunk.split(NUL)
                pieces.append(messages[0])
                if len(messages) == 1:
                    continue
                messages[0] = b"".join(pieces)
                pieces = [messages.pop()]
                for raw in messages:
                    if raw:
                        self._deliver(raw)
        except OSError as e:
            with self._lock:
                self._error = e
        finally:
            self._closed = True
            # ⛔ Whoever is waiting must be WOKEN UP, not left to the
            # timeout: a closed pipe is information, and delivering it
            # thirty seconds later as "no response" hides what happened.
            with self._lock:
                pending = list(self._pending.items())
                self._pending.clear()
            for msg_id, (ready, box, _) in pending:
                # A mark, not a message: `send_placed` raises the closed-target
                # class with the same `_closed_error` as a call made after the
                # close, so the command in flight names why too. Building the
                # sentence here, on this thread, would read the browser's
                # output before it has arrived (`ProcessOutput.settle`), and
                # would be a second place that knows what a closed pipe says.
                self._settle(msg_id, ready, box, {"closed": True})
            # And the waits on an event, which no reply would ever wake.
            self.announce_closed()
            # The read end is this thread's alone (see `__init__`).
            fd, self._from_browser = self._from_browser, -1
            os.close(fd)

    def _deliver(self, raw: bytes) -> None:
        try:
            msg = json.loads(raw.decode("utf-8"))
        except Exception:
            return
        msg_id = msg.get("id")
        if msg_id is None:
            method = msg.get("method")
            if method:
                # ⛔ The `sessionId` must be delivered together with the
                # event. Without it, the events of TWO pages open at the
                # same time are indistinguishable, and whoever is
                # waiting for a `load` gets the other tab's. It is not a
                # rare case: it is what happens on the second
                # `new_page()`.
                # ⛔ SWALLOWING A HANDLER'S FAILURE IS RIGHT, LOSING IT IS
                # NOT. `dispatch_event` isolates each subscriber and records
                # what it raised in `handler_errors`, because a handler that
                # raises must not kill the read loop - one bad callback would
                # take the whole connection down - while a bare `pass` makes
                # the failure INVISIBLE. That is not a theory twice over:
                # `test_python_talks_to_juggler_without_node` installed a
                # two-argument lambda where this call passes three, so every
                # delivery raised TypeError and the event list stayed empty;
                # and the recursion the listener registry replaced was found
                # only by running Playwright's suite, because it too landed
                # here and was recorded into a list nobody read.
                params = msg.get("params") or {}
                session = msg.get("sessionId")
                self.dispatch_event(method, params, session)
                # AFTER the subscribers: whoever is woken finds the event
                # already recorded by its client (the dialog to answer).
                if self.ends_waits(session, method, params):
                    with self._lock:
                        self._endings[session] = (self._endings.get(session, (0,))[0] + 1, method, params)
                        ended = [(k, v) for k, v in self._pending.items()
                                 if v[2] == session]
                        for k, _ in ended:
                            del self._pending[k]
                    for msg_id, (ready, box, _) in ended:
                        self._settle(msg_id, ready, box, {"interrupted": [method, params]})
                if method == "Browser.detachedFromTarget":
                    self._end_session(params.get("sessionId"))
            return
        with self._lock:
            entry = self._pending.pop(msg_id, None)
        if entry is not None:
            ready, box, _ = entry
            # Its place in the stream, read HERE, on the reader thread, before
            # the next message is delivered (`send_placed`).
            self._settle(msg_id, ready, box, msg)

    @contextlib.contextmanager
    def gesture(self, session: Optional[str]):
        """One gesture of a client, on this thread: once an event has ended the waits of `session` (`end_waits_when`) after the
        gesture began, a wait for a reply of that session inside it ends with `Interrupted`, the command written before the event
        or after it. A gesture inside a gesture is the outer one; with no rule for the session nothing changes."""
        if session not in self._ends_waits or getattr(self._gesture, "of", None) is not None:
            yield
            return
        self._gesture.of = (session, self.endings(session)[0])
        try:
            yield
        finally:
            self._gesture.of = None

    def _cut_the_gesture(self, msg_id: int) -> None:
        """Before a wait: end it as the read loop would have, if this thread's gesture was cut before the command was written."""
        of = getattr(self._gesture, "of", None)
        if of is None:
            return
        with self._lock:
            count, method, params = self._endings.get(of[0], (0, None, None))
            entry = self._pending.get(msg_id)
            if count == of[1] or entry is None or entry[2] != of[0]:
                return
            del self._pending[msg_id]
        self._settle(msg_id, entry[0], entry[1], {"interrupted": [method, params]})

    def endings(self, session: Optional[str]) -> tuple:
        """How many events have ended the waits of `session` (`end_waits_when`), and the last one's method and params.

        The read loop ends what is waiting when it reads such an event. What a running gesture writes AFTER it was not waiting
        then, and nobody answers it while a dialog is up: its owner (`_stroke.Stroke`) takes the count as it starts and looks
        again before it waits."""
        with self._lock:
            return self._endings.get(session, (0, None, None))

    def _settle(self, msg_id: int, ready: threading.Event, box: list, response: dict) -> None:
        """End the wait for `msg_id`, whose entry the caller has taken out of `_pending`: wake the thread in `wait` and call
        the callbacks, in that order."""
        box.append((response, self.delivered))
        with self._lock:
            ready.set()
            callbacks = self._callbacks.pop(msg_id, None)
        if callbacks:
            if self._deadlines is not None:
                self._deadlines.cancel(("reply", msg_id))
            for fn, reply in callbacks:
                self._call_back(fn, reply)

    def _call_back(self, fn, reply: "PendingReply") -> None:
        try:
            fn(reply)
        except BaseException as failure:  # noqa: BLE001 - the reader outlives a caller's callback
            if len(self.handler_errors) < 32:
                self.handler_errors.append("reply of %s: %s" % (reply.method, failure))

    def _expire(self, msg_id: int, timeout: float) -> None:
        """The bound of a wait for `msg_id` has passed: whoever takes the entry out of `_pending` ends the wait."""
        with self._lock:
            entry = self._pending.pop(msg_id, None)
        if entry is not None:
            ready, box, _ = entry
            self._settle(msg_id, ready, box, {"timeout": timeout})

    def _end_session(self, session: Optional[str]) -> None:
        """The target of `session` is gone: what waits for a reply from it ends now with TargetClosedError, and so does
        what is sent to it afterwards (the release of a press whose page closed on the press).

        The engine does not answer a command whose page went away under it (`window.close()` inside the click that is
        being dispatched): it lets its own limit run out and answers an error about the page not handling the event.
        Playwright's client rejects what a session still waits for when the session is disposed; this is that.
        `Browser.detachedFromTarget` arrives on the browser's session, so `ends_waits` cannot see it."""
        if not session:
            return
        with self._lock:
            self._ended_sessions.add(session)
            ended = [(k, v) for k, v in self._pending.items() if v[2] == session]
            for k, _ in ended:
                del self._pending[k]
        for msg_id, (ready, box, _) in ended:
            self._settle(msg_id, ready, box, {"gone": True})

    def _why_closed(self) -> str:
        """The exit code and the browser's last lines, when there are any.

        "the pipe is closed" alone names neither: it is what a browser that
        crashed, one that was killed and one that was closed on purpose all
        look like from here."""
        parts = []
        code = None
        # The output first: its last line is the one that says why (`ProcessOutput.settle`).
        if self.output is not None:
            self.output.settle()
        # A browser closes its pipes while it is still exiting, so `poll()` alone can say None for one that is leaving:
        # its exit is waited for.
        if self._process is not None:
            try:
                code = self._process.poll()
                if code is None:
                    waiting.about_to_wait(False)
                    code = self._process.wait(timeout=_EXIT_CODE_WAIT)
            except Exception:
                code = None
        if code is not None:
            parts.append("the browser exited with code %s" % code)
        tail = self.output.tail() if self.output is not None else []
        if tail:
            parts.append("its last output:\n" + "\n".join("    " + r for r in tail))
        return ("\n  " + "\n  ".join(parts)) if parts else ""

    # ── writing ─────────────────────────────────────────────────────────────
    def send(self, method: str, params: Optional[dict] = None,
             session: Optional[str] = None,
             timeout: Optional[float] = 30.0) -> Any:
        """Send a command and wait for its reply (`send_placed`, without the
        place)."""
        return self.send_placed(method, params, session, timeout)[0]

    def send_placed(self, method: str, params: Optional[dict] = None,
                    session: Optional[str] = None,
                    timeout: Optional[float] = 30.0, on_done: Optional[Callable] = None) -> tuple:
        """Send a command and wait for its reply: the result, and how many
        events the reader had delivered when the reply arrived.

        ⛔ THE PLACE IS READ BY THE READER, NOT BY THE CALLER. The caller wakes
        on the reply while the reader carries on delivering, so by the time it
        looks, events the browser sent AFTER handling the command may already
        be in. `Lifecycle.goto` needs exactly that line: a document committed
        before the browser took our `Page.navigate` is the past, one committed
        after it is either ours or the one that replaced ours.

        ``timeout=None`` waits for the reply without a bound of its own: it
        still ends, because a closed pipe wakes every waiter at once with
        TargetClosedError. For a command whose only meaningful bound is the
        caller's (Browser.newPage, invisible_playwright #321).

        (Until firefox-39 it also took `abort`, polled while waiting, for one
        case: the landing question asked after a click whose `alert()` held
        the page's process. The engine now ends that wait itself, inside the
        dispatch. [B230])
        """
        # `on_done` is handed down only when somebody asks for it: a stand-in for `send_async` written for the three arguments it was
        # always called with, as a consumer's tests have, is not handed one it never took.
        asked = {} if on_done is None else {"on_done": on_done}
        return self.send_async(method, params, session, **asked).wait(timeout)

    def send_async(self, method: str, params: Optional[dict] = None,
                   session: Optional[str] = None, on_done: Optional[Callable[["PendingReply"], None]] = None,
                   timeout: Optional[float] = None) -> "PendingReply":
        """Write a command and return at once, with the handle its reply is waited on later (`PendingReply.wait`).

        ⛔ FOR A CALLER THAT SCHEDULES ON ITS OWN CLOCK (`_stroke.Stroke`): a command that must leave at an instant of its own plan
        cannot wait for the reply of the one before it, because under load the engine answers late and everything behind the late
        reply slips with it. `send` is this and the wait, in that order, and behaves exactly as it did; the wait of a handle that is
        never waited on is simply not made (its pending entry is dropped with the reply, `_deliver`). A failure to write is raised
        here, as in `send`; a closed pipe, an engine error or an interruption is raised by `wait`.

        ``on_done`` is `PendingReply.add_done_callback` (with ``timeout``), put in place BEFORE the command is written: only so is
        it called in the order the replies came. Added after the write, the reply of the last command written can be read before
        its callback is there, and that callback is then called after those of replies that came later. A failure to write is
        raised here and ``on_done`` is not called."""
        if self._closed:
            raise self._closed_error()
        with self._lock:
            self._next_id += 1
            msg_id = self._next_id
            # An EVENT, not a `sleep` loop: the wakeup comes from the
            # reader thread when the response is there, instead of from
            # the next tick of a `time.sleep(0.002)`.
            #
            # ⛔ And what this line did NOT fix also belongs here,
            # because the first draft of this comment cited a false
            # measurement. It said "a BARE command cost 26.8 ms": that
            # command was `Heap.collectGarbage`, **which really does
            # collect garbage**, and it still costs 23.1 ms even after
            # the change. The real latency of the pipe, measured on
            # 2026-08-27 on commands that do no work, is **2.4 ms** for
            # `Runtime.evaluate("1")` and 4.3 ms for
            # `Page.getContentQuads`. Picking an expensive command as
            # the sample of "bare" attributes the browser's own time to
            # the transport.
            box: list = []
            ready = threading.Event()
            if session and session in self._ended_sessions:
                raise TargetClosedError(TARGET_GONE)
            self._pending[msg_id] = (ready, box, session)
            reply = PendingReply(self, method, msg_id, ready, box)
            if on_done is not None:
                self._callbacks[msg_id] = [(on_done, reply)]
        if on_done is not None and timeout is not None:
            self.deadlines().set(("reply", msg_id), timeout, lambda: self._expire(msg_id, timeout))
        msg: dict = {"id": msg_id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        try:
            written = self._write(msg)
        except BaseException:
            # A write that fails for another reason than a closed pipe leaves nothing pending either.
            self._forget(msg_id)
            raise
        if not written:
            # `close` ran between the check above and the write, or the browser closed its end.
            if not self._forget(msg_id) and on_done is not None:
                return reply                    # `close` has already told ``on_done``: one outcome, told once
            raise self._closed_error()
        return reply

    def _forget(self, msg_id: int) -> bool:
        """Drop what waits for `msg_id`, a command that did not leave. False if its callback has already been taken."""
        with self._lock:
            self._pending.pop(msg_id, None)
            callbacks = self._callbacks.pop(msg_id, None)
        if callbacks and self._deadlines is not None:
            self._deadlines.cancel(("reply", msg_id))
        return callbacks is not None

    def startup_send(self, method: str, params: Optional[dict] = None) -> Any:
        """A command that belongs to starting the browser: bounded by what is
        left of the launch's timeout, and its silence reported as the launch's.

        ⛔ ONE DEADLINE FOR THE WHOLE STARTUP. Until 41.35.0 only the readiness
        wait had the caller's `launch(timeout=)`, and the commands after it had
        bounds of their own in each client: `Browser.setBrowserProxy` 10 s and
        `Browser.enable` 30 s. On the firefox-41 gate, Linux under load, the
        proxy command went unanswered for 10 s and the launch failed while the
        caller's 60 s still had time. `launch` sends the proxy through here,
        and each client its `Browser.enable`.
        """
        try:
            return self.send(method, params, timeout=self._startup.left())
        except ReplyTimeout as exc:
            raise self._startup_expired(exc) from exc

    def startup_post(self, method: str, params: Optional[dict] = None,
                     on_done: Optional[Callable[["PendingReply"], None]] = None) -> Callable[[], Any]:
        """Write a command of the startup and return at once: what comes back waits for its reply, and raises what
        `startup_send` raises. The deadline is the same, what is left of the launch's timeout when the command is written.

        ⛔ FOR `Browser.enable`, which the engine answers when Firefox has finished starting on its own window: the launch
        does not wait for that, the first command that needs it does. It can be called again and says the same.
        ``on_done`` is `send_async`'s: it runs on the reader thread, in the order of the pipe, so it is where a caller
        learns which events came before the answer."""
        reply = self.send_async(method, params, on_done=on_done or (lambda answered: None),
                                timeout=self._startup.left())

        def wait() -> Any:
            try:
                return reply.wait(None)[0]
            except ReplyTimeout as exc:
                raise self._startup_expired(exc) from exc

        return wait

    def _startup_expired(self, exc: "ReplyTimeout") -> "ReplyTimeout":
        return ReplyTimeout(
            "Timeout %dms exceeded while the browser was starting%s: %s"
            % (round(self._startup.seconds * 1000),
               "" if self.ready_seen else
               " (it never printed that it was listening)", exc))

    def post(self, method: str, params: Optional[dict] = None,
             session: Optional[str] = None,
             on_done: Optional[Callable[["PendingReply"], None]] = None) -> None:
        """Send a command and do NOT wait for its reply.

        ⛔ THIS IS THE ONLY WAY TO SEND FROM INSIDE AN EVENT HANDLER. Handlers
        run on the reader thread, and `send` blocks until the reader thread
        delivers the reply - so a `send` from a handler waits for a message
        that only the waiting thread could receive. That is a deadlock, not a
        slowdown, and the file-chooser path already pays for it with a helper
        thread. A screencast acknowledges every frame from the handler that
        received it; a thread per frame would be absurd, and a queue would be
        a second reader. So the ack goes out here, with an id the browser
        will answer and nobody will wait for: `_deliver` drops a reply whose
        id is not pending.

        It is not for commands whose RESULT matters, and not for commands
        whose FAILURE matters either: an error reply is dropped with the rest.
        Releasing an object is the other such command
        (`InjectedScript.dispose`, `release`): until 41.38.0 it waited up to
        5 s for an answer nobody read.

        ``on_done`` is for a command whose reply nobody waits for and whose
        refusal has to be heard: the ask for a world (`InjectedScript._world`),
        which waits for the event the command causes. It is then `send_async`
        with that callback, raising as `send_async` does. ⛔ THE CLASS'S METHOD,
        NOT THE INSTANCE'S: a consumer that wraps `send_async` on a connection
        to follow the replies of its calls does not follow this one, which
        answers no call.
        """
        if on_done is not None:
            Connection.send_async(self, method, params, session, on_done)
            return
        if self._closed:
            return
        with self._lock:
            self._next_id += 1
            msg_id = self._next_id
        msg: dict = {"id": msg_id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self._write(msg)

    def _closed_error(self, waiting: Optional[str] = None) -> TargetClosedError:
        """What a closed pipe says, to a call made after it closed and to the
        one (`waiting`, its method) that was waiting for a reply when it did:
        the same reason for both, which until 51.48.0 only the first got."""
        head = ("%s: the pipe closed" % waiting) if waiting else "the pipe is closed"
        return TargetClosedError("%s: %s%s"
                                 % (head, self._error or "", self._why_closed()))

    def _write(self, msg: dict) -> bool:
        """Writes one message; False, writing nothing, once `close` has
        released the write end (see `__init__`) or the browser has closed its
        end of the pipe.

        ⛔ THE ONE PLACE A WRITE CAN FAIL BECAUSE THE BROWSER IS GONE. An engine
        that dies between the check at the top of `send_placed` (or the one of
        `launch`) and this write, before the reader has seen the end of its
        pipe, used to leave `os.write` raising a bare `BrokenPipeError`: it
        came out of `BrowserType.launch` as "[Errno 32] Broken pipe", with
        neither the exit code nor the last lines of the engine, which are the
        only account of why it stopped, and nothing a client could tell from a
        bug of its own (seen once in the e2e of the wrapper on a hosted runner,
        2026-11-12, while 640 other launches of the same run were good). A pipe the other end has closed is the same fact as a
        closed one, so it gets the same answer: False, which every caller turns
        into `_closed_error()` (exit code, last output, `TargetClosedError`,
        the word a client's rerun rules recognise), or ignores (`post`). The
        error that the write itself raised is kept as the reason head."""
        data = json.dumps(msg).encode("utf-8") + NUL
        with self._write_lock:
            if self._to_browser < 0:
                return False
            try:
                # `os.write` returns how much it took, and a signal of the program in the middle of a long message leaves the rest
                # to us: a message cut short would swallow the next one.
                left = memoryview(data)
                while left:
                    left = left[os.write(self._to_browser, left):]
                return True
            except OSError as exc:
                failure = exc
        # Decided outside the write lock: the wait below is not a reason to hold the other writers.
        if not (_is_a_closed_pipe(failure)
                or (_IS_WINDOWS and failure.errno == errno.EINVAL and self._engine_is_gone(_GONE_WAIT))):
            raise failure
        with self._lock:                     # the reader writes the same field, under the same lock
            if self._error is None:
                self._error = failure
        return False

    def _engine_is_gone(self, wait: float) -> bool:
        """True once the engine has exited or the reader has seen the end of its stream, waiting up to `wait` seconds for it.

        Only the error branch of a write asks, and only for an error that does not say by itself that the pipe is closed (EINVAL
        on Windows). The window is real: the pipe is already closed while `poll()` still says None, so a bare `poll()` would turn
        the very case this is for into a rethrown EINVAL. A process that is alive and a reader that still reads are the proof
        that the error is something else, and then the caller raises it as it came."""
        deadline = time.monotonic() + wait
        while True:
            if self._closed:
                return True
            if self._process is not None:
                try:
                    if self._process.poll() is not None:
                        return True
                except Exception:
                    pass
            if time.monotonic() >= deadline:
                return False
            waiting.about_to_wait(False)
            time.sleep(0.01)

    def close(self, timeout: Optional[float] = None) -> None:
        """Closes the pipe and waits for the browser to exit on its own.

        ⛔ A BROWSER THAT IS EXITING IS NEVER ENDED. `timeout=None` is
        `process.BROWSER_EXIT_LIMIT`: the net for a browser that is stuck,
        above the time Firefox gives its own shutdown before it crashes
        itself, and not a measure of a close (with 5 s, 26 closes of 64 were
        ended while they were still exiting, 4 browsers together on Windows;
        every one of them exited by itself, in 5.8 s at the median). A caller
        that passes a `timeout` keeps it.

        ⛔ Do NOT start from `terminate()`, and the reason is measured in
        this project: on Windows the pid that `Popen` returns is the
        LAUNCHER stub, which exits after about a second, so by the time
        of the kill the browser's tree is no longer its child and
        survives. Counted in one day: 88 orphaned processes.

        The clean path goes through the contract:
        `nsRemoteDebuggingPipe::ReaderLoop` calls `Disconnected` when the
        read returns zero, and Juggler shuts the browser down. Closing
        the pipe IS the exit command. `terminate()` remains only as a
        last resort, for whatever did not die on its own.

        ⛔ IT RETURNS WHEN THE BROWSER HAS EXITED: the engine and the
        processes that belong to it (content, GPU, socket, rdd, utility,
        forkserver), told from the launch's job or process group. It does
        not wait for the shutdown-ping sender, the one process Firefox
        starts to outlive itself (`process.outlives_the_browser`: by its
        command line), and it never ends it. What is left of the tree, the
        job and the session's directories are the launch's `reaper`'s
        (`process.Reaper`, a thread that is not a daemon, so the end of the
        interpreter waits for it): `reaper.join()` is the wait for all of
        it.

        Idempotent, and only the first call releases anything: a session has
        more than one way out, and a later call must not close a number that
        now belongs to another pipe. The read end is not closed here at all:
        the reader releases it when the browser, told by this close, ends the
        pipe (see `__init__`).
        """
        if timeout is None:
            timeout = _process_module.BROWSER_EXIT_LIMIT
        self._closed = True
        # ⛔ THE TREE IS LISTED BEFORE THE PIPE CLOSES, while the engine can still say whose its children are
        # (POSIX: what a dead engine left is reparented). One pass over the parents of the machine's processes,
        # on the thread that closes; nothing of anybody's environment is read.
        tree = getattr(self._process, "tree", None)
        if tree is not None:
            tree.remember()
        with self._write_lock:
            fd, self._to_browser = self._to_browser, -1
            if fd >= 0:
                os.close(fd)
        # The connection's clock ends with it, and no thread of it is left alive after `close`.
        clock = self._deadlines
        if clock is not None:
            clock.stop()
            clock.join(timeout)
        p = self._process
        if not p:
            return
        deadline = time.monotonic() + timeout
        refreshed = time.monotonic()
        while p.poll() is None and time.monotonic() < deadline:
            waiting.about_to_wait(False)
            time.sleep(0.01)
            if tree is not None and time.monotonic() - refreshed >= TREE_REFRESH:
                tree.remember()
                refreshed = time.monotonic()
        # ⛔ ON WINDOWS THE PROCESS THE SPAWN RETURNED MAY BE THE LAUNCHER STUB, which has exited while the
        # browser is still shutting down, so its exit says nothing about the tree: the browser is waited for
        # through the launch's own job (nothing of the machine is read), up to the same deadline.
        gone = p.poll() is not None
        if gone and tree is not None:
            gone = tree.wait_browser_gone(deadline)
        if p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass
        # What is left of THIS launch is the reaper's, and no other browser's: it waits for the sender to finish
        # (`SENDER_GRACE`), ends what stays, releases the job (the kernel ends whatever is left of the tree) and runs
        # what the owner of the session handed to `reaper.then`. A browser that did not exit in time is ended now.
        with self._close_lock:
            if self.reaper is not None:
                return
            if gone:
                self.reaper = Reaper(tree, grace=_profile.SENDER_GRACE)
            else:
                # The browser did not exit within `timeout`: it is stuck and ended now. Once ended it is not exiting, so
                # the reaper keeps its own default for what it is given to leave: the limit is only for the wait above.
                self.reaper = Reaper(tree, grace=0.0)
        self.reaper.start()

    async def aclose(self, timeout: Optional[float] = None) -> None:
        """`close()` for an event loop: the waits happen in a thread of their own
        and the loop serves its other tasks meanwhile. Like `close()`, it returns
        once the browser's processes have exited (the contract does not change,
        only where the waiting is done), and a cancelled awaiter does not stop
        the close."""
        await off_the_loop(self.close, timeout)


# ── launch ──────────────────────────────────────────────────────────────────

class _WindowsProcess:
    """The four things `launch` and `Connection.close` ask of a process,
    over a raw process handle.

    It exists because `subprocess.Popen` cannot name the DESKTOP a process is
    created on: CPython's `STARTUPINFO` carries `dwFlags`, `wShowWindow`, the
    three std handles and `lpAttributeList`, and nothing else - `lpDesktop`
    is not reachable from it. The hidden-desktop launch needs exactly that
    field, so the spawn below calls `CreateProcessW` itself and this is the
    handle it gives back, with the same surface the Popen used to have:
    `pid`, `poll()`, `returncode`, `wait()`, `terminate()`, `stdout`.
    """

    STILL_ACTIVE = 259

    # ⛔ THE HANDLE IS HELD FOR THE OBJECT'S WHOLE LIFE AND CLOSED ONCE, in
    # `__del__`. Through 47.39.0 `poll` closed it as soon as the process had
    # exited and zeroed the field, with nothing ordering that against another
    # thread: `Connection.close` polls in a loop, the Playwright driver calls it
    # from two ways out, and Windows reuses handle values - so a second poller
    # could close, and `terminate` could kill, whatever had been given that
    # value since. An open handle to an exited process costs nothing and keeps
    # every call here pointing at this process.
    def __init__(self, handle: int, pid: int, stdout) -> None:
        self._handle = handle
        self.pid = pid
        self.stdout = stdout
        #: Whether the spawn put the process inside the job (`_spawn_windows`).
        self.in_job = False
        #: The launch's `EngineJob`, or None (`_spawn_windows`); closed by `tree.release()`.
        self.job = None
        #: The launch's `EngineTree`, from the spawn: how its processes are listed, waited for and ended.
        self.tree = None
        self.returncode: Optional[int] = None
        # Resolved now: `__del__` may run while the interpreter exits, when
        # an import inside it raises instead of closing anything.
        from ctypes import wintypes
        close, as_handle = self._kernel32().CloseHandle, wintypes.HANDLE
        self._close_handle = lambda h: close(as_handle(h))

    def _kernel32(self):
        import ctypes
        return ctypes.WinDLL("kernel32", use_last_error=True)

    def poll(self) -> Optional[int]:
        if self.returncode is None and self._handle:
            import ctypes
            from ctypes import wintypes
            code = wintypes.DWORD(0)
            k32 = self._kernel32()
            if k32.GetExitCodeProcess(wintypes.HANDLE(self._handle),
                                      ctypes.byref(code)) and \
                    code.value != self.STILL_ACTIVE:
                self.returncode = int(code.value)
        return self.returncode

    def __del__(self) -> None:
        handle, self._handle = self._handle, 0
        if handle:
            self._close_handle(handle)

    def wait(self, timeout: Optional[float] = None) -> int:
        from ctypes import wintypes
        if self.returncode is None and self._handle:
            ms = 0xFFFFFFFF if timeout is None else int(timeout * 1000)
            waiting.about_to_wait(False)
            self._kernel32().WaitForSingleObject(wintypes.HANDLE(self._handle),
                                                 wintypes.DWORD(ms))
        code = self.poll()
        if code is None:
            raise subprocess.TimeoutExpired(str(self.pid), timeout or 0)
        return code

    def terminate(self) -> None:
        if self.poll() is None and self._handle:
            from ctypes import wintypes
            self._kernel32().TerminateProcess(wintypes.HANDLE(self._handle),
                                              wintypes.UINT(1))

    kill = terminate


# The Win32 layouts of the spawn, at module level: a ctypes class declared inside a function is a new type on every
# call, and `ctypes.POINTER` keeps each one for the life of the process. Defined wherever ctypes imports: a Linux Python
# built without libffi has no `_ctypes` and still imports this module.
try:
    import ctypes
    from ctypes import wintypes
except ImportError:
    pass
else:
    class _STARTUPINFOW(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
                    ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                    ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                    ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
                    ("dwXCountChars", wintypes.DWORD),
                    ("dwYCountChars", wintypes.DWORD),
                    ("dwFillAttribute", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD),
                    ("cbReserved2", wintypes.WORD),
                    ("lpReserved2", ctypes.c_void_p),
                    ("hStdInput", wintypes.HANDLE),
                    ("hStdOutput", wintypes.HANDLE),
                    ("hStdError", wintypes.HANDLE)]

    class _STARTUPINFOEXW(ctypes.Structure):
        _fields_ = [("StartupInfo", _STARTUPINFOW),
                    ("lpAttributeList", ctypes.c_void_p)]

    class _PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                    ("dwProcessId", wintypes.DWORD),
                    ("dwThreadId", wintypes.DWORD)]


def _spawn_windows(executable, argv, env):
    """`CreateProcessW` by hand, for the one field `subprocess` cannot set.

    The browser is created on the desktop named by `INVPW_DESKTOP` when the
    session asked to be hidden (`invisible_core._headless`), and on the
    caller's own desktop otherwise. That variable is consumed HERE and does
    not reach the browser: the engine never reads it.

    Everything else is what the `Popen` call used to do, made explicit:
    exactly five handles are inherited - the two Juggler pipe ends, the
    child's end of the stdout pipe, a second handle to that same end for
    stderr, and the read end of a pipe for stdin - through
    `PROC_THREAD_ATTRIBUTE_HANDLE_LIST`, so a second session starting in the
    same instant cannot hand its pipe ends to this browser and lose the
    ability to notice its own closing. `bInheritHandles=TRUE` with that list
    inherits those five and nothing else.

    ⛔ THE THREE STD HANDLES ARE SHAPED FOR FIREFOX'S LAUNCHER, and the first
    draft of this function got two of them wrong. `firefox.exe` runs first as
    a launcher that creates the real browser with a handle list of its own,
    built from its stdin, stdout and stderr plus the Juggler pipe
    (`browser/app/winlauncher/LauncherProcessWin.cpp`, `ProcThreadAttributes.h`).
    That list takes only DISK and PIPE handles, silently drops anything else
    while still naming it as a std handle, and is never de-duplicated - and
    Windows refuses a handle list with the same handle twice. A NUL device for
    stdin (a CHAR handle) and one handle for both stdout and stderr made the
    launcher's `CreateProcessW` fail with ERROR_INVALID_PARAMETER (Event Log,
    `LauncherProcessWin.cpp:580`); the launcher then disabled itself for that
    path in the registry (`|Browser` = 0) and ran on as the browser itself,
    so the session worked and `tests/test_first_launch_from_a_new_path.py`
    was the only thing that saw it. `Popen` never tripped it because CPython
    duplicates every std handle separately. So: stdin is the read end of a
    pipe whose write end is closed at once (EOF, and a PIPE type), and stderr
    is its own duplicate of the stdout pipe.
    """
    # ⛔ THE ENGINE IS DECLARED WHERE IT STARTS. On Windows the spawn is
    # `CreateProcessW` through ctypes, which raises none of the audit events
    # Python raises for `subprocess`, so a guard that watched `subprocess.Popen`
    # let about 400 real browsers start on 2026-10-17 while it was meant to
    # refuse every one ([B345]). Raised here and not at the top of `launch`, so
    # a test that replaces this function starts nothing and declares nothing;
    # `invisible_core.testing.world` refuses it outside an e2e test, and a hook
    # that raises stops the spawn before anything is created.
    sys.audit(LAUNCH_EVENT, executable, argv)
    import msvcrt
    import _winapi

    from .._headless import DESKTOP_ENV

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    def inheritable(h):
        """⛔ CPython's `_winapi.CreatePipe` calls Windows' CreatePipe with
        NULL security attributes, so the handles are NOT inheritable.
        Passing them in the handle list as they were made `CreateProcess`
        fail with `WinError 87 - The parameter is incorrect`, which does
        not name the cause. They get duplicated asking for inheritance,
        and the original is closed."""
        current_process = _winapi.GetCurrentProcess()
        new = _winapi.DuplicateHandle(current_process, h, current_process,
                                      0, True, _winapi.DUPLICATE_SAME_ACCESS)
        _winapi.CloseHandle(h)
        return new

    # Two pipes. The names follow the BROWSER's point of view, like the
    # environment it will read: "read" is what it reads from, so where
    # WE write.
    its_read, our_write = _winapi.CreatePipe(0, 0)
    our_read, its_write = _winapi.CreatePipe(0, 0)
    its_read, its_write = inheritable(its_read), inheritable(its_write)
    # stdout and stderr merged on one pipe, as before: readiness and the
    # last words of a browser that dies at startup are both read from it.
    # Two HANDLES to it, one per std slot: the launcher's list must not hold
    # the same handle twice (see the docstring).
    out_read, out_write = _winapi.CreatePipe(0, 0)
    out_write = inheritable(out_write)
    current_process = _winapi.GetCurrentProcess()
    err_write = _winapi.DuplicateHandle(current_process, out_write,
                                        current_process, 0, True,
                                        _winapi.DUPLICATE_SAME_ACCESS)
    # stdin from a pipe with no writer: the browser reads EOF, never the
    # caller's console, and the launcher can forward a PIPE handle where it
    # drops a NUL device.
    in_read, in_write = _winapi.CreatePipe(0, 0)
    in_read = inheritable(in_read)
    _winapi.CloseHandle(in_write)

    env = dict(env)
    desktop = env.pop(DESKTOP_ENV, None)
    # `atoi` on the C++ side: the value must be DECIMAL.
    env["PW_PIPE_READ"] = str(int(its_read))
    env["PW_PIPE_WRITE"] = str(int(its_write))

    k32.InitializeProcThreadAttributeList.argtypes = (
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_size_t))
    k32.UpdateProcThreadAttribute.argtypes = (
        ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p,
        ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p)
    k32.CreateProcessW.argtypes = (
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.c_void_p, ctypes.POINTER(_PROCESS_INFORMATION))

    inherited = (wintypes.HANDLE * 5)(its_read, its_write, out_write,
                                      err_write, in_read)
    size = ctypes.c_size_t(0)
    k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
    attrs = ctypes.create_string_buffer(size.value)
    if not k32.InitializeProcThreadAttributeList(attrs, 1, 0, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    proc_thread_attribute_handle_list = 0x20002
    if not k32.UpdateProcThreadAttribute(
            attrs, 0, proc_thread_attribute_handle_list, inherited,
            ctypes.sizeof(inherited), None, None):
        raise ctypes.WinError(ctypes.get_last_error())

    si = _STARTUPINFOEXW()
    si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
    si.StartupInfo.dwFlags = 0x100  # STARTF_USESTDHANDLES
    si.StartupInfo.hStdInput = in_read
    si.StartupInfo.hStdOutput = out_write
    si.StartupInfo.hStdError = err_write
    if desktop:
        si.StartupInfo.lpDesktop = desktop
    si.lpAttributeList = ctypes.cast(attrs, ctypes.c_void_p)

    # Sorted case-insensitively, which is the order Windows keeps its own
    # block in; `CREATE_UNICODE_ENVIRONMENT` says it is wide. Each entry ends
    # in a NUL and the block in a second one: spelled with chr() because a
    # control character inside a literal is what the workbench's literal gate
    # hunts (a backslash escape in a Windows path), and here it is deliberate.
    nul = chr(0)
    block = nul.join("%s=%s" % kv for kv in
                     sorted(env.items(), key=lambda kv: kv[0].upper())) + nul + nul
    env_block = ctypes.create_unicode_buffer(block, len(block) + 1)
    # `CreateProcessW` may write into the command line: a mutable buffer.
    cmdline = ctypes.create_unicode_buffer(
        subprocess.list2cmdline([executable] + argv))
    create_unicode_environment, extended_startupinfo_present = 0x400, 0x80000
    create_suspended = 0x4
    # ⛔ THE ENGINE IS BORN INSIDE A JOB OF ITS OWN, not adopted into one later.
    # Created suspended, assigned while it is alone, then resumed: every process
    # it creates after that (the launcher's browser, content, GPU, socket, and
    # the pingsender that outlives the browser) is created inside the job by the
    # kernel, so the tree dies with this process by construction and nothing
    # searches the machine for it. The search this replaces ran on every launch
    # (`LifetimeGuard.bind`: every process of the machine, its environment read
    # under the GIL, a quarter of a second apart, up to ten seconds), measured
    # at 12-29% of the launching thread. Adopting afterwards cannot work for this
    # browser anyway (`JobObjectGuard.spawn_into`). ONE JOB PER LAUNCH: closing
    # this browser (`Connection.close`) ends its tree and no other browser's,
    # and its tree can be listed by the job itself. No job (not Windows, or it
    # could not be made) is an ordinary launch.
    from ..process import EngineJob
    job = EngineJob.create()
    pi = _PROCESS_INFORMATION()
    ok = k32.CreateProcessW(
        None, cmdline, None, None, True,
        create_unicode_environment | extended_startupinfo_present
        | (create_suspended if job is not None else 0),
        env_block, None, ctypes.byref(si), ctypes.byref(pi))
    err = ctypes.get_last_error()
    k32.DeleteProcThreadAttributeList(attrs)
    # The child's ends no longer serve us: keeping them open would
    # prevent us from noticing that the browser has closed.
    for h in (its_read, its_write, out_write, err_write, in_read):
        _winapi.CloseHandle(h)
    if not ok:
        if job is not None:
            job.close()
        for h in (our_read, our_write, out_read):
            _winapi.CloseHandle(h)
        raise OSError(err, "CreateProcessW failed for %s%s: %s" % (
            executable, (" on desktop %r" % desktop) if desktop else "",
            ctypes.FormatError(err).strip()))
    in_job = False
    if job is not None:
        try:
            # A refusal warns from inside, naming the assignment's own error.
            in_job, _ = job.adopt_and_resume(pi.hProcess, pi.hThread)
        except BaseException:
            # A suspended engine nobody can resume is ended, with its pipes.
            k32.TerminateProcess(ctypes.c_void_p(pi.hProcess), 1)
            job.close()
            for h in (pi.hThread, pi.hProcess, our_read, our_write, out_read):
                _winapi.CloseHandle(h)
            raise
    k32.CloseHandle(pi.hThread)
    stdout = os.fdopen(msvcrt.open_osfhandle(out_read, os.O_RDONLY), "rb")
    p = _WindowsProcess(int(pi.hProcess), int(pi.dwProcessId), stdout)
    p.in_job = in_job
    p.job = job
    p.tree = EngineTree(p.pid, job)
    return (msvcrt.open_osfhandle(our_write, 0),
            msvcrt.open_osfhandle(our_read, os.O_RDONLY), p)


class _PosixProcess:
    """The things `launch` and `Connection.close` ask of a process, over a pid that `os.posix_spawn` gave: `pid`, `poll()`,
    `returncode`, `wait()`, `terminate()`, `kill()`, `stdout` (the surface the `Popen` used to have, and `_WindowsProcess` has)."""

    def __init__(self, pid: int, stdout) -> None:
        self.pid = pid
        self.stdout = stdout
        self.returncode: Optional[int] = None
        self._lock = threading.Lock()
        #: The launch's `EngineTree`: the engine is the leader of a process group of its own (`_spawn_posix`), and
        #: the tree is that group.
        self.tree = EngineTree(pid, group=True, poll=self.poll)

    def poll(self) -> Optional[int]:
        with self._lock:
            if self.returncode is None:
                try:
                    done, status = os.waitpid(self.pid, os.WNOHANG)
                except ChildProcessError:
                    # waiting for children is disabled for this process (SIGCHLD ignored): the child is gone, its status is not
                    # knowable; `Popen` says 0.
                    self.returncode = 0
                else:
                    if done == self.pid:
                        self.returncode = os.waitstatus_to_exitcode(status)
            return self.returncode

    def wait(self, timeout: Optional[float] = None) -> int:
        end = None if timeout is None else time.monotonic() + timeout
        delay = 0.0005
        while True:
            code = self.poll()
            if code is not None:
                return code
            if end is not None and time.monotonic() >= end:
                raise subprocess.TimeoutExpired(str(self.pid), timeout or 0)
            waiting.about_to_wait(False)
            time.sleep(delay)
            delay = min(delay * 2, 0.05)

    def _signal(self, number: int) -> None:
        if self.poll() is None:
            try:
                os.kill(self.pid, number)
            except ProcessLookupError:
                pass

    def terminate(self) -> None:
        self._signal(signal.SIGTERM)

    def kill(self) -> None:
        self._signal(signal.SIGKILL)


def _spawn_posix(executable, argv, env):
    """Starts the engine with its Juggler pipe on descriptors 3 (it reads) and 4 (it writes).

    `nsRemoteDebuggingPipe.cpp` does not look the numbers up: 3 and 4 are hard-wired in the engine. So the child's descriptor table
    is made by the SPAWN itself (`os.posix_spawn` with file actions: `dup2` of the two pipe ends onto 3 and 4, of the output pipe onto
    1 and 2, and a close of every inherited descriptor above 4), and no Python runs in the child: nothing depends on what the
    parent has open, and a launch from one of the server's worker threads, with other threads alive in the parent, cannot meet a
    lock that one of them held at the fork (the documented danger of `preexec_fn`).

    ⛔ EACH DIRECTION OF THE COMMAND PIPE IS A SOCKET PAIR, NOT AN `os.pipe`. The engine ends its own read with `shutdown()`, which
    fails on a pipe (ENOTSOCK): a browser that left by itself then stayed in that read until Firefox's exit limit ended it, over a
    minute later and with a crash. The output of the browser (1 and 2) is a stream nobody has to end early, and stays a pipe.

    ⛔ IT USED TO DEPEND ON THE PARENT, and failed only sometimes. The call named 3 and 4 in `pass_fds`, which CPython makes inheritable in
    the child BEFORE `preexec_fn` runs: a number that is not open in the parent fails the launch with `[Errno 9] Bad file
    descriptor`. It worked when the two pipes the parent had just made happened to be on 3 and 4 (a bare shell) and failed when
    they were not and 3 or 4 was closed (under a wrapper that leaves other descriptors open, such as `xvfb-run`). 3 and 4 were in the
    list only because `close_fds` closes, after `preexec_fn`, whatever is not in it.
    """
    # ⛔ THE ENGINE IS DECLARED WHERE IT STARTS. On Windows the spawn is
    # `CreateProcessW` through ctypes, which raises none of the audit events
    # Python raises for `subprocess`, so a guard that watched `subprocess.Popen`
    # let about 400 real browsers start on 2026-10-17 while it was meant to
    # refuse every one ([B345]). Raised here and not at the top of `launch`, so
    # a test that replaces this function starts nothing and declares nothing;
    # `invisible_core.testing.world` refuses it outside an e2e test, and a hook
    # that raises stops the spawn before anything is created.
    sys.audit(LAUNCH_EVENT, executable, argv)
    import fcntl

    def above_four(fd: int) -> int:
        # A pipe end that is itself on 3 or 4 would be overwritten by the `dup2` of another: they are moved first.
        if fd >= 5:
            return fd
        moved = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 5)
        os.close(fd)
        return moved

    def socket_pair() -> Tuple[int, int]:
        ends = socket.socketpair()
        for end in ends:
            # `socket.setdefaulttimeout` of the program makes a new socket non-blocking, and both sides of this one read and write it
            # as they would a pipe.
            end.setblocking(True)
        return ends[0].detach(), ends[1].detach()

    its_read, our_write = socket_pair()
    our_read, its_write = socket_pair()
    out_read, out_write = os.pipe()
    its_read, its_write, out_write = above_four(its_read), above_four(its_write), above_four(out_write)
    try:
        for attempt in (1, 2):
            actions = [(os.POSIX_SPAWN_DUP2, its_read, 3), (os.POSIX_SPAWN_DUP2, its_write, 4),
                       (os.POSIX_SPAWN_DUP2, out_write, 1), (os.POSIX_SPAWN_DUP2, out_write, 2)]
            # What close_fds did: every descriptor the parent has open and INHERITABLE is closed in the child (the ones Python
            # makes are not inheritable and go at `exec`; these are the ones the parent was started with). A descriptor that
            # another thread closes between this list and the spawn fails the spawn with EBADF: the list is made again once.
            try:
                listed = [int(name) for name in os.listdir("/dev/fd") if name.isdigit()]
            except OSError:
                listed = []
            for fd in listed:
                if fd > 4:
                    try:
                        if os.get_inheritable(fd):
                            actions.append((os.POSIX_SPAWN_CLOSE, fd))
                    except OSError:
                        pass
            try:
                pid = os.posix_spawn(executable, [executable] + argv, env, file_actions=actions, setpgroup=0,
                                     setsigdef=[getattr(signal, name) for name in ("SIGPIPE", "SIGXFSZ") if hasattr(signal, name)])
                break
            except OSError as error:
                if error.errno != errno.EBADF or attempt == 2:
                    raise
    except BaseException:
        for fd in (our_write, our_read, out_read):
            os.close(fd)
        raise
    finally:
        os.close(its_read)
        os.close(its_write)
        os.close(out_write)
    return our_write, our_read, _PosixProcess(pid, os.fdopen(out_read, "rb"))


#: The commands a session may start with: the proxy of the session, or the explicit "no proxy". Both carry the ``road`` of the exit.
_FIRST_COMMANDS = ("Browser.setBrowserProxy", "Browser.setNoBrowserProxy")


def _session_proxy(method: str, params: Dict[str, Any]) -> Optional[ProxyEndpoint]:
    """The proxy of a session as its first command carries it, None for a session without one."""
    if method != "Browser.setBrowserProxy":
        return None
    return ProxyEndpoint(params["type"], params["host"], params["port"], params.get("username", ""),
                         params.get("password", ""), tuple(params.get("bypass", ())))


def _checked_first_command(proxy_command: Any) -> Tuple[str, Dict[str, Any]]:
    """``proxy_command`` as ``(method, params)``, or a ``ValueError`` BEFORE any process exists: the method is one of
    :data:`_FIRST_COMMANDS` and the params carry ``road``. This core speaks only to an engine that declares ``road`` (an engine that does
    not declare it refuses the command), and a first command without it would close the browser it started."""
    try:
        method, params = proxy_command
    except (TypeError, ValueError):
        raise ValueError("the first command of a session is a (method, params) pair, not a %s" % type(proxy_command).__name__) from None
    if method not in _FIRST_COMMANDS:
        raise ValueError("the first command of a session is one of %s, not %r" % (", ".join(_FIRST_COMMANDS), method))
    if not isinstance(params, dict) or "road" not in params:
        raise ValueError("the first command of a session, %s, carries the road of the exit in its params" % method)
    return method, params


#: The audit event the engine's two spawns raise before the process is
#: created, with the executable and its arguments
#: (`invisible_core.testing.world` reads it).
LAUNCH_EVENT = "invisible_core.engine.launch"


def _refuse_a_profile_firefox_cannot_start_with(profile_dir: str) -> None:
    """On Windows, a ``ValueError`` BEFORE any process exists for a profile folder whose full path is past the limit."""
    if not _IS_WINDOWS:
        return
    path = os.path.abspath(profile_dir)
    length = len(path.encode("utf-16-le", "surrogatepass")) // 2
    if length > _WINDOWS_PROFILE_PATH_LIMIT:
        raise ValueError("Firefox on Windows does not start with a profile folder whose path is longer than %d "
                         "characters; this one is %d: %s" % (_WINDOWS_PROFILE_PATH_LIMIT, length, path))


def launch(executable: str, profile_dir: str, *, headless: bool = True,
          argv_extra: Optional[list] = None, env: Optional[dict] = None,
          ready_timeout: Optional[float] = 60.0,
          proxy_command: Tuple[str, Dict[str, Any]],
          languages: Optional[str] = None,
          windows_version: Optional[str] = None,
          client: Optional[str] = None) -> Connection:
    """Launches Firefox over the pipe and returns an already-ready
    connection.

    ⛔ `env` IS RAW MATERIAL, and this is where the environment of the process is BORN
    (`_engine_env.compose`): what the host's carries of the engine's families (`MOZ_*`, the GL and
    toolkit ones), of the zone and of the language never reaches the engine, whoever built `env`
    (`None` is `os.environ`; the served path hands the client's), and the core writes its own over it.
    `languages` is the session's language list (`intl.accept_languages`), from whose first entry `LANG`, `LC_ALL`
    and `LANGUAGE` are written; none declared, none written.

    `windows_version` is the session's declared Windows version (``10.0.<build>.<ubr>``,
    `windows_version.windows_version_to_declare(seed)`), written into `STEALTHFOX_WINDOWS_VERSION` and
    `MOZ_GFX_SPOOF_WINDOWS_VERSION` over whatever `env` carries. ⛔ None WRITES NEITHER AND TAKES BOTH OUT of `env`,
    also the two that `launch.build_launch_env` wrote into it: a caller that hands an environment it composed hands the
    same version here, or the engine is born with no declaration.

    ⛔ A BROWSER STARTS ONLY WITH A TRACKING KEY. Before the process is launched the key of the tracking directory is read,
    and renewed through the session's proxy when it is due (`tracking.ensure_key`): without a valid one the launch raises
    `tracking.TrackingError`, which says why and how to get one. `client` is the name of the client that drives the browser,
    ``<package>/<version>``, handed to the engine with the tracking directory; None is this core.

    `ready_timeout` is the caller's launch timeout, in seconds, and it bounds
    the whole startup: a renewal of the key, the readiness line, the proxy below, and whatever the
    client sends through `Connection.startup_send` (its `Browser.enable`).
    None is no limit, which is what Playwright's `launch(timeout=0)` asks.

    `proxy_command` is the FIRST command, as `(method, params)`
    (`_udp_exit.launch_proxy_command`): `Browser.setBrowserProxy` with the proxy
    and the `road` of the exit, or the explicit `Browser.setNoBrowserProxy` with
    the `road` alone, sent before any page exists, because the engine holds its
    proxied channels until it hears which of the two the session is. Any other
    method, or params without `road`, is a `ValueError` before the process is
    launched. This core speaks only to an engine that declares `road`: an
    engine that does not declare it refuses the command.
    ⛔ A PROXY THAT CANNOT BE SET CLOSES THE BROWSER: until 2026-08-30 `proxy=`
    was accepted and dropped for every scheme the engine prefs do not carry,
    and a page resolved its own DNS and went out on the host address while the
    session's timezone, locale and WebRTC candidate had been resolved THROUGH
    the proxy. Announcing one country and connecting from another is worse
    than having no proxy at all. Until 41.35.0 each of the three clients sent
    this command itself, with the same 10 s and the same message.
    """
    first_method, first_params = _checked_first_command(proxy_command)
    _refuse_a_profile_firefox_cannot_start_with(profile_dir)
    deadline = Deadline(ready_timeout)
    argv = ["-no-remote"]
    if headless:
        argv.append("-headless")
    else:
        argv += ["-wait-for-browser", "-foreground"]
    argv += ["-profile", profile_dir, "-juggler-pipe"]
    argv += list(argv_extra or [])
    # A profile Firefox has never started has no `compatibility.ini` (Firefox writes it once per profile, at its first
    # start: toolkit/xre/nsAppRunner.cpp, WriteVersion). Firefox's own test of a new profile is the pref
    # `browser.startup.homepage_override.mstone`, and Firefox writes it only when it opens a window with its own
    # arguments, which a line that names a page never does (BrowserContentHandler.sys.mjs, `getFirstWindowArgs`), so
    # Firefox would take every launch for a new profile. The core decides instead, and gives a new profile the flag
    # Firefox's installer gives it: Firefox then runs FirstStartup (Normandy, the first Nimbus update) before the first
    # window.
    if not os.path.exists(os.path.join(profile_dir, "compatibility.ini")):
        argv.append("-first-startup")
    # ⛔ A PAGE OF ITS OWN, AND NO `-silent`. Under `-silent` Firefox opens no window, its startup never finishes before
    # the first page of the session, and a page reads it (redirects, XHR, the third load of a document). Given a page it
    # opens its window and finishes: `Browser.enable` is answered then (`startup_post`). The window is Firefox's own and
    # no client is told of it; because it stays, closing the last page of a session does not end the browser.
    argv.append("about:blank")

    full_env = _engine_env.compose(os.environ if env is None else env, languages, windows_version, client=client)
    full_env.update(_engine_env.a_cache_it_can_write(full_env))
    full_env.update(_engine_env.at_start(headless))
    left = deadline.left(1.0)
    tracking.ensure_key(full_env[environment.TRACKING_DIR], client=full_env[environment.TRACKING_CLIENT],
                        proxy=_session_proxy(first_method, first_params),
                        timeout=tracking.REQUEST_TIMEOUT if left is None else min(tracking.REQUEST_TIMEOUT, left))
    spawn = _spawn_windows if sys.platform == "win32" else _spawn_posix
    try:
        to_browser, from_browser, p = spawn(executable, argv, full_env)
    except FileNotFoundError as error:
        # The file is there and the kernel does not find what runs it: the loader of another C library (Alpine).
        if not sys.platform.startswith("linux") or not os.path.exists(executable):
            raise
        raise RuntimeError("the browser cannot run on this system. %s"
                           % _linux_deps.install_advice(_linux_deps.read_os_release())) from error
    # The security state (intermediates, OneCRL, CRLite) is NOT placed here: `launch.write_user_js` copies it into the profile, before this function is called, from the
    # cache, and writes no pref for it. A newer one is looked for by the age of the generation: see RENEWAL in `_security_state`.
    # ⛔ THE SESSION'S TOKEN MEANS THIS LAUNCH'S TREE from here on: `find_processes` and `reap` list and end it from the
    # tree (its job, its engine's descendants) instead of searching the machine for the processes that carry the token.
    tree = getattr(p, "tree", None)
    if tree is not None:
        register_tree(SessionToken(full_env.get(TOKEN_VAR, "")), tree)

    # ⛔ Readiness is read on stdout, not on the pipe, and the line may
    # not come out at all on a MOZILLA_OFFICIAL build without the fix in
    # Juggler. It waits for the line, but it does NOT die if it does not
    # arrive: it tries to talk anyway, so the failure mode is a protocol
    # error naming the command instead of a silent timeout.
    # ONE owner of the browser's output, for the whole life of the process
    # (`ProcessOutput` says why a second reader would not do).
    output = ProcessOutput(p.stdout)
    seen = output.wait_for_ready(p, deadline.left())
    # ⛔ A BROWSER THAT EXITED SAYS SO HERE, WHERE ITS OUTPUT STILL EXISTS.
    #
    # `stderr` is merged into `stdout` two functions up and read line by line
    # while waiting for readiness - and it used to be thrown away. When the
    # process had already died, this returned a Connection over a closed pipe
    # and the caller got `BrowserType.launch: the pipe is closed`, which names
    # neither the exit code nor the one thing the browser printed before going.
    #
    # Measured 2026-08-30: a CI guard went red with exactly that sentence, and
    # deciding whether the cause was the engine or the client took a rebuilt
    # binary, four workflow runs and a controlled comparison against the
    # PREVIOUS engine - all to recover information the browser had already
    # written and nobody had kept.
    if p.poll() is not None:
        # No Connection will own these two ends: released here, once. Nor the tree: what the
        # engine left running goes with it.
        tree = getattr(p, "tree", None)
        if tree is not None:
            tree.release()
        os.close(to_browser)
        os.close(from_browser)
        coda = "\n".join(("    " + r) for r in output.tail()) or "    (nothing)"
        raise RuntimeError(
            "the browser exited during startup, before the protocol could be "
            "used.\n  exit code : %s\n  command   : %s\n  it printed:\n%s%s"
            % (p.returncode, without_credentials(" ".join([executable] + argv)), coda, _linux_deps.startup_hint(executable)))
    c = Connection(to_browser, from_browser, p)
    c.ready_seen = seen
    c.output = output
    c._startup = deadline
    # ⛔ THE FIRST COMMAND, ALWAYS. The engine's Juggler holds every proxied channel until it has been told what the
    # session's proxy is: `Browser.setBrowserProxy`, or the explicit `Browser.setNoBrowserProxy` for a session without
    # one. Both travel on the pipe only: a credential in the browser's environment or command line is readable by other
    # processes of the user.
    try:
        c.startup_send(first_method, first_params)
    except ReplyTimeout:
        # ⛔ AN ENGINE THAT NEVER ANSWERED IS NOT EXITING: it did not finish starting, so it is not waited for as a
        # browser that exits. The ones that answered (below) are: they leave by their pipe (`BROWSER_EXIT_LIMIT`).
        c.close(STARTUP_CLOSE_WAIT)
        raise
    except ProtocolError as exc:
        c.close()
        what = "the proxy" if first_method == "Browser.setBrowserProxy" else "the session's 'no proxy'"
        raise ProtocolError(
            "the engine refused %s, so the browser was closed "
            "rather than left running without one: %s"
            % (what, without_credentials(str(exc), first_params))) from clean_cause(exc, first_params)
    except BaseException:
        c.close()
        raise
    return c
