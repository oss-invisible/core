"""The rules every workflow of a repository keeps (.github/actions/workflow-rules).

    python rules.py --root . --short-check ci.yml:short-check [--exceptions "file.yml[:job] = reason"]

1. Every `runs-on` is one of ALLOWED. Matrix values, include entries, the options of a dispatch choice and the
   expressions that end in a literal are followed; whatever cannot be followed to labels is red.
2. No `schedule`, `pull_request_target` or `workflow_run`.
3. A job that a change starts (push, pull_request, merge_group, release, repository_dispatch), directly or through
   local reusable workflows, has the short check among its ancestors, or is an exception with its reason.
4. A reusable workflow of another repository is one of the organization, cited by commit: its own repository checks
   its runners.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

ALLOWED = ("ubuntu-latest", "ubuntu-24.04", "ubuntu-22.04", "ubuntu-24.04-arm",
           "windows-latest", "windows-2025", "windows-2022", "windows-11-arm")
FORBIDDEN_EVENTS = {
    "schedule": "nothing runs on a date: start it from the job that produces the fact it depends on",
    "pull_request_target": "it gives this repository's token to code nobody has read: use pull_request",
    "workflow_run": "call the workflow with `uses:`, or add the job to the workflow that produces the result",
}
CHANGE_EVENTS = {"push", "pull_request", "merge_group", "release", "repository_dispatch"}
ORGANIZATION_CALL = re.compile(r"oss-invisible/[\w.-]+/\.github/workflows/[\w.-]+\.ya?ml@[0-9a-f]{40}")


class Unresolved(Exception):
    pass


def split_top(text: str, operator: str) -> list[str]:
    """Split an expression on an operator that is outside quotes and brackets."""
    parts, depth, quoted, start, i = [], 0, False, 0, 0
    while i < len(text):
        char = text[i]
        if quoted:
            quoted = char != "'"  # '' closes and opens again
        elif char == "'":
            quoted = True
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif depth == 0 and text.startswith(operator, i):
            parts.append(text[start:i])
            i += len(operator)
            start = i
            continue
        i += 1
    parts.append(text[start:])
    return [part.strip() for part in parts]


def of_expression(expression: str, reference) -> list:
    """Every value an expression can have. The value of `a && b` is b; a false `a` falls to the next `||`."""
    found = []
    for operand in split_top(expression, "||"):
        term = split_top(operand, "&&")[-1]
        if term.startswith("(") and term.endswith(")"):
            found += of_expression(term[1:-1], reference)
        elif re.fullmatch(r"'(?:[^']|'')*'", term):
            found.append(term[1:-1].replace("''", "'"))
        elif term.startswith("fromJSON(") and term.endswith(")"):
            for text in of_expression(term[len("fromJSON("):-1], reference):
                try:
                    found.append(json.loads(text))
                except (TypeError, ValueError):
                    raise Unresolved(term) from None
        elif re.fullmatch(r"(matrix|inputs)(\.[\w-]+)+", term):
            found += reference(term)
        else:
            raise Unresolved(term)
    return found


def expand(value, reference) -> list:
    """Every value a YAML value can have."""
    if not isinstance(value, str) or "${{" not in value:
        return [value]
    whole = re.fullmatch(r"\s*\$\{\{(.*)\}\}\s*", value, re.DOTALL)
    if not whole or "${{" in whole.group(1):
        raise Unresolved(value)
    return of_expression(whole.group(1).strip(), reference)


def lists_in(value, reference) -> list:
    found = []
    for items in expand(value, reference):
        if not isinstance(items, list):
            raise Unresolved(str(value))
        found += items
    return found


def matrix_values(job: dict, key: str, reference) -> list:
    found = []
    for matrix in expand((job.get("strategy") or {}).get("matrix"), reference):
        if not isinstance(matrix, dict):
            raise Unresolved(f"matrix.{key}")
        if key in matrix and key not in ("include", "exclude"):
            for item in lists_in(matrix[key], reference):
                found += expand(item, reference)
        if "include" in matrix:
            for entry in lists_in(matrix["include"], reference):
                if not isinstance(entry, dict):
                    raise Unresolved(f"matrix.include of matrix.{key}")
                if key in entry:
                    found += expand(entry[key], reference)
    if not found:
        raise Unresolved(f"matrix.{key} has no value")
    return found


def input_values(events: dict, name: str) -> list:
    if name in ((events.get("workflow_call") or {}).get("inputs") or {}):
        raise Unresolved(f"inputs.{name} is an input of workflow_call: any caller chooses it")
    spec = ((events.get("workflow_dispatch") or {}).get("inputs") or {}).get(name) or {}
    if spec.get("type") == "choice" and spec.get("options"):
        return [str(option) for option in spec["options"]]
    raise Unresolved(f"inputs.{name} is free text")


def reference_of(events: dict, job: dict):
    def reference(term: str) -> list:
        context, name, *path = term.split(".")
        found = matrix_values(job, name, reference) if context == "matrix" else input_values(events, name)
        for part in path:
            if not all(isinstance(value, dict) and part in value for value in found):
                raise Unresolved(term)
            found = [deeper for value in found for deeper in expand(value[part], reference)]
        return found
    return reference


def wrong_labels(events: dict, job: dict) -> list[str]:
    reference = reference_of(events, job)
    pending, labels = expand_or_say(job.get("runs-on"), reference), []
    if isinstance(pending, str):
        return [pending]
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            for item in value:
                more = expand_or_say(item, reference)
                if isinstance(more, str):
                    return [more]
                pending += more
        else:
            labels.append(value)
    wrong = sorted({f"the runner `{label}`" for label in labels if not (isinstance(label, str) and label in ALLOWED)})
    return wrong or ([] if labels else ["an empty `runs-on`"])


def expand_or_say(value, reference):
    """The values, or a sentence saying what could not be followed."""
    try:
        return expand(value, reference)
    except (Unresolved, RecursionError) as unresolved:
        return f"a `runs-on` that cannot be followed to labels ({unresolved})"


def events_of(data: dict) -> dict:
    # PyYAML reads the key `on` as True
    on = data.get("on", data.get(True))
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {event: None for event in on}
    return dict(on or {})


def needs_of(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def ancestors(jobs: dict, name: str) -> set[str]:
    found, todo = set(), needs_of(jobs[name])
    while todo:
        other = todo.pop()
        if other in jobs and other not in found:
            found.add(other)
            todo += needs_of(jobs[other])
    return found


def local_call(job: dict) -> str | None:
    uses = job.get("uses") or ""
    return uses.rsplit("/", 1)[-1] if uses.startswith("./.github/workflows/") else None


def read_exceptions(text: str) -> tuple[dict[str, str], list[str]]:
    exceptions, wrong = {}, []
    for line in (text or "").splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        key, _, reason = line.partition("=")
        if not reason.strip():
            wrong.append(f"exceptions: `{line.strip()}` has no reason. Fix: write it as `file.yml:job = reason`")
        exceptions[key.strip()] = reason.strip()
    return exceptions, wrong


def check(root: Path, short_check: str, exceptions_text: str = "") -> list[str]:
    folder = Path(root) / ".github" / "workflows"
    files = sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")])
    if not files:
        return [f"{folder}: no workflow found. Fix: give `root` the checkout of the repository"]
    exceptions, wrong = read_exceptions(exceptions_text)
    workflows = {}
    for path in files:
        try:
            workflows[path.name] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as error:
            wrong.append(f"{path.name}: not YAML ({error}). Fix: correct the file")

    for file, data in workflows.items():
        events = events_of(data)
        for event, how in FORBIDDEN_EVENTS.items():
            if event in events:
                wrong.append(f"{file}: it starts on `{event}`. Fix: remove the event; {how}")
        for name, job in (data.get("jobs") or {}).items():
            uses = job.get("uses")
            if uses:
                if local_call(job) is None and not ORGANIZATION_CALL.fullmatch(uses):
                    wrong.append(f"{file}, job {name}: it calls `{uses}`, whose runners nothing here checks. Fix: call "
                                 "a workflow of this repository, or one of oss-invisible cited by its 40-hex commit")
                elif local_call(job) not in (None, *workflows):
                    wrong.append(f"{file}, job {name}: it calls `{uses}`, which does not exist. Fix: the path")
                continue
            labels = wrong_labels(events, job)
            if labels:
                wrong.append(f"{file}, job {name}: {', '.join(labels)}. Fix: use one of {', '.join(ALLOWED)}, written "
                             "literally, in a matrix list, as the options of a `choice` input or as "
                             "`${{{{ <condition> && '<label>' || '<label>' }}}}`")

    short_file, _, short_job = short_check.rpartition(":")

    def provides(file: str, name: str, depth: int = 0) -> bool:
        job = workflows[file]["jobs"][name]
        if name == short_job and short_file in ("", file):
            return True
        callee = local_call(job)
        return depth < 4 and callee in workflows and any(
            provides(callee, other, depth + 1) for other in (workflows[callee].get("jobs") or {}))

    if not any(provides(file, name) for file, data in workflows.items() for name in (data.get("jobs") or {})):
        wrong.append(f"short check `{short_check}`: no job has this name. Fix: the `short-check` input")
        return wrong

    used, reported = set(), set()

    def walk(file: str, behind: bool, chain: list[tuple[str, str]]) -> None:
        jobs = workflows[file].get("jobs") or {}
        for name, job in jobs.items():
            here = behind or any(provides(file, other) for other in ancestors(jobs, name))
            callee = local_call(job)
            if callee in workflows and len(chain) < 4:
                walk(callee, here, [*chain, (file, name)])
            elif not here and not provides(file, name):
                steps = [*chain, (file, name)]
                keys = {key for f, n in steps for key in (f, f"{f}:{n}") if key in exceptions}
                if keys:
                    used.update(keys)
                elif (file, name) not in reported:
                    reported.add((file, name))
                    via = f" (reached from {', '.join(f'{f}:{n}' for f, n in chain)})" if chain else ""
                    wrong.append(f"{file}, job {name}: it does not wait for the short check `{short_check}`{via}. Fix: "
                                 f"add `needs: [{short_job}]`, or an exception with its reason")

    for file, data in workflows.items():
        if CHANGE_EVENTS & set(events_of(data)):
            walk(file, False, [])
    for key in exceptions:
        if key not in used:
            wrong.append(f"exceptions: `{key}` excuses no job. Fix: remove it")
    return wrong


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".")
    parser.add_argument("--short-check", required=True)
    parser.add_argument("--exceptions", default="")
    args = parser.parse_args(argv)
    wrong = check(Path(args.root), args.short_check, args.exceptions)
    for line in wrong:
        print(f"::error::{line}")
    if not wrong:
        print("workflow rules: kept")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
