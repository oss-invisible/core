"""A process the tests watch is told by its pid AND its creation time, never by its pid alone.

A pid is a number, and Windows gives a dead process's number to a new one within a few hundred creations (35 reuses in 600
spawns, measured): a pid that is alive now is another process unless its creation time is the recorded one. The tests that
stand a process in for the engine report the pids of its tree; they record each one's creation time when it is first
reported (the processes are alive then) and, afterwards, count a process as alive only if it is still that one.

`IDENTITY_SOURCE` is the same two functions as source text, for the client programs these tests run: one copy of the logic,
run by the client and by the test.
"""
from __future__ import annotations

import inspect

import psutil


def identify(pids, identities):
    """Records in `identities` the creation time of the process that holds each pid not yet known, at the moment it is reported
    (the processes the tests watch are alive then). A pid that cannot be read is left out: nothing was seen alive under it."""
    for pid in pids:
        if pid not in identities:
            try:
                identities[pid] = psutil.Process(pid).create_time()
            except psutil.Error:
                pass


def alive_identified(pids, identities):
    """The pids of `pids` that hold, now, THE process recorded under them (same creation time) and that is not a zombie.

    A process that is gone, one that cannot be asked about (not the recorded one, and not ours to query), and a pid that was
    never recorded are not alive."""
    found = []
    for pid in pids:
        created = identities.get(pid)
        if created is None:
            continue
        try:
            process = psutil.Process(pid)
            if process.create_time() == created and process.status() != psutil.STATUS_ZOMBIE:
                found.append(pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return found


IDENTITY_SOURCE = inspect.getsource(identify) + "\n\n" + inspect.getsource(alive_identified)
