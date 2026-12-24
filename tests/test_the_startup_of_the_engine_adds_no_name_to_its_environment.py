"""On Linux the engine is born with every name its startup writes, so that startup adds none to `environ`.

A new name makes glibc (before 2.41) move `environ` while another thread walks it, and the browser dies in `getenv`
(a `getenv` inside libc, `iconv_open`'s, under `g_dbus_address_get_stream_sync` on a GLib pool thread). The names below
were measured on the main process of the engine, as the ones added while it has more than one thread (GitHub run
51598437844 of the series, the engine published as firefox-77 and the candidate after it). The e2e of the wrapper repeats
that measure on the browser; this test holds what the core hands the process.

No browser starts: the spawn is replaced by a function that records the environment it is given and stops the launch.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from invisible_core import _engine_env
from invisible_core.juggler import connection
from _exit_support import a_session_without_a_proxy

pytestmark = pytest.mark.unit

#: Empty is what the engine reads as not set, or what Firefox itself writes there.
EMPTY = (
    "MOZ_APP_SILENT_START", "SELECTABLE_PROFILE_RESET_PATH", "SELECTABLE_PROFILE_RESET_STORE_ID",
    "STEALTHFOX_PINGSENDER_ROUTE", "XRE_PROFILE_PATH", "XRE_PROFILE_LOCAL_PATH", "XRE_START_OFFLINE",
    "XUL_APP_FILE", "XRE_BINARY_PATH", "XRE_RESTARTED_BY_PROFILE_MANAGER", "MOZ_LAUNCHED_CHILD",
    "MOZ_CRASHREPORTER_EVENTS_DIRECTORY", "MOZ_CRASHREPORTER_DATA_DIRECTORY", "MOZ_CRASHREPORTER_PING_DIRECTORY",
)
#: The value Firefox writes.
WRITTEN = {"NO_AT_BRIDGE": "1", "__GL_ALLOW_FXAA_USAGE": "0", "mesa_glthread": "false"}


class _Stop(Exception):
    pass


def _environment_of_a_launch(monkeypatch, tmp_path, platform, headless, env=None):
    seen = []

    def spawn(executable, argv, full_env):
        seen.append(dict(full_env))
        raise _Stop

    monkeypatch.setattr(_engine_env, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(connection, "_spawn_windows", spawn)
    monkeypatch.setattr(connection, "_spawn_posix", spawn)
    with pytest.raises(_Stop):
        connection.launch("firefox", str(tmp_path), proxy_command=a_session_without_a_proxy(), headless=headless,
                          env={"PATH": "/usr/bin"} if env is None else env)
    assert len(seen) == 1
    return seen[0]


@pytest.mark.parametrize("headless", [True, False])
def test_the_process_is_born_with_every_name_its_startup_writes(monkeypatch, tmp_path, headless):
    env = _environment_of_a_launch(monkeypatch, tmp_path, "linux", headless)
    missing = [name for name in EMPTY if name not in env] + [name for name in WRITTEN if name not in env]
    assert not missing, "the engine will add these names while its threads run: %s" % missing
    assert {name: env[name] for name in EMPTY} == dict.fromkeys(EMPTY, "")
    assert {name: env[name] for name in WRITTEN} == WRITTEN
    # gfxPlatform.cpp IsHeadless asks whether the name is there: only a headless session may carry it.
    assert env.get("MOZ_HEADLESS") == ("1" if headless else None)


def test_the_value_of_the_caller_or_the_host_never_wins(monkeypatch, tmp_path):
    carried = {"PATH": "/usr/bin", "XRE_PROFILE_PATH": "/x", "XUL_APP_FILE": "/y", "mesa_glthread": "true",
               "MOZ_HEADLESS": "1", "STEALTHFOX_PINGSENDER_ROUTE": "{}"}
    env = _environment_of_a_launch(monkeypatch, tmp_path, "linux", False, env=carried)
    assert env["XRE_PROFILE_PATH"] == env["XUL_APP_FILE"] == env["STEALTHFOX_PINGSENDER_ROUTE"] == ""
    assert env["mesa_glthread"] == "false" and "MOZ_HEADLESS" not in env


def test_windows_is_given_none_of_them(monkeypatch, tmp_path):
    env = _environment_of_a_launch(monkeypatch, tmp_path, "win32", True)
    assert not [name for name in EMPTY + tuple(WRITTEN) + ("MOZ_HEADLESS",) if name in env], sorted(env)
