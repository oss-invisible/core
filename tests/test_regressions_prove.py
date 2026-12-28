"""`ci_regressions.py prove` is how GitHub proves a new row of ci/regressions.json red on old (rule ci-14): the rows a branch adds against main are
run on the parent of their fix, with only the test from the head, and each must FAIL there. A row therefore carries no URL of a red run, and `check`
refuses one in a new row. The repository is a toy one built in tmp_path (a package `toy` in src/, a fix commit, then the commit that holds the tests);
the pytest that runs on the parent is the real one. No network: the "origin" of the shallow clone is a local path."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_regressions.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
SHORT = ROOT / ".github" / "workflows" / "short.yml"
REPO = "oss-invisible/core"


def _load():
    spec = importlib.util.spec_from_file_location("ci_regressions_prove_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


reg = _load()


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


TESTS = """\
from toy import VALUE


def test_the_value_is_two():
    assert VALUE == 2


def test_the_value_is_a_number():
    assert isinstance(VALUE, int)
"""


@pytest.fixture
def toy(tmp_path):
    """c1: toy.VALUE = 1 (the defect). c2: the fix, toy.VALUE = 2 and a function `double`. c3: the tests, in the head only.
    main is at c1: the fix and the tests are the change under judgement. Returns (repo, {"parent": c1, "fix": c2, "head": c3})."""
    repo = tmp_path / "toy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, "src/toy/__init__.py", "VALUE = 1\n")
    put(repo, "README.md", "toy\n")
    c1 = commit(repo, "the defect")
    git(repo, "update-ref", "refs/remotes/origin/main", c1)
    put(repo, "src/toy/__init__.py", "VALUE = 2\n\n\ndef double(x):\n    return 2 * x\n")
    c2 = commit(repo, "the fix")
    put(repo, "tests/test_toy.py", TESTS)
    c3 = commit(repo, "the tests")
    return repo, {"parent": c1, "fix": c2, "head": c3}


def row(test, fix=None, repo=REPO, **kw):
    out = {"test": test, "defect": "the value was one", "fix": "%s@%s" % (repo, fix), "pr": "%s#1" % repo, "added": "2026-11-28"}
    out.update(kw)
    return out


def run_prove(toy_repo, capsys, rows, main=(), *, extra=(), repo=REPO, root=None):
    tmp = Path(toy_repo).parent
    (tmp / "r.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp / "m.json").write_text(json.dumps(list(main)), encoding="utf-8")
    argv = ["prove", "--registry", str(tmp / "r.json"), "--main-registry", str(tmp / "m.json"), "--repo", repo,
            "--root", str(root or toy_repo), "--python", sys.executable, "--junit", str(tmp / "prove.xml"), *extra]
    code = reg.main(argv)
    return code, capsys.readouterr().out


def worktrees(repo):
    return [ln for ln in git(repo, "worktree", "list", "--porcelain").splitlines() if ln.startswith("worktree ")]


def cases(path):
    import xml.etree.ElementTree as ET
    return {c.get("name"): [ch.tag for ch in c] for c in ET.parse(path).getroot().iter("testcase")}


def lines_of(out):
    return [ln for ln in out.splitlines() if ln.startswith("FAIL ")]


# -------------------------------------------------------------------- a row is proved red on the parent of its fix


def test_a_test_that_fails_on_the_parent_of_its_fix_is_green(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"])])
    assert code == 0, out
    assert "OK tests/test_toy.py::test_the_value_is_two: it fails on the parent %s" % c["parent"][:12] in out
    assert cases(Path(repo).parent / "prove.xml") == {"tests/test_toy.py::test_the_value_is_two": []}


@pytest.mark.parametrize("addopts", ["-rs", "-k no_such_test"], ids=["report", "selection"])
def test_the_callers_pytest_addopts_does_not_reach_the_judges_pytest(toy, capsys, monkeypatch, addopts):
    """-rs replaces the default report letters (no FAILED line in the tail) and -k deselects the test: both would change the verdict."""
    repo, c = toy
    monkeypatch.setenv("PYTEST_ADDOPTS", addopts)
    monkeypatch.setenv("PYTHONPATH", str(repo / "src"))  # the toy package, as a repository under test has its own importable
    collected = reg._run_collect(["tests/test_toy.py"], sys.executable, repo)
    assert "tests/test_toy.py::test_the_value_is_two" in collected.stdout
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out and "FAILED tests/test_toy.py::test_the_value_is_two" in out


NO_IMPORT_PROOF = "not a proof: the old code fails to import, it does not show the defect; test a boundary that exists on the old code"


def test_a_test_that_errors_at_import_on_the_parent_is_red(toy, capsys):
    """The check-12 shape: the test imports a name that the fix adds, so on the parent it errors at collection."""
    repo, c = toy
    put(repo, "tests/test_double.py", "from toy import double\n\n\ndef test_double():\n    assert double(2) == 4\n")
    commit(repo, "a test of the function the fix added")
    code, out = run_prove(repo, capsys, [row("tests/test_double.py::test_double", c["fix"])])
    assert code == 1, out
    (line,) = lines_of(out)
    assert NO_IMPORT_PROOF in line and line.endswith("Rule: ci-14 regression registry") and ". Fix: " in line
    assert cases(Path(repo).parent / "prove.xml") == {"tests/test_double.py::test_double": ["failure"]}


def test_a_test_that_errors_in_a_fixture_at_setup_on_the_parent_is_red(toy, capsys):
    repo, c = toy
    source = ["import pytest", "import toy", "", "", "@pytest.fixture", "def doubled():", "    return toy.double(2)", "", "",
              "def test_setup(doubled):", "    assert doubled == 4", ""]
    put(repo, "tests/test_setup.py", "\n".join(source))
    commit(repo, "a test whose fixture uses the function the fix added")
    code, out = run_prove(repo, capsys, [row("tests/test_setup.py::test_setup", c["fix"])])
    assert code == 1 and NO_IMPORT_PROOF in lines_of(out)[0], out


# What a failing call may prove: the test says something the fix makes true. An error is what any name, argument or key that the old
# code lacks gives, whatever the defect is (rule of 2026-12-28: before it, any exception of the call phase was a proof).
_NOT_BY_ASSERTION = {
    "an-import-in-the-body": "    from toy import double\n    assert double(2) == 4\n",
    "a-missing-attribute": "    assert toy.double(2) == 4\n",
    "a-missing-name": "    assert double(2) == 4\n",
    "a-new-keyword": "    toy.VALUE.bit_length(bogus=True)\n",
    "a-missing-key": "    assert vars(toy)['double'](2) == 4\n",
    "pytest-fail": "    pytest.fail('the old code')\n",
    "pytest-fail-that-writes-the-lines-of-an-assert": "    pytest.fail('E   assert False', pytrace=False)\n",
    "a-message-that-talks-of-assertions": "    raise RuntimeError('AssertionError: assert False')\n",
    "a-class-named-like-the-assertion": "    class AssertionErrorOfMine(Exception):\n        pass\n\n    raise AssertionErrorOfMine()\n",
}
_BY_ASSERTION = {
    "a-plain-assert": "    assert toy.VALUE == 2\n",
    "an-assert-with-a-message": "    assert toy.VALUE == 2, 'ImportError is only a word here'\n",
    "an-assertion-raised": "    if toy.VALUE != 2:\n        raise AssertionError('one')\n",
    "a-raise-that-does-not-happen": "    with pytest.raises(TypeError):\n        toy.VALUE + (None if toy.VALUE == 2 else 1)\n",
}


def _prove_a_body(toy, capsys, body):
    repo, c = toy
    put(repo, "tests/test_body.py", "import pytest\nimport toy\n\n\ndef test_body():\n" + body)
    commit(repo, "a test of the fix")
    return c, run_prove(repo, capsys, [row("tests/test_body.py::test_body", c["fix"])])


@pytest.mark.parametrize("body", _NOT_BY_ASSERTION.values(), ids=_NOT_BY_ASSERTION.keys())
def test_a_test_that_fails_on_the_parent_but_not_by_assertion_is_red(toy, capsys, body):
    c, (code, out) = _prove_a_body(toy, capsys, body)
    assert code == 1, out
    (line,) = lines_of(out)
    assert "on the parent %s the test fails, but not by assertion" % c["parent"][:12] in line, line
    assert "except TheError as error: got = error" in line and "`assert` on `got`" in line, line


@pytest.mark.parametrize("body", _BY_ASSERTION.values(), ids=_BY_ASSERTION.keys())
def test_a_test_that_fails_by_assertion_on_the_parent_is_green(toy, capsys, body):
    c, (code, out) = _prove_a_body(toy, capsys, body)
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out


# A plugin that turns a report into text (to hide a key, say) leaves pytest no message of the crash: it writes the report, which starts with the
# arguments of the test, and what was raised is read on its `E` lines.
_AS_TEXT = """\
import pytest


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.longrepr is not None:
        report.longrepr = str(report.longrepr)
    return report
"""


# Forty lines before the assertion: pytest keeps the first lines of so long a report in the `message` of its junit case, and says so.
_LONG = "    value = toy.VALUE  # a line of the test, printed in its report before what was raised\n" * 40


@pytest.mark.parametrize("body, wanted", [(_BY_ASSERTION["a-plain-assert"], 0), (_BY_ASSERTION["a-raise-that-does-not-happen"], 0),
                                          (_NOT_BY_ASSERTION["a-missing-attribute"], 1), (_NOT_BY_ASSERTION["a-message-that-talks-of-assertions"], 1),
                                          (_LONG + _BY_ASSERTION["a-plain-assert"], 0), (_LONG + _NOT_BY_ASSERTION["a-missing-attribute"], 1)],
                         ids=["a-plain-assert", "a-raise-that-does-not-happen", "a-missing-attribute", "a-message-that-talks-of-assertions",
                              "a-long-report-of-an-assert", "a-long-report-of-a-missing-attribute"])
def test_a_report_a_plugin_turned_into_text_is_read_for_what_it_raised(toy, capsys, body, wanted):
    repo, c = toy
    # The plugin is in the parent, as any conftest the proof runs with: it goes before the fix, and main is there.
    git(repo, "checkout", "-q", "--detach", c["parent"])
    put(repo, "tests/conftest.py", _AS_TEXT)
    parent = commit(repo, "a plugin that turns every report into text")
    git(repo, "update-ref", "refs/remotes/origin/main", parent)
    git(repo, "cherry-pick", c["fix"])
    changed = {"parent": parent, "fix": git(repo, "rev-parse", "HEAD")}
    _, (code, out) = _prove_a_body((repo, changed), capsys, body)
    assert code == wanted, out


def test_one_case_that_fails_by_assertion_is_enough_among_the_parameters(toy, capsys):
    repo, c = toy
    put(repo, "tests/test_cases.py", "import pytest\nimport toy\n\n\n" "@pytest.mark.parametrize('name', ['VALUE', 'double'])\n"
                                     "def test_cases(name):\n    assert getattr(toy, name) != 1\n")
    commit(repo, "a parametrized test: one case asserts, the other misses a name")
    code, out = run_prove(repo, capsys, [row("tests/test_cases.py::test_cases", c["fix"])])
    assert code == 0, out


# A broad `except` that fails the test turns any error into "the assertion": the proof shows nothing about the defect.
_CAUGHT_ALL = {
    "assert-false-under-exception": "    try:\n        toy.double(2)\n    except Exception:\n        assert False, 'the old code'\n",
    "a-bare-except": "    try:\n        toy.double(2)\n    except:\n        assert False\n",
    "base-exception-in-a-tuple": "    try:\n        toy.double(2)\n    except (OSError, BaseException) as e:\n        raise AssertionError(e)\n",
}


@pytest.mark.parametrize("body", _CAUGHT_ALL.values(), ids=_CAUGHT_ALL.keys())
def test_a_test_whose_failure_is_made_by_a_broad_except_is_red(toy, capsys, body):
    c, (code, out) = _prove_a_body(toy, capsys, body)
    assert code == 1, out
    assert "catches every exception and fails there (line " in lines_of(out)[0], out


def test_a_broad_except_in_a_helper_of_the_test_file_is_read_too(toy, capsys):
    repo, c = toy
    put(repo, "tests/test_helper.py", "import toy\n\n\ndef _call():\n    try:\n        return toy.double(2)\n    except Exception:\n"
                                      "        assert False\n\n\ndef test_helper():\n    assert _call() == 4\n")
    commit(repo, "a test with a helper")
    code, out = run_prove(repo, capsys, [row("tests/test_helper.py::test_helper", c["fix"])])
    assert code == 1 and "catches every exception and fails there (line 7)" in lines_of(out)[0], out


def test_a_broad_except_that_fails_nothing_is_named_for_the_judge(toy, capsys):
    body = "    try:\n        got = toy.double(2)\n    except Exception as e:\n        got = e\n    assert got == 4\n"
    c, (code, out) = _prove_a_body(toy, capsys, body)
    assert code == 0, out
    assert "JUDGE tests/test_body.py::test_body: the test catches every exception or one that says something is missing (line 8)" in out, out


# A handler of the error that says something is missing does the same as a broad one, but a defect can raise it too: a judge reads it.
@pytest.mark.parametrize("handler", ["AttributeError", "OSError, ImportError", "ModuleNotFoundError", "NameError"],
                         ids=["attribute", "import-in-a-tuple", "module", "name"])
def test_a_handler_of_a_missing_thing_is_named_for_the_judge(toy, capsys, handler):
    body = ("    try:\n        got = toy.double(2)\n    except (AttributeError, %s):\n        assert False\n"
            "    assert got == 4\n" % handler)
    c, (code, out) = _prove_a_body(toy, capsys, body)
    assert code == 0, out
    assert "JUDGE tests/test_body.py::test_body: the test catches every exception or one that says something is missing (line 8)" in out, out


def test_a_handler_of_the_error_of_the_defect_is_neither_red_nor_for_the_judge(toy, capsys):
    body = ("    try:\n        got = toy.double(2)\n    except (AttributeError, KeyError) as e:\n        got = e\n    assert got == 4\n")
    c, (code, out) = _prove_a_body(toy, capsys, body.replace("AttributeError, KeyError", "KeyError, OSError")
                                   .replace("got = toy.double(2)", "got = getattr(toy, 'double', None) or {}['double']"))
    assert code == 0 and "catches every exception" not in out, out


# -------------------------------------------------------------------- the fix of a new row is a commit of the change that corrects


def test_a_fix_that_is_already_on_main_is_red(toy, capsys):
    """An old commit chosen at will has an old parent, and many tests are red there: the fix must be of the change."""
    repo, c = toy
    git(repo, "update-ref", "refs/remotes/origin/main", c["fix"])
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"])])
    assert code == 1, out
    assert "the fix %s is already on main" % c["fix"][:12] in lines_of(out)[0]


def test_an_old_fix_of_a_node_row_is_red_before_anything_runs(toy, capsys):
    repo, c = toy
    git(repo, "update-ref", "refs/remotes/origin/main", c["fix"])
    code, out = run_prove(repo, capsys, [row("node:tests/toy.test.mjs#the value is two", c["fix"])])
    assert code == 1 and "is already on main" in lines_of(out)[0], out


@pytest.mark.parametrize("changed", [("tests/test_toy.py",), ("notes.md",), ("tests/test_toy.py", "ci/regressions.json", "docs/a.md")],
                         ids=["only-the-test", "only-a-document", "test-registry-document"])
def test_a_fix_that_changes_no_product_and_no_check_is_red(toy, capsys, changed):
    repo, c = toy
    for rel in changed:
        put(repo, rel, TESTS + "\n# touched\n" if rel == "tests/test_toy.py" else "[]\n")
    other = commit(repo, "not the correction")
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", other)])
    assert code == 1, out
    assert "the fix %s changes only the test, the registry or documents" % other[:12] in lines_of(out)[0]


def test_a_row_a_line_held_before_the_rules_is_proved_as_it_was_then(toy, capsys, monkeypatch):
    """The rounds of an engine line prove again every row main lacks: the ones written before the two rules keep their proof."""
    repo, c = toy
    put(repo, "tests/test_body.py", "import toy\n\n\ndef test_body():\n    assert toy.double(2) == 4\n")
    held = row("tests/test_body.py::test_body", c["fix"])
    put(repo, "ci/regressions.json", json.dumps([held]))
    line = commit(repo, "the line, with its row")
    git(repo, "update-ref", "refs/remotes/origin/main", c["fix"])  # and main has its fix since
    assert run_prove(repo, capsys, [held])[0] == 1
    monkeypatch.setattr(reg, "_BEFORE_THE_RULES", (line,))
    monkeypatch.delenv("GITHUB_REF", raising=False)
    monkeypatch.setenv("GITHUB_BASE_REF", "engine/firefox-80-prova")
    code, out = run_prove(repo, capsys, [held])
    assert code == 0, out
    git(repo, "update-ref", "refs/remotes/origin/main", c["head"])
    other = row("tests/test_body.py::test_body", c["head"])  # the same test with another fix is not the row the line held
    assert "the fix %s is already on main" % c["head"][:12] in run_prove(repo, capsys, [other])[1]
    added = row("tests/test_toy.py::test_the_value_is_two", c["fix"])  # not a row of that line
    code, out = run_prove(repo, capsys, [held, added])
    assert code == 1 and "test_the_value_is_two): the fix %s is already on main" % c["fix"][:12] in out, out


@pytest.mark.parametrize("name, value", [("GITHUB_BASE_REF", "main"), ("GITHUB_REF", "refs/heads/main"),
                                         ("GITHUB_REF", "refs/heads/gh-readonly-queue/main/pr-7-0123abc")],
                         ids=["a-pull-request-into-main", "a-push-of-main", "the-merge-queue-of-main"])
def test_a_row_of_a_line_is_a_new_row_on_its_way_into_main(toy, capsys, monkeypatch, name, value):
    repo, c = toy
    put(repo, "tests/test_body.py", "import toy\n\n\ndef test_body():\n    assert toy.double(2) == 4\n")
    held = row("tests/test_body.py::test_body", c["fix"])
    put(repo, "ci/regressions.json", json.dumps([held]))
    monkeypatch.setattr(reg, "_BEFORE_THE_RULES", (commit(repo, "the line, with its row"),))
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    monkeypatch.delenv("GITHUB_REF", raising=False)
    monkeypatch.setenv(name, value)
    code, out = run_prove(repo, capsys, [held])
    assert code == 1 and "but not by assertion" in lines_of(out)[0], out


def test_the_rows_from_before_the_rules_are_read_from_commits_and_from_nothing_that_moves():
    assert reg._BEFORE_THE_RULES == ("12ec5b24cfee0eb0d7c8c09e31d25eef731db812", "3f751358aca6106e97500541397dfbf6f342d38a",
                                     "2a7e6dc69c59c337a31b1c991ad05729a4070125")


def test_every_new_row_is_shown_to_the_judge_with_its_fix_and_what_failed_on_the_parent(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"]),
                                         row("tests/test_toy.py::test_elsewhere", "a" * 40, repo="oss-invisible/engine")])
    assert code == 0, out
    assert "JUDGE tests/test_toy.py::test_the_value_is_two: fix %s@%s; on the parent of the fix: assert 1 == 2" % (REPO, c["fix"][:12]) in out, out
    assert "JUDGE tests/test_toy.py::test_elsewhere: fix oss-invisible/engine@%s; " % ("a" * 12) in out, out


@pytest.mark.parametrize("changed", ["tests/expected.txt", "tests/data/expected.json", "docs/expected.rst"],
                         ids=["a-file-of-the-tests", "data-of-the-tests", "a-document"])
def test_a_fix_that_changes_only_test_files_and_documents_is_named_for_the_judge(toy, capsys, changed):
    """Such a fix can be made up for the test: the parent is red whatever the product does."""
    repo, c = toy
    put(repo, changed, "old\n")
    git(repo, "update-ref", "refs/remotes/origin/main", commit(repo, "what the test reads"))
    put(repo, changed, "new\n")
    fix = commit(repo, "changes what the test reads and nothing else")
    put(repo, "tests/test_body.py", "from pathlib import Path\n\n\ndef test_body():\n"
                                    "    assert (Path(__file__).parents[1] / %r).read_text() == 'new\\n'\n" % changed)
    commit(repo, "the test")
    code, out = run_prove(repo, capsys, [row("tests/test_body.py::test_body", fix)])
    line = [ln for ln in out.splitlines() if ln.startswith("JUDGE tests/test_body.py::test_body: ")]
    assert len(line) == 1 and "the fix changes only test files and documents (%s)" % changed in line[0], out


def test_without_main_in_the_checkout_the_age_of_a_fix_is_not_guessed(toy, capsys):
    repo, c = toy
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"])])
    assert code == 1 and "origin/main is not in this checkout" in lines_of(out)[0], out


def test_a_test_that_passes_on_the_parent_is_red(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_a_number", c["fix"])])
    assert code == 1
    (line,) = lines_of(out)
    assert "this test does not prove the defect: it passes on the parent of its fix %s" % c["fix"][:12] in line
    assert line.endswith("Rule: ci-14 regression registry") and ". Fix: " in line
    assert cases(Path(repo).parent / "prove.xml") == {"tests/test_toy.py::test_the_value_is_a_number": ["failure"]}


def test_one_red_row_does_not_hide_the_green_one(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"]),
                                         row("tests/test_toy.py::test_the_value_is_a_number", c["fix"])])
    assert code == 1
    assert "OK tests/test_toy.py::test_the_value_is_two" in out and len(lines_of(out)) == 1


def test_an_unknown_fix_is_red(toy, capsys):
    repo, _ = toy
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", "0" * 40)])
    assert code == 1
    assert "cannot be found" in lines_of(out)[0]


def test_a_fix_the_clone_lacks_is_fetched_from_origin(toy, tmp_path, capsys):
    repo, c = toy
    git(repo, "checkout", "-q", "-b", "change")  # the change is a branch of the origin, and main is where it was before it
    git(repo, "branch", "-q", "-f", "main", git(repo, "rev-parse", "refs/remotes/origin/main"))
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--depth=1", "--no-single-branch", repo.as_uri(), str(clone))
    assert git(clone, "rev-parse", "--is-shallow-repository") == "true"
    assert subprocess.run(["git", "-C", str(clone), "cat-file", "-e", c["fix"] + "^{commit}"]).returncode != 0
    code, out = run_prove(clone, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out


def test_a_fix_in_another_repository_is_listed_and_is_not_red(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_a_number", c["fix"], repo="oss-invisible/playwright")])
    assert code == 0, out
    assert "tests/test_toy.py::test_the_value_is_a_number: proved by oss-invisible/playwright's pull request" in out
    assert cases(Path(repo).parent / "prove.xml") == {}, "nothing was proved here, so no case"


def test_a_row_that_main_already_has_is_not_run(toy, capsys):
    repo, c = toy
    old = row("tests/test_toy.py::test_the_value_is_a_number", c["fix"])  # would be red if it were run
    code, out = run_prove(repo, capsys, [old], main=[old])
    assert code == 0 and "no new row" in out, out


@pytest.mark.parametrize("case", ["the-row-it-names-is-still-there", "a-second-row-names-it", "it-takes-another-fix"])
def test_a_row_that_only_says_it_replaces_an_old_one_is_proved(toy, capsys, case):
    """`replaced` alone makes no row old: it must be the one heir of a row of main that left, with every other field kept."""
    repo, c = toy
    old = row("tests/test_toy.py::test_old_name", c["fix"])
    says = {"old": old["test"], "why": "renamed", "pr": REPO + "#2"}
    bad = row("tests/test_toy.py::test_the_value_is_a_number", c["fix"], replaced=says)  # proves nothing: green on the parent
    rows = {"the-row-it-names-is-still-there": [old, bad],
            "a-second-row-names-it": [row("tests/test_toy.py::test_the_value_is_two", c["fix"], replaced=says), bad],
            "it-takes-another-fix": [dict(bad, fix="%s@%s" % (REPO, c["head"]))]}[case]
    code, out = run_prove(repo, capsys, rows, main=[old])
    assert code == 1 and "test_the_value_is_a_number" in lines_of(out)[0], out


def _renamed(toy, capsys, new_body, *, new_id="tests/test_new.py::test_new_name", old_body="assert isinstance(toy.VALUE, int)"):
    """Main holds the fix and the old test, with its row; the change under judgement gives the test another name, in another file."""
    repo, c = toy
    put(repo, "tests/test_old.py", "import toy\n\n\ndef test_old_name():\n    %s\n" % old_body)
    git(repo, "update-ref", "refs/remotes/origin/main", commit(repo, "the old test"))
    (Path(repo) / "tests" / "test_old.py").unlink()
    put(repo, "tests/test_new.py", "import toy\n\n\ndef test_new_name():\n    %s\n" % new_body)
    commit(repo, "the test under another name")
    old = row("tests/test_old.py::test_old_name", c["fix"])
    new = row(new_id, c["fix"], replaced={"old": old["test"], "why": "renamed", "pr": REPO + "#2"})
    return c, run_prove(repo, capsys, [new], main=[old])


def test_a_renamed_row_is_not_new(toy, capsys):
    c, (code, out) = _renamed(toy, capsys, "assert isinstance(toy.VALUE, int)")  # green on the parent: it would be red if it were run
    assert code == 0 and "no new row" in out, out
    assert ("JUDGE tests/test_new.py::test_new_name: replaces tests/test_old.py::test_old_name and its body is the same, so it is not run again; "
            "fix %s@%s" % (REPO, c["fix"][:12])) in out, out


def test_a_renamed_row_whose_test_says_something_else_is_proved(toy, capsys):
    _, (code, out) = _renamed(toy, capsys, "assert toy.VALUE")  # it passes on the parent too
    assert code == 1 and "test_new_name): this test does not prove the defect" in lines_of(out)[0], out


def test_a_renamed_row_with_another_body_that_fails_on_the_parent_by_assertion_is_green(toy, capsys):
    """Its fix is the one main's row names, so it is not asked to be a commit of this change."""
    c, (code, out) = _renamed(toy, capsys, "assert toy.VALUE == 2")
    assert code == 0, out
    assert "JUDGE tests/test_new.py::test_new_name: fix %s@%s; on the parent of the fix: assert 1 == 2" % (REPO, c["fix"][:12]) in out, out


def test_a_renamed_row_that_changes_kind_is_proved_as_what_it_is(toy, capsys):
    _, (code, out) = _renamed(toy, capsys, "assert toy.VALUE == 2", new_id="gtest:Toy.NewName")
    assert code == 1 and "gtest:Toy.NewName" in lines_of(out)[0], out  # a gtest with no red run is not proved


@pytest.mark.parametrize("old_id, new_id, said", [
    ("gtest:Toy.OldName", "gtest:Toy.NewName", "a row of this kind cannot be compared or run again here"),
    ("node:tests/old.test.mjs#the value", "node:tests/new.test.mjs#the value", "its body is the same, so it is not run again"),
], ids=["a-gtest", "a-node-file-that-only-moved"])
def test_a_renamed_row_that_is_not_run_again_is_named_for_the_judge(toy, capsys, old_id, new_id, said):
    repo, c = toy
    put(repo, "tests/old.test.mjs", "// the value\n")
    git(repo, "update-ref", "refs/remotes/origin/main", commit(repo, "the old test"))
    (Path(repo) / "tests" / "old.test.mjs").rename(Path(repo) / "tests" / "new.test.mjs")
    commit(repo, "the test under another name")
    old = row(old_id, c["fix"])
    code, out = run_prove(repo, capsys, [row(new_id, c["fix"], replaced={"old": old_id, "why": "renamed", "pr": REPO + "#2"})], main=[old])
    assert code == 0 and "JUDGE %s: replaces %s" % (new_id, old_id) in out and said in out, out


# -------------------------------------------------------------------- a rule that was wrong is overturned: the heir is proved as a new row

OLD_RULE = "tests/test_toy.py::test_the_value_is_two"
NEW_RULE = "tests/test_rule.py::test_the_value_is_three"
WHY_WRONG = "two was never right: the product is three"


def _overturned(toy, new_body="assert VALUE == 3", **changes):
    """main holds the old rule (VALUE is two), with its test and its fix; the change under judgement corrects the product (VALUE is
    three), removes the old test and brings the new one. Returns (repo, c, the row of main, its heir)."""
    repo, c = toy
    git(repo, "update-ref", "refs/remotes/origin/main", c["head"])
    put(repo, "src/toy/__init__.py", "VALUE = 3\n")
    c["fix2"] = commit(repo, "the correction")
    (Path(repo) / "tests" / "test_toy.py").unlink()
    commit(repo, "the old rule goes")
    put(repo, "tests/test_rule.py", "from toy import VALUE\n\n\ndef test_the_value_is_three():\n    %s\n" % new_body)
    c["head2"] = commit(repo, "the new rule")
    old = row(OLD_RULE, c["fix"])
    says = {"old": OLD_RULE, "why": "the rule is the other one", "pr": REPO + "#2", "overturned": WHY_WRONG}
    new = row(NEW_RULE, c["fix2"], defect="the rule asked for two", replaced=says)
    new.update(changes)
    return repo, c, old, new


def judged_overturned(out):
    return [ln for ln in out.splitlines() if ln.startswith("JUDGE OVERTURNED ")]


def test_an_overturned_rule_is_proved_as_a_new_row_and_named_for_the_judge(toy, capsys):
    repo, c, old, new = _overturned(toy)
    code, out = run_prove(repo, capsys, [new], main=[old])
    assert code == 0, out
    assert "OK %s: it fails on the parent %s" % (NEW_RULE, c["head"][:12]) in out, out
    assert "JUDGE %s: fix %s@%s; on the parent of the fix: assert 2 == 3" % (NEW_RULE, REPO, c["fix2"][:12]) in out, out
    assert judged_overturned(out) == [
        "JUDGE OVERTURNED %s: was \"the value was one\", fix %s@%s; now %s: \"the rule asked for two\", fix %s@%s; why: %s"
        % (OLD_RULE, REPO, c["fix"][:12], NEW_RULE, REPO, c["fix2"][:12], WHY_WRONG)], out


def test_an_overturned_rule_whose_test_passes_on_the_parent_of_its_fix_is_red(toy, capsys):
    repo, c, old, new = _overturned(toy, new_body="assert VALUE")
    code, out = run_prove(repo, capsys, [new], main=[old])
    assert code == 1 and "this test does not prove the defect" in lines_of(out)[0], out
    assert len(judged_overturned(out)) == 1, out


def test_an_overturned_rule_is_run_even_when_its_body_is_the_old_one(toy, capsys):
    """A renamed row with the same body is not run again; an overturned one is a new row whatever its body says."""
    repo, c, old, new = _overturned(toy, new_body="assert VALUE == 2")
    code, out = run_prove(repo, capsys, [new], main=[old])
    assert code == 1 and "not run again" not in out and NEW_RULE in lines_of(out)[0], out


@pytest.mark.parametrize("case, said", [
    ("on-main", "is already on main"),
    ("the-old-fix", "is already on main"),
    ("only-the-test", "changes only the test, the registry or documents"),
    ("another-repository", "an overturned rule is proved here"),
])
def test_the_fix_of_an_overturned_rule_is_a_correction_of_this_change(toy, capsys, case, said):
    repo, c, old, new = _overturned(toy)
    if case == "on-main":
        git(repo, "update-ref", "refs/remotes/origin/main", c["head2"])
    elif case == "the-old-fix":
        new["fix"] = old["fix"]
    elif case == "only-the-test":
        new["fix"] = "%s@%s" % (REPO, c["head2"])
    else:
        new["fix"] = "oss-invisible/elsewhere@%s" % c["fix2"]
    code, out = run_prove(repo, capsys, [new], main=[old])
    assert code == 1 and said in lines_of(out)[0], out
    assert len(judged_overturned(out)) == 1, out


def test_an_overturned_rule_is_never_proved_by_the_older_rule(toy, capsys, monkeypatch):
    repo, c, old, new = _overturned(toy)
    git(repo, "update-ref", "refs/remotes/origin/main", c["head2"])
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    monkeypatch.delenv("GITHUB_REF", raising=False)
    monkeypatch.setattr(reg, "_rows_before_the_rules", lambda root: {(new["test"], new["fix"])})
    code, out = run_prove(repo, capsys, [new], main=[old])
    assert code == 1 and "is already on main" in lines_of(out)[0], out


def test_the_overturned_line_is_printed_on_the_leg_that_does_not_run_the_row(toy, capsys):
    repo, c, old, new = _overturned(toy)
    code, out = run_prove(repo, capsys, [dict(new, os=["linux"])], main=[dict(old, os=["linux"])], extra=["--os", "windows"])
    assert code == 0 and len(judged_overturned(out)) == 1, out


def test_an_overturned_row_is_new_and_neither_renamed_nor_filled(toy, tmp_path):
    repo, c, old, new = _overturned(toy)
    pending = dict(old, red_on_old="pending", red_kind="test-on-base")
    for main_row in (old, pending):
        main = tmp_path / "main.json"
        main.write_text(json.dumps([main_row]), encoding="utf-8")
        assert reg.new_rows([new], str(main)) == ([new], [])
        assert reg.renamed_rows([new], str(main)) == []
        assert reg.filled_rows([new], str(main)) == ([], [])


def test_with_no_new_row_the_job_says_so_and_is_green(toy, capsys):
    repo, _ = toy
    code, out = run_prove(repo, capsys, [])
    assert code == 0 and out.strip() == "OK ci_regressions prove: no new row"


def test_a_row_of_the_other_system_is_left_to_that_leg(toy, capsys):
    repo, c = toy
    windows = row("tests/test_toy.py::test_the_value_is_a_number", c["fix"], os=["windows"], why_os="a windows-only mechanism")
    code, out = run_prove(repo, capsys, [windows], extra=["--os", "linux"])
    assert code == 0 and "no new row to prove here" in out, out
    code, out = run_prove(repo, capsys, [windows], extra=["--os", "windows"])
    assert code == 1 and "does not prove the defect" in out


def test_a_tree_id_cannot_be_proved_here_and_is_red(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("tree:tests/test_toy.py::test_the_value_is_two", c["fix"])])
    assert code == 1 and "a tree id cannot be proved here" in lines_of(out)[0]


def test_an_id_the_file_does_not_hold_is_red(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_nothing_of_this_name", c["fix"])])
    assert code == 1 and "did not run on the parent" in lines_of(out)[0]


def test_the_parents_code_is_what_the_test_imports_and_the_head_files_it_needs_come_along(toy, capsys):
    """A helper of tests/ that only the head has is copied; `toy` is imported from the parent's src."""
    repo, c = toy
    put(repo, "tests/_helper.py", "WHERE = 'src/toy/__init__.py'\nTWO = 2\n")
    put(repo, "tests/test_uses_both.py",
        "import toy\nfrom _helper import WHERE, TWO\n\n\ndef test_both():\n    assert toy.__file__.replace(chr(92), '/').endswith(WHERE)\n    assert toy.VALUE == TWO\n")
    commit(repo, "a test with a helper")
    code, out = run_prove(repo, capsys, [row("tests/test_uses_both.py::test_both", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent" in out and "1 failed" in out, "it failed on the value, not on a missing helper (an error would say `error`)"


def test_a_file_that_the_test_does_not_import_is_not_copied(toy):
    repo, c = toy
    put(repo, "tests/conftest.py", "")
    put(repo, "tests/_unrelated.py", "")
    put(repo, "tests/test_other.py", "def test_o():\n    pass\n")
    commit(repo, "more files")
    got = reg._files_to_copy(Path(repo), "tests/test_toy.py")
    assert got == ["tests/test_toy.py"], "not even the conftest.py: the parent has its own"


def test_the_temporary_trees_are_removed_green_or_red(toy, capsys):
    repo, c = toy
    before = worktrees(repo)
    run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"]),
                             row("tests/test_toy.py::test_the_value_is_a_number", c["fix"]),
                             row("tests/test_toy.py::test_nothing", c["fix"])])
    assert worktrees(repo) == before


def test_a_bad_usage_exits_two(capsys):
    for argv in (["prove"], ["prove", "--registry", "r", "--repo", "not-a-repo"], ["prove", "--registry", "r", "--repo", "a/b", "--os", "macos"]):
        with pytest.raises(SystemExit) as exc:
            reg.main(argv)
        assert exc.value.code == 2
    capsys.readouterr()


# -------------------------------------------------------------------- check: a new row carries no URL


URLS = {"red_on_old": "oss-invisible/core/actions/runs/123456", "red_kind": "test-on-base"}


def check(tmp_path, capsys, rows, main):
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / "test_x.py").write_text("def test_y():\n    pass\n\n\ndef test_p():\n    pass\n", encoding="utf-8")
    (tmp_path / "r.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "m.json").write_text(json.dumps(main), encoding="utf-8")
    code = reg.main(["check", "--registry", str(tmp_path / "r.json"), "--main-registry", str(tmp_path / "m.json"), "--root", str(tmp_path),
                     "--python", sys.executable])
    return code, capsys.readouterr().out


FIX = "oss-invisible/core@" + "a" * 40


def test_a_new_row_with_red_on_old_is_refused_and_the_message_names_the_job(tmp_path, capsys):
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40, **URLS)], main=[])
    assert code == 1
    (line,) = lines_of(out)
    assert "a new row carries red_on_old and red_kind" in line and "regressions-prove" in line and "is the proof" in line


def test_a_new_row_with_only_red_kind_is_refused(tmp_path, capsys):
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40, red_kind="test-on-base")], main=[])
    assert code == 1 and "a new row carries red_kind" in out


def test_a_new_row_without_them_is_green(tmp_path, capsys):
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40)], main=[])
    assert code == 0, out


def test_an_old_row_keeps_its_red_on_old_and_a_new_one_beside_it_has_none(tmp_path, capsys):
    old = row("tests/test_x.py::test_y", "a" * 40, **URLS)
    code, out = check(tmp_path, capsys, [old, row("tests/test_x.py::test_p", "a" * 40)], main=[old])
    assert code == 0, out


def test_an_old_row_that_loses_its_red_on_old_is_red(tmp_path, capsys):
    old = row("tests/test_x.py::test_y", "a" * 40, **URLS)
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40)], main=[old])
    assert code == 1 and "a row of main changed (red_kind, red_on_old)" in out


def test_a_replacement_of_an_old_row_keeps_the_urls_it_had(tmp_path, capsys):
    old = row("tests/test_x.py::test_gone", "a" * 40, **URLS)
    new = row("tests/test_x.py::test_y", "a" * 40, replaced={"old": old["test"], "why": "renamed", "pr": REPO + "#2"}, **URLS)
    code, out = check(tmp_path, capsys, [new], main=[old])
    assert code == 0, out


def test_the_urls_come_together_or_not_at_all(tmp_path, capsys):
    old = row("tests/test_x.py::test_y", "a" * 40, red_on_old=URLS["red_on_old"])
    code, out = check(tmp_path, capsys, [old], main=[old])
    assert code == 1 and "together" in out


# -------------------------------------------------------------------- the job


def _spec():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_the_prove_job_exists_runs_on_both_systems_and_is_never_skipped():
    spec = _spec()
    job = spec["jobs"]["regressions-prove"]
    assert "if" not in job, "a skipped job would read as a pass to nobody: the job always runs and says `no new row`"
    assert job["strategy"]["matrix"]["os"] == ["ubuntu-latest", "windows-latest"]
    assert any((s.get("with") or {}).get("fetch-depth") == 0 for s in job["steps"]), "the fixes must be reachable"
    on = spec.get("on", spec.get(True))
    assert "pull_request" in on and "merge_group" in on, "the proof runs in the pull request and again in the merge queue"


def test_the_gate_needs_the_prove_job_and_wants_success():
    gate = _spec()["jobs"]["gate"]
    assert "regressions-prove" in gate["needs"]
    run = "\n".join(s.get("run", "") for s in gate["steps"])
    assert 'test "${{ needs.regressions-prove.result }}" = "success"' in run, "not 'success or skipped'"
    assert gate["if"] == "always()"


def _prove_step():
    job = _spec()["jobs"]["regressions-prove"]
    return next(s for s in job["steps"] if "prove" in s.get("run", "") and "git show" in s["run"])


def test_the_prove_job_reads_the_checker_and_the_registry_from_main():
    step = _prove_step()["run"]
    assert "git show origin/main:scripts/ci_regressions.py" in step and "git show origin/main:ci/regressions.json" in step
    assert "git show origin/main:scripts/ci_skips.py" in step, "the checker imports ci_skips from its own folder"
    assert " prove --registry ci/regressions.json --main-registry " in step and '--repo "$GITHUB_REPOSITORY"' in step
    assert "red_on_old" not in step


def test_the_prove_job_never_reads_the_judge_from_the_branch():
    """Negative control: take away every read from main, and nothing of the branch's checker is left in the job."""
    job = json.dumps(_spec()["jobs"]["regressions-prove"])
    assert "origin/main:scripts/ci_regressions.py" in job
    rest = job.replace("origin/main:scripts/ci_regressions.py", "").replace("origin/main:scripts/ci_skips.py", "")
    assert "scripts/ci_regressions" not in rest and "scripts/ci_skips" not in rest, "the judge is main's; a copy of the branch's is never used"
    assert "cp scripts" not in rest and "falling back" not in rest and "copy of this branch" not in rest
    assert "ci_regressions.py" in rest, "the control sees the checker the step runs from its own folder"


# The step itself, run by bash on a toy repository whose `origin/main` is a ref of its own: the three cases of the job.

import shutil

_MAIN_WITHOUT_PROVE = "import sys\nprint('a checker of main with no prove')\nsys.exit(0)\n"
_DECOY = "import sys\nprint('THE BRANCH CHECKER RAN')\nsys.exit(0)\n"


def _step_script():
    return _prove_step()["run"]


@pytest.fixture
def judged(tmp_path):
    """A repository with main at c1 and a branch at c2; returns a function that sets what main and the branch hold and runs the step."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.fail("the job runs its step with bash: this test needs it")
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")

    def run(*, main_checker, main_rows, branch_rows, branch_checker=_DECOY):
        put(work, "scripts/ci_regressions.py", main_checker)
        put(work, "scripts/ci_skips.py", (ROOT / "scripts" / "ci_skips.py").read_text(encoding="utf-8"))
        put(work, "ci/regressions.json", json.dumps(main_rows))
        git(work, "checkout", "-q", "-B", "main")
        main_sha = commit(work, "main")
        git(work, "update-ref", "refs/remotes/origin/main", main_sha)
        git(work, "checkout", "-q", "-B", "branch")
        put(work, "scripts/ci_regressions.py", branch_checker)  # what the branch holds must never be the judge
        put(work, "ci/regressions.json", json.dumps(branch_rows))
        commit(work, "branch")
        script = tmp_path / "step.sh"
        script.write_text(_step_script(), encoding="utf-8", newline="\n")
        env = {**os.environ, "RUNNER_TEMP": str(tmp_path / "runner"), "GITHUB_REPOSITORY": REPO, "PROVE_OS": "linux",
               "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]}
        (tmp_path / "runner").mkdir(exist_ok=True)
        return subprocess.run([bash, str(script)], cwd=work, env=env, capture_output=True, text=True, timeout=300)

    return run


def _new(test="tests/test_toy.py::test_x"):
    return row(test, "a" * 40)


def test_main_without_prove_and_no_row_added_is_green_and_says_nothing_to_prove(judged):
    out = judged(main_checker=_MAIN_WITHOUT_PROVE, main_rows=[_new()], branch_rows=[_new()])
    assert out.returncode == 0, out.stdout + out.stderr
    assert "main's checker has no prove; this change adds no row, nothing to prove" in out.stdout
    assert "THE BRANCH CHECKER RAN" not in out.stdout


def test_main_without_prove_and_a_row_added_is_red(judged):
    out = judged(main_checker=_MAIN_WITHOUT_PROVE, main_rows=[], branch_rows=[_new()])
    assert out.returncode == 1, out.stdout + out.stderr
    assert "a row cannot be proved before main's checker can prove it" in out.stdout
    assert "THE BRANCH CHECKER RAN" not in out.stdout


def test_main_with_prove_decides_and_the_branch_checker_is_never_run(judged):
    """The branch holds a checker that always says fine; the row has a fix that does not exist, so main's prove is red."""
    real = SCRIPT.read_text(encoding="utf-8")
    red = judged(main_checker=real, main_rows=[], branch_rows=[_new()])
    assert red.returncode == 1, red.stdout + red.stderr
    assert "cannot be found" in red.stdout and "THE BRANCH CHECKER RAN" not in red.stdout
    green = judged(main_checker=real, main_rows=[_new()], branch_rows=[_new()])
    assert green.returncode == 0 and "no new row" in green.stdout, green.stdout + green.stderr
    assert "THE BRANCH CHECKER RAN" not in green.stdout


# -------------------------------------------------------------------- the registry check of the short check reads its judge from main too


def _check_step():
    job = yaml.safe_load(SHORT.read_text(encoding="utf-8"))["jobs"]["short"]
    return next(s for s in job["steps"] if s.get("name") == "regression registry (ci-14)")


def test_the_registry_check_step_holds_no_copy_of_the_branchs_judge():
    step = _check_step()["run"]
    assert "cp scripts/" not in step and "falling back" not in step and "copy of this branch" not in step
    assert "scripts/ci_regressions.py" not in step.replace("origin/main:scripts/ci_regressions.py", ""), "no other reading of the checker"
    comment = SHORT.read_text(encoding="utf-8").split("# RULE ci-14: THE REGISTRY OF REGRESSION TESTS", 1)[1].split("- name: regression registry", 1)[0]
    assert "never from the branch" in comment and "RED" in comment and "no --suites" in comment and "gate" in comment


@pytest.fixture
def check_step_on(tmp_path):
    bash = shutil.which("bash")
    if bash is None:
        pytest.fail("the job runs its step with bash: this test needs it")
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")

    def run(*, on_main):
        """`on_main`: the names of the scripts origin/main holds. The branch always holds a decoy of both."""
        for name in on_main:
            real = ROOT / "scripts" / name
            put(work, "scripts/" + name, real.read_text(encoding="utf-8"))
        put(work, "ci/regressions.json", "[]")
        put(work, "README.md", "x")
        git(work, "checkout", "-q", "-B", "main")
        main_sha = commit(work, "main")
        git(work, "update-ref", "refs/remotes/origin/main", main_sha)
        git(work, "checkout", "-q", "-B", "branch")
        for name in ("ci_regressions.py", "ci_skips.py"):
            put(work, "scripts/" + name, _DECOY)
        commit(work, "branch")
        script = tmp_path / "check.sh"
        script.write_text(_check_step()["run"], encoding="utf-8", newline="\n")
        (tmp_path / "runner").mkdir(exist_ok=True)
        env = {**os.environ, "RUNNER_TEMP": str(tmp_path / "runner"), "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]}
        return subprocess.run([bash, "-e", str(script)], cwd=work, env=env, capture_output=True, text=True, timeout=300)

    return run


@pytest.mark.parametrize("missing", ["ci_regressions.py", "ci_skips.py"])
def test_the_registry_check_is_red_when_main_lacks_a_script_and_the_branchs_decoy_never_runs(check_step_on, missing):
    out = check_step_on(on_main=[n for n in ("ci_regressions.py", "ci_skips.py") if n != missing])
    assert out.returncode == 1, out.stdout + out.stderr
    assert "scripts/%s is not on origin/main" % missing in out.stdout and "the judge is read from main" in out.stdout
    assert "THE BRANCH CHECKER RAN" not in out.stdout + out.stderr


def test_the_registry_check_runs_main_s_checker_when_main_has_both(check_step_on):
    """The control of the two above: the step is not red for any other reason."""
    out = check_step_on(on_main=["ci_regressions.py", "ci_skips.py"])
    assert out.returncode == 0, out.stdout + out.stderr
    assert "OK ci_regressions check" in out.stdout and "THE BRANCH CHECKER RAN" not in out.stdout


# -------------------------------------------------------------------- change 1: a pytest row outside tests/ (the series' tools/tests/ and scripts/ci/)


SERIES_TEST = """\
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # the way the series' tests find the code under test
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import engine
from tools import engine as through_the_package
from _helper import EXPECTED


def test_the_engine_value(two):
    assert engine.VALUE == EXPECTED == two
    assert through_the_package.VALUE == two


def test_the_cwd_is_the_root_of_the_tree():
    assert Path.cwd().resolve() != Path(__file__).resolve().parents[2]
"""


@pytest.fixture
def series(tmp_path):
    """A repository with no src/: tools/engine.py is the code under test (VALUE 1, then 2 at the fix); tools/tests/conftest.py is on the
    parent; the test and its helper live in tools/tests/ and exist in the head only."""
    repo = tmp_path / "series"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, "tools/__init__.py", "")
    put(repo, "tools/engine.py", "VALUE = 1\n")
    put(repo, "tools/tests/conftest.py", "import pytest\n\n\n" + "\n".join(["@pytest.fixture", "def two():", "    return 2", ""]))
    c1 = commit(repo, "the defect")
    git(repo, "update-ref", "refs/remotes/origin/main", c1)
    put(repo, "tools/engine.py", "VALUE = 2\n")
    c2 = commit(repo, "the fix")
    put(repo, "tools/tests/_helper.py", "EXPECTED = 2\n")
    put(repo, "tools/tests/test_engine.py", SERIES_TEST)
    commit(repo, "the tests")
    return repo, {"parent": c1, "fix": c2}


def test_a_pytest_row_in_tools_tests_runs_on_the_parent_with_its_own_folder_and_the_parents_code(series, capsys):
    """The helper of tools/tests/ comes from the head and its conftest.py from the parent; `engine` (tools/engine.py, the code under test) is the parent's, also
    when it is imported through the package: a copy of it from the head would make the test pass on the old code."""
    repo, c = series
    code, out = run_prove(repo, capsys, [row("tools/tests/test_engine.py::test_the_engine_value", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out and "1 failed" in out


def test_a_series_test_runs_with_the_root_of_the_parent_tree_as_its_working_directory(series, capsys):
    repo, c = series
    code, out = run_prove(repo, capsys, [row("tools/tests/test_engine.py::test_the_cwd_is_the_root_of_the_tree", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent" in out


def test_the_modules_of_the_code_under_test_are_not_files_to_copy_and_the_helpers_of_the_folder_are(series):
    repo, _ = series
    assert reg._files_to_copy(Path(repo), "tools/tests/test_engine.py") == ["tools/tests/_helper.py", "tools/tests/test_engine.py"]


def test_the_import_scope_is_the_folder_of_the_test_file_and_its_tests_folder_when_it_has_one():
    assert reg._import_scope("tests/test_x.py") == "tests"
    assert reg._import_scope("tests/sub/test_x.py") == "tests"
    assert reg._import_scope("tools/tests/test_x.py") == "tools/tests"
    assert reg._import_scope("scripts/ci/test_x.py") == "scripts/ci"
    assert reg._import_scope("test_x.py") is None


def test_a_core_test_still_brings_its_helpers_from_tests_and_a_test_in_scripts_ci_brings_them_from_its_folder(toy):
    repo, _ = toy
    put(repo, "tests/_h.py", "")
    put(repo, "tests/test_h.py", "import _h\nfrom tests import _h as again\n\n\ndef test_h():\n    pass\n")
    put(repo, "scripts/ci/_h2.py", "")
    put(repo, "scripts/ci/other.py", "")
    put(repo, "scripts/ci/test_h2.py", "import _h2\n\n\ndef test_h2():\n    pass\n")
    commit(repo, "helpers")
    assert reg._files_to_copy(Path(repo), "tests/test_h.py") == ["tests/_h.py", "tests/test_h.py"]
    assert reg._files_to_copy(Path(repo), "scripts/ci/test_h2.py") == ["scripts/ci/_h2.py", "scripts/ci/test_h2.py"]


# -------------------------------------------------------------------- change 2: a gtest: or xpcshell: row, proved by a red run through the GitHub API


SERIES_REPO = "oss-invisible/firefox_antidetect_patch"
RUN = "%s/actions/runs/777" % SERIES_REPO
ON_BASE = {"red_on_old": RUN, "red_kind": "test-on-base"}


def junit_xml(*cases):
    """cases: (classname, name, outcome) with outcome failed, passed or skipped."""
    out = ['<?xml version="1.0"?><testsuites><testsuite name="s">']
    for classname, name, outcome in cases:
        body = {"failed": '<failure message="boom"/>', "skipped": "<skipped/>", "passed": ""}[outcome]
        out.append('<testcase classname="%s" name="%s">%s</testcase>' % (classname, name, body))
    out.append("</testsuite></testsuites>")
    return "".join(out)


class FakeGh:
    """The runner the prove command takes: `gh` is answered from tables, `git` runs for real (the toy clone is local)."""

    def __init__(self, names, files, logs=None, fail=(), pages=1, job_run=None, job_labels=None, old_gh=False):
        self.names, self.files, self.logs, self.fail, self.pages = names, files, logs or {}, set(fail), pages
        self.job_run = job_run or {}  # job id -> the run it belongs to (default: run 777)
        self.job_labels = job_labels or {}  # job id -> its runs-on labels (default: a Linux build job)
        self.old_gh = old_gh  # a gh from before `--allow-escape-sequences`: it knows no such flag and prints any log
        self.calls = []

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return subprocess.run(argv, capture_output=True, text=True)
        if "gh" in self.fail:
            return subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 500")
        if argv[:3] == ["gh", "api", "--paginate"]:
            assert argv[3] == "repos/%s/actions/runs/777/artifacts" % SERIES_REPO
            rows = [{"name": n, "expired": False} for n in self.names]
            chunks = [rows[i::self.pages] for i in range(self.pages)]
            return subprocess.CompletedProcess(argv, 0, "".join(json.dumps({"total_count": len(rows), "artifacts": c}) for c in chunks), "")
        if argv[0] == "gh" and argv[1] == "api" and "/actions/jobs/" in argv[2]:
            job = argv[2].split("/actions/jobs/")[1].split("/")[0]
            assert argv[2].startswith("repos/%s/" % SERIES_REPO)
            if not argv[2].endswith("/logs"):
                return subprocess.CompletedProcess(argv, 0, json.dumps({"id": int(job), "run_id": self.job_run.get(job, 777), "name": "build", "labels": self.job_labels.get(job, ["latitude-1-1-linux-x86_64"])}), "")
            if self.old_gh and "--allow-escape-sequences" in argv:
                return subprocess.CompletedProcess(argv, 1, "", "unknown flag: --allow-escape-sequences")
            if job not in self.logs:
                return subprocess.CompletedProcess(argv, 1, "", "no log")
            if not self.old_gh and "\x1b" in self.logs[job] and "--allow-escape-sequences" not in argv:
                return subprocess.CompletedProcess(argv, 1, "", "the response contains terminal escape sequences; pass --allow-escape-sequences to output it anyway")
            return subprocess.CompletedProcess(argv, 0, self.logs[job], "")
        if argv[:3] == ["gh", "run", "download"]:
            assert argv[3] == "777" and argv[4:6] == ["-R", SERIES_REPO] and argv[6] == "-n" and argv[8] == "-D"
            name, dest = argv[7], Path(argv[9])
            if name not in self.files:
                return subprocess.CompletedProcess(argv, 1, "", "no artifact named " + name)
            for rel, text in self.files[name].items():
                put(dest, rel, text)
            return subprocess.CompletedProcess(argv, 0, "", "")
        raise AssertionError("unexpected call %r" % (argv,))


def plan_files(sha):
    return {"release-plan": {"release-plan.json": json.dumps({"run_id": 777, "series_commit": sha, "wrapper_commit": "b" * 40, "core_ref": "x", "kind": "candidate"})}}


def prove_with(toy_repo, fake, rows, tmp_path, root=None, os_name=None):
    (tmp_path / "r.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "m.json").write_text("[]", encoding="utf-8")
    return reg.prove(str(tmp_path / "r.json"), str(tmp_path / "m.json"), REPO, Path(root or toy_repo), sys.executable, None, os_name, run=fake)


GT = "gtest:Suite.Name"


def gtest_run(c, *, junit=None, plan=None, **kw):
    """A fake whose run was made on the series `plan` (default: the parent of the fix), with a failed case of GT in junitpart-linux and in junitpart-win."""
    xml = junit or junit_xml(("Suite", "Name", "failed"))
    files = {**plan_files(plan or c["parent"]), "junitpart-linux": {"a/junit.xml": xml}, "junitpart-win": {"a/junit.xml": xml}}
    return FakeGh(list(files), files, **kw)


def test_a_gtest_row_with_a_failed_case_on_a_series_before_the_fix_is_proved_through_gh(toy, tmp_path):
    repo, c = toy
    fake = gtest_run(c)
    lines, problems = prove_with(repo, fake, [row(GT, c["fix"], **ON_BASE)], tmp_path)
    assert problems == [] and lines[0].startswith("OK %s: it failed in run 777 (artifact junitpart-linux, artifact junitpart-win)" % GT), (lines, problems)
    downloads = [call[7] for call in fake.calls if call[:3] == ["gh", "run", "download"]]
    assert downloads == ["release-plan", "junitpart-linux", "junitpart-win"]
    assert ["git", "-C", str(repo), "merge-base", "--is-ancestor", c["fix"], c["parent"]] in fake.calls


def test_an_xpcshell_row_is_matched_by_name_and_a_junit_artifact_of_either_prefix_counts(toy, tmp_path):
    repo, c = toy
    files = {**plan_files(c["parent"]), "junit-windows": {"j.xml": junit_xml(("xpcshell", "toolkit/x/test_a.js", "failed"))}}
    windows = row("xpcshell:toolkit/x/test_a.js", c["fix"], os=["windows"], why_os="a windows-only mechanism", **ON_BASE)
    lines, problems = prove_with(repo, FakeGh(list(files), files), [windows], tmp_path)
    assert problems == [] and "artifact junit-windows" in lines[0], (lines, problems)


def test_the_artifact_list_may_come_in_several_pages(toy, tmp_path):
    repo, c = toy
    lines, problems = prove_with(repo, gtest_run(c, pages=2), [row(GT, c["fix"], **ON_BASE)], tmp_path)
    assert problems == [], problems


@pytest.mark.parametrize("what, make, needle", [
    ("no release-plan artifact", lambda c: FakeGh(["junitpart-linux"], {"junitpart-linux": {"j.xml": junit_xml(("Suite", "Name", "failed"))}}), "has no release-plan artifact"),
    ("no junit artifact", lambda c: FakeGh(["release-plan"], plan_files(c["parent"])), "no junit artifact"),
    ("an artifact whose name is not a junit one", lambda c: FakeGh(["release-plan", "other-linux"], {**plan_files(c["parent"]), "other-linux": {"j.xml": junit_xml(("Suite", "Name", "failed"))}}), "no junit artifact"),
    ("no case of the id", lambda c: gtest_run(c, junit=junit_xml(("Suite", "Other", "failed"))), "no case of this id"),
    ("a case that passed", lambda c: gtest_run(c, junit=junit_xml(("Suite", "Name", "passed"))), "does not prove the defect"),
    ("a case that was skipped", lambda c: gtest_run(c, junit=junit_xml(("Suite", "Name", "skipped"))), "does not prove the defect"),
    ("a series that is the fix", lambda c: gtest_run(c, plan=c["fix"]), "contains the fix"),
    ("a series after the fix", lambda c: gtest_run(c, plan=c["head"]), "contains the fix"),
    ("gh failing", lambda c: gtest_run(c, fail=["gh"]), "gh could not list"),
    ("a plan that names no commit", lambda c: FakeGh(["release-plan", "junitpart-linux"], {"release-plan": {"release-plan.json": "{}"}}), "no release-plan.json with a series_commit"),
    ("a download that fails", lambda c: FakeGh(["release-plan", "junitpart-linux"], plan_files(c["parent"])), "could not download the artifact junitpart-linux"),
])
def test_what_cannot_be_decided_is_red(toy, tmp_path, what, make, needle):
    repo, c = toy
    lines, problems = prove_with(repo, make(c), [row(GT, c["fix"], **ON_BASE)], tmp_path)
    assert len(problems) == 1 and needle in problems[0], (what, lines, problems)
    assert problems[0].startswith("FAIL ") and problems[0].endswith("Rule: ci-14 regression registry") and ". Fix: " in problems[0]


# change 3: only the artifacts of the system being proved prove a gtest:/xpcshell: row


FAILED = junit_xml(("Suite", "Name", "failed"))
PASSED = junit_xml(("Suite", "Name", "passed"))


def named_run(c, artifacts):
    """A fake whose run holds the junit artifacts `artifacts` (name -> junit text), on the parent of the fix."""
    files = {**plan_files(c["parent"]), **{name: {"a/junit.xml": xml} for name, xml in artifacts.items()}}
    return FakeGh(list(files), files)


LINUX_ONLY = {"junitpart-gtest-red-on-old-linux-x86_64": FAILED}


def test_a_linux_artifact_does_not_prove_the_windows_leg(toy, tmp_path):
    repo, c = toy
    fake = named_run(c, {**LINUX_ONLY, "junitpart-gtest-red-on-old-win-x86_64": PASSED})
    lines, problems = prove_with(repo, fake, [row(GT, c["fix"], **ON_BASE)], tmp_path, os_name="windows")
    assert len(problems) == 1 and lines == [], (lines, problems)
    assert "no failed case in an artifact of windows in run 777" in problems[0] and "junitpart-gtest-red-on-old-win-x86_64" in problems[0], problems
    assert "Fix: point red_on_old at a run" in problems[0] and "whose windows junit holds a failed case" in problems[0]
    assert problems[0].endswith("Rule: ci-14 regression registry")
    downloads = [call[7] for call in fake.calls if call[:3] == ["gh", "run", "download"]]
    assert "junitpart-gtest-red-on-old-linux-x86_64" not in downloads, downloads


def test_a_run_with_only_a_linux_artifact_says_so_for_windows(toy, tmp_path):
    repo, c = toy
    lines, problems = prove_with(repo, named_run(c, LINUX_ONLY), [row(GT, c["fix"], **ON_BASE)], tmp_path, os_name="windows")
    assert len(problems) == 1 and "no failed case in an artifact of windows" in problems[0] and "no junit artifact names windows" in problems[0], problems
    assert "junitpart-gtest-red-on-old-linux-x86_64" in problems[0]  # the artifacts of the run are listed


def test_each_system_proves_its_own_leg_with_its_own_artifact(toy, tmp_path):
    repo, c = toy
    both = {**LINUX_ONLY, "junitpart-gtest-red-on-old-win-x86_64": FAILED}
    lines, problems = prove_with(repo, named_run(c, both), [row(GT, c["fix"], **ON_BASE)], tmp_path, os_name="windows")
    assert problems == [] and "artifact junitpart-gtest-red-on-old-win-x86_64" in lines[0] and "linux-x86_64" not in lines[0], (lines, problems)
    lines, problems = prove_with(repo, named_run(c, both), [row(GT, c["fix"], **ON_BASE)], tmp_path, os_name="linux")
    assert problems == [] and "artifact junitpart-gtest-red-on-old-linux-x86_64" in lines[0], (lines, problems)


def test_with_no_os_each_system_of_the_row_needs_its_own_failed_case(toy, tmp_path):
    repo, c = toy
    lines, problems = prove_with(repo, named_run(c, LINUX_ONLY), [row(GT, c["fix"], **ON_BASE)], tmp_path)
    assert len(problems) == 1 and "no failed case in an artifact of windows" in problems[0], (lines, problems)
    narrow = row(GT, c["fix"], os=["linux"], why_os="a linux-only mechanism", **ON_BASE)
    lines, problems = prove_with(repo, named_run(c, LINUX_ONLY), [narrow], tmp_path)
    assert problems == [] and "artifact junitpart-gtest-red-on-old-linux-x86_64" in lines[0], (lines, problems)


def test_an_artifact_that_names_no_system_proves_nothing(toy, tmp_path):
    repo, c = toy
    for name in ("junitpart-gtest-red-on-old-x86_64", "junit-swindow-x86_64"):
        for os_name in ("linux", "windows"):
            lines, problems = prove_with(repo, named_run(c, {name: FAILED}), [row(GT, c["fix"], **ON_BASE)], tmp_path, os_name=os_name)
            assert len(problems) == 1 and "no failed case in an artifact of %s" % os_name in problems[0], (name, os_name, lines, problems)


def test_a_gtest_row_without_its_two_fields_is_red_and_is_never_looked_up(toy, tmp_path):
    repo, c = toy
    fake = gtest_run(c)
    _, problems = prove_with(repo, fake, [row(GT, c["fix"])], tmp_path)
    assert len(problems) == 1 and "needs red_on_old" in problems[0] and fake.calls == []
    _, problems = prove_with(repo, fake, [row(GT, c["fix"], red_on_old=RUN, red_kind="defect-run")], tmp_path)
    assert len(problems) == 1 and "needs red_on_old" in problems[0] and fake.calls == []


def test_a_shallow_series_clone_is_deepened_and_the_commits_it_lacks_are_fetched(toy, tmp_path):
    repo, c = toy
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--depth=1", repo.as_uri(), str(clone))
    lines, problems = prove_with(repo, gtest_run(c), [row(GT, c["fix"], **ON_BASE)], tmp_path, root=clone)
    assert problems == [], problems
    assert git(clone, "rev-parse", "--is-shallow-repository") == "false"


def test_a_pytest_row_is_still_proved_on_the_parent_and_never_through_gh(toy, tmp_path):
    repo, c = toy
    fake = FakeGh([], {})
    lines, problems = prove_with(repo, fake, [row("tests/test_toy.py::test_the_value_is_two", c["fix"])], tmp_path)
    assert problems == [] and fake.calls == [], (lines, problems)


# check: a new gtest: or xpcshell: row carries both fields


def test_a_new_gtest_or_xpcshell_row_carries_both_fields(tmp_path, capsys):
    other = row("gtest:Other.Row", "a" * 40, **URLS)
    for test in ("gtest:Suite.Name", "xpcshell:toolkit/x/test_a.js"):
        code, out = check(tmp_path, capsys, [other, row(test, "a" * 40, **ON_BASE)], main=[other])
        assert code == 0, out
        code, out = check(tmp_path, capsys, [other, row(test, "a" * 40)], main=[other])
        assert code == 1 and "a new %s row lacks red_on_old and red_kind" % test.split(":")[0] in out
        code, out = check(tmp_path, capsys, [other, row(test, "a" * 40, red_on_old=RUN, red_kind="defect-run")], main=[other])
        assert code == 1 and "has red_kind 'defect-run'" in out and "use test-on-base" in out


def test_an_old_gtest_row_keeps_its_fields_and_a_pytest_row_still_cannot_carry_them(tmp_path, capsys):
    old = row("gtest:Other.Row", "a" * 40, red_on_old=URLS["red_on_old"], red_kind="defect-run")
    code, out = check(tmp_path, capsys, [old, row("tests/test_x.py::test_y", "a" * 40)], main=[old])
    assert code == 0, out
    code, out = check(tmp_path, capsys, [old, row("tests/test_x.py::test_y", "a" * 40, **ON_BASE)], main=[old])
    assert code == 1 and "a new row carries red_on_old and red_kind" in out


# -------------------------------------------------------------------- change 3: compile:<flag>:<what>


CE = "error: reading variable 'cache_' requires holding mutex 'mu_' [-Werror,-Wthread-safety-analysis]"
CID = "compile:thread-safety-analysis:StealthBundleFileCache"
COMPILE = {"red_on_old": RUN + "/job/55", "red_kind": "compile-on-base", "error": CE}
LOG = "2026-11-30T10:00:00.000Z StealthBundleFileCache.cpp:41:9: %s\n2026-11-30T10:00:01.000Z 1 error generated.\n" % CE


def compile_run(c, *, log=LOG, plan=None, **kw):
    return FakeGh(["release-plan"], plan_files(plan or c["parent"]), logs={"55": log}, **kw)


def test_a_compile_row_is_proved_by_the_error_line_in_the_job_log_of_a_series_before_the_fix(toy, tmp_path):
    repo, c = toy
    fake = compile_run(c)
    lines, problems = prove_with(repo, fake, [row(CID, c["fix"], **COMPILE)], tmp_path)
    assert problems == [] and lines[0].startswith("OK %s: the build of job 55 failed with that error line" % CID), (lines, problems)
    assert ["gh", "api", "repos/%s/actions/jobs/55/logs" % SERIES_REPO, "--allow-escape-sequences"] in fake.calls


@pytest.mark.parametrize("old_gh", [False, True], ids=["a_gh_that_refuses_escapes", "a_gh_that_does_not_know_the_flag"])
def test_a_compile_row_reads_a_job_log_with_escape_sequences(toy, tmp_path, old_gh):
    repo, c = toy
    fake = compile_run(c, log="\x1b[1m" + LOG + "\x1b[0m", old_gh=old_gh)
    lines, problems = prove_with(repo, fake, [row(CID, c["fix"], **COMPILE)], tmp_path)
    assert problems == [] and lines[0].startswith("OK %s: the build of job 55 failed with that error line" % CID), (lines, problems)


@pytest.mark.parametrize("what, make, needle", [
    ("an error line that is not in the log", lambda c: compile_run(c, log="1 error generated.\n"), "does not contain the error line"),
    ("an error line that differs in one character", lambda c: compile_run(c, log=LOG.replace("mu_", "mu")), "does not contain the error line"),
    ("a series that is the fix", lambda c: compile_run(c, plan=c["fix"]), "contains the fix"),
    ("no release-plan artifact", lambda c: FakeGh([], {}, logs={"55": LOG}), "has no release-plan artifact"),
    ("a log that cannot be read", lambda c: FakeGh(["release-plan"], plan_files(c["parent"]), logs={}), "could not read the log of job 55"),
    ("gh failing", lambda c: compile_run(c, fail=["gh"]), "gh could not read job 55"),
])
def test_a_compile_row_that_cannot_be_proved_is_red(toy, tmp_path, what, make, needle):
    repo, c = toy
    lines, problems = prove_with(repo, make(c), [row(CID, c["fix"], **COMPILE)], tmp_path)
    assert len(problems) == 1 and needle in problems[0], (what, lines, problems)
    assert "Fix: point red_on_old at a run of the series from before the fix" in problems[0]


LINUX_JOB = ["latitude-46600227913-1-linux-x86_64"]
WIN_JOB = ["latitude-46600227913-1-win-x86_64"]


def test_a_compile_row_is_proved_only_by_a_job_of_the_system_proved(toy, tmp_path):
    repo, c = toy
    for os_name, labels, other in (("windows", WIN_JOB, LINUX_JOB), ("linux", LINUX_JOB, WIN_JOB)):
        lines, problems = prove_with(repo, compile_run(c, job_labels={"55": labels}), [row(CID, c["fix"], **COMPILE)], tmp_path, os_name=os_name)
        assert problems == [] and lines[0].startswith("OK %s:" % CID), (os_name, lines, problems)
        lines, problems = prove_with(repo, compile_run(c, job_labels={"55": other}), [row(CID, c["fix"], **COMPILE)], tmp_path, os_name=os_name)
        assert len(problems) == 1 and lines == [], (os_name, lines, problems)
        assert "job 55 of run 777 is a %s job" % ("linux" if os_name == "windows" else "windows") in problems[0] and "not a job of %s" % os_name in problems[0], problems
        assert "labels read: [%s]" % other[0] in problems[0] and "runs-on label that names the system proved" in problems[0]
        assert problems[0].startswith("FAIL ") and problems[0].endswith("Rule: ci-14 regression registry")


def test_a_compile_job_with_no_os_must_be_of_a_system_of_the_row(toy, tmp_path):
    repo, c = toy
    lines, problems = prove_with(repo, compile_run(c, job_labels={"55": WIN_JOB}), [row(CID, c["fix"], **COMPILE)], tmp_path)
    assert problems == [], problems  # no os in the row: both systems are its own
    narrow = row(CID, c["fix"], os=["linux"], why_os="a linux-only flag", **COMPILE)
    lines, problems = prove_with(repo, compile_run(c, job_labels={"55": WIN_JOB}), [narrow], tmp_path)
    assert len(problems) == 1 and "is a windows job" in problems[0] and "not a job of linux" in problems[0], problems
    lines, problems = prove_with(repo, compile_run(c, job_labels={"55": LINUX_JOB}), [narrow], tmp_path)
    assert problems == [], problems


@pytest.mark.parametrize("labels, needle", [
    ([], "names no system"),
    (["self-hosted", "x64"], "names no system"),
    (["ubuntu-24.04", "windows-latest"], "names both systems"),
    (["windows-latest"], None),
    (["ubuntu-24.04"], None),
])
def test_the_system_of_a_compile_job_comes_from_its_labels_and_a_runner_name_counts(toy, tmp_path, labels, needle):
    repo, c = toy
    fake = compile_run(c, job_labels={"55": labels})
    system = "windows" if labels == ["windows-latest"] else "linux"
    lines, problems = prove_with(repo, fake, [row(CID, c["fix"], **COMPILE)], tmp_path, os_name=system)
    if needle is None:
        assert problems == [], problems
    else:
        assert len(problems) == 1 and needle in problems[0] and "labels read: [%s]" % ", ".join(labels) in problems[0], problems


def test_a_compile_job_with_the_system_in_its_name_only_proves_nothing(toy, tmp_path):
    repo, c = toy

    class Renamed(FakeGh):
        def __call__(self, argv):
            got = super().__call__(argv)
            if argv[0] == "gh" and "/actions/jobs/" in argv[2] and not argv[2].endswith("/logs"):
                data = json.loads(got.stdout)
                data["name"] = "build-win-x86_64"
                return subprocess.CompletedProcess(argv, 0, json.dumps(data), "")
            return got

    base = compile_run(c, job_labels={"55": LINUX_JOB})
    fake = Renamed(base.names, base.files, logs=base.logs, job_labels={"55": LINUX_JOB})
    lines, problems = prove_with(repo, fake, [row(CID, c["fix"], **COMPILE)], tmp_path, os_name="windows")
    assert len(problems) == 1 and "is a linux job" in problems[0], problems


def test_a_compile_row_without_a_job_or_an_error_is_red_in_prove_and_in_check(toy, tmp_path, capsys):
    repo, c = toy
    _, problems = prove_with(repo, compile_run(c), [row(CID, c["fix"], **{**COMPILE, "red_on_old": RUN})], tmp_path)
    assert len(problems) == 1 and "job/<digits>" in problems[0]
    _, problems = prove_with(repo, compile_run(c), [row(CID, c["fix"], red_on_old=COMPILE["red_on_old"], red_kind="compile-on-base")], tmp_path)
    assert len(problems) == 1 and "needs `error`" in problems[0]
    for bad, needle in (({"red_on_old": RUN}, "names no job"), ({"red_kind": "test-on-base"}, "use compile-on-base"), ({"error": ""}, "'error' is empty"),
                        ({"error": "a\nb"}, "'error' is empty or not one line")):
        code, out = check(tmp_path, capsys, [row(CID, "a" * 40, **{**COMPILE, **bad})], main=[])
        assert code == 1 and needle in out, (bad, out)
    for drop in ("red_on_old", "red_kind", "error"):
        code, out = check(tmp_path, capsys, [row(CID, "a" * 40, **{k: v for k, v in COMPILE.items() if k != drop})], main=[])
        assert code == 1 and "a compile row needs %s" % drop in out, (drop, out)


def test_check_accepts_a_compile_row_and_refuses_its_fields_on_the_other_kinds(tmp_path, capsys):
    other = row("gtest:Other.Row", "a" * 40, **URLS)
    code, out = check(tmp_path, capsys, [other, row(CID, "a" * 40, **COMPILE)], main=[other])
    assert code == 0, out
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40, error="e")], main=[])
    assert code == 1 and "'error' is only for a compile: row" in out
    code, out = check(tmp_path, capsys, [row("gtest:Suite.Name", "a" * 40, red_on_old=RUN + "/job/55", red_kind="compile-on-base")], main=[])
    assert code == 1 and "a gtest row with red_kind compile-on-base needs error, why" in out  # a gtest may, never without its line and reason
    code, out = check(tmp_path, capsys, [row("xpcshell:dom/unit/test_x.js", "a" * 40, red_on_old=RUN + "/job/55", red_kind="compile-on-base")], main=[])
    assert code == 1 and "compile-on-base is only for a compile: or gtest: row" in out
    for bad in ("compile:flag", "compile::What", "compile:flag:", "compile:a b:C"):
        code, out = check(tmp_path, capsys, [row(bad, "a" * 40, **COMPILE)], main=[])
        assert code == 1 and "is not a test id" in out, bad


def _candidate(tmp_path, rows, os_name="linux", due_in=None):
    (tmp_path / "reg.json").write_text(json.dumps(rows), encoding="utf-8")
    junit = tmp_path / "junit"
    put(junit, "a.xml", junit_xml(("Suite", "Name", "passed")))
    notes = []
    problems, summary = reg.candidate([str(tmp_path / "reg.json")], str(junit), os_name, due_in, notes)
    return problems, summary, notes


def test_candidate_lists_a_compile_row_as_guarded_by_the_build_and_does_not_count_it(tmp_path):
    rows = [row(GT, "a" * 40, **ON_BASE), row(CID, "a" * 40, **COMPILE)]
    problems, summary, notes = _candidate(tmp_path, rows)
    assert problems == [], problems
    assert notes == ["%s: guarded by the build (compiled with -thread-safety-analysis; not counted)" % CID]
    assert summary.startswith("1 regression test(s) passed for linux in 1 junit file(s)") and "1 compile row(s) guarded by the build" in summary


def test_candidate_applies_os_and_the_due_check_to_a_compile_row(toy, tmp_path):
    repo, c = toy
    windows_only = row(CID, c["fix"], os=["windows"], why_os="the flag is on the windows leg only", **COMPILE)
    problems, summary, notes = _candidate(tmp_path, [windows_only], "linux")
    assert problems == [] and notes == [] and "compile row" not in summary
    problems, summary, notes = _candidate(tmp_path, [windows_only], "windows")
    assert problems == [] and len(notes) == 1 and "guarded by the build" in notes[0]
    problems, summary, notes = _candidate(tmp_path, [row(CID, "f" * 40, **COMPILE)], "linux", due_in={REPO: str(repo)})
    assert len(problems) == 1 and "cannot be decided whether the run contains its fix" in problems[0]
    old, ahead = row(CID, c["parent"], **COMPILE), row(CID + "2", c["head"], **COMPILE)
    problems, summary, notes = _candidate(tmp_path, [old, ahead], "linux", due_in={REPO: str(repo)})
    assert problems == [] and len(notes) == 2


def test_a_job_of_another_run_is_red_and_the_line_names_both_runs(toy, tmp_path):
    repo, c = toy
    for fake, row_kw, test in ((compile_run(c, job_run={"55": 999}), COMPILE, CID),
                               (gtest_run(c, job_run={"55": 999}), {**ON_BASE, "red_on_old": RUN + "/job/55"}, GT)):
        lines, problems = prove_with(repo, fake, [row(test, c["fix"], **row_kw)], tmp_path)
        assert len(problems) == 1 and "job 55 belongs to run 999, not to run 777 that red_on_old names" in problems[0], (lines, problems)
        assert not any(call[:3] == ["gh", "run", "download"] for call in fake.calls)
    ok_lines, ok_problems = prove_with(repo, compile_run(c, job_run={"55": 777}), [row(CID, c["fix"], **COMPILE)], tmp_path)
    assert ok_problems == [], ok_problems


# -------------------------------------------------------------------- a file the fix changes stays at the parent's version


def fix_repo(tmp_path, before, fix):
    """A repository whose commit c1 holds the files `before` (path -> text) and whose commit c2, the fix, writes the files `fix`.
    Returns (repo, {"parent": c1, "fix": c2})."""
    repo = tmp_path / "fixrepo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for rel, text in before.items():
        put(repo, rel, text)
    c1 = commit(repo, "the defect")
    git(repo, "update-ref", "refs/remotes/origin/main", c1)  # main is where it was before the change that fixes
    for rel, text in fix.items():
        put(repo, rel, text)
    c2 = commit(repo, "the fix")
    return repo, {"parent": c1, "fix": c2}


def test_the_code_under_test_beside_the_test_stays_at_the_parents_version(tmp_path, capsys):
    """scripts/ci/ab_package.py sits in the folder of its test, so it is in the import scope; the fix changes it, so it is not copied."""
    old_test = "import ab_package\n\n\ndef test_old():\n    assert ab_package.VALUE in (1, 2)\n"
    new_test = old_test + "\n\ndef test_value_is_two():\n    assert ab_package.VALUE == 2\n"
    repo, c = fix_repo(tmp_path, {"scripts/ci/ab_package.py": "VALUE = 1\n", "scripts/ci/test_ab_package.py": old_test},
                       {"scripts/ci/ab_package.py": "VALUE = 2\n", "scripts/ci/test_ab_package.py": new_test})
    code, out = run_prove(repo, capsys, [row("scripts/ci/test_ab_package.py::test_value_is_two", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out and "1 failed" in out


def test_a_conftest_that_the_fix_changes_stays_at_the_parents_version(tmp_path, capsys):
    """A fix that lives in a fixture (the shape of a fixed conftest.py): the parent keeps its conftest.py, so the test fails there."""
    conftest = "import pytest\n\n\n" + "\n".join(["@pytest.fixture", "def two():", "    return %d", ""])
    repo, c = fix_repo(tmp_path, {"tests/conftest.py": conftest % 1, "README.md": "x\n"},
                       {"tests/conftest.py": conftest % 2, "tests/test_two.py": "def test_two(two):\n    assert two == 2\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_two.py::test_two", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out and "1 failed" in out


def test_a_helper_that_the_fix_adds_and_the_test_imports_is_red(tmp_path, capsys):
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n", "tests/_new_helper.py": "EXPECTED = 2\n",
                        "tests/test_value.py": "import toy\nfrom _new_helper import EXPECTED\n\n\ndef test_value():\n    assert toy.VALUE == EXPECTED\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"])])
    assert code == 1, out
    assert len(lines_of(out)) == 1
    assert "the fix adds test infrastructure the test needs: put the helper in its own commit before the fix" in lines_of(out)[0]
    assert "tests/_new_helper.py" in lines_of(out)[0] and "Rule: ci-14" in lines_of(out)[0]
    assert worktrees(repo) == [ln for ln in worktrees(repo) if ln.startswith("worktree ") and "prove-" not in ln]


def test_a_helper_that_the_fix_changes_and_the_parent_has_stays_at_the_parents_version(tmp_path, capsys):
    """The same rule for a plain helper of tests/: it is kept at the parent's version, so the test fails on the parent's helper."""
    repo, c = fix_repo(tmp_path, {"tests/_h.py": "EXPECTED = 1\n"},
                       {"tests/_h.py": "EXPECTED = 2\n",
                        "tests/test_h.py": "from _h import EXPECTED\n\n\ndef test_h():\n    assert EXPECTED == 2\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_h.py::test_h", c["fix"])])
    assert code == 0, out
    assert "1 failed" in out


def test_a_conftest_that_the_fix_adds_and_the_test_uses_is_red(tmp_path, capsys):
    """A conftest.py on the way to the test that the parent lacks: the test would error on the fixture, which is no proof."""
    repo, c = fix_repo(tmp_path, {"README.md": "x\n"},
                       {"tests/conftest.py": "import pytest\n\n\n" + "\n".join(["@pytest.fixture", "def two():", "    return 2", ""]),
                        "tests/test_two.py": "def test_two(two):\n    assert two == 2\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_two.py::test_two", c["fix"])])
    assert code == 1, out
    assert len(lines_of(out)) == 1
    assert "the fix adds test infrastructure the test needs: put the helper in its own commit before the fix (tests/conftest.py)" in lines_of(out)[0]


# -------------------------------------------------------------------- a conftest.py or __init__.py that the fix did not change comes from the parent


CONFTEST_TWO = "import pytest\n\n\n" + "\n".join(["@pytest.fixture", "def two():", "    return %d", ""])
CONFTEST_NEEDS_A_NEW_NAME = "import pytest\nimport toy\n\n\n" + "\n".join(
    ["@pytest.fixture(autouse=True)", "def _needs_what_only_the_head_has():", "    assert toy.GIT_PATH_VARS", ""])


def test_a_conftest_of_the_head_that_imports_a_name_the_parent_lacks_is_not_used(tmp_path, capsys):
    """Core #235: the fix does not touch tests/conftest.py; main's one has an autouse fixture that needs a name added after the fix. Run with
    it, the test errors at setup (no proof, #371); with the parent's conftest.py it fails by assertion on the old code."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n", "tests/conftest.py": "import pytest\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n"})
    put(repo, "src/toy/__init__.py", "VALUE = 2\nGIT_PATH_VARS = ('GIT_DIR',)\n")
    put(repo, "tests/conftest.py", CONFTEST_NEEDS_A_NEW_NAME)
    put(repo, "tests/test_value.py", "import toy\n\n\ndef test_value():\n    assert toy.VALUE == 2\n")
    commit(repo, "the head: a conftest that needs a newer name, and the test")
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out and "1 failed" in out and "error" not in out.lower()


def test_a_test_that_needs_a_fixture_only_the_head_conftest_defines_is_red_with_the_fixture_line(tmp_path, capsys):
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n", "README.md": "x\n"}, {"src/toy/__init__.py": "VALUE = 2\n"})
    put(repo, "tests/conftest.py", CONFTEST_TWO % 2)
    put(repo, "tests/test_two.py", "import toy\n\n\ndef test_two(two):\n    assert toy.VALUE == two\n")
    commit(repo, "the head: a conftest with a fixture, and the test")
    code, out = run_prove(repo, capsys, [row("tests/test_two.py::test_two", c["fix"])])
    assert code == 1, out
    assert len(lines_of(out)) == 1
    line = lines_of(out)[0]
    assert ("the test needs fixture two, which the parent's conftest does not define: the test cannot prove the defect on the old code; "
            "write it with the fixtures of the parent, or put the conftest change in a commit before the fix") in line
    assert "Rule: ci-14" in line and "Fix: " in line


def test_a_conftest_that_the_fix_changes_is_the_parents_even_when_the_head_changed_it_again(tmp_path, capsys):
    """The positive next to the two negatives: the fix changes the conftest.py, so the parent's version of it runs; the head's later one is not."""
    repo, c = fix_repo(tmp_path, {"tests/conftest.py": CONFTEST_TWO % 1, "README.md": "x\n"},
                       {"tests/conftest.py": CONFTEST_TWO % 2, "tests/test_two.py": "def test_two(two):\n    assert two == 2\n"})
    put(repo, "src/toy/__init__.py", "GIT_PATH_VARS = ('GIT_DIR',)\n")
    put(repo, "tests/conftest.py", CONFTEST_NEEDS_A_NEW_NAME + "\n\n" + "\n".join(["@pytest.fixture", "def two():", "    return 2", ""]))
    commit(repo, "the head: the conftest changed again")
    code, out = run_prove(repo, capsys, [row("tests/test_two.py::test_two", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out and "1 failed" in out


# -------------------------------------------------------------------- a race is proved by forcing its order


def _race(repo, fixed_text):
    """c1: `result` reads only the last message of the queue (the defect shows only in one order). c2: the fix. c3: the test and two plugins."""
    put(repo, "src/race/__init__.py", "def deliver(q):\n    return list(q)\n\n\ndef result(q):\n    return deliver(q)[-1] == \"ack\"\n")
    commit(repo, "the race")
    put(repo, "src/race/__init__.py", fixed_text)
    fix = commit(repo, "the fix of the race")
    put(repo, "tests/test_race.py", "import race\n\n\ndef test_the_ack_is_seen():\n    assert race.result([\"other\", \"ack\"])\n")
    put(repo, "tests/forced/late_message.py", "import race\n\nrace.deliver = lambda q: list(reversed(q))\n")
    put(repo, "tests/forced/nothing.py", "")
    commit(repo, "the test and the orders")
    return fix


FIXED = "def deliver(q):\n    return list(q)\n\n\ndef result(q):\n    return \"ack\" in deliver(q)\n"


@pytest.fixture
def racy(tmp_path):
    repo = tmp_path / "racy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, "README.md", "racy\n")
    git(repo, "update-ref", "refs/remotes/origin/main", commit(repo, "start"))
    return repo


def _race_row(fix, plugin="tests/forced/late_message.py", test="tests/test_race.py::test_the_ack_is_seen"):
    return row(test, fix, forced=plugin)


def test_a_race_is_proved_with_its_order_forced(racy, capsys):
    fix = _race(racy, FIXED)
    code, out = run_prove(racy, capsys, [_race_row(fix)])
    assert code == 0, out
    assert "with tests/forced/late_message.py it fails on the parent" in out and "passes on the head" in out


def test_the_callers_pytest_addopts_does_not_reach_the_forced_run_on_the_head(racy, capsys, monkeypatch):
    """-k deselects the test: in the run on the head it would turn a fix that holds into one that does not."""
    fix = _race(racy, FIXED)
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k no_such_test")
    code, out = run_prove(racy, capsys, [_race_row(fix)])
    assert code == 0, out
    assert "passes on the head" in out


def test_a_plugin_that_does_not_force_the_order_proves_nothing(racy, capsys):
    fix = _race(racy, FIXED)
    code, out = run_prove(racy, capsys, [_race_row(fix, "tests/forced/nothing.py")])
    assert code == 1 and "it passes on the parent of its fix" in out, out


def test_a_fix_that_does_not_hold_under_the_forced_order_is_red(racy, capsys):
    fix = _race(racy, "def deliver(q):\n    return list(q)\n\n\ndef result(q):\n    return deliver(q)[1:] == [\"ack\"]\n")
    code, out = run_prove(racy, capsys, [_race_row(fix)])
    assert code == 1 and "and on the head too" in out, out


@pytest.mark.parametrize("mark", ["skip", "xfail"])
def test_a_plugin_that_takes_the_test_off_on_the_head_proves_nothing(racy, capsys, mark):
    fix = _race(racy, "def deliver(q):\n    return list(q)\n\n\ndef result(q):\n    return deliver(q)[1:] == [\"ack\"]\n")  # does not hold
    put(racy, "tests/forced/takes_off.py",
        "import pytest\nimport race\n\n\ndef pytest_collection_modifyitems(items):\n"
        "    if not race.result([\"ack\"]):  # true on the parent, false on the fix that does not hold\n        for item in items:\n"
        "            item.add_marker(pytest.mark.%s)\n\n\nrace.deliver = lambda q: list(reversed(q))\n" % mark)
    commit(racy, "a plugin that takes the test off where the fix is")
    code, out = run_prove(racy, capsys, [_race_row(fix, "tests/forced/takes_off.py")])
    assert code == 1 and "and on the head too" in out, out


def test_a_plugin_that_is_not_there_is_red(racy, capsys):
    fix = _race(racy, FIXED)
    code, out = run_prove(racy, capsys, [_race_row(fix, "tests/forced/gone.py")])
    assert code == 1 and "is not a file of the checkout" in out, out


@pytest.mark.parametrize("value, test, message", [
    ("src/race/__init__.py", "tests/test_race.py::test_x", "is not a plugin file"),
    ("tests/forced/Late.py", "tests/test_race.py::test_x", "is not a plugin file"),
    ("tests/forced/late.py", "gtest:Suite.Name", "not a pytest id"),
])
def test_forced_is_a_plugin_under_tests_forced_of_a_pytest_row(value, test, message):
    got = reg.validate_row(row(test, "a" * 40, forced=value), "r[0]")
    assert any(message in ln for ln in got), got


# -------------------------------------------------------------------- a pending row: its red run on the old code is due (R6)


WAITING = {"red_on_old": "pending", "red_kind": "test-on-base"}
NONE_HERE = "OK ci_regressions prove: no new row to prove here"


def test_a_new_pending_row_is_counted_and_named_by_check(tmp_path, capsys):
    code, out = check(tmp_path, capsys, [row(GT, "a" * 40, **WAITING)], main=[])
    assert code == 0, out
    assert "1 pending (their red run on the old code is due before the publication): %s" % GT in out


@pytest.mark.parametrize("extra, message", [
    (dict(test="tests/test_x.py::test_y"), "only for a gtest: or xpcshell: row"),
    (dict(test="compile:-Werror:x", error="x.cpp(1): error"), "only for a gtest: or xpcshell: row"),
    (dict(red_kind="defect-run"), "a pending row has red_kind 'defect-run'"),
], ids=["pytest", "compile", "defect-run"])
def test_only_a_gtest_or_xpcshell_row_on_base_may_be_pending(extra, message):
    made = {**row(GT, "a" * 40, **WAITING), **extra}
    got = reg.validate_row(made, "r[0]")
    assert any(message in ln for ln in got), got


def test_a_pending_row_becomes_the_row_of_its_run(tmp_path, capsys):
    old = row(GT, "a" * 40, **WAITING)
    code, out = check(tmp_path, capsys, [row(GT, "a" * 40, **ON_BASE)], main=[old])
    assert code == 0, out
    assert "the pending proof of %s filled" % GT in out and "pending (" not in out


@pytest.mark.parametrize("main_row, new_row, changed", [
    (WAITING, {**ON_BASE, "defect": "another line"}, "defect, red_on_old"),
    (ON_BASE, WAITING, "red_on_old"),
    (WAITING, {"red_on_old": "soon", "red_kind": "test-on-base"}, "red_on_old"),
], ids=["something else changes too", "a run goes back to pending", "not a run"])
def test_a_pending_row_can_only_become_a_run(tmp_path, capsys, main_row, new_row, changed):
    old = {**row(GT, "a" * 40), **main_row}
    code, out = check(tmp_path, capsys, [{**row(GT, "a" * 40), **new_row}], main=[old])
    assert code == 1 and "a row of main changed (%s)" % changed in out, out


def test_publishable_is_red_while_a_row_is_pending(tmp_path, capsys):
    done, waiting = tmp_path / "done.json", tmp_path / "waiting.json"
    done.write_text(json.dumps([row(GT, "a" * 40, **ON_BASE)]), encoding="utf-8")
    waiting.write_text(json.dumps([row(GT, "a" * 40, **WAITING)]), encoding="utf-8")
    assert reg.main(["publishable", "--registry", str(done)]) == 0
    assert "OK ci_regressions publishable: 1 row(s), none pending" in capsys.readouterr().out
    assert reg.main(["publishable", "--registry", str(done), "--registry", str(waiting)]) == 1
    (line,) = lines_of(capsys.readouterr().out)
    assert GT in line and "still pending, so nothing is published" in line and "waiting.json" in line


@pytest.mark.parametrize("text", ["not json", "{}", None], ids=["broken", "not a list", "missing"])
def test_publishable_is_red_on_a_registry_it_cannot_read(tmp_path, capsys, text):
    path = tmp_path / "r.json"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    assert reg.main(["publishable", "--registry", str(path)]) == 1
    out = capsys.readouterr().out
    assert lines_of(out) and "OK " not in out, out


def prove_against(toy_repo, fake, rows, main, tmp_path, os_name=None):
    (tmp_path / "r.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "m.json").write_text(json.dumps(main), encoding="utf-8")
    return reg.prove(str(tmp_path / "r.json"), str(tmp_path / "m.json"), REPO, Path(toy_repo), sys.executable, None, os_name, run=fake)


def test_prove_names_a_pending_row_and_asks_nobody(toy, tmp_path):
    repo, c = toy
    fake = FakeGh([], {})
    lines, problems = prove_against(repo, fake, [row(GT, c["fix"], **WAITING)], [], tmp_path)
    assert problems == [] and fake.calls == [], (lines, problems, fake.calls)
    assert lines == ["PENDING %s: not proved yet, its red run on the old code is due before the publication" % GT,
                     "JUDGE %s: fix %s@%s; not run yet, so there is no assertion to show" % (GT, REPO, c["fix"][:12]), NONE_HERE]


@pytest.mark.parametrize("outcome, red", [("failed", False), ("passed", True)])
def test_a_filled_row_is_proved_like_a_new_one(toy, tmp_path, outcome, red):
    repo, c = toy
    fake = named_run(c, {"junitpart-gtest-red-on-old-linux-x86_64": junit_xml(("Suite", "Name", outcome))})
    lines, problems = prove_against(repo, fake, [row(GT, c["fix"], **ON_BASE)], [row(GT, c["fix"], **WAITING)], tmp_path)
    if red:
        assert len(problems) == 1 and "does not prove the defect" in problems[0], (lines, problems)
    else:
        assert problems == [] and lines[0].startswith("OK %s: it failed in run 777" % GT), (lines, problems)


MOVED = {"old": "gtest:Suite.Before", "why": "the test was renamed", "pr": REPO + "#2"}


@pytest.mark.parametrize("outcome, red", [("failed", False), ("passed", True)])
def test_a_pending_row_filled_under_a_new_name_is_proved(toy, tmp_path, outcome, red):
    repo, c = toy
    main, rows = [row(MOVED["old"], c["fix"], **WAITING)], [row(GT, c["fix"], replaced=MOVED, **ON_BASE)]
    fake = named_run(c, {"junitpart-gtest-red-on-old-linux-x86_64": junit_xml(("Suite", "Name", outcome))})
    lines, problems = prove_against(repo, fake, rows, main, tmp_path)
    if red:
        assert len(problems) == 1 and "does not prove the defect" in problems[0], (lines, problems)
    else:
        assert problems == [] and lines[0].startswith("OK %s: it failed in run 777" % GT), (lines, problems)


def test_a_pending_row_under_a_new_name_is_not_a_new_row(toy, tmp_path):
    repo, c = toy
    main, rows = [row(MOVED["old"], c["fix"], **WAITING)], [row(GT, c["fix"], replaced=MOVED, **WAITING)]
    fake = FakeGh([], {})
    lines, problems = prove_against(repo, fake, rows, main, tmp_path)
    assert problems == [] and fake.calls == [], (lines, problems, fake.calls)
    assert lines == ["OK ci_regressions prove: no new row"], lines


def test_a_filled_row_is_judged_on_the_linux_leg_alone(toy, tmp_path):
    repo, c = toy
    main, rows = [row(GT, c["fix"], **WAITING)], [row(GT, c["fix"], **ON_BASE)]
    lines, problems = prove_against(repo, named_run(c, LINUX_ONLY), rows, main, tmp_path, os_name="linux")
    assert problems == [] and lines[0].startswith("OK "), (lines, problems)
    fake = named_run(c, LINUX_ONLY)
    lines, problems = prove_against(repo, fake, rows, main, tmp_path, os_name="windows")
    assert problems == [] and fake.calls == [], (lines, problems)
    assert lines == ["%s: its filled proof is judged on the linux leg" % GT, NONE_HERE]


def test_a_filled_windows_row_needs_its_windows_case(toy, tmp_path):
    repo, c = toy
    narrow = {"os": ["windows"], "why_os": "a windows-only mechanism"}
    main, rows = [row(GT, c["fix"], **narrow, **WAITING)], [row(GT, c["fix"], **narrow, **ON_BASE)]
    lines, problems = prove_against(repo, named_run(c, LINUX_ONLY), rows, main, tmp_path, os_name="windows")
    assert len(problems) == 1 and "no failed case in an artifact of windows" in problems[0], (lines, problems)


# -------------------------------------------------------------------- a gtest whose file does not compile on the old code


ERROR = "/builds/src/dom/gtest/TestSuite.cpp:12:5: error: no member named 'Declared' in 'mozilla::Screen'"
UNCOMPILED = {"red_on_old": RUN + "/job/5", "red_kind": "compile-on-base", "error": ERROR,
              "why": "the accessor the test reads does not exist before the fix"}


@pytest.mark.parametrize("change, message", [
    (dict(why=None), "needs why"),
    (dict(why=""), "field 'why' is empty or not one line"),
    (dict(why="  "), "field 'why' is empty or not one line"),
    (dict(error=None), "needs error"),
    (dict(red_on_old=RUN), "names no job"),
    (dict(test="tests/test_x.py::test_y"), "field 'why' is only for a gtest: row"),
    (dict(test="xpcshell:dom/unit/test_x.js"), "compile-on-base is only for a compile: or gtest: row"),
], ids=["no why", "empty why", "blank why", "no error", "no job", "pytest", "xpcshell"])
def test_a_compile_on_base_gtest_row_says_why_and_shows_its_line(change, message):
    made = {**row(GT, "a" * 40, **UNCOMPILED), **change}
    made = {k: v for k, v in made.items() if v is not None}
    got = reg.validate_row(made, "r[0]")
    assert any(message in ln for ln in got), got


@pytest.mark.parametrize("main", [[], [row(GT, "a" * 40, **WAITING)]], ids=["a new row", "a pending row filled"])
def test_check_prints_every_compile_on_base_row_on_its_own_line(tmp_path, capsys, main):
    code, out = check(tmp_path, capsys, [row(GT, "a" * 40, **UNCOMPILED)], main=main)
    assert code == 0, out
    (line,) = [ln for ln in out.splitlines() if ln.startswith("READ ")]
    assert line == ("READ ci_regressions: 1 gtest row(s) stand on a compile error of the old code, not on a red test: "
                    "%s (new in this change, why: %s)" % (GT, UNCOMPILED["why"]))


def test_a_compile_on_base_row_of_main_is_counted_without_its_reason(tmp_path, capsys):
    kept = row(GT, "a" * 40, **UNCOMPILED)
    code, out = check(tmp_path, capsys, [kept], main=[kept])
    assert code == 0, out
    (line,) = [ln for ln in out.splitlines() if ln.startswith("READ ")]
    assert line.endswith("not on a red test: %s" % GT), line


def gtest_file(toy_repo, text):
    path = Path(toy_repo) / "dom" / "gtest" / "TestSuite.cpp"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    for args in (["add", "dom/gtest/TestSuite.cpp"], ["-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", "commit", "-qm", "the gtest"]):
        subprocess.run(["git", "-C", str(toy_repo), *args], check=True, capture_output=True)


def uncompiled_run(c, log, labels=("ubuntu-24.04",)):
    return FakeGh(["release-plan"], plan_files(c["parent"]), job_labels={"5": list(labels)}, logs={"5": log})


WRAPPED = "TEST(Suite,\n     Name) {\n}\n"


def test_a_compile_on_base_row_is_proved_by_the_log_of_its_job(toy, tmp_path):
    repo, c = toy
    gtest_file(repo, WRAPPED)
    fake = uncompiled_run(c, "12:00:01 %s\n" % ERROR)
    lines, problems = prove_against(repo, fake, [row(GT, c["fix"], **UNCOMPILED)], [], tmp_path)
    assert problems == [] and lines[0].startswith("OK %s: the build of job 5 failed with that error line" % GT), (lines, problems)


@pytest.mark.parametrize("error, log, message", [
    (ERROR, "12:00:01 another/TestOther.cpp:3:1: error: unrelated\n", "does not contain the error line"),
    ("/builds/src/dom/TestOther.cpp:3:1: error: unrelated", None, "is not a compiler error of the test file"),
    ("/builds/src/dom/gtest/MyTestSuite.cpp:3:1: error: another file", None, "is not a compiler error of the test file"),
    ("clang++ -c /builds/src/dom/gtest/TestSuite.cpp -o TestSuite.o", None, "is not a compiler error of the test file"),
    ("/builds/src/dom/gtest/TestSuite.cpp:12:5: warning: unused variable", None, "is not a compiler error of the test file"),
], ids=["not in the log", "another file", "a longer name", "the command line", "a warning"])
def test_no_other_line_of_the_run_proves_a_compile_on_base_row(toy, tmp_path, error, log, message):
    repo, c = toy
    gtest_file(repo, WRAPPED)
    fake = uncompiled_run(c, "12:00:01 %s\n" % error if log is None else log)
    lines, problems = prove_against(repo, fake, [row(GT, c["fix"], **{**UNCOMPILED, "error": error})], [], tmp_path)
    assert len(problems) == 1 and message in problems[0], (lines, problems)


def test_a_compile_on_base_row_whose_test_no_file_defines_is_red(toy, tmp_path):
    repo, c = toy
    gtest_file(repo, "TEST(Suite, Another) {}\n")
    fake = uncompiled_run(c, ERROR)
    lines, problems = prove_against(repo, fake, [row(GT, c["fix"], **UNCOMPILED)], [], tmp_path)
    assert len(problems) == 1 and "no file of HEAD defines the case" in problems[0], (lines, problems)
    assert [argv for argv in fake.calls if argv[0] == "gh"] == [], fake.calls


def test_a_compile_on_base_row_is_judged_on_the_linux_leg(toy, tmp_path):
    repo, c = toy
    gtest_file(repo, WRAPPED)
    fake = uncompiled_run(c, ERROR)
    lines, problems = prove_against(repo, fake, [row(GT, c["fix"], **UNCOMPILED)], [], tmp_path, os_name="windows")
    assert problems == [] and fake.calls == [], (lines, problems)
    assert lines == ["%s: its compile proof is judged on the linux leg" % GT, NONE_HERE]


# -------------------------------------------------------------------- red-run: the same proof for a test that no registry row holds


def red_run_cli(monkeypatch, capsys, fake, toy_repo, test, *extra, run=RUN):
    monkeypatch.setattr(reg, "_run_cmd", fake)
    code = reg.main(["red-run", "--run", run, "--test", test, "--root", str(toy_repo), *extra])
    return code, capsys.readouterr().out.splitlines()


def one_case_run(c, classname, name, outcome="failed", *, artifact="junitpart-linux", rel="a/junit.xml", plan=True, **kw):
    files = {**(plan_files(c["parent"]) if plan else {}), artifact: {rel: junit_xml((classname, name, outcome))}}
    return FakeGh(list(files), files, **kw)


def test_red_run_proves_a_hook_test_with_one_system_and_prints_the_series_commit(toy, monkeypatch, capsys):
    repo, c = toy
    fake = gtest_run(c)
    code, out = red_run_cli(monkeypatch, capsys, fake, repo, GT, "--fix", c["fix"])
    assert code == 0 and out[0].startswith("OK ci_regressions red-run %s: it failed in run 777 (artifact junitpart-linux)" % GT), out
    assert out[-1] == "series_commit=%s" % c["parent"]
    assert [call[7] for call in fake.calls if call[:3] == ["gh", "run", "download"]] == ["release-plan", "junitpart-linux"]


@pytest.mark.parametrize("run", [RUN, "https://github.com/" + RUN, "777"])
def test_red_run_takes_the_run_as_written_in_a_hooks_list(toy, monkeypatch, capsys, run):
    repo, c = toy
    code, out = red_run_cli(monkeypatch, capsys, gtest_run(c), repo, GT, "--fix", c["fix"], "--repo", SERIES_REPO, run=run)
    assert code == 0, out


@pytest.mark.parametrize("make,why", [
    (lambda c: gtest_run(c, junit=junit_xml(("Suite", "Name", "passed"))), "its case did not fail (passed)"),
    (lambda c: gtest_run(c, junit=junit_xml(("Suite", "Other", "failed"))), "no case of this id"),
    (lambda c: gtest_run(c, plan=c["fix"]), "contains the fix"),
    (lambda c: gtest_run(c, fail=("gh",)), "gh could not list the artifacts of run 777"),
    (lambda c: one_case_run(c, "Suite", "Name", plan=False), "no release-plan artifact"),
    (lambda c: FakeGh(["release-plan"], plan_files(c["parent"])), "has no junit artifact"),
])
def test_red_run_is_red_unless_the_run_holds_the_failed_case_on_the_old_code(toy, monkeypatch, capsys, make, why):
    repo, c = toy
    code, out = red_run_cli(monkeypatch, capsys, make(c), repo, GT, "--fix", c["fix"])
    assert code == 1 and out[0].startswith("FAIL %s (%s): " % (RUN, GT)) and why in out[0], out
    assert out[-1].startswith("series_commit=")


def test_red_run_wants_a_junit_of_each_system_it_was_asked_for(toy, monkeypatch, capsys):
    repo, c = toy
    fake = one_case_run(c, "Suite", "Name")
    code, out = red_run_cli(monkeypatch, capsys, fake, repo, GT, "--fix", c["fix"], "--os", "windows")
    assert code == 1 and "no junit artifact names windows" in out[0], out
    code, out = red_run_cli(monkeypatch, capsys, one_case_run(c, "Suite", "Name"), repo, GT, "--fix", c["fix"], "--os", "linux")
    assert code == 0, out


@pytest.mark.parametrize("test,found", [
    ("xpcshell:js/unit/test_a.js#run_test", True),
    ("xpcshell:js/unit/test_a.js", True),
    ("xpcshell:js/unit/test_a.js#other_task", False),
    ("xpcshell:js/unit/test_b.js#run_test", False),
])
def test_red_run_reads_an_xpcshell_id_as_the_path_and_the_task_of_the_junit(toy, monkeypatch, capsys, test, found):
    repo, c = toy
    code, out = red_run_cli(monkeypatch, capsys, one_case_run(c, "js/unit/test_a.js", "run_test"), repo, test, "--fix", c["fix"])
    assert code == (0 if found else 1), out


@pytest.mark.parametrize("test,found", [
    ("wrapper:tests/test_a_e2e.py::test_x", True),
    ("wrapper:tests/test_a_e2e.py::test_x[two]", True),
    ("tests/test_a_e2e.py::test_x", True),
    ("wrapper:tests/test_a_e2e.py", True),
    ("wrapper:tests/test_a_e2e.py::test_y", False),
])
def test_red_run_reads_a_wrapper_id_as_the_pytest_id_of_the_junit(toy, monkeypatch, capsys, test, found):
    repo, c = toy
    fake = one_case_run(c, "tests.test_a_e2e", "test_x[two]", artifact="junit-e2e")
    code, out = red_run_cli(monkeypatch, capsys, fake, repo, test, "--fix", c["fix"])
    assert code == (0 if found else 1), out


def test_red_run_reads_a_node_id_from_the_junit_file_of_its_path(toy, monkeypatch, capsys):
    repo, c = toy
    fake = one_case_run(c, "x", "does it", rel="junit-node/juggler/test/a.mjs.xml")
    code, out = red_run_cli(monkeypatch, capsys, fake, repo, "node:juggler/test/a.mjs#does it", "--fix", c["fix"])
    assert code == 0, out


def test_red_run_refuses_an_id_no_junit_case_is_of(toy, monkeypatch, capsys):
    repo, c = toy
    fake = gtest_run(c)
    code, out = red_run_cli(monkeypatch, capsys, fake, repo, "cargo:crate::a_test", "--fix", c["fix"])
    assert code == 1 and "no junit case is of the id" in out[0] and fake.calls == [], out


def test_red_run_left_to_the_caller_checks_no_commit_and_says_so(toy, monkeypatch, capsys):
    repo, c = toy
    code, out = red_run_cli(monkeypatch, capsys, gtest_run(c, plan=c["fix"]), repo, GT, "--caller-judges-series")
    assert code == 0 and "for the caller to judge" in out[0] and out[-1] == "series_commit=%s" % c["fix"], out
    fake = one_case_run(c, "tests.test_a_e2e", "test_x", artifact="junit-e2e", plan=False)
    code, out = red_run_cli(monkeypatch, capsys, fake, repo, "wrapper:tests/test_a_e2e.py::test_x", "--caller-judges-series")
    assert code == 0 and out[-1] == "series_commit=unknown", out


@pytest.mark.parametrize("extra", [[], ["--fix", "a" * 40, "--caller-judges-series"]])
def test_red_run_wants_exactly_one_word_on_the_old_code(capsys, extra):
    with pytest.raises(SystemExit) as stop:
        reg.main(["red-run", "--run", RUN, "--test", GT, *extra])
    assert stop.value.code == 2


def test_red_run_refuses_a_correction_that_is_not_a_commit(toy, monkeypatch, capsys):
    repo, c = toy
    fake = gtest_run(c)
    code, out = red_run_cli(monkeypatch, capsys, fake, repo, GT, "--fix", "main")
    assert code == 1 and "40 digit commit sha" in out[0] and fake.calls == [], out


# -------------------------------------------------------------------- an overturned rule of a kind that no job runs on the parent of its fix


def _prove_overturned(toy, tmp_path, new_test, *, fix=None, main_at=None, changed="netwerk/x.cpp"):
    """The heir `new_test` of a gtest row of main, proved by a red run on the parent of `fix` (a commit of the change that changes
    `changed`). Returns (lines, problems, fix)."""
    repo, c = toy
    put(repo, changed, "the correction\n")
    made = commit(repo, "the correction")
    if main_at == "the-fix":
        git(repo, "update-ref", "refs/remotes/origin/main", made)
    old = row("gtest:Suite.Old", c["fix"], red_on_old=RUN.replace("777", "111"), red_kind="test-on-base")
    says = {"old": old["test"], "why": "the rule is the other one", "pr": REPO + "#2", "overturned": WHY_WRONG}
    extra = dict(ON_BASE)
    if new_test.startswith("compile:"):
        extra = {"red_on_old": RUN + "/job/55", "red_kind": "compile-on-base", "error": "x.cpp(1): error C1: x", "why": "a flag"}
    new = row(new_test, fix or made, defect="the rule asked for two", replaced=says, **extra)
    (tmp_path / "r.json").write_text(json.dumps([new]), encoding="utf-8")
    (tmp_path / "m.json").write_text(json.dumps([old]), encoding="utf-8")
    fake = gtest_run(c, junit=junit_xml(("Suite", "Name", "failed"), ("xpcshell", "toolkit/x/test_a.js", "failed")))
    lines, problems = reg.prove(str(tmp_path / "r.json"), str(tmp_path / "m.json"), REPO, Path(repo), sys.executable, None, None, run=fake)
    return lines, problems, made


KINDS = [GT, "xpcshell:toolkit/x/test_a.js", "compile:-Werror:x"]


@pytest.mark.parametrize("new_test", KINDS[:2], ids=["gtest", "xpcshell"])
def test_an_overturned_run_row_says_it_was_not_run_on_the_parent_of_its_fix(toy, tmp_path, new_test):
    lines, problems, _ = _prove_overturned(toy, tmp_path, new_test)
    assert problems == [], problems
    judged = [ln for ln in lines if ln.startswith("JUDGE %s: " % new_test)]
    assert len(judged) == 1 and "not run on the parent of the fix" in judged[0] and "changes only test files" not in judged[0], lines
    assert len(judged_overturned("\n".join(lines))) == 1, lines


@pytest.mark.parametrize("new_test", KINDS, ids=["gtest", "xpcshell", "compile"])
def test_the_fix_of_an_overturned_rule_of_any_kind_is_a_commit_of_this_change(toy, tmp_path, new_test):
    lines, problems, _ = _prove_overturned(toy, tmp_path, new_test, main_at="the-fix")
    assert len(problems) == 1 and "is already on main" in problems[0], (lines, problems)


def test_an_overturned_rule_whose_fix_cannot_be_read_is_red(toy, tmp_path):
    lines, problems, _ = _prove_overturned(toy, tmp_path, GT, fix="a" * 40)
    assert len(problems) == 1 and "cannot be found in this repository" in problems[0], (lines, problems)


@pytest.mark.parametrize("new_test, changed", [
    (GT, "tools/regressions.json"), (GT, "notes.md"), ("xpcshell:toolkit/x/test_a.js", "toolkit/x/test_a.js"),
], ids=["only-the-registry", "only-a-document", "only-its-own-test"])
def test_an_overturned_rule_is_not_corrected_by_its_registry_or_its_test(toy, tmp_path, new_test, changed):
    lines, problems, _ = _prove_overturned(toy, tmp_path, new_test, changed=changed)
    assert len(problems) == 1 and "changes only the test, the registry or documents" in problems[0], (lines, problems)


def test_a_fix_of_test_files_alone_is_named_for_the_judge_of_an_overturned_gtest(toy, tmp_path):
    """The id of a gtest does not name its file, so it cannot be refused: the line says it."""
    lines, problems, _ = _prove_overturned(toy, tmp_path, GT, changed="netwerk/test/gtest/TestX.cpp")
    assert problems == [], problems
    assert [ln for ln in lines if ln.startswith("JUDGE %s: " % GT) and "changes only test files" in ln], lines
