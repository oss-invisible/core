"""The engine's repository is private. Its key is read only by code that somebody with write permission put in this repository.

A push, a run by hand, a round of the merge queue and a pull request from a branch of this repository are such code. A pull request from a fork
is not, and neither is anything started by ``pull_request_target`` or ``workflow_run``. A step a fork's pull request reaches says so with the
same condition everywhere (``TRUSTED``); where that leaves a check not run, the merge queue runs it before anything is merged into main, and
a branch with no queue is red. The logs of this repository are public, so what is read from the engine prints verdicts only.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
GITHUB = ROOT / ".github"
WORKFLOWS = GITHUB / "workflows"
SCRIPTS = ROOT / "scripts"
SECRET = "secrets.ENGINE_READ_APP_KEY"
ENGINE = "oss-invisible/engine"
PUBLIC = "oss-invisible/firefox_antidetect_patch"
ALLOWED = {"push", "workflow_dispatch", "merge_group", "pull_request", "workflow_call"}
TRUSTED = ("github.event_name == 'push' || github.event_name == 'workflow_dispatch' || github.event_name == 'merge_group' || "
           "(github.event_name == 'pull_request' && github.event.pull_request.head.repo.full_name == github.repository)")
SENTENCE = "this pull request comes from a fork and cannot read the engine"


def _flat(text) -> str:
    return re.sub(r"\s+", "", str(text))


def _load(path: Path) -> dict:
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    if True in spec:  # PyYAML reads the key `on` as True
        spec["on"] = spec.pop(True)
    return spec


def _events(on) -> set:
    return {on} if isinstance(on, str) else set(on)


FILES = {path.name: _load(path) for path in sorted(WORKFLOWS.glob("*.yml"))}
READERS = sorted(name for name, spec in FILES.items() if SECRET in (WORKFLOWS / name).read_text(encoding="utf-8"))


def _callers(name: str) -> list:
    return [other for other, spec in FILES.items()
            if any(str(job.get("uses", "")).endswith("/" + name) for job in spec["jobs"].values())]


def _started_by(name: str, seen=()) -> set:
    """The events that can start the jobs of a workflow: its own, and those of every workflow that calls it."""
    events = _events(FILES[name]["on"]) - {"workflow_call"}
    for caller in _callers(name):
        if caller not in seen:
            events |= _started_by(caller, (*seen, name))
    return events


def _trusted_condition(expression) -> bool:
    """The condition is TRUSTED itself, or TRUSTED in parentheses joined to the rest with `&&` alone."""
    text, rule = _flat(expression), _flat(TRUSTED)
    if text == rule:
        return True
    wrapped = "(%s)" % rule
    return wrapped in text and "||" not in text.replace(wrapped, "")


def _reads(value) -> bool:
    return SECRET in str(value)


def test_the_key_is_read_somewhere():
    assert {"ci.yml", "publish.yml", "wrapper-on-this-core.yml"} <= set(READERS), READERS


@pytest.mark.parametrize("name", READERS)
def test_only_an_event_of_trusted_code_starts_a_workflow_that_reads_the_key(name):
    events = _started_by(name)
    assert events and events <= ALLOWED, "%s reads the key of the engine and can be started by %s" % (name, sorted(events - ALLOWED))


@pytest.mark.parametrize("name", READERS)
def test_a_pull_request_from_a_fork_never_reads_the_key(name):
    reachable = "pull_request" in _started_by(name)
    for job_name, job in FILES[name]["jobs"].items():
        if "uses" in job:  # a call of another workflow of this repository: passing the secret on is not reading it, and the called one is judged above
            assert str(job["uses"]).startswith("./") or not _reads(job), "%s/%s hands the key to a workflow of another repository" % (name, job_name)
            continue
        assert not _reads({k: v for k, v in job.items() if k != "steps"}), "%s/%s reads the key for the whole job" % (name, job_name)
        for step in job.get("steps", []):
            if not _reads(step):
                continue
            where = "%s/%s/%s" % (name, job_name, step.get("name") or step.get("id"))
            assert step.get("uses") == "./.github/actions/engine-token", "%s reads the key itself: only .github/actions/engine-token does" % where
            assert not _reads({k: v for k, v in step.items() if k != "with"}), "%s reads the key outside `with`" % where
            assert [k for k, v in step["with"].items() if _reads(v)] == ["private-key"], "%s hands the key to another input" % where
            if not reachable:
                continue
            in_value = _flat(step["with"]["private-key"]) == _flat("${{ (%s) && %s || '' }}" % (TRUSTED, SECRET))
            assert in_value or _trusted_condition(step.get("if", "")) or _trusted_condition(job.get("if", "")), (
                "%s can be reached by a pull request and does not say %r" % (where, TRUSTED))


def test_the_token_is_made_in_one_place_and_the_key_is_never_printed():
    makers = [p for p in sorted(GITHUB.rglob("*.yml")) if "create-github-app-token" in p.read_text(encoding="utf-8")]
    assert makers == [GITHUB / "actions" / "engine-token" / "action.yml", WORKFLOWS / "publish.yml"], makers
    # publish.yml makes one other token, of another app, for the packages that pin the core: it reaches no engine
    others = [(job_name, step["with"]) for job_name, job in FILES["publish.yml"]["jobs"].items() for step in job.get("steps", [])
              if "create-github-app-token" in step.get("uses", "")]
    assert others == [("follow", {"client-id": "${{ vars.FOLLOW_CLIENT_ID }}", "private-key": "${{ secrets.FOLLOW_APP_KEY }}",
                                  "owner": "oss-invisible", "repositories": "playwright,selenium,puppeteer",
                                  "permission-actions": "write"})], others
    action = _load(makers[0])
    for step in action["runs"]["steps"]:
        assert "inputs.private-key" not in str(step.get("run", "")) and "inputs.private-key" not in str(step.get("env", {}).get("KEY", ""))
        for value in step.get("env", {}).values():
            assert _flat(value) != "${{inputs.private-key}}", "the key is put in the environment of a step"
    maker = action["runs"]["steps"][-1]
    assert maker["with"]["repositories"] == "engine" and maker["with"]["permission-contents"] == "read" and maker["with"]["permission-actions"] == "read"


def test_the_identity_check_cannot_read_the_key():
    text = (WORKFLOWS / "noreply-identity.yml").read_text(encoding="utf-8")
    assert "ENGINE_READ" not in text and "engine-token" not in text
    for name, spec in FILES.items():
        for job in spec["jobs"].values():
            if str(job.get("uses", "")).endswith("/noreply-identity.yml"):
                assert "secrets" not in job, "%s hands secrets to noreply-identity.yml" % name


def test_the_series_is_read_from_the_engine_and_the_public_repository_only_for_releases():
    for script in ("ci_engine_candidate.py", "wrapper_on_this_core.py"):
        found = re.findall(r'^SERIES_REPO = "([^"]+)"', (SCRIPTS / script).read_text(encoding="utf-8"), re.MULTILINE)
        assert found == [ENGINE], "%s reads the series from %s" % (script, found)
    assert "\nSERIES=%s\n" % ENGINE in (SCRIPTS / "verify_series_run.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
    forms = ("repos/%s/actions" % PUBLIC, "repository: %s" % PUBLIC, "githubusercontent.com/%s" % PUBLIC, "github.com/%s.git" % PUBLIC)
    for path in [*GITHUB.rglob("*.yml"), *SCRIPTS.rglob("*.sh"), *SCRIPTS.rglob("*.py")]:
        text = path.read_text(encoding="utf-8")
        for form in forms:
            assert form not in text, "%s reads the series from the public repository (%s)" % (path.relative_to(ROOT), form)


@pytest.mark.parametrize("name,job_name,step_name", [
    ("ci.yml", "branding-is-retail", "the engine's page-surface gate"),
    ("ci.yml", "branding-is-retail", "closed list of persona-file prefs"),
    ("publish.yml", "gate", "no known defect is open"),
    ("publish.yml", "gate", "a replay reports the known defects"),
])
def test_what_is_read_from_the_engine_prints_a_verdict_only(name, job_name, step_name):
    steps = [s for s in FILES[name]["jobs"][job_name]["steps"] if step_name in str(s.get("name", ""))]
    assert len(steps) == 1, "%s/%s has %d steps named like %r" % (name, job_name, len(steps), step_name)
    run = steps[0]["run"].replace("\\\n", " ")
    for line in run.splitlines():
        if re.search(r"\bpython3?\b.*(materialize|stock_parity|open_defects|-m pytest)", line):
            assert re.search(r">\s*[\"']?\S+.*2>&1", line), "%s/%s prints what the engine's code says: %s" % (name, job_name, line.strip())


def _bash() -> str:
    for candidate in (shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe"):
        if candidate and Path(candidate).exists() and "system32" not in candidate.lower():
            return candidate
    raise RuntimeError("no bash")


def _series_step(tmp_path: Path, **env) -> subprocess.CompletedProcess:
    """scripts/verify_series_run.sh where the version proof is judged, on a tree with no run to read: it can only pass by not asking."""
    (tmp_path / "scripts").mkdir()
    for script in ("verify_series_run.sh", "wrapper_on_this_core.py", "ci_git_network.py"):
        shutil.copy(SCRIPTS / script, tmp_path / "scripts" / script)
    base = {**os.environ, "GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/1/merge", "GITHUB_REF_TYPE": "branch",
            "GITHUB_HEAD_REF": "release/76.90.0", "GITHUB_BASE_REF": "", "GH_TOKEN": "", "PYTHON": Path(sys.executable).as_posix(),
            "RUNNER_TEMP": tmp_path.as_posix(), "GIT_CEILING_DIRECTORIES": tmp_path.parent.as_posix()}
    base.pop("GITHUB_STEP_SUMMARY", None)
    return subprocess.run([_bash(), "scripts/verify_series_run.sh"], cwd=tmp_path, env={**base, **env}, capture_output=True, text=True, timeout=120)


def test_a_fork_into_main_leaves_the_series_run_to_the_merge_queue_and_says_so(tmp_path):
    done = _series_step(tmp_path, FORK_PR="true", BASE_REF="main")
    assert done.returncode == 0 and "NOT CHECKED" in done.stdout and "merge queue" in done.stdout, done.stdout + done.stderr


def test_a_fork_into_a_branch_with_no_queue_is_red(tmp_path):
    done = _series_step(tmp_path, FORK_PR="true", BASE_REF="engine/firefox-80")
    assert done.returncode == 1 and SENTENCE in done.stdout, done.stdout + done.stderr


@pytest.mark.parametrize("trusted,base,status,output", [
    ("true", "", 0, "read=yes"), ("true", "engine/firefox-80", 0, "read=yes"), ("false", "main", 0, "read=no"), ("false", "engine/firefox-80", 1, "")])
def test_the_decider_says_once_whether_a_run_may_read_the_engine(tmp_path, trusted, base, status, output):
    job = FILES["ci.yml"]["jobs"]["wrapper-job-needed"]
    step = next(s for s in job["steps"] if s.get("id") == "engine")
    assert job["outputs"]["engine"] == "${{ steps.engine.outputs.read }}" and "if" not in step and "if" not in job
    assert _flat(step["env"]["TRUSTED"]) == _flat("${{ %s }}" % TRUSTED) and step["env"]["BASE_REF"] == "${{ github.base_ref }}"
    out = tmp_path / "out"
    out.write_text("", encoding="utf-8")
    env = {**os.environ, "TRUSTED": trusted, "BASE_REF": base, "GITHUB_OUTPUT": out.as_posix()}
    done = subprocess.run([_bash(), "-c", step["run"]], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == status and out.read_text(encoding="utf-8").strip() == output, done.stdout + done.stderr
    assert (SENTENCE in done.stdout) == (trusted == "false"), done.stdout


def test_the_gate_accepts_the_skip_of_a_fork_into_main_only():
    """`gate` names no event: it reads what the decider said, and the merge queue, a trusted event, requires the job to succeed."""
    job = FILES["ci.yml"]["jobs"]["gate"]
    step = next(s for s in job["steps"] if s.get("name") == "refuse unless every matrix job succeeded")
    assert step["env"]["ENGINE_READ"] == "${{ needs.wrapper-job-needed.outputs.engine }}"
    lines = [line.strip() for line in step["run"].splitlines() if line.strip() and not line.strip().startswith("#")]
    start = lines.index('if [ "$ENGINE_READ" = "no" ]; then')
    assert lines[start:start + 5] == [
        'if [ "$ENGINE_READ" = "no" ]; then',
        'test "${{ needs.branding-is-retail.result }}" = "skipped"',
        "else",
        'test "${{ needs.branding-is-retail.result }}" = "success"',
        "fi"], lines[start:start + 5]
    assert 'test "${{ needs.wrapper-job-needed.result }}" = "success"' in lines
    skips = next(s for s in job["steps"] if s.get("id") == "verdict")["with"]["declared-skips"].splitlines()
    named = [line for line in skips if "branding-is-retail" in line]
    assert named == ["${{ needs.wrapper-job-needed.outputs.engine == 'no' && needs.branding-is-retail.result == 'skipped' && 'branding-is-retail' || '' }}",
                     "${{ needs.wrapper-job-needed.outputs.reuse-core == 'true' && 'tests, default-selection-stays-inside, default-selection-stays-inside-windows, branding-is-retail, zone-names-are-the-ones-of-windows, user-install' || '' }}"]
    # trusted code, and a tree the merge queue has not judged already (test_ci_reuse_verdict.py): nothing else skips the job
    assert _flat(FILES["ci.yml"]["jobs"]["branding-is-retail"]["if"]) == _flat("(%s) && needs.wrapper-job-needed.outputs.reuse-core != 'true'" % TRUSTED)
    assert "merge_group" in _events(FILES["ci.yml"]["on"])
