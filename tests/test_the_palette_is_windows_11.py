"""The declared system palette is Windows 11's (a persona is Windows 11 only).

Highlight and SelectedItem were Windows Server 2022's #0078D7 (Windows 10 lineage); Windows 11 answers rgb(0,120,212), #0078D4. The expected
values are in tests/data/palette_windows_11.json, which names the retail capture they come from (run, RetailCaptures commit, folder, build).
The check is on the table and on the prefs a persona gets, and each pref value must be the capture's colour: the pref's hex is compared with
the capture's rgb(a), so a pref and a capture that disagree cannot both be written down.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.palette import _WIN_LIGHT_COLORS
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

CAPTURE = json.loads((pathlib.Path(__file__).parent / "data" / "palette_windows_11.json").read_text(encoding="utf-8"))
LIGHT = CAPTURE["light"]


def _hex(spec: dict) -> str:
    if "rgba" in spec:
        r, g, b, a = spec["rgba"]
        return "#%02X%02X%02X%02X" % (r, g, b, round(a * 255))
    return "#%02X%02X%02X" % tuple(spec["rgb"])


def test_the_capture_names_its_source():
    src = CAPTURE["source"]
    for key in ("run", "retail_captures_commit", "retail_captures_folder", "build_id", "os"):
        assert src.get(key), key


@pytest.mark.parametrize("name", sorted(LIGHT))
def test_the_data_file_is_consistent(name):
    assert _hex(LIGHT[name]) == LIGHT[name]["pref"]


@pytest.mark.parametrize("name", sorted(LIGHT))
def test_the_light_palette_is_the_windows_11_capture(name):
    assert _WIN_LIGHT_COLORS[name] == LIGHT[name]["pref"]


@pytest.mark.parametrize("name", sorted(LIGHT))
def test_a_persona_gets_the_windows_11_capture_value(name):
    prefs = translate_profile_to_prefs(generate_profile(seed=42), timezone="America/New_York")
    assert prefs[name] == LIGHT[name]["pref"]
