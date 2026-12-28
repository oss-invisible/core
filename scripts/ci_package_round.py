"""THE ROUND OF THE PACKAGE THAT PROVED THIS CORE. The browser rows of the core run once, in the package (oss-invisible/playwright,
tests.yml), not a second time here. A full green round of the package on a core built from a commit uploads `round-core-<tree of
that core>` with `round.json`: the tree of the package, the tree of the core, the engine with the sha256 of its archives, and the git
objects of the list and of the judge it was read with. A core is published, and a pull request raises its number, only when such a
round exists for that very tree of the core, ran on the published engine the seal of the core names, and ran on the tree the package
has at this moment on its main or on `release/<N>.x`, N the engine of the core, judged with the list and the judge of that place,
and GitHub says the run itself ran that tree. A round of a change of the package that was never merged proves nothing, and nor
does a round started by a pull request. A line whose tests.yml uploads no record (77 to 79) has no round that can be read, and no
command is printed for it.

    python scripts/ci_package_round.py pull-request --package DIR              the checkout is the merge commit of the pull request
    python scripts/ci_package_round.py publish --sha SHA --package DIR [--report]

`--package` is a checkout of the package's main: its scripts/ci_round.py says which files are the list and the judge (`lists_of`).
The head of the release line is fetched into it from its origin.

`--report` is the replay of the publication (publish.yml), which walks a version already out: the answer is printed and does
not stop it.

Exit 0: a round proved the core (its run is printed), or nothing is asked. Exit 1: none does; why, and the command that starts
one, are printed.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PACKAGE = "oss-invisible/playwright"
WORKFLOW = ".github/workflows/tests.yml"
#: The events whose run executes the tree GitHub names for it. A pull request run does not: its `head_commit` is the head, and the
#: workflow that runs is the one of the merge of the head with the base.
PROVING_EVENTS = ("merge_group", "workflow_dispatch")
ARTIFACT = "round-core-"
SEAL = "src/invisible_core/seal.json"
VERSION = "src/invisible_core/_version.py"


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def number_of(commit, root):
    """The version a commit builds: the major of the engine its seal names, then CORE_REVISION."""
    tag = json.loads(_git(root, "show", "%s:%s" % (commit, SEAL)))["tag"]
    revision = re.search(r"^CORE_REVISION = (\d+)", _git(root, "show", "%s:%s" % (commit, VERSION)), re.M).group(1)
    return "%s.%s.0" % (tag.split("-")[1], revision)


def tree_of(commit, root):
    return _git(root, "rev-parse", "%s^{tree}" % commit).strip()


def places_of(package, engine):
    """{name of the branch: (its tree, {path: git object} of its list and judge, whether its tests.yml records a round)} where a round
    of the package may have run, read now: main, and the line of the engine when the package has it."""
    script = Path(package) / "scripts" / "ci_round.py"
    if not script.is_file():
        raise SystemExit("::error::the package's main has no scripts/ci_round.py: its rounds cannot be read")
    spec = importlib.util.spec_from_file_location("package_ci_round", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    commits = {"main": _git(package, "rev-parse", "HEAD").strip()}
    line = "release/%s.x" % engine
    if _git(package, "ls-remote", "origin", "refs/heads/%s" % line).strip():
        _git(package, "fetch", "--quiet", "--depth=1", "origin", "refs/heads/%s" % line)
        commits[line] = _git(package, "rev-parse", "FETCH_HEAD").strip()
    return {name: (tree_of(commit, package), module.lists_of(commit, root=Path(package)), records_a_round(commit, package))
            for name, commit in commits.items()}


def records_a_round(commit, package):
    """Whether tests.yml of the package at `commit` uploads the record of a round."""
    done = subprocess.run(["git", "-C", str(package), "show", "%s:%s" % (commit, WORKFLOW)], capture_output=True, text=True,
                          encoding="utf-8")
    return done.returncode == 0 and "name: " + ARTIFACT in done.stdout


def gh_api(path):
    done = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True, encoding="utf-8", timeout=120)
    return json.loads(done.stdout)


def gh_download(repo, run, name):
    """The round.json of the artifact `name` of the run `run`."""
    with tempfile.TemporaryDirectory() as where:
        subprocess.run(["gh", "run", "download", str(run), "--repo", repo, "--name", name, "--dir", where], check=True, timeout=300)
        return json.loads((Path(where) / "round.json").read_text(encoding="utf-8"))


def run_faults(run, repo):
    """Why a run cannot prove anything, or []."""
    found = []
    if str(run.get("path", "")).split("@")[0] != WORKFLOW:
        found.append("it is a run of %s, not of %s" % (run.get("path"), WORKFLOW))
    if run.get("event") not in PROVING_EVENTS:
        found.append("it was started by %s, not by one of %s" % (run.get("event"), ", ".join(PROVING_EVENTS)))
    if (run.get("head_repository") or {}).get("full_name") != repo:
        found.append("it ran the code of another repository (a fork)")
    if run.get("conclusion") != "success":
        found.append("it did not end with success (%s)" % run.get("conclusion"))
    return found


def round_faults(recorded, ran, tree, seal, places):
    """Why what a round says it proved is not what this core needs, or []. The round writes its own record, so `ran`, the tree GitHub
    says its run ran, has to be the one the record names: otherwise the record is the word of a workflow that could have been rewritten."""
    found = []
    if ran != recorded.get("package_tree"):
        found.append("GitHub says the run ran the tree %s, not the %s its round.json names" % (ran, recorded.get("package_tree")))
    if recorded.get("format") != 1:
        found.append("round.json has format %r, this reader knows 1" % (recorded.get("format"),))
    if recorded.get("core_tree") != tree:
        found.append("it ran on the core tree %s, not on %s" % (recorded.get("core_tree"), tree))
    engine = recorded.get("engine") or {}
    named = {name: asset["sha256"] for name, asset in seal["assets"].items()}
    if engine.get("source") != "published":
        found.append("it ran on an engine %r, not on the published one" % (engine.get("source"),))
    elif engine.get("tag") != seal["tag"] or engine.get("assets") != named:
        found.append("it ran on the engine %s with other archives than the seal of this core names (%s)" % (engine.get("tag"), seal["tag"]))
    ran_on = [name for name, (there, _, _) in places.items() if there == recorded.get("package_tree")]
    if not ran_on:
        found.append("it ran on the package tree %s, which is %s" % (recorded.get("package_tree"), " nor ".join(
            "not %s of the package (%s)" % (name, there) if name == "main" else "%s (%s)" % (name, there)
            for name, (there, _, _) in places.items())))
    elif all(recorded.get("lists") != places[name][1] for name in ran_on):
        found.append("it was judged with another list or judge than %s of the package has now" % " and ".join(ran_on))
    return found


def prove(tree, seal, places, repo=PACKAGE, api=gh_api, download=gh_download):
    """(the URL of the first round that proves `tree`, []) or (None, why each candidate does not)."""
    name = ARTIFACT + tree
    listed = api("repos/%s/actions/artifacts?name=%s&per_page=100" % (repo, name))
    artifacts = sorted(listed.get("artifacts", []), key=lambda a: a.get("created_at") or "", reverse=True)
    why = []
    for artifact in artifacts:
        origin = artifact.get("workflow_run") or {}
        run_id = origin.get("id")
        if artifact.get("expired") or not run_id:
            why.append("an artifact of the round %s has expired" % run_id)
            continue
        if origin.get("head_repository_id") != origin.get("repository_id"):
            why.append("run %s: it ran the code of another repository (a fork)" % run_id)
            continue
        run = api("repos/%s/actions/runs/%d" % (repo, run_id))
        ran = (run.get("head_commit") or {}).get("tree_id")
        faults = run_faults(run, repo) or round_faults(download(repo, run_id, name), ran, tree, seal, places)
        if not faults:
            return run.get("html_url") or str(run_id), []
        why += ["run %s: %s" % (run_id, fault) for fault in faults]
    if not artifacts:
        why.append("no round of %s has run on the core tree %s" % (repo, tree))
    return None, why


def command(sha, ref="main", repo=PACKAGE):
    return "gh workflow run tests.yml -R %s --ref %s -f core_ref=%s" % (repo, ref, sha)


def ask(sha, root, package, api=gh_api, download=gh_download):
    """Demand the round for the core at `sha`: 0 found, 1 not."""
    tree = tree_of(sha, root)
    seal = json.loads(_git(root, "show", "%s:%s" % (sha, SEAL)))
    places = places_of(package, seal["tag"].split("-")[1])
    url, why = prove(tree, seal, places, api=api, download=download)
    if url:
        print("the package round that proved this core (tree %s): %s" % (tree, url))
        return 0
    for line in why:
        print(line)
    runnable = [name for name, (_, _, records) in places.items() if records]
    for name in places:
        if name not in runnable:
            print("%s of the package records no round (its tests.yml uploads no %s<core tree> artifact): no round started there can "
                  "prove a core" % (name, ARTIFACT))
    if not runnable:
        print("::error::no round of the package proved this core, and no branch of the package records one")
        return 1
    print("::error::no round of the package proved this core. Run it on %s, wait for it to be green, then run this job again:\n"
          "%s" % (" or on ".join(runnable), "\n".join("  " + command(sha, ref) for ref in runnable)))
    return 1


def pull_request(root, package, api=gh_api, download=gh_download):
    """The checkout is the merge commit: a number that differs from the base's asks for the round of the head of the pull request."""
    parents = _git(root, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
    if len(parents) != 2:
        raise SystemExit("::error::the checkout of a pull request is its merge commit; HEAD has %d parents" % len(parents))
    base, head = parents
    before, after = number_of(base, root), number_of("HEAD", root)
    if before == after:
        print("the number stays %s: no round of the package is asked" % after)
        return 0
    print("the number goes from %s to %s" % (before, after))
    return ask(head, root, package, api, download)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("mode", choices=("pull-request", "publish"))
    parser.add_argument("--package", required=True)
    parser.add_argument("--sha")
    parser.add_argument("--root", default=".")
    parser.add_argument("--report", action="store_true", help="publish, in a replay: the answer is printed and does not stop it")
    args = parser.parse_args(argv)
    if args.mode == "pull-request":
        if args.report:
            parser.error("--report is for publish: a number that rises waits for its round")
        return pull_request(args.root, args.package)
    if not args.sha:
        parser.error("publish needs --sha")
    code = ask(args.sha, args.root, args.package)
    if code and args.report:
        print("::notice::a replay walks a version already out: the answer above is reported, not judged")
        return 0
    return code


if __name__ == "__main__":
    sys.exit(main())
