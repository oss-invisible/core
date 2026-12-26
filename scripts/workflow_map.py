#!/usr/bin/env python3
"""The workflows of a repository and the Markdown that describes them must agree.

The script reads ``.github/workflows/*.yml`` and writes, between two markers of
one ``.md`` file, the table "workflow, what starts it, jobs, what the verdict
waits for, what it blocks". With ``--check`` it writes nothing and is red when:

* the block in the ``.md`` is not the one it generates;
* a ``.md`` names a workflow or a job that does not exist;
* a workflow exists and no ``.md`` names it (the generated block does not count).

It reads names, not sentences: a wrong sentence that names only things that
exist is not seen. The generated table is the part to trust.

A name a ``.md`` takes from another repository is listed, with the reason, in
``ci/workflow-map.json``::

    {"external": {"e2e.yml": "the wrapper's run"},
     "external_jobs": {"cargo-tests": "a job of the engine repository"},
     "skip": ["docs/history/*"]}

An entry that no ``.md`` uses, or that is a workflow of this repository, is red.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from pathlib import Path

import yaml

BEGIN = "<!-- workflow-map:begin -->"
END = "<!-- workflow-map:end -->"
CONFIG = "ci/workflow-map.json"

#: the required check of every repository, and the other names a verdict has had
VERDICT_JOBS = ("gate", "verdict")

#: ``.yml`` files that are not workflows and are not necessarily in the tree
NOT_WORKFLOWS = {"action.yml", "action.yaml", "dependabot.yml", "mkdocs.yml",
                 "docker-compose.yml", "config.yml"}

#: keys of a workflow file, not names of one ("the workflow `env`")
WORKFLOW_KEYS = {"on", "env", "permissions", "concurrency", "jobs"}

#: history, and vendored or generated trees
SKIPPED_DOCS = ("CHANGELOG*.md", "*/CHANGELOG*.md", "official_suite/*",
                "*/official_suite/*", "node_modules/*", "*/node_modules/*",
                "third_party/*", "wpt_bank/*")

YAML_NAME = re.compile(r"(?<![\w.*-])([A-Za-z0-9_][\w.-]*\.ya?ml)(?![\w-])")
TICKED = r"`([A-Za-z0-9_][\w.-]*)`"
SEPARATOR = r"(?:\s*,\s*(?:(?:and|or|e|o)\s+)?|\s+(?:and|or|e|o)\s+)"
LIST = r"`[A-Za-z0-9_][\w.-]*`(?:" + SEPARATOR + r"`[A-Za-z0-9_][\w.-]*`)*"
JOB_BEFORE = re.compile(r"\b(?:jobs?|lavor[oi])\s+(" + LIST + r")", re.IGNORECASE)
JOB_AFTER = re.compile(r"(" + LIST + r")\s+jobs?\b")
#: "job `x` of `y.yml`", "the `x` and `z` jobs in y.yml"
JOB_OF = re.compile(r"(?:\b(?:jobs?|lavor[oi])\s+(" + LIST + r")|(" + LIST + r")\s+jobs?)"
                    r"\s+(?:of|in|from|di|del|nel)\s+(?:the\s+)?`?(?:[\w.-]+/)*"
                    r"([\w.-]+\.ya?ml)", re.IGNORECASE)
JOB_COLON = re.compile(r"\b([\w.-]+\.ya?ml)`?(?::|#|\s*/\s*)`?([A-Za-z_][\w-]*)(?![\w-]|[./]\w)")
#: with a space after the colon it is a reference only when the backticked word ends the
#: clause: "`checks.yml`: `materialize` stops when ..." is a sentence about a command
JOB_SPACED = re.compile(r"\b([\w.-]+\.ya?ml)`?:\s+`([A-Za-z_][\w-]*)`(?=\s*(?:[.,;)|]|$))")
WORKFLOW_BY_NAME = (re.compile(TICKED + r"\s+workflow\b"),
                    re.compile(r"\bworkflow\s+" + TICKED, re.IGNORECASE))


def load_workflows(root: Path) -> dict[str, dict]:
    folder = root / ".github" / "workflows"
    found = {}
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if path.suffix in (".yml", ".yaml"):
                found[path.name] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return found


def triggers(workflow: dict) -> dict:
    # YAML 1.1 reads the key `on` as the boolean True
    on = workflow.get("on", workflow.get(True))
    if on is None:
        return {}
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {event: None for event in on}
    return dict(on)


def _text(value) -> str:
    return ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)


def starts_on(workflow: dict) -> str:
    parts = []
    for event, detail in triggers(workflow).items():
        if event == "schedule":
            parts.append("schedule " + " and ".join(e.get("cron", "?") for e in detail or []))
            continue
        filters = []
        if isinstance(detail, dict):
            for key in ("branches", "branches-ignore", "tags", "tags-ignore",
                        "paths", "paths-ignore", "types", "workflows"):
                if key in detail:
                    filters.append(f"{key}: {_text(detail[key])}")
        parts.append(f"{event} ({'; '.join(filters)})" if filters else str(event))
    return ", ".join(parts)


def jobs_of(workflow: dict) -> dict:
    return workflow.get("jobs") or {}


def needs_of(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def job_cell(job_id: str, job: dict) -> str:
    uses = job.get("uses")
    if uses:
        called = uses.split("@")[0].split("/")[-1]
        return f"{job_id} (calls {called})"
    return job_id


def job_names_of(workflow: dict) -> tuple[set, list]:
    """The ids and names of its jobs, and the patterns of the templated names."""
    names, patterns = set(), []
    for job_id, job in jobs_of(workflow).items():
        names.add(job_id)
        name = str(job.get("name", ""))
        if "${{" in name:
            pieces = re.split(r"\$\{\{.*?\}\}", name)
            if any(p.strip() for p in pieces):
                patterns.append(re.compile(".+".join(map(re.escape, pieces))))
        elif name:
            names.add(name)
    return names, patterns


def wrapped(line: str, after: str) -> str | None:
    """The line and the one that goes on with it, or None when nothing does."""
    after = re.sub(r"^\s*(?:>\s*)*", "", after)
    if not line.strip() or not after or re.match(r"(?:[-*+#|]|\d+\.)(?:\s|$)|```", after):
        return None
    return f"{line.rstrip()} {after}"


def publishes(job: dict) -> bool:
    for step in job.get("steps") or []:
        if "gh-action-pypi-publish" in str(step.get("uses", "")):
            return True
        if re.search(r"\bgh release (?:create|edit|upload)\b|\btwine upload\b",
                     str(step.get("run", ""))):
            return True
    return False


def verdict_of(workflow: dict) -> tuple[str, list[str]] | None:
    for job_id, job in jobs_of(workflow).items():
        if job_id in VERDICT_JOBS or job.get("name") in VERDICT_JOBS:
            return job_id, needs_of(job)
    return None


def blocks(workflow: dict) -> str:
    found = []
    on = triggers(workflow)
    verdict = verdict_of(workflow)
    if verdict and verdict[0] == "gate" and ({"pull_request", "merge_group"} & set(on)):
        found.append("the merge (required check `gate`)")
    for job_id, job in jobs_of(workflow).items():
        if publishes(job):
            after = ", ".join(needs_of(job))
            found.append(f"publishing: `{job_id}`" + (f" after {after}" if after else " (waits for no job)"))
    return "; ".join(found) or "-"


def table(workflows: dict[str, dict]) -> str:
    lines = ["| workflow | starts on | jobs | the verdict waits for | blocks |",
             "|---|---|---|---|---|"]
    for name, workflow in workflows.items():
        verdict = verdict_of(workflow)
        waits = "-"
        if verdict:
            waits = f"{verdict[0]}: {', '.join(verdict[1]) or 'nothing'}"
        cells = [f"`{name}`", starts_on(workflow),
                 ", ".join(job_cell(i, j) for i, j in jobs_of(workflow).items()), waits,
                 blocks(workflow)]
        lines.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
    return "\n".join(lines)


def repo_files(root: Path) -> list[str]:
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__", ".venv")]
        for name in files:
            found.append((Path(folder) / name).relative_to(root).as_posix())
    return sorted(found)


def split_block(text: str) -> tuple[str, str, str] | None:
    """(before the block, the block's content, after it), or None."""
    lines = text.split("\n")
    begins = [i for i, line in enumerate(lines) if line.strip() == BEGIN]
    ends = [i for i, line in enumerate(lines) if line.strip() == END]
    if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0]:
        return None
    b, e = begins[0], ends[0]
    return "\n".join(lines[:b + 1]), "\n".join(lines[b + 1:e]), "\n".join(lines[e:])


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


class Map:
    def __init__(self, root: Path):
        self.root = root
        self.workflows = load_workflows(root)
        config_path = root / CONFIG
        self.config = json.loads(read(config_path)) if config_path.is_file() else {}
        files = repo_files(root)
        skip = SKIPPED_DOCS + tuple(self.config.get("skip", ()))
        self.docs = [f for f in files if f.endswith(".md")
                     and not any(fnmatch.fnmatch(f, pattern) for pattern in skip)]
        self.other_yaml = {f.rsplit("/", 1)[-1] for f in files
                           if f.endswith((".yml", ".yaml")) and not f.startswith(".github/workflows/")}
        self.other_yaml |= NOT_WORKFLOWS

    # -- the generated block -------------------------------------------------

    def documents_with_the_block(self) -> list[str]:
        return [d for d in self.docs
                if any(line.strip() == BEGIN for line in read(self.root / d).split("\n"))]

    def block_problems(self) -> list[str]:
        holders = self.documents_with_the_block()
        if len(holders) != 1:
            return [f"block: {len(holders)} .md files hold `{BEGIN}`, exactly one must "
                    f"({', '.join(holders) or 'none'})"]
        parts = split_block(read(self.root / holders[0]))
        if parts is None:
            return [f"block: {holders[0]} needs one `{BEGIN}` followed by one `{END}`"]
        if parts[1].strip() != table(self.workflows):
            return [f"block: {holders[0]} is not what the workflows say; "
                    "run `python scripts/workflow_map.py` and commit the result"]
        return []

    def write(self, document: str) -> None:
        path = self.root / document
        parts = split_block(read(path))
        if parts is None:
            raise SystemExit(f"{document} needs one `{BEGIN}` followed by one `{END}`")
        path.write_text("\n".join((parts[0], table(self.workflows), parts[2])),
                        encoding="utf-8", newline="\n")

    # -- the names -------------------------------------------------------------

    def prose(self, document: str) -> str:
        text = read(self.root / document)
        parts = split_block(text)
        if parts:
            # keep the line numbers: the block becomes empty lines
            text = "\n".join((parts[0], "\n" * parts[1].count("\n"), parts[2]))
        return text

    def name_problems(self) -> list[str]:
        per_workflow = {n: job_names_of(w) for n, w in self.workflows.items()}
        job_names = set().union(*(names for names, _ in per_workflow.values()))
        patterns = [p for _, found in per_workflow.values() for p in found]
        stems = {n.rsplit(".", 1)[0] for n in self.workflows}
        by_name = stems | {str(w.get("name", "")) for w in self.workflows.values()}
        external = self.config.get("external", {})
        external_jobs = self.config.get("external_jobs", {})
        used, named, problems = set(), set(), []

        def job_exists(job: str) -> bool:
            return job in job_names or any(p.fullmatch(job) for p in patterns)

        def check_job(job: str, where: str) -> None:
            if job in external_jobs:
                used.add(job)
            if not job_exists(job) and job not in external_jobs:
                problems.append(f"{where}: names the job `{job}`, which no workflow has")

        def check_names(text: str, where: str, boundary: int = 0) -> None:
            """The workflows and jobs ``text`` names. With ``boundary``, only the names
            that begin before it and end after it: the ones a line break had split."""
            def found_by(pattern):
                return (m for m in pattern.finditer(text)
                        if not boundary or m.start() < boundary < m.end())

            for pattern in WORKFLOW_BY_NAME:
                for match in found_by(pattern):
                    name = match.group(1)
                    if name.endswith((".yml", ".yaml")) or name in WORKFLOW_KEYS:
                        continue  # a file name (read below), or "the workflow `env`"
                    if name in external:
                        used.add(name)
                    if name in stems:
                        named.update(n for n in self.workflows if n.rsplit(".", 1)[0] == name)
                    elif name not in by_name and name not in external:
                        problems.append(f"{where}: names the workflow `{name}`, which does not exist")
            for pattern in (JOB_BEFORE, JOB_AFTER):
                for match in found_by(pattern):
                    for job in re.findall(TICKED, match.group(1)):
                        if not job.endswith((".yml", ".yaml")):
                            check_job(job, where)
            for match in found_by(JOB_OF):
                name = match.group(3)
                if name not in per_workflow:
                    continue
                names, templated = per_workflow[name]
                for job in re.findall(TICKED, match.group(1) or match.group(2)):
                    if job not in names and not any(p.fullmatch(job) for p in templated):
                        problems.append(f"{where}: names the job `{job}` of `{name}`, which it does not have")
            for match in (*found_by(JOB_COLON), *found_by(JOB_SPACED)):
                name, job = match.groups()
                if name in self.workflows and job not in jobs_of(self.workflows[name]):
                    problems.append(f"{where}: names the job `{job}` of `{name}`, which it does not have")

        for document in self.docs:
            lines = self.prose(document).split("\n")
            for number, line in enumerate(lines, 1):
                where = f"{document}:{number}"
                for match in YAML_NAME.finditer(line):
                    name = match.group(1)
                    before = line[:match.start()]
                    folder = re.search(r"([\w.-]+)/$", before)
                    if folder and folder.group(1) != "workflows":
                        continue
                    if name in external:
                        used.add(name)
                    # `.yaml` is mostly a file of Mozilla's sources (StaticPrefList.yaml):
                    # it is a workflow only when its path says so
                    if (name.endswith(".yaml") and name not in self.workflows
                            and not (folder and folder.group(1) == "workflows")):
                        continue
                    if name in self.workflows:
                        named.add(name)
                    elif name not in external and name not in self.other_yaml:
                        problems.append(f"{where}: names the workflow `{name}`, which does not exist")
                check_names(line, where)
                both = wrapped(line, lines[number]) if number < len(lines) else None
                if both:
                    check_names(both, where, len(line.rstrip()))

        for name in self.workflows:
            if name not in named:
                problems.append(f".github/workflows/{name}: no .md names it")
        for name in list(external) + list(external_jobs):
            if name not in used:
                problems.append(f"{CONFIG}: `{name}` is listed as external and no .md uses it")
            if name in self.workflows:
                problems.append(f"{CONFIG}: `{name}` is listed as external and is a workflow here")
        return sorted(set(problems))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--check", action="store_true", help="write nothing, exit 1 on any difference")
    parser.add_argument("--doc", help="the .md to write, instead of the one that holds the markers")
    args = parser.parse_args(argv)
    found = Map(args.root)
    if not found.workflows:
        print("no workflow under .github/workflows", file=sys.stderr)
        return 1
    if args.check:
        problems = found.block_problems() + found.name_problems()
        for problem in problems:
            print(problem)
        print(f"{len(found.workflows)} workflows, {len(found.docs)} .md files, {len(problems)} problems")
        return 1 if problems else 0
    documents = [args.doc] if args.doc else found.documents_with_the_block()
    if len(documents) != 1:
        print(f"exactly one .md must hold `{BEGIN}`, found {len(documents)}", file=sys.stderr)
        return 1
    found.write(documents[0])
    print(f"written {documents[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
