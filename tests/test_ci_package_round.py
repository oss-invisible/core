"""The core is published, and a pull request raises its number, only on a core the package's round proved
(scripts/ci_package_round.py). Each case that must refuse is here with the answer it gives."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ci_package_round as judged  # noqa: E402

pytestmark = pytest.mark.unit

REPO = "oss-invisible/playwright"
LISTS = {"ci/required-suites.json": "a" * 40, "scripts/ci_verdict.py": "b" * 40}
SEAL = {"tag": "firefox-80", "assets": {"one.zip": {"sha256": "1" * 64}, "two.tar.xz": {"sha256": "2" * 64}}}


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def _write(root, revision, seal=SEAL):
    package = root / "src" / "invisible_core"
    package.mkdir(parents=True, exist_ok=True)
    (package / "seal.json").write_text(json.dumps(seal), encoding="utf-8")
    (package / "_version.py").write_text("CORE_REVISION = %d\n" % revision, encoding="utf-8")


def _commit(root, message):
    _git(root, "add", "-A")
    _git(root, "commit", "--quiet", "--allow-empty", "-m", message)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture
def core(tmp_path):
    """A repository whose HEAD is the merge commit of a pull request that raises CORE_REVISION from 1 to 2."""
    root = tmp_path / "core"
    root.mkdir()
    _git(root, "init", "--quiet", "-b", "main")
    _write(root, 1)
    _commit(root, "base")
    _git(root, "checkout", "--quiet", "-b", "pr")
    _write(root, 2)
    head = _commit(root, "raise the number")
    _git(root, "checkout", "--quiet", "main")
    _git(root, "merge", "--quiet", "--no-ff", "-m", "merge", "pr")
    return root, head


@pytest.fixture
def package(tmp_path):
    """A checkout of the package's main: its ci_round.py says the list and judge."""
    root = tmp_path / "package"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "ci_round.py").write_text("def lists_of(commit, root):\n    return %r\n" % LISTS, encoding="utf-8")
    return root


def _round(tree, **changes):
    recorded = {"format": 1, "package_tree": "c" * 40, "core_sha": "d" * 40, "core_tree": tree, "lists": LISTS,
                "engine": {"tag": "firefox-80", "source": "published", "assets": {"one.zip": "1" * 64, "two.tar.xz": "2" * 64}}}
    recorded.update(changes)
    return recorded


def _run(**changes):
    run = {"path": ".github/workflows/tests.yml", "event": "workflow_dispatch", "conclusion": "success", "html_url": "https://run/7",
           "head_repository": {"full_name": REPO}}
    run.update(changes)
    return run


def _artifact(**changes):
    artifact = {"expired": False, "created_at": "2026-12-28T00:00:00Z", "workflow_run": {"id": 7, "repository_id": 1, "head_repository_id": 1}}
    artifact.update(changes)
    return artifact


def _ask(core, package, artifact=None, run=None, recorded=None):
    root, head = core
    tree = _git(root, "rev-parse", "%s^{tree}" % head)
    asked = []

    def api(path):
        asked.append(path)
        if "artifacts?name=" in path:
            assert path == "repos/%s/actions/artifacts?name=round-core-%s&per_page=100" % (REPO, tree)
            return {"artifacts": [] if artifact == "none" else [artifact or _artifact()]}
        return run or _run()

    def download(repo, run_id, name):
        return recorded if recorded is not None else _round(tree)

    return judged.pull_request(root, package, api=api, download=download), head, asked


def test_a_round_that_proved_the_tree_of_the_head_lets_the_number_rise(core, package, capsys):
    code, head, _ = _ask(core, package)
    assert code == 0
    assert "https://run/7" in capsys.readouterr().out


def test_without_a_round_the_pull_request_is_red_and_prints_the_command(core, package, capsys):
    code, head, _ = _ask(core, package, artifact="none")
    out = capsys.readouterr().out
    assert code == 1
    assert "no round of %s has run on the core tree" % REPO in out
    assert "gh workflow run tests.yml -R %s --ref main -f core_ref=%s" % (REPO, head) in out


@pytest.mark.parametrize("why, artifact, run, changes", [
    ("has expired", _artifact(expired=True), None, {}),
    ("a fork", _artifact(workflow_run={"id": 7, "repository_id": 1, "head_repository_id": 2}), None, {}),
    ("a fork", None, _run(head_repository={"full_name": "somebody/playwright"}), {}),
    ("not of .github/workflows/tests.yml", None, _run(path=".github/workflows/other.yml"), {}),
    ("was started by push", None, _run(event="push"), {}),
    ("did not end with success", None, _run(conclusion="failure"), {}),
    ("ran on the core tree", None, None, {"core_tree": "e" * 40}),
    ("not on the published one", None, None, {"engine": {"tag": "firefox-80", "source": "candidate", "assets": {}}}),
    ("other archives", None, None, {"engine": {"tag": "firefox-80", "source": "published", "assets": {"one.zip": "9" * 64}}}),
    ("another list or judge", None, None, {"lists": {}}),
    ("has format", None, None, {"format": 2}),
])
def test_a_round_that_does_not_prove_this_core_is_refused_and_says_why(core, package, capsys, why, artifact, run, changes):
    root, head = core
    tree = _git(root, "rev-parse", "%s^{tree}" % head)
    code, _, _ = _ask(core, package, artifact=artifact, run=run, recorded=_round(tree, **changes))
    assert code == 1
    assert why in capsys.readouterr().out


def test_a_pull_request_that_keeps_the_number_asks_for_nothing(tmp_path, package, capsys):
    root = tmp_path / "quiet"
    root.mkdir()
    _git(root, "init", "--quiet", "-b", "main")
    _write(root, 1)
    _commit(root, "base")
    _git(root, "checkout", "--quiet", "-b", "pr")
    (root / "README.md").write_text("x\n", encoding="utf-8")
    _commit(root, "docs")
    _git(root, "checkout", "--quiet", "main")
    _git(root, "merge", "--quiet", "--no-ff", "-m", "merge", "pr")

    def never(*args):
        raise AssertionError("nothing is asked")

    assert judged.pull_request(root, package, api=never, download=never) == 0
    assert "stays 80.1.0" in capsys.readouterr().out


def test_an_engine_port_raises_the_number_too(tmp_path, package):
    root = tmp_path / "port"
    root.mkdir()
    _git(root, "init", "--quiet", "-b", "main")
    _write(root, 1)
    before = _commit(root, "base")
    _write(root, 1, seal=dict(SEAL, tag="firefox-81"))
    after = _commit(root, "port")
    assert judged.number_of(before, root) == "80.1.0"
    assert judged.number_of(after, root) == "81.1.0"


def test_a_package_main_without_the_reader_of_its_lists_stops_the_publication(core, tmp_path):
    root, head = core
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit) as stop:
        judged.ask(head, root, empty, api=None, download=None)
    assert "no scripts/ci_round.py" in str(stop.value)


def test_the_promotion_passes_with_a_round_of_the_package_on_the_commit_that_goes_out(core, package, capsys):
    root, head = core
    tree = _git(root, "rev-parse", "%s^{tree}" % head)
    assert judged.ask(head, root, package, api=lambda path: {"artifacts": [_artifact()]} if "artifacts?name=" in path else _run(),
                      download=lambda *a: _round(tree)) == 0
    assert "https://run/7" in capsys.readouterr().out


# ---------------------------------------------------------------- where the two workflows ask

def _jobs(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))["jobs"]


#: The step of ci.yml: the question on a pull request; the merge queue and a push are not asked (the pull request was, and publish.yml
#: asks again for the tree that goes out); another event is an error.
CI_ASKS = '''case "$EVENT" in
  pull_request) python scripts/ci_package_round.py pull-request --package package-main ;;
  merge_group | push) echo "asked of the pull request, and asked again by publish.yml for the tree that goes out" ;;
  *) echo "::error::unexpected event $EVENT"; exit 1 ;;
esac'''


def wiring_problems(ci, publish) -> list[str]:
    """Why a number could rise, or a core go out, without the round having been asked, or []."""
    out = []
    for where, job, run, mode, only in (
            ("ci.yml", ci.get("package-round"), CI_ASKS, "pull-request --package package-main", None),
            ("publish.yml", publish.get("gate"),
             'python scripts/ci_package_round.py publish --sha "${{ needs.already-published.outputs.sha }}" --package package-main',
             'publish --sha "${{ needs.already-published.outputs.sha }}" --package package-main',
             "steps.asked.outputs.asked == 'yes' && needs.already-published.outputs.present != 'yes'")):
        steps = (job or {}).get("steps") or []
        asked = [s for s in steps if str(s.get("run", "")).strip() == run]
        if len(asked) != 1:
            out.append(f"{where} does not ask the round ({mode})")
            continue
        if asked[0].get("if") != only or asked[0].get("continue-on-error") or (job or {}).get("if") or (job or {}).get("continue-on-error"):
            out.append(f"{where}: the question is not asked whenever {only}, or its red does not count")
        env = asked[0].get("env") or {}
        if env.get("GH_TOKEN") != "${{ github.token }}" or (where == "ci.yml" and env.get("EVENT") != "${{ github.event_name }}"):
            out.append(f"{where}: the step has no token to read the runs of the package, or not the event")
        mains = [s for s in steps if (s.get("with") or {}).get("path") == "package-main"]
        if (len(mains) != 1 or (mains[0].get("with") or {}).get("repository") != "oss-invisible/playwright"
                or (mains[0].get("with") or {}).get("ref") != "main" or mains[0].get("if") != only or steps.index(mains[0]) > steps.index(asked[0])):
            out.append(f"{where}: the list and the judge are not read from the package's main")
    return out


def test_the_pull_request_and_the_promotion_both_ask_the_round():
    assert wiring_problems(_jobs("ci.yml"), _jobs("publish.yml")) == []


def test_a_workflow_that_does_not_ask_the_round_is_caught():
    def step(jobs, job):
        return next(s for s in jobs[job]["steps"] if "ci_package_round.py" in str(s.get("run", "")))

    ci, publish = _jobs("ci.yml"), _jobs("publish.yml")
    del ci["package-round"]
    assert any("ci.yml does not ask" in p for p in wiring_problems(ci, publish))
    ci, publish = _jobs("ci.yml"), _jobs("publish.yml")
    step(publish, "gate")["run"] += " || true"
    ci2 = _jobs("ci.yml")
    step(ci2, "package-round")["run"] = step(ci2, "package-round")["run"].replace("package-main ;;", "package-main || true ;;")
    assert any("ci.yml does not ask" in p for p in wiring_problems(ci2, _jobs("publish.yml")))
    assert any("publish.yml does not ask" in p for p in wiring_problems(ci, publish))
    ci, publish = _jobs("ci.yml"), _jobs("publish.yml")
    step(ci, "package-round")["continue-on-error"] = True
    assert any("its red does not count" in p for p in wiring_problems(ci, publish))
    ci, publish = _jobs("ci.yml"), _jobs("publish.yml")
    next(s for s in ci["package-round"]["steps"] if (s.get("with") or {}).get("path") == "package-main")["with"]["ref"] = "${{ github.head_ref }}"
    assert any("from the package's main" in p for p in wiring_problems(ci, publish))
