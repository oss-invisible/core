"""A stroke: the commands of one gesture, each carrying its own planned instant, FROM THE STROKE'S START.

⛔ WHY THIS IS ITS OWN MODULE. A gesture (one `type()`, one mouse path, one click, one wheel notch) has a plan: the instants, from its
start, at which each command should reach the page. The clients used to send a command, wait for its reply, and sleep the planned gap
AFTER the reply. The engine holds the reply of an input event for its `latency` and a loaded host answers later still, so the schedule
was the engine's: measured on GitHub runners, the first key of a text was received by the page at once and answered 1.7 s later; the
second key, planned 276 ms after the first, was only sent when that reply came, and every key after it slipped by as much. The page saw
a pause the plan does not have.

So a stroke owns the plan, and no command waits for the reply of the one before it. The replies are collected when the stroke ends: the
error of any one command is still the error of the call, raised after the stroke, the first one in order, and no command is lost to it.

Every tagged command carries two optional fields of the protocol, `stroke` (this stroke's id, unique in the process and so in the
session) and `at` (its instant, in ms, FROM THE STROKE'S OWN START). The client and the engine share no clock: only offsets travel.

⛔ WHO HOLDS A COMMAND FOR ITS INSTANT. The ENGINE does, for every tagged command (`juggler/StrokeBirth.js`, `due()`): it keeps the command
until the instant the plan gave it and is born there, however early it arrived. So the client writes a tagged command at most EARLY_MS
before its instant and sleeps only for what is further than that. It used to sleep until the instant and write then: the release of a
click was written when a sleeping client thread woke up, a loaded runner woke it late, and the release reached the page more than 5 s
after the press, when Gecko's transient user activation had run out (the file picker of `<input type=file>` never opened). A command
written early waits in the engine, which does not sleep on a loaded host's schedule; one written late can only be late.

What the client still holds: a PACED command (the pointer's `Pacer` owns its clock and drops the events that are late on purpose) was
already waited for by its caller; and the call returns at the planned end of the gesture (`finish(until_ms)`, a click's last gap).

The keyboard, the pointer and the wheel all send through here; a second copy of the schedule is the defect this replaced.
"""
from __future__ import annotations

import contextlib
import itertools
import time
from typing import Any, Callable, Optional

from . import waiting
from .connection import Interrupted
from .deadline import running

#: One counter for the process: two strokes never share an id, in any session of it.
_IDS = itertools.count(1)

#: How long before its instant a tagged command is written, in ms. The engine keeps it until the instant (StrokeBirth, `due()`), so it
#: needs no earlier than this; the client sleeps only when the instant is further than this away.
#: ⛔ It stays BELOW the engine's cap on an early wait, `MAX_EARLY_WAIT_MS` (juggler/StrokeBirth.js): a command that would wait longer
#: goes out at that deadline, and a release planned 15 s after its press would reach the page at 10 s. The margin is what absorbs the
#: client's timer and the engine's. `tests/test_juggler_contract.py` reads the engine's constant and fails when the two stop agreeing.
EARLY_MS = 5000.0

#: The engine's `MAX_EARLY_WAIT_MS`, mirrored here only so that a test can compare it with the engine's source; nothing reads it at run time.
ENGINE_MAX_EARLY_WAIT_MS = 10000.0


class Stroke:
    """The commands of one gesture, and their replies, collected at the end.

    `now` and `wait` are the owner's clock (seconds): the keyboard and the pointer pass their own, so a test drives a whole gesture
    without waiting for it."""

    def __init__(self, connection, session: Optional[str], *, now: Callable[[], float] = time.monotonic,
                 wait: Callable[[float], None] = time.sleep) -> None:
        self.id = "s%d" % next(_IDS)
        self._c = connection
        self._session = session
        self._now = now
        self._wait = wait
        self.t0 = now()
        #: The latest planned instant, in ms: how long the hand works.
        self._ends = 0.0
        #: One entry per command, in the order sent: (handle or None, the failure it already has, what to do with its result, whether
        #: its failure is the gesture's).
        self._sent: list = []
        #: `Connection.endings` (None for a stand-in that has none), and its count as the stroke begins.
        self._endings = getattr(connection, "endings", None)
        self.began = self._endings(session)[0] if self._endings else 0

    def elapsed_ms(self) -> float:
        """How long this stroke has run on the client's clock."""
        return (self._now() - self.t0) * 1000.0

    def hold_until(self, at_ms: float) -> None:
        """Wait, on the client's clock, until `at_ms` of the stroke; nothing if it has passed.

        This is the client's HOLD. It is for the end of a gesture (a click's last gap), for a command the engine cannot hold, and for the
        part of an instant further than EARLY_MS: a command that is written without waiting does not come through here."""
        self._ends = max(self._ends, at_ms)
        left = self.t0 + at_ms / 1000.0 - self._now()
        if left > 0.0:
            waiting.about_to_wait(False)
            self._wait(left)

    def send(self, method: str, params: dict, at_ms: float, *, paced: bool = False,
             on_result: Optional[Callable[[Any], None]] = None, needed: bool = True) -> None:
        """Send `method` for `at_ms` from the start of the stroke and return without its reply.

        The command carries `stroke` and `at` and is written at once, or EARLY_MS before its instant when that is still ahead: the
        engine holds it until `at_ms` (StrokeBirth), so the client sleeps only for the part of the instant further than EARLY_MS,
        and not at all when none is left. `paced` True means the caller already waited for the instant (the pointer's
        `Pacer` owns its clock and may drop or delay an event on purpose), and none is waited for here. `on_result` receives the reply
        when the stroke ends. `needed` False: what the engine refuses of it fails nothing (the path before a press)."""
        if not paced and at_ms - EARLY_MS > self.elapsed_ms():
            self.hold_until(at_ms - EARLY_MS)
        self._ends = max(self._ends, at_ms)
        params["stroke"] = self.id
        params["at"] = float(at_ms)
        send_async = getattr(self._c, "send_async", None)
        try:
            if send_async is not None:
                self._sent.append((send_async(method, params, self._session), None, on_result, needed))
            else:
                # A stand-in that has only `send` (a test's fake) answers at once: its reply is already here.
                self._sent.append((None, (self._c.send(method, params, session=self._session, timeout=None),), on_result, needed))
        except Exception as failure:  # noqa: BLE001 - raised by `finish`, after the stroke, like a reply's
            self._sent.append((None, failure, None, needed))

    def finish(self, until_ms: Optional[float] = None, *, raising: bool = True) -> None:
        """Collect every reply, in the order sent, and raise the first failure once all are in.

        `until_ms` first lets the stroke run to its planned end (a click's last gap). With `raising` False the failures are taken and
        dropped: the caller is already unwinding from another exception, and a second one would hide it."""
        if until_ms is not None:
            self.hold_until(until_ms)
        if raising:             # a gesture that went through; one the page stopped half way is the caller's time
            running().give(self._ends / 1000.0)
        first: Optional[BaseException] = None
        for handle, held, on_result, needed in self._sent:
            try:
                if isinstance(held, BaseException):
                    raise held
                if handle is not None and self._endings is not None and not handle.done():
                    count, method, params = self._endings(self._session)
                    if count != self.began:
                        # An event ended the waits of this session while the gesture ran, and this command was written after it.
                        raise Interrupted(method, params)
                result = held[0] if handle is None else handle.wait(None)[0]
                if on_result is not None:
                    on_result(result)
            except Exception as failure:  # noqa: BLE001 - the first, in order, is the call's
                if first is None and needed:
                    first = failure
        self._sent = []
        if first is not None and raising:
            raise first

    @classmethod
    @contextlib.contextmanager
    def within(cls, owner, connection, session: Optional[str], *, now: Callable[[], float] = time.monotonic,
               wait: Callable[[float], None] = time.sleep):
        """The stroke of `owner` (its `_stroke` attribute): the one already running, or a new one that ends with the block.

        A gesture made of gestures (a typed text made of key presses) is one stroke: the inner block joins the outer one."""
        if owner._stroke is not None:
            yield owner._stroke
            return
        stroke = owner._stroke = cls(connection, session, now=now, wait=wait)
        try:
            yield stroke
        except BaseException:
            owner._stroke = None
            stroke.finish(raising=False)
            raise
        owner._stroke = None
        stroke.finish()
