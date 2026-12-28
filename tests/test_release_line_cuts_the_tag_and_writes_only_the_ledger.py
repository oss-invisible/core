"""A release of a line is cut and recorded by the workflows: what `scripts/release_line.py` decides and what it refuses."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("release_line", ROOT / "scripts" / "release_line.py")
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)

ASKS = dict(branch="release/77.x", sha="a" * 40, version="77.92.0", published={"77.91.0"}, wrapper_pin="77.92.0",
            tag_commit=None, tag_is_ancestor=False)


def test_a_new_number_with_its_proof_is_cut():
    assert rl.decide(**ASKS)[0] is True
    assert rl.decide(**{**ASKS, "tag_commit": "a" * 40})[0] is True


@pytest.mark.parametrize("changed", [
    {"published": {"77.92.0"}},
    {"wrapper_pin": "77.91.0"},
    {"wrapper_pin": None},
    {"tag_commit": "b" * 40, "tag_is_ancestor": True},
])
def test_a_commit_that_asks_for_nothing_cuts_nothing(changed):
    assert rl.decide(**{**ASKS, **changed})[0] is False


@pytest.mark.parametrize("changed", [
    {"branch": "release/78.x"},
    {"branch": "main"},
    {"tag_commit": "b" * 40},
])
def test_a_state_that_needs_a_person_is_refused(changed):
    with pytest.raises(rl.Refused):
        rl.decide(**{**ASKS, **changed})


def test_the_record_goes_to_the_line_the_tag_was_cut_from():
    pick = dict(version="77.92.0", default="main")
    assert rl.ledger_branch(**pick, on_default=False, on_line=True) == "release/77.x"
    assert rl.ledger_branch(**pick, on_default=True, on_line=True) == "main"
    assert rl.ledger_branch(**pick, on_default=False, on_line=False) == "main"


@pytest.mark.parametrize("names", [[], ["src/invisible_core/_version.py"], ["PUBLISHED.json", "src/invisible_core/seal.json"]])
def test_a_record_commit_that_is_not_the_record_is_refused(names):
    with pytest.raises(rl.Refused):
        rl.only_the_record(names)


def test_the_next_number_is_raised_once():
    text = "CORE_REVISION = 92\n_seal = 1\n"
    assert rl.next_version_text(text, "77.92.0") == "CORE_REVISION = 93\n_seal = 1\n"
    assert rl.next_version_text(text, "77.91.0") == text


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t", *args], cwd=cwd,
                          capture_output=True, text=True, check=True).stdout


def test_the_record_commit_lands_on_the_head_of_a_line_that_moved(tmp_path, monkeypatch, capsys):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    _git(tmp_path, "init", "--quiet", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "--quiet", str(origin), str(work))
    (work / "src" / "invisible_core").mkdir(parents=True)
    (work / rl.VERSION_FILE).write_bytes(b"CORE_REVISION = 92\n")
    (work / rl.LEDGER).write_text(json.dumps({"released": [{"version": "78.93.0"}]}, indent=1), encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "base")
    _git(work, "push", "--quiet", "origin", "HEAD:main")
    (work / "tagged").write_text("t")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "tagged")
    tagged = _git(work, "rev-parse", "HEAD").strip()
    (work / "later").write_text("l")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "later")
    _git(work, "push", "--quiet", "origin", "HEAD:release/77.x")
    _git(work, "checkout", "--quiet", "--detach", tagged)
    (work / rl.LEDGER).write_text(json.dumps({"released": [{"version": "77.92.0"}, {"version": "78.93.0"}]}, indent=1),
                                  encoding="utf-8")
    monkeypatch.chdir(work)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "t")
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "t")
    assert rl.main(["ledger", "--default", "main"]) == 0
    assert "branch=release/77.x" in capsys.readouterr().out
    assert _git(work, "diff", "--name-only", "HEAD~1").split() == [rl.LEDGER, rl.VERSION_FILE]
    assert (work / "later").exists(), "the commit sits on the head of the line"
    assert (work / rl.VERSION_FILE).read_bytes() == b"CORE_REVISION = 93\n"


def _workflow(name):
    spec = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    spec["on"] = spec.pop(True, spec.get("on"))
    return spec


def test_the_tag_is_cut_last_on_the_commit_that_was_verified_and_uploaded():
    workflow = _workflow("publish.yml")
    # Only a push of a release line (or a run by hand) publishes: a tag starts nothing.
    assert workflow["on"]["push"] == {"branches": ["release/**"]}
    job = workflow["jobs"]["release"]
    assert job["needs"] == ["already-published", "gate", "on-index"]
    assert job["if"] == "${{ !cancelled() && !inputs.dry_run && needs.on-index.result == 'success' }}", \
        "the tag can be cut before the index serves the signed files, or by a dry run"
    assert job["permissions"] == {"contents": "write"}
    step = job["steps"][-1]
    assert step["env"]["SHA"] == "${{ needs.already-published.outputs.sha }}"
    run = step["run"]
    assert 'TAG="v$VERSION"' in run and '--target "$SHA"' in run
    assert '"$at" != "$SHA"' in run, "a tag already on another commit is not refused"
    # Releases are immutable: a draft with the files, published once.
    assert run.index("--draft --target") < run.index("--draft=false")


def test_publish_asks_the_line_for_the_number_and_records_with_the_script():
    text = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    assert "release_line.py ledger" in text
    steps = yaml.safe_load(text)["jobs"]["gate"]["steps"]
    asked = next(step for step in steps if step.get("id") == "asked")
    assert 'release_line.py decide --branch "$GITHUB_REF_NAME"' in asked["run"]
    engine = next(step for step in steps if step.get("id") == "engine")
    assert engine["if"] == "steps.asked.outputs.asked == 'yes'"
    assert 'tag != "firefox-" + version.split(".")[0]' in engine["run"], "the number is not held to the engine's"


def test_a_change_the_record_commit_would_leave_behind_stops_it(tmp_path, monkeypatch, capsys):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    _git(tmp_path, "init", "--quiet", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "--quiet", str(origin), str(work))
    (work / rl.LEDGER).write_text(json.dumps({"released": []}), encoding="utf-8")
    (work / "other").write_text("o")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "base")
    _git(work, "push", "--quiet", "origin", "HEAD:main")
    (work / rl.LEDGER).write_text(json.dumps({"released": [{"version": "77.92.0"}]}), encoding="utf-8")
    (work / "other").write_text("changed by the run")
    monkeypatch.chdir(work)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert rl.main(["ledger", "--default", "main"]) == 1
    assert "may touch" in capsys.readouterr().out


@pytest.mark.parametrize("row, published, code", [
    ({"pr": "oss-invisible/x#0"}, [], 1),
    ({"pr": "oss-invisible/x#5", "replaced": {"pr": "oss-invisible/x#0"}}, [], 1),
    ({"pr": "oss-invisible/x#10"}, [], 0),
    ({"pr": "oss-invisible/x#0"}, ["77.66.0"], 0),
])
def test_no_tag_is_cut_while_a_row_of_the_register_has_no_number(tmp_path, monkeypatch, capsys, row, published, code):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(rl, "tree_version", lambda: "77.66.0")
    monkeypatch.setattr(rl, "git", lambda *args, **kw: "")
    monkeypatch.setattr(rl, "wrapper_pin", lambda: "77.66.0")
    (tmp_path / "ci").mkdir()
    (tmp_path / "ci" / "regressions.json").write_text(json.dumps([{"test": "tests/test_x.py::test_x", **row}]), encoding="utf-8")
    (tmp_path / "PUBLISHED.json").write_text(json.dumps({"released": [{"version": v} for v in published]}), encoding="utf-8")
    assert rl.main(["decide", "--branch", "release/77.x", "--sha", "a" * 40]) == code
    out = capsys.readouterr().out
    assert ("tag=v77.66.0" in out) == (code == 0 and not published), out
    assert ("`#0`" in out) == (code == 1), out
