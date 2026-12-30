"""page-11: the audio prefs a session writes are the declared ones.

The audio prefs are the profile's (sample rate, output latency, stream start delay, channel count): they are written by
the nodes of `prefs.media`, none by `_BASELINE`. The list is pinned exactly, so a new audio pref has to be declared here
on purpose. The `OfflineAudioContext` sum is the one of retail Firefox on every machine: the core writes no audio noise
switch (the engine has no audio noise).

The list is the one page-11 names, in
`docs/decisions/page-11-voices-codecs-branding-and-audio-come-from-the-profile.md`.

The prefs are the ones the core emits, built by `compose_session_prefs`. The negative controls change the state the
composition reads.
"""
from __future__ import annotations

import pytest

from invisible_core import prefs as prefs_module
from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.declare import fixed
from invisible_core.prefs import compose_session_prefs

pytestmark = pytest.mark.unit

#: The audio prefs written by the nodes of `prefs.media`, from the profile. `_BASELINE` holds none.
DECLARED = {
    "media.cubeb.force_sample_rate",
    "zoom.stealth.audio.output_latency_ms",
    "zoom.stealth.audio.start_delay_min_ms",
    "zoom.stealth.audio.start_delay_max_ms",
    "zoom.stealth.audio.max_channel_count",
}
AUDIO = ("zoom.stealth.audio.", "media.cubeb.")
SEEDS = (1, 2, 3, 42, 777, 123456)


def emitted(seed: int, **kw) -> dict:
    return dict(compose_session_prefs(
        generate_profile(seed), locale="en-US", timezone="America/New_York", **kw).prefs)


def violations(prefs: dict) -> list[str]:
    out = []
    audio = {k for k in prefs if k.startswith(AUDIO)}
    if audio != DECLARED:
        out.append(f"the audio prefs a session writes are {sorted(audio)}, declared {sorted(DECLARED)}. Declare the "
                   f"change in DECLARED of this file, with page-11.")
    return out


@pytest.mark.parametrize("seed", SEEDS)
def test_the_audio_prefs_are_the_declared_ones(seed):
    assert violations(emitted(seed)) == []


@pytest.mark.parametrize("seed", SEEDS)
def test_an_opening_of_the_silent_output_takes_the_declared_time(seed):
    """Sheet f554-every-stream-waits: with no stream open, or the card asleep, the silent output takes 100 to 173 ms to
    open. Retail 162 takes 58 to 294 (RetailCaptures bac421788842, notes/audio-output-latency.md)."""
    prefs = emitted(seed)
    assert (prefs["zoom.stealth.audio.start_delay_min_ms"], prefs["zoom.stealth.audio.start_delay_max_ms"]) == (100, 173)


def test_the_baseline_holds_no_audio_entry():
    assert {k for k in prefs_module._BASELINE if k.startswith(AUDIO)} == set()


def test_an_undeclared_audio_pref_is_red():
    prefs = emitted(1)
    prefs["zoom.stealth.audio.something_new"] = 1
    assert len(violations(prefs)) == 1


def test_a_declared_audio_pref_that_is_no_longer_written_is_red():
    prefs = emitted(1)
    del prefs["media.cubeb.force_sample_rate"]
    assert len(violations(prefs)) == 1


def test_the_composition_goes_red_when_the_audio_section_writes_another_pref(monkeypatch):
    extra = fixed("zoom.stealth.audio.extra", 1, source="a node this test adds")
    monkeypatch.setattr(prefs_module, "NODES", prefs_module.NODES + (extra,))
    assert len(violations(emitted(1))) == 1
