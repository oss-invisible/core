#!/usr/bin/env python3
"""The branch of each sibling repository that a round of the core reads: decided here and nowhere else.

    sibling_refs.py [--file ci/sibling-lines]

Prints `folder=branch` for every folder of `SIBLINGS`, the lines a step appends to $GITHUB_OUTPUT. Every round reads the file, a push to
main too: the pin of the wrapper is compared with the branch the file names, and its main names an older core until that branch is merged.
Without the file every sibling is on its main. Exit 1: a file that does not name each folder once, with a branch name (a file that exists
is read, never ignored); a branch the file names that its repository does not have (the file is the one to delete, docs/releasing.md); a
repository that cannot be asked.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

#: folder beside this repository -> name of its repository.
REPOS = {"invisible_playwright": "playwright", "invisible_selenium": "selenium", "invisible_puppeteer": "puppeteer",
         "playwright_mcp": "playwright_mcp"}
SIBLINGS = tuple(REPOS)
REMOTE = "https://github.com/oss-invisible/{repo}.git"
MAIN = "main"
FILE = Path(__file__).resolve().parents[1] / "ci" / "sibling-lines"


class SiblingLinesError(ValueError):
    pass


def read(path: Path) -> dict[str, str]:
    """{folder: branch} of the file: comment lines (`#`) and one `folder branch` line for each sibling."""
    chosen: dict[str, str] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        words = line.split()
        if not words or words[0].startswith("#"):
            continue
        if len(words) != 2:
            raise SiblingLinesError(f"{path}: {line!r} is not `folder branch`")
        folder, branch = words
        if folder not in SIBLINGS or folder in chosen:
            raise SiblingLinesError(f"{path}: {folder!r} is not a sibling ({', '.join(SIBLINGS)}) or is named twice")
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._/-]*", branch) or ".." in branch:
            raise SiblingLinesError(f"{path}: {branch!r} is not a branch name")
        chosen[folder] = branch
    absent = [folder for folder in SIBLINGS if folder not in chosen]
    if absent:
        raise SiblingLinesError(f"{path}: no line for {', '.join(absent)}")
    return chosen


def choose(path: Path = FILE) -> dict[str, str]:
    if not Path(path).is_file():
        return dict.fromkeys(SIBLINGS, MAIN)
    return read(path)


def check_branches(chosen: dict[str, str]) -> None:
    """Every branch of ``chosen`` is in its repository, or `SiblingLinesError` says which are not."""
    gone = []
    for folder, branch in chosen.items():
        url = REMOTE.format(repo=REPOS[folder])
        asked = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", url, f"refs/heads/{branch}"],
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
        if asked.returncode == 2:  # --exit-code: the repository answered, and it has no such branch
            gone.append(f"`{branch}` of {url}")
        elif asked.returncode != 0:
            raise SiblingLinesError(f"cannot ask {url} for its branches: {asked.stderr.strip()}")
    if gone:
        raise SiblingLinesError("ci/sibling-lines names branches that are not there: " + ", ".join(gone) + ". If the line of the "
                                "siblings is merged into their mains, delete ci/sibling-lines (docs/releasing.md); if the line has "
                                "a new name, write it there")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", default=str(FILE))
    args = parser.parse_args(argv)
    try:
        chosen = choose(Path(args.file))
        if Path(args.file).is_file():
            check_branches(chosen)
    except SiblingLinesError as exc:
        print(f"FAIL sibling_refs: {exc}", file=sys.stderr)
        return 1
    for folder, branch in chosen.items():
        print(f"{folder}={branch}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
