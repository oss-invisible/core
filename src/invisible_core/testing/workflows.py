"""The rule of the laboratory key in a repository's workflows, read from their text.

A browser of this version starts only with a key, so a job that opens the engine needs the laboratory secret and, unless its
own test does it, the step that makes the key (``python -m invisible_core.testing.tracking``). No other job gets the secret:
a `lab` key starts a browser whose diary goes nowhere. A repository's test hands the jobs it knows to :func:`problems`; a job
whose text starts an engine and that is in none of the lists is a problem too, so a new job cannot be forgotten.

The text is read, not parsed as YAML: the packages that run this have no YAML library.
"""
from __future__ import annotations

import pathlib
import re
from typing import Dict, Iterable, List, Mapping

from ..install_job import triggers
from .tracking import SECRET

#: What a job writes to have the secret: at its own level or in the step that needs it.
PASSED = re.compile(r"^\s*%s:\s*\$\{\{\s*secrets\.%s\s*\}\}\s*$" % (SECRET, SECRET))
#: The step that makes the key of the browsers of a job.
MADE = "invisible_core.testing.tracking"
#: A ``run:`` written on its line: YAML folds into the command any following line indented deeper than the key.
_ONE_LINE_RUN = re.compile(r"^(\s*(?:- )?)run: (?![|>])")
#: What a job says when it starts an engine: a virtual display, the engine handed to the tests (directly or by the action
#: of a candidate), its download, the runners of the end to end tests.
STARTS = re.compile(
    r"xvfb-run|INVPW_BINARY_PATH|STEALTHFOX_(?:E2E_)?BINARY|(?:invisible[-_]\w+(?:\.cli)?|cli) fetch\b|run_e2e\.py|"
    r"actions/engine-candidate|test_user_install_e2e\.py|wrapper_on_this_core\.py|-m ['\"]?e2e\b")
_JOB = re.compile(r"^  ([A-Za-z_][\w-]*):\s*(?:#.*)?$")
_CALL = re.compile(r"^    uses:\s*\./\.github/workflows/([\w.-]+)")
_INHERIT = re.compile(r"^\s*secrets:\s*inherit\s*(?:#.*)?$")


def jobs(text: str) -> Dict[str, List[str]]:
    """The jobs of a workflow, each with its lines; comment lines are not among them."""
    out: Dict[str, List[str]] = {}
    inside, current = False, None
    for line in text.splitlines():
        if re.match(r"^jobs:\s*(?:#.*)?$", line):
            inside = True
        elif inside:
            if line.lstrip().startswith("#"):
                continue
            if line and not line.startswith(" "):
                break
            job = _JOB.match(line)
            if job:
                current = job.group(1)
                out[current] = []
            elif current:
                out[current].append(line)
    return out


def _called(lines: List[str]) -> "str | None":
    return next((m.group(1) for m in map(_CALL.match, lines) if m), None)


def _folded(lines: List[str]) -> "str | None":
    """The line that the command making the key swallows, when it is written on the line of its ``run:``."""
    for i, line in enumerate(lines):
        start = _ONE_LINE_RUN.match(line)
        if start and MADE in line:
            after = next((later for later in lines[i + 1:] if later.strip()), "")
            if len(after) - len(after.lstrip(" ")) > len(start.group(1)):
                return after.strip()
    return None


def problems(folder, opens: Mapping[str, Iterable[str]], own_key: Mapping[str, Iterable[str]] = {},
             closed: Mapping[str, Mapping[str, str]] = {}) -> List[str]:
    """What is wrong with the workflows in ``folder``, as sentences; none when the rule holds.

    ``opens``: per file, the jobs that open the engine and make their key with the step. ``own_key``: the jobs that open it
    and whose test makes the key itself. ``closed``: per file, the jobs whose text reads like a start and open nothing, each
    with why."""
    texts = {p.name: p.read_text(encoding="utf-8") for p in sorted(pathlib.Path(folder).glob("*.y*ml"))}
    found = {name: jobs(text) for name, text in texts.items()}
    expected = {(name, job): made for listed, made in ((opens, True), (own_key, False))
                for name, names in listed.items() for job in names}
    excused = {(name, job) for name, names in closed.items() for job in names}
    out = ["%s: the job %s is listed and does not exist" % key
           for key in sorted(set(expected) | excused) if key[1] not in found.get(key[0], {})]

    # The workflows that open an engine, with the ones that call them.
    opening = {name for name, _ in expected}
    while True:
        more = {name for name, blocks in found.items() if any(_called(b) in opening for b in blocks.values())} - opening
        if not more:
            break
        opening |= more

    for name, blocks in found.items():
        for job, lines in blocks.items():
            where = "%s: the job %s" % (name, job)
            passed = any(PASSED.match(line) for line in lines)
            called = _called(lines)
            if called is not None:
                if called in opening:
                    if passed:
                        declared = triggers(texts.get(called, "")).get("workflow_call", [])
                        if not any(line.strip() == SECRET + ":" or line.strip().startswith(SECRET + ": {") for line in declared):
                            out.append("%s passes %s to %s, which does not declare it under workflow_call" % (where, SECRET, called))
                    elif not any(_INHERIT.match(line) for line in lines):
                        out.append("%s calls %s, which opens the engine, without passing %s" % (where, called, SECRET))
                elif passed:
                    out.append("%s passes %s to %s, which opens no engine" % (where, SECRET, called))
                continue
            if (name, job) in expected:
                if not passed:
                    out.append("%s opens the engine and does not pass %s" % (where, SECRET))
                if expected[(name, job)] and not any(MADE in line for line in lines):
                    out.append("%s opens the engine and has no step that makes its key (python -m %s)" % (where, MADE))
                if _folded(lines):
                    out.append("%s makes its key with a command that takes the line after it: %s" % (where, _folded(lines)))
                continue
            if any(SECRET in line for line in lines):
                out.append("%s has %s and opens no engine" % (where, SECRET))
            if (name, job) not in excused and any(STARTS.search(line) for line in lines):
                out.append("%s starts an engine by its text and is in no list" % where)
    return out
