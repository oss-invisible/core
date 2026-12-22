#!/usr/bin/env python3
"""Tests of sheet_watch.py: it reports a PR once, again when its head or verdict changes, and every merge.

The data of the tests (the reasons, the report phrases looked for, and the local configuration the
tool reads when it is imported) are not in this file: they are read from fixtures/sheet_watch.json
inside the opened test bundle, the folder named by SHEET_TOOLS_BUNDLE.
"""
import atexit
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TOOL_MODULES = ("tools_config", "question_sheet", "question_sheet_legacy", "sheet_gate", "sheet_watch")


def read_fixture(name):
    """The data of the tests: fixtures/<name>.json of the bundle. Without the variable the tests fail."""
    bundle = os.environ.get("SHEET_TOOLS_BUNDLE")
    if not bundle:
        raise RuntimeError("SHEET_TOOLS_BUNDLE is not set: it must name the folder of the opened test bundle")
    with open(os.path.join(bundle, "fixtures", name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def load_tool(name, config):
    """Imports the tool `name` fresh, reading `config` (its paths moved into a temporary folder) as its
    local configuration. Every tool module is dropped from sys.modules first and the variable is put
    back afterwards, so each test file holds its own copy of the tools, with its own configuration,
    whatever other test files run in the same process."""
    root = tempfile.mkdtemp(prefix="sheet-tools-")
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    local = json.loads(json.dumps(config))
    for key in local["paths"]:
        local["paths"][key] = os.path.join(root, "paths", key)
    for key, repo in local["repos"].items():
        repo["clone"] = os.path.join(root, "clones", key)
    path = os.path.join(root, "local.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(local, f)
    with mock.patch.dict(os.environ, {"SHEET_TOOLS_CONFIG": path}):
        for module in TOOL_MODULES:
            sys.modules.pop(module, None)
        tool = importlib.import_module(name)
        sys.modules["question_sheet"].conf()   # read on first use: read it now, under this configuration
    return tool


DATA = read_fixture("sheet_watch")
w = load_tool("sheet_watch", DATA["config"])


def check_from(table):
    return lambda key, num: table.get((key, num), [])


class Step(unittest.TestCase):
    def test_open_pr_reported_once_then_on_change(self):
        state = {}
        prs = {"core": ([{"number": 5, "headRefOid": "a" * 40, "title": "t"}], [])}
        bad = check_from({("core", 5): [DATA["reason_missing_sheet"]]})
        lines = w.step(state, prs, bad)
        self.assertEqual(len(lines), 1)
        self.assertIn(DATA["phrase_open_incomplete"], lines[0])
        self.assertEqual(w.step(state, prs, bad), [])          # nothing new
        prs["core"][0][0]["headRefOid"] = "b" * 40               # new head: reported again
        self.assertEqual(len(w.step(state, prs, bad)), 1)
        lines = w.step(state, prs, check_from({}))               # sheet completed
        self.assertIn(DATA["phrase_open_ready"], lines[0])

    def test_merge_without_sheet_is_reported_once(self):
        state = {}
        prs = {"wrapper": ([], [{"number": 9, "headRefOid": "c" * 40, "mergedAt": "2026-12-11T08:00:00Z", "title": "x"}])}
        bad = check_from({("wrapper", 9): [DATA["reason_no_sheet"]]})
        lines = w.step(state, prs, bad)
        self.assertIn(DATA["phrase_merged_incomplete"], lines[0])
        self.assertEqual(w.step(state, prs, bad), [])

    def test_merge_of_a_reported_open_pr_is_reported(self):
        state = {}
        bad = check_from({("series", 3): [DATA["reason_no_sheet"]]})
        w.step(state, {"series": ([{"number": 3, "headRefOid": "d" * 40}], [])}, bad)
        lines = w.step(state, {"series": ([], [{"number": 3, "headRefOid": "d" * 40}])}, bad)
        self.assertEqual(len(lines), 1)
        self.assertIn(DATA["phrase_merged_incomplete"], lines[0])


class ChangedAfterTheMerge(unittest.TestCase):
    R = [DATA["changed_after_reason"]]

    def test_a_rule_changed_after_the_merge_is_not_a_violation(self):
        merged = "2026-12-11T15:59:20Z"
        after = 1797004999.0   # 2026-12-11T16:03:19Z
        self.assertTrue(w.only_changed_after(self.R, merged, [after]))

    def test_a_rule_changed_before_the_merge_or_an_empty_answer_stays_a_report(self):
        before = 1797004000.0  # 2026-12-11T15:46:40Z
        self.assertFalse(w.only_changed_after(self.R, "2026-12-11T15:59:20Z", [before]))
        empty = [DATA["empty_answer_reason"]]
        self.assertFalse(w.only_changed_after(empty, "2026-12-11T15:59:20Z", [1797004999.0]))


if __name__ == "__main__":
    unittest.main()
