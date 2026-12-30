#!/usr/bin/env python3
"""The branch of each sibling repository that a round of the core reads: decided here and nowhere else.

    sibling_refs.py --event NAME --ref REF [--file ci/sibling-lines]

Prints `folder=branch` for every folder of `SIBLINGS`, the lines a step appends to $GITHUB_OUTPUT. A push to main reads the mains. Every
other round reads the file, and the mains when there is no file. A file that does not name each folder once, with a branch name, is exit 1:
a file that exists is read, never ignored. A branch that does not exist is red at its checkout.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SIBLINGS = ("invisible_playwright", "invisible_selenium", "invisible_puppeteer", "playwright_mcp")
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


def choose(event: str, ref: str, path: Path = FILE) -> dict[str, str]:
    if (event == "push" and ref == f"refs/heads/{MAIN}") or not Path(path).is_file():
        return dict.fromkeys(SIBLINGS, MAIN)
    return read(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--event", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--file", default=str(FILE))
    args = parser.parse_args()
    try:
        chosen = choose(args.event, args.ref, Path(args.file))
    except SiblingLinesError as exc:
        print(f"FAIL sibling_refs: {exc}", file=sys.stderr)
        return 1
    for folder, branch in chosen.items():
        print(f"{folder}={branch}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
