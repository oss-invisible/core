#!/usr/bin/env python3
"""The files of a publication are the ones the signed verdict lists, from the moment the verdict is read.

`signed PREDICATE DIR` runs right after the signature is verified and before anything is installed: DIR holds exactly the files the verdict lists,
    and the output `digests` (file name to sha256) is what every later step and job compares the files with.
`check DIR DIGESTS` runs after the tools have run and in every job that takes the files: they are those, byte for byte.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path


RULE = "Rule: the files of a publication are those the signed verdict lists, byte for byte (scripts/signed_dist.py)"


class Refused(Exception):
    """The files are not the signed ones: the step is red."""


def digests_of(directory: Path) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(directory.iterdir()) if p.is_file()}


def differences(signed: dict, found: dict) -> list:
    """What is wrong with `found` against `signed`; empty when they are the same."""
    out = [f"{n}: missing" for n in sorted(set(signed) - set(found))]
    out += [f"{n}: not one of the signed files" for n in sorted(set(found) - set(signed))]
    out += [f"{n}: sha256 {found[n]}, signed {signed[n]}" for n in sorted(set(signed) & set(found)) if found[n] != signed[n]]
    return out


def compare(signed: dict, directory: Path) -> None:
    if not signed:
        raise Refused("no signed file to compare with: the digests of the job `gate` are empty. Fix: run the whole workflow again, "
                      "so that `gate` verifies the signature and records them. " + RULE)
    wrong = differences(signed, digests_of(directory))
    if wrong:
        raise Refused("the files are not what was signed: " + "; ".join(wrong) + ". Fix: run the whole workflow again, so that the "
                      "signed files are downloaded anew; content that changed goes to the engine line, whose round builds and signs it. "
                      + RULE)


def cmd_signed(args) -> None:
    verdict = json.loads(Path(args.predicate).read_text(encoding="utf-8"))
    signed = (verdict.get("package") or {}).get("files")
    if not signed:
        raise Refused("the signed verdict lists no file of a package. Fix: push the content to engine/firefox-<N>, so that a round "
                      "of ci.yml builds the package and signs its files. " + RULE)
    compare(signed, Path(args.dir))
    line = "digests=%s\n" % json.dumps(signed, separators=(",", ":"), sort_keys=True)
    print(line, end="")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(line)


def cmd_check(args) -> None:
    compare(json.loads(args.digests or "{}"), Path(args.dir))
    print("the files are the signed ones")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    signed = sub.add_parser("signed")
    signed.add_argument("predicate")
    signed.add_argument("dir")
    check = sub.add_parser("check")
    check.add_argument("dir")
    check.add_argument("digests")
    args = ap.parse_args(argv)
    try:
        {"signed": cmd_signed, "check": cmd_check}[args.cmd](args)
    except Refused as why:
        print(f"::error::{why}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
