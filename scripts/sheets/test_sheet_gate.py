#!/usr/bin/env python3
"""Tests of sheet_gate.py: which commands are merges of ours, and when a sheet blocks.

The data of the tests (the fake sheets, the commands, the words looked for, and the local
configuration the tool reads when it is imported) are not in this file: they are read from
fixtures/sheet_gate.json inside the opened test bundle, the folder named by SHEET_TOOLS_BUNDLE.
"""
import atexit
import importlib
import io
import json
import os
import sys
import shutil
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


DATA = read_fixture("sheet_gate")
g = load_tool("sheet_gate", DATA["config"])

REAL_PR_INFO = g.pr_info

# The tests fix the start of the short sheets; process_sheet_from() has its own tests.
g.PROCESS_SHEET_FROM = "2026-12-13T00:00:00Z"
NEW = "2026-12-13T09:00:00Z"   # a PR opened after PROCESS_SHEET_FROM
OLD = "2026-12-05T09:00:00Z"   # and one opened before it
ROW = DATA["row_format"]


def sheet(rows):
    head = [DATA["sheet_title_x"], "", DATA["table_header"], "|---|---|---|---|"]
    return "\n".join(head + [ROW.format(n=i + 1, tag=t, ans=a, proof=p) for i, (t, a, p) in enumerate(rows)])


class FindMerges(unittest.TestCase):
    def test_merge_of_each_repo(self):
        self.assertEqual(g.find_merges(DATA["cmd_merge_wrapper"], "."),
                         [("wrapper", 661)])
        self.assertEqual(g.find_merges(DATA["cmd_merge_series"], "."),
                         [("series", 117)])
        self.assertEqual(g.find_merges(DATA["cmd_merge_core_url"], "."),
                         [("core", 399)])

    def test_enqueue_of_the_core(self):
        cmd = DATA["cmd_enqueue_core"]
        self.assertEqual(g.find_merges(cmd, "."), [("core", 400)])

    def test_repo_from_the_clone(self):
        with mock.patch.object(g, "remote_of", return_value=DATA["remote_wrapper"]):
            self.assertEqual(g.find_merges("gh pr merge 5 --merge", DATA["clone_dir"]), [("wrapper", 5)])

    def test_other_commands_and_other_repos_pass(self):
        self.assertEqual(g.find_merges(DATA["cmd_view_wrapper"], "."), [])
        self.assertEqual(g.find_merges("git merge origin/main", "."), [])
        self.assertEqual(g.find_merges(DATA["cmd_merge_other_repo"], "."), [])


class StartOfTheShortSheets(unittest.TestCase):
    """The short sheets start with the publication of a release, read from GitHub; GitHub not
    readable means the old rule, said in NOTES."""
    def setUp(self):
        del g.NOTES[:]

    def run_gh(self, rc=0, stdout="", stderr="", raises=None):
        done = mock.Mock(returncode=rc, stdout=stdout, stderr=stderr)
        run = mock.Mock(side_effect=raises) if raises else mock.Mock(return_value=done)
        with mock.patch.object(g, "PROCESS_SHEET_FROM", None), mock.patch.object(g.subprocess, "run", run):
            return g.process_sheet_from()

    def test_the_published_release_gives_its_time(self):
        self.assertEqual(self.run_gh(0, '{"isDraft": false, "publishedAt": "2026-12-13T05:00:00Z"}'),
                         "2026-12-13T05:00:00Z")
        self.assertEqual(g.NOTES, [])

    def test_a_draft_or_a_missing_release_keeps_the_old_rule_without_a_note(self):
        self.assertIsNone(self.run_gh(0, '{"isDraft": true, "publishedAt": null}'))
        self.assertIsNone(self.run_gh(1, stderr="release not found"))
        self.assertEqual(g.NOTES, [])
        self.assertTrue(g._old_rule("2026-12-20T00:00:00Z", None))

    def test_github_not_readable_keeps_the_old_rule_and_says_so(self):
        self.assertIsNone(self.run_gh(1, stderr="HTTP 502: Bad Gateway"))
        self.assertEqual(len(g.NOTES), 1)
        self.assertIn("HTTP 502", g.NOTES[0])
        self.assertIn(DATA["old_rule_phrase"], g.NOTES[0])
        self.assertIsNone(self.run_gh(raises=OSError(DATA["gh_not_found"])))
        self.assertEqual(len(g.NOTES), 2)

    def test_old_rule_compares_the_pr_date_with_the_start(self):
        self.assertTrue(g._old_rule("2026-12-13T04:59:59Z", "2026-12-13T05:00:00Z"))
        self.assertFalse(g._old_rule("2026-12-13T05:00:00Z", "2026-12-13T05:00:00Z"))
        self.assertFalse(g._old_rule(None, None))

    def test_the_hook_shows_a_note_without_blocking(self):
        data = json.dumps({"tool_name": "Bash", "tool_input": {"command": DATA["cmd_merge_core"]}, "cwd": "."})
        out, err = io.StringIO(), io.StringIO()

        def check(key, num):
            g.NOTES.append(DATA["note_text"])
            return []
        with mock.patch.object(g, "check", side_effect=check), mock.patch.object(sys, "stdin", io.StringIO(data)), \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = g.hook()
        self.assertEqual(code, 0)
        self.assertIn(DATA["note_text"], json.loads(out.getvalue())["systemMessage"])


class LegacyBeforeTheShortSheets(unittest.TestCase):
    """A PR opened before PROCESS_SHEET_FROM with no process sheet is judged by question_sheet_legacy.py,
    and no process sheet is asked; from that date, or with a process sheet, question_sheet.py and the
    process sheet."""
    def setUp(self):
        self.coord = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.coord, ignore_errors=True)
        os.makedirs(os.path.join(self.coord, DATA["stream_dir"], DATA["sheets_dir"]))
        with open(os.path.join(self.coord, DATA["stream_dir"], DATA["sheets_dir"], "core-7.md"), "w", encoding="utf-8") as f:
            f.write(sheet([(DATA["tag_first"], "No", DATA["run_1"])]))
        self.p = mock.patch.object(g, "COORD", self.coord)
        self.p.start()

    def tearDown(self):
        self.p.stop()

    def run_check(self, created):
        with mock.patch.object(g, "pr_info", return_value=(["src/a.py"], "fix/x", created)), \
                mock.patch.object(g, "missing_rows", return_value=([], None)) as miss, \
                mock.patch.object(g, "process_reasons", return_value=([DATA["reason_no_process_sheet"]], set())) as proc:
            reasons = g.check("core", 7)
        return reasons, miss.call_args.kwargs.get("script"), proc.called

    def test_an_old_pr_uses_the_old_skeleton_and_needs_no_process_sheet(self):
        reasons, script, proc_called = self.run_check("2026-12-12T22:00:00Z")
        self.assertEqual(script, g.LEGACY_SCRIPT)
        self.assertFalse(proc_called)
        self.assertEqual(reasons, [])

    def test_a_new_pr_uses_the_new_skeleton_and_the_process_sheet(self):
        reasons, script, proc_called = self.run_check(g.PROCESS_SHEET_FROM)
        self.assertEqual(script, "question_sheet.py")
        self.assertTrue(proc_called)
        self.assertEqual(reasons, [DATA["reason_no_process_sheet"]])


class Check(unittest.TestCase):
    def setUp(self):
        self.coord = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.coord, ignore_errors=True)
        os.makedirs(os.path.join(self.coord, DATA["stream_dir"], DATA["sheets_dir"]))
        self.p = mock.patch.object(g, "COORD", self.coord)
        self.p.start()
        self.info = mock.patch.object(g, "pr_info", return_value=(["src/a.py"], "fix/x", NEW))
        self.info.start()
        # the process questions have their own tests (ProcessCheck)
        self.proc = mock.patch.object(g, "process_reasons", return_value=([], set()))
        self.proc.start()

    def tearDown(self):
        self.p.stop()
        self.info.stop()
        self.proc.stop()

    def write(self, rows):
        with open(os.path.join(self.coord, DATA["stream_dir"], DATA["sheets_dir"], "core-7.md"), "w", encoding="utf-8") as f:
            f.write(sheet(rows))

    def test_no_sheet_blocks(self):
        r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["phrase_no_sheet"], r[0])

    def test_not_proven_or_empty_blocks(self):
        self.write([(DATA["tag_first"], DATA["answer_no_reading"], DATA["proof_test_run"]),
                    (DATA["tag_third_1"], DATA["not_yet"], DATA["not_yet"]),
                    (DATA["tag_third_2"], "No", "")])
        with mock.patch.object(g, "missing_rows", return_value=([], None)):
            r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["question_third_1"], r[0])
        self.assertIn(DATA["question_third_2"], r[0])
        self.assertNotIn(DATA["question_first_comma"], r[0])

    def test_missing_rows_block(self):
        self.write([(DATA["tag_first"], "No", DATA["run_1"])])
        with mock.patch.object(g, "missing_rows", return_value=([DATA["tag_third_3"]], None)):
            r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["question_third_3"], r[0])

    def test_complete_sheet_passes(self):
        self.write([(DATA["tag_first"], "No", DATA["run_1"])])
        with mock.patch.object(g, "missing_rows", return_value=([], None)):
            self.assertEqual(g.check("core", 7), [])

    def put(self, name, text):
        with open(os.path.join(self.coord, DATA["stream_dir"], DATA["sheets_dir"], name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_sheets_named_by_their_header_line_count_together(self):
        header = DATA["sheet_header_p"]
        self.put("patch-a.md", header + sheet([(DATA["tag_first"], "No", DATA["run_1"])]))
        self.put("patch-b.md", DATA["sheet_header_plain"]
                 + sheet([(DATA["tag_third_1"], DATA["not_yet"], "")]))
        self.put("patch-a.skeleton.md", header + sheet([(DATA["tag_third_2"], "", "")]))
        self.assertEqual([os.path.basename(p) for p in g.sheet_paths("core", 7)], ["patch-a.md", "patch-b.md"])
        self.assertEqual([os.path.basename(p) for p in g.sheet_paths("wrapper", 9)], ["patch-a.md"])
        with mock.patch.object(g, "missing_rows", return_value=([], None)):
            r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn("patch-b.md", r[0])
        self.assertIn(DATA["question_third_1"], r[0])

    def test_a_pr_named_only_in_the_text_is_a_hint_not_a_sheet(self):
        self.put("patch-c.md", DATA["sheet_title_plain"] + sheet([(DATA["tag_first"], "No", DATA["proof_with_ref"])]))
        r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["hint_pr_line"], r[0])
        self.assertIn("patch-c.md", r[0])

    def test_an_empty_row_of_a_question_that_no_longer_exists_blocks_nothing(self):
        self.write([(DATA["tag_first"], "No", DATA["run_1"]),
                    (DATA["tag_whatdo_2"], DATA["not_yet"], "")])
        with mock.patch.object(g, "missing_rows", return_value=([], {DATA["tag_first"]})):
            self.assertEqual(g.check("core", 7), [])

    def test_failed_row_check_blocks(self):
        self.write([(DATA["tag_first"], "No", DATA["run_1"])])
        with mock.patch.object(g, "missing_rows", side_effect=RuntimeError("gh down")):
            r = g.check("core", 7)
        self.assertIn(DATA["phrase_blocked"], r[0])


REF = DATA["ref_core"]
OTHER = DATA["ref_wrapper"]
TBD = DATA["not_yet"]


def table(rows):
    """rows: (tag, answer, proof) or (tag, answer, proof, question)."""
    out = [DATA["table_header"], "|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        tag, ans, proof = r[:3]
        out.append("| %d | %s (%s) | %s | %s |" % (i, r[3] if len(r) > 3 else DATA["question_word"], tag, ans, proof))
    return "\n".join(out)


def process_sheet(release_rows, pr_rows, prs=(REF,), sections=None, release=DATA["release_75"]):
    """A process sheet: header, section Release, and a section per PR (pr_rows for the PRs named in
    `sections`, by default REF)."""
    out = [DATA["process_title"] % release, "", "Release: %s" % release, "PR: " + ", ".join(prs), "",
           "## Release", "", table(release_rows), ""]
    for ref in (sections if sections is not None else [REF]):
        out += ["## PR %s" % ref, "", table(pr_rows), ""]
    return "\n".join(out)


REL_SKEL = [(DATA["tag_release_1"], TBD, TBD), (DATA["tag_release_2"], TBD, TBD)]
PR_SKEL = [(DATA["tag_pr_1"], TBD, TBD), (DATA["tag_pr_2"], TBD, TBD)]
REL_DONE = [(t, DATA["yes_answer"], DATA["run_1"]) for t, _, _ in REL_SKEL]
PR_DONE = [(t, DATA["yes_answer"], DATA["run_2"]) for t, _, _ in PR_SKEL]
PATCH_HEAD = DATA["patch_head_fmt"] % REF


class ProcessCheck(unittest.TestCase):
    """The process questions: one sheet with `Release:` per release, or the old patch sheets."""

    def setUp(self):
        self.coord = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.coord, ignore_errors=True)
        os.makedirs(os.path.join(self.coord, DATA["stream_dir"], DATA["sheets_dir"]))
        self.patches = [mock.patch.object(g, "COORD", self.coord),
                        mock.patch.object(g, "pr_info", return_value=(["src/a.py"], "fix/x", NEW)),
                        mock.patch.object(g, "missing_rows", return_value=([], None)),
                        mock.patch.object(g, "process_skeleton",
                                          return_value=process_sheet(REL_SKEL, PR_SKEL))]
        for p in self.patches:
            p.start()
        self.put("patch-a.md", PATCH_HEAD + table([(DATA["tag_first"], "No", DATA["run_1"])]))

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def put(self, name, text):
        with open(os.path.join(self.coord, DATA["stream_dir"], DATA["sheets_dir"], name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_a_complete_process_sheet_passes(self):
        self.put(DATA["file_process_75"], process_sheet(REL_DONE, PR_DONE))
        self.assertEqual(g.check("core", 7), [])

    def test_the_process_sheet_is_not_a_patch_sheet(self):
        self.put(DATA["file_process_75"], process_sheet(REL_DONE, PR_DONE))
        self.assertEqual([os.path.basename(p) for p in g.sheet_paths("core", 7)], ["patch-a.md"])
        self.assertEqual([os.path.basename(p) for p in g.sheet_paths("core", 7, process=True)],
                         [DATA["file_process_75"]])
        self.assertEqual(g.release_of(process_sheet([], [])), DATA["release_75"])
        self.assertIsNone(g.release_of(PATCH_HEAD))

    def test_no_process_sheet_blocks_with_the_command(self):
        r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["phrase_no_process_sheet"], r[0])
        self.assertIn(DATA["process_command"] % REF, r[0])

    def test_old_sheets_with_every_process_row_answered_pass(self):
        rows = [(DATA["tag_first"], "No", DATA["run_1"])] + REL_DONE + PR_DONE
        self.put("patch-a.md", PATCH_HEAD + table(rows))
        self.assertEqual(g.check("core", 7), [])

    def test_old_sheets_split_over_two_patches_count_together(self):
        self.put("patch-a.md", PATCH_HEAD + table([(DATA["tag_first"], "No", DATA["run_1"])] + REL_DONE))
        self.put("patch-b.md", PATCH_HEAD + table(PR_DONE))
        self.assertEqual(g.check("core", 7), [])

    def test_old_sheets_with_a_process_row_missing_or_unproved_block(self):
        rows = [(DATA["tag_first"], "No", DATA["run_1"])] + REL_DONE + PR_DONE[:1]
        self.put("patch-a.md", PATCH_HEAD + table(rows))
        r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["tag_pr_2"], r[0])
        rows = [(DATA["tag_first"], "No", DATA["run_1"])] + REL_DONE + [PR_DONE[0], (DATA["tag_pr_2"], DATA["yes_answer"], TBD)]
        self.put("patch-a.md", PATCH_HEAD + table(rows))
        with mock.patch.object(g, "missing_rows", return_value=([], {DATA["tag_first"]})):
            r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["tag_pr_2"], r[0])

    def test_two_process_sheets_block_with_their_names(self):
        self.put(DATA["file_process_75"], process_sheet(REL_DONE, PR_DONE))
        self.put(DATA["file_process_76"], process_sheet(REL_DONE, PR_DONE, release=DATA["release_76"]))
        r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["file_process_75"], r[0])
        self.assertIn(DATA["file_process_76"], r[0])

    def test_an_empty_row_in_the_section_of_another_pr_does_not_block(self):
        self.put(DATA["file_process_75"], process_sheet(
            REL_DONE, PR_DONE, prs=(REF, OTHER), sections=[REF]) + "\n## PR %s\n\n%s\n" % (
                OTHER, table([(DATA["tag_pr_1"], TBD, ""), (DATA["tag_pr_2"], "", TBD)])))
        self.assertEqual(g.check("core", 7), [])

    def test_a_row_without_proof_or_answer_in_its_sections_blocks(self):
        rel = [REL_DONE[0], (DATA["tag_release_2"], TBD, TBD)]
        pr = [(DATA["tag_pr_1"], DATA["yes_answer"], ""), PR_DONE[1]]
        self.put(DATA["file_process_75"], process_sheet(rel, pr))
        r = g.check("core", 7)
        self.assertEqual(len(r), 2)
        self.assertTrue(any(DATA["phrase_section_release"] in x and DATA["tag_release_2"] in x for x in r), r)
        self.assertTrue(any(DATA["phrase_section_pr"] % REF in x and DATA["tag_pr_1"] in x for x in r), r)

    def test_a_missing_row_or_section_blocks(self):
        self.put(DATA["file_process_75"], process_sheet(REL_DONE[:1], PR_DONE, sections=[]))
        r = g.check("core", 7)
        self.assertEqual(len(r), 2)
        self.assertTrue(any(DATA["phrase_section_release"] in x and DATA["tag_release_2"] in x for x in r), r)
        self.assertTrue(any(DATA["phrase_section_pr"] % REF in x and DATA["tag_pr_1"] in x for x in r), r)

    def test_a_changed_question_blocks(self):
        old = [(t, a, p, DATA["old_question"]) for t, a, p in REL_DONE]
        self.put(DATA["file_process_75"], process_sheet(old, PR_DONE))
        r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["phrase_section_release"], r[0])
        self.assertIn(DATA["changed_row"], r[0])

    def test_a_process_row_left_in_a_patch_sheet_blocks_nothing(self):
        self.put(DATA["file_process_75"], process_sheet(REL_DONE, PR_DONE))
        self.put("patch-a.md", PATCH_HEAD + table([(DATA["tag_first"], "No", DATA["run_1"]),
                                                   (DATA["tag_pr_1"], TBD, TBD)]))
        with mock.patch.object(g, "missing_rows", return_value=([], {DATA["tag_first"]})):
            self.assertEqual(g.check("core", 7), [])

    def test_a_failed_process_check_blocks(self):
        self.put(DATA["file_process_75"], process_sheet(REL_DONE, PR_DONE))
        with mock.patch.object(g, "process_skeleton", side_effect=RuntimeError("question_sheet.py down")):
            r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["phrase_blocked"], r[0])

    def test_a_pr_opened_before_the_date_with_no_process_sheet_keeps_the_old_rule(self):
        # the old sheets have none of the process rows they never had: it passes
        with mock.patch.object(g, "pr_info", return_value=(["src/a.py"], "fix/x", OLD)):
            self.assertEqual(g.check("core", 7), [])
            # the process rows the patch sheets HAVE must be answered
            rows = [(DATA["tag_first"], "No", DATA["run_1"]), REL_DONE[0],
                    (DATA["tag_pr_1"], TBD, TBD), (DATA["tag_pr_2"], DATA["yes_answer"], "")]
            self.put("patch-a.md", PATCH_HEAD + table(rows))
            r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["tag_pr_1"], r[0])
        self.assertIn(DATA["tag_pr_2"], r[0])
        self.assertNotIn(DATA["text_release_1"], r[0])
        self.assertNotIn(DATA["phrase_process_sheet"], r[0])

    def test_the_same_pr_opened_after_the_date_is_blocked(self):
        with mock.patch.object(g, "pr_info", return_value=(["src/a.py"], "fix/x", NEW)):
            r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["phrase_no_process_sheet"], r[0])
        # the date itself is already the new rule; an unknown date is not old
        with mock.patch.object(g, "pr_info", return_value=(["src/a.py"], "fix/x", g.PROCESS_SHEET_FROM)):
            self.assertEqual(len(g.check("core", 7)), 1)
        with mock.patch.object(g, "pr_info", return_value=(["src/a.py"], "fix/x", "")):
            self.assertEqual(len(g.check("core", 7)), 1)

    def test_a_process_sheet_counts_whatever_the_date(self):
        self.put(DATA["file_process_75"], process_sheet(REL_DONE, PR_DONE))
        with mock.patch.object(g, "pr_info", return_value=(["src/a.py"], "fix/x", OLD)):
            self.assertEqual(g.check("core", 7), [])
            # and it is checked: an empty row of it blocks, even for the old PR
            self.put(DATA["file_process_75"], process_sheet(REL_DONE, [PR_DONE[0], (DATA["tag_pr_2"], TBD, TBD)]))
            r = g.check("core", 7)
        self.assertEqual(len(r), 1)
        self.assertIn(DATA["phrase_section_pr"] % REF, r[0])

    def test_the_creation_date_comes_from_gh(self):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            out = mock.Mock(returncode=0, stderr="")
            out.stdout = ('{"headRefName": "fix/x", "createdAt": "%s"}' % OLD) if cmd[1] == "pr" else "a.py\nb.py\n"
            return out
        with mock.patch.object(g.subprocess, "run", side_effect=run):
            self.assertEqual(REAL_PR_INFO("core", 7), (["a.py", "b.py"], "fix/x", OLD))
        self.assertIn("headRefName,createdAt", calls[0])

    def test_the_sections_ignore_spaces_around_the_pr_number(self):
        self.assertEqual(list(g.sections(DATA["sections_input"])), ["", DATA["sections_expected"]])


class ChangedQuestions(unittest.TestCase):
    def test_a_row_answering_the_old_question_of_a_tag_is_changed(self):
        skel = (DATA["changed_skeleton"])
        sheet = (DATA["changed_sheet"])
        self.assertEqual(g.changed_tags(skel, sheet), [DATA["tag_changed"]])


class Hook(unittest.TestCase):
    def run_hook(self, command):
        data = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "."})
        err = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(data)), mock.patch.object(sys, "stderr", err):
            code = g.hook()
        return code, err.getvalue()

    def test_blocked_merge_exits_2(self):
        with mock.patch.object(g, "check", return_value=[DATA["reason_missing_sheet"]]):
            code, err = self.run_hook(DATA["cmd_merge_core"])
        self.assertEqual(code, 2)
        self.assertIn(DATA["reason_missing_sheet"], err)

    def test_complete_merge_and_other_commands_pass(self):
        with mock.patch.object(g, "check", return_value=[]):
            self.assertEqual(self.run_hook(DATA["cmd_merge_core"])[0], 0)
        self.assertEqual(self.run_hook("ls")[0], 0)


if __name__ == "__main__":
    unittest.main()
