"""Does the default branch say what the index serves? Asked at the end of a publication.

    python3 scripts/ci_main_says_the_index.py --tree <checkout of main> [--ledger <PUBLISHED.json>] [--published <version>]

A release leaves from a release line, and its number and its record reach main by their own pull requests. Two things go wrong
when one of them is left behind, and both are read from files and from the public index, with no install:

  * main declares an OLDER number than the newest the index serves: what was published never reached main;
  * the index serves a version that PUBLISHED.json does not record: nothing says what shipped under that number.

`--ledger` names the file to read the record from, for the case where the entry of the publication that just ran still waits in
its own pull request. Without it the record is the one of the tree. `--published` names the version the publication has just
uploaded: it counts as served even while the page of the index still lags behind. main AHEAD of the index is the normal state
between releases.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import pathlib
import sys
import urllib.request

DIST = "invisible-core"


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
    parser.add_argument("--ledger", type=pathlib.Path)
    parser.add_argument("--published")
    args = parser.parse_args(argv)
    served = served_versions(index())
    if args.published and args.published not in served:
        served = sorted(served + [args.published], key=_number)
    declared = declared_version(args.tree)
    recorded = recorded_versions(args.ledger or args.tree / "PUBLISHED.json")
    found = problems(served=served, declared=declared, recorded=recorded)
    for sentence in found:
        print("::error::%s" % sentence)
    if found:
        print("::error::bring the release to the default branch (the number and the entry of PUBLISHED.json), then run this job again")
    if not found:
        print("main declares %s, the newest on the index is %s, and every served version is recorded" % (declared, max(served, key=_number)))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
