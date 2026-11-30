"""Directories a process makes for one session, and the lock that says they
are in use.

A session removes its own directories when it ends; one whose owner was killed
never does (B268: measured, a SIGKILLed owner left its 23 MB profile and the
cookie directory of its display behind, and nothing ever looked at them again).
A dead process cannot clean up, so the next one does - and only for what is
provably nobody's.

"In use" is a lock, never a pid. Every directory made here holds a
``.owner.lock`` file, and its owner keeps an exclusive OS lock on it (POSIX
``flock``, Windows ``msvcrt.locking`` on one byte) from the moment the
directory exists until it removes the directory. The OS drops that lock when
the process ends in any way, SIGKILL included, so a lock that can be taken is
an owner that is gone, and one that cannot is an owner at work. A pid says
none of this: two processes in different PID namespaces that share the
temporary directory (a sandbox, ``unshare -p``, two containers with one bound
``/tmp``) cannot see each other's pids, and a sweep that asked the pid removed
a live session's profile. The lock lives on the file, which both namespaces
see. The pid in the name, ``<prefix><pid>_<random>``, is a label for a person
reading the directory and nothing else.

A directory without a ``.owner.lock`` is never touched: it was not made by this
rule, and leaving it costs disk only.

One home for the naming, the lock and the sweep: the profile and the browser's
temporary directory (``juggler._profile.SessionFiles``), the Xauthority
directory of a hidden display (``_headless``) and the staging tree of a
download (``download``) hold and are swept through here.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from typing import Iterable, Optional

# Fixed at import: the lock calls are the ones of the system this runs on, and a
# test that stands in for another platform must not change which are used.
_WINDOWS = sys.platform == "win32"
if _WINDOWS:
    import msvcrt
else:
    import fcntl

#: The file an owner holds a lock on, inside the directory it guards.
LOCK_NAME = ".owner.lock"

#: The locks this process holds, by directory. Our own directories are skipped
#: by this, not by pid.
_held: dict = {}
_held_guard = threading.Lock()


def _key(path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _try_lock(f) -> bool:
    """Take the exclusive lock on the open file without waiting. False when
    another holder has it, or when the system cannot give it."""
    try:
        if _WINDOWS:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock_and_close(f) -> None:
    try:
        if _WINDOWS:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        f.close()
    except OSError:
        pass


def hold_dir(path) -> None:
    """Make ``path`` ours: create its ``.owner.lock``, take the lock, and keep
    it open until ``release_owned_dir``. The byte is written after the lock is
    taken, so a lock file with no byte in it is one still being made, which a
    sweep leaves alone. Raises ``OSError`` when the lock cannot be taken."""
    lock_path = os.path.join(os.fspath(path), LOCK_NAME)
    f = open(lock_path, "w+b")
    try:
        if not _try_lock(f):
            raise OSError("could not take the lock on %s" % lock_path)
        f.write(b"\0")
        f.flush()
    except BaseException:
        _unlock_and_close(f)
        raise
    with _held_guard:
        _held[_key(path)] = f


def release_owned_dir(path) -> None:
    """Let go of the lock on ``path`` and close its file, so that the directory
    can be removed (Windows cannot delete an open file). A directory that is not
    held is a no-op. Never raises."""
    with _held_guard:
        f = _held.pop(_key(path), None)
    if f is not None:
        _unlock_and_close(f)


def owned_dir(prefix: str) -> str:
    """A fresh ``<prefix><pid>_<random>`` directory in the temporary directory,
    readable by its owner only (``mkdtemp``), holding its lock. Raises, with the
    directory removed, when the lock cannot be taken."""
    path = tempfile.mkdtemp(prefix=f"{prefix}{os.getpid()}_")
    try:
        hold_dir(path)
    except BaseException:
        shutil.rmtree(path, ignore_errors=True)
        raise
    return path


def _owner_gone(path: str) -> bool:
    """True only when ``path`` carries a finished lock file whose lock can be
    taken, so its owner is gone. The lock is let go before this returns."""
    lock_path = os.path.join(path, LOCK_NAME)
    try:
        if os.path.getsize(lock_path) == 0:
            return False                       # being made: the owner has not locked yet
        f = open(lock_path, "r+b")
    except OSError:
        return False                           # no lock file: never touched
    taken = _try_lock(f)
    _unlock_and_close(f)
    return taken


def sweep_locked(paths: Iterable) -> list:
    """Remove each directory of ``paths`` whose owner is gone, by its lock:
    ours (held here) and any other that cannot be locked are in use and stay,
    whatever their name says; one with no lock file is never touched. Returns
    what was removed; never raises."""
    removed = []
    for path in paths:
        path = os.fspath(path)
        try:
            with _held_guard:
                if _key(path) in _held:
                    continue
            if os.path.islink(path) or not os.path.isdir(path) or not _owner_gone(path):
                continue
            shutil.rmtree(path, ignore_errors=True)
            if not os.path.exists(path):
                removed.append(path)
        except OSError:
            continue
    return removed


def sweep_owned_dirs(prefixes: Iterable[str], root: Optional[str] = None) -> list:
    """Remove the directories under ``prefixes`` whose owner is gone (the lock
    rule of ``sweep_locked``). Returns what was removed; never raises."""
    root = root or tempfile.gettempdir()
    prefixes = tuple(prefixes)
    try:
        names = os.listdir(root)
    except OSError:
        return []
    return sweep_locked(os.path.join(root, n) for n in names if n.startswith(prefixes))
