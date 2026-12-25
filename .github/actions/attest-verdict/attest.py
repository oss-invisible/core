"""Writes the signed statement of a green run: the predicate and the list of subjects `actions/attest` signs.

It reads the report of the verdict action (same job, same attempt): without a green report there is nothing to sign.
Standard library and git only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path


class Red(Exception):
    pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def lines(text: str) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def engine_block(seal: Path, tag: str) -> dict:
    data = json.loads(seal.read_text(encoding="utf-8"))
    if tag and data.get("tag") != tag:
        raise Red("the seal %s names the engine %r, engine-tag says %r" % (seal, data.get("tag"), tag))
    archives = {name: asset["sha256"] for name, asset in data.get("assets", {}).items()}
    if not data.get("tag") or not archives:
        raise Red("the seal %s names no tag or no archive" % seal)
    return {"tag": data["tag"], "seal_sha256": sha256(seal), "archives": archives}


def files_of(patterns: list[str]) -> dict:
    """{name: sha256} of the files named (one path or glob per line). A line that names no file is red."""
    out: dict = {}
    for pattern in patterns:
        path = Path(pattern)
        found = [path] if path.is_file() else sorted(p for p in path.parent.glob(path.name) if p.is_file())
        if not found:
            raise Red("no file at %s" % pattern)
        for one in found:
            out[one.name] = sha256(one)
    return out


def build(report: dict, env: dict, package_name: str, package_version: str, package_files: dict, engine: dict,
          tree: str, inputs: dict) -> tuple[dict, dict]:
    """(predicate, subjects {name: sha256})."""
    if report.get("green") is not True or report.get("wrong"):
        raise Red("the verdict is not green: nothing is signed")
    if report.get("run_id") != env["GITHUB_RUN_ID"] or report.get("attempt") != int(env["GITHUB_RUN_ATTEMPT"]):
        raise Red("the verdict report is of another run or attempt")
    proofs = sorted(p["name"] for p in report.get("proofs", []) if p.get("conclusion") == "success" and not p.get("preparation"))
    if not proofs or len(proofs) != report.get("proof_count"):
        raise Red("the report holds %d green proofs and says %s" % (len(proofs), report.get("proof_count")))
    found = re.fullmatch(r"[^/]+/[^/]+/(\.github/workflows/[^@]+)@.+", env["GITHUB_WORKFLOW_REF"])
    if not found:
        raise Red("GITHUB_WORKFLOW_REF is %r" % env["GITHUB_WORKFLOW_REF"])
    package = None
    if package_name or package_version or package_files:
        if not (package_name and package_version and package_files):
            raise Red("a package needs package-name, package-version and package-files together")
        package = {"name": package_name, "version": package_version, "files": package_files}
    subjects = dict(package_files) if package else {"seal.json": engine["seal_sha256"], **engine["archives"]}
    predicate = {"schema": 1, "verdict": "green", "repo": env["GITHUB_REPOSITORY"], "workflow": found.group(1),
                 "event": env["GITHUB_EVENT_NAME"], "ref": env["GITHUB_REF"], "commit": env["GITHUB_SHA"], "tree": tree,
                 "run_id": int(env["GITHUB_RUN_ID"]), "run_attempt": int(env["GITHUB_RUN_ATTEMPT"]), "engine": engine,
                 "package": package,
                 "proofs": {"count": len(proofs), "names_sha256": hashlib.sha256("".join(n + "\n" for n in proofs).encode()).hexdigest()},
                 "inputs": inputs}
    return predicate, subjects


def main(env=os.environ) -> int:
    try:
        report = json.loads(Path(env["ATTEST_REPORT"]).read_text(encoding="utf-8"))
        engine = engine_block(Path(env["ATTEST_SEAL"].strip()), env.get("ATTEST_ENGINE_TAG", "").strip())
        package_files = files_of(lines(env.get("ATTEST_PACKAGE_FILES", "")))
        for name, got in files_of(lines(env.get("ATTEST_ENGINE_ARCHIVES", ""))).items():
            if engine["archives"].get(name) != got:
                raise Red("the archive %s is not the one the seal names" % name)
        tree = subprocess.run(["git", "rev-parse", env["GITHUB_SHA"] + "^{tree}"], check=True, capture_output=True, text=True,
                              cwd=env.get("ATTEST_CHECKOUT") or None).stdout.strip()
        inputs = json.loads(env.get("ATTEST_INPUTS", "").strip() or "{}")
        predicate, subjects = build(report, dict(env), env.get("ATTEST_PACKAGE_NAME", "").strip(),
                                    env.get("ATTEST_PACKAGE_VERSION", "").strip(), package_files, engine, tree, inputs)
    except (Red, OSError, KeyError, ValueError, subprocess.CalledProcessError) as error:
        print("FAIL attest-verdict: %s" % error, file=sys.stderr)
        return 1
    out = Path(env["ATTEST_OUT"])
    out.mkdir(parents=True, exist_ok=True)
    (out / "predicate.json").write_text(json.dumps(predicate, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    (out / "subjects.sha256").write_text("".join("%s  %s\n" % (d, n) for n, d in sorted(subjects.items())), encoding="utf-8", newline="\n")
    print(json.dumps(predicate, indent=1, sort_keys=True))
    print("subjects: %s" % ", ".join(sorted(subjects)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
