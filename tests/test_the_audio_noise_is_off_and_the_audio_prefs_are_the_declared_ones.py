"""page-11: audio noise is off by default, and the audio prefs are the declared ones.

`zoom.stealth.audio.fp_noise` is False in every session: an `OfflineAudioContext`
sum with noise is a sign of tampering on Windows, and without the noise the
value is the one every real Firefox gives. The other audio prefs are the
profile's (sample rate, output latency, channel count): they are written outside
`_BASELINE`, by the nodes of `prefs.media`. Both lists are pinned exactly, so a new audio
pref has to be declared here on purpose.

The two lists are the ones page-11 names, in
`docs/decisions/page-11-voices-codecs-branding-and-audio-come-from-the-profile.md`
of the branch `docs/rules-in-repo`: line 7, "Sample rate, output latency and
channel count come from the declared prefs (`zoom.stealth.audio.*`)", and line 8,
"`zoom.stealth.audio.fp_noise` is `False` by default".

The prefs are the ones the core emits, built by `compose_session_prefs`. The
negative controls change the state the composition reads.
"""
from __future__ import annotations

import pytest

from invisible_core import prefs as prefs_module
from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.declare import fixed
from invisible_core.prefs import compose_session_prefs

pytestmark = pytest.mark.unit

NOISE = "zoom.stealth.audio.fp_noise"
#: The audio entries declared in `_BASELINE`: the noise switch, and only it.
IN_THE_BASELINE = {NOISE}
#: The audio entries written outside `_BASELINE`, by the nodes of `prefs.media`, from the profile.
OUTSIDE_THE_BASELINE = {
    "media.cubeb.force_sample_rate",
    "zoom.stealth.audio.output_latency_ms",
    "zoom.stealth.audio.start_delay_min_ms",
    "zoom.stealth.audio.start_delay_max_ms",
    "zoom.stealth.audio.max_channel_count",
}
SEEDS = (1, 2, 3, 42, 777, 123456)


def emitted(seed: int, **kw) -> dict:
    return dict(compose_session_prefs(
        generate_profile(seed), locale="en-US", timezone="America/New_York", **kw).prefs)


def violations(prefs: dict) -> list[str]:
    out = []
    if prefs.get(NOISE) is not False:
        out.append(f"{NOISE} is {prefs.get(NOISE, 'missing')!r}, expected False. The audio "
                   f"noise is off by default; fix _BASELINE of prefs.")
    audio = {k for k in prefs if k.startswith(("zoom.stealth.audio.", "media.cubeb."))}
    outside = audio - set(prefs_module._BASELINE)
    if outside != OUTSIDE_THE_BASELINE:
        out.append(f"the audio prefs written outside _BASELINE are {sorted(outside)}, "
                   f"declared {sorted(OUTSIDE_THE_BASELINE)}. Declare the change in "
                   f"OUTSIDE_THE_BASELINE of this file, with page-11.")
    return out


@pytest.mark.parametrize("seed", SEEDS)
def test_the_noise_is_off_and_the_audio_prefs_are_the_declared_ones(seed):
    assert violations(emitted(seed)) == []


def test_the_baseline_holds_exactly_the_declared_audio_entries():
    audio = {k for k in prefs_module._BASELINE if k.startswith("zoom.stealth.audio.")}
    assert audio == IN_THE_BASELINE


def test_a_session_with_the_noise_on_is_red():
    prefs = emitted(1)
    prefs[NOISE] = True
    assert len(violations(prefs)) == 1 and "expected False" in violations(prefs)[0]


@pytest.mark.parametrize("off_by_type", [0, "false", None])
def test_only_the_boolean_false_counts_as_off(off_by_type):
    prefs = emitted(1)
    prefs[NOISE] = off_by_type
    assert any("expected False" in v for v in violations(prefs))


def test_an_undeclared_audio_pref_is_red():
    prefs = emitted(1)
    prefs["zoom.stealth.audio.something_new"] = 1
    assert any("written outside _BASELINE" in v for v in violations(prefs))


def test_a_declared_audio_pref_that_is_no_longer_written_is_red():
    prefs = emitted(1)
    del prefs["media.cubeb.force_sample_rate"]
    assert any("written outside _BASELINE" in v for v in violations(prefs))


def test_the_composition_goes_red_when_the_baseline_turns_the_noise_on(monkeypatch):
    monkeypatch.setitem(prefs_module._BASELINE, NOISE, True)
    assert any("expected False" in v for v in violations(emitted(1)))


def test_the_composition_goes_red_when_the_audio_section_writes_another_pref(monkeypatch):
    extra = fixed("zoom.stealth.audio.extra", 1, source="a node this test adds")
    monkeypatch.setattr(prefs_module, "NODES", prefs_module.NODES + (extra,))
    assert any("written outside _BASELINE" in v for v in violations(emitted(1)))
