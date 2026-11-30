"""No path of a workstation is committed in this repository.

The core is public. A path such as the checkout of a developer's machine says
whose machine it was and how it is laid out, and a test that defaults to it only
works there. A value a test needs from the machine comes from an environment
variable and, when it is missing, the test says which variable to set.

The check is by SHAPE, over every file `git ls-files` lists, so a new machine or
a new user name is caught without being named here:

  * a drive letter followed by the workbench's top folder;
  * a drive letter, then the Windows profile folder, then a user name;
  * a Unix home folder followed by a user name;
  * the same drives as Git Bash and WSL write them, whichever single letter the drive has.

Each pattern is assembled from pieces below, so this file holds no such path
itself and cannot match itself (and `THIS` is skipped anyway, so a future edit
that spells one out in a comment does not break the scan of every other file).

A hit is allowed only through a row of `ALLOWED_USER_NAMES` or `ALLOWED_FILES`,
each with the reason it is not a person's machine. Everything else is red, and
the failure prints `file:line` for each hit.
"""
from __future__ import annotations

import pathlib
import re
import subprocess
from typing import List, Tuple

ROOT = pathlib.Path(__file__).resolve().parents[1]
THIS = pathlib.Path(__file__).resolve().relative_to(ROOT).as_posix()

# Pieces. A separator is either slash, possibly doubled by an escape in source.
_SEP = r"[\\/]+"
_DRIVE = r"[A-Za-z]:"
_TOP = "f" + "f"            # the workbench's top-level folder
_PROFILE = "Us" + "ers"      # the Windows profile folder
_HOME = "ho" + "me"          # the Unix home folder
_WSL = "mn" + "t"            # where WSL mounts the drives
_LETTER = r"[A-Za-z]"           # a drive's letter in the Git Bash and WSL forms: any drive, not the one a machine had
_NAME = r"([^\\/<>{}$%\"'`]+)"   # a name may hold a space

PATTERNS: List[Tuple[str, "re.Pattern[str]"]] = [
    ("drive + workbench folder", re.compile(_DRIVE + _SEP + _TOP + _SEP)),
    ("drive + profile folder + user name",
     re.compile(_DRIVE + _SEP + _PROFILE + _SEP + _NAME + _SEP)),
    ("Unix home + user name", re.compile(r"(?<![\w.])/" + _HOME + r"/" + _NAME + r"/")),
    ("Git Bash workbench folder", re.compile(r"(?<![\w.])/" + _LETTER + r"/" + _TOP + r"/")),
    ("Git Bash profile folder", re.compile(r"(?<![\w.])/" + _LETTER + r"/" + _PROFILE + r"/")),
    ("WSL drive mount", re.compile(r"(?<![\w.])/" + _WSL + r"/" + _LETTER + r"/")),
]

# A user-name position that names nobody. One row per name, with the reason.
ALLOWED_USER_NAMES = {
    "u": "a one-letter placeholder user in a fixture, not a real account",
    "First Last": "a made-up person with a space in the name, used to test quoting",
}

# Whole files whose paths are someone else's text. One row per file, with the reason.
ALLOWED_FILES = {
    # (none yet: Mozilla upstream text, if it ever lands here, goes in this table)
}

_PLACEHOLDER = re.compile(r"^(<[^>]*>|\{[^}]*\}|\$\w+|%\w+%)$")


def _tracked_text_files() -> List[pathlib.Path]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True,
                         capture_output=True).stdout
    files = []
    for raw in out.split(b"\0"):
        if not raw:
            continue
        path = ROOT / raw.decode("utf-8", errors="replace")
        if path.is_file():
            files.append(path)
    return files


def _hits() -> List[str]:
    found = []
    for path in _tracked_text_files():
        rel = path.relative_to(ROOT).as_posix()
        if rel == THIS or rel in ALLOWED_FILES:
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue  # a binary file (an archive, an image)
        text = data.decode("utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            for label, pattern in PATTERNS:
                for match in pattern.finditer(line):
                    name = match.group(1) if match.groups() else None
                    if name is not None and (name in ALLOWED_USER_NAMES
                                             or _PLACEHOLDER.match(name)):
                        continue
                    found.append(f"{rel}:{number}: {label}: {match.group(0)}")
    return found


def test_no_tracked_file_holds_a_workstation_path():
    hits = _hits()
    assert not hits, (
        "a path of a workstation is committed. Read it from an environment variable "
        "(and fail or skip naming the variable) or write a placeholder such as "
        "<user> or <source>:\n" + "\n".join(hits))


def test_the_patterns_match_the_shapes_they_are_for_and_spare_the_placeholders():
    """The scan is only worth something if it can see what it is for."""
    bs = chr(92)
    drive = "C:"
    samples = [
        (drive + bs + "f" + "f" + bs + "src", True),
        (drive + "/f" + "f/src", True),
        (drive + bs + bs + "f" + "f" + bs + bs + "src", True),
        (drive + bs + "Us" + "ers" + bs + "alice" + bs + "x", True),
        (drive + "/Us" + "ers/alice/x", True),
        ("/ho" + "me/alice/x", True),
        ("/c/f" + "f/src", True),
        ("/d/f" + "f/repos/core", True),
        ("/c/Us" + "ers/alice", True),
        ("/d/Us" + "ers/alice", True),
        ("/mn" + "t/c/work", True),
        ("/mn" + "t/d/work", True),
        (drive + bs + "Us" + "ers" + bs + "<user>" + bs + "x", False),
        ("/ho" + "me/<user>/x", False),
        ("/ho" + "me/u/.local", False),
        ("/usr/local/ho" + "me/", False),
        ("my-ho" + "me/alice/x", False),
        ("a/c/f" + "f/x", False),
        ("a/d/f" + "f/x", False),
        ("/dd/f" + "f/x", False),
    ]
    for text, should_hit in samples:
        hit = False
        for _, pattern in PATTERNS:
            for match in pattern.finditer(text):
                name = match.group(1) if match.groups() else None
                if name is None or not (name in ALLOWED_USER_NAMES
                                        or _PLACEHOLDER.match(name)):
                    hit = True
        assert hit == should_hit, (text, should_hit)


def test_every_allowance_is_still_needed():
    """A row with nothing behind it is a hole for the next path to hide in."""
    used = set()
    for path in _tracked_text_files():
        rel = path.relative_to(ROOT).as_posix()
        if rel == THIS:
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue
        text = data.decode("utf-8", errors="replace")
        for pattern in (p for _, p in PATTERNS):
            for match in pattern.finditer(text):
                if match.groups():
                    used.add(match.group(1))
    unused = sorted(set(ALLOWED_USER_NAMES) - used)
    assert not unused, f"ALLOWED_USER_NAMES rows nothing needs any more: {unused}"
    assert not ALLOWED_FILES or all((ROOT / f).is_file() for f in ALLOWED_FILES), \
        "ALLOWED_FILES names a file that is not there"


def test_a_git_bash_path_is_caught_on_every_drive():
    """The workstation moved from drive c to drive d, and a path in Git Bash's form on the new drive went through unseen because
    the form was matched for one letter. A fixture text holding each form on a drive other than the first one must be a hit."""
    for drive in "dDz":
        for text in ("cd /%s/f%s/repos" % (drive, "f"),
                     "cp /%s/Us%s/someone/x ." % (drive, "ers"),
                     "ls /mn%s/%s/work" % ("t", drive)):
            assert any(p.search(text) for _, p in PATTERNS), text
