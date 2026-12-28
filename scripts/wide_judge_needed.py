#!/usr/bin/env python3
"""Does this run have to take the digests of 200,000 seeds? (`wide-judge` of .github/workflows/ci.yml, #419)

tests/test_every_value_of_a_seed_is_held.py holds the digests of every value 2,000 seeds give, on every leg of the
suite. `python tests/_every_value_of_a_seed.py wide` takes them over 200,000 seeds and compares them with HELD_WIDE of
the same file: what a rare seed gives, which 2,000 seeds do not reach. They cost minutes, so the job runs them where a
value of a seed can move:

  * the event is a push (to main: the workflow only runs on main), unless REUSED is `true`;
  * the change touches the package (anything under `src/`: every value the judge reads is computed there) or its build
    (`pyproject.toml`);
  * the change touches the judge or the job (JOB_FILES).

A merge group is decided from the files between its `merge_group.base_sha` and `head_sha`, with the same rule as a
pull request, unless REUSED is `true`: then a run of that very tree judged it green, the digests with it
(scripts/ci_reuse_verdict.py), and neither the queue nor a push to main takes them again. A pull request always decides
from its files. An event this script does not know is exit 1 with no output, never "not needed".

    wide_judge_needed.py        reads EVENT, REUSED, BASE_SHA and HEAD_SHA from the environment (the pull request's or the
                                merge group's), asks git for the files of `BASE_SHA...HEAD_SHA`, writes `run=true|false`
                                to $GITHUB_OUTPUT and the reason to $GITHUB_STEP_SUMMARY. A diff that cannot be read is
                                exit 1, never "nothing changed".
"""
from __future__ import annotations

import os
import subprocess
import sys

#: The judge and the job: a change of any of them takes the digests.
JOB_FILES = (
    ".github/workflows/ci.yml",
    "scripts/ci_reuse_verdict.py",
    "scripts/wide_judge_needed.py",
    "tests/_every_value_of_a_seed.py",
    "tests/test_every_value_of_a_seed_is_held.py",
    "tests/test_wide_judge_needed.py",
)

#: The build of the package.
BUILD_FILES = ("pyproject.toml",)

#: The events that are decided from a diff. A push runs, and the queue decides, unless the tree was judged already; anything else is red.
DIFF_EVENTS = ("pull_request", "merge_group")


class UnknownEvent(Exception):
    """An event this script has no rule for."""


def reason(path: str) -> str | None:
    """Why a change of this path can move a value of a seed, or None."""
    if path in JOB_FILES:
        return "a file of the judge or of the job"
    if path.startswith("src/"):
        return "the package, where every value the judge reads is computed"
    if path in BUILD_FILES:
        return "the build of the package"
    return None


def decide(event: str, changed: list[str] | None = None, reused: bool = False) -> tuple[bool, str]:
    """(needed, why). `changed` is the list of files of a pull request or a merge group; a push does not look at it.
    `reused` counts on a push and a merge group, never on a pull request. Raises UnknownEvent."""
    if reused and event in ("push", "merge_group"):
        return False, f"a run of this very tree judged it green: this {event} reuses it"
    if event == "push":
        return True, "a push to main"
    if event not in DIFF_EVENTS:
        raise UnknownEvent(f"the event `{event}` has no rule: it is not known whether the wide judge is needed")
    reasons = [f"`{path}` is {why}" for path in changed or [] for why in [reason(path)] if why]
    if reasons:
        shown = reasons[:8]
        more = len(reasons) - len(shown)
        return True, "; ".join(shown) + (f"; and {more} more" if more > 0 else "")
    return False, "nothing in the change is part of the package, its build, the judge or the job"


def _changed_files(base: str, head: str) -> list[str]:
    out = subprocess.run(["git", "diff", "--name-only", f"{base}...{head}"], check=True,
                         capture_output=True, text=True, encoding="utf-8").stdout
    return [line.strip() for line in out.splitlines() if line.strip()]


def main() -> int:
    event = os.environ.get("EVENT", "")
    changed = None
    if event not in ("push", *DIFF_EVENTS):
        print(f"wide-judge-needed: RED: the event `{event}` has no rule: it is not known whether the wide judge is "
              "needed", file=sys.stderr)
        return 1
    if event != "push":
        base, head = os.environ.get("BASE_SHA", ""), os.environ.get("HEAD_SHA", "")
        try:
            if not base or not head:
                raise ValueError("BASE_SHA and HEAD_SHA are not both set")
            changed = _changed_files(base, head)
        except (subprocess.CalledProcessError, ValueError, OSError) as exc:
            print(f"wide-judge-needed: the diff cannot be read: {exc}", file=sys.stderr)
            return 1
    needed, why = decide(event, changed, os.environ.get("REUSED", "") == "true")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"run={'true' if needed else 'false'}\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(f"### the wide judge\n\n**{'REQUIRED' if needed else 'not needed'}**: {why}.\n")
    print(f"the wide judge is needed: {str(needed).lower()} ({why})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
