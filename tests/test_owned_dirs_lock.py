"""A session's directories are "in use" by a lock, never by pid visibility.

Two processes in different PID namespaces that share the temporary directory
cannot see each other's pids; a sweep that asked the pid removed a live
session's profile (wrapper issue #635: Firefox then reports "Could not find
profile folder"). The owner now holds an OS lock on ``<dir>/.owner.lock`` for
the life of the directory, which the OS drops at any death, SIGKILL included,
and the sweep asks the lock.

The owner in these tests is a real child process. The sweep never looks at its
pid, so a child whose pid the parent could not see behaves as the child here.
"""
from __future__ import annotations

import os
import pathlib
import textwrap

import pytest
from _owner_process import kill, start

from invisible_core import _owned_dirs
from invisible_core._owned_dirs import (LOCK_NAME, owned_dir, release_owned_dir,
                                        sweep_owned_dirs)
from invisible_core.juggler._profile import remove_profile

pytestmark = pytest.mark.unit

PREFIX = "owned_lock_test_"

_CHILD = textwrap.dedent("""
    import sys
    from invisible_core._owned_dirs import owned_dir
    print(owned_dir(sys.argv[1]), flush=True)
    sys.stdin.readline()
""")


@pytest.fixture
def root(tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


def _spawn_owner(root):
    """A child that makes an owned directory under `root` and holds it until
    its stdin closes. Returns (process, pid of the interpreter that holds the
    directory, directory)."""
    env = dict(os.environ, TMP=str(root), TEMP=str(root), TMPDIR=str(root))
    child, pid = start(_CHILD, PREFIX, env=env)
    return child, pid, pathlib.Path(child.stdout.readline().strip())


def test_a_live_owner_whose_pid_cannot_be_seen_keeps_its_directory(root):
    """⛔ KNOWN-BAD (wrapper issue #635): the sweep asked the pid. The child is
    alive and holds its directory; a sweep that sees no such pid at all (what a
    process in another PID namespace sees) must still leave it."""
    child, pid, directory = _spawn_owner(root)
    try:
        assert sweep_owned_dirs((PREFIX,), str(root)) == []
        assert directory.is_dir(), "a live session's directory was swept"
        assert (directory / LOCK_NAME).is_file()
    finally:
        kill(child, pid)


def test_a_killed_owner_s_directory_is_swept(root):
    """The OS drops the lock at a kill (TerminateProcess on Windows), so the
    next sweep removes what the dead owner left (B268)."""
    child, pid, directory = _spawn_owner(root)
    (directory / "places.sqlite").write_bytes(b"x")
    kill(child, pid)

    assert sweep_owned_dirs((PREFIX,), str(root)) == [str(directory)]
    assert not directory.exists()


def test_the_process_that_is_killed_is_the_one_that_holds_the_lock(root):
    """In a venv on Windows `sys.executable` is a launcher in front of the
    interpreter, and `Popen.pid` is the launcher's: killing it leaves the
    interpreter holding the lock for a moment. The directory is named after the
    pid of the interpreter that made it, so that name says which process holds
    the lock; that process is the one the helper kills, and the lock is free
    when the helper returns."""
    child, pid, directory = _spawn_owner(root)
    try:
        assert directory.name.startswith(f"{PREFIX}{pid}_"), (
            f"{directory.name} is held by another process than {pid}, the one that is killed")
        assert not _owned_dirs._owner_gone(str(directory)), "the lock is not held while the owner lives"
    finally:
        kill(child, pid)
    assert _owned_dirs._owner_gone(str(directory)), "the lock is still held after the owner was killed"


def test_a_directory_with_no_lock_file_is_never_touched(root):
    """Made by a release before the lock, or by anything else: never removed,
    whatever pid its name carries."""
    names = [f"{PREFIX}4242_old", f"{PREFIX}99999999_old", f"{PREFIX}nopid"]
    for name in names:
        (root / name).mkdir()
        (root / name / "places.sqlite").write_bytes(b"x")

    assert sweep_owned_dirs((PREFIX,), str(root)) == []
    assert all((root / n / "places.sqlite").exists() for n in names)


def test_a_lock_file_still_being_made_is_left(root):
    """The owner writes its byte after it holds the lock: a lock file with no
    byte is a directory being made, not an owner that is gone."""
    d = root / f"{PREFIX}4242_new"
    d.mkdir()
    (d / LOCK_NAME).write_bytes(b"")

    assert sweep_owned_dirs((PREFIX,), str(root)) == []
    assert d.is_dir()


def test_our_own_directory_is_skipped_and_release_then_remove_works(root):
    mine = owned_dir(PREFIX)
    try:
        assert pathlib.Path(mine).parent == root
        assert pathlib.Path(mine).name.startswith(f"{PREFIX}{os.getpid()}_")
        assert sweep_owned_dirs((PREFIX,), str(root)) == []
        assert os.path.isdir(mine)
    finally:
        release_owned_dir(mine)
    # Released, the lock file closed: the directory goes (Windows cannot delete
    # an open file). With the owner gone from the registry it is also sweepable.
    assert sweep_owned_dirs((PREFIX,), str(root)) == [mine]
    assert not os.path.exists(mine)


def test_remove_profile_on_our_directory_leaves_nothing(root):
    mine = owned_dir(PREFIX)
    (pathlib.Path(mine) / "cookies.sqlite").write_bytes(b"x")

    remove_profile(mine)

    assert os.listdir(root) == []
    remove_profile(mine)                      # twice is harmless, and never raises


def test_a_profile_the_caller_named_has_no_lock_and_is_untouched_by_the_sweep(root):
    theirs = root / f"{PREFIX}4242_theirs"
    theirs.mkdir()

    assert not (theirs / LOCK_NAME).exists()
    assert sweep_owned_dirs((PREFIX,), str(root)) == []
    assert theirs.is_dir()


def test_a_lock_that_cannot_be_taken_on_a_directory_just_made_is_an_error(root, monkeypatch):
    monkeypatch.setattr(_owned_dirs, "_try_lock", lambda f: False)

    with pytest.raises(OSError):
        owned_dir(PREFIX)
    assert os.listdir(root) == [], "the directory was left behind"
