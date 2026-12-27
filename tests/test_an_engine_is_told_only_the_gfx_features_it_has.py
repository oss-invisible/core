"""An engine does not start on the name of a graphics feature it does not have, and the core is run over engines older than its own (a
caller's `binary_path`, the one left in a cache): the launch writes each engine the features its version has, and nothing else moves."""
from __future__ import annotations

import json

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core.data import read
from invisible_core.launch import write_user_js
from invisible_core.prefs import compose_session_prefs

PREF = "zoom.stealth.gfx.feature_status"
#: The one feature Firefox 162 added to widget/GfxInfoFeatureDefs.inc of Firefox 159.
NEW_IN_162 = "WEBRENDER_ANGLE_GL"


def _composed():
    prefs = compose_session_prefs(generate_profile(seed=1), locale="en-US", timezone="Europe/Rome").prefs
    assert NEW_IN_162 + "|" in prefs[PREF]
    return prefs


def _engine(tmp_path, version):
    folder = tmp_path / "engine"
    folder.mkdir()
    if version is not None:
        (folder / "application.ini").write_text("[App]\nName=Firefox\nVersion=%s\n" % version, encoding="utf-8")
    exe = folder / "firefox.exe"
    exe.write_bytes(b"")
    return exe


def _written(out):
    for line in out.read_text(encoding="utf-8").splitlines():
        if line.startswith('user_pref("%s", ' % PREF):
            return json.loads(line.split(", ", 1)[1][: -len(");")])
    raise AssertionError("user.js declares no " + PREF)


def test_an_older_engine_is_not_told_a_feature_that_entered_later(tmp_path):
    prefs = _composed()
    out = write_user_js(tmp_path / "p", prefs, engine=_engine(tmp_path, "159.0.3"))
    assert _written(out).split(",") == [row for row in prefs[PREF].split(",") if not row.startswith(NEW_IN_162 + "|")]


@pytest.mark.parametrize("version", ["162.0.2", "163.0", None], ids=["its-own", "newer", "unreadable"])
def test_an_engine_that_has_every_feature_or_says_no_version_is_told_the_declaration_as_composed(tmp_path, version):
    prefs = _composed()
    out = write_user_js(tmp_path / "p", prefs, engine=_engine(tmp_path, version))
    assert _written(out) == prefs[PREF]


def test_a_feature_that_entered_later_is_a_feature_of_the_table():
    meta = read("win_gfx_devices")["_meta"]
    assert meta["features_since"] == {NEW_IN_162: 162}
    assert set(meta["features_since"]) <= set(meta["features"])
