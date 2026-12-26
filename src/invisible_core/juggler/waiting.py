"""Every wait of a caller's thread, said before it starts.

A consumer that has to know when the thread of a call stops making progress assigns `about_to_wait`: it is called on that thread, right
before the core sleeps, waits for a state of the browser, waits for a reply that has not arrived, or waits for anything else (an exchange
with a proxy, a download, the end of a process; those modules say it through `invisible_core._waits`). The wrapper uses it for the place
of the reply of the running call among the messages of its client: a place is never held across a wait.

⛔ THE HOOK RUNS WITH NO LOCK OF THE CORE HELD, but for the ones written at `about_to_wait`. A consumer that gives up a place delivers
messages, and what is delivered may need the lock. A wait on a condition goes through `Sleeps`, which says it with the condition free,
and a lock that may be busy is taken with `held`, which says the wait for it.
"""
import contextlib
import threading
from typing import Any, Callable, Iterator, Optional


def _nobody(for_reply: bool) -> None:
    """The hook of a consumer that does not ask."""


#: Called before every wait, on the thread that is about to wait. `for_reply` is True when what it waits for is the reply of a command
#: already written, False for anything else (a pause, a state of the page). Assigned by the consumer, read at each wait.
#:
#: ⛔ WITH `for_reply=True` THE REPLY MAY BE THERE ALREADY WHEN THE HOOK RUNS. The reader has its own thread: it can deliver the reply,
#: and run its callbacks, between the look at the reply and the call of the hook, or during it. What a consumer did for THAT reply in a
#: callback of it is then done, and the hook must not undo it: a consumer that takes a place for a reply in its callback does not give
#: that place up here.
#:
#: ⛔ THESE LOCKS OF THE CORE CAN BE HELD WHEN THE HOOK RUNS, and the consumer never asks for them in it:
#: - `LiveState.exclusive`, the gate of the values of the persona file. It stays held across the commands of a context being made and of
#:   a change being applied, which is what it guarantees, so their waits are said with it held;
#: - whatever lock the writer of a command holds (`InjectedScript._scripts_lock`, the gate), on the error branch of a write to an engine
#:   that is already gone (`Connection._engine_is_gone`);
#: - the lock of a job done by one caller at a time (the measurement of an endpoint in `ExitCache.exit_for`, a cached file in
#:   `_cached_asset.machine_lock`, the security state in `_security_state`): the waits of the job are said with it held, and only another
#:   call for the same job asks for it, after saying its own wait.
about_to_wait: Callable[[bool], None] = _nobody


@contextlib.contextmanager
def held(lock: Any) -> Iterator[None]:
    """`with lock`, where the wait for it is said when there is one: the lock is tried first and only a busy one is announced, so a
    call that waits for nothing says nothing. A thread that holds a re-entrant lock already takes it again without a word."""
    if not lock.acquire(blocking=False):
        about_to_wait(False)
        lock.acquire()
    try:
        yield
    finally:
        lock.release()


class Sleeps:
    """The sleeps of one wait on a condition: made before the `with` that holds it, one for each wait, used by its loop.

    The first `sleep` releases the condition, says the wait, takes the condition back and returns WITHOUT SLEEPING: the state may have
    changed while the condition was free, and a notification sent then is lost, so the caller reads the state again before it sleeps.
    From the second call on it is `condition.wait(seconds)`. The calling thread holds the condition ONCE: a level held above would stay
    held while the hook runs.
    """
    __slots__ = ("_condition", "_said")

    def __init__(self, condition: threading.Condition) -> None:
        self._condition = condition
        self._said = False

    def sleep(self, seconds: Optional[float]) -> None:
        if not self._said:
            self._said = True
            self._condition.release()
            try:
                about_to_wait(False)
            finally:
                self._condition.acquire()
            return
        self._condition.wait(seconds)
