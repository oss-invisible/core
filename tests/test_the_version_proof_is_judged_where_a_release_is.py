"""The version of ci/wrapper-proof.json is judged where a release is, and nowhere else.

The defect. ci.yml's `wrapper-job-needed` asked, on EVERY pull request, push and merge group, that the wrapper commit ci/wrapper-proof.json names pins exactly
this tree's version, and that the series run it names ran this tree's seal. The file is written by step 4c of the release, from the release-plan of a green
run of the series, and a proof of a version exists only AFTER that version's seal. So from the day the seal of the next engine entered the line (b2d31a1,
76.90.0) until its release, the file was the previous release's (75.90.0: wrapper 7e263b35, run 50357700355) and every round of the line was red in this
job (run 50666951924 on the line, 50674269207 on a branch of it). The red also skipped everything after it: `wrapper-on-this-core` and
`wrapper-unit-on-this-core` need this job, so the wrapper was tried on the core in no round of the line.

The rule (`proof_scope` of scripts/wrapper_on_this_core.py, called by `proof-scope` from the two steps and from scripts/verify_series_run.sh with the
variables every step has, so the text of the step is the same on every path and no `if:` skips it): the version proof is judged on a tag or a manual
run, in a merge group, in a push to main and in a pull request whose head branch is `release/*`. Anywhere else the form of the file and the existence of
its commit are still checked, and the run says in one line where the version proof is judged. An event the function does not know is judged: red, never
skipped.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "wrapper_on_this_core.py"
VERIFY = ROOT / "scripts" / "verify_series_run.sh"
CI = ROOT / ".github" / "workflows" / "ci.yml"
LINE = "the version proof is judged in the release/* pull request, in the push to main, in the merge group and on the tag: ci/wrapper-proof.json is written by step 4c of the release"


def _load_script():
    spec = importlib.util.spec_from_file_location("wrapper_on_this_core_under_test_scope", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# (event, ref, ref_type, head_ref, strict)
CASES = [
    pytest.param("pull_request", "refs/pull/457/merge", "branch", "e77/persona-live", False, id="a-pull-request-from-a-branch-of-the-line"),
    pytest.param("pull_request", "refs/pull/1/merge", "branch", "fix/x", False, id="a-pull-request-from-another-branch"),
    pytest.param("pull_request", "refs/pull/1/merge", "branch", "release-notes", False, id="a-head-branch-that-only-starts-like-release"),
    pytest.param("push", "refs/heads/e77/persona-live", "branch", "", False, id="a-push-of-a-branch-that-is-not-main"),
    pytest.param("push", "refs/heads/main-old", "branch", "", False, id="a-push-of-a-branch-named-like-main"),
    pytest.param("pull_request", "refs/pull/9/merge", "branch", "release/77.x", True, id="a-release-pull-request"),
    pytest.param("push", "refs/heads/main", "branch", "", True, id="a-push-to-main"),
    pytest.param("merge_group", "refs/heads/gh-readonly-queue/main/pr-3", "branch", "", True, id="a-merge-group"),
    pytest.param("push", "refs/tags/v77.90.0", "tag", "", True, id="a-tag"),
    pytest.param("workflow_dispatch", "refs/heads/release/77.x", "branch", "", True, id="a-manual-run"),
    pytest.param("schedule", "refs/heads/main", "branch", "", True, id="an-event-it-does-not-know"),
    pytest.param("", "", "", "", True, id="no-event-at-all"),
]


@pytest.mark.parametrize("event, ref, ref_type, head_ref, strict", CASES)
def test_the_scope_of_the_version_proof(event, ref, ref_type, head_ref, strict):
    got, why = _load_script().proof_scope(event, ref, ref_type, head_ref)
    assert got is strict, why
    assert why
    if not strict:
        assert why == LINE


@pytest.mark.parametrize("seal_tag, strict", [
    pytest.param("firefox-77", False, id="the-line-is-ahead-of-the-seal"),
    pytest.param("firefox-78", True, id="the-seal-of-the-line-with-a-stale-proof"),
])
def test_a_release_line_is_judged_once_its_engine_is_sealed(seal_tag, strict):
    got, why = _load_script().proof_scope("pull_request", "refs/pull/527/merge", "branch", "r78/core-78",
                                          ("src/invisible_core/_version.py",), "release/78.x", seal_tag)
    assert got is strict, why
    assert strict or "firefox-78 is published" in why


@pytest.mark.parametrize("base_ref, seal_tag", [("main", "firefox-77"), ("release/77.x", "firefox-77"), ("release/78.x", None)])
def test_a_base_that_is_not_ahead_of_the_seal_is_judged(base_ref, seal_tag):
    got, why = _load_script().proof_scope("pull_request", "refs/pull/1/merge", "branch", "fix/x",
                                          ("ci/wrapper-proof.json",), base_ref, seal_tag)
    assert got is True, why


# ----------------------------------------------------------------------------- the steps, executed on a tree whose proof is the previous release's

def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@users.noreply.github.com"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def _bash() -> str:
    for candidate in (shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe"):
        if candidate and Path(candidate).exists():
            return candidate
    raise RuntimeError("no bash")


def _tree(tmp_path: Path) -> tuple[Path, str]:
    """A core whose seal is firefox-76 (76.90.0) and whose proof file names a wrapper that pins 75.90.0: the state of the line before the release."""
    core = tmp_path / "core"
    (core / "scripts").mkdir(parents=True)
    (core / "ci").mkdir()
    (core / "src" / "invisible_core").mkdir(parents=True)
    shutil.copy(SCRIPT, core / "scripts" / "wrapper_on_this_core.py")
    shutil.copy(VERIFY, core / "scripts" / "verify_series_run.sh")
    (core / "src" / "invisible_core" / "seal.json").write_text(json.dumps({"tag": "firefox-76", "series_commit": "a" * 40}), encoding="utf-8")
    (core / "src" / "invisible_core" / "_version.py").write_text('__version__ = "76.90.0"\n', encoding="utf-8")
    wrapper = core / "wrapper-proof"
    wrapper.mkdir()
    _git(wrapper, "init", "-q")
    (wrapper / "pyproject.toml").write_text('[project]\nname = "invisible_playwright"\nversion = "0.65.0"\ndependencies = [\n    "invisible_core==75.90.0",\n]\n',
                                            encoding="utf-8")
    _git(wrapper, "add", "pyproject.toml")
    _git(wrapper, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "wrapper")
    head = _git(wrapper, "rev-parse", "HEAD")
    (core / "ci" / "wrapper-proof.json").write_text(json.dumps({"wrapper_commit": head, "series_run": 50357700355}), encoding="utf-8")
    return core, head


def _ci_step(name: str) -> dict:
    spec = yaml.safe_load(CI.read_text(encoding="utf-8"))
    steps = spec["jobs"]["wrapper-job-needed"]["steps"]
    found = [s for s in steps if s.get("name") == name]
    assert len(found) == 1, f"`wrapper-job-needed` has {len(found)} steps named {name!r}"
    return found[0]


def _run(script: str, core: Path, event: str, ref: str, ref_type: str, head_ref: str) -> subprocess.CompletedProcess:
    py = Path(sys.executable).as_posix()
    script = re.sub(r"\bpython3? (?=scripts/)", f'"{py}" ', script)
    env = {**os.environ, "GITHUB_EVENT_NAME": event, "GITHUB_REF": ref, "GITHUB_REF_TYPE": ref_type, "GITHUB_HEAD_REF": head_ref,
           # the base of the fake pull request, never the one of the round that runs this test: a base ahead of the seal turns the proof off
           "GITHUB_BASE_REF": "",
           "PYTHON": py, "RUNNER_TEMP": (core / "_runner_temp").as_posix(), "GIT_CEILING_DIRECTORIES": core.parent.as_posix()}
    env.pop("GITHUB_STEP_SUMMARY", None)
    (core / "_runner_temp").mkdir(exist_ok=True)
    return subprocess.run([_bash(), "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=core, env=env, capture_output=True, text=True)


def _pull_request(core: Path, *changes: str) -> Path:
    """Makes ``core`` the checkout of a pull request into its own state: a merge commit whose first parent is the base, and whose other parent
    changes the files named (each gets a line more)."""
    _git(core, "init", "-q", "-b", "base")
    _git(core, "add", "scripts", "ci", "src")
    commit = ("-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m")
    _git(core, *commit, "base")
    _git(core, "checkout", "-q", "-b", "topic")
    for name in ("notes.txt", *changes):
        with open(core / name, "a", encoding="utf-8", newline="\n") as f:
            f.write("\n")
        _git(core, "add", name)
    _git(core, *commit, "topic")
    _git(core, "checkout", "-q", "base")
    _git(core, "-c", "commit.gpgsign=false", "merge", "-q", "--no-ff", "-m", "merge", "topic")
    return core


PIN_STEP = "the wrapper commit it names pins this core"
SERIES_STEP = "the series run it names ran that wrapper commit"


def test_outside_a_release_the_pin_of_the_previous_release_is_not_judged_and_the_run_says_where_it_is(tmp_path):
    core, _ = _tree(tmp_path)
    _pull_request(core)
    done = _run(_ci_step(PIN_STEP)["run"], core, "pull_request", "refs/pull/457/merge", "branch", "e77/persona-live")
    assert done.returncode == 0, done.stderr
    assert LINE in done.stderr


@pytest.mark.parametrize("changed", ["ci/wrapper-proof.json", "src/invisible_core/_version.py"])
def test_a_release_pull_request_under_any_branch_name_is_judged(tmp_path, changed):
    """core#526: a pull request from `r78/release-…` into the line changes the proof, and its version was not judged before the tag."""
    core, _ = _tree(tmp_path)
    _pull_request(core, changed)
    done = _run(_ci_step(PIN_STEP)["run"], core, "pull_request", "refs/pull/526/merge", "branch", "r78/release-77.92.0")
    assert done.returncode == 1, done.stdout + done.stderr
    assert LINE not in done.stderr
    assert "76.90.0" in done.stderr, done.stderr


@pytest.mark.parametrize("event, ref, ref_type, head_ref", [
    ("pull_request", "refs/pull/9/merge", "branch", "release/77.x"),
    ("push", "refs/heads/main", "branch", ""),
    ("merge_group", "refs/heads/gh-readonly-queue/main/pr-3", "branch", ""),
    ("schedule", "refs/heads/main", "branch", ""),
])
def test_where_a_release_is_judged_the_old_proof_is_still_red(tmp_path, event, ref, ref_type, head_ref):
    core, _ = _tree(tmp_path)
    done = _run(_ci_step(PIN_STEP)["run"], core, event, ref, ref_type, head_ref)
    assert done.returncode == 1, done.stdout + done.stderr
    assert LINE not in done.stderr
    assert "76.90.0" in done.stderr, done.stderr


def _broken_scope(core: Path, how: str) -> None:
    """Puts, in place of `proof-scope`, a command that dies or prints what is not an answer; every other command is the real script's."""
    real = core / "scripts" / "_real_wrapper_on_this_core.py"
    (core / "scripts" / "wrapper_on_this_core.py").replace(real)
    stub = ("import runpy, sys\n"
            "if sys.argv[1:2] == ['proof-scope']:\n"
            f"    {how}\n"
            f"runpy.run_path({real.as_posix()!r}, run_name='__main__')\n")
    (core / "scripts" / "wrapper_on_this_core.py").write_text(stub, encoding="utf-8")


BROKEN = [pytest.param("sys.exit(1)", id="dies"), pytest.param("sys.exit(0)", id="prints-nothing"), pytest.param("print('perhaps'); sys.exit(0)", id="prints-no-answer")]


@pytest.mark.parametrize("how", BROKEN)
def test_a_scope_that_dies_or_says_nothing_leaves_the_pin_judged_and_never_skips_it(tmp_path, how):
    core, _ = _tree(tmp_path)
    _broken_scope(core, how)
    done = _run(_ci_step(PIN_STEP)["run"], core, "pull_request", "refs/pull/457/merge", "branch", "e77/persona-live")
    assert done.returncode == 1 and "76.90.0" in done.stderr, done.stdout + done.stderr


@pytest.mark.parametrize("how", BROKEN)
def test_a_scope_that_dies_or_says_nothing_leaves_the_series_run_asked(tmp_path, how):
    core, _ = _tree(tmp_path)
    _broken_scope(core, how)
    done = _run("bash scripts/verify_series_run.sh", core, "pull_request", "refs/pull/457/merge", "branch", "e77/persona-live")
    assert done.returncode != 0, "the series step passed without having run"


def test_the_form_of_the_proof_file_is_judged_everywhere():
    """The form step has no scope: `read-wrapper-proof` runs on every event, before the checkout of the wrapper commit."""
    steps = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["wrapper-job-needed"]["steps"]
    form = next(s for s in steps if "read-wrapper-proof" in str(s.get("run", "")))
    assert "if" not in form and "proof-scope" not in str(form["run"])


def test_the_series_step_is_the_same_text_on_every_path_and_has_no_condition():
    step = _ci_step(SERIES_STEP)
    assert "if" not in step and step["run"].strip() == "bash scripts/verify_series_run.sh"
    assert "proof-scope" in VERIFY.read_text(encoding="utf-8")


def test_outside_a_release_the_series_run_of_the_previous_release_is_not_asked(tmp_path):
    core, _ = _tree(tmp_path)   # no `gh` is stood in: a run that asked the series' API would fail
    _pull_request(core)
    done = _run("bash scripts/verify_series_run.sh", core, "pull_request", "refs/pull/457/merge", "branch", "e77/persona-live")
    assert done.returncode == 0, done.stderr
    assert LINE in done.stderr


@pytest.mark.parametrize("event, ref, ref_type, head_ref", [
    ("pull_request", "refs/pull/9/merge", "branch", "release/77.x"),
    ("push", "refs/tags/v77.90.0", "tag", ""),
    ("merge_group", "refs/heads/gh-readonly-queue/main/pr-3", "branch", ""),
])
def test_where_a_release_is_judged_the_series_run_is_asked(tmp_path, event, ref, ref_type, head_ref):
    core, _ = _tree(tmp_path)
    done = _run("bash scripts/verify_series_run.sh", core, event, ref, ref_type, head_ref)
    assert done.returncode != 0, "the series run was not asked where a release is judged"
    assert LINE not in done.stderr
