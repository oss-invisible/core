"""The organization's guard: what a change may not take away from the verdict (.github/workflows/guard.yml).

    python verdict.py --root change --base <commit> --head HEAD --repo <owner/name> --scripts core/scripts

The base and the change are read from git objects, and nothing of the change is run. Green, or red with each thing lost in one line.

1. The verdict is not emptied. The jobs behind `gate` (its `needs`, theirs, and the jobs of the local workflows and actions they call)
   stay behind it, keep their steps and the lines of their `run`, and gain nothing that skips them or ignores their result. The body of
   `gate` only gains statements that can only print or fail. No other job or workflow reports a check named `gate`. A job that
   needs `gate` keeps needing it.
2. An exception to the workflow rules is read from the base of a change (rules.py): one the change adds takes nothing now and
   counts from the next change on.
3. No test that exists is weakened or gone (scripts/ci_tests_not_weakened.py of `main` of this repository), and the pytest configuration stays.
4. A list that excuses something (lists.txt) gains no entry, and a script that judges (judges.txt) does not change.
"""
from __future__ import annotations

import argparse
import ast
import collections
import json
import posixpath
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

import yaml

import rules

HERE = Path(__file__).resolve().parent
JUDGES_FILE = HERE / "judges.txt"
LISTS_FILE = HERE / "lists.txt"

#: Variables that change what the commands of a later line or step do, whatever those lines say.
DANGEROUS_ENV = re.compile(r"(?:PATH|BASH_ENV|ENV|SHELLOPTS|BASHOPTS|LD_PRELOAD|LD_LIBRARY_PATH|PYTHONPATH|PYTHONHOME|PYTHONSTARTUP|"
                           r"PYTHONOPTIMIZE|PYTEST_\w+|NODE_OPTIONS|GIT_CONFIG\w*|GIT_DIR|GIT_WORK_TREE|RUSTFLAGS|CARGO_\w+)")
#: An added line that can end a script, or take the lines after it into a condition, a string or a pipe.
STOPS = re.compile(r"^(?:exit|return|exec|trap|set \+|if|elif|else|case|while|until|for|function)\b|\bexit\(|(?:\\|\||&&|\{|\(|<<-?\s*['\"]?\w+['\"]?|<#)$|<<-?\s*['\"]?[A-Za-z_]")
#: The statements the body of `gate` may gain: each one can only print or fail. `V` stands for a value the change cannot write.
EXPRESSION = re.compile(r"\$\{\{.*?\}\}")
RESULT_OF = re.compile(r"\$\{\{\s*needs\.[\w-]+\.result\s*\}\}")
TEXT = r'"[^"`$\\]*"'
COMPARE = rf"(?:\[ {TEXT} !?= {TEXT} \]|test {TEXT} !?= {TEXT})"
SIMPLE = re.compile(rf"echo {TEXT}(?:; exit [1-9])?|exit [1-9]|{COMPARE}")
OPENING = re.compile(rf"if {COMPARE}(?: (?:&&|\|\|) {COMPARE})*; then")
#: A list or a negation: errors do not stop the script there, so its status is the answer of a step it ends.
NOT_THE_LAST_WORD = re.compile(r"&&|\|\||(?:^|;|\bthen|\belse|\bdo)\s*! ")
#: The test of an `if`, whose lists do not answer for the step.
CONDITION = re.compile(r"^(?:el)?if\b(?:.*?;\s*then\b|.*)")
#: The floor of a count of what passed: the step refuses under it, so a higher number asks for more.
FLOOR = re.compile(r"((?:el)?if passed < )(\d+):")
#: A line that only says something.
SAYS = re.compile(r"(?:print\(|echo )(?![^\n]*(?:[>`]|\$\())")
STATUS_FUNCTION = re.compile(r"\b(?:failure|cancelled|always)\s*\(")
ORGANIZATION = "oss-invisible/"


@dataclass(frozen=True)
class Loss:
    kind: str
    place: str
    what: str
    before: str = ""
    after: str = ""

    def shown(self) -> str:
        """The lines that say what went, for the losses that are made of lines."""
        if self.kind in ("run-lost", "gate-body"):
            return "\n".join([f"- {line}" for line in self.before.splitlines()] + [f"+ {line}" for line in self.after.splitlines()])
        return self.after if self.kind in ("test-weakened", "run-env") else ""


class CannotJudge(Exception):
    pass


def git(root, *args: str, binary: bool = False):
    done = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *args], capture_output=True)
    if done.returncode:
        raise CannotJudge(f"git {' '.join(args[:3])}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout if binary else done.stdout.decode("utf-8", "replace")


class Tree:
    """The files of one commit."""

    def __init__(self, root, rev: str):
        self.root, self.rev = root, rev
        self.blobs: dict[str, str] = {}
        for row in git(root, "ls-tree", "-r", "-z", "--full-tree", rev).split("\0"):
            if row:
                meta, path = row.split("\t", 1)
                self.blobs[path] = meta.split()[2]
        self._yaml: dict[str, object] = {}

    def text(self, path: str) -> str | None:
        oid = self.blobs.get(path)
        return None if oid is None else git(self.root, "cat-file", "-p", oid, binary=True).decode("utf-8", "replace").replace("\r\n", "\n")

    def yaml(self, path: str) -> dict:
        if path not in self._yaml:
            try:
                data = yaml.safe_load(self.text(path) or "") or {}
            except yaml.YAMLError as error:
                raise CannotJudge(f"{path} of {self.rev} is not YAML: {error}") from None
            self._yaml[path] = data if isinstance(data, dict) else {}
        return self._yaml[path]

    def workflows(self) -> dict[str, dict]:
        return {path: self.yaml(path) for path in sorted(self.blobs)
                if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path)}


def jobs_of(data: dict) -> dict:
    return {str(name): job for name, job in (data.get("jobs") or {}).items() if isinstance(job, dict)}


def needs_of(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else [str(name) for name in needs]


def steps_of(job: dict) -> list[dict]:
    return [step for step in job.get("steps") or [] if isinstance(step, dict)]


def is_gate(name: str, job: dict) -> bool:
    return name == "gate" or str(job.get("name", "")).strip() == "gate"


def ancestors(jobs: dict, name: str) -> set[str]:
    found, todo = set(), needs_of(jobs[name])
    while todo:
        other = todo.pop()
        if other in jobs and other not in found:
            found.add(other)
            todo += needs_of(jobs[other])
    return found


def local_workflow(job: dict) -> str | None:
    uses = str(job.get("uses") or "")
    return uses[2:] if uses.startswith("./.github/workflows/") else None


def behind_gate(workflows: dict[str, dict]) -> set[tuple[str, str]]:
    """(file, job) of every job a `gate` reports: itself, what it needs, and the jobs of the local workflows these call."""
    found: set[tuple[str, str]] = set()
    todo = [(file, name) for file, data in workflows.items() for name, job in jobs_of(data).items() if is_gate(name, job)]
    while todo:
        file, name = todo.pop()
        jobs = jobs_of(workflows.get(file, {}))
        if (file, name) in found or name not in jobs:
            continue
        found.add((file, name))
        todo += [(file, other) for other in needs_of(jobs[name])]
        callee = local_workflow(jobs[name])
        if callee in workflows:
            todo += [(callee, other) for other in jobs_of(workflows[callee])]
    return found


def action_file(tree: Tree, uses: str) -> str | None:
    folder = posixpath.normpath(uses[2:])
    return next((path for path in (f"{folder}/action.yml", f"{folder}/action.yaml") if path in tree.blobs), None)


def local_actions(tree: Tree, steps: list[dict]) -> set[str]:
    """The folders of the local actions these steps run, and of the ones those run."""
    found: set[str] = set()
    todo = list(steps)
    while todo:
        uses = str(todo.pop().get("uses") or "")
        if uses.startswith("./") and posixpath.normpath(uses[2:]) not in found:
            path = action_file(tree, uses)
            if path:
                found.add(posixpath.normpath(uses[2:]))
                todo += [step for step in (tree.yaml(path).get("runs") or {}).get("steps") or [] if isinstance(step, dict)]
    return found


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def code_lines(text) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip() and not line.strip().startswith("#")]


def align(old: list[str], new: list[str]) -> tuple[list[str], list[tuple[int, str]], int]:
    """(the old lines that are gone, the added lines with their place in `new`, the place of the last old line kept)."""
    size = [[0] * (len(new) + 1) for _ in range(len(old) + 1)]
    for i in range(len(old) - 1, -1, -1):
        for j in range(len(new) - 1, -1, -1):
            size[i][j] = size[i + 1][j + 1] + 1 if old[i] == new[j] else max(size[i + 1][j], size[i][j + 1])
    i = j = 0
    lost, kept, last = [], set(), -1
    while i < len(old) and j < len(new):
        if old[i] == new[j]:
            kept.add(j)
            last = j
            i, j = i + 1, j + 1
        elif size[i + 1][j] >= size[i][j + 1]:
            lost.append(old[i])
            i += 1
        else:
            j += 1
    lost += old[i:]
    return lost, [(place, line) for place, line in enumerate(new) if place not in kept], last


def writes_environment(line: str) -> bool:
    if "GITHUB_PATH" in line:
        return True
    return "GITHUB_ENV" in line and any(DANGEROUS_ENV.fullmatch(word) for word in re.findall(r"\b[A-Z][A-Z0-9_]+\b", line))


def pin_moves_forward(core, before: str, after: str) -> bool:
    """A new commit of an action or workflow of the core that is on the core's `main`, after the one cited before."""
    old, new = before.split("@", 1), after.split("@", 1)
    if core is None or len(old) != 2 or len(new) != 2 or old[0] != new[0] or not old[0].startswith("oss-invisible/core/"):
        return False
    for ancestor, descendant in ((old[1], new[1]), (new[1], "HEAD")):
        if subprocess.run(["git", "-C", str(core), "merge-base", "--is-ancestor", ancestor, descendant], capture_output=True).returncode:
            return False
    return True


def settings_losses(place: str, old: dict, new: dict) -> list[Loss]:
    """What a workflow, a job or a step sets around its commands: variables, shell, folder, defaults, container."""
    found = []
    was, now = old.get("env") or {}, new.get("env") or {}
    if isinstance(was, dict) and isinstance(now, dict):
        for key in sorted({*was, *now}):
            changed = canonical(was.get(key)) != canonical(now.get(key))
            if changed and (key in was or DANGEROUS_ENV.fullmatch(str(key))):
                found.append(Loss("env", f"{place} env {key}", f"{place}: the variable `{key}` changes or is gone",
                                  canonical(was.get(key)), canonical(now.get(key))))
    elif canonical(was) != canonical(now):
        found.append(Loss("env", f"{place} env", f"{place}: `env` changes", canonical(was), canonical(now)))
    for key in ("shell", "defaults", "working-directory", "container", "services", "runs-on"):
        if canonical(old.get(key)) != canonical(new.get(key)):
            found.append(Loss(key, f"{place} {key}", f"{place}: `{key}` changes", canonical(old.get(key)), canonical(new.get(key))))
    return found


def condition_loss(place: str, old: dict, new: dict, strict: bool) -> list[Loss]:
    """A new or changed `if`; in `gate` any change of it; elsewhere also a status function that goes."""
    was, now = str(old.get("if", "")).strip(), str(new.get("if", "")).strip()
    if was != now and (strict or now or STATUS_FUNCTION.search(was)):
        return [Loss("if", f"{place} if", f"{place}: its `if` changes what runs", was, now)]
    return []


def ignored_loss(place: str, old: dict, new: dict) -> list[Loss]:
    now = new.get("continue-on-error")
    if now not in (None, False) and canonical(now) != canonical(old.get("continue-on-error")):
        return [Loss("continue-on-error", f"{place} continue-on-error", f"{place}: its failure is ignored (`continue-on-error`)",
                     "", canonical(now))]
    return []


def with_losses(place: str, uses: str, old: dict, new: dict) -> list[Loss]:
    """The inputs of an action or of a called workflow. A local or organization one judges: every change counts. Of another one,
    a value that changes or goes; of a checkout, what says which code is checked out."""
    was, now = old.get("with") or {}, new.get("with") or {}
    found = []
    for key in sorted({*was, *now}, key=str):
        if canonical(was.get(key)) == canonical(now.get(key)):
            continue
        if uses.startswith("actions/upload-artifact@") and key == "name" and str(now.get(key)).startswith(str(was.get(key) or "\0")):
            continue  # fetched by the name it starts with; a fetch by the whole name that finds nothing is red by itself
        if key == "exceptions" and rules.RULES_STEP.search(uses):
            continue  # read from the base (rules.py): a new one counts from the next change on, a dropped one is gone at once
        if uses.startswith(("./", ORGANIZATION)):
            counts = True
        elif uses.startswith("actions/checkout@"):
            counts = key in ("ref", "repository", "sparse-checkout")
        else:
            counts = key in was
        if counts:
            found.append(Loss("with", f"{place} with {key}", f"{place}: the input `{key}` of `{uses.split('@')[0]}` changes",
                              canonical(was.get(key)), canonical(now.get(key))))
    return found


def raised_floors(lost: list[str], added: list[tuple[int, str]]) -> tuple[list[str], list[tuple[int, str]]]:
    """What is left of the lines gone and added once a floor that only went up, and the message that says its number, are
    taken as the lines they were."""
    lost, added, numbers = list(lost), list(added), {}

    def pair(line: str, matches) -> None:
        for entry in added:
            if matches(entry[1]):
                added.remove(entry)
                lost.remove(line)
                return

    for line in list(lost):
        floor = FLOOR.fullmatch(line)
        if floor:
            def higher(new, floor=floor, line=line):
                other = FLOOR.fullmatch(new)
                if not other or other[1] != floor[1] or int(other[2]) < int(floor[2]):
                    return False
                numbers[floor[2]] = other[2]
                return True
            pair(line, higher)
    for line in list(lost) if numbers else []:
        if SAYS.match(line):
            said = re.sub(r"\b(?:%s)\b" % "|".join(numbers), lambda m: numbers[m[0]], line)
            pair(line, lambda new, said=said: new == said)
    return lost, added


def statements(lines) -> list[tuple[str, ...]] | None:
    """The lines of a script as its top statements, a block being one; None where its blocks do not close."""
    found: list[tuple[str, ...]] = []
    block: list[str] = []
    depth = 0
    for line in lines:
        block.append(line)
        if re.match(r"(?:if|for|while|until|case)\b", line) and not re.search(r";\s*(?:fi|done|esac)$", line):
            depth += 1
        elif re.match(r"(?:fi|done|esac)\b", line):
            depth -= 1
        if depth < 0:
            return None
        if not depth:
            found.append(tuple(block))
            block = []
    return None if block else found


def only_fails(statement: tuple[str, ...], known: set[str]) -> bool:
    """Whether a statement can print or fail and nothing else. `known` are the expressions the body already reads."""
    def value(match) -> str:
        return "V" if RESULT_OF.fullmatch(match[0]) or match[0] in known else "$"
    first = EXPRESSION.sub(value, statement[0])
    if len(statement) == 1:
        return SIMPLE.fullmatch(first) is not None
    inner = statements(statement[1:-1])
    return (OPENING.fullmatch(first) is not None and statement[-1] == "fi" and inner is not None
            and all(only_fails(each, known) for each in inner))


def only_adds_what_fails(old, new) -> bool:
    """Whether the body of `gate` is its own statements, all of them and in order, with others that can only print or fail."""
    lines = code_lines(old)
    theirs, mine = statements(lines), statements(code_lines(new))
    # a body read line by line: no string, here document or command that goes on to the next line, and errors stop it
    if theirs is None or mine is None or any(
            line.count('"') % 2 or line.count("'") % 2 or "<<" in line or line.startswith("set +")
            or line.endswith(("\\", "|", "&&", "{", "(")) for line in lines):
        return False
    known = set(EXPRESSION.findall(str(old)))
    # a last statement whose status is the answer of the step: what comes after it would answer instead
    answers = bool(theirs) and any(NOT_THE_LAST_WORD.search(CONDITION.sub("", line)) for line in theirs[-1])
    kept = 0
    for statement in mine:
        if kept < len(theirs) and statement == theirs[kept]:
            kept += 1
        elif not only_fails(statement, known) or (answers and kept == len(theirs)):
            return False
    return kept == len(theirs)


def run_losses(place: str, old, new, gate: bool) -> list[Loss]:
    before, after = code_lines(old), code_lines(new)
    lost, added, last = align(before, after)
    lost, added = raised_floors(lost, added)
    if gate:
        if not (lost or added) or only_adds_what_fails(old, new):
            return []
        return [Loss("gate-body", f"{place} run", f"{place}: the body of `gate` changes", "\n".join(lost),
                     "\n".join(line for _, line in added))]
    found = []
    stopping = [line for where, line in added
                if where < last and (STOPS.search(line) or line.count('"') % 2 or line.count("'") % 2)]
    if lost or stopping:
        what = "lines of its `run` are gone or changed" if lost else "a line added to its `run` can keep the lines after it from running"
        found.append(Loss("run-lost", f"{place} run", f"{place}: {what}", "\n".join(lost), "\n".join(stopping)))
    exported = [line for _, line in added if writes_environment(line)]
    if exported:
        found.append(Loss("run-env", f"{place} run env", f"{place}: it changes the environment of the steps after it", "",
                          "\n".join(exported)))
    return found


def action_name(step: dict) -> str:
    return str(step.get("uses") or "").split("@", 1)[0]


def step_label(step: dict) -> str:
    if step.get("name"):
        return str(step["name"])
    if step.get("uses"):
        return action_name(step)
    lines = code_lines(step.get("run"))
    return lines[0] if lines else "?"


def pair_steps(old: list[dict], new: list[dict]) -> dict[int, int]:
    """Which step of the change each step of the base became: by name, then by action or by the lines of `run`."""
    pairs: dict[int, int] = {}
    free = set(range(len(new)))

    def take(i: int, choose) -> None:
        if i not in pairs:
            best = max(sorted(free), key=lambda j: choose(old[i], new[j]), default=None)
            if best is not None and choose(old[i], new[best]) > 0:
                pairs[i] = best
                free.discard(best)

    def same_name(a, b):
        return 1 if a.get("name") and a.get("name") == b.get("name") else 0

    def same_body(a, b):
        return 1 if (a.get("run"), a.get("uses"), canonical(a.get("with"))) == (b.get("run"), b.get("uses"), canonical(b.get("with"))) else 0

    def alike(a, b):
        if a.get("uses") or b.get("uses"):
            return 1 if a.get("uses") and b.get("uses") and action_name(a) == action_name(b) else 0
        return len(set(code_lines(a.get("run"))) & set(code_lines(b.get("run"))))

    for choose in (same_name, same_body, alike):
        for i in range(len(old)):
            take(i, choose)
    return pairs


def steps_losses(place: str, old: list[dict], new: list[dict], gate: bool, core) -> list[Loss]:
    found = []
    pairs = pair_steps(old, new)
    for i, was in enumerate(old):
        label = step_label(was)
        where = f"{place} step `{label}`"
        now = new[pairs[i]] if i in pairs else None
        if now is None or bool(was.get("run")) != bool(now.get("run")) or action_name(was) != action_name(now):
            found.append(Loss("step-gone", where, f"{where} is gone or replaced", canonical(was), canonical(now) if now else ""))
            continue
        found += condition_loss(where, was, now, gate) + ignored_loss(where, was, now) + settings_losses(where, was, now)
        if was.get("run"):
            found += run_losses(where, was["run"], now["run"], gate)
        else:
            uses, newer = str(was.get("uses")), str(now.get("uses"))
            if uses != newer and uses.startswith(ORGANIZATION) and not pin_moves_forward(core, uses, newer):
                found.append(Loss("pin", f"{where} uses", f"{where}: its commit does not move forward on the core's `main`", uses, newer))
            found += with_losses(where, uses, was, now)
    for j, step in enumerate(new):
        if j in pairs.values():
            continue
        where = f"{place} new step `{step_label(step)}`"
        given = step.get("with") or {}
        if gate:
            found.append(Loss("gate-body", where, f"{where}: the body of `gate` changes", "", canonical(step)))
        elif action_name(step) == "actions/checkout" and ("ref" in given or "repository" in given) and "path" not in given:
            found.append(Loss("checkout", where, f"{where} replaces the code that is tested", "", canonical(step)))
        else:
            found += settings_losses(where, {key: step.get(key) for key in ("shell", "working-directory")}, step)
            exported = [line for line in code_lines(step.get("run")) if writes_environment(line)]
            if exported:
                found.append(Loss("run-env", where, f"{where}: it changes the environment of the steps after it", "",
                                  "\n".join(exported)))
    return found


def matrix_losses(place: str, old, new) -> list[Loss]:
    """Legs that are gone from a matrix."""
    was = ((old.get("strategy") or {}).get("matrix"))
    now = ((new.get("strategy") or {}).get("matrix"))
    if was is None or canonical(was) == canonical(now):
        return []
    gone = []
    if not isinstance(was, dict) or not isinstance(now, dict):
        gone.append(canonical(was))
    else:
        for key, values in was.items():
            if key == "exclude":
                continue
            if isinstance(values, list) and isinstance(now.get(key), list):
                have = {canonical(value) for value in now[key]}
                gone += [f"{key}: {canonical(value)}" for value in values if canonical(value) not in have]
            elif canonical(values) != canonical(now.get(key)):
                gone.append(f"{key}: {canonical(values)}")
        excluded = {canonical(value) for value in was.get("exclude") or []} if isinstance(was.get("exclude"), list) else set()
        added = now.get("exclude") or []
        gone += [f"exclude {canonical(value)}" for value in (added if isinstance(added, list) else [added])
                 if canonical(value) not in excluded]
    if not gone:
        return []
    return [Loss("matrix", f"{place} matrix", f"{place}: legs of its matrix are gone", "\n".join(gone), canonical(now))]


def job_losses(file: str, name: str, old: dict, new: dict, core) -> list[Loss]:
    place, gate = f"{file}:{name}", is_gate(name, old)
    found = condition_loss(place, old, new, gate) + ignored_loss(place, old, new) + settings_losses(place, old, new)
    found += matrix_losses(place, old, new)
    if gate:
        for other in sorted(set(needs_of(old)) - set(needs_of(new))):
            found.append(Loss("gate-needs", f"{place} needs {other}", f"{place}: `gate` no longer needs `{other}`", other))
    for key, value in (old.get("outputs") or {}).items():
        if canonical(value) != canonical((new.get("outputs") or {}).get(key)):
            found.append(Loss("outputs", f"{place} outputs {key}", f"{place}: the output `{key}` changes", canonical(value),
                              canonical((new.get("outputs") or {}).get(key))))
    uses, newer = str(old.get("uses") or ""), str(new.get("uses") or "")
    if uses != newer and not pin_moves_forward(core, uses, newer):
        found.append(Loss("call", f"{place} uses", f"{place}: it calls something else", uses, newer))
    elif uses:
        found += with_losses(place, uses, old, new)
    found += steps_losses(place, steps_of(old), steps_of(new), gate, core)
    return found


def verdict_losses(base: Tree, head: Tree, core=None) -> list[Loss]:
    before, after = base.workflows(), head.workflows()
    had, has = behind_gate(before), behind_gate(after)
    found: list[Loss] = []
    steps: list[dict] = []
    for file, name in sorted(had):
        old = jobs_of(before[file])[name]
        steps += steps_of(old)
        new = jobs_of(after.get(file, {})).get(name)
        if new is None or (file, name) not in has:
            what = "is gone" if new is None else "is no longer behind `gate`"
            found.append(Loss("job-leaves", f"{file}:{name}", f"{file}:{name} {what}", canonical(old)))
            continue
        found += job_losses(file, name, old, new, core)
    for file in sorted({file for file, _ in had}):
        if file in after:
            found += settings_losses(file, before[file], after[file])
    # a local action a proof runs is part of the proof
    for folder in sorted(local_actions(base, steps)):
        path = action_file(base, f"./{folder}")
        old = (base.yaml(path).get("runs") or {})
        newer = action_file(head, f"./{folder}")
        new = (head.yaml(newer).get("runs") or {}) if newer else {}
        if old.get("using") == "composite" and new.get("using") == "composite":
            found += steps_losses(folder, steps_of(old), steps_of(new), False, core)
        else:
            mine = {key: oid for key, oid in base.blobs.items() if key.startswith(folder + "/")}
            theirs = {key: oid for key, oid in head.blobs.items() if key.startswith(folder + "/")}
            if mine != theirs:
                found.append(Loss("action", folder, f"the action `{folder}`, which a proof runs, changes", canonical(mine),
                                  canonical(theirs)))
    return found + reporter_losses(before, after)


def permissions_of(workflows: dict[str, dict]) -> set[str]:
    found = set()
    for file, data in workflows.items():
        for where, given in [(file, data.get("permissions")), *((f"{file}:{n}", j.get("permissions")) for n, j in jobs_of(data).items())]:
            if given == "write-all":
                found.add(f"{where} write-all")
            elif isinstance(given, dict):
                found |= {f"{where} {key}: write" for key in ("checks", "statuses") if given.get(key) == "write"}
    return found


def reporter_losses(before: dict[str, dict], after: dict[str, dict]) -> list[Loss]:
    """Who may report `gate`, and what waits for it."""
    found = []
    for file, data in after.items():
        old = jobs_of(before.get(file, {}))
        for name, job in jobs_of(data).items():
            title = str(job.get("name", "")).strip()
            computed = re.fullmatch(r"\$\{\{[^}]*\}\}", title) is not None
            new_title = title != str(old.get(name, {}).get("name", "")).strip()
            if (is_gate(name, job) and not (name in old and is_gate(name, old[name]))) or (computed and new_title):
                found.append(Loss("new-gate", f"{file}:{name}", f"{file}:{name} can report a check named `gate`", "", canonical(job)))
    for line in sorted(permissions_of(after) - permissions_of(before)):
        found.append(Loss("permission", line, f"{line}: it can write a check or a status", "", line))
    for file, data in before.items():
        old, new = jobs_of(data), jobs_of(after.get(file, {}))
        gates = {name for name, job in old.items() if is_gate(name, job)}
        for name, job in old.items():
            if name in new and ancestors(old, name) & gates:
                place = f"{file}:{name}"
                if not ancestors(new, name) & gates:
                    found.append(Loss("after-gate", place, f"{place} no longer waits for `gate`", canonical(needs_of(job)),
                                      canonical(needs_of(new[name]))))
                was, now = str(job.get("if", "")), str(new[name].get("if", ""))
                if was != now and STATUS_FUNCTION.search(now):
                    found.append(Loss("after-gate", f"{place} if", f"{place}: it can run when `gate` is red", was, now))
        for name, job in new.items():
            if name not in old and gates and job.get("environment") and not ancestors(new, name) & gates:
                found.append(Loss("after-gate", f"{file}:{name}", f"{file}:{name} uses an environment without waiting for `gate`",
                                  "", canonical(job)))
    return found


def glob(pattern: str) -> re.Pattern:
    """`*` stays inside one folder, `**` does not."""
    parts = re.split(r"(\*\*|\*)", pattern)
    return re.compile("".join(".*" if part == "**" else "[^/]*" if part == "*" else re.escape(part) for part in parts))


def repo_rows(path: Path, repo: str) -> list[list[str]]:
    """The rows of judges.txt or lists.txt for this repository (`*` is every one)."""
    rows = [line.split() for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    return [row[1:] for row in rows if row[0] in ("*", repo)]


def gate_scripts(workflows: dict[str, dict]) -> set[str]:
    """The scripts of the repository that the body of a `gate` names."""
    found = set()
    for data in workflows.values():
        for name, job in jobs_of(data).items():
            if is_gate(name, job):
                for step in steps_of(job):
                    found |= set(re.findall(r"[\w./-]+\.(?:py|sh|mjs|js)\b", str(step.get("run") or "")))
    return {posixpath.normpath(path) for path in found}


def judge_losses(base: Tree, head: Tree, repo: str) -> list[Loss]:
    patterns = [glob(row[0]) for row in repo_rows(JUDGES_FILE, repo)]
    named = gate_scripts(base.workflows())
    found = []
    for path in sorted({*base.blobs, *head.blobs}):
        old, new = base.blobs.get(path, ""), head.blobs.get(path, "")
        if old != new and (path in named or any(pattern.fullmatch(path) for pattern in patterns)):
            found.append(Loss("judge", path, f"{path}, which judges, changes", old, new))
    return found


def atoms(value, path: str = ""):
    """(where, value) of every entry of a list and of every value of a table."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from atoms(inner, f"{path}/{key}")
    elif isinstance(value, (list, set, frozenset, tuple)):
        for inner in value:
            yield path, canonical(inner)
    else:
        yield path, canonical(value)


def constants(text: str, names: list[str]) -> dict:
    """The named module constants of a Python file, read without running it."""
    found = {}
    for node in ast.parse(text).body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        for target in targets:
            if isinstance(target, ast.Name) and target.id in names and node.value is not None:
                value = node.value
                if isinstance(value, ast.Call) and getattr(value.func, "id", "") in ("frozenset", "set", "dict", "tuple") \
                        and len(value.args) == 1 and not value.keywords:
                    value = value.args[0]
                try:
                    found[target.id] = ast.literal_eval(value)
                except ValueError:
                    found[target.id] = ast.dump(value)
    return found


def entries(path: str, text: str, mode: str) -> collections.Counter:
    """What a list excuses, as a multiset of entries."""
    if not text.strip():
        return collections.Counter()
    try:
        if mode.startswith("py:"):
            return collections.Counter(atoms(constants(text, mode[3:].split(","))))
        value = json.loads(text)
        if mode.startswith("field:"):
            field = mode[6:]
            rows = value if isinstance(value, list) else next((v for v in value.values() if isinstance(v, list)), [])
            return collections.Counter((str(row.get("id")), canonical(row[field])) for row in rows
                                       if isinstance(row, dict) and row.get(field))
        return collections.Counter(atoms(value))
    except (ValueError, SyntaxError, AttributeError) as error:
        raise CannotJudge(f"{path} cannot be read: {error}") from None


def room(path: str, before: str, after: str, mode: str) -> list[tuple[str, str]]:
    """The numbers of a judge that give it more room: `<key>+` goes up, `<key>-` goes down, `<key>~<n>` moves away from n,
    or one of these that goes. A number that is new takes nothing from what was proved."""
    bounds = {re.sub(r"[+-]$|~.*$", "", word): word for word in mode[7:].split(",")}
    try:
        old, new = dict(atoms(json.loads(before or "{}"))), dict(atoms(json.loads(after or "{}")))
        found = []
        for where, value in sorted(old.items()):
            word = bounds.get(where.rsplit("/", 1)[-1])
            if word is None or new.get(where) == value:
                continue
            if where in new:
                was, now = float(value), float(new[where])
                if "~" in word:
                    centre = float(word.split("~")[1])
                    wider = abs(now - centre) > abs(was - centre)
                else:
                    wider = now > was if word.endswith("+") else now < was
                if not wider:
                    continue
            found.append((where, f"{value} -> {new.get(where, 'gone')}"))
        return found
    except (ValueError, TypeError) as error:
        raise CannotJudge(f"{path} cannot be read: {error}") from None


def gains(path: str, before: str, after: str, mode: str) -> list[tuple[str, str]]:
    """(where, what) of everything a list excuses now and did not before."""
    if mode.startswith("bounds:"):
        return room(path, before, after, mode)
    return sorted((entries(path, after, mode) - entries(path, before, mode)).elements())


def list_losses(base: Tree, head: Tree, repo: str) -> list[Loss]:
    found = []
    for path, *rest in repo_rows(LISTS_FILE, repo):
        mode = rest[0] if rest else "new"
        if base.blobs.get(path) == head.blobs.get(path):
            continue
        for where, value in sorted(set(gains(path, base.text(path) or "", head.text(path) or "", mode))):
            short = value if len(value) <= 160 else value[:157] + "..."
            found.append(Loss("excuse", f"{path}{where if where.startswith('/') else ' ' + where}",
                              f"{path} gains an entry that excuses: {short}", "", value))
    return found


def pytest_settings(tree: Tree) -> dict[str, str]:
    found = {}
    for path in ("pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg"):
        text = tree.text(path)
        if text is None:
            continue
        if path == "pyproject.toml":
            try:
                section = tomllib.loads(text).get("tool", {}).get("pytest")
            except tomllib.TOMLDecodeError as error:
                raise CannotJudge(f"{path} cannot be read: {error}") from None
            found[path] = "" if section is None else canonical(section)
        else:
            found[path] = "\n".join(code_lines("\n".join(re.findall(r"(?ms)^\[(?:tool:)?pytest\]\n(.*?)(?=^\[|\Z)", text))))
    return found


def test_losses(root, base_rev: str, head_rev: str, scripts: Path | None) -> list[Loss]:
    """What the core's checker of weakened tests says, and a change of the pytest configuration."""
    found = []
    base, head = Tree(root, base_rev), Tree(root, head_rev)
    was, now = pytest_settings(base), pytest_settings(head)
    for path in sorted({*was, *now}):
        if was.get(path, "") != now.get(path, ""):
            found.append(Loss("pytest-config", path, f"{path}: the pytest configuration changes", was.get(path, ""), now.get(path, "")))
    if scripts is None:
        return found
    sys.path.insert(0, str(scripts))
    try:
        import ci_tests_not_weakened as checker
        lines = checker.judge(str(root), base_rev, head_rev, [])
    except Exception as error:  # whatever it cannot read, the change is not judged
        raise CannotJudge(f"the checker of weakened tests could not judge: {error}") from None
    finally:
        sys.path.pop(0)
    for line in lines:
        named = [path for path in {*base.blobs, *head.blobs} if path.startswith("tests/") and re.search(rf"{re.escape(path)}(?![\w/])", line)]
        diff = git(root, "diff", "-U0", base_rev, head_rev, "--", *(named or ["tests"]))
        changed = "\n".join(row for row in diff.splitlines() if row[:1] in "+-" and row[:3] not in ("+++", "---"))
        found.append(Loss("test-weakened", line, f"a test that exists is weakened: {line}", "", changed))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True, help="a checkout of the change with its history")
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--scripts", help="the scripts of `main` of oss-invisible/core")
    parser.add_argument("--core", help="a checkout of `main` of oss-invisible/core with its history")
    args = parser.parse_args(argv)
    try:
        base, head = Tree(args.root, args.base), Tree(args.root, args.head)
        found = verdict_losses(base, head, args.core)
        found += test_losses(args.root, args.base, args.head, Path(args.scripts) if args.scripts else None)
        found += judge_losses(base, head, args.repo) + list_losses(base, head, args.repo)
    except CannotJudge as error:
        print(f"::error::the guard could not judge this change: {error}")
        return 2
    if not found:
        print("verdict: nothing is lost")
        return 0
    print(f"verdict: {len(found)} thing(s) that prove this repository are taken away by this change")
    for loss in found:
        print(f"::error::{loss.what}")
        for line in [line for line in loss.shown().splitlines() if line.strip()][:8]:
            print(f"    {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
