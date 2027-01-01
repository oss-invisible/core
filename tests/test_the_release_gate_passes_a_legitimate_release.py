"""The positives of the release gate: a legitimate release passes, and each pass is a pass of its own check.

`ci/release-gate-perimeter.json` pairs every negative check of the gate (a refusal) with a positive (the legitimate case it must let
through), and tests/test_the_release_gate_declares_its_perimeter.py holds the pairing. The positives that test_release_gate.py already
drives (ok1 to ok3, the dry-run publish, the record no-op) are named in the perimeter as they are. These are the ones nothing drove:

  * the index cross-check of `check --verify-index` had no test at all, neither its pass nor its two refusals;
  * `publish` past the gate: the upload it forms, the record that follows it, and the failed upload that records nothing;
  * `record` writing a first entry;
  * `publish --dist`: the files a run already built, taken when their content is what this tree builds, refused otherwise;
  * the steps of the promotion's `gate` job (publish.yml) that nothing else drives, run as the scripts they are;
  * the `gate` job of ci.yml, run as the shell script it is: green when every job it needs is green, red for each job that is not,
    and the wrapper jobs required to run or to be skipped as the decision says.

No build, no network, no twine: the pieces under the gate are replaced where the gate calls them, and the gate's own code runs.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

import invisible_core.release as R

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
PUBLISH = ROOT / ".github" / "workflows" / "publish.yml"


# ---------------------------------------------------------------- a ledger and an index, written by hand

def _entry(version: str) -> dict:
    files = {"invisible_core/__init__.py": "0" * 64}
    digest = R.manifest_digest(files)
    return {"version": version, "seal_tag": "firefox-1", "published_at": "2026-01-01T00:00:00Z", "requires_dist": [],
            "wheel_filename": f"invisible_core-{version}-py3-none-any.whl", "sdist_filename": f"invisible_core-{version}.tar.gz",
            "wheel": {"files": files, "digest": digest}, "sdist": {"files": files, "digest": digest}}


def _ledger(tmp_path: Path, versions: list[str]) -> Path:
    path = tmp_path / "PUBLISHED.json"
    R.write_ledger(path, {"schema": R.LEDGER_SCHEMA, "released": [_entry(v) for v in versions]})
    return path


def _index(tmp_path: Path, versions: list[str]) -> str:
    import json
    p = tmp_path / "index.json"
    p.write_text(json.dumps({"releases": {v: [] for v in versions}}), encoding="utf-8")
    return p.as_uri()


# ---------------------------------------------------------------- the index cross-check

def test_the_index_cross_check_passes_when_the_index_lacks_the_version_and_the_ledger_covers_the_index(tmp_path, capsys):
    ledger = _ledger(tmp_path, ["1.0.0", "1.1.0"])
    rc = R._verify_index("1.2.0", _index(tmp_path, ["1.0.0", "1.1.0"]), ledger)
    out = capsys.readouterr().out
    assert rc == R.EXIT_OK, out
    assert "is not on the index" in out


def test_the_index_cross_check_refuses_a_version_the_index_already_serves(tmp_path, capsys):
    ledger = _ledger(tmp_path, ["1.0.0"])
    rc = R._verify_index("1.0.0", _index(tmp_path, ["1.0.0"]), ledger)
    assert rc == R.EXIT_REFUSED
    assert "the index already serves" in capsys.readouterr().out


def test_the_index_cross_check_refuses_an_index_that_serves_what_the_ledger_does_not_record(tmp_path, capsys):
    ledger = _ledger(tmp_path, ["1.0.0"])
    rc = R._verify_index("1.2.0", _index(tmp_path, ["1.0.0", "1.1.0"]), ledger)
    assert rc == R.EXIT_REFUSED
    out = capsys.readouterr().out
    assert "that the ledger does not record" in out and "1.1.0" in out


# ---------------------------------------------------------------- publish: past the gate, and a failed upload

class _Done:
    def __init__(self, returncode: int):
        self.returncode = returncode


def _publish_args(tmp_path: Path) -> argparse.Namespace:
    return argparse.Namespace(project_root=str(tmp_path), ledger=None, isolated=False, single_build=False, repository=None,
                              dry_run=False, verify_index=False, first_release=False, index_json_url=None, dist=None)


def _stub_publish(monkeypatch, tmp_path: Path, twine_rc: int) -> dict:
    """The gate's own `cmd_publish`, with the check, the build, the upload and the record replaced where it calls them."""
    seen = {"twine": None, "recorded": 0}
    wheel, sdist = tmp_path / "invisible_core-1.0.0-py3-none-any.whl", tmp_path / "invisible_core-1.0.0.tar.gz"
    monkeypatch.setattr(R, "cmd_check", lambda args: R.EXIT_OK)
    monkeypatch.setattr(R, "_build_once", lambda root, outdir, isolated: (wheel, sdist))
    monkeypatch.setattr(R, "_seal_assets_from_wheel", lambda whl: {"firefox-1.zip": {}})

    def _twine(cmd):
        seen["twine"] = cmd
        return _Done(twine_rc)

    def _record(args):
        seen["recorded"] += 1
        return R.EXIT_OK

    monkeypatch.setattr(R.subprocess, "run", _twine)
    monkeypatch.setattr(R, "cmd_record", _record)
    return seen


def test_publish_uploads_the_artifacts_it_built_and_then_records_them(monkeypatch, tmp_path, capsys):
    seen = _stub_publish(monkeypatch, tmp_path, twine_rc=0)
    rc = R.cmd_publish(_publish_args(tmp_path))
    assert rc == R.EXIT_OK, capsys.readouterr().out
    assert seen["twine"][1:4] == ["-m", "twine", "upload"] and seen["twine"][4].endswith(".whl") and seen["twine"][5].endswith(".tar.gz")
    assert seen["recorded"] == 1, "a successful upload is recorded in the ledger"


def test_a_failed_upload_records_nothing(monkeypatch, tmp_path, capsys):
    seen = _stub_publish(monkeypatch, tmp_path, twine_rc=1)
    rc = R.cmd_publish(_publish_args(tmp_path))
    assert rc == R.EXIT_BROKEN
    assert seen["recorded"] == 0, "the ledger records what reached the index, never what was tried"
    assert "upload FAILED" in capsys.readouterr().err


# ---------------------------------------------------------------- record: a first entry

def test_record_writes_the_entry_of_a_version_the_ledger_does_not_have(monkeypatch, tmp_path, capsys):
    ledger = _ledger(tmp_path, ["1.0.0"])
    new = _entry("1.1.0")
    info = {"version": "1.1.0", "seal_tag": "firefox-1", "requires_dist": [], "wheel_filename": new["wheel_filename"],
            "sdist_filename": new["sdist_filename"], "wheel": new["wheel"], "sdist": new["sdist"]}
    monkeypatch.setattr(R, "inspect", lambda root, isolated, self_check: info)
    monkeypatch.setattr(R, "_align_changelog_date", lambda root, version, url: None)
    args = argparse.Namespace(project_root=str(tmp_path), ledger=str(ledger), isolated=False, single_build=True, index_json_url=None)
    assert R.cmd_record(args) == R.EXIT_OK, capsys.readouterr().out
    assert [e["version"] for e in R.load_ledger(ledger)["released"]] == ["1.0.0", "1.1.0"]


# ---------------------------------------------------------------- the gate job of ci.yml, run as the script it is

def _bash() -> str:
    found = shutil.which("bash")
    git = shutil.which("git")
    if os.name == "nt" and git:  # System32's bash.exe is WSL: the one of Git for Windows is next to the git
        candidate = Path(git).resolve().parents[1] / "bin" / "bash.exe"
        if candidate.exists():
            found = str(candidate)
    assert found, "bash is needed to run the gate job of ci.yml"
    return found


def _gate_script() -> tuple[str, list[str]]:
    gate = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["gate"]
    # The step `sign` is no part of the verdict: it runs after it, on the rounds publish.yml may promote from
    # (test_publish_proves_the_wrapper_on_the_tag.py holds its condition), and writes to the file the runner gives it.
    return "\n".join(str(s.get("run", "")) for s in gate["steps"] if s.get("id") != "sign"), list(gate["needs"])


def _run_gate(results: dict[str, str], required: bool) -> subprocess.CompletedProcess:
    script, _ = _gate_script()
    script = re.sub(r"\$\{\{\s*needs\.([\w-]+)\.result\s*\}\}", lambda m: results[m.group(1)], script)
    env = {**os.environ, "WRAPPER_JOB_REQUIRED": "true" if required else "false"}
    with tempfile.TemporaryDirectory() as runner_temp:  # the runner's own folder, where a step of `gate` writes
        env["RUNNER_TEMP"] = runner_temp
        return subprocess.run([_bash(), "--noprofile", "--norc", "-eo", "pipefail", "-c", script], check=False, env=env, capture_output=True, text=True)


WRAPPER_JOBS = ("wrapper-on-this-core", "wrapper-unit-on-this-core")


def _results(required: bool) -> dict[str, str]:
    _, needs = _gate_script()
    return {j: ("success" if required or j not in WRAPPER_JOBS else "skipped") for j in needs}


@pytest.mark.parametrize("required", [True, False])
def test_the_ci_gate_passes_when_every_job_it_needs_is_green(required):
    r = _run_gate(_results(required), required)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_ci_gate_is_red_for_each_job_that_is_not_green():
    _, needs = _gate_script()
    for job in needs:
        for bad in ("failure", "cancelled", "skipped"):
            results = _results(True)
            results[job] = bad
            assert _run_gate(results, True).returncode != 0, f"the gate passed with {job} = {bad}"


def test_the_ci_gate_is_red_when_the_wrapper_jobs_run_but_are_not_required():
    results = _results(False)
    results["wrapper-on-this-core"] = "success"
    assert _run_gate(results, False).returncode != 0, "a wrapper job that ran when no decision asked for it must be a red"


def test_the_ci_gate_of_a_fork_wants_branding_is_retail_skipped(monkeypatch):
    monkeypatch.setenv("ENGINE_READ", "no")
    results = _results(True)
    results["branding-is-retail"] = "skipped"
    assert _run_gate(results, True).returncode == 0
    results["branding-is-retail"] = "success"
    assert _run_gate(results, True).returncode != 0, "a round that cannot read the engine must not report the branding as checked"


# ---------------------------------------------------------------- the gate job of publish.yml, in order

def _publish_steps() -> list[dict]:
    return yaml.safe_load(PUBLISH.read_text(encoding="utf-8"))["jobs"]["gate"]["steps"]


def _publish_step(**want) -> dict:
    found = [s for s in _publish_steps() if all(s.get(k) == v for k, v in want.items())]
    assert len(found) == 1, f"publish.yml, job gate: {len(found)} steps with {want}"
    return found[0]


def test_the_promotion_gate_finds_the_round_verifies_it_and_then_asks_the_version_gate():
    steps = _publish_steps()

    def at(predicate) -> int:
        found = [i for i, s in enumerate(steps) if predicate(s)]
        assert len(found) == 1, f"publish.yml, job gate: steps {found}"
        return found[0]

    line = at(lambda s: s.get("id") == "line")
    verified = at(lambda s: s.get("uses") == "./.github/actions/verify-verdict")
    defects = at(lambda s: s.get("name") == "no known defect is open")
    pending = at(lambda s: s.get("name") == "no regression row is pending")
    engine = at(lambda s: s.get("name") == "the engine is published")
    version = at(lambda s: s.get("name") == "version gate")
    assert line < verified < defects < pending < engine < version
    assert steps[verified]["with"]["tree"] == "${{ steps.line.outputs.tree }}" and steps[verified]["with"]["files"].split() == ["dist/*"]
    assert "python -m build" not in " ".join(str(s.get("run", "")) for s in steps), "a promotion builds nothing"


def _run_step(script: str, env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([_bash(), "--noprofile", "--norc", "-eo", "pipefail", "-c", script], check=False, cwd=cwd,
                          env={**os.environ, **env}, capture_output=True, text=True)


def test_the_promotion_asks_the_known_defects_of_the_engine_that_goes_out(tmp_path):
    # `python` is a function of the shell: what the step asks of the series' tool when the seal names firefox-79.
    step = _publish_step(name="no known defect is open")
    assert step.get("env") == {"TAG": "${{ steps.engine.outputs.tag }}"}
    r = _run_step('python() { echo "$@" > asked; }\n' + step["run"], {"TAG": "firefox-79"}, tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "asked").read_text().split()[-4:] == ["--kind", "release", "--release", "79"]


@pytest.mark.parametrize("red_on_old, passes", [("o/core/actions/runs/1", True), ("pending", False)])
def test_the_promotion_stops_while_a_regression_row_is_pending(tmp_path, red_on_old, passes):
    # The step as it runs, with the judge of this tree on a registry of one gtest row; `python` is this interpreter.
    root = ROOT
    for name in ("scripts", "ci"):
        (tmp_path / name).mkdir()
    for name in ("ci_regressions.py", "ci_skips.py"):
        shutil.copy(root / "scripts" / name, tmp_path / "scripts" / name)
    row = {"test": "gtest:Suite.Name", "defect": "d", "fix": "o/core@" + "a" * 40, "pr": "o/core#1", "added": "2026-01-01",
           "red_on_old": red_on_old, "red_kind": "test-on-base"}
    (tmp_path / "ci" / "regressions.json").write_text(json.dumps([row]), encoding="utf-8")
    fake = 'python() { "%s" "$@"; }\n' % Path(sys.executable).as_posix()
    r = _run_step(fake + _publish_step(name="no regression row is pending")["run"], {}, tmp_path)
    assert (r.returncode == 0) is passes, r.stdout + r.stderr
    assert ("none pending" if passes else "still pending, so nothing is published") in r.stdout


def test_a_version_already_on_the_index_asks_again_without_deciding(tmp_path):
    out = tmp_path / "out"
    r = _run_step(_publish_step(id="asked")["run"], {"PRESENT": "yes", "GITHUB_OUTPUT": out.as_posix()}, tmp_path)
    assert r.returncode == 0 and out.read_text().split() == ["asked=yes"], r.stdout + r.stderr


@pytest.mark.parametrize("found", ["41", ""])
def test_the_promotion_takes_the_round_of_its_own_tree_or_stops(tmp_path, found):
    # `git` and `gh` are functions of the shell: the step asks the runs of ci.yml for the tree of HEAD and takes that round's files.
    fake = ('git() { echo abc123; }\n'
            'gh() { if [ "$1" = api ]; then printf "%%s" "%s"; else echo "$@" > downloaded; fi; }\n' % found)
    out = tmp_path / "out"
    r = _run_step(fake + _publish_step(id="line")["run"], {"GITHUB_OUTPUT": out.as_posix(), "GITHUB_REPOSITORY": "o/core"}, tmp_path)
    if found:
        assert r.returncode == 0, r.stdout + r.stderr
        assert out.read_text().split() == ["tree=abc123", "run=41"]
        assert (tmp_path / "downloaded").read_text().split() == "run download 41 --repo o/core --name package-dist --dir dist".split()
    else:
        assert r.returncode != 0 and not (tmp_path / "downloaded").exists(), r.stdout + r.stderr


def _heredoc(step: dict) -> str:
    return step["run"].split("<<'PY'", 1)[1].split("\n", 1)[1].rsplit("\nPY", 1)[0]


@pytest.mark.parametrize("version, passes", [("79.93.0", True), ("78.93.0", False)])
def test_the_promotion_takes_a_version_of_the_sealed_engine_only(tmp_path, version, passes):
    (tmp_path / "src" / "invisible_core").mkdir(parents=True)
    (tmp_path / "src" / "invisible_core" / "seal.json").write_text('{"tag": "firefox-79"}', encoding="utf-8")
    code = _heredoc(_publish_step(id="engine")).replace("${{ needs.already-published.outputs.version }}", version)
    r = subprocess.run([sys.executable, "-c", code], check=False, cwd=tmp_path, capture_output=True, text=True)
    assert (r.returncode == 0) is passes, r.stdout + r.stderr
    assert (r.stdout.split() == ["tag=firefox-79"]) is passes


@pytest.mark.parametrize("theirs, digest, passes", [("a", "sha256:a", True), ("b", "sha256:a", False), ("a", "sha256:c", False)])
def test_the_promotion_asks_for_the_published_engine_with_the_sealed_bytes(tmp_path, theirs, digest, passes):
    def seal(sha):
        return json.dumps({"tag": "firefox-79", "assets": {"e.zip": {"sha256": sha}}})

    (tmp_path / "src" / "invisible_core").mkdir(parents=True)
    (tmp_path / "published").mkdir()
    (tmp_path / "src" / "invisible_core" / "seal.json").write_text(seal("a"), encoding="utf-8")
    (tmp_path / "published" / "seal.json").write_text(seal(theirs), encoding="utf-8")
    (tmp_path / "published" / "assets.json").write_text(json.dumps([{"name": "e.zip", "digest": digest}]), encoding="utf-8")
    code = _heredoc(_publish_step(name="the engine is published"))
    r = subprocess.run([sys.executable, "-c", code], check=False, cwd=tmp_path, capture_output=True, text=True)
    assert (r.returncode == 0) is passes, r.stdout + r.stderr


def _prebuilt_case(tmp_path: Path, monkeypatch, content: str, names=("invisible_core-1.0.0-py3-none-any.whl", "invisible_core-1.0.0.tar.gz")):
    given, built = tmp_path / "given", tmp_path / "built"
    given.mkdir(), built.mkdir()
    for n in names:
        (given / n).write_text(content, encoding="utf-8")
    whl, sdist = built / "invisible_core-1.0.0-py3-none-any.whl", built / "invisible_core-1.0.0.tar.gz"
    whl.write_text("same", encoding="utf-8"), sdist.write_text("same", encoding="utf-8")
    for manifest in ("wheel_manifest", "sdist_manifest"):
        monkeypatch.setattr(R, manifest, lambda p: {"f": p.read_text(encoding="utf-8")})
    return R._prebuilt(given, whl, sdist)


def test_prebuilt_files_with_the_content_of_the_tree_are_the_ones_uploaded(tmp_path, monkeypatch):
    whl, sdist = _prebuilt_case(tmp_path, monkeypatch, "same")
    assert whl.parent.name == sdist.parent.name == "given"


@pytest.mark.parametrize("content, names", [("other", ("invisible_core-1.0.0-py3-none-any.whl", "invisible_core-1.0.0.tar.gz")),
                                            ("same", ("invisible_core-1.0.0-py3-none-any.whl",)),
                                            ("same", ("invisible_core-2.0.0-py3-none-any.whl", "invisible_core-1.0.0.tar.gz"))])
def test_prebuilt_files_that_are_not_what_the_tree_builds_are_refused(tmp_path, monkeypatch, content, names):
    with pytest.raises(R.GateBroken):
        _prebuilt_case(tmp_path, monkeypatch, content, names)


@pytest.mark.parametrize("draft,leaves", [("true", ["delete", "create", "edit"]), ("false", [])])
def test_a_draft_left_by_a_refused_tag_is_made_again_and_a_published_page_is_left(tmp_path, draft, leaves):
    # `gh release edit --draft=false` refused (the tag ruleset) leaves a draft: running the job again must publish it, not say it exists.
    jobs = yaml.safe_load(PUBLISH.read_text(encoding="utf-8"))["jobs"]
    found = [s for s in jobs["release"]["steps"] if s.get("name") == "create the release page for this version"]
    assert len(found) == 1
    script = found[0]["run"].replace("${{ github.event.repository.name }}", "core").replace("/tmp/notes.md", "notes.md")
    fake = ('gh() { if [ "$2" = view ]; then case " $* " in *" --json "*) echo ' + draft + ';; esac; return 0; fi;'
            ' echo "$2" >> calls; }\n')
    r = _run_step(fake + script, {"SHA": "a" * 40, "VERSION": "79.93.0"}, tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = tmp_path / "calls"
    assert (calls.read_text().split() if calls.exists() else []) == leaves


def test_the_round_of_the_line_is_found_when_two_green_rounds_tested_the_tree(tmp_path):
    # Under `-o pipefail` a reader that closes the pipe at the first line makes `gh` fail on the rest of its answer.
    fake = ('git() { echo tree1; }\n'
            'gh() { if [ "$1" = api ]; then seq 11 200000; fi; }\n')
    out = tmp_path / "out"
    r = _run_step(fake + _publish_step(id="line")["run"], {"GITHUB_REPOSITORY": "o/r", "GITHUB_OUTPUT": out.as_posix()}, tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "run=11\n" in out.read_text(encoding="utf-8")
