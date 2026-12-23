"""A Linux session whose home cannot be written still has a cache folder for the engine (#635).

Without one Firefox stops at its "Profile Missing" window: it makes its local data folder under the cache as it starts.
"""
from __future__ import annotations

import os
import sys

import pytest

from invisible_core import _engine_env
from invisible_core.juggler import connection
from _exit_support import a_session_without_a_proxy

pytestmark = pytest.mark.unit


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")


@pytest.fixture
def unwritable(tmp_path):
    """A home nothing can be made under, on every system: a path through a regular file."""
    (tmp_path / "file").write_bytes(b"")
    return str(tmp_path / "file" / "home")


class _Stop(Exception):
    pass


@pytest.fixture
def born_with(monkeypatch):
    """The environment `connection.launch` starts the process with, for the raw one it is handed. The spawn is the seam."""
    seen = {}

    def spawn(executable, argv, env):
        seen["env"] = dict(env)
        raise _Stop()

    monkeypatch.setattr(connection, "_spawn_posix", spawn)
    monkeypatch.setattr(connection, "_spawn_windows", spawn)

    def run(raw):
        with pytest.raises(_Stop):
            connection.launch("/bin/firefox", "/tmp/profile", env=raw, proxy_command=a_session_without_a_proxy())
        return seen["env"]

    return run


def test_a_home_that_cannot_be_written_gets_a_cache_that_can(linux, born_with, unwritable):
    env = born_with({"HOME": unwritable})
    cache = env["XDG_CACHE_HOME"]
    assert os.path.isdir(cache) and not cache.startswith(unwritable)
    assert env["HOME"] == unwritable
    assert born_with(env)["XDG_CACHE_HOME"] == cache, "a launch handed an environment already made names the same folder"


def test_a_cache_the_caller_names_and_cannot_be_written_is_replaced(linux, born_with, unwritable, tmp_path):
    env = born_with({"HOME": str(tmp_path), "XDG_CACHE_HOME": os.path.join(unwritable, "c")})
    assert os.path.isdir(env["XDG_CACHE_HOME"]) and not env["XDG_CACHE_HOME"].startswith(unwritable)


@pytest.mark.parametrize("named", [True, False])
def test_a_cache_that_can_be_written_stays_the_hosts(linux, born_with, tmp_path, unwritable, named):
    raw = {"HOME": str(tmp_path)}
    if named:
        raw = {"HOME": unwritable, "XDG_CACHE_HOME": str(tmp_path / "cache")}
    assert born_with(raw).get("XDG_CACHE_HOME") == raw.get("XDG_CACHE_HOME")


def test_composing_an_environment_makes_no_folder(linux, tmp_path):
    named = tmp_path / "cache-of-the-host"
    env = _engine_env.compose({"HOME": str(tmp_path), "XDG_CACHE_HOME": str(named)})
    assert env["XDG_CACHE_HOME"] == str(named) and not named.exists()
