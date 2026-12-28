"""The publication asks the three packages that pin the core to take the new version and waits for them (scripts/ci_follow.py)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ci_follow as judged  # noqa: E402

pytestmark = pytest.mark.unit

TOKEN = {"GH_TOKEN": "t"}


def _api(conclusions, asked, refused=()):
    """A GitHub in which the run of each repository ends with `conclusions[repo]` (None: it never ends)."""
    def api(path, body=None):
        asked.append((path, body))
        repo = path.split("/")[2]
        if path.endswith("/dispatches"):
            if repo in refused:
                raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 403: Resource not accessible by integration")
            return {"workflow_run_id": 11}
        if conclusions.get(repo) is None:
            return {"status": "in_progress"}
        return {"status": "completed", "conclusion": conclusions[repo], "html_url": "https://run/" + repo}

    return api


ALL_GREEN = {"playwright": "success", "selenium": "success", "puppeteer": "success"}


def test_the_three_are_asked_with_the_version_just_published(capsys):
    asked = []
    assert judged.main(["--expect", "80.1.0"], env=TOKEN, api=_api(ALL_GREEN, asked)) == 0
    dispatched = [(path, body) for path, body in asked if path.endswith("/dispatches")]
    assert dispatched == [("repos/oss-invisible/%s/actions/workflows/core-follow.yml/dispatches" % repo,
                           {"ref": "main", "inputs": {"expect": "80.1.0"}, "return_run_details": True})
                          for repo in ("playwright", "selenium", "puppeteer")]
    assert "puppeteer: followed" in capsys.readouterr().out


def test_without_the_token_of_the_app_nothing_starts_and_the_commands_are_printed(capsys):
    def never(*args):
        raise AssertionError("nothing is asked without a token")

    assert judged.main(["--expect", "80.1.0"], env={"GH_TOKEN": ""}, api=never) == 1
    out = capsys.readouterr().out
    for repo in ("playwright", "selenium", "puppeteer"):
        assert "launch core-follow by hand: gh workflow run core-follow.yml -R oss-invisible/%s -f expect=80.1.0" % repo in out


def test_one_that_fails_makes_the_job_red_and_the_others_are_still_waited_for(capsys):
    asked = []
    conclusions = dict(ALL_GREEN, selenium="failure")
    assert judged.main(["--expect", "80.1.0"], env=TOKEN, api=_api(conclusions, asked)) == 1
    out = capsys.readouterr().out
    assert "selenium did not follow 80.1.0 (run 11 ended failure: https://run/selenium)" in out
    assert "puppeteer: followed" in out and "playwright: followed" in out


def test_one_that_cannot_be_asked_is_named_and_the_others_are_asked(capsys):
    asked = []
    assert judged.main(["--expect", "80.1.0"], env=TOKEN, api=_api(ALL_GREEN, asked, refused={"playwright"})) == 1
    out = capsys.readouterr().out
    assert "playwright did not follow 80.1.0 (it could not be asked: HTTP 403" in out
    assert "selenium: followed" in out


def test_a_run_that_never_ends_is_red_after_the_limit():
    asked, now = [], [0.0]

    def sleep(seconds):
        now[0] += seconds

    failed = judged.follow("80.1.0", api=_api(dict(ALL_GREEN, puppeteer=None), asked), sleep=sleep, clock=lambda: now[0], limit=120)
    assert list(failed) == ["puppeteer"]
    assert "had not ended after 2 minutes" in failed["puppeteer"]


def _workflow():
    return yaml.safe_load((ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8"))


def follow_problems(spec: dict) -> list[str]:
    """The `follow` job of publish.yml: after the core is on the real index, the three are asked with the token of the App, and nothing
    of the publication waits for the answer."""
    jobs = spec["jobs"]
    job = jobs.get("follow")
    if not isinstance(job, dict):
        return ["publish.yml has no job `follow`"]
    out = []
    if job.get("needs") != ["already-published", "on-index"]:
        out.append("`follow` does not wait for the core to be on the index")
    condition = str(job.get("if", ""))
    for needle in ("!cancelled()", "needs.on-index.result == 'success'", "inputs.repository == 'pypi'"):
        if needle not in condition:
            out.append("the `if:` of `follow` lacks %s" % needle)
    if job.get("environment") != "pypi":
        out.append("the key of the App is not read from the environment `pypi`")
    steps = job.get("steps") or []
    token = next((s for s in steps if str(s.get("uses", "")).startswith("actions/create-github-app-token@")), {})
    given = token.get("with") or {}
    if (given.get("client-id") != "${{ vars.FOLLOW_CLIENT_ID }}" or given.get("private-key") != "${{ secrets.FOLLOW_APP_KEY }}"
            or given.get("owner") != "oss-invisible" or str(given.get("repositories", "")).split(",") != list(judged.REPOSITORIES)):
        out.append("the token is not the App's, for the three repositories")
    if [key for key in given if key.startswith("permission-")] != ["permission-actions"] or given.get("permission-actions") != "write":
        out.append("the token holds more, or less, than `actions: write`")
    if "vars.FOLLOW_CLIENT_ID != ''" not in str(token.get("if", "")):
        out.append("without the App the job does not reach the commands to run by hand")
    ask = next((s for s in steps if "scripts/ci_follow.py" in str(s.get("run", ""))), {})
    env = ask.get("env") or {}
    if ('--expect "$VERSION"' not in str(ask.get("run", "")) or env.get("VERSION") != "${{ needs.already-published.outputs.version }}"
            or env.get("GH_TOKEN") != "${{ steps.%s.outputs.token }}" % token.get("id") or "!cancelled()" not in str(ask.get("if", ""))):
        out.append("the three are not asked, also after a red token step, with the published version and the App's token")
    waiting = [name for name, other in jobs.items()
               if "follow" in ([other.get("needs")] if isinstance(other.get("needs"), str) else other.get("needs") or [])]
    if waiting:
        out.append("the publication waits for `follow`: %s" % waiting)
    return out


def test_publish_asks_the_three_after_the_index_and_nothing_waits_for_them():
    assert follow_problems(_workflow()) == []


def test_a_follow_job_that_could_hold_the_publication_or_hold_more_power_is_caught():
    spec = _workflow()
    spec["jobs"]["release"]["needs"] = spec["jobs"]["release"]["needs"] + ["follow"]
    assert follow_problems(spec) == ["the publication waits for `follow`: ['release']"]
    spec = _workflow()
    token = next(s for s in spec["jobs"]["follow"]["steps"] if s.get("id") == "app")
    token["with"]["permission-contents"] = "write"
    assert follow_problems(spec) == ["the token holds more, or less, than `actions: write`"]
    spec = _workflow()
    spec["jobs"]["follow"]["needs"] = ["already-published"]
    assert follow_problems(spec) == ["`follow` does not wait for the core to be on the index"]
    spec = _workflow()
    del spec["jobs"]["follow"]
    assert follow_problems(spec) == ["publish.yml has no job `follow`"]
