"""captures/WEBGL_CAPS_REQUEST.json names one retail release and a round, and nothing else.

    {"firefox_version": "159.0", "round": 1}

The retail-webgl-caps workflow runs when this file changes; scripts/retail/webgl_caps_request.py is what its first job runs.
"""
from __future__ import annotations

import json

import pytest

from _retail_scripts import ROOT, load

pytestmark = pytest.mark.unit

request = load("webgl_caps_request")
FILE = ROOT / "captures" / "WEBGL_CAPS_REQUEST.json"


def test_the_committed_request_is_valid_and_names_firefox_159():
    asked = request.load(FILE)
    assert asked == {"firefox_version": "159.0", "round": 1}


@pytest.mark.parametrize("bad", [
    [],
    {"firefox_version": "159.0"},
    {"firefox_version": "159.0", "round": 1, "dpr": [1]},
    {"firefox_version": "159", "round": 1},
    {"firefox_version": "../159.0", "round": 1},
    {"firefox_version": "159.0b1", "round": 1},
    {"firefox_version": "159.0", "round": 0},
    {"firefox_version": "159.0", "round": True},
    {"firefox_version": "159.0", "round": "1"},
])
def test_a_request_that_is_not_one_release_and_a_round_is_refused(bad):
    with pytest.raises(request.RequestError):
        request.validate(bad)


def test_the_script_prints_the_version_for_the_workflow_and_exits_2_on_a_bad_file(tmp_path, capsys):
    assert request.main([str(FILE)]) == 0
    assert "firefox_version=159.0" in capsys.readouterr().out.splitlines()
    bad = tmp_path / "r.json"
    bad.write_text(json.dumps({"firefox_version": "x", "round": 1}), encoding="utf-8")
    assert request.main([str(bad)]) == 2
    assert "WEBGL_CAPS_REQUEST.json" in capsys.readouterr().err
