"""page-06: the system UI font is Segoe UI, and the core names no family for a CSS generic.

The system UI font is declared by the core: the family of every `ui.font.*` element that is not a form control is
`profile.FONT_UI_FAMILY`, the `ui_family` of the retail table `system_fonts` (Segoe UI, captured from retail; never
typed here). (The CSS keyword `system-ui` itself is resolved inside the engine, and has its own gtest in the series.)

The prefs are the ones the core emits, built by `compose_session_prefs`. The
negative controls change the emitted prefs or the profile.
"""
from __future__ import annotations

import sys

import pytest

from invisible_core import data as core_data
from invisible_core._fpforge import generate_profile
from invisible_core._fpforge import profile as profile_module
from invisible_core.prefs import compose_session_prefs

pytestmark = pytest.mark.unit

SEEDS = (1, 2, 3, 42, 777, 123456)
#: The UI family retail answers: read from its data file, the one place it is written.
UI = core_data.read("system_fonts", core_data.RETAIL)["ui_family"]


def emitted(seed: int, pin: dict = None) -> dict:
    return dict(compose_session_prefs(
        generate_profile(seed, pin=pin), locale="en-US", timezone="America/New_York").prefs)


def violations(prefs: dict) -> list[str]:
    out = []
    ui_names = [k for k in prefs if k.startswith("ui.font.") and not k.endswith(".size")]
    # The three form controls use the dialog family, the others the UI family.
    ui_families = {prefs[k] for k in ui_names}
    if UI not in ui_families:
        out.append(f"no ui.font.* element answers the retail UI family {UI!r} (they answer "
                   f"{sorted(ui_families)}). FONT_UI_FAMILY of _fpforge/profile.py must be "
                   f"the ui_family of the retail table system_fonts.")
    if len(ui_names) < 10:
        out.append(f"only {len(ui_names)} ui.font.* prefs are emitted; the system font "
                   f"surface is missing.")
    return out


@pytest.mark.parametrize("seed", SEEDS)
def test_the_ui_font_is_segoe_ui(seed):
    assert violations(emitted(seed)) == []


def test_the_profile_declares_segoe_ui_as_the_ui_family():
    assert profile_module.FONT_UI_FAMILY == UI
    assert generate_profile(1).font.ui_family == UI


def test_only_the_form_controls_answer_another_family():
    prefs = emitted(1)
    others = {k: v for k, v in prefs.items()
              if k.startswith("ui.font.") and not k.endswith(".size") and v != UI}
    assert 0 < len(others) <= 3, (
        f"ui.font.* elements not answering {UI}: {others}. Only the three form "
        f"controls answer the dialog family.")
    assert set(others.values()) == {generate_profile(1).font.dialog_family}


def test_a_session_whose_ui_elements_are_not_segoe_ui_is_red():
    prefs = emitted(1)
    for key in [k for k in prefs if k.startswith("ui.font.") and prefs[k] == UI]:
        prefs[key] = "Sans"
    assert any("no ui.font.* element answers the retail UI family" in v for v in violations(prefs))


def test_the_profile_goes_red_when_the_ui_family_changes():
    assert any(repr(UI) in v for v in violations(emitted(1, {"font.ui_family": "Sans"})))


def family_prefs(prefs: dict) -> list:
    """The emitted prefs that would answer a CSS family in place of the engine."""
    return sorted(k for k in prefs
                  if k.startswith(("font.name.", "font.name-list.", "font.default.")) or k == "zoom.stealth.fonts.generics")


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_the_core_names_no_family_for_a_css_generic_or_the_default(platform, monkeypatch):
    """Which family answers a CSS generic, and which is the default one, is Firefox's on Windows: the font prefs of its
    all.js, which the engine takes on every host, and Arial (gfxDWriteFontList::GetDefaultFontForPlatform). A family
    named here would be a second answer."""
    monkeypatch.setattr(sys, "platform", platform)
    for seed in SEEDS:
        assert family_prefs(emitted(seed)) == [], seed


@pytest.mark.parametrize("name", ["font.name.serif.x-western", "font.name-list.serif.x-math",
                                  "font.default.ja", "zoom.stealth.fonts.generics"])
def test_a_session_that_names_a_family_is_red(name):
    prefs = emitted(1)
    prefs[name] = "Arial"
    assert family_prefs(prefs) == [name]
