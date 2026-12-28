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


#: The reader of the fake package, with the shape of the real one: the git object of each listed file at the commit asked.
READER = """import subprocess

def lists_of(commit, root):
    return {p: subprocess.run(["git", "-C", str(root), "rev-parse", "%s:%s" % (commit, p)], check=True, capture_output=True,
                              text=True).stdout.strip() for p in ("ci/required-suites.json", "scripts/ci_verdict.py")}
"""


#: The upload of the record of a round, as tests.yml of the package writes it.
ROUND_WORKFLOW = """jobs:
  round:
    steps:
      - uses: actions/upload-artifact
        with:
          name: round-core-${{ steps.proved.outputs.core_tree }}
"""


def _package_files(root, judge, workflow=ROUND_WORKFLOW):
    for path, text in (("scripts/ci_round.py", READER), ("scripts/ci_verdict.py", judge), ("ci/required-suites.json", "[]\n"),
                       (".github/workflows/tests.yml", workflow)):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")


@pytest.fixture
def package(tmp_path):
    """A shallow checkout of the package's main, whose origin is the repository of the package."""
    origin = tmp_path / "package-origin"
    origin.mkdir()
    _git(origin, "init", "--quiet", "-b", "main")
    _package_files(origin, "# the judge of main\n")
    _commit(origin, "main")
    root = tmp_path / "package"
    subprocess.run(["git", "clone", "--quiet", "--depth=1", origin.as_uri(), str(root)], check=True, capture_output=True)
    return root


def _at(root, commit):
    """(the tree of a commit of the package, the list and judge it holds)."""
    return (_git(root, "rev-parse", commit + "^{tree}"),
            {p: _git(root, "rev-parse", "%s:%s" % (commit, p)) for p in ("ci/required-suites.json", "scripts/ci_verdict.py")})


def _line(package, name, judge="# the judge of the line\n", workflow=ROUND_WORKFLOW):
    """A branch of the package's origin that the checkout has not fetched: (its tree, its list and judge)."""
    origin = package.parent / "package-origin"
    _git(origin, "checkout", "--quiet", "-b", name, "main")
    _package_files(origin, judge, workflow)
    (origin / "LINE").write_text(name + "\n", encoding="utf-8")
    _commit(origin, name)
    found = _at(origin, "HEAD")
    _git(origin, "checkout", "--quiet", "main")
    return found


def _round(tree, package, **changes):
    package_tree, lists = _at(package, "HEAD")
    recorded = {"format": 1, "package_tree": package_tree, "core_sha": "d" * 40, "core_tree": tree, "lists": lists,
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
        said = run or _run()
        if "head_commit" not in said:  # a faithful run: GitHub says it ran the very tree its round names
            said = dict(said, head_commit={"tree_id": download(None, None, None).get("package_tree")})
        return said

    def download(repo, run_id, name):
        return recorded if recorded is not None else _round(tree, package)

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
    code, _, _ = _ask(core, package, artifact=artifact, run=run, recorded=_round(tree, package, **changes))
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
    ran = _run(head_commit={"tree_id": _at(package, "HEAD")[0]})
    assert judged.ask(head, root, package, api=lambda path: {"artifacts": [_artifact()]} if "artifacts?name=" in path else ran,
                      download=lambda *a: _round(tree, package)) == 0
    assert "https://run/7" in capsys.readouterr().out


# ---------------------------------------------------------------- the tree of the package the round ran on

def _tree(core):
    root, head = core
    return _git(root, "rev-parse", "%s^{tree}" % head)


def test_a_green_round_of_a_package_pull_request_that_was_never_merged_is_refused(core, package, capsys):
    code, head, _ = _ask(core, package, recorded=_round(_tree(core), package, package_tree="c" * 40))
    out = capsys.readouterr().out
    assert code == 1
    assert "it ran on the package tree %s, which is not main of the package (%s)" % ("c" * 40, _at(package, "HEAD")[0]) in out
    assert "gh workflow run tests.yml -R %s --ref main -f core_ref=%s" % (REPO, head) in out
    assert "--ref release/80.x" not in out


def test_a_round_on_the_head_of_the_release_line_of_the_engine_proves_it_with_the_lists_of_that_line(core, package, capsys):
    tree, lists = _line(package, "release/80.x")
    code, _, _ = _ask(core, package, recorded=_round(_tree(core), package, package_tree=tree, lists=lists))
    assert code == 0
    assert "https://run/7" in capsys.readouterr().out


def test_a_round_on_the_release_line_judged_with_the_lists_of_main_is_refused(core, package, capsys):
    tree, _ = _line(package, "release/80.x")
    code, _, _ = _ask(core, package, recorded=_round(_tree(core), package, package_tree=tree))
    assert code == 1
    assert "another list or judge than release/80.x of the package has now" in capsys.readouterr().out


def test_a_round_on_the_line_of_another_engine_is_refused_and_both_commands_are_printed(core, package, capsys):
    other, lists = _line(package, "release/79.x")
    _line(package, "release/80.x", judge="# the judge of 80\n")
    code, head, _ = _ask(core, package, recorded=_round(_tree(core), package, package_tree=other, lists=lists))
    out = capsys.readouterr().out
    assert code == 1
    assert "which is not main of the package" in out and "nor release/80.x" in out
    for ref in ("main", "release/80.x"):
        assert "gh workflow run tests.yml -R %s --ref %s -f core_ref=%s" % (REPO, ref, head) in out


def test_the_head_of_the_line_is_read_when_it_is_asked(core, package, capsys):
    before, lists = _line(package, "release/80.x")
    origin = package.parent / "package-origin"
    _git(origin, "checkout", "--quiet", "release/80.x")
    (origin / "LINE").write_text("moved\n", encoding="utf-8")
    _commit(origin, "the line moved")
    _git(origin, "checkout", "--quiet", "main")
    code, _, _ = _ask(core, package, recorded=_round(_tree(core), package, package_tree=before, lists=lists))
    assert code == 1
    assert "it ran on the package tree %s" % before in capsys.readouterr().out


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


REPLAY_ONLY = "steps.asked.outputs.asked == 'yes' && inputs.dry_run && inputs.replay"


def wiring_problems(ci, publish) -> list[str]:
    """Why a number could rise, or a core go out, without the round having been asked, or []."""
    out = []
    for where, job, run, mode, only, walked in (
            ("ci.yml", ci.get("package-round"), CI_ASKS, "pull-request --package package-main", None, None),
            ("publish.yml", publish.get("gate"),
             'python scripts/ci_package_round.py publish --sha "${{ needs.already-published.outputs.sha }}" --package package-main',
             'publish --sha "${{ needs.already-published.outputs.sha }}" --package package-main',
             "steps.asked.outputs.asked == 'yes' && needs.already-published.outputs.present != 'yes'",
             "steps.asked.outputs.asked == 'yes' && (needs.already-published.outputs.present != 'yes' || (inputs.dry_run && inputs.replay))")):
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
                or (mains[0].get("with") or {}).get("ref") != "main" or mains[0].get("if") != walked or steps.index(mains[0]) > steps.index(asked[0])):
            out.append(f"{where}: the list and the judge are not read from the package's main")
        if where == "publish.yml":
            replayed = [s for s in steps if str(s.get("run", "")).strip() == run + " --report"]
            if len(replayed) != 1 or replayed[0].get("if") != REPLAY_ONLY:
                out.append(f"{where}: a replay does not walk the question, or the answer that does not stop runs outside a replay")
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
    ci, publish = _jobs("ci.yml"), _jobs("publish.yml")
    next(s for s in publish["gate"]["steps"] if str(s.get("run", "")).endswith("--report"))["if"] = "steps.asked.outputs.asked == 'yes'"
    assert any("outside a replay" in p for p in wiring_problems(ci, publish))
    ci, publish = _jobs("ci.yml"), _jobs("publish.yml")
    step(publish, "gate")["run"] += " --report"
    assert any("publish.yml does not ask" in p for p in wiring_problems(ci, publish))


@pytest.mark.parametrize("flags,answer,code", [
    ([], 1, 1), (["--report"], 1, 0), (["--report"], 0, 0), ([], 0, 0),
])
def test_only_a_replay_goes_on_without_a_round(monkeypatch, capsys, flags, answer, code):
    monkeypatch.setattr(judged, "ask", lambda sha, root, package: answer)
    assert judged.main(["publish", "--sha", "a" * 40, "--package", "package-main", *flags]) == code
    assert ("reported, not judged" in capsys.readouterr().out) == (flags == ["--report"] and answer == 1)


def test_a_replay_is_still_red_when_the_question_cannot_be_walked(monkeypatch):
    def broken(sha, root, package):
        raise SystemExit("::error::the package's main has no scripts/ci_round.py")

    monkeypatch.setattr(judged, "ask", broken)
    with pytest.raises(SystemExit):
        judged.main(["publish", "--sha", "a" * 40, "--package", "package-main", "--report"])


def test_the_round_of_a_pull_request_cannot_be_only_reported(capsys):
    with pytest.raises(SystemExit) as stop:
        judged.main(["pull-request", "--package", "package-main", "--report"])
    assert stop.value.code == 2


# ---------------------------------------------------------------- the ways past the question

@pytest.mark.parametrize("ran", ["e" * 40, None])
def test_a_round_that_names_a_tree_github_did_not_run_is_refused(core, package, capsys, ran):
    """The round writes its own record: a run of a branch whose tests.yml was rewritten can name the tree of main in it. The tree GitHub
    says the run ran is the one that counts."""
    run = _run(head_commit={"tree_id": ran} if ran else None)
    code, _, _ = _ask(core, package, run=run)
    assert code == 1
    assert "GitHub says the run ran the tree %s, not the %s its round.json names" % (ran, _at(package, "HEAD")[0]) in capsys.readouterr().out


@pytest.mark.parametrize("missing", [{"package_tree": None}, {"core_tree": None}, {"lists": None}, {"lists": {}}, {"engine": None}, {"format": None}])
def test_a_round_with_a_part_left_empty_is_refused(core, package, capsys, missing):
    code, _, _ = _ask(core, package, recorded=_round(_tree(core), package, **missing))
    assert code == 1, capsys.readouterr().out


def test_a_publication_asks_the_round_even_when_the_number_did_not_move(core, package, capsys):
    """A pull request that keeps the number is asked nothing; the publication of the same commit is."""
    root, head = core
    assert judged.ask(head, root, package, api=lambda path: {"artifacts": []}, download=None) == 1
    assert "no round of the package proved this core" in capsys.readouterr().out


def test_a_round_of_a_pull_request_is_refused_even_with_the_tree_of_main(core, package, capsys):
    """The tree GitHub gives for a pull request is the one of its head, and the workflow that ran is the one of the merge with the
    base: a pull request into a branch whose tests.yml was rewritten, with main plus an empty commit as its head, shows the tree of
    main and ran other code."""
    code, _, _ = _ask(core, package, run=_run(event="pull_request"))
    assert code == 1
    assert "it was started by pull_request, not by one of merge_group, workflow_dispatch" in capsys.readouterr().out


def test_a_round_of_the_merge_queue_of_the_package_proves_the_core(core, package, capsys):
    code, _, _ = _ask(core, package, run=_run(event="merge_group"))
    assert code == 0
    assert "https://run/7" in capsys.readouterr().out


def test_no_command_is_printed_for_a_line_that_records_no_round_and_the_red_says_why(core, package, capsys):
    """A round started on such a line runs for an hour and leaves nothing this gate can read."""
    _line(package, "release/80.x", workflow="jobs: {}\n")
    code, head, _ = _ask(core, package, artifact="none")
    out = capsys.readouterr().out
    assert code == 1
    assert "release/80.x of the package records no round" in out
    assert "gh workflow run tests.yml -R %s --ref main -f core_ref=%s" % (REPO, head) in out
    assert "--ref release/80.x" not in out
