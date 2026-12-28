"""`node:<tree path>[#<title>]` is the row kind of the regression registry for Juggler's node tests (`*.test.mjs`, run with `node --test`): `check`
resolves the file in the checkout (the tree path, or the one `<folder>/src/<tree path>` of a patch series) and wants `os` ["linux"]; `candidate`
reads the junit-node file of that test file (all its cases, or the one titled); `prove` runs the file with the real `node` on the parent of the fix,
with the test and the ES modules it imports from its own folder copied from the head, and the row is proved only by a testcase that FAILED BY
ASSERTION. The repository is a toy one built in tmp_path, laid out like the series (`automation/juggler/src/juggler/...`). `node` is on the PATH
(GitHub's runners have it); no network."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_regressions.py"
REPO = "oss-invisible/core"
SRC = "automation/juggler/src/juggler"
TREE_PATH = "juggler/tests/value.test.mjs"
RULE = "Rule: ci-14 regression registry"


def _load():
    spec = importlib.util.spec_from_file_location("ci_regressions_node_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


reg = _load()


def git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@users.noreply.github.com"}
    return subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def base(repo, sha):
    """main of the repository is at `sha`, as in the checkout of a pull request: what comes after it is the change."""
    git(repo, "update-ref", "refs/remotes/origin/main", sha)


def put(repo, rel, text):
    path = Path(repo) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def row(test, fix=None, repo=REPO, **kw):
    base = {"test": test, "os": ["linux"], "why_os": "the node junit of a candidate exists for Linux only", "defect": "the value was one",
            "fix": "%s@%s" % (repo, fix or "a" * 40), "pr": "%s#1" % repo, "added": "2026-12-10"}
    base.update(kw)
    return base


def out_lines(out):
    return [ln for ln in out.splitlines() if ln.startswith("FAIL ")]


# -------------------------------------------------------------------- check


def run_check(tmp_path, capsys, rows, root):
    registry = tmp_path / "r.json"
    registry.write_text(json.dumps(rows), encoding="utf-8")
    code = reg.main(["check", "--registry", str(registry), "--root", str(root), "--python", sys.executable])
    return code, capsys.readouterr().out


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "checkout"
    put(root, "juggler/tests/direct.test.mjs", "export {};\n")
    put(root, SRC + "/tests/value.test.mjs", "export {};\n")
    put(root, "other/node_modules/pkg/src/juggler/tests/value.test.mjs", "export {};\n")
    return root


def test_a_node_row_whose_file_is_the_tree_path_is_green(tmp_path, capsys, checkout):
    code, out = run_check(tmp_path, capsys, [row("node:juggler/tests/direct.test.mjs")], checkout)
    assert code == 0, out
    assert "OK ci_regressions check: 1 row(s)" in out


def test_a_node_row_whose_file_is_under_a_src_folder_of_the_series_is_green(tmp_path, capsys, checkout):
    code, out = run_check(tmp_path, capsys, [row("node:" + TREE_PATH + "#the value is two")], checkout)
    assert code == 0, out


def test_a_node_row_whose_file_is_nowhere_is_red(tmp_path, capsys, checkout):
    code, out = run_check(tmp_path, capsys, [row("node:juggler/tests/missing.test.mjs")], checkout)
    assert code == 1
    (line,) = out_lines(out)
    assert "juggler/tests/missing.test.mjs is not a file of the checkout, and no file <folder>/src/juggler/tests/missing.test.mjs is" in line
    assert line.endswith(RULE)


def test_a_node_row_whose_file_is_under_two_src_folders_is_red(tmp_path, capsys, checkout):
    put(checkout, "second/src/" + TREE_PATH, "export {};\n")
    code, out = run_check(tmp_path, capsys, [row("node:" + TREE_PATH)], checkout)
    assert code == 1
    (line,) = out_lines(out)
    assert "is ambiguous: 2 files match" in line and SRC + "/tests/value.test.mjs" in line and "second/src/" + TREE_PATH in line


def test_a_node_row_that_is_not_linux_only_is_red(tmp_path, capsys, checkout):
    for os_value in (["linux", "windows"], ["windows"]):
        code, out = run_check(tmp_path, capsys, [row("node:juggler/tests/direct.test.mjs", os=os_value, why_os="a reason")], checkout)
        assert code == 1, os_value
        assert any('a node: row must have os ["linux"]' in ln for ln in out_lines(out)), out


def test_a_node_row_with_no_os_is_red(tmp_path, capsys, checkout):
    bare = row("node:juggler/tests/direct.test.mjs")
    del bare["os"], bare["why_os"]
    code, out = run_check(tmp_path, capsys, [bare], checkout)
    assert code == 1
    assert any('a node: row must have os ["linux"]' in ln for ln in out_lines(out)), out


def test_a_node_row_that_is_linux_only_without_a_why_is_red(tmp_path, capsys, checkout):
    bare = row("node:juggler/tests/direct.test.mjs")
    del bare["why_os"]
    code, out = run_check(tmp_path, capsys, [bare], checkout)
    assert code == 1
    assert any("'why_os' is missing or empty" in ln for ln in out_lines(out)), out


def test_a_new_node_row_carries_no_red_on_old(tmp_path, capsys, checkout):
    main = tmp_path / "m.json"
    main.write_text("[]", encoding="utf-8")
    registry = tmp_path / "r.json"
    registry.write_text(json.dumps([row("node:juggler/tests/direct.test.mjs", red_on_old="oss-invisible/core/actions/runs/1", red_kind="test-on-base")]),
                        encoding="utf-8")
    code = reg.main(["check", "--registry", str(registry), "--main-registry", str(main), "--root", str(checkout), "--python", sys.executable])
    out = capsys.readouterr().out
    assert code == 1
    assert any("a new row carries red_on_old and red_kind" in ln for ln in out_lines(out)), out


@pytest.mark.parametrize("test", ["node:x.txt", "node:", "node:a b.mjs", "node:juggler/x.test.mjs#"])
def test_a_node_id_of_another_shape_is_not_a_test_id(tmp_path, capsys, checkout, test):
    code, out = run_check(tmp_path, capsys, [row(test)], checkout)
    assert code == 1
    assert any("is not a test id" in ln and "node:<path>[#<title>]" in ln for ln in out_lines(out)), out


def test_the_ids_of_pytest_rows_leave_a_node_row_out(tmp_path, capsys):
    registry = tmp_path / "r.json"
    registry.write_text(json.dumps([row("node:" + TREE_PATH), row("tests/test_x.py::test_y", os=["linux"])]), encoding="utf-8")
    code = reg.main(["ids", "--registry", str(registry), "--os", "linux", "--kind", "pytest"])
    assert code == 0
    assert capsys.readouterr().out.split() == ["tests/test_x.py::test_y"]


# -------------------------------------------------------------------- candidate


def junit_node(junit_dir, tree_path, cases):
    """cases: [(name, "passed" | "failed" | "skipped")], written as `node --test --test-reporter=junit` writes them."""
    body = []
    for name, outcome in cases:
        inner = {"passed": "", "failed": '<failure type="testCodeFailure" message="boom">boom</failure>',
                 "skipped": '<skipped message="not run"/>'}[outcome]
        body.append('<testcase name="%s" time="0.001" classname="test" file="/x/%s">%s</testcase>' % (name, tree_path, inner))
    put(junit_dir, "linux/junit-node/%s.xml" % tree_path, '<?xml version="1.0"?><testsuites>%s</testsuites>' % "".join(body))


def run_candidate(tmp_path, capsys, rows, os_name="linux"):
    registry = tmp_path / "r.json"
    registry.write_text(json.dumps(rows), encoding="utf-8")
    code = reg.main(["candidate", "--registry", str(registry), "--junit-dir", str(tmp_path / "junit"), "--os", os_name])
    return code, capsys.readouterr().out


def test_a_node_row_is_green_when_every_case_of_its_junit_file_passed(tmp_path, capsys):
    junit_node(tmp_path / "junit", TREE_PATH, [("the value is two", "passed"), ("the value is a number", "passed")])
    code, out = run_candidate(tmp_path, capsys, [row("node:" + TREE_PATH)])
    assert code == 0, out
    assert "OK ci_regressions candidate: 1 regression test(s) passed for linux" in out


def test_a_node_row_is_red_when_a_case_of_its_file_failed(tmp_path, capsys):
    junit_node(tmp_path / "junit", TREE_PATH, [("the value is two", "passed"), ("the value is a number", "failed")])
    code, out = run_candidate(tmp_path, capsys, [row("node:" + TREE_PATH)])
    assert code == 1
    (line,) = out_lines(out)
    assert "it did not pass in this candidate (failed" in line


def test_a_node_row_is_red_when_a_case_was_skipped(tmp_path, capsys):
    junit_node(tmp_path / "junit", TREE_PATH, [("the value is two", "skipped")])
    code, out = run_candidate(tmp_path, capsys, [row("node:" + TREE_PATH + "#the value is two")])
    assert code == 1
    assert "it did not pass in this candidate (skipped" in out_lines(out)[0]


def test_a_node_row_is_red_when_its_junit_file_is_missing(tmp_path, capsys):
    junit_node(tmp_path / "junit", "juggler/tests/other.test.mjs", [("the value is two", "passed")])
    code, out = run_candidate(tmp_path, capsys, [row("node:" + TREE_PATH)])
    assert code == 1
    (line,) = out_lines(out)
    assert "no result in this candidate" in line and TREE_PATH in line


def test_a_node_row_is_red_when_the_title_is_not_in_its_junit_file(tmp_path, capsys):
    junit_node(tmp_path / "junit", TREE_PATH, [("the value is two", "passed")])
    code, out = run_candidate(tmp_path, capsys, [row("node:" + TREE_PATH + "#a title nobody wrote")])
    assert code == 1
    assert "no result in this candidate" in out_lines(out)[0]


def test_a_title_selects_one_case_of_the_file(tmp_path, capsys):
    junit_node(tmp_path / "junit", TREE_PATH, [("the value is two", "passed"), ("the value is a number", "failed")])
    code, out = run_candidate(tmp_path, capsys, [row("node:" + TREE_PATH + "#the value is two")])
    assert code == 0, out
    code, out = run_candidate(tmp_path, capsys, [row("node:" + TREE_PATH + "#the value is a number")])
    assert code == 1 and "it did not pass" in out_lines(out)[0]


def test_a_node_row_does_not_read_the_junit_file_of_another_path_that_ends_alike(tmp_path, capsys):
    """`x.test.mjs` must not be satisfied by the junit of `deeper/x.test.mjs`."""
    junit_node(tmp_path / "junit", "deeper/value.test.mjs", [("the value is two", "passed")])
    code, out = run_candidate(tmp_path, capsys, [row("node:value.test.mjs")])
    assert code == 1 and "no result in this candidate" in out_lines(out)[0]


def test_a_node_row_is_not_judged_on_windows(tmp_path, capsys):
    junit_node(tmp_path / "junit", "juggler/tests/other.test.mjs", [("x", "passed")])
    code, out = run_candidate(tmp_path, capsys, [row("node:" + TREE_PATH)], os_name="windows")
    assert code == 0, out
    assert "0 regression test(s) passed for windows" in out


# -------------------------------------------------------------------- prove


THING_OLD = "export const VALUE = 1;\n"
THING_NEW = "export const VALUE = 2;\n\nexport function double(x) {\n  return 2 * x;\n}\n"

TESTS = """\
import test from 'node:test';
import assert from 'node:assert/strict';
import { VALUE } from '../Thing.mjs';

test('the value is two (not one).', () => {
  assert.equal(VALUE, 2);
});

test('the value is a number', () => {
  assert.equal(typeof VALUE, 'number');
});
"""


@pytest.fixture
def toy(tmp_path):
    """c1: Thing.mjs has VALUE = 1 (the defect). c2: the fix, VALUE = 2 and `double`. c3: the tests, in the head only.
    Returns (repo, {"parent": c1, "fix": c2, "head": c3})."""
    repo = tmp_path / "toy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, SRC + "/Thing.mjs", THING_OLD)
    put(repo, "README.md", "toy\n")
    c1 = commit(repo, "the defect")
    base(repo, c1)
    put(repo, SRC + "/Thing.mjs", THING_NEW)
    c2 = commit(repo, "the fix")
    put(repo, SRC + "/tests/value.test.mjs", TESTS)
    c3 = commit(repo, "the tests")
    return repo, {"parent": c1, "fix": c2, "head": c3}


def run_prove(repo, capsys, rows):
    tmp = Path(repo).parent
    (tmp / "r.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp / "m.json").write_text("[]", encoding="utf-8")
    code = reg.main(["prove", "--registry", str(tmp / "r.json"), "--main-registry", str(tmp / "m.json"), "--repo", REPO,
                     "--root", str(repo), "--python", sys.executable, "--junit", str(tmp / "prove.xml")])
    return code, capsys.readouterr().out


def junit_cases(repo):
    import xml.etree.ElementTree as ET
    return {c.get("name"): [ch.tag for ch in c] for c in ET.parse(Path(repo).parent / "prove.xml").getroot().iter("testcase")}


def worktrees(repo):
    return [ln for ln in git(repo, "worktree", "list", "--porcelain").splitlines() if ln.startswith("worktree ")]


def test_a_node_test_that_fails_by_assertion_on_the_parent_of_its_fix_is_proved(toy, capsys):
    repo, c = toy
    test = "node:" + TREE_PATH + "#the value is two (not one)."
    code, out = run_prove(repo, capsys, [row(test, c["fix"])])
    assert code == 0, out
    assert "OK %s: it fails by assertion on the parent %s (as required)" % (test, c["parent"][:12]) in out
    assert junit_cases(repo) == {test: []}
    assert len(worktrees(repo)) == 1, "the temporary worktree is removed"


def test_a_node_row_without_a_title_is_proved_by_any_test_of_the_file_that_fails_by_assertion(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("node:" + TREE_PATH, c["fix"])])
    assert code == 0, out
    assert "it fails by assertion on the parent" in out


def test_a_node_test_whose_path_is_in_the_tree_without_a_src_folder_is_proved(tmp_path, capsys):
    repo = tmp_path / "toy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, "Thing.mjs", THING_OLD)
    c1 = commit(repo, "the defect")
    base(repo, c1)
    put(repo, "Thing.mjs", THING_NEW)
    c2 = commit(repo, "the fix")
    put(repo, "tests/value.test.mjs", TESTS)
    commit(repo, "the tests")
    code, out = run_prove(repo, capsys, [row("node:tests/value.test.mjs#the value is two (not one).", c2)])
    assert code == 0, out
    assert "it fails by assertion on the parent %s" % c1[:12] in out


def test_a_node_test_that_passes_on_the_parent_is_red(toy, capsys):
    repo, c = toy
    test = "node:" + TREE_PATH + "#the value is a number"
    code, out = run_prove(repo, capsys, [row(test, c["fix"])])
    assert code == 1
    (line,) = out_lines(out)
    assert "this test does not prove the defect: it passes on the parent of its fix %s" % c["fix"][:12] in line
    assert line.endswith(RULE) and ". Fix: " in line
    assert junit_cases(repo) == {test: ["failure"]}


def test_a_title_keeps_a_test_that_passes_from_hiding_behind_one_that_fails(toy, capsys):
    """The file holds a test that fails by assertion on the parent and one that passes: the row names the passing one, so it is not proved."""
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("node:" + TREE_PATH + "#the value is a number", c["fix"]),
                                         row("node:" + TREE_PATH + "#the value is two (not one).", c["fix"])])
    assert code == 1
    assert len(out_lines(out)) == 1 and "does not prove the defect" in out
    assert "OK node:%s#the value is two (not one)." % TREE_PATH in out


def test_a_node_test_whose_parent_code_throws_a_reference_error_is_red_as_no_proof(toy, capsys):
    repo, c = toy
    put(repo, SRC + "/tests/ref.test.mjs",
        "import test from 'node:test';\nimport assert from 'node:assert/strict';\n\n"
        "test('calls what the old code lacks', () => {\n  assert.equal(function_the_old_code_lacks(), 2);\n});\n")
    commit(repo, "a test that throws on the old code")
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/ref.test.mjs", c["fix"])])
    assert code == 1
    (line,) = out_lines(out)
    assert "no proof: the test fails on the parent %s, but not by assertion" % c["parent"][:12] in line
    assert "function_the_old_code_lacks is not defined" in line


def test_a_node_test_that_imports_what_the_fix_adds_is_red_as_no_proof(toy, capsys):
    repo, c = toy
    put(repo, SRC + "/tests/double.test.mjs",
        "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport { double } from '../Thing.mjs';\n\n"
        "test('doubles', () => {\n  assert.equal(double(2), 4);\n});\n")
    commit(repo, "a test of the function the fix added")
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/double.test.mjs", c["fix"])])
    assert code == 1
    (line,) = out_lines(out)
    assert "no proof:" in line and "not by assertion" in line and "does not provide an export named 'double'" in line


def test_a_node_test_that_imports_a_module_nobody_has_is_red_as_no_proof(toy, capsys):
    repo, c = toy
    put(repo, SRC + "/tests/gone.test.mjs", "import { nothing } from '../Nowhere.mjs';\n")
    commit(repo, "a test that cannot load")
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/gone.test.mjs", c["fix"])])
    assert code == 1
    assert "no proof:" in out_lines(out)[0] and "ERR_MODULE_NOT_FOUND" in out_lines(out)[0]


def test_a_node_title_the_file_does_not_hold_is_red_as_no_proof(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("node:" + TREE_PATH + "#a title nobody wrote", c["fix"])])
    assert code == 1
    assert "no proof: no testcase ran on the parent" in out_lines(out)[0]


def test_a_helper_the_head_has_and_the_parent_lacks_is_copied_from_the_head(toy, capsys):
    repo, c = toy
    put(repo, SRC + "/tests/_h.mjs", "export const EXPECTED = 2;\n")
    put(repo, SRC + "/tests/helper.test.mjs",
        "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport { EXPECTED } from './_h.mjs';\n"
        "import { VALUE } from '../Thing.mjs';\n\ntest('the value is the expected one', () => {\n  assert.equal(VALUE, EXPECTED);\n});\n")
    commit(repo, "a test with a helper")
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/helper.test.mjs", c["fix"])])
    assert code == 0, out
    assert "it fails by assertion on the parent" in out


def test_a_helper_of_a_helper_and_a_dynamic_import_are_followed(toy, capsys):
    repo, c = toy
    put(repo, SRC + "/tests/lib/_inner.mjs", "export const EXPECTED = 2;\n")
    put(repo, SRC + "/tests/_outer.mjs", "export { EXPECTED } from './lib/_inner.mjs';\n")
    put(repo, SRC + "/tests/chain.test.mjs",
        "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport { VALUE } from '../Thing.mjs';\n\n"
        "test('the value is the expected one', async () => {\n  const { EXPECTED } = await import('./_outer.mjs');\n  assert.equal(VALUE, EXPECTED);\n});\n")
    commit(repo, "a test with a chain of helpers")
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/chain.test.mjs", c["fix"])])
    assert code == 0, out


def test_a_helper_the_fix_adds_and_the_test_imports_is_red(tmp_path, capsys):
    repo = tmp_path / "toy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, SRC + "/Thing.mjs", THING_OLD)
    base(repo, commit(repo, "the defect"))
    put(repo, SRC + "/Thing.mjs", THING_NEW)
    put(repo, SRC + "/tests/_h.mjs", "export const EXPECTED = 2;\n")
    c2 = commit(repo, "the fix, with a helper")
    put(repo, SRC + "/tests/helper.test.mjs",
        "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport { EXPECTED } from './_h.mjs';\n"
        "import { VALUE } from '../Thing.mjs';\n\ntest('the value is the expected one', () => {\n  assert.equal(VALUE, EXPECTED);\n});\n")
    commit(repo, "the test")
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/helper.test.mjs", c2)])
    assert code == 1
    assert "the fix adds test infrastructure the test needs" in out_lines(out)[0] and "_h.mjs" in out_lines(out)[0]


def test_a_node_row_with_no_node_on_the_path_is_red_and_not_skipped(toy, capsys, monkeypatch):
    repo, c = toy
    monkeypatch.setattr(reg.shutil, "which", lambda *a, **k: None)
    code, out = run_prove(repo, capsys, [row("node:" + TREE_PATH, c["fix"])])
    assert code == 1
    assert "node is not on the PATH" in out_lines(out)[0]


def test_a_node_row_whose_file_is_not_in_the_checkout_is_red(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/missing.test.mjs", c["fix"])])
    assert code == 1
    assert "the file of the test cannot be run" in out_lines(out)[0]


def test_a_node_row_whose_fix_is_in_another_repository_is_listed_and_is_not_red(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("node:" + TREE_PATH, c["fix"], repo="oss-invisible/playwright")])
    assert code == 0, out
    assert "proved by oss-invisible/playwright's pull request" in out


# ------------------------------------------------- the form "series": juggler/ is the union of every <folder>/src/juggler/

DATA = "network/doh/src/juggler/Data.js"
DISK_TEST = """\
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { VALUE } from '../Thing.mjs';

const JUGGLER_ROOT = fileURLToPath(new URL('..', import.meta.url));

test('the data file of another folder is read and the value is two', () => {
  assert.match(fs.readFileSync(path.join(JUGGLER_ROOT, 'Data.js'), 'utf8'), /marker-of-the-doh-folder/);
  assert.equal(VALUE, 2);
});
"""


def series_repo(tmp_path, extra=()):
    """c1: Thing.mjs (VALUE = 1) in automation/juggler and Data.js in network/doh. c2: the fix. c3: a test that reads Data.js from disk."""
    repo = tmp_path / "toy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, SRC + "/Thing.mjs", THING_OLD)
    put(repo, DATA, "// marker-of-the-doh-folder\n")
    for rel, text in extra:
        put(repo, rel, text)
    c1 = commit(repo, "the defect")
    base(repo, c1)
    put(repo, SRC + "/Thing.mjs", THING_NEW)
    c2 = commit(repo, "the fix")
    put(repo, SRC + "/tests/disk.test.mjs", DISK_TEST)
    commit(repo, "the test")
    return repo, c1, c2


def test_a_node_test_that_reads_a_file_of_another_series_folder_from_disk_is_proved(tmp_path, capsys):
    repo, c1, c2 = series_repo(tmp_path)
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/disk.test.mjs", c2)])
    assert code == 0, out
    assert "it fails by assertion on the parent %s (as required)" % c1[:12] in out
    assert len(worktrees(repo)) == 1, "the temporary worktree is removed"


def test_a_path_of_juggler_in_two_folders_of_the_parent_is_red(tmp_path, capsys):
    repo, c1, c2 = series_repo(tmp_path, extra=[("storage/src/juggler/Data.js", "// the other copy\n")])
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/disk.test.mjs", c2)])
    assert code == 1
    (line,) = out_lines(out)
    assert "juggler/Data.js" in line and DATA in line and "storage/src/juggler/Data.js" in line
    assert "one file per path" in line
    assert len(worktrees(repo)) == 1, "the temporary worktree is removed"


MODULE = "stillborn/security-state/src/security/manager/Module.sys.mjs"
MODULE_TEST = """\
import test from 'node:test';
import assert from 'node:assert/strict';
import { VALUE } from '../../security/manager/Module.sys.mjs';

test('the module outside juggler/ has the value two', () => {
  assert.equal(VALUE, 2);
});
"""


def module_repo(tmp_path, extra=()):
    """c1: a module of security/ (VALUE = 1) in a folder's src. c2: the fix. c3: a test of juggler/ that imports it."""
    repo = tmp_path / "toy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, SRC + "/Thing.mjs", THING_OLD)
    put(repo, MODULE, "export const VALUE = 1;\n")
    for rel, text in extra:
        put(repo, rel, text)
    c1 = commit(repo, "the defect")
    base(repo, c1)
    put(repo, MODULE, "export const VALUE = 2;\n")
    c2 = commit(repo, "the fix")
    put(repo, SRC + "/tests/module.test.mjs", MODULE_TEST)
    commit(repo, "the test")
    return repo, c1, c2


def test_a_node_test_of_a_module_outside_juggler_is_proved_on_the_module_of_the_parent(tmp_path, capsys):
    repo, c1, c2 = module_repo(tmp_path)
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/module.test.mjs", c2)])
    assert code == 0, out
    assert "it fails by assertion on the parent %s (as required)" % c1[:12] in out
    assert len(worktrees(repo)) == 1, "the temporary worktree is removed"


def test_a_path_outside_juggler_that_two_folders_hold_is_left_out_of_the_union(tmp_path, capsys):
    repo, c1, c2 = module_repo(tmp_path, extra=[("storage/src/security/manager/Module.sys.mjs", "export const VALUE = 1;\n")])
    code, out = run_prove(repo, capsys, [row("node:juggler/tests/module.test.mjs", c2)])
    assert code == 1
    assert "no proof" in out and "Module.sys.mjs" in out


def test_a_node_row_of_a_series_outside_juggler_is_red_in_check_and_in_prove(tmp_path, capsys):
    repo = tmp_path / "toy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, "automation/x/src/other/Thing.mjs", THING_OLD)
    put(repo, "automation/x/src/other/tests/x.test.mjs", TESTS)
    c1 = commit(repo, "the defect")
    base(repo, c1)
    put(repo, "automation/x/src/other/Thing.mjs", THING_NEW)
    c2 = commit(repo, "the fix")
    rows = [row("node:other/tests/x.test.mjs", c2)]
    code, out = run_check(tmp_path, capsys, rows, repo)
    assert code == 1
    (check_line,) = out_lines(out)
    assert "juggler/" in check_line and "automation/x/src/other/tests/x.test.mjs" in check_line
    code, out = run_prove(repo, capsys, rows)
    assert code == 1
    (prove_line,) = out_lines(out)
    assert "the file of the test cannot be run: " in prove_line and "only under juggler/" in prove_line
    assert check_line.partition("its file ")[2].partition(". Fix: ")[0] == prove_line.partition("cannot be run: ")[2].partition(". Fix: ")[0]
