"""A tag proves itself with the wrapper release that pins it, and is compared with what is already PUBLISHED.

publish.yml promotes the round of the line that ran the wrapper's tests on this core. Two errors made it red or blind on the day of a release, both found by
replaying the real data (not by reading):

  1. On a tag or a manual run the list of tests was compared with `origin/main`. A core release is cut from a release branch, not from main
     (v70.83.0 is v69.82.0 plus four commits that are not on main), so main is the wrong base. The base is what is already PUBLISHED: the
     highest release of the tagged tree's PUBLISHED.json below the version being released (core), and of the wrapper's PUBLISHED.json
     below the declared commit's own version (wrapper's judge).
  2. The proof ran the wrapper's MAIN. At tag time main pins the OLD core, so it is red by construction: wrapper cccef5da (pins
     invisible_core==69.82.0) on core 70.83.0 fails tests/test_persona_cover.py::test_the_stored_file_is_what_a_recompute_gives, while the release
     wrapper b39b7f65e128500175fbef36b718120956c5146b (pins 70.83.0) is green. ci/wrapper-proof.json names the wrapper commit a tag is proved with;
     the tag refuses a checkout that is not that commit or does not pin exactly this core, and ci.yml checks the same file on every pull request.

The pull-request and push-to-main paths are unchanged and held here too. The fixtures come from the real data (source commits in comments).
The step texts of the workflows are executed here, with bash, on small git repositories built for the case: no network, no tag of the real
repository needed.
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
WORKFLOWS = ROOT / ".github" / "workflows"
SCRIPT = ROOT / "scripts" / "wrapper_on_this_core.py"
SHA_NEW = "b39b7f65e128500175fbef36b718120956c5146b"   # wrapper release 0.60.0 (pins invisible_core==70.83.0): the first content of the proof file
# The series run of the first content: the build run of firefox-70 (oss-invisible/firefox_antidetect_patch release.yml, workflow_dispatch on
# 063dde5e829e465bd3fccb2857b399d130c6b7d4, concluded success), made before the rule, so it has no `release-plan` artifact (total_count 0).
SERIES_RUN = 45854283146
SERIES_COMMIT = "063dde5e829e465bd3fccb2857b399d130c6b7d4"
# The series run of firefox-71: the final candidate (release.yml, workflow_dispatch on latitude/release-71 at 6f09ecfb...), made before the rule too.
SERIES_RUN_71 = 46313359597
SERIES_COMMIT_71 = "6f09ecfbd218413d0bae815aab37cdc3a57fce8e"
PROOF = {"wrapper_commit": SHA_NEW, "series_run": SERIES_RUN}

# The `released` versions of PUBLISHED.json of the core at tag v70.83.0 (commit 8ebfd09 of oss-invisible/core), in file order.
CORE_RELEASED_AT_70_83_0 = """
18.0.0 18.1.0 18.2.0 18.3.0 18.4.0 18.5.0 18.6.0 18.7.0 18.8.0 18.9.0 18.10.0 18.11.0 18.12.0 18.13.0 18.14.0 19.14.0 20.14.0 20.15.0
20.16.0 21.16.0 22.16.0 23.16.0 24.16.0 25.16.0 26.16.0 26.17.0 27.17.0 27.18.0 27.19.0 29.19.0 30.19.0 30.20.0 30.21.0 30.22.0 30.23.0
31.23.0 32.23.0 33.23.0 33.24.0 34.24.0 34.25.0 34.26.0 34.27.0 34.28.0 34.29.0 34.30.0 34.31.0 34.32.0 35.32.0 36.32.0 36.33.0 37.33.0
38.33.0 38.34.0 39.34.0 39.35.0 40.35.0 41.35.0 41.36.0 41.37.0 41.38.0 41.39.0 42.39.0 43.39.0 44.39.0 45.39.0 46.39.0 47.39.0 47.40.0
47.41.0 48.41.0 48.42.0 48.43.0 49.44.0 49.45.0 49.46.0 50.47.0 50.48.0 51.48.0 52.48.0 53.48.0 54.48.0 54.49.0 55.50.0 55.51.0 56.51.0
56.52.0 56.53.0 57.53.0 57.54.0 58.55.0 58.56.0 59.57.0 59.58.0 59.59.0 59.60.0 60.61.0 61.62.0 62.63.0 62.64.0 62.65.0 63.66.0 63.67.0
63.68.0 64.69.0 64.70.0 64.71.0 64.72.0 64.73.0 65.74.0 66.75.0 66.76.0 67.77.0 67.78.0 67.79.0 68.80.0 68.81.0 69.82.0
""".split()

# The tail of the `released` versions of PUBLISHED.json of the wrapper at commit b39b7f65 (release 0.60.0; the whole list is 0.3.5 .. 0.59.0,
# with 0.50.1 and no 0.50.0, and "0.9.0" after "0.59.0" when sorted as text).
WRAPPER_RELEASED_AT_0_60_0 = ["0.8.3", "0.9.0", "0.10.0", "0.49.1", "0.50.1", "0.51.0", "0.52.1", "0.53.1", "0.54.0", "0.55.0", "0.56.0",
                              "0.57.0", "0.57.1", "0.58.0", "0.59.0"]

# [project] of oss-invisible/playwright, cut to what the checks read. cccef5da (version 0.59.1) pins the old core; b39b7f65 (0.60.0) the new one.
PYPROJECT_CCCEF5DA = '[project]\nname = "invisible_playwright"\nversion = "0.59.1"\ndependencies = [\n    "invisible_core==69.82.0",\n]\n'
PYPROJECT_B39B7F65 = '[project]\nname = "invisible_playwright"\nversion = "0.60.0"\ndependencies = [\n    "invisible_core==70.83.0",\n]\n'


def _load_script():
    spec = importlib.util.spec_from_file_location("wrapper_on_this_core_under_test_release", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_workflow(name: str) -> dict:
    spec = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    if True in spec and "on" not in spec:  # PyYAML reads the key `on` as True
        spec["on"] = spec.pop(True)
    return spec


def _step(workflow: str, job: str, name: str) -> dict:
    return next(s for s in _load_workflow(workflow)["jobs"][job]["steps"] if s.get("name") == name)


def _step_running(workflow: str, job: str, text: str) -> dict:
    return next(s for s in _load_workflow(workflow)["jobs"][job]["steps"] if text in str(s.get("run", "")))


def _published(versions) -> dict:
    return {"released": [{"version": v} for v in versions]}


def _run(argv, capsys=None):
    return _load_script().main(argv)


# ----------------------------------------------------------------------------- previous-release

def test_the_previous_release_of_70_83_0_is_69_82_0():
    mod = _load_script()
    assert mod.previous_release(_published(CORE_RELEASED_AT_70_83_0), "70.83.0") == "v69.82.0"


def test_the_previous_release_is_the_highest_below_and_the_version_itself_and_the_ones_above_do_not_count():
    mod = _load_script()
    both = _published(CORE_RELEASED_AT_70_83_0 + ["70.83.0", "71.84.0"])  # a ledger that already holds the release (a dispatch after it)
    assert mod.previous_release(both, "70.83.0") == "v69.82.0"
    assert mod.previous_release(both, "71.84.0") == "v70.83.0"


def test_the_previous_release_is_by_number_not_by_text():
    mod = _load_script()
    assert mod.previous_release(_published(WRAPPER_RELEASED_AT_0_60_0), "0.60.0") == "v0.59.0"
    assert mod.previous_release(_published(["0.9.0", "0.10.0"]), "0.11.0") == "v0.10.0"


@pytest.mark.parametrize("published, version", [
    (_published(["70.83.0", "71.84.0"]), "70.83.0"),   # nothing lower
    (_published([]), "70.83.0"),
    ({"released": "no"}, "70.83.0"),
    ({}, "70.83.0"),
    (_published(["69.82.0"]), "70.83"),                # not a version
    ({"released": [{"version": "69.82"}]}, "70.83.0"),  # an entry that cannot be read is not skipped
])
def test_no_previous_release_or_one_that_cannot_be_read_is_red(published, version):
    mod = _load_script()
    with pytest.raises(mod.ProofError):
        mod.previous_release(published, version)


def test_the_previous_release_subcommand_prints_the_tag_and_is_red_without_one(tmp_path, capsys):
    ledger = tmp_path / "PUBLISHED.json"
    ledger.write_text(json.dumps(_published(CORE_RELEASED_AT_70_83_0)), encoding="utf-8")
    assert _run(["previous-release", "--published", str(ledger), "--version", "70.83.0"]) == 0
    assert capsys.readouterr().out.strip() == "v69.82.0"
    assert _run(["previous-release", "--published", str(ledger), "--version", "18.0.0"]) == 1
    assert _run(["previous-release", "--published", str(tmp_path / "missing.json"), "--version", "70.83.0"]) == 1
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(PYPROJECT_B39B7F65, encoding="utf-8")
    ledger.write_text(json.dumps(_published(WRAPPER_RELEASED_AT_0_60_0)), encoding="utf-8")
    assert _run(["previous-release", "--published", str(ledger), "--pyproject", str(pyproject)]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == "v0.59.0"


def test_a_declared_commit_that_still_says_a_published_number_is_compared_with_that_release(tmp_path, capsys):
    """The proof of core 77.92.0 named a wrapper commit of main that still said 77.65.2, published: the release before it read as 77.65.0, whose list had
    no row of the newer suites."""
    ledger = tmp_path / "PUBLISHED.json"
    ledger.write_text(json.dumps(_published(WRAPPER_RELEASED_AT_0_60_0 + ["0.60.0"])), encoding="utf-8")
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(PYPROJECT_B39B7F65, encoding="utf-8")
    assert _run(["previous-release", "--published", str(ledger), "--pyproject", str(pyproject)]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == "v0.60.0"


def test_the_version_a_release_proves_is_the_tag_or_the_tree(tmp_path):
    mod = _load_script()
    assert mod.proof_version("push", "tag", "v70.83.0") == "70.83.0"
    for bad in ("70.83.0-rc1", "vX", "v70.83"):
        with pytest.raises(mod.ProofError):
            mod.proof_version("push", "tag", bad)
    with pytest.raises(mod.ProofError):  # a branch push has no version to prove
        mod.proof_version("push", "branch", "main")
    tree = tmp_path / "tree" / "src" / "invisible_core"
    tree.mkdir(parents=True)
    for name in ("_version.py", "seal.json"):
        shutil.copy(ROOT / "src" / "invisible_core" / name, tree / name)
    assert mod.proof_version("workflow_dispatch", "branch", "main", root=tmp_path / "tree") == mod.tree_version(ROOT)


# ----------------------------------------------------------------------------- the proof file

def _write_proof(path: Path, value) -> Path:
    path.write_text(json.dumps(value) if not isinstance(value, str) else value, encoding="utf-8")
    return path


def test_the_proof_file_of_this_tree_is_well_formed_and_names_the_wrapper_that_pins_this_core():
    """scripts/release_proof.py writes the file from the release plan of the run, and nothing else does: a second copy of its values in this
    test was a step by hand in every release. That the commit it names pins this core, and that its run proved that commit on the engine of
    the seal, is judged with the two in hand (`check-wrapper-proof` and `check-release-plan`) where a release is (`proof_scope`: a pull request
    from a `release/*` branch or one that changes the proof or the version, a push to main or a release line, the merge group).
    The tests below hold those steps."""
    mod = _load_script()
    path = ROOT / "ci" / "wrapper-proof.json"
    proof = mod.read_proof(path)
    assert sorted(proof) == ["series_run", "wrapper_commit"]
    assert mod.read_wrapper_proof(path) == proof["wrapper_commit"]


@pytest.mark.parametrize("content", [
    {**PROOF, "wrapper_commit": SHA_NEW[:7]},                     # a short sha
    {**PROOF, "wrapper_commit": SHA_NEW.upper()},                 # not lower case
    {**PROOF, "wrapper_commit": SHA_NEW + "0"},
    {**PROOF, "wrapper_commit": 42},
    {**PROOF, "wrapper_commit": "main"},
    {**PROOF, "wrapper_commit": SHA_NEW, "note": "extra key"},
    {"wrapper_commit": SHA_NEW},                          # no series_run
    {"series_run": SERIES_RUN},                           # no wrapper_commit
    {**PROOF, "series_run": "45854283146"},               # not an integer
    {**PROOF, "series_run": True},
    {**PROOF, "series_run": 0},
    {**PROOF, "series_run": -5},
    {**PROOF, "series_run": 1.5},
    {},
    [SHA_NEW],
    "{not json",
    "",
])
def test_a_malformed_proof_file_is_refused(tmp_path, content):
    mod = _load_script()
    path = _write_proof(tmp_path / "wrapper-proof.json", content)
    with pytest.raises(mod.ProofError):
        mod.read_wrapper_proof(path)
    assert _run(["read-wrapper-proof", "--file", str(path)]) == 1


def test_a_missing_proof_file_is_refused(tmp_path):
    mod = _load_script()
    with pytest.raises(mod.ProofError):
        mod.read_wrapper_proof(tmp_path / "nope.json")
    assert _run(["read-wrapper-proof", "--file", str(tmp_path / "nope.json")]) == 1


# ----------------------------------------------------------------------------- check-wrapper-proof

def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@users.noreply.github.com"}
    done = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def _wrapper_checkout(tmp_path: Path, pyproject: str) -> tuple[Path, str]:
    wrapper = tmp_path / "wrapper"
    wrapper.mkdir()
    _git(wrapper, "init", "-q")
    (wrapper / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    _git(wrapper, "add", "pyproject.toml")
    _git(wrapper, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "wrapper")
    return wrapper, _git(wrapper, "rev-parse", "HEAD")


def _check(tmp_path, pyproject, version, declare=None, proof=None):
    wrapper, head = _wrapper_checkout(tmp_path, pyproject)
    path = tmp_path / "wrapper-proof.json"
    if proof is None:
        _write_proof(path, {**PROOF, "wrapper_commit": declare or head})
    elif proof is not False:
        _write_proof(path, proof)
    return _run(["check-wrapper-proof", "--file", str(path), "--wrapper", str(wrapper), "--version", version])


def test_a_wrapper_that_pins_the_old_core_does_not_ship_with_this_core(tmp_path, capsys):
    """cccef5da (the wrapper main of the day, pin 69.82.0) on core 70.83.0: red by construction."""
    assert _check(tmp_path, PYPROJECT_CCCEF5DA, "70.83.0") == 1
    assert "does not ship with this core" in capsys.readouterr().err


def test_the_wrapper_release_that_pins_this_core_is_green(tmp_path, capsys):
    assert _check(tmp_path, PYPROJECT_B39B7F65, "70.83.0") == 0
    assert "ships with this core" in capsys.readouterr().out


@pytest.mark.parametrize("pin", ["invisible_core>=70.83.0", "invisible_core==70.83.0; python_version>='3.11'", "invisible_core==70.83.1",
                                 "invisible_core[x]==70.83.0", "invisible_core"])
def test_only_an_exact_pin_of_this_version_counts(tmp_path, pin):
    assert _check(tmp_path, PYPROJECT_B39B7F65.replace("invisible_core==70.83.0", pin), "70.83.0") == 1


def test_a_wrapper_that_pins_the_core_twice_or_not_at_all_is_red(tmp_path):
    twice = PYPROJECT_B39B7F65.replace('"invisible_core==70.83.0",', '"invisible_core==70.83.0", "invisible-core==70.83.0",')
    (tmp_path / "a").mkdir()
    assert _check(tmp_path / "a", twice, "70.83.0") == 1
    (tmp_path / "b").mkdir()
    assert _check(tmp_path / "b", PYPROJECT_B39B7F65.replace('"invisible_core==70.83.0",', ""), "70.83.0") == 1


def test_a_checkout_that_is_not_the_declared_commit_is_red(tmp_path, capsys):
    assert _check(tmp_path, PYPROJECT_B39B7F65, "70.83.0", declare=SHA_NEW) == 1   # the pin is right, the commit is not the declared one
    assert "not at the declared commit" in capsys.readouterr().err


def test_a_short_sha_and_a_missing_file_are_red_even_if_the_pin_is_right(tmp_path):
    assert _check(tmp_path, PYPROJECT_B39B7F65, "70.83.0", proof={**PROOF, "wrapper_commit": SHA_NEW[:7]}) == 1
    (tmp_path / "x").mkdir()
    assert _check(tmp_path / "x", PYPROJECT_B39B7F65, "70.83.0", proof=False) == 1


def test_a_checkout_with_no_pyproject_is_red(tmp_path):
    wrapper = tmp_path / "wrapper"
    wrapper.mkdir()
    _git(wrapper, "init", "-q")
    path = _write_proof(tmp_path / "wrapper-proof.json", {**PROOF, "wrapper_commit": SHA_NEW})
    assert _run(["check-wrapper-proof", "--file", str(path), "--wrapper", str(wrapper), "--version", "70.83.0"]) == 1


# ----------------------------------------------------------------------------- which wrapper a run checks out

@pytest.mark.parametrize("event, ref_type", [("push", "tag"), ("workflow_dispatch", "branch"), ("workflow_dispatch", None)])
def test_a_tag_and_a_manual_run_check_out_the_commit_of_the_proof_file(tmp_path, event, ref_type):
    mod = _load_script()
    path = _write_proof(tmp_path / "wrapper-proof.json", {**PROOF, "wrapper_commit": SHA_NEW})
    for body in (None, "wrapper-ref: feat/x\n"):  # a declaration in a body is not read on a release
        ref, why = mod.choose_wrapper_ref(event, body, ref_type=ref_type, proof_file=path)
        assert ref == SHA_NEW and "wrapper-proof.json" in why


@pytest.mark.parametrize("event, ref_type", [("push", "tag"), ("workflow_dispatch", "branch")])
def test_a_release_with_no_usable_proof_file_is_red_and_never_falls_back_to_main(tmp_path, event, ref_type):
    mod = _load_script()
    with pytest.raises(mod.WrapperRefError):
        mod.choose_wrapper_ref(event, None, ref_type=ref_type, proof_file=tmp_path / "missing.json")
    path = _write_proof(tmp_path / "wrapper-proof.json", {**PROOF, "wrapper_commit": "abc"})
    with pytest.raises(mod.WrapperRefError):
        mod.choose_wrapper_ref(event, None, ref_type=ref_type, proof_file=path)


def test_a_pull_request_a_push_to_main_and_a_merge_group_do_not_read_the_proof_file(tmp_path):
    mod = _load_script()
    missing = tmp_path / "missing.json"   # reading it would be an error: it is not read
    assert mod.choose_wrapper_ref("pull_request", None, ref_type="branch", proof_file=missing)[0] == "main"
    assert mod.choose_wrapper_ref("push", None, ref_type="branch", proof_file=missing)[0] == "main"
    assert mod.choose_wrapper_ref("merge_group", None, ref_type="branch", proof_file=missing)[0] == "main"
    found = mod.choose_wrapper_ref("pull_request", "wrapper-ref: feat/x\n", ls_remote=lambda b: f"{'a' * 40}\trefs/heads/{b}\n",
                                   ref_type="branch", proof_file=missing)
    assert found[0] == "feat/x"


def test_the_leg_sha_command_writes_the_declared_commit_as_the_output_of_a_tag(tmp_path, monkeypatch):
    path = _write_proof(tmp_path / "wrapper-proof.json", {**PROOF, "wrapper_commit": SHA_NEW})
    out = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    assert _run(["leg-sha", "--input", "wrapper-sha", "--given", "", "--event", "push", "--ref-type", "tag", "--proof-file", str(path)]) == 0
    assert out.read_text(encoding="utf-8").strip() == f"sha={SHA_NEW}"
    assert _run(["leg-sha", "--input", "wrapper-sha", "--given", "", "--event", "push", "--ref-type", "tag",
                 "--proof-file", str(tmp_path / "missing.json")]) == 1


@pytest.mark.parametrize("name", ["wrapper-on-this-core.yml", "wrapper-unit-on-this-core.yml"])
def test_both_wrapper_jobs_hand_the_ref_type_to_the_chooser_and_check_the_release_they_check_out(name):
    job = name.removesuffix(".yml")
    steps = _load_workflow(name)["jobs"][job]["steps"]
    chooser = next(s for s in steps if "wrapper_on_this_core.py leg-sha --input wrapper-sha" in str(s.get("run", "")))
    assert '--ref-type "$REF_TYPE"' in chooser["run"] and "github.ref_type" in str(chooser["env"]["REF_TYPE"]), (
        "the chooser is not told whether the event is a tag: a tag would check out main")
    check = next(s for s in steps if "check-wrapper-proof" in str(s.get("run", "")))
    run = check["run"]
    assert "--file ci/wrapper-proof.json" in run and "--wrapper wrapper" in run and '--version "$VERSION"' in run
    assert "proof-version" in run, "the version the wrapper must pin is not the tag's"
    cond = re.sub(r"\s+", "", str(check.get("if", "")))
    assert "github.event_name=='workflow_dispatch'" in cond and "github.ref_type=='tag'" in cond, "the check does not run on a tag and a dispatch"
    assert steps.index(chooser) < steps.index(check)
    wrapper = next(s for s in steps if (s.get("with") or {}).get("repository") == "oss-invisible/playwright")
    assert steps.index(wrapper) < steps.index(check), "the check runs before the wrapper is checked out"


# ----------------------------------------------------------------------------- the step texts, executed

def _bash() -> str:
    found = shutil.which("bash")
    git = shutil.which("git")
    if os.name == "nt" and git:  # System32's bash.exe is WSL: the one of Git for Windows is next to the git
        candidate = Path(git).resolve().parents[1] / "bin" / "bash.exe"
        if candidate.exists():
            return str(candidate)
    assert found, "bash is needed to run the steps of the workflows"
    return found


def _run_step(script: str, cwd: Path, env: dict) -> subprocess.CompletedProcess:
    py = Path(sys.executable).as_posix()
    script = re.sub(r"\bpython3? (?=(\.\./)?scripts/)", f'"{py}" ', script)
    script = re.sub(r'\bpython (?=("\$RUNNER_TEMP|-c ))', f'"{py}" ', script)   # the judge's own line
    full = {**os.environ, **env, "RUNNER_TEMP": (cwd / "_runner_temp").as_posix(), "GITHUB_ENV": (cwd / "_github_env").as_posix(),
            "GIT_CEILING_DIRECTORIES": cwd.parent.as_posix()}
    (cwd / "_runner_temp").mkdir(exist_ok=True)
    return subprocess.run([_bash(), "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=cwd, env=full, capture_output=True, text=True)


STUB = 'def computed_list(wrapper):\n    return {files!r}\n'
ONE = ["tests/test_x.py"]
MORE = ONE + ["tests/test_the_one_more.py"]


def _core_repo(tmp_path: Path, at_tag: list, at_main: list) -> Path:
    """A core checkout at a release branch: tag v69.82.0 holds a copy of the script that computes ``at_tag``, `origin/main` one that computes
    ``at_main``, HEAD is the real script and the real `released` list of v70.83.0; the wrapper tree has ONE file that stands on the Juggler client."""
    repo = tmp_path / "core"
    (repo / "scripts").mkdir(parents=True)
    _git(repo, "init", "-q")
    script = repo / "scripts" / "wrapper_on_this_core.py"
    script.write_text(STUB.format(files=at_tag), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "tag")
    _git(repo, "tag", "v69.82.0")
    script.write_text(STUB.format(files=at_main), encoding="utf-8")
    _git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-am", "main")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    shutil.copy(SCRIPT, script)
    shutil.copy(SCRIPT.with_name("ci_git_network.py"), (script).with_name("ci_git_network.py"))
    (repo / "PUBLISHED.json").write_text(json.dumps(_published(CORE_RELEASED_AT_70_83_0)), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "release branch")
    tests = repo / "wrapper" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_x.py").write_text("from invisible_core.juggler import something\n", encoding="utf-8")
    return repo


def _compare(repo: Path, **env) -> subprocess.CompletedProcess:
    run = _step("wrapper-on-this-core.yml", "wrapper-on-this-core", "the list of tests is not shorter than main's")["run"]
    return _run_step(run, repo, {"BEFORE": "0" * 40, "REF_NAME": "", **env})


TAG = {"EVENT": "push", "REF_TYPE": "tag", "REF_NAME": "v70.83.0"}
PULL_REQUEST = {"EVENT": "pull_request", "REF_TYPE": "branch", "REF_NAME": "12/merge"}


def test_on_a_tag_a_base_that_computes_one_file_more_is_red(tmp_path):
    done = _compare(_core_repo(tmp_path, at_tag=MORE, at_main=ONE), **TAG)
    assert done.returncode == 1 and "SHORTER" in done.stderr, done.stderr


def test_on_a_tag_an_equal_base_is_green(tmp_path):
    done = _compare(_core_repo(tmp_path, at_tag=ONE, at_main=ONE), **TAG)
    assert done.returncode == 0, done.stderr


def test_on_a_tag_main_is_not_the_base_the_previous_release_is(tmp_path):
    """A release branch is not main: what main computes (one more file) says nothing about a release cut from a branch main does not have."""
    done = _compare(_core_repo(tmp_path, at_tag=ONE, at_main=MORE), **TAG)
    assert done.returncode == 0, done.stderr
    done = _compare(_core_repo(tmp_path / "other", at_tag=MORE, at_main=ONE), **{**TAG, "REF_NAME": "v70.83.0"})
    assert done.returncode == 1


def test_on_a_manual_run_the_base_is_the_previous_release_of_the_tree_version(tmp_path):
    repo = _core_repo(tmp_path, at_tag=MORE, at_main=ONE)
    tree = repo / "src" / "invisible_core"
    tree.mkdir(parents=True)
    for name in ("_version.py", "seal.json"):
        shutil.copy(ROOT / "src" / "invisible_core" / name, tree / name)
    done = _compare(repo, EVENT="workflow_dispatch", REF_TYPE="branch", REF_NAME="main")
    assert done.returncode == 1 and "SHORTER" in done.stderr, done.stderr
    repo = _core_repo(tmp_path / "eq", at_tag=ONE, at_main=MORE)
    (repo / "src" / "invisible_core").mkdir(parents=True)
    for name in ("_version.py", "seal.json"):
        shutil.copy(ROOT / "src" / "invisible_core" / name, repo / "src" / "invisible_core" / name)
    assert _compare(repo, EVENT="workflow_dispatch", REF_TYPE="branch", REF_NAME="main").returncode == 0


def test_a_tag_with_no_published_release_below_it_is_red(tmp_path):
    repo = _core_repo(tmp_path, at_tag=ONE, at_main=ONE)
    done = _compare(repo, **{**TAG, "REF_NAME": "v18.0.0"})
    assert done.returncode == 1 and "no release below" in done.stderr, done.stderr


def test_a_tag_whose_previous_release_cannot_be_read_is_red(tmp_path):
    repo = _core_repo(tmp_path, at_tag=ONE, at_main=ONE)
    _git(repo, "tag", "-d", "v69.82.0")   # no tag, and no origin to fetch it from
    done = _compare(repo, **TAG)
    assert done.returncode != 0 and "origin" in done.stderr, done.stderr   # the fetch of the tag fails, and the step with it


def test_a_pull_request_still_compares_with_main_and_a_push_with_the_commit_before(tmp_path):
    done = _compare(_core_repo(tmp_path / "a", at_tag=ONE, at_main=MORE), **PULL_REQUEST)
    assert done.returncode == 1 and "SHORTER" in done.stderr, done.stderr
    done = _compare(_core_repo(tmp_path / "b", at_tag=MORE, at_main=ONE), **PULL_REQUEST)
    assert done.returncode == 0, done.stderr   # the tag's script is not read on a pull request
    repo = _core_repo(tmp_path / "c", at_tag=ONE, at_main=ONE)
    before = _git(repo, "rev-parse", "v69.82.0")   # the commit before, whose script computes ONE
    assert _compare(repo, EVENT="push", REF_TYPE="branch", REF_NAME="main", BEFORE=before).returncode == 0
    assert _compare(_core_repo(tmp_path / "d", at_tag=MORE, at_main=MORE), EVENT="push", REF_TYPE="branch", REF_NAME="main",
                    BEFORE=_git(tmp_path / "d" / "core", "rev-parse", "origin/main")).returncode == 1


def test_a_push_of_a_branch_but_main_compares_with_origin_main_and_never_with_the_commit_before(tmp_path):
    """The commit before the first push of a branch is zeros, and after a force-push it is one no ref reaches: it cannot be the base there."""
    branch = {"EVENT": "push", "REF_TYPE": "branch", "REF_NAME": "feature"}
    # a new branch (zeros): the base is main's script, which computes ONE as the tree does
    done = _compare(_core_repo(tmp_path / "a", at_tag=ONE, at_main=ONE), BEFORE="0" * 40, **branch)
    assert done.returncode == 0, done.stderr
    # the commit before would say MORE (red as SHORTER); main says ONE, and main is the base
    repo = _core_repo(tmp_path / "b", at_tag=MORE, at_main=ONE)
    assert _compare(repo, BEFORE=_git(repo, "rev-parse", "v69.82.0"), **branch).returncode == 0
    # and main's list being longer than the tree's is red on a branch, as on a pull request
    done = _compare(_core_repo(tmp_path / "c", at_tag=ONE, at_main=MORE), BEFORE="0" * 40, **branch)
    assert done.returncode == 1 and "SHORTER" in done.stderr, done.stderr


def test_an_unknown_event_stays_red(tmp_path):
    done = _compare(_core_repo(tmp_path, at_tag=ONE, at_main=ONE), EVENT="schedule", REF_TYPE="branch", REF_NAME="main")
    assert done.returncode == 1 and "not known" in done.stderr


# ----------------------------------------------------------------------------- the judge of the wrapper's unit suite

# A stand-in for the wrapper's ci_verdict.py `judge`: it records what the step handed it (its arguments, and the folder of fragments next to the list
# it was given) in $RUNNER_TEMP/judge-seen.json. The NEW one has the text of the option a judge of the fragments has (`--main-has-no-fragments`, added by
# oss-invisible/playwright 29a93aae, branch ci/required-suites-fragments), which is all the step looks for; the OLD one is a judge with no fragments.
_STUB_JUDGE = """import json, os, pathlib, sys
argv = sys.argv[2:]
folder = pathlib.Path(argv[argv.index("--main-required") + 1]).with_name("required-suites.d")
seen = {"argv": argv, "files": sorted(p.name for p in folder.iterdir()) if folder.is_dir() else None,
        "consumed": (folder / "consumed.json").read_text(encoding="utf-8") if (folder / "consumed.json").exists() else None}
pathlib.Path(os.environ["RUNNER_TEMP"], "judge-seen.json").write_text(json.dumps(seen), encoding="utf-8")
"""
_NEW_JUDGE = "# judge of main, a judge with fragments: --main-has-no-fragments\n" + _STUB_JUDGE
_OLD_JUDGE = "# judge of main, from before the fragments\n" + _STUB_JUDGE


def _judge_files(where: Path, who: str, judge: str | None = None, folder: bool = False) -> None:
    (where / "scripts").mkdir(exist_ok=True)
    (where / "ci").mkdir(exist_ok=True)
    (where / "scripts" / "ci_verdict.py").write_text(judge or f"# judge of {who}\n", encoding="utf-8")
    if folder:
        (where / "ci" / "required-suites.d").mkdir(exist_ok=True)
        (where / "ci" / "required-suites.d" / "consumed.json").write_text(f'{{"folder": "{who}"}}\n', encoding="utf-8")
        (where / "ci" / "required-suites.d" / f"{who.replace(' ', '-')}.json").write_text('{"wrapper.unit.all.linux": 2}\n', encoding="utf-8")
    (where / "ci" / "required-suites.json").write_text(f'{{"list": "{who}"}}\n', encoding="utf-8")
    (where / "ci" / "retired-tests.json").write_text(f'{{"retired": "{who}"}}\n', encoding="utf-8")


def _wrapper_with_origin(tmp_path: Path, version: str, released: list, judge: str | None = None, release_folder: bool = False,
                         main_folder: bool = False) -> Path:
    """A wrapper checkout (one commit, as `actions/checkout` leaves it) whose origin has main and the tag v<previous>."""
    origin = tmp_path / "origin"
    origin.mkdir(parents=True)
    _git(origin, "init", "-q", "-b", "main")
    _judge_files(origin, "the release", judge, release_folder)   # what every released tag holds
    _git(origin, "add", "-A")
    _git(origin, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "release")
    for v in released:
        _git(origin, "tag", f"v{v}")
    shutil.rmtree(origin / "ci" / "required-suites.d", ignore_errors=True)
    _judge_files(origin, "main", judge, main_folder)   # main, and the declared commit on it, have moved on
    (origin / "pyproject.toml").write_text(f'[project]\nname = "invisible_playwright"\nversion = "{version}"\n', encoding="utf-8")
    (origin / "PUBLISHED.json").write_text(json.dumps(_published(released)), encoding="utf-8")
    _git(origin, "add", "-A")
    _git(origin, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "the declared commit")
    top = tmp_path / "core"
    (top / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, top / "scripts" / "wrapper_on_this_core.py")
    shutil.copy(SCRIPT.with_name("ci_git_network.py"), (top / "scripts" / "wrapper_on_this_core.py").with_name("ci_git_network.py"))
    wrapper = top / "wrapper"
    _git(top, "init", "-q")
    _git(top, "clone", "-q", "--no-tags", origin.as_posix(), "wrapper")
    return wrapper


def _handed(tmp_path: Path, env: dict) -> dict:
    """What the caller hands the leg of the unit suite outside a release (`wrapper-main-sha`, as MAIN_GIVEN): the commit of the wrapper's main,
    here the main of the stand-in origin. On a release nothing is handed: the leg fetches main by name."""
    if env.get("EVENT") == "workflow_dispatch" or env.get("REF_TYPE") == "tag":
        return env
    return {"MAIN_GIVEN": _git(tmp_path / "origin", "rev-parse", "main"), **env}


def _pins(github_env: str) -> dict:
    """The lines the chooser step appends to $GITHUB_ENV, as the runner hands them to the next steps."""
    return dict(line.split("=", 1) for line in github_env.splitlines())


def _judge_ref(tmp_path: Path, version: str, released: list, **env) -> tuple[subprocess.CompletedProcess, str]:
    wrapper = _wrapper_with_origin(tmp_path, version, released)
    run = _step_running("wrapper-unit-on-this-core.yml", "wrapper-unit-on-this-core", "previous-release")["run"]
    done = _run_step(run, wrapper, _handed(tmp_path, env))
    github_env = wrapper / "_github_env"
    return done, (github_env.read_text(encoding="utf-8") if github_env.exists() else "")


def test_the_judge_of_the_unit_suite_on_a_tag_is_the_previous_release_of_the_wrapper(tmp_path):
    done, written = _judge_ref(tmp_path, "0.60.0", WRAPPER_RELEASED_AT_0_60_0, EVENT="push", REF_TYPE="tag")
    assert done.returncode == 0, done.stderr
    main = _git(tmp_path / "origin", "rev-parse", "main")
    assert _pins(written) == {"JUDGE_REF": "refs/tags/v0.59.0", "MAIN_PIN": main}
    done, written = _judge_ref(tmp_path / "d", "0.60.0", WRAPPER_RELEASED_AT_0_60_0, EVENT="workflow_dispatch", REF_TYPE="branch")
    main = _git(tmp_path / "d" / "origin", "rev-parse", "main")
    assert done.returncode == 0 and _pins(written) == {"JUDGE_REF": "refs/tags/v0.59.0", "MAIN_PIN": main}, done.stderr


def test_the_judge_of_the_unit_suite_on_a_pull_request_and_a_push_is_still_the_wrapper_main(tmp_path):
    for n, (event, ref_type) in enumerate([("pull_request", "branch"), ("push", "branch"), ("merge_group", "branch")]):
        done, written = _judge_ref(tmp_path / str(n), "0.60.0", WRAPPER_RELEASED_AT_0_60_0, EVENT=event, REF_TYPE=ref_type)
        assert done.returncode == 0, done.stderr
        main = _git(tmp_path / str(n) / "origin", "rev-parse", "main")
        assert _pins(written) == {"JUDGE_REF": main, "MAIN_PIN": main}


def test_a_wrapper_with_no_release_below_it_has_no_judge_and_is_red(tmp_path):
    done, written = _judge_ref(tmp_path, "0.3.5", WRAPPER_RELEASED_AT_0_60_0, EVENT="push", REF_TYPE="tag")
    assert done.returncode == 1 and "JUDGE_REF" not in written


def _read_for_the_judge(tmp_path: Path, wrapper: Path | None = None, during_the_suite=None, **env) -> dict:
    """Run the judge step up to the line that runs the judge, and say what it read: the judge script, the list, retired-tests."""
    wrapper = wrapper or _wrapper_with_origin(tmp_path, "0.60.0", WRAPPER_RELEASED_AT_0_60_0)
    chooser = _step_running("wrapper-unit-on-this-core.yml", "wrapper-unit-on-this-core", "previous-release")["run"]
    judge = _step_running("wrapper-unit-on-this-core.yml", "wrapper-unit-on-this-core", 'ci_verdict.py" judge')["run"]
    done = _run_step(chooser, wrapper, _handed(tmp_path, env))
    assert done.returncode == 0, done.stderr
    pins = _pins((wrapper / "_github_env").read_text(encoding="utf-8"))
    if during_the_suite:
        during_the_suite(wrapper)   # between the two steps the workflow runs the wrapper's suite, inside this checkout
    lines = [line for line in judge.splitlines() if 'ci_verdict.py" judge' not in line]   # everything but the run of the judge itself
    done = _run_step("\n".join(lines), wrapper, {**env, **pins})
    assert done.returncode == 0, done.stderr
    main = wrapper / "_runner_temp" / "main"
    return {name: (main / name).read_text(encoding="utf-8").strip() for name in ("ci_verdict.py", "required-suites.json", "retired-tests.json")}


def test_on_a_tag_the_judge_is_mains_and_the_list_is_the_previous_releases(tmp_path):
    """Every judge is read from main (a release must meet the newer rules too); only the list a release is compared with is the previous one."""
    for n, env in enumerate(({"EVENT": "push", "REF_TYPE": "tag"}, {"EVENT": "workflow_dispatch", "REF_TYPE": "branch"})):
        read = _read_for_the_judge(tmp_path / str(n), **env)
        assert read == {"ci_verdict.py": "# judge of main", "required-suites.json": '{"list": "the release"}',
                        "retired-tests.json": '{"retired": "main"}'}, read


def test_on_a_tag_the_retired_tests_are_mains_so_a_test_retired_after_the_previous_release_is_excused(tmp_path):
    """The retired tests are main's on a release too. A test that main retired after the previous release is in main's retired list only: read
    from the previous release, the floor it lowered is red on the tag although main excuses it (the proof of 71.84.0 against 0.60.0 was red on
    exactly the five entries main wrote after 0.60.0). Main's entries count only while the compared floor is still their `from_min_tests`."""
    for n, env in enumerate(({"EVENT": "push", "REF_TYPE": "tag"}, {"EVENT": "workflow_dispatch", "REF_TYPE": "branch"})):
        read = _read_for_the_judge(tmp_path / str(n), **env)
        assert read["retired-tests.json"] == '{"retired": "main"}', (
            "on a release the retired tests were read from %s, not from main" % read["retired-tests.json"])
        assert read["required-suites.json"] == '{"list": "the release"}', read


def test_on_a_pull_request_and_a_push_the_judge_and_the_list_both_come_from_main(tmp_path):
    for n, event in enumerate(("pull_request", "push", "merge_group")):
        read = _read_for_the_judge(tmp_path / str(n), EVENT=event, REF_TYPE="branch")
        assert read == {"ci_verdict.py": "# judge of main", "required-suites.json": '{"list": "main"}',
                        "retired-tests.json": '{"retired": "main"}'}, read


def test_outside_a_release_the_judge_reads_the_main_it_was_handed_even_if_main_moved(tmp_path):
    """`wrapper-job-needed` resolves the commit of the wrapper's main once, with the commit under test, and hands it to the leg (`wrapper-main-sha`):
    the leg fetches THAT commit. A main that moved in the middle of the run (here: the judge and the list changed after the commit was handed) is not read."""
    for n, event in enumerate(("pull_request", "push", "merge_group")):
        where = tmp_path / str(n)
        wrapper = _wrapper_with_origin(where, "0.60.0", WRAPPER_RELEASED_AT_0_60_0)
        origin = where / "origin"
        handed = _git(origin, "rev-parse", "main")
        (origin / "scripts" / "ci_verdict.py").write_text("# judge of main, after it moved\n", encoding="utf-8")
        (origin / "ci" / "required-suites.json").write_text('{"list": "main, after it moved"}\n', encoding="utf-8")
        _git(origin, "-c", "commit.gpgsign=false", "commit", "-q", "-am", "main moved")
        assert _git(origin, "rev-parse", "main") != handed
        read = _read_for_the_judge(where, wrapper, EVENT=event, REF_TYPE="branch", MAIN_GIVEN=handed)
        assert read == {"ci_verdict.py": "# judge of main", "required-suites.json": '{"list": "main"}',
                        "retired-tests.json": '{"retired": "main"}'}, (event, read)


@pytest.mark.parametrize("env", [
    {"EVENT": "pull_request", "REF_TYPE": "branch"}, {"EVENT": "push", "REF_TYPE": "branch"}, {"EVENT": "push", "REF_TYPE": "tag"}])
def test_a_main_fetched_while_the_suite_runs_is_not_the_one_the_judge_reads(tmp_path, env):
    """The judge step runs minutes after the chooser, in the checkout the suite ran in: a fetch there moves origin/main to a main that has
    merged more since (job 157501500053: two floors raised during the suite, red with 0 failed tests). The judge reads the main of the start."""
    wrapper = _wrapper_with_origin(tmp_path, "0.60.0", WRAPPER_RELEASED_AT_0_60_0)

    def main_moves_and_is_fetched(checkout):
        origin = tmp_path / "origin"
        (origin / "scripts" / "ci_verdict.py").write_text("# judge of main, after it moved\n", encoding="utf-8")
        (origin / "ci" / "required-suites.json").write_text('{"list": "main, after it moved"}\n', encoding="utf-8")
        (origin / "ci" / "retired-tests.json").write_text('{"retired": "main, after it moved"}\n', encoding="utf-8")
        _git(origin, "-c", "commit.gpgsign=false", "commit", "-q", "-am", "main moved")
        _git(checkout, "fetch", "-q", "--no-tags", "origin", "+main:refs/remotes/origin/main")

    read = _read_for_the_judge(tmp_path, wrapper, main_moves_and_is_fetched, **env)
    released = env["REF_TYPE"] == "tag"
    assert read == {"ci_verdict.py": "# judge of main", "retired-tests.json": '{"retired": "main"}',
                    "required-suites.json": '{"list": "the release"}' if released else '{"list": "main"}'}, read


@pytest.mark.parametrize("event", ["pull_request", "push", "merge_group"])
@pytest.mark.parametrize("handed", ["", "main", "1" * 39])
def test_outside_a_release_a_judge_with_no_main_handed_is_red(tmp_path, event, handed):
    """Nothing is fetched by name outside a release: an input that is empty or is not 40 lower-case hex is red, never `main`."""
    done, written = _judge_ref(tmp_path, "0.60.0", WRAPPER_RELEASED_AT_0_60_0, EVENT=event, REF_TYPE="branch", MAIN_GIVEN=handed)
    assert done.returncode != 0 and "JUDGE_REF" not in written, (done.stdout, done.stderr)
    assert "wrapper-main-sha" in done.stderr and "never resolves a branch" in done.stderr, done.stderr


def _run_the_judge_step(tmp_path: Path, judge: str, release_folder: bool, main_folder: bool, **env) -> tuple[dict, Path]:
    """Both steps of the unit job, as written, with the judge replaced by a stand-in that records what it was given."""
    wrapper = _wrapper_with_origin(tmp_path, "0.60.0", WRAPPER_RELEASED_AT_0_60_0, judge, release_folder, main_folder)
    chooser = _step_running("wrapper-unit-on-this-core.yml", "wrapper-unit-on-this-core", "previous-release")["run"]
    step = _step_running("wrapper-unit-on-this-core.yml", "wrapper-unit-on-this-core", 'ci_verdict.py" judge')["run"]
    done = _run_step(chooser, wrapper, _handed(tmp_path, env))
    assert done.returncode == 0, done.stderr
    pins = _pins((wrapper / "_github_env").read_text(encoding="utf-8"))
    done = _run_step(step, wrapper, {**env, **pins, "SUITE_OS": "linux"})
    assert done.returncode == 0, done.stderr
    return json.loads((wrapper / "_runner_temp" / "judge-seen.json").read_text(encoding="utf-8")), wrapper


RELEASE_EVENT = {"EVENT": "push", "REF_TYPE": "tag"}
PULL_REQUEST_EVENT = {"EVENT": "pull_request", "REF_TYPE": "branch"}


@pytest.mark.parametrize("env, who", [(RELEASE_EVENT, "the-release"), (PULL_REQUEST_EVENT, "main")])
def test_a_ref_that_has_the_folder_of_fragments_has_it_copied_next_to_the_list_and_no_flag_is_passed(tmp_path, env, who):
    seen, wrapper = _run_the_judge_step(tmp_path, _NEW_JUDGE, release_folder=True, main_folder=True, **env)
    assert seen["files"] == ["consumed.json", f"{who}.json"], seen   # the folder of THE REF the list was read from, whole
    assert json.loads(seen["consumed"]) == {"folder": who.replace("-", " ")}
    assert "--main-has-no-fragments" not in seen["argv"], seen
    assert seen["argv"][seen["argv"].index("--main-required") + 1].endswith("main/required-suites.json")


@pytest.mark.parametrize("env", [RELEASE_EVENT, PULL_REQUEST_EVENT])
def test_a_ref_with_no_folder_and_a_judge_that_knows_the_flag_passes_it(tmp_path, env):
    seen, _ = _run_the_judge_step(tmp_path, _NEW_JUDGE, release_folder=False, main_folder=False, **env)
    assert seen["files"] is None and seen["argv"][-1] == "--main-has-no-fragments", seen


@pytest.mark.parametrize("env", [RELEASE_EVENT, PULL_REQUEST_EVENT])
def test_a_ref_with_no_folder_and_a_judge_from_before_the_fragments_passes_nothing(tmp_path, env):
    seen, _ = _run_the_judge_step(tmp_path, _OLD_JUDGE, release_folder=False, main_folder=False, **env)
    assert seen["files"] is None and "--main-has-no-fragments" not in seen["argv"], seen
    assert seen["argv"][-1].endswith("main/required-suites.json"), seen


def test_a_release_whose_tag_has_the_folder_while_main_has_not_reads_the_folder_of_the_tag(tmp_path):
    """The folder follows the ref the list is read from, not main: a tag newer than the fragments hands its own."""
    seen, _ = _run_the_judge_step(tmp_path, _NEW_JUDGE, release_folder=True, main_folder=False, **RELEASE_EVENT)
    assert seen["files"] == ["consumed.json", "the-release.json"] and "--main-has-no-fragments" not in seen["argv"], seen


def test_the_fragments_are_copied_by_a_step_that_is_red_when_the_archive_or_the_extract_fails():
    run = _step_running("wrapper-unit-on-this-core.yml", "wrapper-unit-on-this-core", 'ci_verdict.py" judge')["run"]
    assert 'git archive "$JUDGE_REF" ci/required-suites.d | (cd "$RUNNER_TEMP/fragments" && tar -x)' in run, (
        "tar is given no path: on Windows it cannot open D:\\a\\_temp as its directory, with or without --force-local")
    assert "|| true" not in run and "|| :" not in run, "a failed archive or extract would read as `no folder`"
    assert "set +e" not in run and "set +o pipefail" not in run


def test_the_unit_judge_script_is_always_mains_by_sha_and_the_list_ref_cannot_be_unset():
    steps = _load_workflow("wrapper-unit-on-this-core.yml")["jobs"]["wrapper-unit-on-this-core"]["steps"]
    run = next(s for s in steps if 'ci_verdict.py" judge' in str(s.get("run", "")))["run"]
    assert 'git show "$MAIN_PIN:scripts/ci_verdict.py"' in run and "JUDGE_REF:scripts" not in run, "the judge script is not main's"
    assert "origin/main" not in "".join(line for line in run.splitlines() if not line.lstrip().startswith("#")), (
        "the judge step reads main by name: the suite that ran before it can have moved it")
    assert re.search(r':\s*"\$\{MAIN_PIN:\?', run), "an unset MAIN_PIN would read the index instead of failing"
    assert re.search(r':\s*"\$\{JUDGE_REF:\?', run), "an unset JUDGE_REF would read the index (`git show :path`) instead of failing"
    assert '"$JUDGE_REF:ci/required-suites.json"' in run, "the list is not the one of the ref the judge compares with"
    assert 'git show "$MAIN_PIN:ci/retired-tests.json"' in run and "JUDGE_REF:ci/retired-tests.json" not in run, "the retired tests are not main's"
    chooser = next(s for s in steps if "previous-release" in str(s.get("run", "")))["run"]
    assert 'MAIN_PIN="$(git rev-parse --verify origin/main)"' in chooser, "main is not resolved to a sha before the suite runs"
    release, elsewhere = re.split(r"^[ \t]*else[ \t]*$", chooser, maxsplit=1, flags=re.MULTILINE)
    assert chooser.index("if [") < release.index("fetch --no-tags --depth=1 origin main:refs/remotes/origin/main"), (
        "on a release no job hands the leg the commit of main: origin/main is fetched by name, inside the branch of the release")
    assert "origin main:" not in elsewhere and 'fetch --no-tags --depth=1 origin "$MAIN:refs/remotes/origin/main"' in elsewhere, (
        "outside a release origin/main is the commit the caller handed (`wrapper-main-sha`), never main by name")
    assert 'leg-sha --input wrapper-main-sha --given "$MAIN_GIVEN"' in elsewhere
    assert elsewhere.index("leg-sha") < elsewhere.index("fetch")


# ----------------------------------------------------------------------------- ci.yml: the same checks on every pull request and push

def test_ci_checks_the_proof_file_on_every_pull_request_and_push_in_steps_of_an_existing_job():
    ci = _load_workflow("ci.yml")
    on = ci["on"]
    assert "pull_request" in on and "push" in on and "merge_group" in on
    job = ci["jobs"]["wrapper-job-needed"]
    steps = job["steps"]
    step = next((s for s in steps if "check-wrapper-proof" in str(s.get("run", ""))), None)
    assert step, "wrapper-job-needed has no step that checks ci/wrapper-proof.json"
    # The only step with an `if:` is the one that resolves the wrapper commit of the run, and only where the job is needed (it hands it to the legs).
    resolver = [s for s in steps if "wrapper_on_this_core.py wrapper-sha" in str(s.get("run", ""))]
    assert len(resolver) == 1 and re.sub(r"\s+", "", str(resolver[0].get("if"))) == "steps.decide.outputs.run=='true'"
    assert all("if" not in s for s in steps if s is not resolver[0]) and "if" not in job, "the check can be skipped on a pull request or a push"
    reader = next(s for s in steps if "read-wrapper-proof --file ci/wrapper-proof.json" in str(s.get("run", "")))
    assert re.search(r'echo "sha=\$SHA" >> "\$GITHUB_OUTPUT"', reader["run"]) and reader.get("id")
    assert re.search(r'check-wrapper-proof --file ci/wrapper-proof.json --wrapper wrapper-proof\s*\\?\s*--version "\$\(python3 scripts/wrapper_on_this_core\.py tree-version\)"', step["run"])
    assert "wrapper-job-needed" in ci["jobs"]["gate"]["needs"], "`gate` does not wait for the job that carries the check"
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] <= 5, "the check is not in a light job"
    others = [n for n, j in ci["jobs"].items() if n != "wrapper-job-needed" and "wrapper-proof.json" in str(j)]
    assert not others, f"the check is also in {others}: one place"
    assert "actions/checkout" in str(steps[0].get("uses", ""))
    decide = [s for s in steps if "wrapper_job_needed.py" in str(s.get("run", ""))][-1]
    assert decide is steps[-2] and steps[-1] is resolver[0], (
        "the decision of `wrapper-job-needed` is not followed by the step that resolves the wrapper commit, as the last two steps")


def test_the_wrapper_commit_is_fetched_with_the_jobs_token_by_a_checkout_at_the_declared_sha_and_never_anonymously():
    """Anonymous calls from the runners share 60 an hour per address: the step could go red for a reason outside our code."""
    job = _load_workflow("ci.yml")["jobs"]["wrapper-job-needed"]
    steps = job["steps"]
    for s in steps:
        run = str(s.get("run", ""))
        assert not re.search(r"git\b[^\n]*\bfetch\b[^\n]*https?://", run), f"an anonymous fetch in {s.get('name')!r}"
        assert "curl" not in run and "wget" not in run
    reader = next(s for s in steps if "read-wrapper-proof" in str(s.get("run", "")))
    checkout = next(s for s in steps if (s.get("with") or {}).get("repository") == "oss-invisible/playwright")
    assert checkout["uses"] == steps[0]["uses"], "the checkout is not the same pinned action the file already uses"
    assert re.fullmatch(r"actions/checkout@[0-9a-f]{40}", checkout["uses"])
    assert re.sub(r"\s+", "", checkout["with"]["ref"]) == "${{steps." + reader["id"] + ".outputs.sha}}", "the checkout is not at the declared sha"
    assert checkout["with"]["path"] == "wrapper-proof"
    assert re.sub(r"\s+", "", str(checkout["with"].get("token", "${{github.token}}"))) == "${{github.token}}"
    check = next(s for s in steps if "check-wrapper-proof" in str(s.get("run", "")))
    assert steps.index(reader) < steps.index(checkout) < steps.index(check)


# ----------------------------------------------------------------------------- the series run the proof file names

import io  # noqa: E402
import zipfile  # noqa: E402

REAL_SEAL = json.loads((ROOT / "src" / "invisible_core" / "seal.json").read_text(encoding="utf-8"))
# The seal of firefox-70, fixed here: the real seal of the tree is firefox-70 on core main and firefox-71 on the release branch, and these
# tests are about the 70 whichever tree runs them.
SEAL = {**REAL_SEAL, "tag": "firefox-70", "series_commit": SERIES_COMMIT}
SEAL_71 = {**REAL_SEAL, "tag": "firefox-71", "series_commit": SERIES_COMMIT_71}
OTHER_COMMIT = "a" * 40


def _plan(**over) -> dict:
    plan = {"run_id": 45900000001, "series_commit": SEAL["series_commit"], "wrapper_commit": SHA_NEW, "core_ref": "oss-invisible/core@ci/x",
            "kind": "candidate"}
    plan.update(over)
    return plan


def _zip_of(plan) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("release-plan.json", json.dumps(plan))
    return buffer.getvalue()


def _run_record(number=45900000001, conclusion="success", status="completed", head=SERIES_COMMIT,
                path=".github/workflows/release.yml", branch="latitude/final-nowf", run_attempt=1) -> dict:
    # the shape of GET /repos/oss-invisible/firefox_antidetect_patch/actions/runs/45854283146 (read 28/11) and of 46209485701 (head_branch
    # latitude/release-71): id, status, conclusion, head_sha, path, head_branch, event; name and display_title are "release" for every kind
    return {"id": number, "status": status, "conclusion": conclusion, "head_sha": head, "name": "release", "display_title": "release",
            "event": "workflow_dispatch", "path": path, "head_branch": branch, "run_attempt": run_attempt}


PUBLISHED_GATE = ".github/workflows/published-gate.yml"
ASSETS = {name: info["sha256"] for name, info in SEAL["assets"].items()}   # the archives the seal lists, with the sha256 it names


SEALED_NAMES = sorted(SEAL["assets"])


def _published_plan(**over) -> dict:
    """The plan of a run of published-gate.yml on main: a candidate's keys, `kind` published, the release it proved and the bytes of its assets."""
    return _plan(**{"kind": "published", "release_tag": SEAL["tag"], "assets": dict(ASSETS), **over})


def _gate_run(**over) -> dict:
    return {**_run_record(path=PUBLISHED_GATE, branch="main"), **over}


def test_a_run_with_no_plan_is_red_for_every_release():
    """No release is proved by a run without its plan: the 70 and the 71, whose runs had none, and this tree's seal alike."""
    mod = _load_script()
    assert not hasattr(mod, "MADE_BEFORE_THE_RULE") and not hasattr(mod, "stale_allowances")
    for seal, number, head in ((SEAL, SERIES_RUN, SERIES_COMMIT), (SEAL_71, SERIES_RUN_71, SERIES_COMMIT_71),
                               (REAL_SEAL, 45900000001, REAL_SEAL["series_commit"])):
        problems = mod.check_release_plan({"wrapper_commit": SHA_NEW, "series_run": number}, seal, _run_record(number, head=head), None)
        assert any("no `release-plan` artifact" in p for p in problems), (seal["tag"], problems)


def test_the_writer_writes_the_two_keys_from_a_candidate_plan(tmp_path, capsys):
    plan = tmp_path / "release-plan.json"
    plan.write_text(json.dumps(_plan()), encoding="utf-8")
    out = tmp_path / "wrapper-proof.json"
    seal = tmp_path / "seal.json"   # the seal of the plan's series commit, not this tree's (which moves with each release)
    seal.write_text(json.dumps(SEAL), encoding="utf-8")
    assert _run(["write-wrapper-proof", "--plan", str(plan), "--seal", str(seal), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    assert _load_script().read_proof(out) == {"wrapper_commit": SHA_NEW, "series_run": 45900000001}


@pytest.mark.parametrize("over, why", [
    ({"kind": "build"}, "not a candidate"),
    ({"kind": "release"}, "not a candidate"),
    ({"series_commit": OTHER_COMMIT}, "the plan of another series commit"),
    ({"wrapper_commit": "abc"}, "a short wrapper sha"),
    ({"run_id": "45900000001"}, "a run id that is not a number"),
    ({"core_ref": ""}, "no core ref"),
])
def test_the_writer_refuses_a_plan_that_is_not_a_candidates_or_not_for_this_seal(tmp_path, over, why):
    plan = tmp_path / "release-plan.json"
    plan.write_text(json.dumps(_plan(**over)), encoding="utf-8")
    out = tmp_path / "wrapper-proof.json"
    assert _run(["write-wrapper-proof", "--plan", str(plan), "--seal", str(ROOT / "src" / "invisible_core" / "seal.json"), "--out", str(out)]) == 1, why
    assert not out.exists(), "a refused plan left a proof file"


def test_the_writer_refuses_a_plan_with_a_missing_key_and_a_plan_that_is_not_json(tmp_path):
    seal = str(ROOT / "src" / "invisible_core" / "seal.json")
    out = tmp_path / "wrapper-proof.json"
    plan = tmp_path / "p.json"
    plan.write_text(json.dumps({k: v for k, v in _plan().items() if k != "wrapper_commit"}), encoding="utf-8")
    assert _run(["write-wrapper-proof", "--plan", str(plan), "--seal", seal, "--out", str(out)]) == 1
    plan.write_text("{nope", encoding="utf-8")
    assert _run(["write-wrapper-proof", "--plan", str(plan), "--seal", seal, "--out", str(out)]) == 1
    assert _run(["write-wrapper-proof", "--plan", str(tmp_path / "none.json"), "--seal", seal, "--out", str(out)]) == 1
    assert not out.exists()


def _check_plan(proof, run, plan=None, seal=SEAL, zipped=True):
    return _load_script().check_release_plan(proof, seal, run, _zip_of(plan) if (plan is not None and zipped) else None)


def test_a_plan_that_names_the_wrapper_commit_and_the_seal_of_a_successful_run_is_green():
    proof = {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    assert _check_plan(proof, _run_record(), _plan()) == []


@pytest.mark.parametrize("proof_over, run, plan_over, needle", [
    ({"wrapper_commit": "c" * 40}, _run_record(), {}, "proved wrapper"),                   # the file names another wrapper commit
    ({}, _run_record(conclusion="failure"), {}, "did not conclude success"),
    ({}, _run_record(conclusion=None, status="in_progress"), {}, "did not conclude success"),
    ({}, _run_record(conclusion="cancelled"), {}, "did not conclude success"),
    ({}, _run_record(number=7), {}, "not that of run"),                                    # the record is another run's
    ({}, _run_record(), {"series_commit": OTHER_COMMIT}, "is for series commit"),          # the plan was made for another seal
    ({}, _run_record(), {"run_id": 45900000002}, "the plan names run"),
])
def test_the_check_is_red_on_a_wrapper_commit_mismatch_a_run_that_did_not_succeed_or_a_plan_of_another_seal(proof_over, run, plan_over, needle):
    proof = {"wrapper_commit": SHA_NEW, "series_run": 45900000001, **proof_over}
    problems = _check_plan(proof, run, _plan(**plan_over))
    assert problems and any(needle in p for p in problems), problems


def test_the_check_is_red_on_a_plan_that_is_not_a_candidates_or_cannot_be_read():
    proof = {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    assert any("candidate" in p for p in _check_plan(proof, _run_record(), _plan(kind="build")))
    bad_zip = _load_script().check_release_plan(proof, SEAL, _run_record(), b"not a zip")
    assert bad_zip and "cannot be read" in bad_zip[0]
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("other.json", "{}")
    assert _load_script().check_release_plan(proof, SEAL, _run_record(), empty.getvalue())


def test_artifact_id_names_the_live_release_plan_and_two_are_red():
    mod = _load_script()
    assert mod.artifact_id({"total_count": 0, "artifacts": []}) == ""
    assert mod.artifact_id({"artifacts": [{"id": 9, "name": "release-plan", "expired": False}, {"id": 8, "name": "junit-py", "expired": False}]}) == "9"
    assert mod.artifact_id({"artifacts": [{"id": 9, "name": "release-plan", "expired": True}]}) == ""
    with pytest.raises(mod.ProofError):
        mod.artifact_id({"artifacts": [{"id": 1, "name": "release-plan"}, {"id": 2, "name": "release-plan"}]})
    with pytest.raises(mod.ProofError):
        mod.artifact_id({})


# the step of ci.yml, executed with a stand-in for `gh` that answers from files (no network)
_FAKE_GH = r"""gh() {
  [ "$1" = "api" ] || { echo "gh $*: not an api call" >&2; return 2; }
  case "$2" in
    repos/oss-invisible/engine/actions/runs/*/artifacts*) cat "$FAKE/artifacts.json" ;;
    repos/oss-invisible/engine/actions/artifacts/*/zip) cat "$FAKE/plan.zip" ;;
    repos/oss-invisible/engine/actions/runs/*) cat "$FAKE/run.json" ;;
    *) echo "gh: unexpected $2" >&2; return 1 ;;
  esac
}
"""


VERIFY_SERIES_RUN = ROOT / "scripts" / "verify_series_run.sh"


# The variables that `proof-scope` reads (scripts/wrapper_on_this_core.py), declared for every run of the step so that the test never takes the
# event of the runner it runs on (a pull request of a CI branch is `not-judged`, and the step then exits 0 without judging anything). The scope is
# one where the version proof IS judged: the release path (publish.yml) is a push of a release line; the pull request path (ci.yml) is a pull request from
# a `release/*` branch.
_JUDGED_SCOPE = {
    "publish.yml": {"GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/release/76.x", "GITHUB_REF_TYPE": "branch", "GITHUB_HEAD_REF": "", "GITHUB_BASE_REF": ""},
    "ci.yml": {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/1/merge", "GITHUB_REF_TYPE": "branch", "GITHUB_HEAD_REF": "release/76.90.0", "GITHUB_BASE_REF": "main"},
}


def _series_step(tmp_path: Path, proof: dict, run: dict, artifacts: dict, plan_zip: bytes | None, seal=SEAL,
                 workflow="ci.yml", job="wrapper-job-needed") -> subprocess.CompletedProcess:
    """Executes the step `the series run it names ran that wrapper commit` of ``job`` of ``workflow`` (ci.yml's `wrapper-job-needed`, the pull
    request and push path; publish.yml's `gate`, the release path) in a copy of the tree, with a `gh` that answers from files."""
    jobs = _load_workflow(workflow)["jobs"]
    assert job in jobs, f"{workflow} has no job `{job}`"
    steps = [x for x in jobs[job]["steps"] if x.get("name") == "the series run it names ran that wrapper commit"]
    assert len(steps) == 1, f"`{job}` of {workflow} has {len(steps)} steps named `the series run it names ran that wrapper commit`, not one"
    step = steps[0]
    assert step["env"]["GH_TOKEN"] == "${{ steps.engine-key.outputs.token }}", "the run is in the engine's private repository: its token, and no other"
    assert VERIFY_SERIES_RUN.exists(), "scripts/verify_series_run.sh does not exist: the step of the two paths has no text of its own"
    core = tmp_path / "core"
    (core / "scripts").mkdir(parents=True)
    (core / "ci").mkdir()
    (core / "src" / "invisible_core").mkdir(parents=True)
    shutil.copy(SCRIPT, core / "scripts" / "wrapper_on_this_core.py")
    shutil.copy(SCRIPT.with_name("ci_git_network.py"), (core / "scripts" / "wrapper_on_this_core.py").with_name("ci_git_network.py"))
    shutil.copy(VERIFY_SERIES_RUN, core / "scripts" / "verify_series_run.sh")
    (core / "ci" / "wrapper-proof.json").write_text(json.dumps(proof), encoding="utf-8")
    (core / "src" / "invisible_core" / "seal.json").write_text(json.dumps(seal), encoding="utf-8")
    fake = tmp_path / "fake"
    (fake / "bin").mkdir(parents=True)
    (fake / "run.json").write_text(json.dumps(run), encoding="utf-8")
    (fake / "artifacts.json").write_text(json.dumps(artifacts), encoding="utf-8")
    if plan_zip is not None:
        (fake / "plan.zip").write_bytes(plan_zip)   # no file: the download fails
    (fake / "bin" / "gh").write_text("#!/usr/bin/env bash\n" + _FAKE_GH + 'gh "$@"\n', encoding="utf-8", newline="\n")
    (fake / "bin" / "gh").chmod(0o755)
    env = {"FAKE": fake.as_posix(), "PYTHON": Path(sys.executable).as_posix(), "PATH": str(fake / "bin") + os.pathsep + os.environ["PATH"],
           **_JUDGED_SCOPE[workflow]}
    return _run_step(step["run"], core, env)


LISTED = {"total_count": 1, "artifacts": [{"id": 777, "name": "release-plan", "expired": False}]}
NONE_LISTED = {"total_count": 0, "artifacts": []}


def test_the_step_is_green_when_the_downloaded_plan_matches(tmp_path):
    proof = {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    done = _series_step(tmp_path, proof, _run_record(), LISTED, _zip_of(_plan()))
    assert done.returncode == 0, done.stderr
    assert "names this wrapper commit" in done.stdout


def test_the_step_is_red_on_a_wrapper_commit_mismatch(tmp_path):
    proof = {"wrapper_commit": "c" * 40, "series_run": 45900000001}
    done = _series_step(tmp_path, proof, _run_record(), LISTED, _zip_of(_plan()))
    assert done.returncode == 1 and "proved wrapper" in done.stderr, done.stderr


def test_the_step_is_red_on_a_run_that_failed(tmp_path):
    proof = {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    done = _series_step(tmp_path, proof, _run_record(conclusion="failure"), LISTED, _zip_of(_plan()))
    assert done.returncode == 1 and "did not conclude success" in done.stderr, done.stderr


def test_the_step_is_red_when_the_download_fails_and_never_reads_it_as_no_plan(tmp_path):
    proof = {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    done = _series_step(tmp_path, proof, _run_record(), LISTED, None)   # the listing names an artifact whose zip cannot be downloaded
    assert done.returncode != 0
    done = _series_step(tmp_path / "again", {**proof, "series_run": SERIES_RUN}, _run_record(SERIES_RUN), LISTED, None)
    assert done.returncode != 0, "a failed download of the pre-rule run's artifact was read as `no plan`"


def test_the_step_is_red_on_a_run_that_has_no_plan(tmp_path):
    proof = {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    done = _series_step(tmp_path, proof, _run_record(), NONE_LISTED, None)
    assert done.returncode == 1 and "no `release-plan` artifact" in done.stderr, done.stderr
    done = _series_step(tmp_path / "pre", {"wrapper_commit": SHA_NEW, "series_run": SERIES_RUN}, _run_record(SERIES_RUN), NONE_LISTED, None)
    assert done.returncode == 1 and "no `release-plan` artifact" in done.stderr, done.stderr


def test_the_step_is_red_on_a_proof_file_with_no_series_run(tmp_path):
    done = _series_step(tmp_path, {"wrapper_commit": SHA_NEW}, _run_record(), NONE_LISTED, None)
    assert done.returncode == 1 and "series_run" in done.stderr


def test_the_series_step_runs_on_every_event_in_the_same_light_job_with_the_jobs_token():
    job = _load_workflow("ci.yml")["jobs"]["wrapper-job-needed"]
    steps = job["steps"]
    step = _step("ci.yml", "wrapper-job-needed", "the series run it names ran that wrapper commit")
    assert "if" not in step and step in steps
    assert steps.index(step) > steps.index(next(s for s in steps if "check-wrapper-proof" in str(s.get("run", ""))))
    assert steps[-1] is not step, "the decision of `wrapper-job-needed` is not the last step any more"
    assert step["run"].strip() == "bash scripts/verify_series_run.sh", "the step of ci.yml is not the text the tag runs"
    text = VERIFY_SERIES_RUN.read_text(encoding="utf-8")
    assert "check-release-plan" in text and "artifact-id" in text and "read-series-run" in text
    assert "git fetch" not in text and "curl" not in text
    # The decision, then the one step that resolves the wrapper commit of the run, are the last two steps.
    assert [s for s in steps if "wrapper_job_needed.py" in str(s.get("run", ""))][-1] is steps[-2]
    assert "wrapper_on_this_core.py wrapper-sha" in str(steps[-1].get("run", ""))


# ----------------------------------------------------------------------------- the tag asks the series run too

def test_the_tag_path_runs_the_same_series_step_in_a_job_with_no_condition_and_upload_waits_for_it():
    """The release path is publish.yml on a push of a release line: its `gate` runs the text ci.yml runs, whenever a version is asked for."""
    ci_step = _step("ci.yml", "wrapper-job-needed", "the series run it names ran that wrapper commit")
    publish = _load_workflow("publish.yml")["jobs"]
    job = publish["gate"]
    assert "if" not in job and not job.get("continue-on-error"), "the gate can be skipped, or be red without a stop"
    steps = job["steps"]
    tag_step = [x for x in steps if x.get("name") == ci_step["name"]]
    assert len(tag_step) == 1, f"`gate` has {len(tag_step)} steps named like ci.yml's, not one"
    assert tag_step[0]["run"] == ci_step["run"] and tag_step[0]["env"] == ci_step["env"], "the release runs another text than ci.yml"
    assert tag_step[0]["if"] == "steps.asked.outputs.asked == 'yes'" and not tag_step[0].get("continue-on-error")
    assert "gate" in publish["upload"]["needs"], "upload does not wait for the job that carries the series step"


def test_the_two_called_wrapper_workflows_do_not_ask_the_series_themselves():
    for name in ("wrapper-on-this-core.yml", "wrapper-unit-on-this-core.yml"):
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert "check-release-plan" not in text and "firefox_antidetect_patch" not in text and "oss-invisible/engine" not in text, f"{name} asks the series repository"


LISTED_ONE = {"total_count": 1, "artifacts": [{"id": 777, "name": "release-plan", "expired": False}]}


def _tag_step(tmp_path, run, plan, proof=None):
    proof = proof or {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    return _series_step(tmp_path, proof, run, LISTED_ONE, _zip_of(plan), workflow="publish.yml", job="gate")


def test_the_tag_step_is_green_with_a_candidates_plan(tmp_path):
    done = _tag_step(tmp_path, _run_record(), _plan())
    assert done.returncode == 0, done.stderr
    assert "names this wrapper commit" in done.stdout


def test_the_tag_step_is_green_with_a_published_plan_of_the_gate_on_main(tmp_path):
    done = _tag_step(tmp_path, _gate_run(), _published_plan())
    assert done.returncode == 0, done.stderr


def test_the_tag_step_is_red_on_a_red_series_run_named_by_the_file(tmp_path):
    done = _tag_step(tmp_path, _run_record(conclusion="failure"), _plan())
    assert done.returncode == 1 and "did not conclude success" in done.stderr, done.stderr


def test_the_tag_step_is_red_on_a_plan_of_another_series_commit(tmp_path):
    done = _tag_step(tmp_path, _run_record(), _plan(series_commit=OTHER_COMMIT))
    assert done.returncode == 1 and "is for series commit" in done.stderr, done.stderr


def test_the_tag_step_is_red_on_a_published_plan_of_a_run_that_is_not_the_gate_on_main(tmp_path):
    done = _tag_step(tmp_path, _run_record(), _published_plan())   # release.yml, on a latitude branch
    assert done.returncode == 1 and "published-gate.yml" in done.stderr and "'main'" in done.stderr, done.stderr


def test_the_pull_request_step_is_green_with_a_published_plan_of_the_gate_on_main(tmp_path):
    done = _series_step(tmp_path, {"wrapper_commit": SHA_NEW, "series_run": 45900000001}, _gate_run(), LISTED_ONE, _zip_of(_published_plan()))
    assert done.returncode == 0, done.stderr


# ----------------------------------------------------------------------------- the plan of a published release

PROOF_NEW = {"wrapper_commit": SHA_NEW, "series_run": 45900000001}


def _problems(run, plan, proof=None, seal=SEAL):
    return _check_plan(proof or PROOF_NEW, run, plan, seal=seal)


def _exactly_one(problems, needle):
    assert len(problems) == 1, f"expected exactly one problem naming {needle!r}, got {problems}"
    assert needle in problems[0], f"the one problem does not name {needle!r}: {problems[0]}"


def test_a_published_plan_of_the_gate_on_main_that_names_this_seal_is_accepted():
    assert _problems(_gate_run(), _published_plan()) == []


def test_a_published_plan_may_list_more_archives_than_the_seal_and_only_the_sealed_ones_are_compared():
    assert len(SEALED_NAMES) >= 2, "the seal of the tree lists fewer than two archives: the cases below need two"
    assert _problems(_gate_run(), _published_plan(assets={**ASSETS, "firefox-extra.zip": "e" * 64})) == []


@pytest.mark.parametrize("seal", [
    pytest.param({k: v for k, v in SEAL.items() if k != "assets"}, id="no-assets"),
    pytest.param({**SEAL, "assets": {}}, id="empty-assets"),
    pytest.param({**SEAL, "assets": SEALED_NAMES}, id="assets-not-a-map"),
])
def test_a_published_plan_is_refused_with_one_problem_when_the_seal_lists_no_archive(seal):
    _exactly_one(_problems(_gate_run(), _published_plan(), seal=seal), "the seal lists no archive")


@pytest.mark.parametrize("path", [pytest.param(".github/workflows/published-gate.yml", id="the-published-gate"),
                                  pytest.param(".github/workflows/anything.yml", id="another-workflow")])
def test_a_candidate_plan_is_refused_from_any_workflow_but_release_with_one_problem(path):
    _exactly_one(_problems(_run_record(path=path), _plan()), "a candidate plan comes from '.github/workflows/release.yml'")


def test_a_candidate_plan_of_a_rerun_of_release_is_still_accepted():
    assert _problems(_run_record(run_attempt=2), _plan()) == []


# the ids have no space: a row of ci/regressions.json is the id, and the registry reads it up to the first space
@pytest.mark.parametrize("run, plan, proof, needle", [
    pytest.param(_gate_run(head_branch="latitude/x"), _published_plan(), None, "ran on the branch 'latitude/x'", id="a-run-of-a-branch"),
    pytest.param(_gate_run(event="push"), _published_plan(), None, "was started by 'push'", id="another-event"),
    pytest.param(_gate_run(path=".github/workflows/release.yml"), _published_plan(), None, "of the workflow '.github/workflows/release.yml'",
                 id="the-release-workflow"),
    pytest.param(_gate_run(path=".github/workflows/anything.yml"), _published_plan(), None, "of the workflow '.github/workflows/anything.yml'",
                 id="another-workflow"),
    pytest.param(_gate_run(), _published_plan(release_tag="firefox-71"), None, "proved the engine release firefox-71, the seal names firefox-70",
                 id="another-tag"),
    pytest.param(_gate_run(), _published_plan(series_commit=OTHER_COMMIT), None, "is for series commit", id="another-seal"),
    pytest.param(_gate_run(), _published_plan(), {**PROOF_NEW, "wrapper_commit": "c" * 40}, "proved wrapper", id="another-wrapper"),
    pytest.param(_gate_run(conclusion="failure"), _published_plan(), None, "did not conclude success", id="a-red-run"),
    pytest.param(_gate_run(conclusion=None, status="in_progress"), _published_plan(), None, "did not conclude success", id="a-run-not-finished"),
    pytest.param(_gate_run(run_attempt=2), _published_plan(), None, "run 45900000001 is attempt 2", id="a-green-after-a-rerun"),
    pytest.param(_gate_run(), _published_plan(assets={**ASSETS, SEALED_NAMES[0]: "f" * 64}), None, f"for the archive {SEALED_NAMES[0]}",
                 id="an-archive-with-another-sha256"),
    pytest.param(_gate_run(), _published_plan(assets={k: v for k, v in ASSETS.items() if k != SEALED_NAMES[1]}), None,
                 f"for the archive {SEALED_NAMES[1]}", id="an-archive-the-plan-does-not-list"),
])
def test_a_published_plan_is_refused_with_one_problem_that_names_what_is_false(run, plan, proof, needle):
    _exactly_one(_problems(run, plan, proof), needle)


@pytest.mark.parametrize("plan, needle", [
    pytest.param({k: v for k, v in _plan().items() if k != "kind"}, "'candidate' or 'published'", id="no-kind"),
    pytest.param(_plan(kind="build"), "'candidate' or 'published'", id="an-unknown-kind"),
    pytest.param(_plan(kind="release"), "'candidate' or 'published'", id="another-unknown-kind"),
    pytest.param({k: v for k, v in _published_plan().items() if k != "release_tag"}, "release_tag", id="no-release_tag"),
    pytest.param(_published_plan(release_tag="v74"), "release_tag", id="a-release_tag-that-is-not-an-engine-tag"),
    pytest.param({k: v for k, v in _published_plan().items() if k != "assets"}, "assets", id="no-assets"),
    pytest.param(_published_plan(assets={}), "assets", id="empty-assets"),
    pytest.param(_published_plan(assets={"a.zip": "XYZ"}), "assets entry 'a.zip'", id="an-asset-that-is-not-a-sha256"),
])
def test_a_plan_that_is_not_a_complete_candidate_or_published_plan_is_refused_with_one_problem(plan, needle):
    _exactly_one(_problems(_gate_run(), plan), needle)


def test_the_writer_writes_the_proof_file_from_a_published_plan_and_refuses_one_with_no_release_tag(tmp_path):
    seal = tmp_path / "seal.json"
    seal.write_text(json.dumps(SEAL), encoding="utf-8")
    plan = tmp_path / "release-plan.json"
    out = tmp_path / "wrapper-proof.json"
    plan.write_text(json.dumps(_published_plan()), encoding="utf-8")
    assert _run(["write-wrapper-proof", "--plan", str(plan), "--seal", str(seal), "--out", str(out)]) == 0, "a published plan is refused by the writer"
    assert json.loads(out.read_text(encoding="utf-8")) == {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    out.unlink()
    plan.write_text(json.dumps({k: v for k, v in _published_plan().items() if k != "release_tag"}), encoding="utf-8")
    assert _run(["write-wrapper-proof", "--plan", str(plan), "--seal", str(seal), "--out", str(out)]) == 1
    assert not out.exists(), "a published plan with no release_tag left a proof file"


# ----------------------------------------------------------------------------- a seal after the 71

NEWER_SEAL = {**SEAL, "tag": "firefox-72", "series_commit": "b" * 40}   # the seal of a release that has a plan (a fixture)


def test_a_newer_seal_is_proved_by_its_candidates_plan_and_by_nothing_else(tmp_path):
    mod = _load_script()
    proof = {"wrapper_commit": SHA_NEW, "series_run": 45900000001}
    plan = _plan(series_commit=NEWER_SEAL["series_commit"])
    assert mod.check_release_plan(proof, NEWER_SEAL, _run_record(head="b" * 40), _zip_of(plan)) == []
    # the old runs, which had no plan, cannot prove it
    for run, commit in ((SERIES_RUN, SERIES_COMMIT), (SERIES_RUN_71, SERIES_COMMIT_71)):
        problems = mod.check_release_plan({"wrapper_commit": SHA_NEW, "series_run": run}, NEWER_SEAL, _run_record(run, head=commit), None)
        assert any("no `release-plan` artifact" in p for p in problems), problems
    fake = tmp_path / "f"
    fake.mkdir()
    (fake / "seal.json").write_text(json.dumps(NEWER_SEAL), encoding="utf-8")
    (fake / "run.json").write_text(json.dumps(_run_record(45900000001, head="b" * 40)), encoding="utf-8")
    (fake / "proof.json").write_text(json.dumps(proof), encoding="utf-8")
    (fake / "plan.zip").write_bytes(_zip_of(plan))
    args = ["check-release-plan", "--file", str(fake / "proof.json"), "--seal", str(fake / "seal.json"), "--run", str(fake / "run.json")]
    assert _run(args + ["--zip", str(fake / "plan.zip")]) == 0
    assert _run(args) == 1


#: The builds of a language that the wrapper's tests of the texts and formats of a page compare with.
LOCALIZED_BUILDS = ("de", "ja", "ar", "pt-BR", "zh-CN", "it")


def test_the_wrapper_job_fetches_the_retail_builds_its_tests_of_the_texts_compare_with(tmp_path):
    """The job fetched only the en-US retail Firefox, so the wrapper's tests of the texts of a page were red there with MissingReference whatever
    the engine was (run 52175707570, job 161341405229). The step is run with a stand-in for the fetch that records what it was asked."""
    repo = tmp_path / "core"
    (repo / "scripts" / "retail").mkdir(parents=True)
    (repo / "wrapper" / "scripts").mkdir(parents=True)
    (repo / "scripts" / "retail" / "firefox_build.py").write_text(
        "import sys\nwith open('fetched.txt', 'a', encoding='utf-8') as f:\n    print(*sys.argv[1:], sep='|', file=f)\n", encoding="utf-8")
    (repo / "wrapper" / "scripts" / "dualstack_probe.py").write_text("print('INVPW_RETAIL_FIREFOX=x')\n", encoding="utf-8")
    (repo / "engine").mkdir()
    (repo / "engine" / "application.ini").write_text("[App]\nVersion=162.0.2\n", encoding="utf-8")
    step = _step("wrapper-on-this-core.yml", "wrapper-on-this-core", "the retail Firefox of the engine under test (Windows)")
    done = _run_step(step["run"], repo, {"FF": (repo / "engine" / "firefox.exe").as_posix()})
    assert done.returncode == 0, done.stderr
    work = (repo / "_runner_temp").as_posix() + "/retail"
    assert (repo / "fetched.txt").read_text(encoding="utf-8").splitlines() == [f"fetch|--version|162.0.2|--work|{work}"] + [
        f"fetch|--version|162.0.2|--work|{work}/localized/{language}|--locale|{language}" for language in LOCALIZED_BUILDS]
    assert f"INVPW_RETAIL_LOCALIZED={work}/localized" in (repo / "_github_env").read_text(encoding="utf-8").splitlines()
