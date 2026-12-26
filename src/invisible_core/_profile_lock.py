"""Whether a running browser holds a profile, asked of the lock the browser itself takes on it.

Firefox locks its profile before it reads anything in it, and keeps the lock for as long as it runs
(``toolkit/profile/nsProfileLock.cpp``):

  * on Windows it holds ``parent.lock`` open with no sharing, so nobody else can open the file;
  * elsewhere it holds an ``fcntl`` write lock on ``.parentlock``.

THE FILE SAYS NOTHING, THE LOCK DOES. Firefox never deletes the file, so every profile that ran once has it, after a
crash too; the system drops the lock with the process that took it.

The lock of ``_owned_dirs`` is another one: it says that a directory the core made belongs to a session. A profile the
caller named has none, and the browser that runs on it may not be a session of this package at all.
"""
from __future__ import annotations

import os
import sys

# Fixed at import, as in `_owned_dirs`: a test that stands in for another platform must not change which lock is asked.
_WINDOWS = sys.platform == "win32"
if not _WINDOWS:
    import fcntl

#: The file Firefox locks, inside the profile.
LOCK_NAME = "parent.lock" if _WINDOWS else ".parentlock"


def held_by_a_browser(profile_dir: "str | os.PathLike[str]") -> bool:
    """True when a running browser holds ``profile_dir``.

    False when there is no lock file (a profile no browser has opened yet, or no directory at all) and when the
    filesystem gives no lock: what cannot be asked stops no launch. The question changes nothing: no byte is written and
    the file keeps its time, which Firefox reads to tell a start that crashed."""
    try:
        f = open(os.path.join(os.fspath(profile_dir), LOCK_NAME), "r+b")
    except PermissionError:
        return _WINDOWS                        # no sharing: there the open is the question
    except OSError:
        return False
    with f:
        if _WINDOWS:
            return False
        try:
            fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            return True                        # EAGAIN or EACCES: another process has it
        except OSError:
            return False
        return False                           # taken, and let go with the file
