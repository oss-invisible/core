"""The two steps of a release of a line that nobody takes by hand (cut the tag, write the ledger), and the check of the
ledger on the round of a line.

`decide` runs in the `gate` of publish.yml on a push to `release/N.x`. It answers whether that commit asks for a release;
a commit that asks for none publishes nothing. A commit asks for one when its version
is not in PUBLISHED.json and the wrapper commit of ci/wrapper-proof.json pins exactly that version: the release pull
request writes the proof, nothing else does. The rest of `gate` judges the proof, the signature and the index; a version
this script lets through and `gate` refuses is not published.

`ledger` runs in publish.yml after the upload. It names the branch the ledger entry goes to (the line the version was
released from, or the default branch), makes the commit on the head of that branch and refuses a commit that touches anything
but PUBLISHED.json and the number of the next version in _version.py.

`covered` runs in the job package-dist of ci.yml, on the round of a line: the ledger of the line records every version the
index serves. publish.yml refuses the same gap, when the browser of the release is already public.

`decide` and `ledger` write `key=value` lines to $GITHUB_OUTPUT when it is set, and print them.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.request
from http.client import HTTPException
from pathlib import Path

LEDGER = "PUBLISHED.json"
REGISTRY = "ci/regressions.json"
VERSION_FILE = "src/invisible_core/_version.py"
CHANGELOG = "CHANGELOG.md"  # `record` realigns its date when the project has one
PROOF_FILE = "ci/wrapper-proof.json"
WRAPPER_REPO = "oss-invisible/playwright"
_REVISION = re.compile(r"^CORE_REVISION = (\d+)$", re.M)
#: How many times `covered` asks the index, and the seconds between two questions.
TRIES = 4
PAUSE = 15


class Refused(Exception):
    """The state needs a person: the step is red."""


def decide(*, branch: str, sha: str, version: str, published: set, wrapper_pin: str | None, tag_commit: str | None,
           tag_is_ancestor: bool) -> tuple[bool, str]:
    """(cut, why). Pure: every fact is an argument."""
    major = version.split(".")[0]
    if branch != f"release/{major}.x":
        raise Refused(f"the tree says {version} and the branch is {branch}: a line releases its own number only")
    if version in published:
        return False, f"{version} is in {LEDGER}: nothing to release"
    if wrapper_pin != version:
        return False, f"the wrapper commit of {PROOF_FILE} pins invisible-core {wrapper_pin}, not {version}: no release is asked"
    if tag_commit is None:
        return True, f"{version} is not published and its proof is here"
    if tag_commit == sha:
        return True, f"the tag v{version} is already on this commit: publish.yml is started again (a published version is a no-op)"
    if tag_is_ancestor:
        return False, f"the tag v{version} was cut at {tag_commit}, before this commit: its publish.yml run answers for it"
    raise Refused(f"the tag v{version} is on {tag_commit}, which is not in this line, and {version} is not in {LEDGER}")


def ledger_branch(*, version: str, default: str, on_default: bool, on_line: bool) -> str:
    """The branch that takes the ledger entry of a version published from a commit."""
    line = f"release/{version.split('.')[0]}.x"
    return line if on_line and not on_default else default


def next_version_text(text: str, published: str) -> str:
    """_version.py with the next CORE_REVISION, when the published version is the one the file says; unchanged otherwise."""
    found = _REVISION.findall(text)
    if len(found) != 1:
        raise Refused(f"{VERSION_FILE} does not have one `CORE_REVISION = <n>` line")
    if found[0] != published.split(".")[1]:
        return text
    return _REVISION.sub(f"CORE_REVISION = {int(found[0]) + 1}", text)


def only_the_record(names: list) -> None:
    """Refuse a commit that is not the ledger entry, with or without the next number."""
    if LEDGER not in names or set(names) - {LEDGER, VERSION_FILE, CHANGELOG}:
        raise Refused(f"the record commit may touch {LEDGER}, {VERSION_FILE} and {CHANGELOG} only, and touches {names}")


def git(*args: str, check: bool = True) -> str:
    done = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", check=False)
    if check and done.returncode:
        raise Refused(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip() if done.returncode == 0 else ""


def is_ancestor(commit: str, of: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", commit, of], check=False).returncode == 0


def published_versions(text: str) -> set:
    return {e["version"] for e in json.loads(text)["released"]}


def tree_version() -> str:
    seal = json.loads(Path("src/invisible_core/seal.json").read_text(encoding="utf-8"))
    revision = _REVISION.findall(Path(VERSION_FILE).read_text(encoding="utf-8"))[0]
    return f"{int(seal['tag'].split('-')[1])}.{revision}.0"


def wrapper_pin() -> str | None:
    commit = json.loads(Path(PROOF_FILE).read_text(encoding="utf-8"))["wrapper_commit"]
    done = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github.raw+json",
                           f"repos/{WRAPPER_REPO}/contents/pyproject.toml?ref={commit}"],
                          capture_output=True, text=True, encoding="utf-8", check=False)
    if done.returncode:
        raise Refused(f"the pyproject.toml of the wrapper at {commit} could not be read: {done.stderr.strip()}")
    pin = re.search(r"invisible[-_]core==([0-9]+\.[0-9]+\.[0-9]+)", done.stdout)
    return pin.group(1) if pin else None


def index_versions(package: str) -> set:
    """Every version the index serves for `package`. Only a list of releases is an answer: an index that was not read is
    a refusal, never an empty index."""
    said = ""
    for attempt in range(TRIES):
        if attempt:
            time.sleep(PAUSE)
        try:
            with urllib.request.urlopen(f"https://pypi.org/pypi/{package}/json", timeout=60) as reply:
                releases = json.load(reply).get("releases")
        except (OSError, ValueError, HTTPException) as exc:
            said = str(exc)
            continue
        if releases:
            return set(releases)
        said = "no releases in the answer"
    raise Refused(f"the releases of {package} were not read from the index after {TRIES} tries ({said})")


def cmd_covered(args) -> None:
    name = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]["name"]
    package = re.sub(r"[-_.]+", "-", name).lower()  # the name the index serves it under
    missing = sorted(index_versions(package) - published_versions(Path(LEDGER).read_text(encoding="utf-8")))
    if missing:
        raise Refused(f"the index serves {package} {', '.join(missing)} and {LEDGER} does not record it: publish.yml would refuse "
                      "this line after the browser of its release is public. Merge into the line the branch that holds the record "
                      "(release/N.x or main).")
    print(f"{LEDGER} records every version of {package} that the index serves")


def refuse_unnumbered_rows(text: str) -> None:
    """Refuse a release while a row of the register has `#0` where the number of its pull request goes."""
    rows = [row["test"] for row in json.loads(text)
            if any(str(ref).endswith("#0") for ref in (row.get("pr"), (row.get("replaced") or {}).get("pr")))]
    if rows:
        raise Refused(f"{len(rows)} rows of {REGISTRY} have `#0` for the number of their pull request, the first {rows[0]}: "
                      "write the numbers in the release pull request before the release")


def answer(**values: str) -> None:
    text = "".join(f"{k}={v}\n" for k, v in values.items())
    print(text, end="")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(text)


def cmd_decide(args) -> None:
    version = tree_version()
    tag = f"v{version}"
    commit = git("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}", check=False) or None
    published = published_versions(Path(LEDGER).read_text(encoding="utf-8"))
    cut, why = decide(branch=args.branch, sha=args.sha, version=version, published=published,
                      wrapper_pin=None if version in published else wrapper_pin(), tag_commit=commit,
                      tag_is_ancestor=bool(commit) and is_ancestor(commit, args.sha))
    if cut:
        refuse_unnumbered_rows(Path(REGISTRY).read_text(encoding="utf-8"))
    print(why)
    answer(tag=tag if cut else "")


def cmd_ledger(args) -> None:
    # the entry the run added, not the last one: the ledger is sorted by number and a line is older than main
    added = sorted(published_versions(Path(LEDGER).read_text(encoding="utf-8")) - published_versions(git("show", f"HEAD:{LEDGER}")))
    if not added:
        print("no ledger change to commit")
        answer(branch="", version="")
        return
    if len(added) != 1:
        raise Refused(f"one publication records one version, and the ledger gained {added}")
    entry = added[0]
    git("fetch", "--quiet", "origin", args.default)
    line = f"release/{entry.split('.')[0]}.x"
    has_line = bool(git("ls-remote", "--heads", "origin", line))
    if has_line:
        git("fetch", "--quiet", "origin", line)
    branch = ledger_branch(version=entry, default=args.default, on_default=is_ancestor("HEAD", f"origin/{args.default}"),
                           on_line=has_line and is_ancestor("HEAD", f"origin/{line}"))
    if branch != args.default:
        # the line may have moved since the tag: the entry goes on its head
        git("stash", "push", "--quiet", "--", LEDGER)
        git("checkout", "--quiet", "--detach", f"origin/{branch}")
        git("stash", "pop", "--quiet")
        path = Path(VERSION_FILE)
        with path.open(encoding="utf-8", newline="") as fh:
            text = fh.read()
        with path.open("w", encoding="utf-8", newline="") as fh:
            fh.write(next_version_text(text, entry))
        git("add", "--", VERSION_FILE)
    git("add", "--", LEDGER)
    if Path(CHANGELOG).is_file():
        git("add", "--", CHANGELOG)
    # every tracked change of the run, staged or not: one the commit would leave behind stops here
    only_the_record(git("diff", "HEAD", "--name-only").splitlines())
    git("commit", "--quiet", "-m", f"record {entry} as published")
    answer(branch=branch, version=entry)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decide")
    d.add_argument("--branch", required=True)
    d.add_argument("--sha", required=True)
    ledger = sub.add_parser("ledger")
    ledger.add_argument("--default", required=True)
    sub.add_parser("covered")
    args = ap.parse_args(argv)
    try:
        {"decide": cmd_decide, "ledger": cmd_ledger, "covered": cmd_covered}[args.cmd](args)
    except Refused as why:
        print(f"::error::{why}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
