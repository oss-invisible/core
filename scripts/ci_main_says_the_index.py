"""Does the default branch say what the index serves? Asked at the end of a publication.

    python3 scripts/ci_main_says_the_index.py --tree <checkout of main> [--published <version>]
        [--dist <the signed files> --commit <the released commit> --waiting <ref of ledger/<version>> --default <branch>]

A release leaves from a release line, and its number and its record reach main by their own pull requests. Two things go wrong
when one of them is left behind, and both are read from files and from the public index, with no install:

  * main declares an OLDER number than the newest the index serves: what was published never reached main;
  * the index serves a version that PUBLISHED.json does not record: nothing says what shipped under that number.

`--published` names the version the publication has just uploaded: it counts as served even while the page of the index still
lags behind. main AHEAD of the index is the normal state between releases.

THE ENTRY OF THAT VERSION IS COMPARED, not only found. `--dist` holds the signed files: the digests and the names an entry
records must be theirs. The publication cannot write the record to a branch that takes pull requests only, so it leaves it on
`ledger/<version>` and a person opens the pull request. While it waits, `--waiting` names that branch, and it counts for main only
if it carries exactly that entry, it sits on the released commit (`--commit`) and its pull request goes into main: a missing
branch, a missing entry or another content is red. A release from a line records main by a pull request of its own, and stays
red until main has the entry.

A record left unmerged does not stay silent: the next release is refused over the missing entry, by
`python -m invisible_core.release check --verify-index`, which compares PUBLISHED.json with the index.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import urllib.request

DIST = "invisible-core"
ROOT = pathlib.Path(__file__).resolve().parents[1]


def _number(version: str) -> tuple:
    return tuple(int(part) for part in version.split("."))


def served_versions(releases: dict) -> list:
    """The versions the index still offers: a yanked one is withdrawn."""
    return sorted((v for v, files in releases.items() if files and not all(f.get("yanked") for f in files)), key=_number)


def problems(*, served: list, declared: str, recorded: set) -> list:
    """What main does not say, as sentences; none when it says what the index serves."""
    if not served:
        return ["the index serves no usable version of %s, right after a publication" % DIST]
    found = []
    newest = max(served, key=_number)
    if _number(declared) < _number(newest):
        found.append("main declares %s and the index serves %s: the published release did not reach main" % (declared, newest))
    missing = [v for v in served if v not in recorded]
    if missing:
        found.append("on the index and not in PUBLISHED.json of main: %s" % ", ".join(missing))
    return found


def _load(name: str, path: pathlib.Path):
    """A module loaded as a file: importing the package would need its dependencies."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def signed_entry(dist: pathlib.Path) -> dict:
    """The names and the content digests of the two signed files, as `release publish` records them."""
    release = _load("_release", ROOT / "src" / "invisible_core" / "release.py")
    (wheel,), (sdist,) = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
    return {"wheel": (wheel.name, release.manifest_digest(release.wheel_manifest(wheel))),
            "sdist": (sdist.name, release.manifest_digest(release.sdist_manifest(sdist)))}


def other_content(entry: dict, signed: dict) -> str:
    """Which of the two files `entry` records differently from the signed ones, as words; "" when both are the signed ones."""
    wrong = [kind for kind, (name, digest) in signed.items()
             if entry.get("%s_filename" % kind) != name or (entry.get(kind) or {}).get("digest") != digest]
    return " and ".join("the %s" % kind for kind in wrong)


def entry_of(ledger_text: str, version: str) -> dict | None:
    return next((e for e in json.loads(ledger_text)["released"] if e["version"] == version), None)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", timeout=120)


def waiting_problem(ref: str, version: str, commit: str, signed: dict) -> str:
    """Why `ref` does not carry the record of `version`; "" when it does."""
    shown = ref.removeprefix("origin/")
    got = _git("show", "%s:PUBLISHED.json" % ref)
    if got.returncode != 0:
        return "%s is not there: nothing carries the record of %s" % (shown, version)
    entry = entry_of(got.stdout, version)
    if entry is None:
        return "%s records no %s" % (shown, version)
    wrong = other_content(entry, signed)
    if wrong:
        return "%s records %s with another content than the signed files: %s" % (shown, version, wrong)
    if _git("merge-base", "--is-ancestor", commit, ref).returncode != 0:
        return "%s does not sit on the released commit %s" % (shown, commit)
    return ""


def takes_the_record(version: str, commit: str, default: str) -> str:
    """The branch the pull request of the record goes into, by the rule that made the record commit (release_line.ledger_branch)."""
    line = "release/%s.x" % version.split(".")[0]
    reaches = lambda branch: _git("merge-base", "--is-ancestor", commit, "origin/%s" % branch).returncode == 0  # noqa: E731
    return _load("_release_line", ROOT / "scripts" / "release_line.py").ledger_branch(
        version=version, default=default, on_default=reaches(default), on_line=reaches(line))


def declared_version(tree: pathlib.Path) -> str:
    """The number the tree declares, from `_version.py` loaded as a file: importing the package would need its dependencies."""
    spec = importlib.util.spec_from_file_location("_v", tree / "src" / "invisible_core" / "_version.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.__version__


def recorded_versions(ledger: pathlib.Path) -> set:
    return {entry["version"] for entry in json.loads(ledger.read_text(encoding="utf-8"))["released"]}


def _index() -> dict:
    with urllib.request.urlopen("https://pypi.org/pypi/%s/json" % DIST, timeout=60) as answer:
        return json.load(answer)["releases"]


def main(argv=None, *, index=_index) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", required=True, type=pathlib.Path)
    parser.add_argument("--published")
    parser.add_argument("--dist", type=pathlib.Path)
    parser.add_argument("--commit")
    parser.add_argument("--waiting")
    parser.add_argument("--default", default="main")
    args = parser.parse_args(argv)
    if args.waiting and not (args.published and args.dist and args.commit):
        parser.error("--waiting is read only with --published, --dist and --commit: an entry is compared, not only found")
    served = served_versions(index())
    if args.published and args.published not in served:
        served = sorted(served + [args.published], key=_number)
    declared = declared_version(args.tree)
    ledger = args.tree / "PUBLISHED.json"
    recorded = recorded_versions(ledger)
    wrong = []
    if args.published and args.dist:
        signed = signed_entry(args.dist)
        entry = entry_of(ledger.read_text(encoding="utf-8"), args.published)
        if entry is not None:
            other = other_content(entry, signed)
            if other:
                wrong.append("PUBLISHED.json of main records %s with another content than the signed files: %s" % (args.published, other))
        elif args.waiting:
            why = waiting_problem(args.waiting, args.published, args.commit, signed)
            if why:
                wrong.append(why)
            else:
                base = takes_the_record(args.published, args.commit, args.default)
                print("::warning::the record of %s waits on %s: open its pull request with: gh pr create -R %s --base %s "
                      "--head ledger/%s --title \"record %s as published\" --body \"\""
                      % (args.published, args.waiting.removeprefix("origin/"), os.environ.get("GITHUB_REPOSITORY", "<repo>"), base,
                         args.published, args.published))
                if base == args.default:
                    recorded = recorded | {args.published}
    found = wrong + problems(served=served, declared=declared, recorded=recorded)
    for sentence in found:
        print("::error::%s" % sentence)
    if found:
        print("::error::bring the release to the default branch (the number and the entry of PUBLISHED.json), then run this job again")
    if not found:
        print("main declares %s, the newest on the index is %s, and every served version is recorded" % (declared, max(served, key=_number)))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
