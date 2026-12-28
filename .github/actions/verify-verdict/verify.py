"""Red unless every file carries a signed verdict that matches what the caller expects.

`gh attestation verify` checks the signature, the repository and the signer workflow. Here every field of the predicate is
compared with what is expected and with what the certificate says (GitHub writes the certificate, the run writes the
predicate), and the tree of the certified commit is read from the API, as is every run the round says it reused.
Standard library and `gh` only.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

PREDICATE_TYPE = "https://github.com/oss-invisible/core/verdict/v1"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def words(text: str) -> list[str]:
    return [part.strip() for line in (text or "").splitlines() for part in line.split(",") if part.strip()]


def expected_engine(seal: str, listed: str) -> dict:
    """{name: sha256}, `seal.json` for the seal itself, from a seal file and/or `sha256  name` lines."""
    want: dict = {}
    if seal:
        data = json.loads(Path(seal).read_text(encoding="utf-8"))
        want.update({name: asset["sha256"] for name, asset in data["assets"].items()})
        want["seal.json"] = sha256(Path(seal))
    for line in (listed or "").splitlines():
        if line.strip():
            digest, name = line.split()
            want[name.lstrip("*")] = digest
    return want


def reused_faults(reused, expect: dict, run_of) -> list[str]:
    """Every run the signed round stands on instead of running its jobs: GitHub has to say it was a green run of the same workflow of this
    repository, of a pull request or of the merge queue, on the very tree that entered. `run_of(id)` is the run as the API gives it, {} where
    it gives none."""
    if reused in (None, []):
        return []
    if not isinstance(reused, list):
        return ["reused: got %r, expected a list of runs" % (reused,)]
    wrong = []
    for one in reused:
        run_id = one.get("run") if isinstance(one, dict) else None
        if type(run_id) is not int or one.get("tree") != expect["tree"]:
            wrong.append("reused: got %r, expected a run and the tree %s" % (one, expect["tree"]))
            continue
        run = run_of(run_id) if run_of else {}
        got = ((run.get("head_commit") or {}).get("tree_id"), (run.get("head_repository") or {}).get("full_name"), run.get("conclusion"),
               str(run.get("path") or "").split("@")[0])
        wanted = (expect["tree"], expect["repo"], "success", expect["workflow"])
        if got != wanted:
            wrong.append("reused: run %s is %r, expected %r (tree, repository, conclusion, workflow)" % (run_id, got, wanted))
        elif run.get("event") not in ("pull_request", "merge_group"):
            wrong.append("reused: run %s is a %r, expected a pull_request or a merge_group" % (run_id, run.get("event")))
    return wrong


def problems(result: dict, expect: dict, name: str, digest: str, tree_of, run_of=None) -> list[str]:
    """What does not match in one verified attestation of the file `name` with sha256 `digest`. Empty: it holds."""
    predicate = result["statement"]["predicate"]
    cert = result["signature"]["certificate"]
    wrong: list[str] = []

    def check(field: str, got, ok: bool, wanted) -> None:
        if not ok:
            wrong.append("%s: got %r, expected %s" % (field, got, wanted))

    kind = result["statement"].get("predicateType")
    check("predicateType", kind, kind == PREDICATE_TYPE, PREDICATE_TYPE)
    check("schema", predicate.get("schema"), predicate.get("schema") == 1, 1)
    check("verdict", predicate.get("verdict"), predicate.get("verdict") == "green", "green")
    check("repo", predicate.get("repo"), predicate.get("repo") == expect["repo"] and cert.get("sourceRepositoryURI", "").endswith("/" + expect["repo"]), expect["repo"])
    entry = cert.get("buildConfigURI", "").split("@")[0]
    check("workflow", predicate.get("workflow"), predicate.get("workflow") == expect["workflow"] and entry.endswith("/%s/%s" % (expect["repo"], expect["workflow"])),
          "%s (certificate: %s)" % (expect["workflow"], entry))
    event = predicate.get("event")
    check("event", event, event in expect["events"] and event != "pull_request" and event == cert.get("buildTrigger", cert.get("githubWorkflowTrigger")),
          "one of %s, the one of the certificate" % expect["events"])
    ref = predicate.get("ref") or ""
    check("ref", ref, any(fnmatch.fnmatchcase(ref, p) for p in expect["refs"]) and ref == cert.get("sourceRepositoryRef"),
          "one of %s, the one of the certificate" % expect["refs"])
    commit = predicate.get("commit")
    check("commit", commit, commit == cert.get("sourceRepositoryDigest"), "the commit of the certificate, %s" % cert.get("sourceRepositoryDigest"))
    run = "/actions/runs/%s/attempts/%s" % (predicate.get("run_id"), predicate.get("run_attempt"))
    check("run_id", predicate.get("run_id"), cert.get("runInvocationURI", "").endswith(run), "the run of the certificate, %s" % cert.get("runInvocationURI"))
    check("tree", predicate.get("tree"), predicate.get("tree") == expect["tree"], expect["tree"])
    if commit == cert.get("sourceRepositoryDigest"):
        real = tree_of(commit)
        check("tree of the commit", real, real == expect["tree"], expect["tree"])
    engine = predicate.get("engine") or {}
    signed = {**(engine.get("archives") or {}), "seal.json": engine.get("seal_sha256")}
    for one, got in sorted(signed.items()):
        check("engine %s" % one, got, expect["engine"].get(one) == got, expect["engine"].get(one))
    check("engine archives", sorted(signed), len(signed) > 1, "at least one archive")
    if expect["engine_tag"]:
        check("engine tag", engine.get("tag"), engine.get("tag") == expect["engine_tag"], expect["engine_tag"])
    files = (predicate.get("package") or {}).get("files") or signed
    check("file %s" % name, digest, files.get(name) == digest, "the sha256 the predicate lists for it (%r)" % files.get(name))
    count = (predicate.get("proofs") or {}).get("count")
    check("proofs", count, isinstance(count, int) and count > 0, "more than none")
    return wrong + reused_faults((predicate.get("inputs") or {}).get("reused"), expect, run_of)


def paths(patterns: str) -> list[Path]:
    out: list[Path] = []
    for pattern in (line.strip() for line in patterns.splitlines() if line.strip()):
        path = Path(pattern)
        found = [path] if path.is_file() else sorted(p for p in path.parent.glob(path.name) if p.is_file())
        if not found:
            raise SystemExit("FAIL verify-verdict: no file at %s" % pattern)
        out += found
    if not out:
        raise SystemExit("FAIL verify-verdict: no file to verify")
    return out


def main(env=os.environ, run=subprocess.run) -> int:
    repo, workflow = env["VERIFY_REPO"].strip(), env["VERIFY_WORKFLOW"].strip()
    signer = env.get("VERIFY_SIGNER", "").strip() or workflow
    expect = {"repo": repo, "workflow": workflow, "tree": env["VERIFY_TREE"].strip(), "events": words(env["VERIFY_EVENTS"]),
              "refs": words(env["VERIFY_REFS"]), "engine_tag": env.get("VERIFY_ENGINE_TAG", "").strip(),
              "engine": expected_engine(env.get("VERIFY_SEAL", "").strip(), env.get("VERIFY_ENGINE", ""))}
    if not (expect["tree"] and expect["events"] and expect["refs"] and expect["engine"]):
        print("FAIL verify-verdict: tree, events, refs and the engine (seal or engine) are all required", file=sys.stderr)
        return 1

    def tree_of(commit: str) -> str:
        done = run(["gh", "api", "repos/%s/git/commits/%s" % (repo, commit), "-q", ".tree.sha"], capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else "unknown (%s)" % done.stderr.strip()

    def run_of(run_id: int) -> dict:
        done = run(["gh", "api", "repos/%s/actions/runs/%d" % (repo, run_id)], capture_output=True, text=True)
        return json.loads(done.stdout) if done.returncode == 0 else {}

    bad, first = 0, None
    for path in paths(env["VERIFY_FILES"]):
        done = run(["gh", "attestation", "verify", str(path), "--repo", repo, "--signer-workflow", "%s/%s" % (repo, signer),
                    "--predicate-type", PREDICATE_TYPE, "--format", "json", "--limit", "100"], capture_output=True, text=True)
        if done.returncode != 0:
            print("FAIL %s: no signed verdict of %s by %s\n%s" % (path.name, repo, signer, done.stderr.strip()), file=sys.stderr)
            bad += 1
            continue
        found = [entry["verificationResult"] for entry in json.loads(done.stdout)]
        refusals = []
        for result in found:
            wrong = problems(result, expect, path.name, sha256(path), tree_of, run_of)
            if not wrong:
                first = first or result["statement"]["predicate"]
                print("ok %s: run %s of %s, tree %s" % (path.name, result["statement"]["predicate"]["run_id"], repo, expect["tree"]))
                break
            refusals.append(wrong)
        else:
            bad += 1
            print("FAIL %s: %d signed verdicts, none holds" % (path.name, len(found)), file=sys.stderr)
            for wrong in refusals:
                print("  - " + "\n    ".join(wrong), file=sys.stderr)
    if bad:
        return 1
    with open(env["VERIFY_OUT"], "w", encoding="utf-8", newline="\n") as out:
        json.dump(first, out, indent=1, sort_keys=True)
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write("predicate=%s\nrun-id=%s\n" % (env["VERIFY_OUT"], first["run_id"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
