#!/usr/bin/env python3
"""Tests of process_sheet.py: gh is a fake function injected, no network; the lock log and the
state files are made in a temporary folder.

Every value that belongs to a workspace (sheets, names, paths, phrases looked for) is read from the
data file fixtures/process_sheet.json of the opened bundle, whose folder is named by the
environment variable SHEET_TOOLS_BUNDLE; the local configuration the tools need is built from the
`config` key of that file in a temporary folder and handed over with SHEET_TOOLS_CONFIG."""
import copy
import datetime
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

BUNDLE_ENV = "SHEET_TOOLS_BUNDLE"


def load_data():
    """The data file of this test, from the opened bundle; a missing variable is an error, never a skip."""
    root = os.environ.get(BUNDLE_ENV)
    if not root:
        raise RuntimeError("%s is not set: it must name the folder of the opened test bundle" % BUNDLE_ENV)
    with open(os.path.join(root, "fixtures", "process_sheet.json"), "r", encoding="utf-8") as f:
        return json.load(f)


D = load_data()


def write_local_config(base):
    """The local configuration of the tools, from D["config"], with every path inside `base`."""
    cfg = copy.deepcopy(D["config"])
    for key in cfg["paths"]:
        cfg["paths"][key] = os.path.join(base, key)
    for repo in cfg["repos"].values():
        repo["clone"] = os.path.join(base, D["repos_dir_name"], os.path.basename(os.path.normpath(repo["clone"])))
    path = os.path.join(base, "local.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    return path


os.environ["SHEET_TOOLS_CONFIG"] = write_local_config(tempfile.mkdtemp())
import process_sheet as p  # noqa: E402

GOOD = (D["good_name"], D["good_email"])
HEAD = "8997c78148b695e840470675b1327a4f50c76f5c"
BASE = "e28be6aad4aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
MERGE = "4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e"
NOW = datetime.datetime(2026, 12, 12, 10, 0, tzinfo=datetime.timezone.utc)
Q = D["questions"]
UNPROVEN = D["unproven"]


def sheet(prs, blocks):
    """blocks: [(heading, [(key, answer, proof)])]; the release block has its own heading."""
    out = [D["sheet_title"], "", D["sheet_release_line"],
           D["sheet_pr_prefix"] + ", ".join(prs), D["sheet_generated"], ""]
    for heading, rows in blocks:
        out += ["## " + heading, "", D["table_header"], "|---|---|---|---|"]
        for i, (k, a, pr) in enumerate(rows, 1):
            out.append("| %d | %s | %s | %s |" % (i, Q[k], a, pr))
        out.append("")
    return "\n".join(out)


def unproven_rows(keys):
    return [(k, UNPROVEN, UNPROVEN) for k in keys]


def commit(sha, author=GOOD, committer=GOOD, msg="fix: a thing"):
    return {"sha": sha, "commit": {"author": {"name": author[0], "email": author[1]},
                                   "committer": {"name": committer[0], "email": committer[1]},
                                   "message": msg}}


def check(name, run, job, conclusion="SUCCESS", status="COMPLETED", wf="ci", done="2026-12-11T10:00:00Z"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion,
            "workflowName": wf, "completedAt": done,
            "detailsUrl": D["details_url_format"] % (run, job)}


REGISTRY = [{"test": D["old_test_id"], "os": ["linux"], "defect": "d", "fix": D["registry_fix_prefix"] + "a" * 40,
             "pr": D["old_pr_ref"], "added": "2026-11-01"}]
REG_PATCH = "\n".join(D["registry_patch_lines"])


class Fake:
    """A fake `run`: answers gh and git calls from tables; records every call."""

    def __init__(self, repo=D["core_repo"], n=406, commits=None, pr=None, files=None, merge_runs=None,
                 merge_commit=None, fail=()):
        self.repo, self.n = repo, n
        self.calls = []
        self.fail = fail
        self.commits = commits if commits is not None else [commit("1" * 40), commit("2" * 40)]
        self.pr = {"number": n, "state": "OPEN", "title": D["pr_title"], "body": "A body.",
                   "author": {"login": D["author_login"]}, "mergedBy": None, "mergeCommit": None, "mergedAt": None,
                   "createdAt": "2026-12-11T08:00:00Z", "headRefOid": HEAD, "headRefName": D["pr_branch"],
                   "baseRefName": "main", "url": "https://github.com/%s/pull/%d" % (repo, n),
                   "statusCheckRollup": [check(D["check_gate"], "100", "200"),
                                         check(D["check_regressions"], "100", "201"),
                                         check(D["check_wrapper"], "100", "202", conclusion="SKIPPED")]}
        self.pr.update(pr or {})
        self.files = files if files is not None else [
            {"filename": D["registry_file"], "additions": 9, "patch": REG_PATCH},
            {"filename": D["script_file"], "additions": 3, "patch": "@@ -1 +1 @@\n+x"}]
        self.merge_runs = merge_runs if merge_runs is not None else []
        self.merge_commit = merge_commit or {"sha": MERGE, "parents": [{"sha": BASE}, {"sha": HEAD}]}

    def __call__(self, argv):
        self.calls.append(list(argv))
        s = " ".join(argv)
        for bad in self.fail:
            if bad in s:
                raise p.CmdError("fake failure: " + s)
        assert "GIT_DIR" not in s
        if argv[:3] == ["gh", "pr", "view"]:
            return json.dumps(self.pr)
        if argv[:2] == ["gh", "api"]:
            path = argv[2]
            if path.endswith("/commits") and "/pulls/" in path:
                half = len(self.commits) // 2
                return json.dumps(self.commits[:half]) + json.dumps(self.commits[half:])  # two pages
            if path.endswith("/files"):
                return json.dumps(self.files)
            if "/actions/runs?event=merge_group" in path:
                return json.dumps({"workflow_runs": self.merge_runs})
            if "/commits/" in path:
                return json.dumps(self.merge_commit)
        if argv[0] == "git":
            if "ls-tree" in argv:
                return D["tree_listing"]
            if "show" in argv and argv[-1] == D["registry_show_target"]:
                return json.dumps(REGISTRY)
        raise p.CmdError("unexpected call: " + s)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.coord = os.path.join(self.tmp, D["coord_dir_name"])
        os.makedirs(self.coord)
        self.path = os.path.join(self.tmp, D["sheet_file_name"])

    def run_sheet(self, text, fake, since=None, newline="\n"):
        with open(self.path, "w", encoding="utf-8", newline="") as f:
            f.write(text.replace("\n", newline))
        argv = [self.path] + (["--since", since] if since else [])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = p.main(argv, run=fake, coord=self.coord, repos_root=os.path.join(self.tmp, D["repos_dir_name"]), now=NOW)
        with open(self.path, "r", encoding="utf-8", newline="") as f:
            self.text = f.read()
        self.rc, self.err = rc, err.getvalue()
        return self.text

    def row(self, key, text=None):
        """(answer, proof) of the row whose question is Q[key]."""
        for ln in (text or self.text).replace("\r\n", "\n").split("\n"):
            c = p.question_sheet.split_cells(ln)
            if len(c) == 4 and c[1] == Q[key]:
                return c[2], c[3]
        raise AssertionError("row %s not found" % key)

    def write(self, rel, text):
        full = os.path.join(self.coord, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return full


class Identity(Base):
    def test_right_identity(self):
        fake = Fake()
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["identity"]))]), fake)
        a, pr = self.row("identity")
        self.assertTrue(a.startswith(D["yes_prefix"]), a)
        self.assertIn(D["identity_two_commits"], a)
        self.assertIn(D["identity_gh_command"], pr)
        self.assertIn(D["identity_good_x2"], pr)
        self.assertTrue(pr.startswith(D["proof_mark_at_now"]))

    def test_wrong_identity(self):
        bad = (D["bad_name"], D["bad_email"])
        fake = Fake(commits=[commit("1" * 40), commit("2" * 40, committer=bad)])
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["identity"]))]), fake)
        a, pr = self.row("identity")
        self.assertTrue(a.startswith(D["no_prefix"]), a)
        self.assertIn(D["identity_bad_committer"], a)
        self.assertIn(D["bad_email"], pr)

    def test_ai_trailer_found(self):
        msg = D["ai_trailer_message"]
        fake = Fake(commits=[commit("1" * 40), commit("3" * 40, msg=msg)])
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["identity"]))]), fake)
        a, pr = self.row("identity")
        self.assertTrue(a.startswith(D["no_prefix"]), a)
        for name in D["ai_names"]:
            self.assertIn(name, a)
        self.assertIn("3333333", a)

    def test_ai_text_in_the_pr_body(self):
        fake = Fake(pr={"body": D["ai_body"]})
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["identity"]))]), fake)
        a, _ = self.row("identity")
        self.assertTrue(a.startswith(D["no_prefix"]) and D["identity_pr_body_text"] in a, a)

    def test_unknown_owner_leaves_the_answer(self):
        fake = Fake(repo=D["unknown_repo"])
        self.run_sheet(sheet([D["unknown_pr_ref"]], [(D["unknown_pr_heading"], unproven_rows(["identity"]))]), fake)
        a, pr = self.row("identity")
        self.assertEqual(a, UNPROVEN)
        self.assertIn(D["identity_undefined"], pr)


class Runs(Base):
    def test_green_on_the_head(self):
        fake = Fake()
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["run", "gate"]))]), fake)
        a, pr = self.row("run")
        self.assertTrue(a.startswith(D["run_yes_start"]), a)
        self.assertIn(D["run_id_text"], pr)
        self.assertIn(HEAD, pr)
        self.assertIn(D["run_two_success"], pr + " " + a)
        a, pr = self.row("gate")
        self.assertTrue(a.startswith(D["yes_prefix"]) and D["gate_job"] in a and D["pr_branch"] in a, a)
        self.assertIn(D["gate_proof_text"], pr)

    def test_red_check_is_a_no(self):
        pr_ = {"statusCheckRollup": [check(D["check_gate"], "100", "200", conclusion="FAILURE"),
                                     check("x", "100", "201")]}
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["run", "gate"]))]), Fake(pr=pr_))
        a, _ = self.row("run")
        self.assertTrue(a.startswith(D["no_prefix"]) and D["run_red_item"] in a, a)
        a, _ = self.row("gate")
        self.assertTrue(a.startswith(D["no_prefix"]), a)

    def test_pending_keeps_the_answer(self):
        pr_ = {"statusCheckRollup": [check(D["check_gate"], "100", "200", status="IN_PROGRESS", conclusion="")]}
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["run", "gate"]))]), Fake(pr=pr_))
        for k in ("run", "gate"):
            a, pr = self.row(k)
            self.assertEqual(a, UNPROVEN)
            self.assertTrue(pr.startswith(p.MARK))


class Merging(Base):
    KEYS = ["opened", "merger", "core", "wrapper", "series"]

    def test_unmerged_pr_keeps_the_merge_rows(self):
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(self.KEYS))]), Fake())
        a, pr = self.row("opened")
        self.assertIn(D["opened_author_text"], a)
        self.assertIn(D["opened_unreadable"], a)
        for k in ("merger", "core", "wrapper", "series"):
            self.assertEqual(self.row(k), (UNPROVEN, UNPROVEN), k)

    def test_merged_core_pr(self):
        pr_ = {"state": "MERGED", "mergedBy": {"login": D["author_login"]}, "mergedAt": "2026-12-12T09:00:00Z",
               "mergeCommit": {"oid": MERGE}}
        runs = [{"id": 555, "name": "ci", "conclusion": "success", "status": "completed"}]
        fake = Fake(pr=pr_, merge_runs=runs)
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(self.KEYS))]), fake)
        a, pr = self.row("merger")
        self.assertIn(D["merged_by_text"], a)
        a, pr = self.row("core")
        self.assertIn(D["parents_two"], a)
        self.assertIn(D["second_parent_is_head"], a)
        self.assertIn(D["queue_run_text"], a)
        self.assertIn("event=merge_group&head_sha=" + MERGE, pr)
        for k in ("wrapper", "series"):
            a, pr = self.row(k)
            self.assertEqual(a, D["not_applicable_core"])
            self.assertIn(D["not_applicable_proof_core"], pr)

    def test_merged_core_pr_without_a_queue_run(self):
        pr_ = {"state": "MERGED", "mergedBy": {"login": D["author_login"]}, "mergedAt": "2026-12-12T09:00:00Z",
               "mergeCommit": {"oid": MERGE}}
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["core"]))]), Fake(pr=pr_))
        a, _ = self.row("core")
        self.assertIn(D["no_queue_run"], a)

    def test_merged_series_pr_with_a_squash(self):
        pr_ = {"state": "MERGED", "mergedBy": {"login": D["author_login"]}, "mergedAt": "2026-12-12T09:00:00Z",
               "mergeCommit": {"oid": MERGE}, "url": D["series_pr_url"]}
        fake = Fake(repo=D["series_repo"], n=9, pr=pr_,
                    merge_commit={"sha": MERGE, "parents": [{"sha": BASE}]})
        self.run_sheet(sheet([D["series_pr_ref"]],
                             [(D["series_pr_heading"], unproven_rows(self.KEYS))]), fake)
        a, _ = self.row("series")
        self.assertIn(D["parents_one"], a)
        self.assertIn(D["not_merge_commit"], a)
        self.assertEqual(self.row("core")[0], D["not_applicable_series"])


class Registry(Base):
    def test_line_with_the_pr_and_a_sha(self):
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["registry"]))]), Fake())
        a, pr = self.row("registry")
        self.assertTrue(a.startswith(D["registry_yes_start"]) and D["registry_yes_pr_line"] in a, a)
        self.assertIn(D["short_pr_ref"], a)
        self.assertIn(D["registry_new_sha"], a)
        self.assertIn("origin/main", pr)

    def test_registry_not_in_the_pr(self):
        fake = Fake(files=[{"filename": D["script_file"], "additions": 3, "patch": "@@ -1 +1 @@\n+x"}])
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["registry"]))]), fake)
        a, _ = self.row("registry")
        self.assertTrue(a.startswith(D["registry_not_in_pr_start"]), a)

    def test_entry_without_the_pr_number(self):
        patch = REG_PATCH.replace(D["short_pr_ref"], D["other_short_pr_ref"])
        fake = Fake(files=[{"filename": D["registry_file"], "additions": 9, "patch": patch}])
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["registry"]))]), fake)
        self.assertTrue(self.row("registry")[0].startswith(D["no_prefix"]))


class Release(Base):
    KEYS = ["l1", "l2", "l3", "orders", "single_check", "to_pm", "lock", "other"]

    def release_sheet(self):
        return sheet([D["pr_ref"]], [(D["release_heading"], unproven_rows(self.KEYS))])

    def test_structure_rows_get_references_only(self):
        lines = [D["state_heading"]] + [D["state_line_format"] % i for i in range(2, 12)]
        lines[3] = D["state_line_diag"]
        lines[5] = D["state_line_queue"]
        lines[7] = D["state_line_not_tag"]
        state = self.write(D["state_file"], "\n".join(lines))
        for i in range(8):
            self.write(D["state_file_nested"] if i == 0 else D["state_file_other_format"] % i, D["state_file_content_format"] % i)
        self.run_sheet(self.release_sheet(), Fake())
        for k in ("l1", "l2", "l3", "orders", "single_check", "to_pm"):
            a, pr = self.row(k)
            self.assertEqual(a, UNPROVEN, k)
            refs = [r for r in pr.split() if r.endswith(tuple("0123456789")) and ".md:" in r]
            self.assertTrue(0 < len(refs) <= 5, (k, pr))
        a, pr = self.row("l1")
        self.assertIn(state + ":4", pr)  # the line naming the tag with the first hint ranks first
        self.assertNotIn(state + ":8", pr)  # the longer version number is not the tag
        self.assertNotIn(D["yes_word"], self.row("l1")[0])

    def test_lock_rows_counted_from_the_log(self):
        log = "\n".join(D["lock_log_lines"]) + "\n"
        self.write(D["lock_log_name"], log)
        self.run_sheet(self.release_sheet(), Fake(), since="2026-12-11")
        a, pr = self.row("lock")
        self.assertEqual(a, UNPROVEN)
        self.assertIn(D["lock_runs_text"], pr)
        self.assertIn(D["lock_docs_text"], pr)
        self.assertIn(D["lock_engine_text"], pr)
        self.assertIn(D["lock_unreadable_text"], pr)
        self.assertIn(D["lock_log_name"], pr)
        self.assertIn(D["lock_no_lock_text"], pr)

    def test_lock_row_without_a_log(self):
        self.run_sheet(self.release_sheet(), Fake())
        a, pr = self.row("lock")
        self.assertEqual(a, UNPROVEN)
        self.assertIn(D["lock_missing_text"], pr)

    def test_other_rows_are_not_touched(self):
        self.run_sheet(self.release_sheet(), Fake())
        self.assertEqual(self.row("other"), (UNPROVEN, UNPROVEN))


class Untouched(Base):
    def test_a_written_cell_is_never_touched(self):
        rows = [("identity", D["written_answer"], D["written_proof"]),
                ("run", UNPROVEN, "a proof written by a person"),
                ("gate", UNPROVEN, UNPROVEN)]
        text = sheet([D["pr_ref"]], [(D["pr_heading"], rows)])
        fake = Fake()
        self.run_sheet(text, fake)
        self.assertEqual(self.row("identity"), (D["written_answer"], D["written_proof"]))
        self.assertEqual(self.row("run"), (UNPROVEN, "a proof written by a person"))
        self.assertTrue(self.row("gate")[0].startswith(D["yes_prefix"]))
        self.assertFalse([c for c in fake.calls if "commits" in " ".join(c) and "pulls" in " ".join(c)])

    def test_second_run_rewrites_only_what_is_still_unproven(self):
        state = self.write(D["state_file"], D["state_content_one"])
        text = sheet([D["pr_ref"]],
                     [(D["pr_heading"], unproven_rows(["identity"])),
                      (D["release_heading"], unproven_rows(["l1"]))])
        self.run_sheet(text, Fake())
        first = self.text
        self.write(D["state_file"], D["state_content_two"])
        fake = Fake()
        self.run_sheet(first, fake)
        self.assertEqual(self.row("identity"), self.row("identity", first))
        self.assertFalse(fake.calls)  # nothing to ask for the answered row
        self.assertIn(state + ":2", self.row("l1")[1])  # the proof of an unanswered row is refreshed

    def test_crlf_and_other_text_survive(self):
        text = sheet([D["pr_ref"]], [(D["pr_heading"], unproven_rows(["identity", "other"]))])
        self.run_sheet(text, Fake(), newline="\r\n")
        self.assertIn("\r\n", self.text)
        self.assertNotIn("\n\n\r", self.text)
        self.assertEqual(self.row("other"), (UNPROVEN, UNPROVEN))
        self.assertTrue(self.text.startswith(D["sheet_title_crlf"]))
        self.assertFalse(os.path.exists(self.path + ".tmp%d" % os.getpid()))

    def test_a_failing_gh_leaves_the_row_and_says_so(self):
        text = sheet([D["pr_ref"]],
                     [(D["pr_heading"], unproven_rows(["identity", "gate"]))])
        self.run_sheet(text, Fake(fail=["/commits"]))
        self.assertEqual(self.row("identity"), (UNPROVEN, UNPROVEN))
        self.assertTrue(self.row("gate")[0].startswith(D["yes_word"]))
        self.assertEqual(self.rc, 1)
        self.assertIn(D["row_left_text"], self.err)

    def test_no_pipes_break_a_row(self):
        fake = Fake(commits=[commit("1" * 40, author=("a|b", D["pipe_author_email"])), commit("2" * 40)])
        self.run_sheet(sheet([D["pr_ref"]],
                             [(D["pr_heading"], unproven_rows(["identity"]))]), fake)
        a, pr = self.row("identity")
        self.assertTrue(a.startswith(D["no_prefix"]))
        self.assertIn("a\\|b", pr)


if __name__ == "__main__":
    unittest.main()
