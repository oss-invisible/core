"""The directories that are this user's alone, on every system, and the ones an earlier core left closed.

POSIX says "this user only" with mode 0700. On Windows the same argument, since CPython 3.12.4 (CVE-2024-4030), writes a protected DACL of
SYSTEM, Administrators and OWNER RIGHTS, and `tempfile.mkdtemp` passes it too. Made from an administrator terminal the owner of such a
directory is the Administrators group, so the same user's next program, not elevated, cannot even read its permissions. So on Windows no mode
is passed and a directory takes what its parent gives it: the places used here are under the user's own %LOCALAPPDATA% and %TEMP%, which are
the user's alone already. `tempfile.mkdtemp` stays where the directory ends with the process that made it.

A directory an earlier core made that way stays closed: nothing rewrites it. `open_dir` gives its caller the sibling to use instead.
"""
from __future__ import annotations

import os
import secrets
import tempfile
from pathlib import Path
from typing import Callable

#: How many names `open_dir` tries. One is enough: the sibling is made by the user it is closed to.
_SIBLINGS = range(2, 10)


def make_user_dir(path, *, parents: bool = False, exist_ok: bool = False) -> None:
    """`path`, for this user alone: `mkdir`, or `makedirs` with `parents`."""
    mode = {} if os.name == "nt" else {"mode": 0o700}
    if parents:
        os.makedirs(path, exist_ok=exist_ok, **mode)
    else:
        Path(path).mkdir(exist_ok=exist_ok, **mode)


def new_kept_dir(prefix: str, parent) -> str:
    """A fresh `<prefix><random>` directory under `parent` whose content STAYS on disk, for any later program of this user to read."""
    if os.name != "nt":
        return tempfile.mkdtemp(prefix=prefix, dir=parent)
    while True:
        path = os.path.join(os.fspath(parent), prefix + secrets.token_hex(4))
        try:
            os.mkdir(path)
        except FileExistsError:
            continue
        return path


def is_closed(path) -> bool:
    """True when `path` is a directory this user may not list."""
    try:
        with os.scandir(path):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


def open_dir(path: Path, holds: Callable[[Path], bool] = Path.exists) -> Path:
    """`path`; when it is closed to this user, the sibling `<name>-2`, `-3`, ... to use instead: the one that already `holds` the content, or else
    the first that is not there or is open."""
    if not is_closed(path):
        return path
    free = None
    for number in _SIBLINGS:
        other = path.with_name("%s-%d" % (path.name, number))
        if is_closed(other):
            continue
        if holds(other):
            return other
        free = free or other
    return free or path
