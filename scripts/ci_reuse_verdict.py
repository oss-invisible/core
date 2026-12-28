#!/usr/bin/env python3
"""The merge queue and a push to main reuse a verdict already given on the same whole tree (ci.yml, job `wrapper-job-needed`).

    ci_reuse_verdict.py     reads EVENT, REF, SHA, GITHUB_REPOSITORY and GH_TOKEN (actions: read), writes `core=true|false`,
                            `wrapper=true|false` and `reused=<the runs it stands on, JSON>` to $GITHUB_OUTPUT and the reason to stdout

A pull request up to date with main is tested on the tree the merge queue builds, and the queue on the commit that becomes main, so the jobs
that take long are not run again. It is read from GitHub, never assumed. A run is reused only if all of this is true of it: it is a run of
ci.yml of this repository (never of a fork), of a pull request or of the merge queue, concluded `success`, on a commit whose whole tree is
today's (so the workflows that judged it are the ones judging now); a pull request's run executes the merge of its head with its base, so that
merge too is of today's tree, of a pull request toward main (`merge_fault` of .github/actions/verify-verdict/verify.py, all asked of GitHub;
no answer, no reuse); it recorded today's key of the round (scripts/ci_round_key.py: tree,
images, packages, downloads; the step writes `round-key.json` in $RUNNER_TEMP, and the run uploads it as `core-round-<key>`, the gate as
`wrapper-round-<key>`); and every job ci.yml declares is in it, every leg, and green (the table JOBS), so a run that reused, which skipped the
long ones, or one that lists fewer jobs, proves nothing to anyone. A push to
main also needs a green merge group run of its sha. The wrapper's jobs are reused only from a run that ran them all, with the wrapper commit
that is in today's key: a pull request that tried another branch of the wrapper, or a `main` of the wrapper that went on, means they run
here. Only the queue of main and a push to main reuse. No key, an answer of the API that cannot be read: nothing is reused and everything
runs. The signed verdict names the runs of `reused`, and .github/actions/verify-verdict asks GitHub for each of them. Tested by
tests/test_ci_reuse_verdict.py.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".github" / "actions" / "verify-verdict"))
from verify import merge_fault  # noqa: E402 - the action's script, found by the line above

API = "https://api.github.com"
WORKFLOW = "ci.yml"
QUEUE_OF_MAIN = "refs/heads/gh-readonly-queue/main/"
#: The callers of the two wrapper jobs: a job that ran is named "<caller> / <job of the called file>"; one that was skipped is just "<caller>".
WRAPPER_CALLERS = ("wrapper-on-this-core", "wrapper-unit-on-this-core")


#: Every job ci.yml declares and how many runs of it a complete round shows: one per leg of a matrix, at least one of a called workflow.
#: tests/test_ci_reuse_verdict.py reads the same table from ci.yml, so a job or a leg added or taken away is red until it is written here
#: (a table and not the file itself: the step runs on a bare Python, with nothing that reads YAML).
JOBS = {
    "short": 1, "tests": 40, "msix-host": 1, "repair-through-the-installer": 2, "wheel-carries-the-tables": 2, "engine-born-in-the-job": 1,
    "linux-deps-headless": 1, "headless-display": 1, "arm64-host": 1, "package-dist": 1, "branding-is-retail": 1,
    "default-selection-stays-inside": 5, "default-selection-stays-inside-windows": 5, "images": 5, "wrapper-job-needed": 1,
    "wrapper-on-this-core": 1, "wrapper-unit-on-this-core": 1, "package-round": 1, "wide-judge-piece": 10, "wide-judge": 1,
    "regressions-prove": 2, "noreply-identity": 1, "zone-names-are-the-ones-of-windows": 4, "user-install": 1, "gate": 1,
}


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


def _judged(run: dict, repo: str, tree: str) -> bool:
    """A green run of this repository's ci.yml, of a pull request or of the queue, on a commit of this very tree."""
    return (str(run.get("path") or "").split("@")[0] == f".github/workflows/{WORKFLOW}" and run.get("event") in ("pull_request", "merge_group")
            and run.get("conclusion") == "success" and (run.get("head_repository") or {}).get("full_name") == repo
            and (run.get("head_commit") or {}).get("tree_id") == tree)


def _every_job_green(jobs: list[dict]) -> bool:
    """Every job of JOBS is there with all its legs, nothing failed and nothing was skipped, but a wrapper caller the change did not ask for
    (a skipped caller is just its name)."""
    if not all(j.get("conclusion") == "success" or (j.get("conclusion") == "skipped" and j.get("name") in WRAPPER_CALLERS) for j in jobs):
        return False
    names = {str(j.get("name", "")) for j in jobs}  # a leg listed twice is one leg
    return all(sum(n == job or n.startswith((job + " (", job + " / ")) for n in names) >= legs for job, legs in JOBS.items())


def _merge_fault(run: dict, repo: str, tree: str, get) -> str:
    """Why the merge a pull request's run executed does not let it stand for `tree`; "" for a run of the queue, which executes its own commit."""
    if run.get("event") != "pull_request":
        return ""
    return merge_fault(run, repo, tree, lambda path: get(f"{API}/{path}"))


def _proofs(repo: str, name: str, tree: str, get):
    """(run, its jobs) for every run that recorded the artifact `name` and proves something about `tree`, newest first."""
    found = get(f"{API}/repos/{repo}/actions/artifacts?name={name}&per_page=100")["artifacts"]
    for run_id in sorted({a["workflow_run"]["id"] for a in found if a.get("name") == name and not a.get("expired")}, reverse=True):
        run = get(f"{API}/repos/{repo}/actions/runs/{run_id}")
        if not _judged(run, repo, tree):
            continue
        why = _merge_fault(run, repo, tree, get)
        if why:
            print(f"run {run_id} is not reused: {why}")
            continue
        jobs = _jobs(repo, run_id, get)
        if _every_job_green(jobs):
            yield run, jobs


def decide(event: str, ref: str, sha: str, repo: str, get, keys: dict, used: list | None = None) -> tuple[bool, bool, str]:
    """(reuse the core's jobs, reuse the wrapper's jobs, why). `keys` holds today's key of the round, of the core and of the wrapper, and
    the parts they are made of; `used` receives {"run", "tree"} of every run the answer stands on."""
    queue = event == "merge_group" and ref.startswith(QUEUE_OF_MAIN)
    main_push = event == "push" and ref == "refs/heads/main"
    if not queue and not main_push:
        return False, False, f"a {event} of {ref} is neither the merge queue of main nor a push to main: everything runs"
    core_key, wrapper_key = keys.get("core") or "", keys.get("wrapper") or ""
    tree = ((keys.get("parts") or {}).get("core") or {}).get("tree") or ""
    if not core_key or not tree:
        return False, False, "no key of the round today (the step before says why): everything runs"
    try:
        if main_push and not _queue_runs(repo, sha, get):
            return False, False, f"no green merge group run of {WORKFLOW} on {sha}: everything runs"
        run, _ = next(_proofs(repo, f"core-round-{core_key}", tree, get), (None, None))
        if run is None:
            return False, False, (f"no run of {WORKFLOW} that ran every job green on the tree {tree} recorded today's key (another key: an "
                                  "image, a package or a download changed; or the run of this tree did not pass, or reused): everything runs")
        wrapper = None
        if wrapper_key:
            wrapper = next((r for r, jobs in _proofs(repo, f"wrapper-round-{wrapper_key}", tree, get) if wrapper_ran(jobs)), None)
    except Exception as err:  # an answer that cannot be read proves nothing: run everything, and say why
        return False, False, f"the runs that judged the tree {tree} could not be read ({type(err).__name__}: {err}): everything runs"
    stands_on = [run] + ([wrapper] if wrapper and wrapper["id"] != run["id"] else [])
    if used is not None:
        used.extend({"run": r["id"], "tree": tree} for r in stands_on)
    said = ("and the wrapper's" if wrapper else
            "but not the wrapper's (no such run tried the wrapper commit of today's key): those run here")
    named = " and ".join(str(r.get("html_url") or r["id"]) for r in stands_on)
    return True, bool(wrapper), f"{named} ran every job green on the tree {tree}: the core's verdict is reused, {said}"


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
    used: list = []
    core, wrapper, why = decide(env.get("EVENT", ""), env.get("REF", ""), env.get("SHA", ""), repo, lambda url: fetch(url, token),
                                round_key(env), used)
    print(why)
    out = env.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as handle:
            handle.write(f"core={'true' if core else 'false'}\nwrapper={'true' if wrapper else 'false'}\n"
                         f"reused={json.dumps(used, separators=(',', ':'))}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
