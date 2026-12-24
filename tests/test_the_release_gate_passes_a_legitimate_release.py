"""The positives of the release gate: a legitimate release passes, and each pass is a pass of its own check.

`ci/release-gate-perimeter.json` pairs every negative check of the gate (a refusal) with a positive (the legitimate case it must let
through), and tests/test_the_release_gate_declares_its_perimeter.py holds the pairing. The positives that test_release_gate.py already
drives (ok1 to ok3, the dry-run publish, the record no-op) are named in the perimeter as they are. These are the ones nothing drove:

  * the index cross-check of `check --verify-index` had no test at all, neither its pass nor its two refusals;
  * `publish` past the gate: the upload it forms, the record that follows it, and the failed upload that records nothing;
  * `record` writing a first entry;
  * the `gate` job of ci.yml, run as the shell script it is: green when every job it needs is green, red for each job that is not,
    and the wrapper jobs required to run or to be skipped as the decision says.

No build, no network, no twine: the pieces under the gate are replaced where the gate calls them, and the gate's own code runs.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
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
                              dry_run=False, verify_index=False, first_release=False, index_json_url=None)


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
    return "\n".join(str(s.get("run", "")) for s in gate["steps"]), list(gate["needs"])


def _run_gate(results: dict[str, str], required: bool) -> subprocess.CompletedProcess:
    script, _ = _gate_script()
    script = re.sub(r"\$\{\{\s*needs\.([\w-]+)\.result\s*\}\}", lambda m: results[m.group(1)], script)
    env = {**os.environ, "WRAPPER_JOB_REQUIRED": "true" if required else "false"}
    return subprocess.run([_bash(), "--noprofile", "--norc", "-eo", "pipefail", "-c", script], check=False, env=env, capture_output=True, text=True)


# The jobs the gate demands green where the wrapper is judged, and skipped everywhere else.
WRAPPER_JOBS = ("wrapper-on-this-core", "wrapper-unit-on-this-core", "official-seen", "official")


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


# ---------------------------------------------------------------- the gate job of publish.yml, in order

def test_the_publish_gate_runs_the_hooks_check_then_the_suite_then_the_version_gate():
    steps = yaml.safe_load(PUBLISH.read_text(encoding="utf-8"))["jobs"]["gate"]["steps"]
    runs = [str(s.get("run", "")) for s in steps]
    hooks = next(i for i, r in enumerate(runs) if "invisible_core.hooks install --check" in r)
    suite = next(i for i, r in enumerate(runs) if "python -m pytest" in r)
    gate = next(i for i, r in enumerate(runs) if "invisible_core.release check --verify-index" in r)
    assert hooks < suite < gate, f"the order of the gate job's checks is {hooks}, {suite}, {gate}"
