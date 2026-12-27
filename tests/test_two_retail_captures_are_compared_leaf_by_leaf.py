"""A port reads what changed for a page from scripts/retail/capture_diff.py, over the runs of the two releases.

A comparison that misses a leaf says "nothing changed" about a value a page reads, so what is held here is that every
kind of change is printed: a value, a type, an item that appears or goes, a name added to a list.
"""
from __future__ import annotations

import json

import pytest

from _retail_scripts import load

pytestmark = pytest.mark.unit

diff = load("capture_diff")

OLD = {"surface.a": {"same": 1, "value": "x", "type": 1, "gone": True},
       "surface.list": ["a", "b"], "surface.row": [1, 2]}
NEW = {"surface.a": {"same": 1, "value": "y", "type": True},
       "surface.list": ["a", "b", "c"], "surface.row": [1, 3], "surface.new": {}}


def test_every_kind_of_change_is_one_line_with_its_path():
    found = {path: (a, b) for path, a, b in diff.differences(OLD, NEW)}
    assert found == {
        "surface.a|value": ("x", "y"),
        "surface.a|type": (1, True),
        "surface.a|gone": (True, diff.ABSENT),
        "surface.list": ({"length": 2, "only_old": []}, {"length": 3, "only_new": ["c"]}),
        "surface.row[1]": (2, 3),
        "surface.new": (diff.ABSENT, {}),
    }


def test_equal_captures_print_no_difference_and_exit_0(tmp_path, capsys):
    raw = tmp_path / "dpr1.json"
    raw.write_text(json.dumps({"format": "host-gate/1", "meta": {}, "items": OLD}), encoding="utf-8")
    folder = tmp_path / "capture"
    folder.mkdir()
    (folder / "items.json").write_text(json.dumps(OLD), encoding="utf-8")
    assert diff.main([str(raw), str(folder)]) == 0
    assert capsys.readouterr().out == "3 items, 0 differences\n"


def test_a_change_is_printed_and_exits_1(tmp_path, capsys):
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text(json.dumps(OLD), encoding="utf-8")
    new.write_text(json.dumps(NEW), encoding="utf-8")
    assert diff.main([str(old), str(new)]) == 1
    out = capsys.readouterr().out
    assert 'surface.a|value: "x" -> "y"' in out and "4 items, 6 differences" in out


def test_a_file_that_is_no_capture_is_refused_and_says_so(tmp_path, capsys):
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    assert diff.main([str(empty), str(empty)]) == 2
    assert "holds no items" in capsys.readouterr().err


def test_two_long_strings_are_shown_where_they_part():
    old = "A" * 200 + "xyz" + "A" * 200
    new = "A" * 200 + "xqz" + "A" * 200
    text = diff.line("control.rects|data", old, new)
    assert "first difference at 201" in text and "xyz" in text and "xqz" in text and len(text) < 250


def test_the_differences_are_counted_by_family():
    found = diff.differences({"surface.audio": {"a": 1, "b": 2}, "control.rects": "x", "control.arcs": "y"},
                             {"surface.audio": {"a": 3, "b": 4}, "control.rects": "z", "control.arcs": "y"})
    assert diff.families(found) == ["  control.rects: 1 item(s)", "  surface.audio: 1 item(s)"]
