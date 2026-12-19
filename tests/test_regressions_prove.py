"""`ci_regressions.py prove` is how GitHub proves a new row of ci/regressions.json red on old (rule ci-14): the rows a branch adds against main are
run on the parent of their fix, in the parent's own tree with only the test file (and the paths of the row's `support`) copied from the head, and each
must FAIL BY ASSERTION in the call phase there: any other failure, error, skip or pass is no proof. A pytest row that the parent can run carries no URL
of a red run; one that it cannot (an e2e, a fix in another repository, a module the fix adds) carries `red_on_old`, whose run must exist. A row born in
another event is judged by the pull request that carried it, and the rows of a start list are not run again. The repository is a toy one built in
tmp_path (a package `toy` in src/, a fix commit, then the commit that holds the tests); the pytest that runs on the parent is the real one. No
network: the "origin" of the shallow clone is a local path, and `gh` is a table."""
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
    Returns (repo, {"parent": c1, "fix": c2, "head": c3})."""
    repo = tmp_path / "toy"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, "src/toy/__init__.py", "VALUE = 1\n")
    put(repo, "README.md", "toy\n")
    c1 = commit(repo, "the defect")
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


def error_in(where, parent):
    return "not a proof: an error in %s on the parent %s" % (where, parent[:12])


def test_a_test_that_errors_at_import_on_the_parent_is_red(toy, capsys):
    """The check-12 shape: the test imports a name that the fix adds, so on the parent it errors at collection. (Rule of the proof by assertion: the
    line names the phase, `collection`, where the old line said that the old code fails to import.)"""
    repo, c = toy
    put(repo, "tests/test_double.py", "from toy import double\n\n\ndef test_double():\n    assert double(2) == 4\n")
    commit(repo, "a test of the function the fix added")
    code, out = run_prove(repo, capsys, [row("tests/test_double.py::test_double", c["fix"])])
    assert code == 1, out
    (line,) = lines_of(out)
    assert error_in("collection", c["parent"]) in line and "ImportError" in line and "the old code fails to import" in line
    assert line.endswith("Rule: ci-14 regression registry") and ". Fix: " in line
    assert cases(Path(repo).parent / "prove.xml") == {"tests/test_double.py::test_double": ["failure"]}


def test_a_test_that_errors_in_a_fixture_at_setup_on_the_parent_is_red(toy, capsys):
    repo, c = toy
    source = ["import pytest", "import toy", "", "", "@pytest.fixture", "def doubled():", "    return toy.double(2)", "", "",
              "def test_setup(doubled):", "    assert doubled == 4", ""]
    put(repo, "tests/test_setup.py", "\n".join(source))
    commit(repo, "a test whose fixture uses the function the fix added")
    code, out = run_prove(repo, capsys, [row("tests/test_setup.py::test_setup", c["fix"])])
    assert code == 1 and error_in("setup", c["parent"]) in lines_of(out)[0], out


def test_a_test_that_raises_inside_its_body_on_the_parent_is_red(toy, capsys):
    """An old function called with a new keyword raises a TypeError in the call phase. It was green when any failure was a proof; the rule now is the
    failure by assertion, so an exception that is not one is red (core #371 and the rule of the proof by assertion)."""
    repo, c = toy
    put(repo, "tests/test_old_boundary.py", "import toy\n\n\ndef test_value_with_a_keyword():\n    toy.VALUE.bit_length(bogus=True)\n")
    commit(repo, "a test that calls an old function with a new keyword")
    code, out = run_prove(repo, capsys, [row("tests/test_old_boundary.py::test_value_with_a_keyword", c["fix"])])
    assert code == 1, out
    (line,) = lines_of(out)
    assert "not a proof: on the parent %s the test raised TypeError in the call phase, not an assertion" % c["parent"][:12] in line
    assert ". Fix: a proof fails by assertion on the old code" in line and "OK " not in out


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
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--depth=1", repo.as_uri(), str(clone))
    assert git(clone, "rev-parse", "--is-shallow-repository") == "true"
    assert subprocess.run(["git", "-C", str(clone), "cat-file", "-e", c["fix"] + "^{commit}"]).returncode != 0
    code, out = run_prove(clone, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out


def test_a_pytest_row_whose_fix_is_in_another_repository_is_red_without_red_on_old(toy, tmp_path):
    """It was listed as proved by the other repository's pull request and green; it is now a structural row that needs red_on_old (rule R3, case b). The fix
    of a row in another repository is looked up there first, so the `gh` is a table (the commit exists)."""
    repo, c = toy
    lines, problems = prove_with(repo, RunGh(), [row("tests/test_toy.py::test_the_value_is_a_number", c["fix"], repo="oss-invisible/playwright")], tmp_path)
    assert lines == [] and len(problems) == 1, (lines, problems)
    line = problems[0]
    assert "its fix is in another repository (oss-invisible/playwright)" in line and "add red_on_old" in line and 'red_kind "test-on-base"' in line
    assert not any("proved by" in ln for ln in lines + problems)


def test_a_row_that_main_already_has_is_not_run(toy, capsys):
    repo, c = toy
    old = row("tests/test_toy.py::test_the_value_is_a_number", c["fix"])  # would be red if it were run
    code, out = run_prove(repo, capsys, [old], main=[old])
    assert code == 0 and "no new row" in out, out


def test_a_renamed_row_is_not_new(toy, capsys):
    repo, c = toy
    old = row("tests/test_toy.py::test_old_name", c["fix"])
    new = row("tests/test_toy.py::test_the_value_is_a_number", c["fix"], replaced={"old": old["test"], "why": "renamed", "pr": REPO + "#2"})
    code, out = run_prove(repo, capsys, [new], main=[old])
    assert code == 0 and "no new row" in out, out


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


def test_a_helper_that_only_the_head_has_is_not_copied_and_the_test_is_red(toy, capsys):
    """Was: the helper of tests/ that only the head has was copied along with the test. The parent's own tree is the tree now (rule R2): a helper that
    the parent lacks, and that the fix does not add, is an error of collection, red."""
    repo, c = toy
    put(repo, "tests/_helper.py", "WHERE = 'src/toy/__init__.py'\nTWO = 2\n")
    put(repo, "tests/test_uses_both.py",
        "import toy\nfrom _helper import WHERE, TWO\n\n\ndef test_both():\n    assert toy.__file__.replace(chr(92), '/').endswith(WHERE)\n    assert toy.VALUE == TWO\n")
    commit(repo, "a test with a helper")
    code, out = run_prove(repo, capsys, [row("tests/test_uses_both.py::test_both", c["fix"])])
    assert code == 1, out
    (line,) = lines_of(out)
    assert error_in("collection", c["parent"]) in line and "_helper" in line and "OK " not in out


def test_the_parents_code_and_the_parents_helper_are_what_the_test_imports(tmp_path, capsys):
    """The helper is on the parent and the fix does not touch it: the parent's version runs, and the head's later one (which would make the test pass on
    the old code) is not copied."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n", "tests/_h.py": "EXPECTED = 2\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n",
                        "tests/test_value.py": "import toy\nfrom _h import EXPECTED\n\n\ndef test_value():\n    assert toy.VALUE == EXPECTED\n"})
    put(repo, "tests/_h.py", "EXPECTED = 1\n")
    commit(repo, "the head: the helper changed after the fix")
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out and "1 failed" in out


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


# -------------------------------------------------------------------- check: what a new row carries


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


def test_a_new_tree_row_with_red_on_old_is_refused_and_the_message_names_the_job(tmp_path, capsys):
    """Was a pytest row; a pytest row may carry both now (a structural row), a tree: row still carries neither."""
    code, out = check(tmp_path, capsys, [row("tree:tests/test_x.py::test_y", "a" * 40, **URLS)], main=[])
    assert code == 1
    (line,) = lines_of(out)
    assert "a new row carries red_on_old and red_kind" in line and "regressions-prove" in line and "is the proof" in line


def test_a_new_pytest_row_may_carry_red_on_old_with_red_kind_test_on_base(tmp_path, capsys):
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40, **URLS)], main=[])
    assert code == 0, out


def test_a_new_pytest_row_with_another_red_kind_or_only_one_of_the_two_is_refused(tmp_path, capsys):
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40, red_on_old=URLS["red_on_old"], red_kind="defect-run")], main=[])
    assert code == 1 and "a new pytest row has red_kind 'defect-run'" in out and "use test-on-base" in out
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40, red_on_old=URLS["red_on_old"])], main=[])
    assert code == 1 and "a new row carries red_on_old without red_kind" in out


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


def test_the_prove_job_reads_the_checker_from_main_and_the_registry_from_the_base_of_the_event():
    """The judge is origin/main's; the registry the rows are new against is the one at the base of the event (the job's other tests are in
    test_the_prove_job_judges_a_row_against_the_base_of_its_event.py). The job that read the registry of origin/main for every event is red here."""
    step = _prove_step()["run"]
    assert "git show origin/main:scripts/ci_regressions.py" in step and 'git show "$base:ci/regressions.json"' in step
    assert "git show origin/main:ci/regressions.json" not in step, "the registry of main is not the base of a pull request on another branch, of a push or of a queue entry"
    assert "grep -Eq '^def prove\\('" in step and "grep -Eq '^PROVE_RULE = '" in step, (
        "a checker of main with no line that starts `PROVE_RULE = ` and `def prove(` is not a judge of this rule: a comment that names them is no judge")
    assert 'grep -q "def prove("' not in step and 'grep -q "PROVE_RULE"' not in step, "a plain grep is satisfied by a comment"
    assert "git show origin/main:scripts/ci_skips.py" in step, "the checker imports ci_skips from its own folder"
    assert " prove --registry ci/regressions.json --main-registry " in step and '--repo "$GITHUB_REPOSITORY"' in step
    assert '"${event_args[@]}"' in step, "the event pull request reaches the checker"
    assert "red_on_old" not in step


def test_the_prove_job_never_reads_the_judge_from_the_branch():
    """Negative control: take away every read from main, and nothing of the branch's checker is left in the job."""
    job = json.dumps(_spec()["jobs"]["regressions-prove"])
    assert "origin/main:scripts/ci_regressions.py" in job
    rest = job.replace("origin/main:scripts/ci_regressions.py", "").replace("origin/main:scripts/ci_skips.py", "")
    assert "scripts/ci_regressions" not in rest and "scripts/ci_skips" not in rest, "the judge is main's; a copy of the branch's is never used"
    assert "cp scripts" not in rest and "falling back" not in rest and "copy of this branch" not in rest
    assert "ci_regressions.py" in rest, "the control sees the checker the step runs from its own folder"


# The step itself, run by bash on a toy repository whose `origin/main` is a ref of its own: the cases of the judge. The event is a push whose base is the commit of main.

import shutil

_MAIN_WITHOUT_PROVE = "import sys\nprint('a checker of main with no prove')\nsys.exit(0)\n"
_MAIN_WITH_PROVE_BUT_NO_RULE = "import sys\n\n\ndef prove():\n    pass\n\n\nprint('a checker of main with a prove and no rule')\nsys.exit(0)\n"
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
               "EVENT": "push", "BEFORE": main_sha, "BASE_REF": "", "PR_NUMBER": "", "QUEUE_BASE_SHA": "", "QUEUE_HEAD_REF": "",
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


def test_main_with_a_prove_and_no_rule_is_no_judge_of_this_rule(judged):
    """The job looks for PROVE_RULE as well as `def prove(`: a checker of main that has the mode and not the rule leaves a change that adds a row red."""
    green = judged(main_checker=_MAIN_WITH_PROVE_BUT_NO_RULE, main_rows=[_new()], branch_rows=[_new()])
    assert green.returncode == 0 and "nothing to prove" in green.stdout, green.stdout + green.stderr
    red = judged(main_checker=_MAIN_WITH_PROVE_BUT_NO_RULE, main_rows=[], branch_rows=[_new()])
    assert red.returncode == 1 and "a row cannot be proved before main's checker can prove it" in red.stdout, red.stdout + red.stderr


_MAIN_WITH_THE_NAMES_ONLY_IN_COMMENTS = (
    "import sys\n\n# PROVE_RULE = 'a rule that is only a comment'\n# def prove(registry): a mode that is only a comment\n"
    "\n\nclass Holder:\n    PROVE_RULE = 'indented: an attribute, not the rule of the module'\n\n    def prove(self):\n        pass\n\n\n"
    "print('a checker of main whose prove and PROVE_RULE are comments and indented names')\nsys.exit(0)\n")


def test_a_checker_of_main_that_names_prove_and_the_rule_only_in_comments_is_no_judge(judged):
    """`grep -q "PROVE_RULE"` and `grep -q "def prove("` were satisfied by a comment or an indented name. The job looks for a line that STARTS with
    `PROVE_RULE = ` and one that starts with `def prove(`, so such a checker leaves a change that adds no row green (nothing to prove) and one that adds a row red."""
    green = judged(main_checker=_MAIN_WITH_THE_NAMES_ONLY_IN_COMMENTS, main_rows=[_new()], branch_rows=[_new()])
    assert green.returncode == 0 and "main's checker has no prove; this change adds no row, nothing to prove" in green.stdout, green.stdout + green.stderr
    red = judged(main_checker=_MAIN_WITH_THE_NAMES_ONLY_IN_COMMENTS, main_rows=[], branch_rows=[_new()])
    assert red.returncode == 1 and "a row cannot be proved before main's checker can prove it" in red.stdout, red.stdout + red.stderr
    assert "a checker of main whose prove" not in red.stdout + green.stdout, "the checker of main was run as a judge"


def test_main_with_prove_decides_and_the_branch_checker_is_never_run(judged):
    """The branch holds a checker that always says fine; the row has a fix that does not exist, so main's prove is red."""
    real = SCRIPT.read_text(encoding="utf-8")
    red = judged(main_checker=real, main_rows=[], branch_rows=[_new()])
    assert red.returncode == 1, red.stdout + red.stderr
    assert "cannot be found" in red.stdout and "THE BRANCH CHECKER RAN" not in red.stdout
    green = judged(main_checker=real, main_rows=[_new()], branch_rows=[_new()])
    assert green.returncode == 0 and "no new row" in green.stdout, green.stdout + green.stderr
    assert "THE BRANCH CHECKER RAN" not in green.stdout


# -------------------------------------------------------------------- the registry check of the `tests` job reads its judge from main too


def _check_step():
    job = _spec()["jobs"]["tests"]
    return next(s for s in job["steps"] if s.get("name") == "regression registry (ci-14)")


def test_the_registry_check_step_holds_no_copy_of_the_branchs_judge():
    step = _check_step()["run"]
    assert "cp scripts/" not in step and "falling back" not in step and "copy of this branch" not in step
    assert "scripts/ci_regressions.py" not in step.replace("origin/main:scripts/ci_regressions.py", ""), "no other reading of the checker"
    comment = WORKFLOW.read_text(encoding="utf-8").split("# RULE ci-14: THE REGISTRY OF REGRESSION TESTS", 1)[1].split("- name: regression registry", 1)[0]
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
    """A repository with no src/: tools/engine.py is the code under test (VALUE 1, then 2 at the fix); tools/tests/conftest.py and the helper
    tools/tests/_helper.py are on the parent (the helper is the parent's own now: only the test file is copied from the head); the test lives in
    tools/tests/ and exists in the head only."""
    repo = tmp_path / "series"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    put(repo, "tools/__init__.py", "")
    put(repo, "tools/engine.py", "VALUE = 1\n")
    put(repo, "tools/tests/conftest.py", "import pytest\n\n\n" + "\n".join(["@pytest.fixture", "def two():", "    return 2", ""]))
    put(repo, "tools/tests/_helper.py", "EXPECTED = 2\n")
    c1 = commit(repo, "the defect")
    put(repo, "tools/engine.py", "VALUE = 2\n")
    c2 = commit(repo, "the fix")
    put(repo, "tools/tests/test_engine.py", SERIES_TEST)
    commit(repo, "the tests")
    return repo, {"parent": c1, "fix": c2}


def test_a_pytest_row_in_tools_tests_runs_on_the_parent_with_its_own_folder_and_the_parents_code(series, capsys):
    """The test file comes from the head; the helper and the conftest.py of tools/tests/ are the parent's own, and so is `engine` (tools/engine.py, the
    code under test), also when it is imported through the package: a copy of it from the head would make the test pass on the old code."""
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

    def __init__(self, names, files, logs=None, fail=(), pages=1, job_run=None, job_labels=None):
        self.names, self.files, self.logs, self.fail, self.pages = names, files, logs or {}, set(fail), pages
        self.job_run = job_run or {}  # job id -> the run it belongs to (default: run 777)
        self.job_labels = job_labels or {}  # job id -> its runs-on labels (default: a Linux build job)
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
            if job not in self.logs:
                return subprocess.CompletedProcess(argv, 1, "", "no log")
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


def prove_with(toy_repo, fake, rows, tmp_path, root=None, os_name=None, **kw):
    """`kw` goes to `reg.prove` (event_pr, start_list)."""
    (tmp_path / "r.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "m.json").write_text("[]", encoding="utf-8")
    return reg.prove(str(tmp_path / "r.json"), str(tmp_path / "m.json"), REPO, Path(root or toy_repo), sys.executable, None, os_name, run=fake, **kw)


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


def test_an_old_gtest_row_keeps_its_fields_and_a_tree_row_still_cannot_carry_them(tmp_path, capsys):
    old = row("gtest:Other.Row", "a" * 40, red_on_old=URLS["red_on_old"], red_kind="defect-run")
    code, out = check(tmp_path, capsys, [old, row("tests/test_x.py::test_y", "a" * 40)], main=[old])
    assert code == 0, out
    code, out = check(tmp_path, capsys, [old, row("tree:tests/test_x.py::test_y", "a" * 40, **ON_BASE)], main=[old])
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
    assert ["gh", "api", "repos/%s/actions/jobs/55/logs" % SERIES_REPO] in fake.calls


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
    assert code == 1 and "compile-on-base is only for a compile: row" in out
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


def test_a_helper_that_the_fix_adds_and_the_test_imports_is_red_as_a_structural_row(tmp_path, capsys):
    """Was an error "the fix adds test infrastructure the test needs". The test imports a module the fix adds and `support` does not name: it is the
    case (c) of the structural rows, and the line says so and says what to add."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n", "tests/_new_helper.py": "EXPECTED = 2\n",
                        "tests/test_value.py": "import toy\nfrom _new_helper import EXPECTED\n\n\ndef test_value():\n    assert toy.VALUE == EXPECTED\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"])])
    assert code == 1, out
    assert len(lines_of(out)) == 1
    assert "the test imports tests/_new_helper.py, which the fix itself adds" in lines_of(out)[0]
    assert "add red_on_old" in lines_of(out)[0] and "name it in `support`" in lines_of(out)[0] and "Rule: ci-14" in lines_of(out)[0]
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
    """A conftest.py on the way to the test that the parent lacks: the test errors on the fixture, which is no proof. It is not copied from the head
    (the rule of the parent's tree), so the line is the fixture one, with the files that the fix adds and the way to name them in `support`."""
    repo, c = fix_repo(tmp_path, {"README.md": "x\n"},
                       {"tests/conftest.py": "import pytest\n\n\n" + "\n".join(["@pytest.fixture", "def two():", "    return 2", ""]),
                        "tests/test_two.py": "def test_two(two):\n    assert two == 2\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_two.py::test_two", c["fix"])])
    assert code == 1, out
    assert len(lines_of(out)) == 1
    assert "the test needs fixture two, which the parent's conftest does not define" in lines_of(out)[0]
    assert "the fix adds under tests/: tests/conftest.py" in lines_of(out)[0] and "name it in `support`" in lines_of(out)[0]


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


# -------------------------------------------------------------------- the proof is a failure by assertion in the call phase (and nothing else)


def prove_one_test(toy, capsys, name, source):
    """Add the test file tests/<name>.py (with a test_it) to the head of the toy repository and prove it; returns (code, out, commits)."""
    repo, c = toy
    put(repo, "tests/%s.py" % name, source)
    commit(repo, "the test " + name)
    code, out = run_prove(repo, capsys, [row("tests/%s.py::test_it" % name, c["fix"])])
    return code, out, c


def test_a_test_that_fails_with_pytest_fail_on_the_parent_is_green(toy, capsys):
    code, out, c = prove_one_test(toy, capsys, "test_fails", "import pytest\nimport toy\n\n\ndef test_it():\n    if toy.VALUE != 2:\n        pytest.fail('the value is not two')\n")
    assert code == 0, out
    assert "it fails on the parent %s (as required)" % c["parent"][:12] in out


# The sources below are split in two strings before each decorator on purpose: that is a false positive of the internal-information guard, which reads an
# escape sequence right before an at sign as the start of an email address; the string is split so that the guard does not read it.
@pytest.mark.parametrize("name, source, needle", [
    ("attribute", "import toy\n\n\ndef test_it():\n    toy.double(1)\n", "raised AttributeError in the call phase, not an assertion"),
    ("body_import", "def test_it():\n    from toy import double\n    assert double(1) == 2\n", "raised ImportError in the call phase, not an assertion"),
    ("setup", "import pytest\nimport toy\n\n\n" "@pytest.fixture\ndef doubled():\n    return toy.double(1)\n\n\ndef test_it(doubled):\n    assert doubled == 2\n",
     "an error in setup on the parent"),
    ("teardown", "import pytest\nimport toy\n\n\n" "@pytest.fixture\ndef late():\n    yield 1\n    raise RuntimeError('boom')\n\n\ndef test_it(late):\n    assert toy.VALUE == 2\n",
     "an error in teardown on the parent"),
    ("skip", "import pytest\n\n\n" "@pytest.mark.skip(reason='later')\ndef test_it():\n    assert False\n", "was skipped or xfailed"),
    ("skip_in_body", "import pytest\n\n\ndef test_it():\n    pytest.skip('later')\n", "was skipped or xfailed"),
    ("xfail", "import pytest\nimport toy\n\n\n" "@pytest.mark.xfail\ndef test_it():\n    assert toy.VALUE == 2\n", "was skipped or xfailed"),
    ("green", "import toy\n\n\ndef test_it():\n    assert isinstance(toy.VALUE, int)\n", "this test does not prove the defect: it passes on the parent of its fix"),
])
def test_what_is_not_a_failure_by_assertion_in_the_call_phase_is_red(toy, capsys, name, source, needle):
    code, out, c = prove_one_test(toy, capsys, "test_" + name, source)
    assert code == 1, out
    (line,) = lines_of(out)
    assert needle in line and "OK " not in out, line
    assert line.endswith("Rule: ci-14 regression registry") and ". Fix: " in line


def test_two_cases_one_by_assertion_and_one_by_another_error_are_red(toy, capsys):
    """A parametrized id runs every case: the one that fails by assertion does not make a proof when another raises a TypeError."""
    source = "import pytest\nimport toy\n\n\n" "@pytest.mark.parametrize('v', [1, 'a'])\ndef test_it(v):\n    assert toy.VALUE + v == 3\n"
    code, out, c = prove_one_test(toy, capsys, "test_params", source)
    assert code == 1, out
    (line,) = lines_of(out)
    assert "the test raised TypeError in the call phase, not an assertion" in line and "another case of this id did fail by assertion" in line


def test_a_run_that_leaves_no_report_is_red_with_no_green_fallback(tmp_path, capsys):
    """A conftest.py of the parent that ends the process: the plugin never writes its report, and the row is red, never green on the exit code."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n", "tests/conftest.py": "import os\n\nos._exit(3)\n"}, {"src/toy/__init__.py": "VALUE = 2\n"})
    put(repo, "tests/test_value.py", "import toy\n\n\ndef test_value():\n    assert toy.VALUE == 2\n")
    commit(repo, "the head: the test")
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"])])
    assert code == 1, out
    assert "no proof: the run left no report on the parent %s (pytest exit 3)" % c["parent"][:12] in lines_of(out)[0]


CORE_SENTENCE = "the parent wants another core: this row is only proved in the round in which it is born"


def test_the_parent_wants_another_core_is_said_when_the_failure_comes_from_an_installed_core(tmp_path, capsys):
    """A module called invisible_core outside the src/ of the tree stands for the installed core: a failure that comes from it, by a frame of the
    traceback or by an ImportError that names it, says that the parent wants another core; one from the parent's own code does not."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n\n\ndef explode():\n    raise RuntimeError('own code')\n",
                                  "invisible_core/__init__.py": "def explode():\n    raise RuntimeError('the old core')\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n"})
    sources = {
        "frame": "import invisible_core\n\n\ndef test_it():\n    invisible_core.explode()\n",
        "body_import": "def test_it():\n    import invisible_core.missing\n",
        "collection": "import invisible_core.missing\n\n\ndef test_it():\n    pass\n",
        "own": "import toy\n\n\ndef test_it():\n    toy.explode()\n",
    }
    for name, source in sources.items():
        put(repo, "tests/test_%s.py" % name, source)
    commit(repo, "the head: the tests")
    code, out = run_prove(repo, capsys, [row("tests/test_%s.py::test_it" % name, c["fix"]) for name in sources])
    assert code == 1, out
    by_test = {name: next(ln for ln in lines_of(out) if "tests/test_%s.py::test_it" % name in ln) for name in sources}
    assert "raised RuntimeError in the call phase" in by_test["frame"] and CORE_SENTENCE in by_test["frame"]
    assert "raised ModuleNotFoundError in the call phase" in by_test["body_import"] and CORE_SENTENCE in by_test["body_import"]
    assert error_in("collection", c["parent"]) in by_test["collection"] and CORE_SENTENCE in by_test["collection"]
    assert "raised RuntimeError in the call phase" in by_test["own"] and CORE_SENTENCE not in by_test["own"]


# -------------------------------------------------------------------- the parent's own tree, with only the test file and `support` from the head


def test_support_names_a_file_that_the_fix_adds_and_the_row_is_proved(tmp_path, capsys):
    """The helper is added by the fix, so the parent lacks it; `support` copies it from the head with the test, and the test then fails by assertion."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n", "tests/_new_helper.py": "EXPECTED = 2\n",
                        "tests/test_value.py": "import toy\nfrom _new_helper import EXPECTED\n\n\ndef test_value():\n    assert toy.VALUE == EXPECTED\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"], support=["tests/_new_helper.py"])])
    assert code == 0, out
    assert "it fails on the parent %s" % c["parent"][:12] in out and "1 failed" in out


def test_support_names_a_file_that_the_fix_did_not_touch_and_the_row_is_red(tmp_path, capsys):
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n", "tests/_h.py": "EXPECTED = 2\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n",
                        "tests/test_value.py": "import toy\nfrom _h import EXPECTED\n\n\ndef test_value():\n    assert toy.VALUE == EXPECTED\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"], support=["tests/_h.py"])])
    assert code == 1, out
    (line,) = lines_of(out)
    assert "support names tests/_h.py, which the fix does not change or add" in line and "the parent's own version is used" in line


def test_support_names_a_file_that_does_not_exist_and_the_row_is_red(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_the_value_is_two", c["fix"], support=["tests/_nowhere.py"])])
    assert code == 1, out
    assert "support names tests/_nowhere.py, which is no file of the head" in lines_of(out)[0]


def test_an_error_of_collection_names_the_files_the_fix_adds_under_the_tests_folder_and_support(tmp_path, capsys):
    """The test reaches the helper by a way that `ast` does not read (`__import__`), so the row is not structural: it errors at collection on the
    parent, and the line lists what the fix adds under tests/ and says to name the scaffolding in `support`; with `support` the row is proved."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n", "tests/_new_helper.py": "EXPECTED = 2\n",
                        "tests/test_value.py": "import toy\n_helper = __import__('_new_helper')\n\n\ndef test_value():\n    assert toy.VALUE == _helper.EXPECTED\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"])])
    assert code == 1, out
    (line,) = lines_of(out)
    assert error_in("collection", c["parent"]) in line and "the fix adds under tests/: tests/_new_helper.py" in line
    assert "if one is only scaffolding of the test, name it in `support`" in line
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"], support=["tests/_new_helper.py"])])
    assert code == 0, out


@pytest.mark.parametrize("support, needle", [
    (["src/toy/__init__.py"], "under src/"),
    (["tests/src/x.py"], "under src/"),
    (["tests/_h.py", "tests/_h.py"], "more than once"),
    (["../x.py"], "holds .."),
    (["tests\\_h.py"], "backslash"),
    (["/etc/x.py"], "not relative"),
    (["C:/x.py"], "not relative"),
    (["./tests/_h.py"], "plain form"),
    (["tests/test_x.py"], "the test file itself"),
    ([], "non-empty list"),
    ([""], "non-empty list"),
    ("tests/_h.py", "non-empty list"),
])
def test_a_bad_support_is_refused_by_the_row_reader(support, needle):
    problems = reg.validate_row(row("tests/test_x.py::test_y", "a" * 40, support=support), "w")
    assert any(needle in p for p in problems), problems
    assert all(p.startswith("FAIL w: ") and p.endswith("Rule: ci-14 regression registry") and ". Fix: " in p for p in problems)


def test_support_is_only_for_a_pytest_row_and_a_good_one_is_accepted():
    assert reg.validate_row(row("tests/test_x.py::test_y", "a" * 40, support=["tests/_h.py", "tests/sub/_g.py"]), "w") == []
    problems = reg.validate_row(row("gtest:Suite.Name", "a" * 40, support=["tests/_h.py"], **ON_BASE), "w")
    assert any("field 'support' is only for a pytest row" in p for p in problems), problems


def test_check_wants_every_support_path_to_be_a_file_of_the_checkout(tmp_path, capsys):
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40, support=["tests/_h.py"])], main=[])
    assert code == 1 and "its support path tests/_h.py is no file under" in out
    (tmp_path / "tests" / "_h.py").write_text("", encoding="utf-8")
    code, out = check(tmp_path, capsys, [row("tests/test_x.py::test_y", "a" * 40, support=["tests/_h.py"])], main=[])
    assert code == 0, out


# -------------------------------------------------------------------- red_on_old only in the three structural cases


CORE_RUN = "%s/actions/runs/777" % REPO
RED = {"red_on_old": CORE_RUN, "red_kind": "test-on-base"}


class RunGh:
    """The `gh` of the structural rows: `gh api repos/<o>/<r>/actions/runs/<N>` answers for the runs of the table, and `.../actions/jobs/<M>` for
    the jobs of the table (job id -> the run it belongs to); `git` runs for real."""

    def __init__(self, runs=("777",), jobs=None, fail=False, commits=None, wrong_sha=False):
        """`commits`: the commits that `gh api repos/<o>/<r>/commits/<sha>` finds, as `<owner>/<repo>@<sha>` (every commit exists when it is None);
        `wrong_sha`: the API answers with another commit than the one asked for."""
        self.runs, self.jobs, self.fail, self.calls = {str(r) for r in runs}, jobs or {}, fail, []
        self.commits, self.wrong_sha = None if commits is None else {c.lower() for c in commits}, wrong_sha

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return subprocess.run(argv, capture_output=True, text=True)
        if self.fail:
            return subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 500")
        got = re.fullmatch(r"repos/([^/]+/[^/]+)/commits/([0-9a-f]{40})", argv[2]) if argv[:2] == ["gh", "api"] else None
        if got:
            if self.commits is not None and ("%s@%s" % (got.group(1), got.group(2))).lower() not in self.commits:
                return subprocess.CompletedProcess(argv, 1, "", "gh: No commit found for SHA (HTTP 422)")
            return subprocess.CompletedProcess(argv, 0, json.dumps({"sha": "f" * 40 if self.wrong_sha else got.group(2).upper()}), "")
        got = re.fullmatch(r"repos/[^/]+/[^/]+/actions/runs/(\d+)", argv[2]) if argv[:2] == ["gh", "api"] else None
        if got:
            if got.group(1) not in self.runs:
                return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)")
            return subprocess.CompletedProcess(argv, 0, json.dumps({"id": int(got.group(1))}), "")
        got = re.fullmatch(r"repos/[^/]+/[^/]+/actions/jobs/(\d+)", argv[2]) if argv[:2] == ["gh", "api"] else None
        if got:
            if got.group(1) not in self.jobs:
                return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)")
            return subprocess.CompletedProcess(argv, 0, json.dumps({"id": int(got.group(1)), "run_id": int(self.jobs[got.group(1)]), "labels": []}), "")
        raise AssertionError("unexpected call %r" % (argv,))


E2E = {
    "module": ("import pytest\nimport toy\n\npytestmark = pytest.mark.e2e\n\n\ndef test_it():\n    assert toy.VALUE == 2\n", "test_it"),
    "module_list": ("import pytest\nimport toy\n\npytestmark = [pytest.mark.unit, pytest.mark.e2e]\n\n\ndef test_it():\n    assert toy.VALUE == 2\n", "test_it"),
    "function": ("import pytest\nimport toy\n\n\n" "@pytest.mark.e2e\ndef test_it():\n    assert toy.VALUE == 2\n", "test_it"),
    "function_called": ("import pytest\nimport toy\n\n\n" "@pytest.mark.e2e()\ndef test_it():\n    assert toy.VALUE == 2\n", "test_it"),
    "class": ("import pytest\nimport toy\n\n\n" "@pytest.mark.e2e\nclass TestIt:\n    def test_it(self):\n        assert toy.VALUE == 2\n", "TestIt::test_it"),
    # a name that the module assigns to the marker (`e2e = pytest.mark.e2e`) is the marker
    "alias_function": ("import pytest\nimport toy\n\ne2e = pytest.mark.e2e\n\n\n@e2e\ndef test_it():\n    assert toy.VALUE == 2\n", "test_it"),
    "alias_class": ("import pytest\nimport toy\n\ne2e = pytest.mark.e2e\n\n\n@e2e\nclass TestIt:\n    def test_it(self):\n        assert toy.VALUE == 2\n", "TestIt::test_it"),
    "alias_module": ("import pytest\nimport toy\n\ne2e = pytest.mark.e2e\npytestmark = [pytest.mark.unit, e2e]\n\n\ndef test_it():\n    assert toy.VALUE == 2\n", "test_it"),
}


def e2e_row(toy, name, **kw):
    """Put the e2e test of `name` in the head of the toy repository and return its row."""
    repo, c = toy
    source, node = E2E[name]
    put(repo, "tests/test_e2e_%s.py" % name, source)
    commit(repo, "an e2e " + name)
    return row("tests/test_e2e_%s.py::%s" % (name, node), c["fix"], **kw)


@pytest.mark.parametrize("name", sorted(E2E))
def test_an_e2e_with_a_red_on_old_that_exists_is_green_and_is_not_run(toy, tmp_path, name):
    """The marker on the module, on the function or on the class makes the row structural (case a): the parent does not run it, the run is looked up."""
    repo, _ = toy
    fake = RunGh()
    test_row = e2e_row(toy, name, **RED)
    lines, problems = prove_with(repo, fake, [test_row], tmp_path)
    assert problems == [], problems
    assert lines == ["OK %s: red_on_old %s exists (%s)" % (test_row["test"], CORE_RUN, reg.CASE_E2E)]
    assert [call for call in fake.calls if call[0] == "gh"] == [["gh", "api", "repos/%s/actions/runs/777" % REPO]]


@pytest.mark.parametrize("name", sorted(E2E))
def test_an_e2e_without_red_on_old_is_red_and_says_which_case_it_is(toy, tmp_path, name):
    repo, _ = toy
    lines, problems = prove_with(repo, RunGh(), [e2e_row(toy, name)], tmp_path)
    assert lines == [] and len(problems) == 1, (lines, problems)
    assert "this row cannot be proved on the parent of its fix: the test is an e2e" in problems[0]
    assert "add red_on_old" in problems[0] and 'red_kind "test-on-base"' in problems[0]


def test_an_e2e_whose_run_does_not_exist_or_cannot_be_read_is_red(toy, tmp_path):
    repo, _ = toy
    test_row = e2e_row(toy, "function", **RED)
    _, problems = prove_with(repo, RunGh(runs=["1"]), [test_row], tmp_path)
    assert len(problems) == 1 and "gh could not read run 777 of %s" % REPO in problems[0], problems
    _, problems = prove_with(repo, RunGh(fail=True), [test_row], tmp_path)
    assert len(problems) == 1 and "gh could not read run 777" in problems[0], problems


def test_an_e2e_with_a_job_url_needs_the_job_to_belong_to_the_run(toy, tmp_path):
    repo, _ = toy
    with_job = e2e_row(toy, "function", red_on_old=CORE_RUN + "/job/55", red_kind="test-on-base")
    lines, problems = prove_with(repo, RunGh(jobs={"55": "777"}), [with_job], tmp_path)
    assert problems == [] and lines[0].startswith("OK "), (lines, problems)
    _, problems = prove_with(repo, RunGh(jobs={"55": "999"}), [with_job], tmp_path)
    assert len(problems) == 1 and "job 55 belongs to run 999, not to run 777" in problems[0], problems
    _, problems = prove_with(repo, RunGh(jobs={}), [with_job], tmp_path)
    assert len(problems) == 1 and "gh could not read job 55" in problems[0], problems


def test_a_structural_row_with_another_red_kind_is_red(toy, tmp_path):
    repo, _ = toy
    _, problems = prove_with(repo, RunGh(), [e2e_row(toy, "function", red_on_old=CORE_RUN, red_kind="defect-run")], tmp_path)
    assert len(problems) == 1 and "needs red_on_old" in problems[0] and "red_kind 'test-on-base'" in problems[0], problems


def test_the_name_of_the_file_does_not_make_an_e2e_and_a_marker_on_another_function_does_not_either(toy, tmp_path):
    """tests/test_e2e_*.py with no marker, and a function without the marker in a module whose other function has it, are run on the parent."""
    repo, c = toy
    put(repo, "tests/test_e2e_unmarked.py", "import toy\n\n\ndef test_it():\n    assert toy.VALUE == 2\n")
    put(repo, "tests/test_mixed.py", "import pytest\nimport toy\n\n\n" "@pytest.mark.e2e\ndef test_marked():\n    pass\n\n\ndef test_it():\n    assert toy.VALUE == 2\n")
    commit(repo, "two tests that are not e2e")
    fake = RunGh()
    lines, problems = prove_with(repo, fake, [row("tests/test_e2e_unmarked.py::test_it", c["fix"]), row("tests/test_mixed.py::test_it", c["fix"])], tmp_path)
    assert problems == [], problems
    assert all("it fails on the parent %s" % c["parent"][:12] in ln for ln in lines) and len(lines) == 2, lines
    assert [call for call in fake.calls if call[0] == "gh"] == []


OTHER_REPO = "oss-invisible/playwright"
OTHER_RUN = {"red_on_old": OTHER_REPO + "/actions/runs/5", "red_kind": "test-on-base"}


def test_a_fix_in_another_repository_needs_red_on_old_and_its_run_is_looked_up(toy, tmp_path):
    """Case b: the row sits here and its fix is in another repository; the case of the letters of the repository does not matter."""
    repo, c = toy
    plain = row("tests/test_toy.py::test_the_value_is_a_number", c["fix"], repo=OTHER_REPO)
    lines, problems = prove_with(repo, RunGh(runs=["5"]), [plain], tmp_path)
    assert lines == [] and len(problems) == 1 and "its fix is in another repository (%s)" % OTHER_REPO in problems[0] and "add red_on_old" in problems[0], (lines, problems)
    fake = RunGh(runs=["5"])
    lines, problems = prove_with(repo, fake, [row(plain["test"], c["fix"], repo=OTHER_REPO, **OTHER_RUN)], tmp_path)
    assert problems == [] and lines[0].startswith("OK %s: red_on_old %s exists (its fix is in another repository" % (plain["test"], OTHER_RUN["red_on_old"])), (lines, problems)
    assert ["gh", "api", "repos/%s/actions/runs/5" % OTHER_REPO] in fake.calls
    capitals = row("tests/test_toy.py::test_the_value_is_two", c["fix"], **OTHER_RUN)
    capitals["fix"] = REPO.upper() + "@" + c["fix"]
    _, problems = prove_with(repo, RunGh(runs=["5"]), [capitals], tmp_path)
    assert len(problems) == 1 and "a pytest row the parent can prove does not carry red_on_old" in problems[0], "the same repository in capitals is this one"


def test_a_test_that_imports_a_module_the_fix_adds_is_structural_with_and_without_red_on_old(tmp_path):
    """Case c: `from toy.extra import TWO` names src/toy/extra.py, which the fix adds, so the parent has nothing to import."""
    repo, c = fix_repo(tmp_path, {"README.md": "x\n"}, {"src/toy/__init__.py": "VALUE = 2\n", "src/toy/extra.py": "TWO = 2\n"})
    put(repo, "tests/test_extra.py", "from toy.extra import TWO\n\n\ndef test_two():\n    assert TWO == 2\n")
    commit(repo, "the head: the test")
    test = "tests/test_extra.py::test_two"
    lines, problems = prove_with(repo, RunGh(), [row(test, c["fix"])], tmp_path)
    assert lines == [] and len(problems) == 1, (lines, problems)
    assert "the test imports src/toy/__init__.py, src/toy/extra.py, which the fix itself adds" in problems[0]
    assert "add red_on_old" in problems[0]
    lines, problems = prove_with(repo, RunGh(), [row(test, c["fix"], **RED)], tmp_path)
    assert problems == [] and lines[0].startswith("OK %s: red_on_old %s exists (the test imports src/toy/__init__.py, src/toy/extra.py" % (test, CORE_RUN)), (lines, problems)


def test_a_module_the_fix_adds_that_support_names_makes_the_row_one_the_parent_proves(tmp_path):
    """A helper that the fix adds and `support` names is no case c: the row is run, and with red_on_old it is red (the parent can prove it)."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n", "tests/_new_helper.py": "EXPECTED = 2\n",
                        "tests/test_value.py": "import toy\nfrom _new_helper import EXPECTED\n\n\ndef test_value():\n    assert toy.VALUE == EXPECTED\n"})
    test = "tests/test_value.py::test_value"
    lines, problems = prove_with(repo, RunGh(), [row(test, c["fix"], support=["tests/_new_helper.py"])], tmp_path)
    assert problems == [] and lines[0].startswith("OK %s: it fails on the parent" % test), (lines, problems)
    _, problems = prove_with(repo, RunGh(), [row(test, c["fix"], support=["tests/_new_helper.py"], **RED)], tmp_path)
    assert len(problems) == 1 and "a pytest row the parent can prove does not carry red_on_old" in problems[0], problems


def test_a_row_the_parent_can_run_with_red_on_old_is_red_and_the_run_is_not_looked_up(toy, tmp_path):
    repo, c = toy
    fake = RunGh()
    lines, problems = prove_with(repo, fake, [row("tests/test_toy.py::test_the_value_is_two", c["fix"], **RED)], tmp_path)
    assert lines == [] and len(problems) == 1, (lines, problems)
    assert "a pytest row the parent can prove does not carry red_on_old" in problems[0] and "Fix: remove red_on_old and red_kind" in problems[0]
    assert [call for call in fake.calls if call[0] == "gh"] == []


# -------------------------------------------------------------------- the base of the event, the start list and the proof at birth


PR_HEAD = "b" * 40


BORN_TEST = "tests/test_toy.py::test_the_value_is_a_number"
REGISTRY_FILE = "ci/regressions.json"


def patch_adding(test, key="test"):
    """The `patch` that the API gives for a registry to which a pull request adds the row `test` (the lines of a row as json.dumps(indent=1) writes them)."""
    return ('@@ -1,3 +1,10 @@\n [\n+ {\n+  "%s": %s,\n+  "defect": "the value was one",\n+  "fix": "oss-invisible/core@%s"\n+ },\n {\n  "test": "tests/test_old.py::test_o",\n'
            % (key, json.dumps(test), "a" * 40))


def registry_file(patch, status="modified", filename=REGISTRY_FILE):
    out = {"filename": filename, "status": status}
    if patch is not None:
        out["patch"] = patch
    return out


class PrGh:
    """The `gh` of a pull request of another event: `pulls/7`, the check-runs of its head commit and its files (the registry and what it added to it), in
    `pages` documents like `gh api --paginate`. By default the pull request adds the row of BORN_TEST to ci/regressions.json."""

    def __init__(self, merged=True, checks=None, fail=False, pages=2, files=None, files_raw=None, files_fail=False):
        self.merged, self.fail, self.pages, self.calls = merged, fail, pages, []
        self.files = files if files is not None else [{"filename": "README.md", "status": "modified", "patch": "+x"}, registry_file(patch_adding(BORN_TEST))]
        self.files_raw, self.files_fail = files_raw, files_fail
        self.checks = checks if checks is not None else [("tests", "failure"), ("regressions-prove (ubuntu-latest)", "success"),
                                                          ("regressions-prove (windows-latest)", "success")]

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[0] == "git":
            return subprocess.run(argv, capture_output=True, text=True)
        if self.fail:
            return subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 500")
        if argv == ["gh", "api", "repos/%s/pulls/7" % REPO]:
            return subprocess.CompletedProcess(argv, 0, json.dumps({"merged_at": "2026-12-01T10:00:00Z" if self.merged else None, "head": {"sha": PR_HEAD}}), "")
        if argv == ["gh", "api", "--paginate", "repos/%s/commits/%s/check-runs" % (REPO, PR_HEAD)]:
            runs = [{"name": name, "conclusion": conclusion} for name, conclusion in self.checks]
            chunks = [runs[i::self.pages] for i in range(self.pages)]
            return subprocess.CompletedProcess(argv, 0, "".join(json.dumps({"total_count": len(runs), "check_runs": c}) for c in chunks), "")
        if argv == ["gh", "api", "--paginate", "repos/%s/pulls/7/files" % REPO]:
            if self.files_fail:
                return subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 500")
            if self.files_raw is not None:
                return subprocess.CompletedProcess(argv, 0, self.files_raw, "")
            chunks = [self.files[i::self.pages] for i in range(self.pages)]
            return subprocess.CompletedProcess(argv, 0, "".join(json.dumps(c) for c in chunks), "")
        raise AssertionError("unexpected call %r" % (argv,))


def born_in_pr_7(toy):
    """A row that passes on the parent (red if it were run), whose `pr` is #7."""
    repo, c = toy
    return row(BORN_TEST, c["fix"], pr=REPO + "#7")


def test_a_row_born_in_another_event_is_green_when_its_pull_request_is_merged_with_green_prove_checks(toy, tmp_path):
    repo, _ = toy
    fake = PrGh()
    test_row = born_in_pr_7(toy)
    lines, problems = prove_with(repo, fake, [test_row], tmp_path, event_pr=REPO + "#8")
    assert problems == [], problems
    assert lines[0].startswith("%s: born in %s#7 (merged)" % (test_row["test"], REPO)) and PR_HEAD[:12] in lines[0], lines
    assert not any(call[0] == "git" and "worktree" in call for call in fake.calls)


def test_a_row_born_in_another_event_is_green_only_when_that_pull_request_added_the_row_to_the_registry_of_the_repository(toy, tmp_path):
    """The registry is judged by its path from the root of the repository (ci/regressions.json by default); a pull request that added the row to another
    file, or that has the row only in a registry elsewhere, did not add it to this one."""
    repo, _ = toy
    elsewhere = Path(repo) / "tools" / "regressions.json"
    elsewhere.parent.mkdir(parents=True, exist_ok=True)
    test_row = born_in_pr_7(toy)
    elsewhere.write_text(json.dumps([test_row]), encoding="utf-8")
    (tmp_path / "m.json").write_text("[]", encoding="utf-8")

    def judge(fake):
        return reg.prove(str(elsewhere), str(tmp_path / "m.json"), REPO, Path(repo), sys.executable, None, None, run=fake, event_pr=REPO + "#8")

    lines, problems = judge(PrGh(files=[registry_file(patch_adding(BORN_TEST), filename="tools/regressions.json")]))
    assert problems == [] and "which adds the row to tools/regressions.json" in lines[0], (lines, problems)
    lines, problems = judge(PrGh())  # the default PrGh adds the row to ci/regressions.json, which is not this registry
    assert lines == [] and len(problems) == 1 and "does not touch the registry tools/regressions.json" in problems[0], (lines, problems)


def test_a_registry_outside_the_repository_is_taken_as_ci_regressions_json_and_a_new_registry_file_counts(toy, tmp_path):
    repo, _ = toy
    lines, problems = prove_with(repo, PrGh(), [born_in_pr_7(toy)], tmp_path, event_pr=REPO + "#8")
    assert problems == [] and "which adds the row to ci/regressions.json" in lines[0], (lines, problems)
    created = [registry_file(patch_adding(BORN_TEST), status="added")]  # the pull request that creates the registry file
    lines, problems = prove_with(repo, PrGh(files=created, pages=1), [born_in_pr_7(toy)], tmp_path, event_pr=REPO + "#8")
    assert problems == [] and "which adds the row to ci/regressions.json" in lines[0], (lines, problems)


@pytest.mark.parametrize("what, make, needle", [
    ("a prove check that failed", lambda: PrGh(checks=[("regressions-prove (ubuntu-latest)", "success"), ("regressions-prove (windows-latest)", "failure")]),
     "has no green regressions-prove check on its head commit %s" % PR_HEAD[:12]),
    ("no prove check at all", lambda: PrGh(checks=[("tests", "success")]), "has no green regressions-prove check on its head commit"),
    ("no check at all", lambda: PrGh(checks=[]), "has no green regressions-prove check on its head commit"),
    ("a pull request that is not merged", lambda: PrGh(merged=False), "%s#7 is not merged" % REPO),
    ("gh failing", lambda: PrGh(fail=True), "gh could not read %s#7" % REPO),
    # a merged pull request with green prove checks that did not ADD the row (the row of another event was born in the pull request that adds it)
    ("a pull request that does not touch the registry", lambda: PrGh(files=[{"filename": "README.md", "status": "modified", "patch": "+x"}]),
     "%s#7 does not touch the registry %s, so it did not add this row" % (REPO, REGISTRY_FILE)),
    ("a registry that the pull request only removes", lambda: PrGh(files=[registry_file(patch_adding(BORN_TEST), status="removed")]), "does not touch the registry"),
    ("a patch that adds another row", lambda: PrGh(files=[registry_file(patch_adding("tests/test_toy.py::test_the_value_is_two"))]),
     "%s#7 did not add this row" % REPO),
    ("a patch that has the id only as the old id of a replaced row", lambda: PrGh(files=[registry_file(patch_adding(BORN_TEST, key="old"))]), "did not add this row"),
    ("a patch whose line with the id is not an added line", lambda: PrGh(files=[registry_file(' [\n  {\n   "test": %s,\n' % json.dumps(BORN_TEST))]), "did not add this row"),
    ("a patch that is missing", lambda: PrGh(files=[registry_file(None)]), "give no patch for %s" % REGISTRY_FILE),
    ("files that are not the JSON of the API", lambda: PrGh(files_raw="<html>"), "not the JSON that the API returns, so it cannot be decided"),
    ("gh failing on the files", lambda: PrGh(files_fail=True), "gh could not list the files of %s#7" % REPO),
])
def test_a_row_born_in_another_event_is_red_when_its_pull_request_does_not_prove_it(toy, tmp_path, what, make, needle):
    repo, _ = toy
    lines, problems = prove_with(repo, make(), [born_in_pr_7(toy)], tmp_path, event_pr=REPO + "#8")
    assert lines == [] and len(problems) == 1, (what, lines, problems)
    assert "a row born in another event is proved by the pull request that carried it" in problems[0] and needle in problems[0], problems
    assert problems[0].startswith("FAIL ") and problems[0].endswith("Rule: ci-14 regression registry") and ". Fix: " in problems[0]


def patch_removing_and_adding(test, removed=None):
    """The `patch` of a pull request that moves the row `test` (a reorder or a rewrite): the lines of a row `removed` (default: the same id) go out with `-` and
    the lines of the row `test` come in with `+`."""
    removed = test if removed is None else removed
    return ('@@ -1,8 +1,8 @@\n [\n- {\n-  "test": %s,\n-  "defect": "the value was one"\n- },\n+ {\n+  "test": %s,\n+  "defect": "the value was one",\n'
            '+  "fix": "oss-invisible/core@%s"\n+ },\n {\n  "test": "tests/test_old.py::test_o",\n' % (json.dumps(removed), json.dumps(test), "a" * 40))


def test_a_row_that_the_pull_request_removes_and_adds_again_is_not_new_in_it_and_a_removal_of_another_id_is(toy, tmp_path):
    """Only a NET addition is a birth: a rename, a reorder or a rewrite takes the line out and puts it back, and the row was already there."""
    repo, _ = toy
    lines, problems = prove_with(repo, PrGh(files=[registry_file(patch_removing_and_adding(BORN_TEST))]), [born_in_pr_7(toy)], tmp_path, event_pr=REPO + "#8")
    assert lines == [] and len(problems) == 1, (lines, problems)
    assert "a row born in another event is proved by the pull request that carried it" in problems[0], problems
    assert ("%s#7 both removes and adds the line that starts with \"test\": %s in %s, so the row was already there and it is not new in that pull request"
            % (REPO, json.dumps(BORN_TEST), REGISTRY_FILE)) in problems[0], problems
    assert "prove the row in the pull request that first added it, or add it again in the pull request that proves it" in problems[0], problems
    # a `-` line of ANOTHER id with the `+` of this one is a net addition: the pull request deleted another row and added this one
    other = "tests/test_toy.py::test_the_value_is_two"
    lines, problems = prove_with(repo, PrGh(files=[registry_file(patch_removing_and_adding(BORN_TEST, removed=other))]), [born_in_pr_7(toy)], tmp_path,
                                 event_pr=REPO + "#8")
    assert problems == [] and "which adds the row to %s" % REGISTRY_FILE in lines[0], (lines, problems)


def test_a_row_of_the_pull_request_of_the_event_is_proved_here_and_so_is_every_row_with_no_event_pull_request(toy, tmp_path):
    repo, _ = toy
    fake = PrGh()
    _, problems = prove_with(repo, fake, [born_in_pr_7(toy)], tmp_path, event_pr=REPO + "#7")
    assert len(problems) == 1 and "this test does not prove the defect" in problems[0], problems
    _, problems = prove_with(repo, fake, [born_in_pr_7(toy)], tmp_path)
    assert len(problems) == 1 and "this test does not prove the defect" in problems[0], problems
    assert not any(call[0] == "gh" for call in fake.calls), "the pull request is not looked up when the row is born here"


def write_start_list(tmp_path, data):
    path = tmp_path / "start.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return str(path)


def test_a_row_in_the_start_list_is_green_and_is_not_run(toy, tmp_path):
    repo, _ = toy
    test_row = born_in_pr_7(toy)  # red if it were run
    fake = RunGh()
    entry = {"test": test_row["test"], "fix": test_row["fix"], "pr": test_row["pr"]}
    lines, problems = prove_with(repo, fake, [test_row], tmp_path, start_list=write_start_list(tmp_path, [entry]))
    assert problems == [] and lines[0] == "%s: in the start list (proof: %s#7)" % (test_row["test"], REPO), (lines, problems)
    lines, problems = prove_with(repo, fake, [test_row], tmp_path, start_list=write_start_list(tmp_path, [{**entry, "red_on_old": CORE_RUN}]),
                                 event_pr=REPO + "#8")
    assert problems == [] and lines[0] == "%s: in the start list (proof: %s#7, %s)" % (test_row["test"], REPO, CORE_RUN), (lines, problems)
    assert fake.calls == [], "neither the row nor its pull request is looked at"


@pytest.mark.parametrize("data, needle", [
    ("not json", "missing or not valid JSON"),
    ({"test": "x"}, "not a JSON array"),
    ([1], "entry 1 is not an object with a `test` string"),
    ([{"fix": "x"}], "entry 1 is not an object with a `test` string"),
    ([{"test": "a"}, {"test": "a"}], "the id a is listed twice"),
])
def test_a_start_list_that_is_not_an_array_of_distinct_ids_is_red(toy, tmp_path, data, needle):
    repo, _ = toy
    lines, problems = prove_with(repo, RunGh(), [born_in_pr_7(toy)], tmp_path, start_list=write_start_list(tmp_path, data))
    assert lines == [] and problems and any(needle in p for p in problems), (lines, problems)
    assert all(p.startswith("FAIL ") and p.endswith("Rule: ci-14 regression registry") for p in problems)


def test_start_list_writes_the_new_rows_in_order_with_the_same_bytes_on_every_run(toy, tmp_path, capsys):
    repo, c = toy
    old = row("tests/test_o.py::test_o", "c" * 40)
    new_a = row("tests/test_a.py::test_a", "a" * 40)
    new_b = row("tests/test_b.py::test_b", "b" * 40, **RED)
    (tmp_path / "r.json").write_text(json.dumps([new_b, old, new_a]), encoding="utf-8")
    (tmp_path / "m.json").write_text(json.dumps([old]), encoding="utf-8")
    outs = []
    for name in ("one.json", "two.json"):
        out = tmp_path / "out" / name
        assert reg.main(["start-list", "--registry", str(tmp_path / "r.json"), "--main-registry", str(tmp_path / "m.json"), "--out", str(out)]) == 0
        outs.append(out.read_bytes())
    capsys.readouterr()
    assert outs[0] == outs[1]
    wanted = [{"test": new_b["test"], "fix": new_b["fix"], "pr": new_b["pr"], "red_on_old": CORE_RUN},
              {"test": new_a["test"], "fix": new_a["fix"], "pr": new_a["pr"]}]
    assert outs[0] == (json.dumps(wanted, indent=1) + "\n").encode("utf-8") and b"\r" not in outs[0] and outs[0].startswith(b'[\n {\n  "test": ')
    code, out = run_prove(repo, capsys, [new_b, old, new_a], main=[old], extra=["--start-list", str(tmp_path / "out" / "one.json")])
    assert code == 0, out
    assert "%s: in the start list (proof: %s, %s)" % (new_b["test"], new_b["pr"], CORE_RUN) in out and "%s: in the start list (proof: %s)" % (new_a["test"], new_a["pr"]) in out


def test_a_start_list_of_a_registry_with_a_schema_problem_is_refused(tmp_path, capsys):
    (tmp_path / "r.json").write_text(json.dumps([{"test": "not an id"}]), encoding="utf-8")
    code = reg.main(["start-list", "--registry", str(tmp_path / "r.json"), "--out", str(tmp_path / "s.json")])
    assert code == 1 and "FAIL " in capsys.readouterr().out and not (tmp_path / "s.json").exists()


def test_an_event_pull_request_that_is_not_owner_repo_hash_number_is_a_bad_usage(capsys):
    with pytest.raises(SystemExit) as exc:
        reg.main(["prove", "--registry", "r", "--repo", "a/b", "--event-pr", "not-a-pr"])
    assert exc.value.code == 2
    capsys.readouterr()


def test_the_rule_of_the_proof_is_named_for_the_job_that_looks_for_it():
    assert reg.PROVE_RULE == "assertion-in-call-phase; parent-tree-plus-support; red_on_old-structural; event-base"
    assert re.search(r'^PROVE_RULE = "', SCRIPT.read_text(encoding="utf-8"), re.M), "a line that starts with PROVE_RULE, for `grep`"


# -------------------------------------------------------------------- review: the name of an e2e is its whole path, support is checked first, more import shapes


def test_an_e2e_is_judged_by_its_class_and_function_not_by_the_last_name(toy, tmp_path):
    """TestA::test_it is not marked and TestB::test_it is: the old reading compared only `test_it` and made both structural."""
    repo, c = toy
    source = ("import pytest\nimport toy\n\n\nclass TestA:\n    def test_it(self):\n        assert toy.VALUE == 2\n\n\n"
              "class TestB:\n    @pytest.mark.e2e\n    def test_it(self):\n        assert toy.VALUE == 2\n")
    put(repo, "tests/test_two_classes.py", source)
    commit(repo, "two classes with the same method name")
    fake = RunGh()
    lines, problems = prove_with(repo, fake, [row("tests/test_two_classes.py::TestA::test_it", c["fix"])], tmp_path)
    assert problems == [] and lines[0].startswith("OK tests/test_two_classes.py::TestA::test_it: it fails on the parent"), (lines, problems)
    _, problems = prove_with(repo, fake, [row("tests/test_two_classes.py::TestB::test_it", c["fix"])], tmp_path)
    assert len(problems) == 1 and "the test is an e2e" in problems[0], problems


def test_an_import_error_in_the_call_phase_names_the_files_the_fix_adds_and_support(tmp_path, capsys):
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n", "tests/_new_helper.py": "EXPECTED = 2\n",
                        "tests/test_value.py": "import toy\n\n\ndef test_value():\n    assert toy.VALUE == __import__('_new_helper').EXPECTED\n"})
    code, out = run_prove(repo, capsys, [row("tests/test_value.py::test_value", c["fix"])])
    assert code == 1, out
    (line,) = lines_of(out)
    assert "raised ModuleNotFoundError in the call phase" in line and "the fix adds under tests/: tests/_new_helper.py" in line
    assert "if one is only scaffolding of the test, name it in `support`" in line


def test_a_bad_support_is_red_before_the_row_is_sorted_as_structural(toy, tmp_path):
    """An e2e row with red_on_old and a support path that is no file of the head, or that the fix did not touch, is red whatever its run."""
    repo, c = toy
    fake = RunGh()
    missing = e2e_row(toy, "function", support=["tests/_nowhere.py"], **RED)
    lines, problems = prove_with(repo, fake, [missing], tmp_path)
    assert lines == [] and len(problems) == 1 and "support names tests/_nowhere.py, which is no file of the head" in problems[0], (lines, problems)
    untouched = row(missing["test"], c["fix"], support=["tests/test_toy.py"], **RED)
    lines, problems = prove_with(repo, fake, [untouched], tmp_path)
    assert lines == [] and len(problems) == 1 and "support names tests/test_toy.py, which the fix does not change or add" in problems[0], (lines, problems)
    assert [call for call in fake.calls if call[0] == "gh"] == [], "the run is not looked up for a row that is red already"


@pytest.mark.parametrize("name, source", [
    ("relative", "from . import _new_helper\n\n\ndef test_value():\n    assert _new_helper.EXPECTED == 2\n"),
    ("nested", "import toy\n\n\ndef test_value():\n    from _new_helper import EXPECTED\n    assert toy.VALUE == EXPECTED\n"),
])
def test_an_import_that_is_relative_or_inside_a_function_is_a_case_c_import(tmp_path, name, source):
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n", "tests/_new_helper.py": "EXPECTED = 2\n", "tests/test_%s.py" % name: source})
    test = "tests/test_%s.py::test_value" % name
    lines, problems = prove_with(repo, RunGh(), [row(test, c["fix"])], tmp_path)
    assert lines == [] and len(problems) == 1 and "the test imports tests/_new_helper.py, which the fix itself adds" in problems[0], (lines, problems)
    lines, problems = prove_with(repo, RunGh(), [row(test, c["fix"], **RED)], tmp_path)
    assert problems == [] and lines[0].startswith("OK %s: red_on_old" % test), (lines, problems)


# -------------------------------------------------------------------- a support path under src/ is red first, on every road

SRC_WORDS = "support path 'src/x.py' is under src/: the code under test is never copied from the head"
SRC_HOW = "remove it; the parent's own src/ is the old code the test must fail on"


def test_a_support_path_under_src_is_red_for_an_e2e_with_red_on_old_before_its_run_is_looked_up(toy, tmp_path):
    """`_support_red` is the check of every road, and the one that refuses `src/` is the first: the row reader said it, the proof did not (an e2e row with
    red_on_old and `support=["src/x.py"]` was green, and its path was never looked at)."""
    repo, _ = toy
    fake = RunGh()
    lines, problems = prove_with(repo, fake, [e2e_row(toy, "function", support=["src/x.py"], **RED)], tmp_path)
    assert lines == [] and len(problems) == 1, (lines, problems)
    assert SRC_WORDS in problems[0] and SRC_HOW in problems[0], problems
    assert [call for call in fake.calls if call[0] == "gh"] == [], "the run is not looked up for a row that is red already"


def test_a_support_path_under_src_is_red_for_a_pytest_row_the_parent_could_run_and_nothing_runs_on_the_parent(toy, tmp_path, monkeypatch):
    """The path exists in the head and the fix changes it, so the other checks of `support` let it through: the copy of the head's src/ over the parent would
    make the test pass there. Neither road makes a worktree or runs a test."""
    repo, c = toy
    ran = []
    real_git = reg._git_out
    monkeypatch.setattr(reg, "_prove_pytest", lambda *a, **k: ran.append("pytest") or (True, "ran on the parent", None))
    lines, problems = prove_with(repo, RunGh(), [row("tests/test_toy.py::test_the_value_is_two", c["fix"], support=["src/toy/__init__.py"])], tmp_path)
    assert lines == [] and len(problems) == 1 and "support path 'src/toy/__init__.py' is under src/" in problems[0] and SRC_HOW in problems[0], (lines, problems)
    assert ran == [], "the test was run on the parent"
    monkeypatch.undo()
    seen = []
    monkeypatch.setattr(reg, "_git_out", lambda root, *args: seen.append(args) or real_git(root, *args))
    proved, what, how = reg._prove_pytest(row("tests/test_toy.py::test_the_value_is_two", c["fix"], support=["src/toy/__init__.py"]), Path(repo), sys.executable)
    assert not proved and "support path 'src/toy/__init__.py' is under src/" in what and how == SRC_HOW
    assert not any(args[:2] == ("worktree", "add") for args in seen), "a worktree of the parent was made"


# -------------------------------------------------------------------- a fix in another repository is looked up there, whatever the kind of the row


def foreign_rows(toy):
    """One row of every road that a fix in another repository takes: pytest with and without red_on_old, tree:, node:, gtest:."""
    _, c = toy
    return [row("tests/test_toy.py::test_the_value_is_a_number", c["fix"], repo=OTHER_REPO, **OTHER_RUN),
            row("tests/test_toy.py::test_the_value_is_two", c["fix"], repo=OTHER_REPO),
            row("tree:tests/test_x.py::test_y", c["fix"], repo=OTHER_REPO),
            row("node:juggler/tests/x.test.mjs", c["fix"], repo=OTHER_REPO),
            row("gtest:Suite.Name", c["fix"], repo=OTHER_REPO, **OTHER_RUN)]


def run_lookups(fake):
    return [call for call in fake.calls if call[0] == "gh" and "/actions/" in call[-1]]


def test_a_fix_that_is_no_commit_of_its_repository_is_red_for_every_kind_of_row_and_no_run_is_looked_up(toy, tmp_path):
    """The `proved by <repo>'s pull request` line was green with no look at the fix: a typo in the sha, or a sha of another repository, passed."""
    repo, _ = toy
    rows = foreign_rows(toy)
    fake = RunGh(commits=[])
    lines, problems = prove_with(repo, fake, rows, tmp_path)
    assert lines == [] and len(problems) == len(rows), (lines, problems)
    assert all("is not a commit that gh can read in %s" % OTHER_REPO in p and "Fix: point `fix` at a commit of %s that exists" % OTHER_REPO in p for p in problems), problems
    assert run_lookups(fake) == [], "a row with a fix that does not exist is red before its run is looked at"


def test_a_fix_that_the_api_answers_with_another_sha_is_red(toy, tmp_path):
    repo, _ = toy
    lines, problems = prove_with(repo, RunGh(wrong_sha=True), foreign_rows(toy)[:1], tmp_path)
    assert lines == [] and len(problems) == 1 and "the API answered with commit ffffffffffff for the fix" in problems[0], (lines, problems)
    lines, problems = prove_with(repo, RunGh(fail=True), foreign_rows(toy)[:1], tmp_path)
    assert lines == [] and len(problems) == 1 and "is not a commit that gh can read in %s" % OTHER_REPO in problems[0], (lines, problems)


def test_a_run_of_the_fix_or_of_the_registry_is_green_a_run_of_a_third_repository_is_red_and_other_letters_of_either_are_the_same(toy, tmp_path):
    """The run cited by red_on_old is of the repository of the fix OR of the one that carries the registry (decision of the docs session: a fix in
    another repository is proved red by a run of the registry's own repository too), with one condition and one message for every other repository."""
    repo, c = toy
    test = "tests/test_toy.py::test_the_value_is_a_number"
    third = "oss-invisible/third"
    # a run of REPO, the registry's repository, for a fix of OTHER_REPO: it was red before the rule changed, and it is looked up like every red_on_old
    cites_the_registry = row(test, c["fix"], repo=OTHER_REPO, **RED)
    fake = RunGh(runs=["777"])
    lines, problems = prove_with(repo, fake, [cites_the_registry], tmp_path)
    assert problems == [] and lines[0].startswith("OK %s: red_on_old %s exists" % (test, CORE_RUN)), (lines, problems)
    assert run_lookups(fake) == [["gh", "api", "repos/%s/actions/runs/777" % REPO]], "the run of the registry's repository is looked up like any other"
    # a run of a third repository (neither the fix's nor the registry's) is red with the one message, and its run is not looked up
    cites_a_third = row(test, c["fix"], repo=OTHER_REPO, red_on_old=third + "/actions/runs/9", red_kind="test-on-base")
    fake = RunGh(runs=["777", "5", "9"])
    lines, problems = prove_with(repo, fake, [cites_a_third], tmp_path)
    assert lines == [] and len(problems) == 1, (lines, problems)
    assert ("the run cited by red_on_old is of %s, neither the repository of the fix (%s) nor the one of the registry (%s)" % (third, OTHER_REPO, REPO)
            in problems[0]), problems
    assert run_lookups(fake) == [], "the run of a third repository is not looked up"
    # the same repository in other letters is the same repository, for the fix's and for the registry's
    for cited in (OTHER_REPO.upper() + "/actions/runs/5", REPO.upper() + "/actions/runs/777"):
        capitals = row(test, c["fix"], repo=OTHER_REPO, red_on_old=cited, red_kind="test-on-base")
        lines, problems = prove_with(repo, RunGh(runs=["5", "777"]), [capitals], tmp_path)
        assert problems == [] and lines[0].startswith("OK %s: red_on_old" % test), (cited, lines, problems)


def test_a_fix_that_exists_and_a_run_of_its_repository_are_judged_as_before_and_a_fix_here_is_not_looked_up(toy, tmp_path):
    repo, c = toy
    fake = RunGh(runs=["5"], commits=["%s@%s" % (OTHER_REPO, c["fix"])])
    rows = foreign_rows(toy)[:1] + foreign_rows(toy)[2:4]
    lines, problems = prove_with(repo, fake, rows, tmp_path)
    assert problems == [], problems
    assert lines[0].startswith("OK %s: red_on_old %s exists" % (rows[0]["test"], OTHER_RUN["red_on_old"]))
    assert ["%s's pull request" % OTHER_REPO in ln for ln in lines[1:]] == [True, True], lines
    here = RunGh()
    lines, problems = prove_with(repo, here, [row("tests/test_toy.py::test_the_value_is_two", c["fix"])], tmp_path)
    assert problems == [] and not any("/commits/" in call[-1] for call in here.calls if call[0] == "gh"), "a fix in this repository is in the clone"


# -------------------------------------------------------------------- an assert of the code under test is no proof


PRODUCT = ("VALUE = %d\n\n\ndef check(v):\n    assert v >= 0, 'the product asserts'\n    return v\n\n\n"
           "def refuse():\n    raise AssertionError('the product refuses')\n")
PRODUCT_WORDS = "is that code's own `assert`, not an assertion of the test"


@pytest.mark.parametrize("name, source", [
    ("assert_in_src", "import toy\n\n\ndef test_it():\n    toy.check(-1)\n"),
    ("raise_in_src", "import toy\n\n\ndef test_it():\n    toy.refuse()\n"),
])
def test_an_assertion_error_raised_by_the_code_under_src_is_no_proof(tmp_path, capsys, name, source):
    """The test does not assert anything itself: the AssertionError comes from an `assert` (or a `raise AssertionError`) in the product, whose last frame is
    under src/. The old plugin counted every AssertionError as the test's proof."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": PRODUCT % 1}, {"src/toy/__init__.py": PRODUCT % 2})
    put(repo, "tests/test_%s.py" % name, source)
    commit(repo, "the head: the test")
    code, out = run_prove(repo, capsys, [row("tests/test_%s.py::test_it" % name, c["fix"])])
    assert code == 1, out
    (line,) = lines_of(out)
    assert "raised AssertionError in the call phase, not an assertion" in line and PRODUCT_WORDS in line and "OK " not in out, line
    assert "assert in the test on what that code returns or does" in line


def test_an_assert_of_the_test_after_a_call_into_src_is_a_proof_and_so_is_pytest_fail(tmp_path, capsys):
    """The control: the frame that raises is the test's, whatever the test called before it."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": PRODUCT % 1}, {"src/toy/__init__.py": PRODUCT % 2})
    put(repo, "tests/test_own.py", "import pytest\nimport toy\n\n\ndef test_it():\n    assert toy.check(2) == toy.VALUE\n\n\n"
        "def test_failing():\n    toy.check(1)\n    if toy.VALUE != 2:\n        pytest.fail('the value is not two')\n")
    commit(repo, "the head: the tests")
    code, out = run_prove(repo, capsys, [row("tests/test_own.py::test_it", c["fix"]), row("tests/test_own.py::test_failing", c["fix"])])
    assert code == 0, out
    assert out.count("it fails on the parent %s (as required)" % c["parent"][:12]) == 2, out


def test_an_assert_of_an_installed_core_is_no_proof_either_and_says_so(tmp_path, capsys):
    """A module called invisible_core outside the src/ of the tree stands for the installed core: its `assert` is the product's, and the line also says that
    the parent wants another core."""
    repo, c = fix_repo(tmp_path, {"src/toy/__init__.py": "VALUE = 1\n", "invisible_core/__init__.py": "def check():\n    assert False, 'the old core asserts'\n"},
                       {"src/toy/__init__.py": "VALUE = 2\n"})
    put(repo, "tests/test_core.py", "import invisible_core\n\n\ndef test_it():\n    invisible_core.check()\n")
    commit(repo, "the head: the test")
    code, out = run_prove(repo, capsys, [row("tests/test_core.py::test_it", c["fix"])])
    assert code == 1, out
    (line,) = lines_of(out)
    assert PRODUCT_WORDS in line and CORE_SENTENCE in line and "raised AssertionError in the call phase" in line, line


def test_the_verdict_of_a_product_assert_names_it_in_the_what_and_the_how():
    """`_verdict` on the report of the plugin, with no pytest run: an event of kind other with `product` says that the assert is the product's."""
    report = {"events": [{"when": "call", "kind": "other", "type": "AssertionError", "message": "boom", "core": False, "product": True}], "outcomes": [["call", "failed"]]}
    proved, what, how = reg._verdict(report, "p" * 40, "f" * 40, "tail", Path("none.xml"), [], None, 1)
    assert not proved and PRODUCT_WORDS in what and "raised AssertionError in the call phase, not an assertion" in what
    assert "assert in the test on what that code returns or does" in how
    report["events"][0].update({"kind": "assertion", "product": False})
    assert reg._verdict(report, "p" * 40, "f" * 40, "tail", Path("none.xml"), [], None, 1)[0] is True


# -------------------------------------------------------------------- e2e through a name that the module assigns to the marker


MODULE_PREFIX = "import pytest\n\ne2e = pytest.mark.e2e\n\n\n"
ALIAS_IS_E2E = {
    "decorator_on_a_function": (MODULE_PREFIX + "@e2e\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "decorator_on_a_class": (MODULE_PREFIX + "@e2e\nclass TestIt:\n    def test_it(self):\n        pass\n", "tests/test_x.py::TestIt::test_it"),
    "alias_called": (MODULE_PREFIX + "@e2e()\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "pytestmark_is_the_alias": (MODULE_PREFIX + "pytestmark = e2e\n\n\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "pytestmark_list_holds_the_alias": (MODULE_PREFIX + "pytestmark = [pytest.mark.unit, e2e]\n\n\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "pytestmark_tuple_holds_the_alias": (MODULE_PREFIX + "pytestmark = (e2e,)\n\n\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "pytestmark_in_the_class": (MODULE_PREFIX + "class TestIt:\n    pytestmark = e2e\n\n    def test_it(self):\n        pass\n", "tests/test_x.py::TestIt::test_it"),
    "alias_of_an_alias": (MODULE_PREFIX + "slow = e2e\n\n\n@slow\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "alias_assigned_to_a_called_marker": ("import pytest\n\nlive = pytest.mark.e2e()\n\n\n@live\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "alias_assigned_to_a_list": ("import pytest\n\nmarks = [pytest.mark.e2e]\npytestmark = marks\n\n\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "annotated_alias": ("import pytest\n\ne2e: object = pytest.mark.e2e\n\n\n@e2e\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
}
ALIAS_IS_NOT_E2E = {
    "a_name_that_is_not_assigned": ("import pytest\n\n\n@e2e\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "a_name_assigned_to_another_marker": ("import pytest\n\nslow = pytest.mark.slow\n\n\n@slow\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "the_alias_on_another_function": (MODULE_PREFIX + "@e2e\ndef test_marked():\n    pass\n\n\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "the_alias_on_another_class": (MODULE_PREFIX + "@e2e\nclass TestA:\n    def test_it(self):\n        pass\n\n\nclass TestB:\n    def test_it(self):\n        pass\n",
                                   "tests/test_x.py::TestB::test_it"),
    "an_alias_made_inside_a_function": ("import pytest\n\n\ndef helper():\n    e2e = pytest.mark.e2e\n    return e2e\n\n\n@e2e\ndef test_it():\n    pass\n",
                                        "tests/test_x.py::test_it"),
    "a_pytestmark_with_another_marker": ("import pytest\n\npytestmark = pytest.mark.unit\n\n\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
    "the_alias_assigned_to_a_function": ("def e2e(f):\n    return f\n\n\n@e2e\ndef test_it():\n    pass\n", "tests/test_x.py::test_it"),
}


@pytest.mark.parametrize("name", sorted(ALIAS_IS_E2E))
def test_a_name_that_the_module_assigns_to_the_e2e_marker_makes_the_test_an_e2e(name):
    import ast
    source, test = ALIAS_IS_E2E[name]
    assert reg._is_e2e(ast.parse(source), test) is True, name


@pytest.mark.parametrize("name", sorted(ALIAS_IS_NOT_E2E))
def test_a_name_that_is_not_assigned_to_the_e2e_marker_does_not(name):
    import ast
    source, test = ALIAS_IS_NOT_E2E[name]
    assert reg._is_e2e(ast.parse(source), test) is False, name


def test_the_e2e_reading_is_one_definition_in_the_script():
    """One chain (`_is_e2e_marker`, `_marks_e2e`, `_e2e_aliases`, `_body_marks_e2e`, `_is_e2e`), read by `_structural_case`: no second copy of the reading."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.count("def _is_e2e_marker(") == 1 and text.count("def _is_e2e(") == 1 and text.count("def _e2e_aliases(") == 1
    assert text.count('node.attr == "e2e"') == 1, "the marker is recognised in one place"
    assert text.count("_is_e2e(tree, test)") == 1, "one caller: the structural case"


@pytest.mark.parametrize("name", ["test_a_real_site_is_attempted_in_a_file_of_its_own.py", "test_every_juggler_entry_is_exercised_by_an_e2e.py"])
def test_the_real_site_check_reads_the_e2e_marker_with_the_definition_of_the_script_and_has_no_second_reading(name):
    """tests/test_a_real_site_is_attempted_in_a_file_of_its_own.py read the marker with a copy of its own (`Assign` only, no called or annotated alias, no
    `pytestmark = <alias>`), and so did tests/test_every_juggler_entry_is_exercised_by_an_e2e.py (any `mark.e2e` anywhere in a decorator): each now calls
    `_e2e_aliases`, `_marks_e2e` and `_body_marks_e2e` of the script, and holds no `_is_e2e*` function and no comparison of an `.attr` with the marker."""
    import ast
    text = (ROOT / "tests" / name).read_text(encoding="utf-8")
    tree = ast.parse(text)
    assert not [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and (n.name.startswith(("_is_e2e", "_module_is_e2e", "_marks_e2e")))], \
        "a second reading of the e2e marker (a function of its own) in %s" % name
    comparisons = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Compare):
            operands = [n.left, *n.comparators]
            if any(isinstance(o, ast.Attribute) and o.attr == "attr" for o in operands) \
                    and any(isinstance(o, ast.Name) and o.id == "MARKER" or isinstance(o, ast.Constant) and o.value == "e2e" for o in operands):
                comparisons.append(n.lineno)
    assert comparisons == [], "%s compares an `.attr` with the marker itself (line %s): that is a second reading" % (name, comparisons)
    for fn in ("_e2e_aliases", "_marks_e2e", "_body_marks_e2e"):
        assert "regressions.%s(" % fn in text, "%s does not call %s of the script" % (name, fn)


def test_a_row_born_in_another_event_with_a_fix_that_is_no_commit_of_its_repository_is_red_before_its_pull_request_is_read(toy, tmp_path):
    """The check of a fix in another repository comes before the pull request that names the row: a merged pull request does not make a typo in the sha good."""
    repo, c = toy
    born = row("tests/test_toy.py::test_the_value_is_two", c["fix"], repo=OTHER_REPO, pr=REPO + "#7")
    fake = RunGh(commits=[])
    lines, problems = prove_with(repo, fake, [born], tmp_path, event_pr=REPO + "#8")
    assert lines == [] and len(problems) == 1 and "is not a commit that gh can read in %s" % OTHER_REPO in problems[0], (lines, problems)
    assert not [call for call in fake.calls if "/pulls/" in call[-1]], "the pull request is not read for a fix that does not exist"

