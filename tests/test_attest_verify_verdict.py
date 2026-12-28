"""attest-verdict signs only a green report; verify-verdict is red for each field that does not match."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

pytestmark = pytest.mark.unit

ACTIONS = Path(__file__).resolve().parents[1] / ".github" / "actions"


def load(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ACTIONS / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


a = load("attest-verdict/attest.py", "attest_verdict")
v = load("verify-verdict/verify.py", "verify_verdict")

ENV = {"GITHUB_RUN_ID": "7", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_REPOSITORY": "o/r", "GITHUB_EVENT_NAME": "push",
       "GITHUB_REF": "refs/heads/engine/firefox-79", "GITHUB_SHA": "c" * 40,
       "GITHUB_WORKFLOW_REF": "o/r/.github/workflows/ci.yml@refs/heads/engine/firefox-79"}
REPORT = {"green": True, "wrong": [], "run_id": "7", "attempt": 1, "proof_count": 1,
          "proofs": [{"name": "tests", "conclusion": "success", "preparation": False}]}
ENGINE = {"tag": "firefox-79", "seal_sha256": "s" * 64, "archives": {"linux.tar.gz": "l" * 64}}
FILES = {"p.whl": "w" * 64}


def signed():
    predicate = a.build(REPORT, ENV, "p", "79.0.0", FILES, ENGINE, "t" * 40, {})[0]
    cert = {"sourceRepositoryURI": "https://github.com/o/r", "buildConfigURI": "https://github.com/o/r/.github/workflows/ci.yml@refs/heads/x",
            "buildTrigger": "push", "sourceRepositoryRef": ENV["GITHUB_REF"], "sourceRepositoryDigest": "c" * 40,
            "runInvocationURI": "https://github.com/o/r/actions/runs/7/attempts/1"}
    return {"statement": {"predicateType": v.PREDICATE_TYPE, "predicate": predicate}, "signature": {"certificate": cert}}


EXPECT = {"repo": "o/r", "workflow": ".github/workflows/ci.yml", "tree": "t" * 40, "events": ["push", "merge_group"],
          "refs": ["refs/heads/engine/firefox-*"], "engine_tag": "firefox-79", "engine": {"linux.tar.gz": "l" * 64, "seal.json": "s" * 64}}


def wrong(result=None, digest="w" * 64, tree_of=lambda c: "t" * 40, **expect):
    return v.problems(result or signed(), {**EXPECT, **expect}, "p.whl", digest, tree_of)


def test_what_was_signed_verifies():
    assert wrong() == []


@pytest.mark.parametrize("change,field", [
    ({"digest": "x" * 64}, "file p.whl"),
    ({"tree": "u" * 40}, "tree"),
    ({"tree_of": lambda c: "u" * 40}, "tree of the commit"),
    ({"workflow": ".github/workflows/other.yml"}, "workflow"),
    ({"events": ["merge_group"]}, "event"),
    ({"refs": ["refs/heads/main"]}, "ref"),
    ({"repo": "o/other"}, "repo"),
    ({"engine": {"linux.tar.gz": "x" * 64, "seal.json": "s" * 64}}, "engine linux.tar.gz"),
    ({"engine": {"linux.tar.gz": "l" * 64, "seal.json": "x" * 64}}, "engine seal.json"),
    ({"engine_tag": "firefox-80"}, "engine tag"),
])
def test_each_mismatch_is_red_and_named(change, field):
    assert any(line.startswith(field + ":") for line in wrong(**change)), wrong(**change)


@pytest.mark.parametrize("key,field", [("sourceRepositoryDigest", "commit"), ("runInvocationURI", "run_id"), ("buildTrigger", "event"),
                                       ("sourceRepositoryRef", "ref"), ("buildConfigURI", "workflow")])
def test_a_predicate_that_disagrees_with_the_certificate_is_red(key, field):
    result = copy.deepcopy(signed())
    result["signature"]["certificate"][key] = "https://elsewhere"
    assert any(line.startswith(field + ":") for line in wrong(result))


def _merged(tree="t" * 40, parents=("b" * 40, "e" * 40), base="main", compare="ahead"):
    """What GitHub says of the merge a pull request's run executed, keyed by the path asked for."""
    return {"repos/o/r/git/commits/" + "9" * 40: {"tree": {"sha": tree}, "parents": [{"sha": p} for p in parents]},
            "repos/o/r/pulls/1": {"base": {"ref": base, "repo": {"full_name": "o/r"}}},
            "repos/o/r/compare/%s...main?per_page=1" % ("b" * 40): {"status": compare}}


CALLED = [{"path": "o/r/.github/workflows/short.yml@" + "9" * 40, "ref": "refs/pull/1/merge", "sha": "9" * 40}]


def _standing_on(reused, run=None, github=None):
    """The signed verdict of a round that reused `reused`, and what GitHub says of a run."""
    result = signed()
    result["statement"]["predicate"]["inputs"] = {"reused": reused}
    said = {"head_commit": {"tree_id": "t" * 40}, "head_repository": {"full_name": "o/r"}, "conclusion": "success",
            "path": ".github/workflows/ci.yml", "event": "pull_request", "head_sha": "e" * 40, "referenced_workflows": CALLED, **(run or {})}
    answers = _merged() if github is None else github
    return v.problems(result, EXPECT, "p.whl", "w" * 64, lambda c: "t" * 40, lambda run_id: said if run_id == 5 else {},
                      lambda path: answers.get(path, {}))


def test_a_verdict_that_reused_a_run_of_the_same_tree_verifies():
    assert _standing_on([{"run": 5, "tree": "t" * 40}]) == [] and _standing_on([]) == []


@pytest.mark.parametrize("reused, run", [
    ([{"run": 5, "tree": "u" * 40}], None),                                   # it names another tree
    ([{"run": 5, "tree": "t" * 40}], {"head_commit": {"tree_id": "u" * 40}}),  # GitHub says the run was of another tree
    ([{"run": 5, "tree": "t" * 40}], {"head_repository": {"full_name": "someone/r"}}),
    ([{"run": 5, "tree": "t" * 40}], {"conclusion": "failure"}),
    ([{"run": 5, "tree": "t" * 40}], {"path": ".github/workflows/other.yml"}),
    ([{"run": 5, "tree": "t" * 40}], {"event": "push"}),                       # only a pull request or the queue gives a verdict to reuse
    ([{"run": 5, "tree": "t" * 40}], {"event": "workflow_dispatch"}),
    ([{"run": 5, "tree": "t" * 40}], {"event": "pull_request_target"}),
    ([{"run": 5, "tree": "t" * 40}], {"event": None}),
    ([{"run": True, "tree": "t" * 40}], None),
    (False, None),                                                             # empty in another shape is not "nothing reused"
    ({}, None),
    ("", None),
    ([{"run": 6, "tree": "t" * 40}], None),                                    # a run GitHub does not give
    ([{"run": "5", "tree": "t" * 40}], None),
    ([{"tree": "t" * 40}], None),
    ("5", None),
])
def test_a_verdict_that_reused_anything_else_is_red(reused, run):
    assert any(line.startswith("reused:") for line in _standing_on(reused, run)), _standing_on(reused, run)


def test_a_verdict_that_reused_a_run_of_the_merge_queue_verifies_without_a_merge_to_ask_about():
    queued = {"event": "merge_group", "head_branch": "gh-readonly-queue/main/pr-1-abc", "referenced_workflows": []}
    assert _standing_on([{"run": 5, "tree": "t" * 40}], queued, {}) == []


@pytest.mark.parametrize("run, github", [
    (None, _merged(base="release/x")),                          # the twin pull request: the same head, toward another branch
    (None, _merged(tree="u" * 40)),                             # the merge that ran is another tree than the head's
    (None, _merged(parents=("b" * 40, "1" * 40))),
    (None, _merged(compare="diverged")),
    (None, {}),                                                 # GitHub does not say
    ({"referenced_workflows": []}, None),
    ({"event": "merge_group", "head_branch": "gh-readonly-queue/release/80.x/pr-1-abc"}, None),
    ({"event": "merge_group", "head_branch": None}, None),
    ({"referenced_workflows": [{**CALLED[0], "ref": None}]}, None),
])
def test_a_verdict_that_reused_a_pull_request_not_merged_toward_main_as_this_tree_is_red(run, github):
    wrong_ones = _standing_on([{"run": 5, "tree": "t" * 40}], run, github)
    assert any(line.startswith("reused:") for line in wrong_ones), wrong_ones


@pytest.mark.parametrize("base, code", [("main", 0), ("release/x", 1)])
def test_the_step_asks_github_for_the_merge_a_reused_pull_request_ran(tmp_path, monkeypatch, base, code):
    result = signed()
    result["statement"]["predicate"]["inputs"] = {"reused": [{"run": 5, "tree": "t" * 40}]}
    wheel = tmp_path / "p.whl"
    wheel.write_bytes(b"x")
    result["statement"]["predicate"]["package"] = {"files": {"p.whl": v.sha256(wheel)}}
    said = {"head_commit": {"tree_id": "t" * 40}, "head_repository": {"full_name": "o/r"}, "conclusion": "success",
            "path": ".github/workflows/ci.yml", "event": "pull_request", "head_sha": "e" * 40, "referenced_workflows": CALLED}
    answers = {**_merged(base=base), "repos/o/r/actions/runs/5": said}

    def run(command, **_):
        if command[1] == "attestation":
            return SimpleNamespace(returncode=0, stdout=json.dumps([{"verificationResult": result}]), stderr="")
        if command[2].startswith("repos/o/r/git/commits/" + "c" * 40):
            return SimpleNamespace(returncode=0, stdout="t" * 40, stderr="")
        return SimpleNamespace(returncode=0, stdout=json.dumps(answers[command[2]]), stderr="")

    env = {"VERIFY_REPO": "o/r", "VERIFY_WORKFLOW": ".github/workflows/ci.yml", "VERIFY_TREE": "t" * 40, "VERIFY_EVENTS": "push,merge_group",
           "VERIFY_REFS": "refs/heads/engine/firefox-*", "VERIFY_ENGINE_TAG": "firefox-79", "VERIFY_FILES": str(wheel),
           "VERIFY_ENGINE": "%s linux.tar.gz\n%s seal.json" % ("l" * 64, "s" * 64), "VERIFY_OUT": str(tmp_path / "predicate.json")}
    assert v.main(env, run) == code


def test_a_verdict_that_reused_is_red_for_a_caller_that_cannot_ask_for_the_run():
    result = signed()
    result["statement"]["predicate"]["inputs"] = {"reused": [{"run": 5, "tree": "t" * 40}]}
    assert any(line.startswith("reused:") for line in wrong(result))


def test_a_pull_request_is_refused_even_when_allowed():
    result = signed()
    result["statement"]["predicate"]["event"] = result["signature"]["certificate"]["buildTrigger"] = "pull_request"
    assert any(line.startswith("event:") for line in wrong(result, events=["pull_request"]))


@pytest.mark.parametrize("report", [{**REPORT, "green": False}, {**REPORT, "run_id": "8"}, {**REPORT, "attempt": 2}, {**REPORT, "proof_count": 2}])
def test_nothing_is_signed_without_the_green_report_of_this_run(report):
    with pytest.raises(a.Red):
        a.build(report, ENV, "p", "79.0.0", FILES, ENGINE, "t" * 40, {})


def test_the_engine_signs_the_seal_and_every_archive_of_it(tmp_path):
    seal = tmp_path / "seal.json"
    seal.write_text(json.dumps({"tag": "firefox-79", "assets": {"linux.tar.gz": {"sha256": "l" * 64}}}), encoding="utf-8")
    engine = a.engine_block(seal, "firefox-79")
    subjects = a.build(REPORT, ENV, "", "", {}, engine, "t" * 40, {})[1]
    assert subjects == {"seal.json": hashlib.sha256(seal.read_bytes()).hexdigest(), "linux.tar.gz": "l" * 64}
    assert v.expected_engine(str(seal), "") == {"seal.json": subjects["seal.json"], "linux.tar.gz": "l" * 64}
    with pytest.raises(a.Red):
        a.engine_block(seal, "firefox-78")


@pytest.mark.parametrize("name", ["attest-verdict", "verify-verdict"])
def test_no_description_holds_an_expression_and_every_action_is_cited_by_commit(name):
    action = yaml.safe_load((ACTIONS / name / "action.yml").read_text(encoding="utf-8"))
    for block in ("inputs", "outputs"):
        assert all("${{" not in one["description"] for one in action.get(block, {}).values())
    for step in action["runs"]["steps"]:
        if "uses" in step:
            assert len(step["uses"].split("@")[1]) == 40
