#!/usr/bin/env python3
"""The engine the wrapper legs of a round of a LINE run on: the engine of a candidate of the series, taken from the artifacts of its run.

A round whose wrapper comes from a branch of the wrapper (`wrapper-job-needed`: the one the pull request declares, the twin of the branch, or the wrapper line of the
release, `ci/wrapper-line`) is a round of a line: the wrapper of the line is tested on the engine of the line's candidate, not on the published one (decision of 20/12).
The candidate is named by ONE file of the core, `ci/engine-candidate.json` (the pointer). A round whose wrapper is the wrapper's main has no pointer and runs on the
published engine, as it always did; so does a round of a line of the published engine (ci/wrapper-line names `release/<N>.x` with N the engine of the seal, and
there is no pointer); so does a release (a tag or a manual run: `ci/wrapper-proof.json` and the seal name the published engine, the pointer is not read).
The pointer is there if and only if the wrapper of the round comes from a branch of a line with a new engine; the other three cases (pointer on a round of main, no
pointer on such a line, a pointer that does not hold) are red with a message that says where, what and how to correct it. There is no silent return to the published engine.

    ci_engine_candidate.py set --run-id N --line NAME --core-sha SHA40 [--pointer PATH]
        Writes the pointer from the run N of the series. Asks the API (and reads the small `release-plan` artifact of the run, for the seal tag) and downloads nothing
        else: the run is of the series, its head commit is the series commit of the plan, a candidate; the artifacts `asset-linux-x86_64` and `asset-win-x86_64` exist,
        have not expired, belong to that run and carry the `digest` (the sha256 of their zip) that goes into the file.

    ci_engine_candidate.py resolve --os linux|windows --event EVENT [--ref-type TYPE] --wrapper-branch NAME [--core-ref REF] [--pointer PATH] [--out PATH]
        A release (a tag or a manual run): prints `mode=published`. `main` as the wrapper branch and no pointer: prints `mode=published` (the caller fetches the published
        engine as it always did). Another branch and a pointer that holds (the run is there, its artifact of this system has not expired and has the digest of the
        pointer, the core of the engine is the core of the round or one it is contained in): prints `mode=candidate` and writes the plan the next command reads.
        Everything else is red.

    ci_engine_candidate.py download --plan PATH --dest DIR
        Downloads the zip of the artifact, checks its sha256 against the pointer BEFORE anything is unpacked, unpacks the archive of the engine it holds and prints,
        as its last line, the path of the browser. A dropped connection is tried again (three tries); anything else is the end.

    ci_engine_candidate.py candidate --os linux|windows --dest DIR [--core true|false] [--wrapper true|false] [--pointer PATH] [--seal PATH]
        The action .github/actions/engine-candidate, for a repository downstream of the core. Without a pointer: `mode=published`. With one: the wheels of the lines
        (artifact `package-dist` of `core_run`/`wrapper_run`, at `core_commit`/`wrapper_commit`), the engine of the run of the series, and the seal (of the core wheel
        installed, or `--seal`), whose tag and whose sha256 of the archive must be the ones of that engine.

Only the standard library. Every call to GitHub goes through `_gh`, the one function a test replaces. The messages are in English, say where, what and how, and name the rule.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

#: the engine's repository (the patch series and the runs that build it) is private: GH_TOKEN is a token of the key of the organization (.github/actions/engine-token)
SERIES_REPO = "oss-invisible/engine"
POINTER = "ci/engine-candidate.json"
LINE_FILE = "ci/wrapper-line"
SEAL_FILE = "src/invisible_core/seal.json"
#: the two systems of the e2e legs: the name of the leg in the artifacts of the series, by the OS of the runner
SYSTEMS = {"linux": "linux-x86_64", "windows": "win-x86_64"}
PLAN_ARTIFACT = "release-plan"
#: the files of a train whose seal tag is the engine's own: both archives, their seal and checksums, signed by the job `seal` of the series. When a run has it,
#: the engine is read from it (it is what gets published); a candidate with a `-candidate` tag has only the per-system `asset-<system>`.
RELEASE_ARTIFACT = "release-files"

API_TIMEOUT_SECONDS = 60
#: one try of a download. A job ends at its own limit, and a try still running then is never tried again: all the tries and the waits between them
#: fit in half of the limit of the narrowest job that asks for the engine (the test computes it from the workflows). Healthy runs download the
#: archive of the engine, about 425 MB, in 25 to 100 s.
DOWNLOAD_TIMEOUT_SECONDS = 180
#: a download whose file has not grown for this long is dead, long before the limit above
STALL_SECONDS = 60
#: a download that still grows, but whose average speed after this long is below the lowest one, is closed and tried again: at that speed the
#: archive of the engine does not end within the limit above
SLOW_AFTER_SECONDS = 60
MIN_BYTES_PER_SECOND = 1_000_000
TRIES = 3
WAIT_SECONDS = 5

#: what a dropped connection says (the same list as scripts/ci_download_artifact.sh)
NETWORK = re.compile(r"ECONNRESET|connection reset|connection closed|closed network connection|unexpected EOF|forcibly closed|timed out|TLS handshake", re.IGNORECASE)

_SHA40 = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
#: the tag of the engine of a candidate: the true one (the train of a release) or the trial one
_SEAL_TAG = re.compile(r"firefox-[0-9]+(-candidate)?")
#: the two facultative pairs of the pointer: the run of a line whose wheel a repository downstream installs, and its commit
PACKAGE_RUNS = {"core": "oss-invisible/core", "wrapper": "oss-invisible/playwright"}
PACKAGE_ARTIFACT = "package-dist"
_LINE = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._/-]*")

WHERE_ACTION = "ci/engine-candidate.json (step 'The engine of the round' of .github/workflows/wrapper-on-this-core.yml)"
RULE = ("a wrapper leg of a round of a line runs the e2e on the engine of its candidate, a round whose wrapper is main (and a release, and a line of the published engine) on the "
        "published engine, and the pointer ci/engine-candidate.json is there if and only if the wrapper of the round comes from a line with a new engine "
        "(scripts/ci_engine_candidate.py)")


class Red(Exception):
    """A refusal, with its message: where, what, how, rule."""


def red(where: str, what: str, how: str) -> Red:
    return Red("%s: %s. How to correct it: %s. Rule: %s." % (where, what, how, RULE))


class GhError(Exception):
    def __init__(self, status, text):
        super().__init__("%s %s" % (status, text))
        self.status = status
        self.text = text


def _close_tree(process: subprocess.Popen) -> None:
    """Ends `process` and every process it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def _download(command: list[str], path: str, dest: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """`command` with its answer written to `dest`, closed (with its children) when the file stops growing for STALL_SECONDS, when
    after SLOW_AFTER_SECONDS its average is below MIN_BYTES_PER_SECOND, or when the whole download passes DOWNLOAD_TIMEOUT_SECONDS.
    Each is a dropped connection for `_ask`."""
    with open(dest, "wb") as handle, tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdout=handle, stderr=errors, start_new_session=True, env=env)
        started = grown = time.monotonic()
        size = 0
        try:
            while process.poll() is None:
                time.sleep(min(1.0, STALL_SECONDS / 10))
                now = time.monotonic()
                written = os.fstat(handle.fileno()).st_size
                if written > size:
                    size, grown = written, now
                elif process.poll() is None and now - grown >= STALL_SECONDS:
                    raise GhError(None, "the download stalled, no byte in %s s: timed out asking GitHub for %s" % (STALL_SECONDS, path))
                if process.poll() is None and now - started >= SLOW_AFTER_SECONDS and written < MIN_BYTES_PER_SECOND * (now - started):
                    raise GhError(None, "the download is too slow, %d bytes in %d s: timed out asking GitHub for %s" % (written, now - started, path))
                if now - started >= DOWNLOAD_TIMEOUT_SECONDS:
                    raise GhError(None, "timed out asking GitHub for %s" % path)
        finally:
            if process.poll() is None:
                _close_tree(process)
        errors.seek(0)
        return subprocess.CompletedProcess(command, process.returncode, "", errors.read().decode("utf-8", "replace"))


def _env_for(path: str) -> dict | None:
    """The environment of one `gh` call. The token in GH_TOKEN reads the engine's repository only; the runs of the packages (core, wrapper) are public and are
    read with PACKAGES_TOKEN, the token of the job, when the caller hands it. None: the environment as it is."""
    token = os.environ.get("PACKAGES_TOKEN")
    if token and any(path.startswith("repos/%s/" % repo) for repo in PACKAGE_RUNS.values()):
        return {**os.environ, "GH_TOKEN": token}
    return None


def _gh(path: str, dest: str | None = None) -> str | None:
    """`gh api PATH`: its answer as text, or written to the file `dest` (bytes, a zip) and None. The only door to GitHub: a test replaces it.
    A failure is a GhError with the HTTP status when gh printed one."""
    command = ["gh", "api", path]
    env = _env_for(path)
    try:
        if dest is None:
            done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=API_TIMEOUT_SECONDS, env=env)
        else:
            done = _download(command, path, dest, env)
    except subprocess.TimeoutExpired:
        raise GhError(None, "timed out asking GitHub for %s" % path)
    except FileNotFoundError:
        raise GhError(None, "the gh command is not installed on this runner")
    if done.returncode != 0:
        error = (done.stderr or "").strip() or (done.stdout or "").strip()
        found = re.search(r"HTTP (\d{3})", error)
        raise GhError(int(found.group(1)) if found else None, error)
    return done.stdout if dest is None else None


def _ask(path: str, dest: str | None = None) -> str | None:
    """`_gh` tried again, at most TRIES times in all, ONLY when the network dropped it or GitHub answered 5xx. Any other answer is the end."""
    wait = WAIT_SECONDS
    for attempt in range(1, TRIES + 1):
        try:
            return _gh(path, dest)
        except GhError as error:
            again = (error.status is not None and error.status >= 500) or (error.status is None and NETWORK.search(error.text or "") is not None)
            if not again or attempt == TRIES:
                raise
            print("the network or GitHub dropped the request for %s (%s): try %d of %d fell, waiting %d s" % (path, error.text[:120], attempt, TRIES, wait), file=sys.stderr)
            time.sleep(wait)
            wait *= 2
    raise AssertionError("unreachable")


def _json(path: str, where: str):
    try:
        return json.loads(_ask(path))
    except GhError as error:
        raise _gh_red(where, path, error)
    except (TypeError, ValueError):
        raise red(where, "GitHub answered %s with something that is not JSON" % path, "run it again; if it repeats, the API changed shape and this script has to follow")


def _gh_red(where: str, path: str, error: GhError) -> Red:
    if error.status in (401, 403):
        return red(where, "GitHub refused the token of this repository (HTTP %d) on %s: %s" % (error.status, path, error.text[:200]),
                   "the runs of the engine are in %s, which is private: the job needs the token of .github/actions/engine-token (ENGINE_READ_CLIENT_ID, ENGINE_READ_APP_KEY) as GH_TOKEN, "
                   "and the runs of the packages need `permissions: actions: read` (in every workflow of the chain that calls it); if it is a rate limit, wait and run the round again" % SERIES_REPO)
    if error.status == 404:
        return red(where, "GitHub has nothing at %s (HTTP 404)" % path, "check the run id, the line and the commit; a run that was deleted or has expired is replaced by a newer candidate (set it again)")
    return red(where, "GitHub could not answer %s (%s)" % (path, error.text[:200]), "run the round again; a repeated failure is a problem of GitHub or of the runner, not of the pointer")


# ----------------------------------------------------------------------------------------------------------------------------------------------- the pointer

def _is_sha40(value) -> bool:
    return isinstance(value, str) and _SHA40.fullmatch(value) is not None


def read_pointer(path: Path, where: str) -> dict:
    """The pointer as a dict, or Red when it is not what `set` writes."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise red(where, "%s cannot be read (%s)" % (path.as_posix(), error), "write it again with `python scripts/ci_engine_candidate.py set --run-id N --line NAME --core-sha SHA40`")
    keys = {"line", "run_id", "series_sha", "core_sha", "seal_tag", "systems"}
    facultative = {"%s_%s" % (name, key) for name in PACKAGE_RUNS for key in ("run", "commit")}
    if not isinstance(data, dict) or not keys <= set(data) <= keys | facultative:
        raise red(where, "%s has the keys %s, the keys are %s" % (path.as_posix(), sorted(data) if isinstance(data, dict) else type(data).__name__, sorted(keys)),
                  "write it again with `python scripts/ci_engine_candidate.py set ...`, never by hand")
    problems = []
    if not isinstance(data["line"], str) or not _LINE.fullmatch(data["line"]):
        problems.append("line is %r" % (data["line"],))
    if not isinstance(data["run_id"], int) or isinstance(data["run_id"], bool) or data["run_id"] <= 0:
        problems.append("run_id is %r" % (data["run_id"],))
    for key in ("series_sha", "core_sha"):
        if not _is_sha40(data[key]):
            problems.append("%s is %r, a sha of 40 hexadecimal digits is expected" % (key, data[key]))
    for name in PACKAGE_RUNS:
        run_key, commit_key = name + "_run", name + "_commit"
        if (run_key in data) != (commit_key in data):
            problems.append("%s and %s go together" % (run_key, commit_key))
        elif run_key in data:
            if not isinstance(data[run_key], int) or isinstance(data[run_key], bool) or data[run_key] <= 0:
                problems.append("%s is %r" % (run_key, data[run_key]))
            if not _is_sha40(data[commit_key]):
                problems.append("%s is %r, a sha of 40 hexadecimal digits is expected" % (commit_key, data[commit_key]))
    if not isinstance(data["seal_tag"], str) or not _SEAL_TAG.fullmatch(data["seal_tag"]):
        problems.append("seal_tag is %r, firefox-N or firefox-N-candidate is expected" % (data["seal_tag"],))
    systems = data["systems"]
    if not isinstance(systems, dict):
        problems.append("systems is not an object")
    else:
        for system, entry in systems.items():
            if system not in SYSTEMS.values():
                problems.append("systems names %r, which is none of %s" % (system, sorted(SYSTEMS.values())))
            elif not (isinstance(entry, dict) and set(entry) == {"artifact", "sha256"} and entry["artifact"] in ("asset-" + system, RELEASE_ARTIFACT)
                      and isinstance(entry["sha256"], str) and _SHA256.fullmatch(entry["sha256"])):
                problems.append("systems[%s] is not {artifact: asset-%s or %s, sha256: 64 hexadecimal digits}" % (system, system, RELEASE_ARTIFACT))
    if problems:
        raise red(where, "%s does not hold: %s" % (path.as_posix(), "; ".join(problems)), "write it again with `python scripts/ci_engine_candidate.py set ...`, never by hand")
    return data


# ---------------------------------------------------------------------------------------------------------------------------------------------------- set

def _find_artifact(run_id: int, name: str, where: str, repo: str = SERIES_REPO) -> dict:
    """The one artifact of the run with this name (looked up BY NAME: the list of a run without a filter holds 30 of its 200)."""
    path = "repos/%s/actions/runs/%d/artifacts?name=%s&per_page=100" % (repo, run_id, name)
    found = [a for a in _json(path, where).get("artifacts", []) if a.get("name") == name]
    if not found:
        raise red(where, "the run %d of the series has no artifact named %s" % (run_id, name),
                  "pick a candidate whose build legs finished (its artifact `%s` is uploaded at the end of the leg), or a newer run, and set it again" % name)
    if len(found) > 1:
        raise red(where, "the run %d of the series has %d artifacts named %s" % (run_id, len(found), name), "one is expected: pick another run")
    artifact = found[0]
    if artifact.get("expired"):
        raise red(where, "the run %d expired on %s: its artifact %s is gone" % (run_id, artifact.get("expires_at"), name), "pick a newer candidate and set it again")
    return artifact


def _artifact_digest(artifact: dict, run_id: int, where: str) -> str:
    digest = artifact.get("digest")
    if not isinstance(digest, str) or not digest.startswith("sha256:") or not _SHA256.fullmatch(digest[7:]):
        raise red(where, "the artifact %s of the run %d has no sha256 digest in the API (%r)" % (artifact.get("name"), run_id, digest), "pick a newer candidate: an artifact without a digest cannot be checked")
    return digest[7:]


def _read_plan(run_id: int, artifact: dict, where: str) -> dict:
    """The release-plan.json inside the artifact `release-plan` of the run (a few hundred bytes)."""
    with tempfile.TemporaryDirectory() as folder:
        target = os.path.join(folder, "plan.zip")
        try:
            _ask("repos/%s/actions/artifacts/%d/zip" % (SERIES_REPO, artifact["id"]), target)
        except GhError as error:
            raise _gh_red(where, "the artifact %s of the run %d" % (PLAN_ARTIFACT, run_id), error)
        try:
            with zipfile.ZipFile(target) as archive:
                return json.loads(archive.read("release-plan.json").decode("utf-8"))
        except (OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
            raise red(where, "the artifact %s of the run %d holds no readable release-plan.json (%s)" % (PLAN_ARTIFACT, run_id, error), "pick a newer candidate")


def cmd_set(args) -> int:
    where = "scripts/ci_engine_candidate.py set"
    if not _is_sha40(args.core_sha):
        raise red(where, "--core-sha is %r, a sha of 40 hexadecimal digits is expected" % args.core_sha, "give the full commit of the core the candidate was tested with")
    if not _LINE.fullmatch(args.line):
        raise red(where, "--line is %r" % args.line, "give the name of the line, as of its branch (letters, digits and . _ - /)")
    run = _json("repos/%s/actions/runs/%d" % (SERIES_REPO, args.run_id), where)
    head = run.get("head_sha")
    if not _is_sha40(head):
        raise red(where, "the run %d of the series has no head commit in the API (%r)" % (args.run_id, head), "check the run id: it is a run of %s" % SERIES_REPO)
    plan_artifact = _find_artifact(args.run_id, PLAN_ARTIFACT, where)
    plan = _read_plan(args.run_id, plan_artifact, where)
    if plan.get("kind") != "candidate":
        raise red(where, "the run %d is a %r run, not a candidate" % (args.run_id, plan.get("kind")), "a line runs on the engine of a candidate: pick a candidate run")
    if plan.get("run_id") != args.run_id:
        raise red(where, "the plan of the run %d says it is the run %r" % (args.run_id, plan.get("run_id")), "pick the run again")
    if plan.get("series_commit") != head:
        raise red(where, "the series commit of the plan (%r) is not the head commit of the run (%s)" % (plan.get("series_commit"), head), "pick another run: the engine and its series would not be the same commit")
    seal_tag = plan.get("seal_tag")
    if not isinstance(seal_tag, str) or not _SEAL_TAG.fullmatch(seal_tag):
        raise red(where, "the plan of the run %d names the seal tag %r, firefox-N or firefox-N-candidate is expected" % (args.run_id, seal_tag), "pick a candidate run")
    systems = {}
    listed = "repos/%s/actions/runs/%d/artifacts?name=%s&per_page=100" % (SERIES_REPO, args.run_id, RELEASE_ARTIFACT)
    sealed = any(a.get("name") == RELEASE_ARTIFACT for a in _json(listed, where).get("artifacts", []))
    for system in sorted(SYSTEMS.values()):
        name = RELEASE_ARTIFACT if sealed else "asset-" + system
        artifact = _find_artifact(args.run_id, name, where)
        run_of = artifact.get("workflow_run") or {}
        if run_of.get("id") != args.run_id or run_of.get("head_sha") != head:
            raise red(where, "the artifact %s is of the run %r at %r, not of the run %d at %s" % (name, run_of.get("id"), run_of.get("head_sha"), args.run_id, head), "pick the run again")
        systems[system] = {"artifact": name, "sha256": _artifact_digest(artifact, args.run_id, where)}
    pointer = {"line": args.line, "run_id": args.run_id, "series_sha": head, "core_sha": args.core_sha, "seal_tag": seal_tag, "systems": systems}
    for name in PACKAGE_RUNS:
        package_run, package_commit = getattr(args, name + "_run"), getattr(args, name + "_commit")
        if not package_run and not package_commit:
            continue
        if not package_run or not _is_sha40(package_commit):
            raise red(where, "--%s-run and --%s-commit go together, the commit with 40 hexadecimal digits" % (name, name), "give both or none")
        pointer[name + "_run"], pointer[name + "_commit"] = package_run, package_commit
    path = Path(args.pointer)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pointer, indent=2) + "\n", encoding="utf-8")
    print("wrote %s: line %s, run %d, series %s, core %s, seal tag %s" % (path.as_posix(), args.line, args.run_id, head, args.core_sha, seal_tag))
    return 0


# ------------------------------------------------------------------------------------------------------------------------------------------------ resolve

def _git(args: list) -> int:
    """`git ARGS`: its exit code. The only door to git that resolve has: a test replaces it."""
    return subprocess.run(["git"] + args, capture_output=True, text=True, encoding="utf-8", timeout=API_TIMEOUT_SECONDS).returncode


def _check_core(pointer: dict, core_ref: str, where: str) -> None:
    """The core the engine was tested with is contained in the core of this round (the checkout, `core_ref`): the engine refuses a core older than its own.
    Read from the history of the checkout (fetch-depth 0), with no call to the network: 0 is an ancestor, 1 is not, anything else is a commit this checkout does not have."""
    code = _git(["merge-base", "--is-ancestor", pointer["core_sha"], core_ref])
    if code != 0:
        says = "it is not an ancestor" if code == 1 else "it is not in the history of this checkout (git exit %s)" % code
        raise red(where, "the core of the engine (%s, the core its candidate was tested with) is not an ancestor of the core of this round (%s): %s" % (pointer["core_sha"], core_ref, says),
                  "the core branch of this round must contain that commit (the twin of the line is made on it), or the pointer must name a candidate tested with a core this round contains")
    print("the core of the engine %s is contained in the core of this round (%s)" % (pointer["core_sha"], core_ref), file=sys.stderr)


def _is_release(event: str, ref_type: str) -> bool:
    """A tag or a manual run: the same two cases as `is_release_event` of scripts/wrapper_on_this_core.py."""
    return event == "workflow_dispatch" or ref_type == "tag"


def _line_of_the_published_engine(line_file: Path, seal: Path, where: str) -> str | None:
    """The branch ci/wrapper-line names when it is `release/<N>.x` and N is the engine of the seal: a line that ships with the engine already published.
    None otherwise (no file, another name, another engine). A file that cannot be read is red, as it is for the choice of the wrapper."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from wrapper_on_this_core import WrapperRefError, read_wrapper_line

    try:
        line = read_wrapper_line(line_file)
    except WrapperRefError as error:
        raise red(where, str(error), "write the line file with one branch name, or delete it")
    if line is None:
        return None
    engine = json.loads(seal.read_text(encoding="utf-8"))["tag"].split("-")[1]
    return line if line == "release/%s.x" % engine else None


def cmd_resolve(args) -> int:
    where = WHERE_ACTION
    pointer_path = Path(args.pointer)
    present = pointer_path.is_file()
    if _is_release(args.event, args.ref_type):
        print("this is a release (event %s): the e2e run on the published engine the seal names, the pointer is not read" % args.event, file=sys.stderr)
        print("mode=published")
        return 0
    if not args.wrapper_branch:
        raise red(where, "the wrapper branch of this round is empty on the event %s, where the caller must hand it" % args.event,
                  "pass it from the caller: `with: wrapper-branch: ${{ needs.wrapper-job-needed.outputs.branch }}`")
    if args.wrapper_branch == "main":
        if present:
            raise red(where, "a round whose wrapper is the wrapper's main must not carry %s (the wrapper of this round is main, not a branch of a line)" % POINTER,
                      "remove %s from this branch (after the release the line is over)" % POINTER)
        print("this round has no pointer and its wrapper is main: the e2e run on the published engine", file=sys.stderr)
        print("mode=published")
        return 0
    if not present:
        line = _line_of_the_published_engine(Path(args.line_file), Path(args.seal), where)
        if line:
            print("the line %s is of the engine the seal names and has no pointer: the e2e run on the published engine" % line, file=sys.stderr)
            print("mode=published")
            return 0
        raise red(where, "this round tries the wrapper branch %s but has no %s" % (args.wrapper_branch, POINTER),
                  "this round has no %s: run `python scripts/ci_engine_candidate.py set --run-id N --line NAME --core-sha SHA40` with the run of the line's candidate and commit the file "
                  "(a branch cut from the line has it already)" % POINTER)
    pointer = read_pointer(pointer_path, where)
    system = SYSTEMS[args.os]
    entry = pointer["systems"].get(system)
    if entry is None:
        raise red(where, "the pointer holds no artifact for %s" % system, "write it again with `python scripts/ci_engine_candidate.py set ...` (it takes both systems)")
    run_id = pointer["run_id"]
    try:
        run = json.loads(_ask("repos/%s/actions/runs/%d" % (SERIES_REPO, run_id)))
    except GhError as error:
        if error.status == 404:
            raise red(where, "the run %d of the series is not found any more (it expired or was deleted)" % run_id, "pick a newer candidate and set it again")
        raise _gh_red(where, "repos/%s/actions/runs/%d" % (SERIES_REPO, run_id), error)
    except (TypeError, ValueError):
        raise red(where, "GitHub answered the run %d with something that is not JSON" % run_id, "run it again")
    if run.get("head_sha") != pointer["series_sha"]:
        raise red(where, "the run %d is at the series commit %s, the pointer says %s" % (run_id, run.get("head_sha"), pointer["series_sha"]), "set the pointer again from that run")
    artifact = _find_artifact(run_id, entry["artifact"], where)
    if (artifact.get("workflow_run") or {}).get("id") != run_id:
        raise red(where, "the artifact %s is not of the run %d" % (entry["artifact"], run_id), "set the pointer again")
    digest = _artifact_digest(artifact, run_id, where)
    if digest != entry["sha256"]:
        raise red(where, "the artifact %s of the run %d has the sha256 %s, the pointer says %s" % (entry["artifact"], run_id, digest, entry["sha256"]),
                  "the artifact is not the one the pointer was written for: pick the candidate again and set it again")
    _check_core(pointer, args.core_ref, where)
    plan = {"mode": "candidate", "system": system, "artifact_id": artifact["id"], "artifact": entry["artifact"], "sha256": entry["sha256"],
            "seal_tag": pointer["seal_tag"], "run_id": run_id, "series_sha": pointer["series_sha"], "line": pointer["line"]}
    if args.out:
        Path(args.out).write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    print("this is a round of the line %s (wrapper branch %s): the e2e run on the engine of the run %d (series %s), %s, sealed %s"
          % (pointer["line"], args.wrapper_branch, run_id, pointer["series_sha"], entry["artifact"], pointer["seal_tag"]), file=sys.stderr)
    print("mode=candidate")
    print("seal_tag=%s" % pointer["seal_tag"])
    print("run_id=%d" % run_id)
    print("series_sha=%s" % pointer["series_sha"])
    return 0


# --------------------------------------------------------------------------------------------------------------------------------------------- candidate

def _engine_of_the_pointer(pointer: dict, system: str, where: str) -> dict:
    """The plan `download` reads, after the run of the series and its artifact have been compared with the pointer."""
    entry = pointer["systems"].get(system)
    if entry is None:
        raise red(where, "the pointer holds no artifact for %s" % system, "write it again with `python scripts/ci_engine_candidate.py set ...` (it takes both systems)")
    run_id = pointer["run_id"]
    run = _json("repos/%s/actions/runs/%d" % (SERIES_REPO, run_id), where)
    if run.get("head_sha") != pointer["series_sha"]:
        raise red(where, "the run %d is at the series commit %s, the pointer says %s" % (run_id, run.get("head_sha"), pointer["series_sha"]), "set the pointer again from that run")
    artifact = _find_artifact(run_id, entry["artifact"], where)
    if (artifact.get("workflow_run") or {}).get("id") != run_id:
        raise red(where, "the artifact %s is not of the run %d" % (entry["artifact"], run_id), "set the pointer again")
    digest = _artifact_digest(artifact, run_id, where)
    if digest != entry["sha256"]:
        raise red(where, "the artifact %s of the run %d has the sha256 %s, the pointer says %s" % (entry["artifact"], run_id, digest, entry["sha256"]),
                  "the artifact is not the one the pointer was written for: pick the candidate again and set it again")
    return {"mode": "candidate", "system": system, "artifact_id": artifact["id"], "artifact": entry["artifact"], "sha256": entry["sha256"], "run_id": run_id}


def _package_dist(pointer: dict, name: str, dest: Path, where: str) -> Path:
    """The folder with the wheel and sdist of the artifact `package-dist` of the run of a line the pointer names."""
    repo, run_key, commit_key = PACKAGE_RUNS[name], name + "_run", name + "_commit"
    if run_key not in pointer:
        raise red(where, "the pointer names no %s and this job installs the %s of the line" % (run_key, name), "write %s and %s in %s" % (run_key, commit_key, POINTER))
    run_id, commit = pointer[run_key], pointer[commit_key]
    run = _json("repos/%s/actions/runs/%d" % (repo, run_id), where)
    if run.get("head_sha") != commit:
        raise red(where, "the run %d of %s is at %s, the pointer says %s=%s" % (run_id, repo, run.get("head_sha"), commit_key, commit), "name the run of that commit")
    artifact = _find_artifact(run_id, PACKAGE_ARTIFACT, where, repo)
    digest = _artifact_digest(artifact, run_id, where)
    zipped = dest / (name + ".zip")
    path = "repos/%s/actions/artifacts/%d/zip" % (repo, artifact["id"])
    try:
        _ask(path, str(zipped))
    except GhError as error:
        raise _gh_red(where, path, error)
    if _sha256_of(str(zipped)) != digest:
        zipped.unlink()
        raise red(where, "the zip of %s of the run %d of %s has not the sha256 %s of the API; nothing was unpacked" % (PACKAGE_ARTIFACT, run_id, repo, digest), "run the job again")
    folder = dest / (name + "-dist")
    with zipfile.ZipFile(zipped) as opened:
        opened.extractall(folder)
    zipped.unlink()
    wheels = sorted(folder.glob("*.whl"))
    if len(wheels) != 1:
        raise red(where, "%s of the run %d of %s holds %d wheels, one is expected" % (PACKAGE_ARTIFACT, run_id, repo, len(wheels)), "name the run of the line that built the package")
    return folder


def cmd_candidate(args) -> int:
    """For a repository downstream: the engine of the train, the wheels of the lines and the seal, as KEY=VALUE lines. Without a pointer: mode=published."""
    where = ".github/actions/engine-candidate"
    pointer_path = Path(args.pointer)
    if not pointer_path.is_file():
        print("mode=published")
        return 0
    pointer = read_pointer(pointer_path, where)
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    out = {"mode": "candidate"}
    for name, wanted in (("core", args.core), ("wrapper", args.wrapper)):
        if wanted == "true":
            out[name + "_dist"] = _package_dist(pointer, name, dest, where).resolve().as_posix()
    if "core_dist" in out:
        wheel = next(Path(out["core_dist"]).glob("*.whl"))
        with zipfile.ZipFile(wheel) as opened:
            seal_bytes = opened.read("invisible_core/seal.json")
        seal_path = dest / "engine.seal.json"
        seal_path.write_bytes(seal_bytes)
    else:
        seal_path = Path(args.seal)
    seal = json.loads(seal_path.read_text(encoding="utf-8"))
    if seal.get("tag") != pointer["seal_tag"]:
        raise red(where, "the seal %s names the engine %r, the pointer %r" % (seal_path.name, seal.get("tag"), pointer["seal_tag"]), "the core must be sealed with the engine of the train the pointer names")
    plan = _engine_of_the_pointer(pointer, SYSTEMS[args.os], where)
    plan_path = dest / "engine-plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        cmd_download(argparse.Namespace(plan=str(plan_path), dest=str(dest / "engine")))
    out["ff"] = captured.getvalue().strip().splitlines()[-1]
    archive = next((dest / "engine" / "art").rglob("firefox-*-stealth-%s.*" % plan["system"]))
    wanted = (seal.get("assets", {}).get(archive.name) or {}).get("sha256")
    got = _sha256_of(str(archive))
    if got != wanted:
        raise red(where, "the archive %s has the sha256 %s, the seal of the core says %s" % (archive.name, got, wanted), "seal the core with the archives of the train the pointer names")
    out["seal"] = seal_path.resolve().as_posix()
    for key, value in out.items():
        print("%s=%s" % (key, value))
    return 0


# ---------------------------------------------------------------------------------------------------------------------------------------------- download

def _sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _unpack(archive: Path, target: Path, where: str) -> None:
    target.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as opened:
            opened.extractall(target)
    elif archive.name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive, "r:gz") as opened:
            try:
                opened.extractall(target, filter="tar")
            except TypeError:  # a Python before 3.11.4 has no extraction filters: the archive is the one whose sha256 was just checked
                opened.extractall(target)
    else:
        raise red(where, "the archive %s is neither a .zip nor a .tar.gz" % archive.name, "the engine of a candidate is a firefox-*-stealth-<system>.zip (Windows) or .tar.gz (Linux)")


def cmd_download(args) -> int:
    where = "scripts/ci_engine_candidate.py download (step 'The engine of the round' of wrapper-on-this-core.yml)"
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    zipped = dest / "asset.zip"
    path = "repos/%s/actions/artifacts/%d/zip" % (SERIES_REPO, plan["artifact_id"])
    try:
        _ask(path, str(zipped))
    except GhError as error:
        raise _gh_red(where, path, error)
    got = _sha256_of(str(zipped))
    if got != plan["sha256"]:
        zipped.unlink()
        raise red(where, "the zip of %s has the sha256 %s, the pointer says %s; nothing was unpacked" % (plan["artifact"], got, plan["sha256"]),
                  "the artifact is not the one the pointer was written for (or the download was damaged): run the round again, and if it repeats set the pointer again from the candidate")
    print("the zip of %s has the sha256 of the pointer (%s)" % (plan["artifact"], got), file=sys.stderr)
    art = dest / "art"
    with zipfile.ZipFile(zipped) as opened:
        opened.extractall(art)
    zipped.unlink()
    # `release-files` holds them under assets/, `asset-<system>` at its root
    archives = sorted(p for p in art.rglob("firefox-*-stealth-%s.*" % plan["system"]) if p.is_file())
    if len(archives) != 1:
        raise red(where, "the artifact %s holds %d archives named firefox-*-stealth-%s.*, one is expected" % (plan["artifact"], len(archives), plan["system"]), "the candidate was built wrong: pick another")
    engine = dest / "ff"
    _unpack(archives[0], engine, where)
    exe = engine / ("firefox.exe" if plan["system"] == SYSTEMS["windows"] else "firefox")
    if not exe.is_file():
        raise red(where, "the archive %s holds no %s" % (archives[0].name, exe.name), "the candidate was built wrong: pick another")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(exe.resolve().as_posix())
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("set", help="write the pointer from a run of the series")
    one.add_argument("--run-id", type=int, required=True)
    one.add_argument("--line", required=True)
    one.add_argument("--core-sha", required=True)
    for name in PACKAGE_RUNS:
        one.add_argument("--%s-run" % name, type=int, default=0)
        one.add_argument("--%s-commit" % name, default="")
    one.add_argument("--pointer", default=POINTER)
    four = sub.add_parser("candidate", help="for a repository downstream: engine, wheels of the lines and seal")
    four.add_argument("--os", choices=sorted(SYSTEMS), required=True)
    four.add_argument("--pointer", default=POINTER)
    four.add_argument("--dest", required=True)
    four.add_argument("--core", choices=("true", "false"), default="true")
    four.add_argument("--wrapper", choices=("true", "false"), default="false")
    four.add_argument("--seal", default=SEAL_FILE)
    two = sub.add_parser("resolve", help="the engine this round runs on: published, or the candidate the pointer names")
    two.add_argument("--os", choices=sorted(SYSTEMS), required=True)
    two.add_argument("--event", required=True)
    two.add_argument("--ref-type", default="")
    two.add_argument("--wrapper-branch", default="")
    two.add_argument("--core-ref", default="HEAD")
    two.add_argument("--pointer", default=POINTER)
    two.add_argument("--line-file", default=LINE_FILE)
    two.add_argument("--seal", default=SEAL_FILE)
    two.add_argument("--out", default="")
    three = sub.add_parser("download", help="download, check and unpack the engine of the plan")
    three.add_argument("--plan", required=True)
    three.add_argument("--dest", required=True)
    args = parser.parse_args(argv)
    # The lines of stdout go to $GITHUB_OUTPUT and into shell variables: "\n" and never "\r\n" (Windows would write the latter).
    try:
        sys.stdout.reconfigure(newline="\n")
    except (AttributeError, ValueError, OSError):
        pass
    try:
        return {"set": cmd_set, "resolve": cmd_resolve, "download": cmd_download, "candidate": cmd_candidate}[args.command](args)
    except Red as refusal:
        print("FAIL %s" % refusal, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
