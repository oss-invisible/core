"""A ledger pull request that records two versions proves both (no network, no browser, no index).

The line of a published engine comes to main with the records of the releases cut from it, so one pull request can add more than one version to
PUBLISHED.json. The install job refused it ("the job checks one release per ledger pull request"), and a pull request that added only one of them
could not be green either, because the job asks the ledger to have every version the index serves.

The steps of the job are read from user-install.yml and run here as GitHub runs a `shell: bash` step, in a repository whose two commits are the base
and the head of the pull request, with a `python` that answers for pytest and a `uv` that resolves everything.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = [pytest.mark.unit, pytest.mark.timeout(300)]

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "user-install.yml"

VERSION_STEP = "the version this ledger pull request records"
WAIT_STEP = "wait for the index to serve this version"
USER_PATH_STEP = "The user path, end to end"
REFUSE_STEP = "Refuse a run in which nothing actually ran"

#: The `python` of the steps: the two commits are already in the repository, pytest is the fake one, every other script is the real one.
PYTHON_OF_THE_STEPS = """
python() {
  case "$1" in
    scripts/ci_git_network.py) return 0 ;;
    -m) "$REAL_PYTHON" "$FAKE_PYTEST" "$@" ;;
    *) "$REAL_PYTHON" "$@" ;;
  esac
}
"""

#: Writes down the version each run is about. FAILING names a version whose tests fail, SKIPPED one whose tests are skipped.
FAKE_PYTEST = """
import os, sys
version = os.environ.get("INVCORE_E2E_VERSION", "")
with open(os.environ["RUNS_LOG"], "a", encoding="utf-8") as log:
    log.write(version + chr(10))
if version and version == os.environ.get("FAILING"):
    print("1 failed, 6 passed")
    sys.exit(1)
print("1 passed, 6 skipped" if version and version == os.environ.get("SKIPPED") else "7 passed")
"""

FAKE_UV = """
import os, sys
with open(os.environ["ASKED_LOG"], "a", encoding="utf-8") as log:
    log.write(sys.stdin.read().strip() + chr(10))
"""


def _bash() -> str:
    found = shutil.which("bash")
    git = shutil.which("git")
    if os.name == "nt" and git:  # System32's bash.exe is WSL: the one of Git for Windows is next to the git
        candidate = Path(git).resolve().parents[1] / "bin" / "bash.exe"
        if candidate.exists():
            return str(candidate)
    assert found, "bash is needed to run the steps of the workflows"
    return found


class TheJob:
    """One leg of the install job in a repository of its own: each step runs with what the steps before wrote to GITHUB_ENV."""

    def __init__(self, folder: Path):
        self.folder = folder
        steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["install"]["steps"]
        self.steps = {step.get("name"): step.get("run") for step in steps}
        (folder / "fake_pytest.py").write_text(FAKE_PYTEST, encoding="utf-8")
        (folder / "fake_uv.py").write_text(FAKE_UV, encoding="utf-8")
        (folder / "pyproject.toml").write_text('[project]\nname = "invisible-core"\ndynamic = ["version"]\n', encoding="utf-8")
        self.env = {name: value for name, value in os.environ.items() if not name.startswith(("GIT_", "INVCORE_", "INDEX_WAIT_"))}
        self.env.update(
            REAL_PYTHON=Path(sys.executable).as_posix(), FAKE_PYTEST=(folder / "fake_pytest.py").as_posix(),
            RUNS_LOG=(folder / "runs.log").as_posix(), ASKED_LOG=(folder / "asked.log").as_posix(),
            RUNNER_TEMP=folder.as_posix(), GITHUB_ENV=(folder / "github_env").as_posix(),
            GIT_CEILING_DIRECTORIES=folder.parent.as_posix(),
            INDEX_WAIT_UV=json.dumps([sys.executable, str(folder / "fake_uv.py")]), INDEX_WAIT_POLL="0")

    def pull_request(self, base: list, head: list) -> None:
        """Two commits with the ledger of the base and the ledger of the head, named as the event names them."""
        scripts = self.folder / "scripts"
        scripts.mkdir()
        shutil.copy(ROOT / "scripts" / "ci_ledger_added_versions.py", scripts)

        def git(*args):
            done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", "-c", "commit.gpgsign=false",
                                   "-c", "core.hooksPath=no-hooks", *args], cwd=self.folder, env=self.env, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
            return done.stdout.strip()

        git("init", "-q")
        for name, versions in (("BASE_SHA", base), ("HEAD_SHA", head)):
            ledger = {"comment": "x", "schema": 1, "released": [{"version": v} for v in versions]}
            (self.folder / "PUBLISHED.json").write_text(json.dumps(ledger), encoding="utf-8")
            git("add", "PUBLISHED.json")
            git("commit", "-q", "--allow-empty", "-m", name)
            self.env[name] = git("rev-parse", "HEAD")

    def run(self, name: str, **env) -> subprocess.CompletedProcess:
        done = subprocess.run([_bash(), "--noprofile", "--norc", "-eo", "pipefail", "-c", PYTHON_OF_THE_STEPS + self.steps[name]],
                              cwd=self.folder, env={**self.env, **env}, capture_output=True, text=True)
        written = self.folder / "github_env"
        if written.exists():
            self.env.update(line.split("=", 1) for line in written.read_text(encoding="utf-8").splitlines())
        return done

    def lines(self, name: str) -> list:
        log = self.folder / name
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _passed(done: subprocess.CompletedProcess) -> None:
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]


def _two_versions(tmp_path) -> TheJob:
    job = TheJob(tmp_path)
    job.pull_request(["9.9.0"], ["9.9.0", "9.9.1", "9.9.2"])
    _passed(job.run(VERSION_STEP))
    return job


def test_a_ledger_pull_request_with_two_versions_waits_for_and_runs_the_user_path_of_each(tmp_path):
    job = _two_versions(tmp_path)
    _passed(job.run(WAIT_STEP))
    _passed(job.run(USER_PATH_STEP))
    _passed(job.run(REFUSE_STEP))
    assert job.lines("asked.log") == ["invisible-core==9.9.1"] * 3 + ["invisible-core==9.9.2"] * 3
    assert job.lines("runs.log") == ["9.9.1", "9.9.2"]


def test_a_version_whose_user_path_fails_fails_the_step_and_the_next_one_still_runs(tmp_path):
    job = _two_versions(tmp_path)
    done = job.run(USER_PATH_STEP, FAILING="9.9.1")
    assert done.returncode != 0, done.stdout[-1500:] + done.stderr[-1500:]
    assert job.lines("runs.log") == ["9.9.1", "9.9.2"]


def test_a_version_whose_tests_were_skipped_is_refused(tmp_path):
    job = _two_versions(tmp_path)
    _passed(job.run(USER_PATH_STEP, SKIPPED="9.9.2"))
    done = job.run(REFUSE_STEP)
    assert done.returncode != 0 and "9.9.2" in done.stderr, done.stdout[-1500:] + done.stderr[-1500:]


@pytest.mark.parametrize("uploaded", ["", "9.9.7"], ids=["schedule-or-dispatch", "after-the-upload"])
def test_a_run_with_no_ledger_pull_request_runs_the_user_path_once(tmp_path, uploaded):
    job = TheJob(tmp_path)
    if uploaded:
        job.env["INVCORE_E2E_VERSION"] = uploaded
    _passed(job.run(USER_PATH_STEP))
    _passed(job.run(REFUSE_STEP))
    assert job.lines("runs.log") == [uploaded]


@pytest.mark.parametrize("source", ["git", "index", None], ids=["a-change", "a-release", "a-dispatch"])
def test_a_change_installs_the_wheel_of_its_checkout_and_a_release_what_the_readme_says(monkeypatch, tmp_path, source):
    import importlib.util
    import shlex

    spec = importlib.util.spec_from_file_location("user_install_e2e_for_the_source", ROOT / "tests" / "test_user_install_e2e.py")
    e2e = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(e2e)
    ran = []

    def build(cmd, **kwargs):
        ran.append([str(c) for c in cmd])
        out = Path(cmd[cmd.index("--out-dir") + 1])
        out.mkdir(parents=True)
        (out / "invisible_core-9.9.9-py3-none-any.whl").write_bytes(b"")

    monkeypatch.setattr(e2e, "_run", build)
    monkeypatch.delenv("INVCORE_E2E_VERSION", raising=False)
    monkeypatch.delenv("INVPW_E2E_SOURCE", raising=False)
    if source:
        monkeypatch.setenv("INVPW_E2E_SOURCE", source)
    lines = e2e.install_lines(tmp_path, "uv", {})
    added = [shlex.split(line) for line in lines if line.startswith("uv add")]
    if source == "git":
        assert ran == [["uv", "build", "--wheel", "--out-dir", str(tmp_path / "dist"), str(ROOT)]]
        assert added == [["uv", "add", (tmp_path / "dist" / "invisible_core-9.9.9-py3-none-any.whl").as_posix()]]
    else:
        assert ran == [] and lines == e2e.readme_install_lines()
