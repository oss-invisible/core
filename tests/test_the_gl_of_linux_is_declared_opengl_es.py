"""page-08: on Linux every session declares Mozilla's `gfx.egl.prefer-gles.enabled`.

ANGLE on Windows gives WebGL an OpenGL ES context. On x86_64 Linux Mozilla asks
EGL for a desktop GL first, and what a page reads then follows the desktop:
`getTranslatedShaderSource` in GLSL, `mediump` precisions no Windows has. The
pref is Mozilla's own switch to ES. It is a fact of every Windows machine, so it
never depends on the seed, and Windows, where nothing reads it, is not told.

The prefs are the ones the core emits, built by the public composition
(`compose_session_prefs`), not a copy of it. The negative controls change the
state the composition reads and prove the check goes red, then put it back.
"""
from __future__ import annotations

import pytest

from invisible_core import prefs as prefs_module
from invisible_core._fpforge import generate_profile
from invisible_core.prefs import compose_session_prefs

pytestmark = pytest.mark.unit

KEY = "gfx.egl.prefer-gles.enabled"
SEEDS = (1, 2, 3, 42, 777, 123456)


def emitted(seed: int, monkeypatch, platform: str = "linux", **kw) -> dict:
    monkeypatch.setattr(prefs_module.sys, "platform", platform)
    return dict(compose_session_prefs(
        generate_profile(seed), locale="en-US", timezone="America/New_York", **kw).prefs)


def violations(prefs: dict) -> list[str]:
    """What is wrong with the GL declaration in the prefs of a Linux session, one line each."""
    if KEY not in prefs:
        return [f"{KEY} is not emitted. Declare it in NODES of prefs/gpu.py, on Linux."]
    if prefs[KEY] is not True:
        return [f"{KEY} is {prefs[KEY]!r}, expected True. Fix it in NODES of prefs/gpu.py; "
                f"a page must never be shown a desktop GL."]
    return []


@pytest.mark.parametrize("seed", SEEDS)
def test_every_session_on_linux_asks_for_opengl_es(seed, monkeypatch):
    assert violations(emitted(seed, monkeypatch)) == []


@pytest.mark.parametrize("flags", [
    {"virtual_display": True},
    {"humanize": True, "survive_hard_kill": True},
    {"preload_newtab": False},
], ids=lambda f: ",".join(f))
def test_no_layer_above_the_fingerprint_changes_it(flags, monkeypatch):
    assert violations(emitted(7, monkeypatch, **flags)) == []


def test_windows_is_not_told(monkeypatch):
    assert KEY not in emitted(1, monkeypatch, platform="win32")


def test_a_prefs_dict_without_the_key_is_red(monkeypatch):
    prefs = emitted(1, monkeypatch)
    del prefs[KEY]
    assert len(violations(prefs)) == 1 and "not emitted" in violations(prefs)[0]


@pytest.mark.parametrize("wrong", [False, "true", 1, None])
def test_a_prefs_dict_with_another_value_is_red(wrong, monkeypatch):
    prefs = emitted(1, monkeypatch)
    prefs[KEY] = wrong
    assert len(violations(prefs)) == 1 and "expected True" in violations(prefs)[0]


def test_the_composition_goes_red_when_the_declaration_is_lost(monkeypatch):
    monkeypatch.setattr(prefs_module, "NODES", tuple(
        node for node in prefs_module.NODES if getattr(node, "name", None) != KEY))
    assert "not emitted" in " ".join(violations(emitted(1, monkeypatch)))
