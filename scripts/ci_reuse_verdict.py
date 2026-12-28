#!/usr/bin/env python3
"""A push to main reuses the verdict of the merge group run of the same commit (ci.yml, job `wrapper-job-needed`).

    ci_reuse_verdict.py     reads EVENT, REF, SHA, GITHUB_REPOSITORY and GH_TOKEN (actions: read), writes
                            `core=true|false` and `wrapper=true|false` to $GITHUB_OUTPUT and the reason to stdout

The merge queue tests the commit that becomes main, so a push of that very sha to main has been proved already and the jobs that take
long are not run again. It is read from GitHub, never assumed: a run of ci.yml of this repository, event `merge_group`, on this sha,
concluded `success`, that recorded the same key of the round as today (scripts/ci_round_key.py: images, packages, downloads; the step
writes `round-key.json` in $RUNNER_TEMP, and the merge group run uploads it as `core-round-<key>` and `wrapper-round-<key>`). The wrapper's
jobs are reused only when that run really ran them: a merge group that touched nothing of them skips them, and a push to main always asks
for them. Any other event, another ref, no key, an answer of the API that cannot be read: nothing is reused and everything runs. Tested by
tests/test_ci_reuse_verdict.py.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

API = "https://api.github.com"
WORKFLOW = "ci.yml"
#: The callers of the two wrapper jobs: a job that ran is named "<caller> / <job of the called file>"; one that was skipped is just "<caller>".
WRAPPER_CALLERS = ("wrapper-on-this-core", "wrapper-unit-on-this-core")


def fetch(url: str, token: str) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - the address is built from API
        return json.loads(response.read().decode("utf-8"))


def _queue_runs(repo: str, sha: str, get) -> list[dict]:
    answer = get(f"{API}/repos/{repo}/actions/workflows/{WORKFLOW}/runs?head_sha={sha}&event=merge_group&per_page=100")
    return [r for r in answer["workflow_runs"]
            if r.get("event") == "merge_group" and r.get("head_sha") == sha and r.get("conclusion") == "success"
            and (r.get("head_repository") or {}).get("full_name") == repo]


def _jobs(repo: str, run_id: int, get) -> list[dict]:
    jobs, page = [], 1
    while True:
        answer = get(f"{API}/repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100&page={page}")
        jobs += answer["jobs"]
        if not answer["jobs"] or len(jobs) >= answer["total_count"]:
            return jobs
        page += 1


def wrapper_ran(jobs: list[dict]) -> bool:
    """Both wrapper callers ran jobs, and every one of them succeeded."""
    for caller in WRAPPER_CALLERS:
        mine = [j for j in jobs if str(j.get("name", "")).startswith(caller + " / ")]
        if not mine or any(j.get("conclusion") != "success" for j in mine):
            return False
    return True


def recorded(repo: str, run_id: int, name: str, get) -> bool:
    """The run uploaded an artifact with this name and it is still there."""
    found = get(f"{API}/repos/{repo}/actions/runs/{run_id}/artifacts?name={name}&per_page=100")["artifacts"]
    return any(a.get("name") == name and not a.get("expired") for a in found)


def decide(event: str, ref: str, sha: str, repo: str, get, keys: dict) -> tuple[bool, bool, str]:
    """(reuse the core's jobs, reuse the wrapper's jobs, why). `keys` holds today's key of the round, of the core and of the wrapper."""
    if event != "push" or ref != "refs/heads/main":
        return False, False, f"a {event} of {ref} is not a push to main: everything runs"
    core_key, wrapper_key = keys.get("core") or "", keys.get("wrapper") or ""
    if not core_key:
        return False, False, "no key of the round today (the step before says why): everything runs"
    try:
        runs = _queue_runs(repo, sha, get)
        if not runs:
            return False, False, f"no green merge group run of {WORKFLOW} on {sha}: everything runs"
        same = [r for r in runs if recorded(repo, r["id"], f"core-round-{core_key}", get)]
        if not same:
            return False, False, (f"the merge group run of {sha} recorded another key than today's (an image, a package or a download "
                                  f"changed): everything runs")
        run = max(same, key=lambda r: r["id"])
        wrapper = bool(wrapper_key) and wrapper_ran(_jobs(repo, run["id"], get)) and recorded(repo, run["id"], f"wrapper-round-{wrapper_key}", get)
    except Exception as err:  # an answer that cannot be read proves nothing: run everything, and say why
        return False, False, f"the merge group runs of {sha} could not be read ({type(err).__name__}: {err}): everything runs"
    said = "and the wrapper's" if wrapper else "but not the wrapper's (it did not run them, or their key changed): those run here"
    return True, wrapper, f"run {run.get('html_url', run['id'])} of the merge queue tested {sha}: the core's verdict is reused, {said}"


def round_key(env) -> dict:
    """Today's key of the round, as the step before wrote it; absent or unreadable is no key."""
    path = env.get("ROUND_KEY") or os.path.join(env.get("RUNNER_TEMP", ""), "round-key.json")
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def main() -> int:
    env = os.environ
    repo, token = env.get("GITHUB_REPOSITORY", ""), env.get("GH_TOKEN", "")
    core, wrapper, why = decide(env.get("EVENT", ""), env.get("REF", ""), env.get("SHA", ""), repo, lambda url: fetch(url, token), round_key(env))
    print(why)
    out = env.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as handle:
            handle.write(f"core={'true' if core else 'false'}\nwrapper={'true' if wrapper else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
