"""The branch round stands aside only for a pull request round that starts (scripts/ci_branch_route.py, branch.yml).

A push that no workflow runs is the failure nobody sees: GitHub starts no `pull_request` workflow for a pull request that conflicts with its
base, and a `pull_request` filter in ci.yml would leave the pull requests of the other bases without a round. Both are held here.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
REPO, SHA = "oss-invisible/core", "a" * 40


def _load():
    spec = importlib.util.spec_from_file_location("ci_branch_route_under_test", ROOT / "scripts" / "ci_branch_route.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


br = _load()


def _route(pulls: dict, branch="fix/a b", sha=SHA):
    """`pulls`: number -> list of (mergeable, head sha) answered one per question, the last one repeated."""
    waits, asked = [], []

    def get(url):
        asked.append(url)
        if "/pulls?" in url:
            return [{"number": n} for n in pulls]
        number = int(url.rsplit("/", 1)[-1])
        answers = pulls[number]
        mergeable, head = answers.pop(0) if len(answers) > 1 else answers[0]
        return {"mergeable": mergeable, "head": {"sha": head}}

    run, why = br.route(REPO, "oss-invisible", branch, sha, get, waits.append)
    return run, why, waits, asked


def test_a_branch_without_a_pull_request_runs_its_round():
    run, why, waits, asked = _route({})
    assert run is True and "no open pull request" in why and not waits
    assert asked == [f"https://api.github.com/repos/{REPO}/pulls?state=open&head=oss-invisible%3Afix%2Fa%20b&per_page=100"]


def test_a_mergeable_pull_request_covers_the_commit():
    run, why, waits, _ = _route({12: [(True, SHA)]})
    assert run is False and "#12" in why and not waits


def test_a_pull_request_in_conflict_gets_no_round_from_github_so_it_starts_here():
    run, why, waits, _ = _route({12: [(False, SHA)]})
    assert run is True and "conflicts with its base" in why and not waits


def test_one_mergeable_pull_request_of_two_is_enough():
    assert _route({12: [(False, SHA)], 13: [(True, SHA)]})[0] is False


def test_the_answer_github_has_not_computed_yet_is_waited_for():
    run, _, waits, _ = _route({12: [(None, SHA), (None, SHA), (True, SHA)]})
    assert run is False and waits == [br.WAIT, br.WAIT]


def test_the_answer_about_the_commit_before_the_push_does_not_count():
    run, _, waits, _ = _route({12: [(True, "b" * 40), (False, SHA)]})
    assert run is True and waits == [br.WAIT]


def test_no_answer_after_the_waits_starts_the_round_here():
    run, why, waits, _ = _route({12: [(None, SHA)]})
    assert run is True and "did not say" in why and waits == [br.WAIT] * (br.TRIES - 1)


def test_a_call_that_fails_is_red_and_never_no_pull_request(tmp_path, monkeypatch):
    def get(url, token):
        raise OSError("500")

    monkeypatch.setattr(br, "fetch", get)
    env = {"GH_TOKEN": "t", "REPO": REPO, "OWNER": "oss-invisible", "BRANCH": "x", "SHA": SHA, "GITHUB_OUTPUT": str(tmp_path / "out")}
    with pytest.raises(OSError):
        br.main(env)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("pulls, said", [({}, "run=true\n"), ({5: [(True, SHA)]}, "run=false\n")])
def test_the_decision_reaches_the_output(tmp_path, monkeypatch, pulls, said):
    def get(url, token):
        assert token == "t"
        return [{"number": n} for n in pulls] if "/pulls?" in url else {"mergeable": True, "head": {"sha": SHA}}

    monkeypatch.setattr(br, "fetch", get)
    env = {"GH_TOKEN": "t", "REPO": REPO, "OWNER": "oss-invisible", "BRANCH": "x", "SHA": SHA, "GITHUB_OUTPUT": str(tmp_path / "out")}
    assert br.main(env) == 0 and (tmp_path / "out").read_text(encoding="utf-8") == said


# ------------------------------------------------------------------------------------------------ the workflows


def _workflow(name: str) -> dict:
    data = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    data["on"] = data.pop(True, data.get("on"))
    return data


def unheard_bases(ci: dict) -> list[str]:
    """Why a pull request of some base would get no round of ci.yml although the branch round stood aside for it."""
    return [f"ci.yml: `pull_request` filters by `{key}`" for key in sorted((ci["on"].get("pull_request") or {}))]


def test_ci_hears_the_pull_requests_of_every_base():
    ci = _workflow("ci.yml")
    assert "pull_request" in ci["on"] and unheard_bases(ci) == []
    for filtered in ({"branches": ["main"]}, {"paths": ["src/**"]}, {"types": ["opened"]}):
        assert unheard_bases({"on": {"pull_request": filtered}}), filtered


def test_the_route_job_asks_about_the_pushed_commit():
    job = _workflow("branch.yml")["jobs"]["route"]
    step = next(s for s in job["steps"] if s.get("id") == "route")
    assert step["run"] == "python3 scripts/ci_branch_route.py"
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}", "REPO": "${{ github.repository }}", "OWNER": "${{ github.repository_owner }}",
                           "BRANCH": "${{ github.ref_name }}", "SHA": "${{ github.sha }}"}
    assert job["outputs"] == {"run": "${{ steps.route.outputs.run }}"}
    assert job["permissions"] == {"pull-requests": "read", "contents": "read"}
