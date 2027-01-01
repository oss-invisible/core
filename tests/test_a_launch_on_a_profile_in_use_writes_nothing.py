"""A launch on a profile that a running browser holds is refused before it writes anything in it.

A launch writes `user.js` and `persona.json` before it starts the browser. On a profile in use the browser it starts never gets the
profile, but the files were already written: the client of the running browser watches `persona.json` (`persona_file.PersonaWatcher`) and
took the second launch for a person's edit, so the open pages of the FIRST browser changed zone, languages, position and machine, and the
second launch failed at the end of its whole timeout with an error that did not name the cause.

The browser in these tests is a child process that takes the lock Firefox takes on its profile (`toolkit/profile/nsProfileLock.cpp`): on
Windows `parent.lock` open with no sharing, elsewhere `.parentlock` with an `fcntl` write lock. The same refusal against the real engine is
in `tests/test_a_live_change_of_the_persona_reaches_the_pages_of_the_real_engine.py`.
"""
from __future__ import annotations

import importlib
import os
import sys
import tempfile
import textwrap
import types

import pytest
from _exit_support import an_exit
from _module_time import own_time
from _owner_process import kill, start

from invisible_core import SessionGeo, generate_profile, record_session_seed, translate_profile_to_prefs
from invisible_core._locale import SessionLocale, decide_session_locale
from invisible_core.juggler import instance
from invisible_core.launch import build_launch_plan, write_user_js
from invisible_core.persona_file import PERSONA_PREF, persona_pref, values_of_launch, write_persona

pytestmark = pytest.mark.unit

launch_module = importlib.import_module("invisible_core.launch")

SEED = 42
LOCK = "parent.lock" if sys.platform == "win32" else ".parentlock"

#: Takes the lock the way Firefox does, says so, and keeps it until it is killed or its stdin closes.
_BROWSER = textwrap.dedent("""
    import os, sys
    path = sys.argv[1]
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
        create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        create.restype = wintypes.HANDLE
        GENERIC_READ_WRITE, NO_SHARING, CREATE_ALWAYS = 0xC0000000, 0, 2
        held = create(path, GENERIC_READ_WRITE, NO_SHARING, None, CREATE_ALWAYS, 0, None)
        assert held != wintypes.HANDLE(-1).value, ctypes.get_last_error()
    else:
        import fcntl
        held = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)
        fcntl.lockf(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print("held", flush=True)
    sys.stdin.readline()
""")


class Running:
    """A browser that runs on `profile`, as far as its lock says."""

    def __init__(self, profile) -> None:
        self.child, self.pid = start(_BROWSER, str(profile / LOCK))
        assert self.child.stdout.readline().strip() == "held"
        self.ended = False

    def end(self) -> None:
        if not self.ended:
            self.ended = True
            kill(self.child, self.pid)


def _prefs(zone):
    return translate_profile_to_prefs(generate_profile(SEED), locale=SessionLocale.of("en-US"), timezone=zone)


@pytest.fixture
def profile(tmp_path):
    """The profile of a session that is running: what its launch wrote is in it."""
    directory = tmp_path / "profile"
    directory.mkdir()
    (directory / "user.js").write_bytes(b'user_pref("written.by", "the first launch");\n')
    write_persona(directory, values_of_launch(_prefs("America/New_York"), seed=SEED))
    return directory


@pytest.fixture
def running(profile):
    browser = Running(profile)
    yield browser
    browser.end()


@pytest.fixture
def no_wait(monkeypatch):
    """The launch asks once. (`raising=False`: on a core that does not ask, the test fails on what the launch did, not on this name.)"""
    monkeypatch.setattr(launch_module, "PROFILE_WAIT_S", 0.0, raising=False)


def _files(directory) -> dict:
    """Every file of the profile with its bytes. The lock is named and not read: nobody else can open it on Windows."""
    return {str(path.relative_to(directory)): None if path.name == LOCK else path.read_bytes()
            for path in sorted(directory.rglob("*")) if path.is_file()}


def _refused():
    return pytest.raises(RuntimeError, match="already running on the profile")


def test_a_launch_on_a_profile_in_use_is_refused_and_leaves_every_file_as_it_was(profile, running, no_wait):
    before = _files(profile)
    with _refused() as refusal:
        write_user_js(profile, {"written.by": "the second launch"})
    assert str(profile) in str(refusal.value), "the refusal does not name the profile: %s" % refusal.value
    assert _files(profile) == before


def test_the_client_that_drives_the_browser_leaves_the_persona_file_of_a_profile_in_use(profile, running, no_wait, tmp_path, monkeypatch):
    """KNOWN-BAD: `persona.json` was rewritten with the values of the second launch, and the first browser gave them to its open pages."""
    def no_browser(*args, **kwargs):
        raise instance.connection.ProtocolError("a browser was started on a profile that another one holds")

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(instance.connection, "launch", no_browser)
    prefs = dict(_prefs("Asia/Tokyo"), **{PERSONA_PREF: persona_pref(SEED, None, None)})
    before = _files(profile)
    with pytest.raises((RuntimeError, instance.EngineError)) as refusal:
        instance.launch("x", prefs=prefs, profile_dir=str(profile), env={}, exit=None, seed=SEED)
    assert _files(profile) == before, "the second launch wrote in the profile of the browser that runs"
    assert "already running on the profile" in str(refusal.value)


def test_the_seed_record_of_a_profile_in_use_is_not_written(tmp_path, monkeypatch):
    """KNOWN-BAD: a client records the seed before it launches, so a refused launch left `invisible-seed.json` in the profile a browser ran on.
    The profile has no record yet: a browser this package did not start. The record does not wait for the browser, since a client may call
    it on its event loop: the launch that follows waits once and refuses."""
    own_time(monkeypatch, launch_module, sleep=lambda _: pytest.fail("the record waited for the browser"))
    directory = tmp_path / "profile"
    directory.mkdir()
    browser = Running(directory)
    try:
        before = _files(directory)
        record_session_seed(directory, SEED)
        assert _files(directory) == before
    finally:
        browser.end()


def test_the_direct_launch_makes_no_plan_on_a_profile_in_use(profile, running, no_wait, monkeypatch):
    import invisible_core._geo as geo
    monkeypatch.setattr(geo, "prepare_session_geo", lambda *a, **k: SessionGeo(
        "Asia/Tokyo", an_exit("198.51.100.4"), locale=decide_session_locale("en-US")))
    before = _files(profile)
    with _refused():
        build_launch_plan(seed=SEED, profile_dir=profile, timezone="Asia/Tokyo", locale="en-US", binary_path="/fake/firefox")
    assert _files(profile) == before


def test_a_profile_let_go_while_the_launch_waits_is_used(profile, running, monkeypatch):
    """A browser that is closing holds the profile a moment longer than its window: Firefox waits for it, and so does a launch."""
    waits = []

    def the_browser_ends_meanwhile(seconds):
        waits.append(seconds)
        running.end()

    # The clock of `launch` alone, and it stands still: what ends the wait is the browser, never the time.
    monkeypatch.setattr(launch_module, "time", types.SimpleNamespace(monotonic=lambda: 0.0, sleep=the_browser_ends_meanwhile), raising=False)
    write_user_js(profile, {"written.by": "the second launch"})
    assert len(waits) == 1, "the launch did not wait for the browser that was closing"
    assert "the second launch" in (profile / "user.js").read_text(encoding="utf-8")


def test_the_lock_file_a_browser_left_behind_stops_nobody(profile, running, no_wait):
    """Firefox never deletes the file, and a crash cannot: the file says nothing, the lock does."""
    running.end()
    assert (profile / LOCK).is_file()
    write_user_js(profile, {"written.by": "the second launch"})
    assert "the second launch" in (profile / "user.js").read_text(encoding="utf-8")


def test_asking_leaves_the_lock_file_and_the_lock_as_they_were(profile, running, no_wait):
    """Firefox reads the time of the file to tell a start that crashed, and the browser that runs keeps its lock."""
    before = os.stat(profile / LOCK).st_mtime_ns
    for _ in range(2):
        with _refused():
            write_user_js(profile, {"written.by": "the second launch"})
    assert os.stat(profile / LOCK).st_mtime_ns == before
