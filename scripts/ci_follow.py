"""THE PACKAGES THAT PIN THE CORE FOLLOW IT THE SAME HOUR. Right after the core is on the index, publish.yml starts
`core-follow.yml` in the three repositories that pin it, with the version it has just uploaded, and waits for their answer. None of
them looks for a new core on a schedule. Red here holds nothing back: the core is out.

    python scripts/ci_follow.py --expect 80.1.0

The token is in GH_TOKEN: an installation token of the follow App, with `actions: write` on the three repositories. Without one
(the App is not set up) nothing is started: the commands that do it by hand are printed, and the job is red.

Exit 0: the three followed. Exit 1: at least one did not, or could not be asked; which and why are printed.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

OWNER = "oss-invisible"
REPOSITORIES = ("playwright", "selenium", "puppeteer")
WORKFLOW = "core-follow.yml"
LIMIT = 75 * 60
PAUSE = 30


def by_hand(version, repo):
    return "gh workflow run %s -R %s/%s -f expect=%s" % (WORKFLOW, OWNER, repo, version)


def gh_api(path, body=None):
    command = ["gh", "api", path] + (["--method", "POST", "--input", "-"] if body is not None else [])
    done = subprocess.run(command, input=json.dumps(body) if body is not None else None, check=True, capture_output=True,
                          text=True, encoding="utf-8", timeout=120)
    return json.loads(done.stdout) if done.stdout.strip() else {}


def start(repo, version, api=gh_api):
    """The id of the run started in `repo`."""
    answer = api("repos/%s/%s/actions/workflows/%s/dispatches" % (OWNER, repo, WORKFLOW),
                 {"ref": "main", "inputs": {"expect": version}, "return_run_details": True})
    run = answer.get("workflow_run_id")
    if not run:
        raise ValueError("the dispatch was accepted and named no run")
    return run


def follow(version, api=gh_api, sleep=time.sleep, clock=time.monotonic, limit=LIMIT):
    """{repo: why it did not follow} for the ones that did not."""
    failed, waiting = {}, {}
    for repo in REPOSITORIES:
        try:
            waiting[repo] = start(repo, version, api)
            print("%s: asked, run %s/%s/%s/actions/runs/%s" % (repo, "https://github.com", OWNER, repo, waiting[repo]))
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError) as why:
            failed[repo] = "it could not be asked: %s" % (getattr(why, "stderr", None) or why)
    began = clock()
    while waiting:
        for repo, run in list(waiting.items()):
            try:
                answer = api("repos/%s/%s/actions/runs/%s" % (OWNER, repo, run))
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as why:
                print("%s: the run could not be read, asked again: %s" % (repo, why))
                continue
            if answer.get("status") != "completed":
                continue
            del waiting[repo]
            if answer.get("conclusion") == "success":
                print("%s: followed" % repo)
            else:
                failed[repo] = "run %s ended %s: %s" % (run, answer.get("conclusion"), answer.get("html_url"))
        if waiting:
            if clock() - began > limit:
                for repo, run in waiting.items():
                    failed[repo] = "run %s had not ended after %d minutes" % (run, limit // 60)
                break
            sleep(PAUSE)
    return failed


def main(argv=None, env=os.environ, api=gh_api):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--expect", required=True)
    args = parser.parse_args(argv)
    if not env.get("GH_TOKEN"):
        for repo in REPOSITORIES:
            print("::error::launch core-follow by hand: %s" % by_hand(args.expect, repo))
        return 1
    failed = follow(args.expect, api=api)
    for repo, why in failed.items():
        print("::error::%s did not follow %s (%s). By hand: %s" % (repo, args.expect, " ".join(str(why).split()), by_hand(args.expect, repo)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
