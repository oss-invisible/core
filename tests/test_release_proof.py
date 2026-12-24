"""The proof of a release pull request: `scripts/release_proof.py` starts the series run once and writes the proof of a green one only.

Git is real, on a throwaway repository; `gh` is a fake that answers from the facts of each case."""
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("release_proof", ROOT / "scripts" / "release_proof.py")
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)

SERIES, WRAPPER, RUN, OLD_PROOF = "5" * 40, "a" * 40, 123456, {"wrapper_commit": "b" * 40, "series_run": 1}
BRANCH, LINE = "proof-77.92.0", "release/77.x"
PULL_HEAD, PULL = "e" * 40, 824


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Gh:
    """What GitHub answers. Every case changes one fact."""

    def __init__(self):
        self.pin, self.pulls, self.ends, self.launches, self.asked = "77.92.0", 1, "SUCCESS", [], 0
        self.silent, self.plan, self.record, self.returns_id = 0, {}, {}, True
        self.wrapper, self.paths = WRAPPER, []
        self.pull = {"state": "open", "base": {"ref": LINE},
                     "head": {"sha": PULL_HEAD, "repo": {"full_name": rp.release_line.WRAPPER_REPO}}}

    def __call__(self, cmd, binary=False):
        path = next((a for a in cmd[2:] if a.startswith("repos/")), "")
        text = " ".join(cmd)
        self.paths.append(path)
        if cmd[1:3] == ["pr", "list"]:
            out = json.dumps([{"number": 1}] * self.pulls)
        elif "/dispatches" in path:
            self.launches.append(dict(a.split("=", 1) for a in cmd if "=" in a))
            out = json.dumps({"workflow_run_id": RUN} if self.returns_id else {})
        elif "graphql" in cmd:
            self.asked += 1
            if self.asked <= self.silent:
                return 1, "", "rate limit"
            status = "COMPLETED" if self.ends else "IN_PROGRESS"
            out = json.dumps({"data": {"node": {"checkSuite": {"status": status, "conclusion": self.ends}}}})
        elif path == f"repos/{rp.release_line.WRAPPER_REPO}/pulls/{PULL}":
            out = json.dumps(self.pull)
        elif "git/ref/heads" in path:
            out = json.dumps({"object": {"sha": WRAPPER}})
        elif "contents/pyproject.toml" in path:
            out = f'dependencies = ["invisible-core=={self.pin}"]'
        elif path.split("?")[0].endswith("/artifacts"):
            # as GitHub: a run of the gate keeps more than one page, and the plan is not on the first one unless it is asked by name
            page = [{"id": 100 + i, "name": f"junit-{i}", "expired": False} for i in range(30)]
            if "name=release-plan" in path:
                page = [{"id": 7, "name": "release-plan", "expired": False}]
            out = json.dumps({"artifacts": page})
        elif path.endswith("/zip"):
            blob = io.BytesIO()
            with zipfile.ZipFile(blob, "w") as z:
                z.writestr("release-plan.json", json.dumps(self._plan()))
            return 0, blob.getvalue(), ""
        elif path.endswith(f"/runs/{RUN}"):
            out = json.dumps({"id": RUN, "status": "completed", "conclusion": "success", "run_attempt": 1,
                              "path": ".github/workflows/published-gate.yml", "head_branch": "main",
                              "event": "workflow_dispatch", **self.record})
        elif path.endswith("firefox_antidetect_patch"):
            out = json.dumps({"id": 42})
        else:
            raise AssertionError(f"the script asked GitHub something this fake does not know: {text}")
        return 0, out.encode() if binary else out, ""

    def _plan(self):
        return {"run_id": RUN, "kind": "published", "release_tag": "firefox-77", "series_commit": SERIES,
                "wrapper_commit": self.wrapper, "core_ref": self.head, "assets": {"firefox.zip": "c" * 64}, **self.plan}


@pytest.fixture
def work(tmp_path, monkeypatch):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "t")
    _git(tmp_path, "init", "--quiet", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "--quiet", str(origin), str(work))
    _git(work, "config", "core.autocrlf", "false")
    (work / "src" / "invisible_core").mkdir(parents=True)
    (work / "ci").mkdir()
    (work / "src" / "invisible_core" / "seal.json").write_text(json.dumps(
        {"tag": "firefox-77", "series_commit": SERIES, "assets": {"firefox.zip": {"sha256": "c" * 64}}}), encoding="utf-8")
    (work / "src" / "invisible_core" / "_version.py").write_text("CORE_REVISION = 92\n", encoding="utf-8")
    (work / "PUBLISHED.json").write_text(json.dumps({"released": [{"version": "77.91.0"}]}), encoding="utf-8")
    (work / "ci" / "wrapper-proof.json").write_text(json.dumps(OLD_PROOF), encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "base")
    _git(work, "push", "--quiet", "origin", f"HEAD:{LINE}")
    _git(work, "checkout", "--quiet", "-b", BRANCH)
    _git(work, "push", "--quiet", "origin", BRANCH)
    monkeypatch.chdir(work)
    return work


@pytest.fixture
def gh(work, monkeypatch):
    fake = Gh()
    fake.head = _git(work, "rev-parse", "HEAD")
    real = rp.run

    def door(cmd, *, binary=False):
        return real(cmd, binary=binary) if cmd[0] == "git" else fake(cmd, binary=binary)

    monkeypatch.setattr(rp, "run", door)
    return fake


def prove(*argv):
    return rp.main(list(argv), sleep=lambda _seconds: None)


def proof(work):
    return json.loads((work / "ci" / "wrapper-proof.json").read_text(encoding="utf-8"))


def test_a_green_run_puts_the_proof_alone_in_the_pull_request(work, gh):
    assert prove() == 0
    assert proof(work) == {"wrapper_commit": WRAPPER, "series_run": RUN}
    assert _git(work, "diff", "--name-only", "HEAD~1", "HEAD") == "ci/wrapper-proof.json"
    assert _git(work, "rev-parse", f"origin/{BRANCH}") == _git(work, "rev-parse", "HEAD")
    assert len(gh.launches) == 1
    asked = gh.launches[0]
    assert (asked["ref"], asked["inputs[release_tag]"], asked["inputs[core_ref]"], asked["inputs[wrapper_ref]"]) == (
        "main", "firefox-77", gh.head, WRAPPER)


def test_the_first_core_of_an_engine_is_proved_with_the_head_of_the_wrappers_pull_request(work, gh):
    gh.wrapper = PULL_HEAD
    assert prove("--wrapper-pull", str(PULL)) == 0
    assert gh.launches[0]["inputs[wrapper_ref]"] == PULL_HEAD
    assert proof(work) == {"wrapper_commit": PULL_HEAD, "series_run": RUN}
    assert not [p for p in gh.paths if "git/ref/heads" in p]
    assert [p for p in gh.paths if p.endswith(f"contents/pyproject.toml?ref={PULL_HEAD}")]


@pytest.mark.parametrize("change, said", [
    (lambda g: g.pull.update(state="closed"), "is closed, not open"),
    (lambda g: g.pull.update(base={"ref": "main"}), "goes into `main`, not into release/77.x"),
    (lambda g: g.pull["head"].update(repo={"full_name": "someone/playwright"}), "a fork is not proved"),
    (lambda g: g.pull["head"].update(repo=None), "a fork is not proved"),
    (lambda g: setattr(g, "pin", "77.91.0"), "pins invisible-core 77.91.0"),
])
def test_a_pull_request_of_the_wrapper_that_does_not_ship_this_core_starts_nothing(work, gh, change, said, capsys):
    change(gh)
    assert prove("--wrapper-pull", str(PULL)) == 1
    assert said in capsys.readouterr().out
    assert gh.launches == [] and proof(work) == OLD_PROOF


def test_the_push_command_given_is_the_one_used(work, gh, tmp_path):
    before = _git(work, "rev-parse", f"origin/{BRANCH}")
    assert prove("--push", "git rev-parse HEAD") == 0
    assert _git(work, "rev-parse", f"origin/{BRANCH}") == before


@pytest.mark.parametrize("end", ["FAILURE", "CANCELLED", "TIMED_OUT"])
def test_a_run_that_is_not_green_writes_nothing_and_is_not_launched_again(work, gh, end, capsys):
    gh.ends = end
    assert prove() == 1
    assert prove() == 1
    assert end in capsys.readouterr().out
    assert len(gh.launches) == 1 and proof(work) == OLD_PROOF
    gh.ends = "SUCCESS"
    assert prove("--forget") == 0
    assert len(gh.launches) == 2


def test_a_run_that_never_ends_stops_and_the_next_call_waits_on_it(work, gh):
    gh.ends = None
    assert prove() == 1
    gh.ends = "SUCCESS"
    assert prove() == 0
    assert len(gh.launches) == 1


def test_a_question_with_no_answer_is_asked_again(work, gh):
    gh.silent = 3
    assert prove() == 0
    assert gh.asked == 4


def test_a_run_already_started_can_be_named(work, gh):
    assert prove("--run", str(RUN)) == 0
    assert gh.launches == []


def test_a_launch_that_names_no_run_stops(work, gh, capsys):
    gh.returns_id = False
    assert prove() == 1
    assert "--run" in capsys.readouterr().out and proof(work) == OLD_PROOF


@pytest.mark.parametrize("change, said", [
    (lambda w, g: (w / "PUBLISHED.json").write_text(json.dumps({"released": [{"version": "77.92.0"}]})), "not committed"),
    (lambda w, g: _git(w, "push", "--quiet", "origin", "HEAD:refs/tags/v77.92.0"), "a tagged version is not used again"),
    (lambda w, g: setattr(g, "pin", "77.91.0"), "pins invisible-core 77.91.0"),
    (lambda w, g: setattr(g, "pulls", 0), "0 open pull requests"),
    (lambda w, g: _git(w, "commit", "--quiet", "--allow-empty", "-m", "not pushed"), "push the branch first"),
    (lambda w, g: _git(w, "checkout", "--quiet", "-b", "release/77.92.0"), "branch of the release pull request"),
])
def test_a_release_that_cannot_be_proved_starts_nothing(work, gh, change, said, capsys):
    change(work, gh)
    assert prove() == 1
    assert said in capsys.readouterr().out
    assert gh.launches == []


def test_a_published_version_starts_nothing(work, gh, capsys):
    (work / "PUBLISHED.json").write_text(json.dumps({"released": [{"version": "77.92.0"}]}), encoding="utf-8")
    _git(work, "commit", "--quiet", "-am", "published")
    _git(work, "push", "--quiet", "origin", BRANCH)
    assert prove() == 1
    assert "not a new version" in capsys.readouterr().out and gh.launches == []


@pytest.mark.parametrize("fact, value", [
    ("plan", {"core_ref": "d" * 40}),
    ("plan", {"wrapper_commit": "d" * 40}),
    ("plan", {"series_commit": "d" * 40}),
    ("plan", {"assets": {"firefox.zip": "d" * 64}}),
    ("record", {"run_attempt": 2}),
    ("record", {"head_branch": "other"}),
])
def test_a_plan_that_proves_something_else_is_not_written(work, gh, fact, value):
    setattr(gh, fact, value)
    assert prove() == 1
    assert proof(work) == OLD_PROOF
    assert _git(work, "status", "--porcelain", "--untracked-files=no") == ""


def test_a_line_that_moved_while_the_run_was_going_writes_nothing(work, gh, monkeypatch, capsys):
    real = rp.wait

    def and_the_line_moves(run_id, *, sleep):
        real(run_id, sleep=sleep)
        _git(work, "checkout", "--quiet", "-b", "other")
        _git(work, "commit", "--quiet", "--allow-empty", "-m", "another merge")
        _git(work, "push", "--quiet", "origin", f"HEAD:{LINE}")
        _git(work, "checkout", "--quiet", BRANCH)

    monkeypatch.setattr(rp, "wait", and_the_line_moves)
    assert prove() == 1
    assert "moved" in capsys.readouterr().out and proof(work) == OLD_PROOF


def test_the_node_id_is_the_one_github_gives_a_run():
    # msgpack [2, 1, 2]: an array of three, the kind, then two unsigned 32-bit numbers
    assert rp.node_id(1, 2) == "WFR_kwLOAAAAAc4AAAAC"
