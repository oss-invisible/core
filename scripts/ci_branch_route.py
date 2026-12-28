#!/usr/bin/env python3
"""Does a pull request round cover the commit pushed to a branch? (.github/workflows/branch.yml, job `route`)

    reads REPO, OWNER, BRANCH, SHA and GH_TOKEN; writes `run=` to $GITHUB_OUTPUT: true when the branch round starts here

The branch round stands aside only for a pull request round that really starts. ci.yml's `pull_request` has no branch filter, so every base
counts (tests/test_ci_branch_route.py holds that); but GitHub starts no `pull_request` workflow for a pull request that conflicts with its
base, and a branch like that would run nothing at all. So the round stands aside only when GitHub says at least one open pull request of the
branch, at this commit, is mergeable. A conflict, or no answer after the waits, starts the round here: a second short check is the price of
never having none. A call that fails is red, never "no pull request".
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ci_reuse_verdict import API, fetch  # noqa: E402 - the sibling script, found by the line above

#: GitHub computes `mergeable` after the push, in the background: it is asked this many times, this many seconds apart.
TRIES, WAIT = 6, 10


def route(repo: str, owner: str, branch: str, sha: str, get, sleep=time.sleep) -> tuple[bool, str]:
    """(run the branch round here, why)."""
    listed = get(f"{API}/repos/{repo}/pulls?state=open&head={quote(f'{owner}:{branch}', safe='')}&per_page=100")
    numbers = [pull["number"] for pull in listed]
    if not numbers:
        return True, "the branch has no open pull request: its round starts here"
    named = ", ".join(f"#{n}" for n in numbers)
    for attempt in range(TRIES):
        states = []
        for number in numbers:
            pull = get(f"{API}/repos/{repo}/pulls/{number}")
            current = pull["head"]["sha"] == sha  # before GitHub has seen the push, what it says is about the commit before
            states.append(pull.get("mergeable") if current else None)
        if any(state is True for state in states):
            return False, f"the branch has an open pull request ({named}): its round runs on this commit, none starts here"
        if all(state is False for state in states):
            return True, f"every open pull request of the branch ({named}) conflicts with its base, so GitHub starts no round for it: it starts here"
        if attempt + 1 < TRIES:
            sleep(WAIT)
    return True, f"GitHub did not say that a pull request of the branch ({named}) can be merged: the round starts here"


def main(env=os.environ) -> int:
    token = env["GH_TOKEN"]
    run, why = route(env["REPO"], env["OWNER"], env["BRANCH"], env["SHA"], lambda url: fetch(url, token))
    print(why)
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
        handle.write(f"run={'true' if run else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
