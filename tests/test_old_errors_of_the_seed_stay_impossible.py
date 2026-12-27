"""Three errors of published releases whose condition no longer exists: each test fails if it comes back.

- 0.45.0: some seeds had a Direct3D 10 card, which Windows 11 has no driver for.
- 0.16.0: a seed field of the speech synthesis disagreed with the browser on about one seed in eight.
- the screen of a profile was read from a table of the class of its GPU.
"""
from __future__ import annotations

import json
from pathlib import Path

from invisible_core._fpforge.generate import REGISTRY, generate_profile
from invisible_core import translate_profile_to_prefs

DATA = Path(__file__).resolve().parents[1] / "src" / "invisible_core" / "data" / "machine"
SEEDS = range(200)


def _load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def test_no_seed_draws_a_direct3d_10_card():
    gfx = _load("win_gfx_devices.json")
    left_out = gfx["_meta"]["left_out"]
    retired = {label for label, why in left_out.items() if why.startswith("Direct3D 10 class")}
    assert retired, "the source no longer names the retired cards: the test would pass for nothing"
    drawn = {option["value"] for row in _load("gpu_devices.json")["rows"] for option in row["options"]}
    assert not drawn & retired
    assert not {d["label"] for devices in gfx["by_renderer"].values() for d in devices} & retired
    for renderer in gfx["by_renderer"]:
        # the retired cards read "Direct3D11 vs_4_0" or "vs_4_1": the shader model tells them apart
        assert "Direct3D11 vs_5_0 ps_5_0" in renderer, renderer


def test_no_seed_turns_the_speech_synthesis_of_firefox_off():
    # hardware.speech_available_* are the times of SpeechRecognition.available(), not the synthesis
    assert not [f.key for f in REGISTRY.fields
                if "speech" in f.key and not f.key.startswith("hardware.speech_available_")]
    for seed in SEEDS:
        assert translate_profile_to_prefs(generate_profile(seed), timezone="Europe/Rome").get("media.webspeech.synth.enabled", True) is True, seed


def test_the_screen_of_a_seed_does_not_follow_its_card():
    renderers = list(_load("win_gfx_devices.json")["by_renderer"])
    assert len(renderers) > 1
    for seed in SEEDS[:40]:
        screens = set()
        for renderer in renderers:
            screen = generate_profile(seed, pin={"gpu.renderer": renderer}).screen
            screens.add((screen.width, screen.height, screen.dpr))
        assert len(screens) == 1, (seed, screens)
