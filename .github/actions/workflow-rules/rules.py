"""The rules every workflow of a repository keeps (.github/actions/workflow-rules).

    python rules.py --root . --short-check ci.yml:short-check [--exceptions "file.yml[:job] = reason"]
    python rules.py --root change --config-from base        (the check a change cannot switch off: see `guard_config`)

1. Every `runs-on` is one of ALLOWED. Matrix values, include entries, the options of a dispatch choice and the
   expressions that end in a literal are followed; whatever cannot be followed to labels is red.
2. A workflow starts on a change (push, pull_request, merge_group, release, repository_dispatch) or on a request
   (workflow_dispatch, workflow_call), and on nothing else: no `schedule`, `pull_request_target`, `workflow_run`, nor
   any event not named here.
3. A job that a change starts, directly or through local reusable workflows, has the short check among its ancestors
   and cannot run when it fails: no status function (`always()`, `!cancelled()`, `failure()`) in its `if`, or an `if`
   that cannot hold unless `needs.<job>.result == 'success'` for a job it needs that waits in the same way. Else it is
   an exception with its reason.
4. A reusable workflow of another repository is one of the organization, cited by commit: its own repository checks
   its runners.
5. With `round` and `images-job`: the matrix of the images job (what the key of a reused verdict records) holds the
   labels the round's jobs run on, no more and no less. The round is the jobs of the files named, with the local
   workflows they call; the labels of a workflow of another repository are declared in `external-labels`.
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
REQUEST_EVENTS = {"workflow_dispatch", "workflow_call"}
#: The status functions of an `if`: with one, GitHub no longer skips a job whose chain failed.
STATUS_FUNCTION = re.compile(r"\b(?:success|failure|cancelled|always)\s*\(")
ORGANIZATION_CALL = re.compile(r"oss-invisible/[\w.-]+/\.github/workflows/[\w.-]+\.ya?ml@[0-9a-f]{40}")
#: A step that runs these rules: the local path in this repository, or this path cited by commit in another one.
RULES_STEP = re.compile(r"(?:^|/)\.github/actions/workflow-rules(?:@[\w./-]+)?$")
#: What the guard reads from the base of a change and never from the change: what the rules are applied to.
HELD = ("short-check", "round", "images-job")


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


def demands(expression: str, proofs: set[str]) -> bool:
    """True when the expression of an `if` cannot hold unless one of `proofs` does: every side of an `||`, one of an `&&`."""
    sides = split_top(expression, "||")
    if len(sides) > 1:
        return all(demands(side, proofs) for side in sides)
    sides = split_top(expression, "&&")
    if len(sides) > 1:
        return any(demands(side, proofs) for side in sides)
    term = sides[0]
    if term.startswith("(") and term.endswith(")"):
        return demands(term[1:-1], proofs)
    return re.sub(r"\s", "", term) in proofs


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


def labels_of(events: dict, job: dict) -> list | str:
    """The labels a job can run on, or a sentence saying why they cannot be followed."""
    reference = reference_of(events, job)
    pending, labels = expand_or_say(job.get("runs-on"), reference), []
    if isinstance(pending, str):
        return pending
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            for item in value:
                more = expand_or_say(item, reference)
                if isinstance(more, str):
                    return more
                pending += more
        else:
            labels.append(value)
    return labels


def wrong_labels(events: dict, job: dict) -> list[str]:
    labels = labels_of(events, job)
    if isinstance(labels, str):
        return [labels]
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


def read_external(text: str) -> tuple[dict[str, list[str]], list[str]]:
    declared, wrong = {}, []
    for line in (text or "").splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        uses, _, labels = line.partition("=")
        names = [label.strip() for label in labels.split(",") if label.strip()]
        if not names:
            wrong.append(f"external-labels: `{line.strip()}` names no label. Fix: write it as `<uses> = label, label`")
        declared[uses.strip()] = names
    return declared, wrong


def round_images(workflows: dict, round_files: str, images_job: str, external_text: str = "") -> list[str]:
    """Rule 5: the labels the images job records are the labels the round runs on."""
    if not round_files and not images_job and not external_text.strip():
        return []
    if not (round_files and images_job):
        return ["round and images-job go together. Fix: give both inputs, or neither"]
    declared, wrong = read_external(external_text)
    images_file, _, images_name = images_job.rpartition(":")
    images = ((workflows.get(images_file) or {}).get("jobs") or {}).get(images_name)
    if images is None:
        return [*wrong, f"images-job `{images_job}`: no such job. Fix: write it as `file.yml:job`"]
    recorded = labels_of(events_of(workflows[images_file]), images)
    if isinstance(recorded, str):
        return [*wrong, f"images-job `{images_job}`: {recorded}. Fix: a literal matrix of labels"]

    wanted, used, seen = {}, set(), set()

    def walk(file: str) -> None:
        if file in seen:
            return
        seen.add(file)
        for name, job in (workflows[file].get("jobs") or {}).items():
            if (file, name) == (images_file, images_name):
                continue
            uses = job.get("uses")
            if uses:
                callee = local_call(job)
                if callee in workflows:
                    walk(callee)
                elif uses in declared:
                    used.add(uses)
                    for label in declared[uses]:
                        wanted.setdefault(label, f"{file}, job {name}")
                elif callee is None:
                    wrong.append(f"{file}, job {name}: the round calls `{uses}`, whose images nothing here knows. Fix: declare "
                                 "its labels in the `external-labels` input")
                continue
            labels = labels_of(events_of(workflows[file]), job)
            if not isinstance(labels, str):  # what cannot be followed is red by rule 1
                for label in labels:
                    wanted.setdefault(str(label), f"{file}, job {name}")

    for file in (part.strip() for part in round_files.split(",") if part.strip()):
        if file in workflows:
            walk(file)
        else:
            wrong.append(f"round: `{file}` is no workflow here. Fix: the file name")
    for uses in declared:
        if uses not in used:
            wrong.append(f"external-labels: `{uses}` is called by no job of the round. Fix: remove the line, or write the new commit")
    have = {str(label) for label in recorded}
    for label in sorted(set(wanted) - have):
        wrong.append(f"{wanted[label]}: runs on `{label}`, which `{images_job}` does not record, so a verdict would be reused after "
                     f"that image changed. Fix: add the label to its matrix")
    for label in sorted(have - set(wanted)):
        wrong.append(f"images-job `{images_job}`: records `{label}`, which no job of the round runs on. Fix: remove it")
    return wrong


def check(root: Path, short_check: str, exceptions_text: str = "", round_files: str = "", images_job: str = "",
          external_text: str = "") -> list[str]:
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
        for event in sorted(str(e) for e in set(events) - CHANGE_EVENTS - REQUEST_EVENTS - set(FORBIDDEN_EVENTS)):
            wrong.append(f"{file}: it starts on `{event}`, which is neither a change nor a request of ours. Fix: remove the event")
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

    wrong += round_images(workflows, round_files, images_job, external_text)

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

    def waits(file: str, name: str, asked: frozenset = frozenset()) -> bool:
        """The job cannot run unless the short check succeeded: GitHub skips it with its chain, or its `if` asks for the success."""
        jobs = workflows[file]["jobs"]
        if not any(provides(file, other) for other in ancestors(jobs, name)):
            return False
        condition = str(jobs[name].get("if", "")).strip()
        if not STATUS_FUNCTION.search(condition):
            return True
        proofs = {"success()"}
        for other in needs_of(jobs[name]):
            if other in jobs and other not in asked and (provides(file, other) or waits(file, other, asked | {name})):
                proofs |= {f"needs.{other}.result=='success'", f"'success'==needs.{other}.result"}
        whole = re.fullmatch(r"\$\{\{(.*)\}\}", condition, re.DOTALL)
        return demands(whole.group(1).strip() if whole else condition, proofs)

    used, reported = set(), set()

    def walk(file: str, behind: bool, chain: list[tuple[str, str]]) -> None:
        jobs = workflows[file].get("jobs") or {}
        for name, job in jobs.items():
            here = behind or waits(file, name)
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
                    if any(provides(file, other) for other in ancestors(jobs, name)):
                        wrong.append(f"{file}, job {name}: its `if` lets it run when the short check `{short_check}` fails{via}. "
                                     "Fix: ask `needs.<job>.result == 'success'` in the `if`, or an exception with its reason")
                    else:
                        wrong.append(f"{file}, job {name}: it does not wait for the short check `{short_check}`{via}. Fix: "
                                     f"add `needs: [{short_job}]`, or an exception with its reason")

    for file, data in workflows.items():
        if CHANGE_EVENTS & set(events_of(data)):
            walk(file, False, [])
    for key in exceptions:
        if key not in used:
            wrong.append(f"exceptions: `{key}` excuses no job. Fix: remove it")
    return wrong


def rules_steps(root: Path) -> list[tuple[str, dict[str, str]]]:
    """(`file:job`, `with`) of every step of a repository that runs these rules on its own workflows."""
    found = []
    folder = Path(root) / ".github" / "workflows"
    for path in sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")]):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue  # `check` says it is not YAML
        for name, job in (data.get("jobs") or {}).items():
            for step in job.get("steps") or []:
                given = step.get("with") or {}
                if RULES_STEP.search(str(step.get("uses") or "")) and "config-from" not in given:  # not the guard itself
                    found.append((f"{path.name}:{name}", {key: str(value) for key, value in given.items()}))
    return found


def new_exceptions(base, head) -> list[tuple[str, str]]:
    """(key, reason) of the exceptions the change writes and its base does not have. `base` and `head` give the workflows of a commit."""
    def written(tree):
        for data in tree.workflows().values():
            for job in (data.get("jobs") or {}).values():
                for step in job.get("steps") or []:
                    given = step.get("with") or {}
                    if RULES_STEP.search(str(step.get("uses") or "")) and "config-from" not in given:
                        return read_exceptions(str(given.get("exceptions", "")))[0]
        return {}
    old = written(base)
    return [(key, reason) for key, reason in written(head).items() if key not in old]


def guard_config(root: Path, base: Path) -> tuple[dict[str, str] | None, list[str], list[str]]:
    """(the inputs to check a change with, what is wrong, what the reviewer must see).

    HELD comes from the base: a change cannot rename the short check, or leave the reused round, in the same step that would be judged by
    it. An exception the change drops is gone; one it adds counts from the next change on. The
    labels of the called workflows come from the change, because a new commit of a called workflow needs them in the same change; what
    differs from the base is named."""
    held = rules_steps(base)
    if not held:
        return None, ["the base of the change runs these rules in no step, so there is nothing to hold it to. Fix: merge the step "
                      "that runs them first"], []
    wrong, notes = [], []
    if len({tuple(sorted(given.items())) for _, given in held}) > 1:
        wrong.append(f"the base runs these rules with different inputs ({', '.join(where for where, _ in held)}). Fix: one configuration")
    before = held[0][1]
    mine = rules_steps(root)
    if not mine:
        wrong.append("the change takes the step that runs these rules out of its workflows. Fix: keep it")
    theirs = mine[0][1] if mine else before
    given = {key: before.get(key, "") for key in HELD}
    for key in HELD:
        if "${{" in given[key]:
            wrong.append(f"`{key}` of the base is an expression, which cannot be read as data. Fix: write it literally")
        if theirs.get(key, "") != given[key]:
            notes.append(f"the change sets `{key}` to `{theirs.get(key, '')}`; the base's `{given[key]}` is what is checked")
    old, new = read_exceptions(before.get("exceptions", ""))[0], read_exceptions(theirs.get("exceptions", ""))
    wrong += new[1]
    counted = {key: reason for key, reason in new[0].items() if key in old}
    given["exceptions"] = "\n".join(f"{key} = {reason}" for key, reason in counted.items())
    notes += [f"the change adds to `exceptions`: {key} = {reason}" + ("" if key in counted else " (not counted yet)")
              for key, reason in new[0].items() if key not in old]
    given["external-labels"] = theirs.get("external-labels", "")
    old, new = read_external(before.get("external-labels", ""))[0], read_external(given["external-labels"])[0]
    notes += [f"the change adds to `external-labels`: {name} = {new[name]}" for name in new if new[name] != old.get(name)]
    return given, wrong, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".")
    parser.add_argument("--short-check", default="")
    parser.add_argument("--config-from", default="", help="a checkout of the base of the change: the guard's configuration")
    parser.add_argument("--exceptions", default="")
    parser.add_argument("--round", default="")
    parser.add_argument("--images-job", default="")
    parser.add_argument("--external-labels", default="")
    args = parser.parse_args(argv)
    if args.config_from:
        given, wrong, notes = guard_config(Path(args.root), Path(args.config_from))
        for line in notes:
            print(f"::warning::{line}")
        if given is not None:
            wrong += check(Path(args.root), given["short-check"], given["exceptions"], given["round"], given["images-job"],
                           given["external-labels"])
    elif not args.short_check:
        parser.error("--short-check is required without --config-from")
    else:
        wrong = check(Path(args.root), args.short_check, args.exceptions, args.round, args.images_job, args.external_labels)
    for line in wrong:
        print(f"::error::{line} Rule: the workflow rules listed at the top of .github/actions/workflow-rules/rules.py")
    if not wrong:
        print("workflow rules: kept")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
