"""THE ROUND OF THE PACKAGE THAT PROVED THIS CORE. The browser rows of the core run once, in the package (oss-invisible/playwright,
tests.yml), not a second time here. A full green round of the package on a core built from a commit uploads `round-core-<tree of
that core>` with `round.json`: the tree of the core, the engine with the sha256 of its archives, and the git objects of the list and
of the judge it was read with. A core is published, and a pull request raises its number, only when such a round exists for that
very tree, ran on the published engine the seal of the core names, and was judged with the list and the judge the package's main
has now.

    python scripts/ci_package_round.py pull-request --package DIR              the checkout is the merge commit of the pull request
    python scripts/ci_package_round.py publish --sha SHA --package DIR

`--package` is a checkout of the package's main: its scripts/ci_round.py says which files are the list and the judge (`lists_of`).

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
PROVING_EVENTS = ("pull_request", "merge_group", "workflow_dispatch")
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


def lists_of_the_main(package):
    """{path: git object} of the list and the judge, as the package's main reads them itself."""
    script = Path(package) / "scripts" / "ci_round.py"
    if not script.is_file():
        raise SystemExit("::error::the package's main has no scripts/ci_round.py: its rounds cannot be read")
    spec = importlib.util.spec_from_file_location("package_ci_round", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.lists_of("HEAD", root=Path(package))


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


def round_faults(recorded, tree, seal, lists):
    """Why what a round says it proved is not what this core needs, or []."""
    found = []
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
    if recorded.get("lists") != lists:
        found.append("it was judged with another list or judge than the package's main has now")
    return found


def prove(tree, seal, lists, repo=PACKAGE, api=gh_api, download=gh_download):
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
        faults = run_faults(run, repo) or round_faults(download(repo, run_id, name), tree, seal, lists)
        if not faults:
            return run.get("html_url") or str(run_id), []
        why += ["run %s: %s" % (run_id, fault) for fault in faults]
    if not artifacts:
        why.append("no round of %s has run on the core tree %s" % (repo, tree))
    return None, why


def command(sha, repo=PACKAGE):
    return "gh workflow run tests.yml -R %s --ref main -f core_ref=%s" % (repo, sha)


def ask(sha, root, package, api=gh_api, download=gh_download):
    """Demand the round for the core at `sha`: 0 found, 1 not."""
    tree = tree_of(sha, root)
    seal = json.loads(_git(root, "show", "%s:%s" % (sha, SEAL)))
    url, why = prove(tree, seal, lists_of_the_main(package), api=api, download=download)
    if url:
        print("the package round that proved this core (tree %s): %s" % (tree, url))
        return 0
    for line in why:
        print(line)
    print("::error::no round of the package proved this core. Run it, wait for it to be green, then run this job again:\n"
          "  %s" % command(sha))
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
    args = parser.parse_args(argv)
    if args.mode == "pull-request":
        return pull_request(args.root, args.package)
    if not args.sha:
        parser.error("publish needs --sha")
    return ask(args.sha, args.root, args.package)


if __name__ == "__main__":
    sys.exit(main())
