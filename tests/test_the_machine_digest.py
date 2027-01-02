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
import invisible_core.prefs.session as session_prefs  # noqa: E402
from invisible_core._fpforge.profile import VOICES  # noqa: E402
from invisible_core._locale import SessionLocale  # noqa: E402
from invisible_core._windows_voices import ITALIAN_ADDED  # noqa: E402

pytestmark = pytest.mark.unit

#: The build of Firefox a session runs as (`intl.locale.requested`) is told apart from its first language: `de-DE` asks for the
#: build `de`, `it-IT` for `it`, `ja-JP` for `ja`. Only the entries of those languages moved; en-US is its own build.
#: Then every machine got the report period of the mouse and the two prefs of a profile already in use (F508), each with one
#: value for every seed, and lost the glyph coverage ladder, which the engine no longer reads (its pref, and
#: `font.alpha_ladder` in the profile): every section moved, by those names, and no seed became another machine.
#: Then the table of the Windows versions was taken again for Firefox 162, the engine of the 80: the profile holds the
#: version, so the profile section moved. With the table of 159 put back the digest before it is found, so no other
#: value moved. The tests below read the digests of before with that table.
#: Then F554: every opening of the silent output with no stream open or the card asleep takes the time of a card, drawn
#: between 100 and 173 ms, where retail takes 58 to 294 (oss-invisible/RetailCaptures bac421788842,
#: notes/audio-output-latency.md), so the two ends of that time went from 137 and 552 ms to those, the same for every
#: machine: the profile and the prefs sections moved. With the two ends of before put back (`before_the_stream_wait`)
#: the digest before them is found.
#: Then F557: a session declares the voices a Windows of its language holds (`_windows_voices`, read from the image of
#: each language), where it declared the list of an en-US Windows with Italian added for Italian and the English one for
#: every other language: the prefs of de-DE, ja-JP and it-IT moved, en-US and the profile did not. With the lists of before
#: put back (`before_the_voices_of_windows`) the digest before them is found.
#: Then the core declared the rollout of Firefox that streams a fetch upload, which the first page reads: one pref, the same
#: for every machine, so only the prefs section moved. With it taken out (`before_the_upload_streaming_rollout`) the digest
#: before it is found.
#: Then the pref that made the DevTools debugger return before attaching went with the engine's guard: one pref, true for
#: every machine, so only the prefs section moved. With it put back (`before_the_forced_detach_went`) the digest before it is
#: found.
HELD = "3c55b87a8ec2fff0452c1a02d1a48625a1cfe42351c6f2dfb58ab20215cd6bde"
#: The digest of before the forced detach went, found with its pref put back.
BEFORE_THE_FORCED_DETACH_WENT = "b9a00e215abf2aee222151591bdc7d3c5b4c6a79448b49e704cb8ff6817b9e06"
#: The digest of before that rollout, found with its pref taken out.
BEFORE_THE_UPLOAD_STREAMING = "016ff23ea4fe1b679fee5afb6fe8574b8a2f2a8f27b3950fc8ab244b3750dafa"
#: The digest of before F557, found with the lists of voices of before put back in every session.
BEFORE_THE_VOICES = "23e8b3805fbf1f5e5560da75120403b1e7d5fdc6f929af10dcafa16ffb3bdc67"
#: The digest of before F554, found with the two ends of before put back in every profile.
BEFORE_THE_STREAM_WAIT = "2971018f8564da8eed2743abef0542dd093f12753722adb248f49dc8979a7974"
#: The digest of before those prefs: found again with them taken out (`judge.as_before_the_prefs_added_last`). The code
#: that drew the ladder is gone, so it is taken on the tree of before with only the ladder taken out.
BEFORE_THE_PREFS_ADDED_LAST = "094ab6a46e8ab6e72d6a74a85f9128d7f811282d7b9bb70c5ea06668d438701a"
#: The digest of before the build: found again with that one preference written as the first language of the session,
#: and without the prefs added after it. Taken on the tree of before in the same way.
BEFORE_THE_BUILD = "a5a185d99520115081d11a67d23c1a78fb65115eb15ca91f1053cd003e06cc30"


@pytest.fixture
def before_the_forced_detach_went(monkeypatch):
    """The pref of the forced detach put back in both places the digest reads prefs from. Not with
    `before_the_prefs_added_last`, which puts it back too."""
    judge = machine_digest.judge
    prefs_of, compose = judge._prefs, machine_digest.compose_session_prefs

    def composed(*args, **kwargs):
        made = compose(*args, **kwargs)
        return made._replace(prefs=judge.with_the_forced_detach(made.prefs))

    monkeypatch.setattr(judge, "_prefs",
                        lambda profile, system: judge.with_the_forced_detach(prefs_of(profile, system)))
    monkeypatch.setattr(machine_digest, "compose_session_prefs", composed)


@pytest.fixture
def before_the_upload_streaming_rollout(monkeypatch):
    """The pref of the upload streaming rollout taken out of both places the digest reads prefs from. Not with
    `before_the_prefs_added_last`, which has it in it."""
    judge = machine_digest.judge
    prefs_of, compose = judge._prefs, machine_digest.compose_session_prefs

    def composed(*args, **kwargs):
        made = compose(*args, **kwargs)
        return made._replace(prefs=judge.without_the_upload_streaming_rollout(made.prefs))

    monkeypatch.setattr(judge, "_prefs",
                        lambda profile, system: judge.without_the_upload_streaming_rollout(prefs_of(profile, system)))
    monkeypatch.setattr(machine_digest, "compose_session_prefs", composed)


@pytest.fixture
def before_the_voices_of_windows(monkeypatch):
    """The lists a session declared before F557, put back where every pref of the voices is composed: the Italian one for
    Italian, the English one for every other language. A pin stays the pin."""
    monkeypatch.setattr(session_prefs, "voices_for",
                        lambda tag: ",".join(ITALIAN_ADDED) if tag.startswith("it") else VOICES)


@pytest.fixture
def before_the_stream_wait(monkeypatch):
    """The two ends of the opening of the silent output as they were before F554, put back where every profile is built,
    so that the profile and the prefs made from it both have them: each has to be a field of the profile."""
    generator = machine_digest.generate
    build = generator.build

    def of_before(registry, values):
        ends = machine_digest.judge.STREAM_WAIT_OF_BEFORE
        assert set(ends) <= set(values), "not fields of the profile: %r" % (set(ends) - set(values))
        return build(registry, {**values, **ends})

    monkeypatch.setattr(generator, "build", of_before)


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


@pytest.mark.usefixtures("before_the_forced_detach_went")
def test_the_digest_of_before_is_found_with_the_forced_detach():
    sections = machine_digest.digests(machine_digest.entries(seeds=200))
    assert machine_digest._sha(sections) == BEFORE_THE_FORCED_DETACH_WENT, "something else moved; the sections are %r" % sections


@pytest.mark.usefixtures("before_the_forced_detach_went", "before_the_upload_streaming_rollout")
def test_the_digest_of_before_is_found_without_the_upload_streaming_rollout():
    sections = machine_digest.digests(machine_digest.entries(seeds=200))
    assert machine_digest._sha(sections) == BEFORE_THE_UPLOAD_STREAMING, "something else moved; the sections are %r" % sections


@pytest.mark.usefixtures("before_the_forced_detach_went", "before_the_upload_streaming_rollout", "before_the_voices_of_windows")
def test_the_digest_of_before_is_found_with_the_voices_of_before():
    sections = machine_digest.digests(machine_digest.entries(seeds=200))
    assert machine_digest._sha(sections) == BEFORE_THE_VOICES, "something else moved; the sections are %r" % sections


@pytest.mark.usefixtures("before_the_forced_detach_went", "before_the_upload_streaming_rollout", "before_the_voices_of_windows",
                         "before_the_stream_wait")
def test_the_digest_of_before_is_found_with_the_stream_wait_of_before():
    sections = machine_digest.digests(machine_digest.entries(seeds=200))
    assert machine_digest._sha(sections) == BEFORE_THE_STREAM_WAIT, "something else moved; the sections are %r" % sections


@pytest.mark.usefixtures("windows_versions_of_159", "before_the_voices_of_windows", "before_the_stream_wait")
def test_the_digest_of_before_is_found_without_the_prefs_added_last(before_the_prefs_added_last):
    sections = machine_digest.digests(machine_digest.entries(seeds=200))
    assert machine_digest._sha(sections) == BEFORE_THE_PREFS_ADDED_LAST, "something else moved; the sections are %r" % sections


@pytest.mark.usefixtures("windows_versions_of_159", "before_the_voices_of_windows", "before_the_stream_wait")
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
