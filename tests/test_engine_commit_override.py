"""STEALTH_FIREFOX_COMMIT names the commit the engine-source tests read.

The engine's own repository runs those tests against the tree it just built from
its patch series, whose commit is in no seal and in no engine_port.json. Unset,
the commit is the port declaration's or the seal's, as before.
"""
from __future__ import annotations

import subprocess

import pytest

from _engine_source import EngineSource, EngineSourceMissing

pytestmark = pytest.mark.unit


def _repo(path):
    def git(*args):
        subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        *args], check=True, capture_output=True)

    path.mkdir()
    git("init", "-q")
    (path / "pref.txt").write_text("first\n", encoding="utf-8", newline="\n")  # bytes as written: no machine's autocrlf decides
    git("add", ".")
    git("commit", "-q", "-m", "first")
    (path / "pref.txt").write_text("second\n", encoding="utf-8", newline="\n")
    git("commit", "-q", "-am", "second")
    return subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD~1"], check=True,
                          capture_output=True, text=True).stdout.strip()


def test_the_commit_env_var_is_the_commit_the_engine_is_read_at(tmp_path, monkeypatch):
    first = _repo(tmp_path / "engine")
    monkeypatch.setenv("STEALTH_FIREFOX_SRC", str(tmp_path / "engine"))
    monkeypatch.setenv("STEALTH_FIREFOX_COMMIT", "HEAD~1")
    source = EngineSource.pinned()
    assert source.commit == first, "a rev is resolved to the full sha"
    assert source.unavailable() is None
    assert source.show("pref.txt") == "first\n"


def test_head_is_read_as_the_commit_checked_out(tmp_path, monkeypatch):
    _repo(tmp_path / "engine")
    monkeypatch.setenv("STEALTH_FIREFOX_SRC", str(tmp_path / "engine"))
    monkeypatch.setenv("STEALTH_FIREFOX_COMMIT", "HEAD")
    assert EngineSource.pinned().show("pref.txt") == "second\n"


def test_a_rev_the_repository_lacks_fails_and_names_it(tmp_path, monkeypatch):
    """The caller asked for its own tree: a commit it does not have is red."""
    _repo(tmp_path / "engine")
    monkeypatch.setenv("STEALTH_FIREFOX_SRC", str(tmp_path / "engine"))
    monkeypatch.setenv("STEALTH_FIREFOX_COMMIT", "no-such-rev")
    with pytest.raises(EngineSourceMissing, match="no-such-rev"):
        EngineSource.pinned()


def test_a_commit_asked_for_and_no_source_named_fails(monkeypatch):
    """STEALTH_FIREFOX_COMMIT set, STEALTH_FIREFOX_SRC unset: red, not a skip."""
    monkeypatch.delenv("STEALTH_FIREFOX_SRC", raising=False)
    monkeypatch.setenv("STEALTH_FIREFOX_COMMIT", "HEAD")
    with pytest.raises(EngineSourceMissing, match="STEALTH_FIREFOX_SRC"):
        EngineSource.pinned()


def test_a_commit_asked_for_and_the_source_absent_fails(tmp_path, monkeypatch):
    """STEALTH_FIREFOX_COMMIT set, STEALTH_FIREFOX_SRC naming nothing: red."""
    monkeypatch.setenv("STEALTH_FIREFOX_SRC", str(tmp_path / "not-there"))
    monkeypatch.setenv("STEALTH_FIREFOX_COMMIT", "HEAD")
    with pytest.raises(EngineSourceMissing, match="STEALTH_FIREFOX_SRC"):
        EngineSource.pinned()


def test_without_a_commit_asked_for_and_no_source_the_tests_skip(monkeypatch):
    """No default location exists: with neither variable set the tests skip, and
    the reason says what to set."""
    monkeypatch.delenv("STEALTH_FIREFOX_SRC", raising=False)
    monkeypatch.delenv("STEALTH_FIREFOX_COMMIT", raising=False)
    why = EngineSource.pinned().unavailable()
    assert why and "STEALTH_FIREFOX_SRC" in why, why
