"""`scripts/machine_digest.py`, the digest that a change which must move no value compares before and after.

The digest held here is of a reduced run (200 seeds; the combinations and pins are all of them). It is the same on
Windows and Linux, both in CI, which is what makes two runs comparable. A change that moves a value on purpose updates
it, with the lines that moved (`--entries`) as the reason.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import machine_digest  # noqa: E402
from invisible_core._locale import SessionLocale  # noqa: E402

pytestmark = pytest.mark.unit

#: The build of Firefox a session runs as (`intl.locale.requested`) is told apart from its first language: `de-DE` asks for the
#: build `de`, `it-IT` for `it`, `ja-JP` for `ja`. Only the entries of those languages moved; en-US is its own build.
#: Then every machine got the report period of the mouse and the two prefs of a profile already in use (F508), each with one
#: value for every seed: every section of prefs moved, by those names, and no seed became another machine.
HELD = "64ce059cf4c5eae9535121df6bf6623c821fe3759cb4709535d54462083ae98b"
#: The digest of before those prefs: found again with them taken out (`judge.as_before_the_prefs_added_last`).
BEFORE_THE_PREFS_ADDED_LAST = "6e838736a8697d3b4f4126b4d90d14dc602ddb8938c927bb5b7486fcd2e52bae"
#: The digest of before the build: found again with that one preference written as the first language of the session,
#: and without the prefs added after it.
BEFORE_THE_BUILD = "2458cd8edcf003406617af1a4ab5e2fe67f0437a914970308860cb4154cc4b1a"


@pytest.fixture
def before_the_prefs_added_last(monkeypatch):
    """The prefs added last taken out of both places the digest reads prefs from: each has to be there."""
    judge = machine_digest.judge
    prefs_of, compose = judge._prefs, machine_digest.compose_session_prefs

    def composed(*args, **kwargs):
        made = compose(*args, **kwargs)
        return made._replace(prefs=judge.as_before_the_prefs_added_last(made.prefs))

    monkeypatch.setattr(judge, "_prefs",
                        lambda profile, system: judge.as_before_the_prefs_added_last(prefs_of(profile, system)))
    monkeypatch.setattr(machine_digest, "compose_session_prefs", composed)


def test_the_digest_is_the_one_held_here():
    found = machine_digest.entries(seeds=200)
    sections = machine_digest.digests(found)
    assert machine_digest._sha(sections) == HELD, "the digest moved; the sections are %r" % sections


def test_the_digest_of_before_is_found_without_the_prefs_added_last(before_the_prefs_added_last):
    sections = machine_digest.digests(machine_digest.entries(seeds=200))
    assert machine_digest._sha(sections) == BEFORE_THE_PREFS_ADDED_LAST, "something else moved; the sections are %r" % sections


def test_the_digest_of_before_is_found_with_the_build_written_as_the_first_language(monkeypatch, before_the_prefs_added_last):
    monkeypatch.setattr(SessionLocale, "application_locale",
                        property(lambda locale: locale.firefox_language or locale.primary))
    sections = machine_digest.digests(machine_digest.entries(seeds=200))
    assert machine_digest._sha(sections) == BEFORE_THE_BUILD, "something else moved; the sections are %r" % sections


def test_the_digest_does_not_depend_on_the_order_of_the_entries():
    found = [("s", "b", "2"), ("s", "a", "1")]
    assert machine_digest.digests(found) == machine_digest.digests(found[::-1])


def test_the_digest_sees_a_value_that_moved(monkeypatch):
    before = machine_digest.digests(machine_digest._entries(("seeds", "seed", 1)))
    real = machine_digest.judge._prefs
    monkeypatch.setattr(machine_digest.judge, "_prefs",
                        lambda profile, system: {**real(profile, system), "zoom.stealth.hw_concurrency": 999})
    after = machine_digest.digests(machine_digest._entries(("seeds", "seed", 1)))
    moved = {section for section in before if before[section] != after[section]}
    assert moved == {section for section in before if section != "seeds"}


def test_the_command_prints_every_section_and_writes_the_entries(tmp_path, capsys):
    machine_digest.main(["--seeds", "5", "--jobs", "1", "--entries", str(tmp_path / "entries.txt")])
    printed = [line.rsplit(None, 2)[0].rstrip() for line in capsys.readouterr().out.splitlines()]
    written = (tmp_path / "entries.txt").read_text(encoding="utf-8").splitlines()
    assert printed[-1] == "total" and {"gpu win32 en-US", "seeds linux ja-JP", "session win32 de-DE"} <= set(printed)
    assert sum(1 for line in written if line.startswith("seeds ")) == 5 * 9
