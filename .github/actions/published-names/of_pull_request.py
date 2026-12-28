"""The listed names in a pull request of an author who is not us (.github/workflows/names-of-pr.yml, started by hand).

Such a pull request gets no secret in its own rounds. Here main's check reads it as data: a bare clone of the public
repository, refs/pull/N/head fetched into it, title, body and branch name from GitHub's API, then published_names.py on
them. Nothing of the pull request is checked out or run, and git gets neither the key nor the token.

The log is public and says one line: `clean`, `found N`, or `not read:` and why. Only `clean` exits 0; 1 is a name
found; 2 is everything that is not a reading of the whole change.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I does not put the script's directory there
import published_names  # noqa: E402

ORGANIZATION = "oss-invisible"
#: The public repositories of the organization; the workflow offers the same list.
REPOS = ("core", "playwright", "selenium", "puppeteer", "playwright_mcp", "firefox_antidetect_patch", "dots")
CLEAN = "published-names: clean ("
FOUND = re.compile(r"(?m)^  (\d+) x ")
NOT_MADE = "published-names: RED. "


class NotRead(Exception):
    pass


def git(env, *args: str) -> None:
    clean = {k: v for k, v in os.environ.items()
             if k.upper() not in (*published_names.GIT_DROP, published_names.KEY_VARIABLE, "GITHUB_TOKEN")}
    clean["GIT_TERMINAL_PROMPT"] = "0"
    try:
        done = subprocess.run(["git", *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=600, env=clean)
    except subprocess.TimeoutExpired:
        raise NotRead("git did not finish in 600 s") from None
    if done.returncode:
        raise NotRead("the pull request cannot be fetched")


def pull_request(env, repo: str, number: int) -> dict:
    api = env.get("GITHUB_API_URL") or "https://api.github.com"
    token = env.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "published-names",
               **({"Authorization": "Bearer " + token} if token else {})}
    url = "%s/repos/%s/%s/pulls/%d" % (api, ORGANIZATION, repo, number)
    try:
        with urlopen(Request(url, headers=headers), timeout=30) as answer:
            return json.load(answer)
    except Exception:
        raise NotRead("GitHub does not give the pull request") from None


def read(env, listed: str | None) -> int:
    repo, number, sha = (env.get(name) or "" for name in ("TARGET_REPO", "PR_NUMBER", "PR_SHA"))
    key = (env.get(published_names.KEY_VARIABLE) or "").strip()
    if repo not in REPOS:
        raise NotRead("the repository is not one of the list")
    if not re.fullmatch(r"[1-9][0-9]{0,6}", number):
        raise NotRead("the pull request number is not a number")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise NotRead("the commit is not 40 hex characters")
    if not key:
        raise NotRead("%s is not set" % published_names.KEY_VARIABLE)
    pull = pull_request(env, repo, int(number))
    if pull["head"]["sha"] != sha:
        raise NotRead("the head of the pull request is not the commit asked for")
    server = env.get("GITHUB_SERVER_URL") or "https://github.com"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        clone = str(Path(work) / "clone.git")
        git(env, "clone", "--quiet", "--bare", "%s/%s/%s.git" % (server, ORGANIZATION, repo), clone)
        git(env, "-C", clone, "fetch", "--quiet", "origin", "refs/pull/%s/head" % number)
        event = Path(work) / "event.json"
        event.write_text(json.dumps({"pull_request": pull, "repository": pull["base"]["repo"]}), encoding="utf-8")
        inner = {published_names.KEY_VARIABLE: key, "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request",
                 "GITHUB_EVENT_PATH": str(event), "GITHUB_REPOSITORY": "%s/%s" % (ORGANIZATION, repo)}
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = published_names.main(["--root", clone, *(["--list", listed] if listed else [])], inner)
    text = said.getvalue()
    if code == 0 and CLEAN in text and published_names.NOT_CHECKED not in text:
        print("clean")
        return 0
    found = sum(int(count) for count in FOUND.findall(text))
    if code == 1 and found:
        print("found %d" % found)
        return 1
    # the reasons of the check are fixed sentences, written for a public log
    why = next((line[len(NOT_MADE):] for line in text.splitlines() if code == 2 and line.startswith(NOT_MADE)), "")
    raise NotRead(why or "the check could not be made")


def main(env=None, listed=None) -> int:
    env = os.environ if env is None else env
    try:
        return read(env, None if listed is None else str(listed))
    except NotRead as why:
        print("not read: %s" % why)
    except Exception as error:  # a traceback could quote a line of the change into a public log
        print("not read: the check failed (%s)" % type(error).__name__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
