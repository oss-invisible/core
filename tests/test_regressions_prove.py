"""`ci_regressions.py prove` is how GitHub proves a new row of ci/regressions.json red on old (rule ci-14): the rows a branch adds against main are
run on the parent of their fix, with only the test from the head, and each must FAIL there. A row therefore carries no URL of a red run, and `check`
refuses one in a new row. The repository is a toy one built in tmp_path (a package `toy` in src/, a fix commit, then the commit that holds the tests);
the pytest that runs on the parent is the real one. No network: the "origin" of the shallow clone is a local path."""
from __future__ import annotations

import importlib.util
import json
import os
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


def test_a_test_that_errors_at_import_on_the_parent_is_green(toy, capsys):
    repo, c = toy
    put(repo, "tests/test_double.py", "from toy import double\n\n\ndef test_double():\n    assert double(2) == 4\n")
    commit(repo, "a test of the function the fix added")
    code, out = run_prove(repo, capsys, [row("tests/test_double.py::test_double", c["fix"])])
    assert code == 0, out
    assert "errors at collection or import on the parent" in out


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


def test_an_id_that_is_not_a_pytest_id_cannot_be_proved_here_and_is_red(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("gtest:Suite.Name", c["fix"])])
    assert code == 1 and "a gtest id cannot be proved here" in lines_of(out)[0]


def test_an_id_the_file_does_not_hold_is_red(toy, capsys):
    repo, c = toy
    code, out = run_prove(repo, capsys, [row("tests/test_toy.py::test_nothing_of_this_name", c["fix"])])
    assert code == 1 and "did not run on the parent" in lines_of(out)[0]


def test_the_parents_code_is_what_the_test_imports_and_the_head_files_it_needs_come_along(toy, capsys):
    """A conftest.py and a helper of tests/ that only the head has are copied; `toy` is imported from the parent's src."""
    repo, c = toy
    put(repo, "tests/conftest.py", "\n".join(["import pytest", "", "", "@pytest.fixture", "def two():", "    return 2", ""]))
    put(repo, "tests/_helper.py", "WHERE = 'src/toy/__init__.py'\n")
    put(repo, "tests/test_uses_both.py",
        "import toy\nfrom _helper import WHERE\n\n\ndef test_both(two):\n    assert toy.__file__.replace(chr(92), '/').endswith(WHERE)\n    assert toy.VALUE == two\n")
    commit(repo, "a test with a fixture and a helper")
    code, out = run_prove(repo, capsys, [row("tests/test_uses_both.py::test_both", c["fix"])])
    assert code == 0, out
    assert "it fails on the parent" in out and "1 failed" in out, "it failed on the value, not on a missing fixture or helper (an error would say `error`)"


def test_a_file_that_the_test_does_not_import_is_not_copied(toy):
    repo, c = toy
    put(repo, "tests/conftest.py", "")
    put(repo, "tests/_unrelated.py", "")
    put(repo, "tests/test_other.py", "def test_o():\n    pass\n")
    commit(repo, "more files")
    got = reg._files_to_copy(Path(repo), "tests/test_toy.py")
    assert got == ["tests/conftest.py", "tests/test_toy.py"]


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
