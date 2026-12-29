"""A profile Firefox has never started is launched with `-first-startup`; one it has started is not.

Firefox writes `compatibility.ini` in the profile once, at its first start (toolkit/xre/nsAppRunner.cpp,
WriteVersion), so a profile directory without it has never been started. Firefox's own test of a new profile, the pref
`browser.startup.homepage_override.mstone`, is written only when Firefox opens a window with its own arguments, which
a launch line that names a page (`about:blank`) never does, so the core decides: a new profile gets the flag Firefox's
installer gives it, and Firefox runs FirstStartup before its first window.

No browser starts: the spawn is replaced by a function that records the argv it is given and stops the launch.
"""
from __future__ import annotations

import pytest

from invisible_core.juggler import connection
from _exit_support import a_session_without_a_proxy

FLAG = "-first-startup"
STARTED = "compatibility.ini"


class _Stop(Exception):
    pass


def _argv_of_a_launch(monkeypatch, profile_dir, **kw):
    seen = []

    def spawn(executable, argv, env):
        seen.append(list(argv))
        raise _Stop

    monkeypatch.setattr(connection, "_spawn_windows", spawn)
    monkeypatch.setattr(connection, "_spawn_posix", spawn)
    with pytest.raises(_Stop):
        connection.launch("firefox", str(profile_dir), proxy_command=a_session_without_a_proxy(), **kw)
    assert len(seen) == 1
    return seen[0]


@pytest.mark.unit
def test_a_profile_without_compatibility_ini_is_launched_with_first_startup(monkeypatch, tmp_path):
    argv = _argv_of_a_launch(monkeypatch, tmp_path)
    assert argv.count(FLAG) == 1, "a profile with no %s was launched without %s: %r" % (STARTED, FLAG, argv)


@pytest.mark.unit
def test_a_profile_with_compatibility_ini_is_launched_without_first_startup(monkeypatch, tmp_path):
    (tmp_path / STARTED).write_text("[Compatibility]\n")
    argv = _argv_of_a_launch(monkeypatch, tmp_path)
    assert FLAG not in argv, "a profile with %s was launched with %s: %r" % (STARTED, FLAG, argv)


@pytest.mark.unit
@pytest.mark.parametrize("headless", [True, False])
def test_the_rest_of_the_argv_is_the_same_with_and_without_the_flag(monkeypatch, tmp_path, headless):
    new = tmp_path / "new"
    old = tmp_path / "old"
    new.mkdir()
    old.mkdir()
    (old / STARTED).write_text("[Compatibility]\n")
    extra = ["-some-extra"]
    with_flag = _argv_of_a_launch(monkeypatch, new, headless=headless, argv_extra=extra)
    without = _argv_of_a_launch(monkeypatch, old, headless=headless, argv_extra=extra)
    assert with_flag.count(FLAG) == 1 and FLAG not in without
    with_flag.remove(FLAG)
    # the two profile paths differ by design; everything else is equal
    assert [a for a in with_flag if a != str(new)] == [a for a in without if a != str(old)], (with_flag, without)
    assert without[-1] == "about:blank" and "-silent" not in without
    assert "-juggler-pipe" in without and extra[0] in without
