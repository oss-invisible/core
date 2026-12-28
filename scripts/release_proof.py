"""The proof of a release pull request of a line, without a step by hand.

Run it in a checkout of the branch of the release pull request (into `release/N.x`), clean and pushed:

    python scripts/release_proof.py

It refuses a version that is not new, starts published-gate.yml on main of the series with this commit of the core, the
head of the wrapper's `release/N.x` (which pins exactly this version) and the engine release of the seal, waits for it with
one GraphQL question a minute, writes ci/wrapper-proof.json from the run's `release-plan`, commits that file alone and
pushes it to the pull request.

The first core of an engine cannot be proved with the wrapper's line: that line pins the new version only after the core is
on PyPI. `--wrapper-pull <N>` proves it with the head of the wrapper's pull request that goes out right after it: open,
into the same `release/N.x`, from a branch of the wrapper's own repository, pinning exactly this version.

One launch per commit: the run id is kept in the git directory and a second call waits on that run. A run that is red or
cancelled stops here and stays recorded: a person reads it, and `--forget` drops the record so that the next call launches
again. `--run <id>` takes a run somebody already started.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_line  # noqa: E402
import wrapper_on_this_core as proofs  # noqa: E402

WORKFLOW = "published-gate.yml"
SEAL = "src/invisible_core/seal.json"
EVERY = 60
AT_MOST = 6 * 60 * 60
WAITING = "query($id:ID!){node(id:$id){... on WorkflowRun{checkSuite{status conclusion}}}}"


class Stop(Exception):
    """Nothing more is done; a person reads why."""


def run(cmd: list, *, binary: bool = False):
    """(exit code, stdout, stderr) of a command: the one door to git and gh."""
    done = subprocess.run(cmd, capture_output=True, check=False)
    out = done.stdout if binary else done.stdout.decode("utf-8", "replace")
    return done.returncode, out, done.stderr.decode("utf-8", "replace")


def must(cmd: list, **kw):
    code, out, err = run(cmd, **kw)
    if code:
        raise Stop(f"`{' '.join(cmd)}` failed: {err.strip()}")
    return out


def git(*args: str) -> str:
    return must(["git", *args]).strip()


def api(path: str, *extra: str) -> dict:
    return json.loads(must(["gh", "api", path, *extra]))


def node_id(repo_id: int, run_id: int) -> str:
    """The GraphQL id of a workflow run: "WFR_" and the base64url of msgpack [2, repository id, run id]."""
    def number(n: int) -> bytes:
        return b"\xce" + struct.pack(">I", n) if n < 2 ** 32 else b"\xcf" + struct.pack(">Q", n)
    return "WFR_" + base64.urlsafe_b64encode(b"\x93\x02" + number(repo_id) + number(run_id)).decode().rstrip("=")


def wrapper_commit(line: str, pull: int | None = None) -> tuple[str, str]:
    """(commit, its name) of the wrapper the core is proved with: the head of its `line`, or of its pull request `pull`."""
    repo = release_line.WRAPPER_REPO
    if pull is None:
        return api(f"repos/{repo}/git/ref/heads/{line}")["object"]["sha"], line
    record = api(f"repos/{repo}/pulls/{pull}")
    name = f"pull request #{pull}"
    if record["state"] != "open":
        raise Stop(f"the wrapper's {name} is {record['state']}, not open")
    if record["base"]["ref"] != line:
        raise Stop(f"the wrapper's {name} goes into `{record['base']['ref']}`, not into {line}")
    source = (record["head"]["repo"] or {}).get("full_name")
    if source != repo:
        raise Stop(f"the head of the wrapper's {name} is in `{source}`, not in {repo}: a fork is not proved")
    return record["head"]["sha"], name


def preflight(wrapper_pull: int | None = None) -> dict:
    """The facts of the release, or why there is none to prove."""
    if git("status", "--porcelain", "--untracked-files=no"):
        raise Stop("the checkout has changes that are not committed: the proof is for a commit")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    head = git("rev-parse", "HEAD")
    version = release_line.tree_version()
    major = version.split(".")[0]
    line = f"release/{major}.x"
    if branch == "HEAD" or branch.startswith(("release/", "engine/")):
        raise Stop(f"run it on the branch of the release pull request into {line}, not on `{branch}`")
    git("fetch", "--quiet", "origin", line, branch)
    if git("rev-parse", f"origin/{branch}") != head:
        raise Stop(f"origin/{branch} is not at {head}: push the branch first")
    if run(["git", "merge-base", "--is-ancestor", f"origin/{line}", head])[0]:
        raise Stop(f"origin/{line} is not in this branch: merge the line into it first")
    published = release_line.published_versions(Path(release_line.LEDGER).read_text(encoding="utf-8"))
    if version in published:
        raise Stop(f"{version} is in {release_line.LEDGER}: it is not a new version")
    if git("ls-remote", "--tags", "origin", f"refs/tags/v{version}"):
        raise Stop(f"the tag v{version} exists: a tagged version is not used again, raise the number")
    pulls = json.loads(must(["gh", "pr", "list", "--head", branch, "--base", line, "--state", "open", "--json", "number"]))
    if len(pulls) != 1:
        raise Stop(f"{len(pulls)} open pull requests from {branch} into {line}: the proof goes into one")
    wrapper, wrapper_name = wrapper_commit(line, wrapper_pull)
    pyproject = must(["gh", "api", "-H", "Accept: application/vnd.github.raw+json",
                      f"repos/{release_line.WRAPPER_REPO}/contents/pyproject.toml?ref={wrapper}"])
    pin = re.search(r"invisible[-_]core==([0-9]+\.[0-9]+\.[0-9]+)", pyproject)
    if not pin or pin.group(1) != version:
        raise Stop(f"the wrapper's {wrapper_name} ({wrapper}) pins invisible-core {pin and pin.group(1)}, not {version}")
    seal = json.loads(Path(SEAL).read_text(encoding="utf-8"))
    return {"branch": branch, "line": line, "head": head, "version": version, "wrapper": wrapper, "seal": seal}


def launch(facts: dict) -> int:
    answer = must(["gh", "api", "-X", "POST", f"repos/{proofs.SERIES_REPO}/actions/workflows/{WORKFLOW}/dispatches",
                   "-f", "ref=main", "-f", f"inputs[release_tag]={facts['seal']['tag']}",
                   "-f", f"inputs[core_ref]={facts['head']}", "-f", f"inputs[wrapper_ref]={facts['wrapper']}",
                   "-F", "return_run_details=true"])
    try:
        return int(json.loads(answer)["workflow_run_id"])
    except (ValueError, KeyError, TypeError):
        raise Stop(f"{WORKFLOW} was started and GitHub did not say which run: find it and call again with --run <id>") from None


def wait(run_id: int, *, sleep=time.sleep) -> None:
    """Return when the run concluded success; stop on any other end. An unanswered question is asked again."""
    node = node_id(api(f"repos/{proofs.SERIES_REPO}")["id"], run_id)
    for _ in range(AT_MOST // EVERY):
        code, out, _err = run(["gh", "api", "graphql", "-f", "query=" + WAITING, "-f", "id=" + node])
        try:
            suite = json.loads(out)["data"]["node"]["checkSuite"] if not code else None
        except (ValueError, KeyError, TypeError):
            suite = None
        if suite and suite["status"] == "COMPLETED":
            if suite["conclusion"] == "SUCCESS":
                return
            raise Stop(f"run {run_id} of {proofs.SERIES_REPO} ended {suite['conclusion']}: no proof; it is not launched again by itself")
        sleep(EVERY)
    raise Stop(f"run {run_id} did not end in {AT_MOST // 3600} hours: call again to go on waiting")


def write_proof(run_id: int, facts: dict) -> None:
    """ci/wrapper-proof.json from the run's plan, judged by the same check the tag runs; restored when it does not hold."""
    base = f"repos/{proofs.SERIES_REPO}/actions"
    record = api(f"{base}/runs/{run_id}")
    number = proofs.artifact_id(api(f"{base}/runs/{run_id}/artifacts?name={proofs.PLAN_ARTIFACT}&per_page=100"))
    if not number:
        raise Stop(f"run {run_id} has no `{proofs.PLAN_ARTIFACT}` artifact")
    blob = must(["gh", "api", f"{base}/artifacts/{number}/zip"], binary=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        plan = json.loads(archive.read(proofs.PLAN_FILE).decode("utf-8"))
    if plan.get("core_ref") != facts["head"] or plan.get("wrapper_commit") != facts["wrapper"]:
        raise Stop(f"run {run_id} proved core {plan.get('core_ref')} with wrapper {plan.get('wrapper_commit')}, "
                   f"not {facts['head']} with {facts['wrapper']}")
    path = Path(release_line.PROOF_FILE)
    before = path.read_bytes()
    proof = proofs.write_wrapper_proof(plan, facts["seal"], path)
    problems = proofs.check_release_plan(proof, facts["seal"], record, blob)
    if problems:
        path.write_bytes(before)
        raise Stop("the proof does not hold: " + "; ".join(problems))


def prove(args, *, sleep=time.sleep) -> str:
    facts = preflight(args.wrapper_pull)
    memo = Path(git("rev-parse", "--absolute-git-dir")) / f"release-proof-{facts['head']}.json"
    if args.forget:
        memo.unlink(missing_ok=True)
    if args.run:
        run_id = args.run
    elif memo.is_file():
        run_id = json.loads(memo.read_text(encoding="utf-8"))["run_id"]
        print(f"run {run_id} was already started for {facts['head']}")
    else:
        run_id = launch(facts)
        print(f"started run {run_id} of {proofs.SERIES_REPO}")
    memo.write_text(json.dumps({"run_id": run_id}), encoding="utf-8")
    wait(run_id, sleep=sleep)
    git("fetch", "--quiet", "origin", facts["line"])
    if run(["git", "merge-base", "--is-ancestor", f"origin/{facts['line']}", facts["head"]])[0]:
        raise Stop(f"{facts['line']} moved while run {run_id} was going: merge it and prove again")
    if git("rev-parse", "HEAD") != facts["head"]:
        raise Stop(f"the checkout left {facts['head']} while run {run_id} was going")
    write_proof(run_id, facts)
    git("commit", "--quiet", "-m", f"release: the wrapper proof of {facts['version']}", "--", release_line.PROOF_FILE)
    push = shlex.split(args.push) if args.push else ["git", "push", "origin", f"HEAD:refs/heads/{facts['branch']}"]
    must(push)
    return f"the proof of {facts['version']} (run {run_id}) is in the pull request of {facts['branch']}"


def main(argv=None, *, sleep=time.sleep) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=int, help="wait on this run instead of starting one")
    ap.add_argument("--forget", action="store_true", help="drop the recorded run of this commit, so that one is started")
    ap.add_argument("--wrapper-pull", type=int, metavar="N",
                    help="prove with the head of this pull request of the wrapper: the first core of an engine")
    ap.add_argument("--push", help="the command that pushes the branch, when it is not `git push`")
    args = ap.parse_args(argv)
    try:
        print(prove(args, sleep=sleep))
    except (Stop, release_line.Refused, proofs.ProofError) as why:
        print(f"::error::{why}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
