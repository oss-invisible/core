"""A pull request that touches the core's product has a test that is red on main's code (rule T33), imposed by a check of the server.

`scripts/ci_red_on_main.py` (a step of the `regressions-prove` job of ci.yml) takes the test functions that a pull request adds or changes,
runs them on main's code with the pull request's version of the tests over it, and reads the junit: one of them must fail by assertion.
The repository here is a toy one built in tmp_path (a package `toy` in src/, a main commit, then the commit of the pull request); the
pytest that runs on main is the real one. What is held:

  1. A new test that fails on main by assertion is green, and so is a changed test whose new body fails there.
  2. A new test that passes on main is red; so is one that only fails to import on main (the thing it imports is the pull request's),
     one that fails with an ImportError in its body, and a pull request that adds or changes no test at all.
  3. A test the pull request does not touch is not run: a failing old test is no proof for a new one.
  4. A pull request that touches no file of what the installed core is made of is not run; the label `no-behaviour-change` or `new-surface`
     skips the check and says why (only the pm sets it, and the pm merges); a test that only fails to import is told to test the nearest
     boundary that exists on main; a label list that cannot be read is exit 2, never a pass.
  5. The helpers a test imports from tests/ come from the pull request, so a test that needs one is judged on its assertion.
  6. ci.yml runs the check on a pull request, with the labels of the event payload and the judge read from origin/main.
  7. pytest runs once per test module: a module that cannot be collected on main's code is `not collected` (no proof) and the proof of
     another module still counts, wherever the broken one sorts; the junit given to --junit holds the cases of every module that ran.
  8. The run stops at the first module with a test red by assertion: the verdict asks for one, so a module after it that does not finish
     changes nothing, and the shared deadline is the error only when no module gave the proof. The modules that a new row of the
     regression registry names run first.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_red_on_main.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def _load():
    sys.path.insert(0, str(SCRIPT.parent))  # the script imports its neighbours the way CI does: from its own folder
    try:
        spec = importlib.util.spec_from_file_location("ci_red_on_main_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(SCRIPT.parent))


red = _load()


def git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@users.noreply.github.com"}
    return subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def put(repo, rel, text):
    path = Path(repo) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


OLD_TEST = """\
from toy import VALUE


def test_the_old_value_is_a_number():
    assert isinstance(VALUE, int)


def test_the_old_value_is_two():
    assert VALUE == 2


class TestKept:
    def test_a_method(self):
        assert VALUE == 1
"""

NEW_TWO = """\
from toy import VALUE


def test_the_value_is_two():
    assert VALUE == 2
"""

NEW_NUMBER = """\
from toy import VALUE


def test_the_value_is_a_number():
    assert isinstance(VALUE, int)
"""


@pytest.fixture
def toy(tmp_path):
    """main: toy.VALUE = 1 and an old test file whose `test_the_old_value_is_two` is red on main already. Returns (repo, main sha).
    The branch `pr` is made here and the test adds its commit with `pull_request`."""
    repo = tmp_path / "toy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, "src/toy/__init__.py", "VALUE = 1\n")
    put(repo, "tests/test_old.py", OLD_TEST)
    put(repo, "README.md", "toy\n")
    main = commit(repo, "main")
    git(repo, "checkout", "-q", "-b", "pr")
    return repo, main


def pull_request(repo, files, message="the pull request"):
    for rel, text in files.items():
        put(repo, rel, text)
    return commit(repo, message)


FIX = {"src/toy/__init__.py": "VALUE = 2\n\n\ndef double(x):\n    return 2 * x\n"}


def run(repo, main, head, capsys, *, labels=None, python=sys.executable):
    argv = ["--root", str(repo), "--base", main, "--head", head, "--python", python]
    if labels is not None:
        argv += ["--labels", labels]
    code = red.main(argv)
    out = capsys.readouterr()
    return code, out.out, out.err


def fail_lines(out):
    return [ln for ln in out.splitlines() if ln.startswith("FAIL ")]


def worktrees(repo):
    return [ln for ln in git(repo, "worktree", "list", "--porcelain").splitlines() if ln.startswith("worktree ")]


# -------------------------------------------------------------------- green: a test that is red on main's code


def test_a_new_test_that_fails_on_main_by_assertion_is_green(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_new.py": NEW_TWO})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert "OK tests/test_new.py::test_the_value_is_two: it fails on main's code %s (as required)" % main[:12] in out
    assert len(worktrees(repo)) == 1, "the two worktrees are removed"


def test_a_changed_test_whose_new_body_fails_on_main_is_green(toy, capsys):
    repo, main = toy
    changed = OLD_TEST.replace("assert isinstance(VALUE, int)", "assert VALUE == 2")
    head = pull_request(repo, {**FIX, "tests/test_old.py": changed})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert "OK tests/test_old.py::test_the_old_value_is_a_number" in out


def test_a_new_method_of_a_class_is_a_test_too(toy, capsys):
    repo, main = toy
    text = """\
from toy import VALUE


class TestTwo:
    def test_two(self):
        assert VALUE == 2
"""
    head = pull_request(repo, {**FIX, "tests/test_cls.py": text})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert "OK tests/test_cls.py::TestTwo::test_two" in out


def test_a_parametrized_test_is_one_id_and_one_failing_case_is_the_proof(toy, capsys):
    text = """\
import pytest
from toy import VALUE


@pytest.mark.parametrize("n", [1, 2])
def test_the_value_is_one_of_them(n):
    assert VALUE == 2 or n == 1
"""
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_param.py": text})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert "OK tests/test_param.py::test_the_value_is_one_of_them" in out


def test_a_helper_the_pull_request_adds_comes_with_its_test(toy, capsys):
    repo, main = toy
    files = {**FIX, "tests/_helper.py": "from toy import VALUE\n\n\ndef the_value():\n    return VALUE\n",
             "tests/test_helped.py": "from tests._helper import the_value\n\n\ndef test_the_helped_value_is_two():\n    assert the_value() == 2\n"}
    head = pull_request(repo, files)
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert "OK tests/test_helped.py::test_the_helped_value_is_two" in out


def test_a_data_file_the_pull_request_adds_under_tests_comes_with_its_test(toy, capsys):
    repo, main = toy
    text = """\
from pathlib import Path

from toy import VALUE


def test_the_value_is_the_one_in_the_file():
    assert VALUE == int((Path(__file__).parent / "data" / "two.txt").read_text())
"""
    head = pull_request(repo, {**FIX, "tests/data/two.txt": "2\n", "tests/test_data.py": text})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert "OK tests/test_data.py::test_the_value_is_the_one_in_the_file: it fails on main's code" in out


# -------------------------------------------------------------------- red: no test that fails on main by assertion


def test_the_callers_pytest_addopts_does_not_reach_the_run_on_main(toy, capsys, monkeypatch):
    """-k of the caller would deselect the new test and the run on main would prove nothing."""
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_new.py": NEW_TWO})
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k no_such_test")
    code, out, err = run(repo, main, head, capsys)
    assert code == 0, out + err


def test_a_new_test_that_passes_on_main_is_red(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_new.py": NEW_NUMBER})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1
    (line,) = fail_lines(out)
    assert line.startswith("FAIL tests/test_new.py:4: ")
    assert "this pull request changes the product (src/toy/__init__.py)" in line
    assert "tests/test_new.py::test_the_value_is_a_number: passed" in line and "main's code %s" % main[:12] in line
    assert ". Fix: add a test that fails on main's code by an assertion and passes on this pull request" in line
    assert line.endswith('Rule: T33 "every PR that touches the product has a test red on main\'s code" (.claude/rules/test.md)')


FIX_AT_THE_BOUNDARY = ("add a test of the nearest boundary that exists on main (entry point, CLI, public call) that fails by assertion there; "
                       "if none exists, the pm sets the label new-surface")


def test_a_new_test_that_only_fails_to_import_on_main_is_red(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_double.py": "from toy import double\n\n\ndef test_double():\n    assert double(2) == 4\n"})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1, out
    (line,) = fail_lines(out)
    assert "tests/test_double.py::test_double: not collected" in line, "a module that does not collect has no testcase of the id: it is not a failure"
    assert ". Fix: %s (only the pm sets it, and the pm is the one who merges). Rule: T33" % FIX_AT_THE_BOUNDARY in line


def test_an_import_error_in_the_body_of_the_test_is_no_proof_either(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_late.py": "def test_double():\n    from toy import double\n    assert double(2) == 4\n"})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1, out
    assert "tests/test_late.py::test_double: import-error" in out


def test_an_error_in_the_setup_is_no_proof(toy, capsys):
    text = """\
import pytest


@pytest.fixture
def broken():
    raise RuntimeError("the setup breaks")


def test_uses_it(broken):
    assert True
"""
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_setup.py": text})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1, out
    assert "tests/test_setup.py::test_uses_it: error" in out


def test_a_collection_error_beside_a_failing_test_hides_nothing(toy, capsys):
    """A module that does not collect on main (pytest exits 2 or 4 for it) is no proof, and it does not hide the proof of the module beside it."""
    repo, main = toy
    unimportable = "from toy import double\n\n\ndef test_double():\n    assert double(2) == 4\n"
    head = pull_request(repo, {**FIX, "tests/test_good.py": NEW_TWO, "tests/test_bad.py": unimportable})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert "OK tests/test_good.py::test_the_value_is_two: it fails on main's code" in out
    assert "test_bad.py" not in out, "the module that does not collect is no proof, so no line names it"


BROKEN = "from toy import double\n\n\ndef test_double():\n    assert double(2) == 4\n"


def test_a_module_that_cannot_be_collected_on_main_hides_no_other_module(toy, capsys):
    """The case seen: a module that exists on main gains two tests and an import main does not have; another module holds the proof."""
    repo, main = toy
    broken = "from toy import VALUE, double\n" + OLD_TEST.split("\n", 1)[1] + (
        "\n\ndef test_double_of_two():\n    assert double(2) == 4\n\n\ndef test_double_of_three():\n    assert double(3) == 6\n")
    head = pull_request(repo, {**FIX, "tests/test_old.py": broken, "tests/test_z.py": NEW_TWO})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert out.count("OK ") == 1 and "OK tests/test_z.py::test_the_value_is_two: it fails on main's code %s (as required)" % main[:12] in out
    assert "test_old.py" not in out
    assert len(worktrees(repo)) == 1


@pytest.mark.parametrize("name", ["test_aaa_broken", "test_zzz_broken"])
def test_the_module_that_cannot_be_collected_hides_the_proof_whether_it_sorts_first_or_last(toy, capsys, name):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/%s.py" % name: BROKEN, "tests/test_mid.py": NEW_TWO})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert "OK tests/test_mid.py::test_the_value_is_two: it fails on main's code" in out and name not in out


def test_when_the_only_module_that_changes_cannot_be_collected_every_id_is_not_collected(toy, capsys):
    repo, main = toy
    broken = "from toy import VALUE, double\n" + OLD_TEST.split("\n", 1)[1] + (
        "\n\ndef test_double_of_two():\n    assert double(2) == 4\n\n\ndef test_double_of_three():\n    assert double(3) == 6\n")
    head = pull_request(repo, {**FIX, "tests/test_old.py": broken})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1, out
    (line,) = fail_lines(out)
    assert "tests/test_old.py::test_double_of_two: not collected" in line and "tests/test_old.py::test_double_of_three: not collected" in line
    assert "(2 not collected)" not in line and "pytest exit " in line
    assert ". Fix: %s (only the pm sets it, and the pm is the one who merges). Rule: T33" % FIX_AT_THE_BOUNDARY in line


def test_a_module_that_passes_on_main_is_no_proof_beside_one_that_fails_by_assertion(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_passes.py": NEW_NUMBER, "tests/test_zfails.py": NEW_TWO})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0, out
    assert out.count("OK ") == 1 and "OK tests/test_zfails.py::test_the_value_is_two" in out and "test_passes.py" not in out


def test_the_junit_given_holds_the_cases_of_every_module_that_ran(toy, capsys, tmp_path):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_one.py": NEW_TWO, "tests/test_also.py": NEW_NUMBER, "tests/test_zzz_broken.py": BROKEN})
    out_xml = tmp_path / "red-on-main.xml"
    assert red.main(["--root", str(repo), "--base", main, "--head", head, "--python", sys.executable, "--junit", str(out_xml)]) == 0
    capsys.readouterr()
    root = ET.parse(out_xml).getroot()
    assert root.tag == "testsuites"
    cases = {(c.get("classname"), c.get("name")): c for c in root.iter("testcase")}
    assert cases[("tests.test_one", "test_the_value_is_two")].find("failure") is not None
    assert cases[("tests.test_also", "test_the_value_is_a_number")].find("failure") is None


# -------------------------------------------------------------------- the run stops at the first proof


def a_module_that_never_ends(monkeypatch, file):
    """The run of tests/<file> on main never ends: its pytest raises what the deadline raises. Every other command runs. Returns the
    commands that asked for it, so a test can tell whether it was started at all. No time is spent and none is measured."""
    real, asked = subprocess.run, []

    def fake(cmd, *args, **kwargs):
        if "pytest" in cmd and any(str(part).startswith("tests/%s::" % file) for part in cmd):
            asked.append(cmd)
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(red.subprocess, "run", fake)
    return asked


def test_a_module_after_the_proof_that_would_not_finish_does_not_take_it_away(toy, capsys, monkeypatch):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_a_proof.py": NEW_TWO, "tests/test_z_slow.py": NEW_TWO})
    asked = a_module_that_never_ends(monkeypatch, "test_z_slow.py")
    code, out, err = run(repo, main, head, capsys)
    assert code == 0, out + err
    assert "OK tests/test_a_proof.py::test_the_value_is_two: it fails on main's code %s (as required)" % main[:12] in out
    assert asked == [], "the proof is read: the module after it is not started"
    assert len(worktrees(repo)) == 1


def test_with_no_proof_a_module_that_does_not_finish_is_still_the_error(toy, capsys, monkeypatch):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_a_passes.py": NEW_NUMBER, "tests/test_z_slow.py": NEW_TWO})
    asked = a_module_that_never_ends(monkeypatch, "test_z_slow.py")
    code, out, err = run(repo, main, head, capsys)
    assert code == 2, out + err
    assert "cannot judge: the tests did not finish in %d seconds on main's code" % red.reg.PROVE_TIMEOUT in err and not out
    assert len(asked) == 1
    assert len(worktrees(repo)) == 1


def test_the_module_a_new_registry_row_names_runs_first(toy, capsys, monkeypatch):
    """The row main has already names the slow module and orders nothing; the row the pull request adds names the module with the proof,
    which sorts last."""
    repo, _ = toy
    old_row = {"test": "tests/test_a_slow.py::test_the_value_is_two"}
    git(repo, "checkout", "-q", "main")
    put(repo, "ci/regressions.json", json.dumps([old_row]))
    main = commit(repo, "a registry on main")
    git(repo, "checkout", "-q", "-B", "pr")
    rows = [old_row, {"test": "tests/test_z_named.py::test_the_value_is_two"}]
    head = pull_request(repo, {**FIX, "tests/test_a_slow.py": NEW_TWO, "tests/test_z_named.py": NEW_TWO,
                               "ci/regressions.json": json.dumps(rows)})
    asked = a_module_that_never_ends(monkeypatch, "test_a_slow.py")
    code, out, err = run(repo, main, head, capsys)
    assert code == 0, out + err
    assert "OK tests/test_z_named.py::test_the_value_is_two: it fails on main's code %s (as required)" % main[:12] in out
    assert asked == []


def test_a_change_of_the_product_with_no_test_is_red(toy, capsys):
    repo, main = toy
    head = pull_request(repo, FIX)
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1
    (line,) = fail_lines(out)
    assert line.startswith("FAIL src/toy/__init__.py: ") and "adds or changes no test function under tests/" in line


def test_a_test_that_was_red_on_main_already_and_is_not_touched_is_no_proof(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_new.py": NEW_NUMBER})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1 and "test_the_old_value_is_two" not in out, "the old failing test is not one of the ids"


def test_a_moved_test_whose_body_is_the_same_is_not_changed(toy, capsys):
    repo, main = toy
    moved = "\n\n\n" + OLD_TEST  # every line number moves, no body does
    head = pull_request(repo, {**FIX, "tests/test_old.py": moved})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1 and "adds or changes no test function" in out


# -------------------------------------------------------------------- not run, skipped by the label, cannot judge


def test_a_pull_request_that_touches_no_product_file_is_not_run(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {"README.md": "toy, again\n", "docs/x.md": "x\n", "tests/test_new.py": "def test_x():\n    assert True\n",
                               "scripts/tool.py": "X = 1\n"})
    code, out, _ = run(repo, main, head, capsys, python=str(repo / "no-such-python"))  # nothing is run, so there is no python to miss
    assert code == 0
    assert out.strip() == "OK ci_red_on_main: not run: nothing in the change is part of what the installed core is made of"


def test_pyproject_is_the_product_too(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {"pyproject.toml": "[project]\nname = 'toy'\n"})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1 and fail_lines(out)[0].startswith("FAIL pyproject.toml: ")


def test_a_label_skips_the_check_and_says_why(toy, capsys):
    repo, main = toy
    head = pull_request(repo, FIX)  # red without the label
    assert run(repo, main, head, capsys)[0] == 1
    code, out, _ = run(repo, main, head, capsys, labels='["bug", "no-behaviour-change"]')
    assert code == 0
    assert out.startswith("OK ci_red_on_main: skipped: the label `no-behaviour-change` is on this pull request")
    assert "only the pm sets it, and the pm is the one who merges" in out and "src/toy/__init__.py" in out
    assert "review" not in out, "no claim that the label is review-protected"


def test_the_label_new_surface_exempts_the_same_way(toy, capsys):
    repo, main = toy
    unimportable = "from toy import double\n\n\ndef test_double():\n    assert double(2) == 4\n"
    head = pull_request(repo, {**FIX, "tests/test_double.py": unimportable})
    assert run(repo, main, head, capsys)[0] == 1  # red without the label: the test only fails to import on main
    code, out, _ = run(repo, main, head, capsys, labels='["new-surface"]')
    assert code == 0
    assert out.startswith("OK ci_red_on_main: skipped: the label `new-surface` is on this pull request")
    assert "only the pm sets it, and the pm is the one who merges" in out and "review" not in out


def test_the_red_line_says_who_sets_the_labels_and_never_claims_a_review(toy, capsys):
    repo, main = toy
    for files in (FIX, {**FIX, "tests/test_new.py": NEW_NUMBER}):  # no test at all, and a test that passes on main
        head = pull_request(repo, files)
        (line,) = fail_lines(run(repo, main, head, capsys)[1])
        assert "carries the label `no-behaviour-change`" in line and "(a release pull request too)" in line and "`new-surface`" in line
        assert "only the pm sets it, and the pm is the one who merges" in line and "review" not in line
        assert FIX_AT_THE_BOUNDARY not in line, "the boundary fix is for a test that only fails to import or collect"


def test_another_label_does_not_skip(toy, capsys):
    repo, main = toy
    head = pull_request(repo, FIX)
    code, out, _ = run(repo, main, head, capsys, labels='["no-behaviour-change-please", "bug"]')
    assert code == 1 and fail_lines(out)


def test_a_file_in_the_branch_cannot_exempt_a_change(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {**FIX, "ci/no-behaviour-change": "yes\n", "no-behaviour-change": "yes\n", ".no-behaviour-change": "yes\n"})
    code, out, _ = run(repo, main, head, capsys)
    assert code == 1 and fail_lines(out)


def test_the_labels_come_from_the_environment_of_the_workflow_step(toy, capsys, monkeypatch):
    repo, main = toy
    head = pull_request(repo, FIX)
    monkeypatch.setenv("LABELS", '[\n  "no-behaviour-change"\n]')
    code, out, _ = run(repo, main, head, capsys)
    assert code == 0 and "skipped" in out
    monkeypatch.setenv("LABELS", "[]")
    assert run(repo, main, head, capsys)[0] == 1


def test_labels_that_cannot_be_read_are_exit_2_never_a_pass(toy, capsys):
    repo, main = toy
    head = pull_request(repo, FIX)
    for bad in ("{not json", '{"a": 1}', "[1, 2]"):
        code, out, err = run(repo, main, head, capsys, labels=bad)
        assert code == 2 and "cannot judge" in err and not out, bad


def test_a_sha_git_does_not_know_is_exit_2(toy, capsys):
    repo, main = toy
    code, out, err = run(repo, main, "0" * 40, capsys)
    assert code == 2 and "cannot judge" in err


def test_a_python_that_cannot_run_is_exit_2_and_leaves_no_worktree(toy, capsys):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_new.py": "def test_x():\n    assert False\n"})
    code, out, err = run(repo, main, head, capsys, python=str(repo / "no-such-python"))
    assert code == 2 and "cannot judge" in err
    assert len(worktrees(repo)) == 1


def test_the_junit_of_the_run_on_main_is_kept_for_the_artifact(toy, capsys, tmp_path):
    repo, main = toy
    head = pull_request(repo, {**FIX, "tests/test_new.py": NEW_TWO})
    out_xml = tmp_path / "red-on-main.xml"
    assert red.main(["--root", str(repo), "--base", main, "--head", head, "--python", sys.executable, "--junit", str(out_xml)]) == 0
    capsys.readouterr()
    assert "<failure" in out_xml.read_text(encoding="utf-8")


# -------------------------------------------------------------------- ci.yml runs it


def step_problems(spec) -> list[str]:
    """What is wrong with the way a parsed ci.yml runs the check; an empty list is a workflow that runs it as it should."""
    job = spec.get("jobs", {}).get("regressions-prove") or {}
    steps = [s for s in job.get("steps", []) if "ci_red_on_main.py" in s.get("run", "")]
    if not steps:
        return ["the job `regressions-prove` has no step that runs scripts/ci_red_on_main.py"]
    step, problems = steps[0], []
    if '"$EVENT" != "pull_request"' not in step["run"] or "merge_group" not in step["run"]:
        problems.append("the step is not limited to a pull request (a merge group has no labels and says so)")
    env = step.get("env") or {}
    if "github.event.pull_request.labels" not in str(env.get("LABELS", "")):
        problems.append("the labels do not come from the event payload (github.event.pull_request.labels)")
    if "github.event.pull_request.base.sha" not in str(env.get("BASE_SHA", "")) or "github.event.pull_request.head.sha" not in str(env.get("HEAD_SHA", "")):
        problems.append("the base and the head are not the pull request's")
    run = step["run"]
    if "origin/main:scripts/ci_red_on_main.py" not in run:
        problems.append("`ci_red_on_main.py` is not read from origin/main")
    loop = 'for f in ci_regressions.py ci_skips.py wrapper_job_needed.py; do' in run and 'origin/main:scripts/$f' in run
    if not loop:
        problems.append("the scripts it imports are not read from origin/main")
    if "cp scripts" in run:
        problems.append("a script of the branch is used")
    return problems


def _spec():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_ci_runs_the_check_on_a_pull_request_with_the_labels_of_the_event():
    assert step_problems(_spec()) == []
    job = _spec()["jobs"]["regressions-prove"]
    assert "if" not in job, "the job still always runs, so the gate never reads a skip as a pass"


def test_a_workflow_without_the_step_is_refused_and_so_is_one_that_trusts_the_branch():
    spec = _spec()
    job = spec["jobs"]["regressions-prove"]
    without = {**spec, "jobs": {**spec["jobs"], "regressions-prove": {**job, "steps": [s for s in job["steps"] if "ci_red_on_main.py" not in s.get("run", "")]}}}
    assert step_problems(without) == ["the job `regressions-prove` has no step that runs scripts/ci_red_on_main.py"]
    own = [{**s, "run": s["run"].replace("origin/main:scripts/ci_red_on_main.py", "HEAD:scripts/ci_red_on_main.py")} if "ci_red_on_main.py" in s.get("run", "") else s
           for s in job["steps"]]
    bad = {**spec, "jobs": {**spec["jobs"], "regressions-prove": {**job, "steps": own}}}
    assert "`ci_red_on_main.py` is not read from origin/main" in step_problems(bad)


def test_the_label_the_workflow_names_is_the_one_the_check_reads():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert red.LABEL == "no-behaviour-change" and "`%s`" % red.LABEL in text
    assert "Only the pm sets either label" in text and "no repository setting protects the label" in text, "the workflow claims no review protection"
