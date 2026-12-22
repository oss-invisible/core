"""A Linux session whose home cannot be written still has a cache folder for the engine (#635).

Without one Firefox stops at its "Profile Missing" window: it makes its local data folder under the cache as it starts.
"""
from __future__ import annotations

import os
import sys

import pytest

from invisible_core import _engine_env


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")


@pytest.fixture
def unwritable(tmp_path):
    """A home nothing can be made under, on every system: a path through a regular file."""
    (tmp_path / "file").write_bytes(b"")
    return str(tmp_path / "file" / "home")


def test_a_home_that_cannot_be_written_gets_a_cache_that_can(linux, unwritable):
    env = _engine_env.compose({"HOME": unwritable})
    cache = env["XDG_CACHE_HOME"]
    assert os.path.isdir(cache) and not cache.startswith(unwritable)
    assert env["HOME"] == unwritable
    assert _engine_env.compose(env)["XDG_CACHE_HOME"] == cache, "the second composition of a launch names the same folder"


def test_a_cache_the_caller_names_and_cannot_be_written_is_replaced(linux, unwritable, tmp_path):
    env = _engine_env.compose({"HOME": str(tmp_path), "XDG_CACHE_HOME": os.path.join(unwritable, "c")})
    assert os.path.isdir(env["XDG_CACHE_HOME"])


@pytest.mark.parametrize("named", [True, False])
def test_a_cache_that_can_be_written_stays_the_hosts(linux, tmp_path, unwritable, named):
    raw = {"HOME": str(tmp_path)}
    if named:
        raw = {"HOME": unwritable, "XDG_CACHE_HOME": str(tmp_path / "cache")}
    assert _engine_env.compose(raw).get("XDG_CACHE_HOME") == raw.get("XDG_CACHE_HOME")
