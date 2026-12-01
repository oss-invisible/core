"""page-06: `x-math` resolves to Cambria Math, and the system UI font is Segoe UI.

Two answers a page reads through its fonts, both declared by the core:

  * the generic-family table (`zoom.stealth.fonts.generics`, from
    `profile.GENERICS`): the row `serif|x-math|Cambria Math` is load-bearing.
    Without it the western serif answer wins and every MathML glyph renders in
    Times New Roman, on every host;
  * the system UI font: the family of every `ui.font.*` element that is not a
    form control is `profile.FONT_UI_FAMILY`, the `ui_family` of the retail
    table `system_fonts` (Segoe UI, captured from retail; never typed here). (The CSS keyword
    `system-ui` itself is resolved inside the engine, and has its own gtest in
    the series; what the core declares is this family.)

The prefs are the ones the core emits, built by `compose_session_prefs`. The
negative controls change the table the profile is made from.
"""
from __future__ import annotations

import sys

import pytest

from invisible_core import _retail
from invisible_core._fpforge import generate_profile
from invisible_core._fpforge import profile as profile_module
from invisible_core.prefs import compose_session_prefs

pytestmark = pytest.mark.unit

TABLE = "zoom.stealth.fonts.generics"
SEEDS = (1, 2, 3, 42, 777, 123456)
#: The UI family retail answers: read from its data file, the one place it is written.
UI = _retail.table("system_fonts")["ui_family"]


def emitted(seed: int) -> dict:
    return dict(compose_session_prefs(
        generate_profile(seed), locale="en-US", timezone="America/New_York").prefs)


def generic_rows(prefs: dict) -> dict:
    """`{(generic, lang): family}` from the emitted table."""
    rows = {}
    for line in prefs.get(TABLE, "").splitlines():
        generic, lang, family = line.split("|", 2)
        rows[(generic, lang)] = family
    return rows


def violations(prefs: dict) -> list[str]:
    out = []
    got = generic_rows(prefs).get(("serif", "x-math"))
    if got != "Cambria Math":
        out.append(f"{TABLE} maps serif/x-math to {got!r}, expected 'Cambria Math'. Restore "
                   f"the row 'serif|x-math|Cambria Math' in GENERICS of _fpforge/profile.py.")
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
def test_x_math_is_cambria_math_and_the_ui_font_is_segoe_ui(seed):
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


def test_a_table_without_the_x_math_row_is_red():
    prefs = emitted(1)
    prefs[TABLE] = "\n".join(
        line for line in prefs[TABLE].splitlines() if "x-math" not in line)
    assert any("serif/x-math to None" in v for v in violations(prefs))


def test_a_table_with_another_family_for_x_math_is_red():
    prefs = emitted(1)
    prefs[TABLE] = prefs[TABLE].replace("serif|x-math|Cambria Math",
                                        "serif|x-math|Times New Roman")
    assert any("expected 'Cambria Math'" in v for v in violations(prefs))


def test_a_session_whose_ui_elements_are_not_segoe_ui_is_red():
    prefs = emitted(1)
    for key in [k for k in prefs if k.startswith("ui.font.") and prefs[k] == UI]:
        prefs[key] = "Sans"
    assert any("no ui.font.* element answers the retail UI family" in v for v in violations(prefs))


def test_the_profile_goes_red_when_the_table_loses_the_x_math_row(monkeypatch):
    table = "\n".join(l for l in profile_module.GENERICS.splitlines() if "x-math" not in l)
    monkeypatch.setattr(profile_module, "GENERICS", table)
    assert any("serif/x-math" in v for v in violations(emitted(1)))


def test_the_profile_goes_red_when_the_ui_family_changes(monkeypatch):
    monkeypatch.setattr(profile_module, "FONT_UI_FAMILY", "Sans")
    assert any(repr(UI) in v for v in violations(emitted(1)))


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_the_default_family_is_arial_on_every_host(platform, monkeypatch):
    """`-moz-default` is Windows Firefox's own default family: gfxDWriteFontList::GetDefaultFontForPlatform
    tries Arial first (gfx/thebes/gfxDWriteFontList.cpp:1017-1022 in Firefox 159), the same on every
    Windows machine, so the row is a constant of the table and not of the seed."""
    monkeypatch.setattr(sys, "platform", platform)
    for seed in SEEDS:
        table = emitted(seed)[TABLE]
        assert "-moz-default||Arial" in table.splitlines(), (seed, table)
        assert generic_rows(emitted(seed)).get(("-moz-default", "")) == "Arial"
