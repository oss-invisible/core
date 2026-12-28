"""The publication installs its tools from the locked list, and takes the files the signed verdict lists.

Here the workflows are read, and the two scripts they call are run.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = re.compile(r"(?<![\w-])(?:pip[0-9.]*|pipx|uv)(?![\w-])")
LOCKED = "scripts/release_lock.py install"
CHECKED = 'scripts/signed_dist.py check dist "$DIGESTS"'


def _script(name: str):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        return __import__(name)
    finally:
        sys.path.pop(0)


def _jobs(workflow: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8"))["jobs"]


def _installs(job: dict) -> list:
    """The lines of a job that name an installer."""
    return [line.strip() for step in job.get("steps", []) for line in str(step.get("run", "")).splitlines()
            if not line.strip().startswith("#") and INSTALLER.search(line)]


def _at(steps: list, text: str) -> int:
    found = [i for i, step in enumerate(steps) if text in str(step.get("run", "")) or text in str(step.get("uses", ""))]
    assert found, "no step with %r" % text
    return found[0]


# ── the workflows ────────────────────────────────────────────────────────────


def test_the_publication_and_its_build_install_nothing_but_the_lock():
    jobs = _jobs("publish.yml")
    jobs["package-dist"] = _jobs("ci.yml")["package-dist"]
    assert {name: _installs(job) for name, job in jobs.items() if _installs(job)} == {}
    installing = sorted(name for name, job in jobs.items() if any(LOCKED in str(s.get("run", "")) for s in job.get("steps", [])))
    assert installing == ["gate", "package-dist", "rehearse", "upload"]


def test_the_digests_are_recorded_before_anything_is_installed_and_compared_after():
    gate = _jobs("publish.yml")["gate"]
    steps = gate["steps"]
    verdict = _at(steps, "./.github/actions/verify-verdict")
    signed = _at(steps, 'scripts/signed_dist.py signed "$PREDICATE" dist')
    install = _at(steps, LOCKED)
    version_gate = _at(steps, "invisible_core.release check")
    check = _at(steps, CHECKED)
    upload = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    assert verdict < signed < install < version_gate < check < upload[0]
    assert steps[verdict]["id"] == "verdict" and steps[signed]["id"] == "files"
    assert steps[signed]["env"]["PREDICATE"] == "${{ steps.verdict.outputs.predicate }}"
    assert gate["outputs"]["digests"] == "${{ steps.files.outputs.digests }}"
    assert steps[check]["env"]["DIGESTS"] == "${{ steps.files.outputs.digests }}"


def test_every_job_that_takes_the_files_compares_them_with_the_signed_digests():
    jobs = _jobs("publish.yml")
    takers = {name: job for name, job in jobs.items()
              if any("download-artifact" in str(s.get("uses", "")) and s["with"]["name"] == "verified-dist" for s in job.get("steps", []))}
    # main-says-the-index takes them to compare the ledger entry with what was signed (version, digest, commit); it can write nothing.
    assert sorted(takers) == ["main-says-the-index", "on-index", "rehearse", "release", "upload"]
    assert jobs["main-says-the-index"]["permissions"] == {"contents": "read"}
    for name, job in takers.items():
        steps = job["steps"]
        check = _at(steps, CHECKED)
        assert "gate" in job["needs"], name
        assert steps[check]["env"]["DIGESTS"] == "${{ needs.gate.outputs.digests }}", name
        assert "if" not in steps[check], name
        assert _at(steps, "download-artifact") < check, name
    for name in ("upload", "rehearse"):
        steps = takers[name]["steps"]
        assert _at(steps, LOCKED) < _at(steps, CHECKED) < _at(steps, "invisible_core.release publish"), name


def test_the_gate_runs_its_scripts_before_the_tools_step_on_a_bare_python():
    """No step before the tools step has a package installed: what it runs starts with the standard library and its sibling files (`-S`)."""
    steps = _jobs("publish.yml")["gate"]["steps"]
    before = "\n".join(str(s.get("run", "")) for s in steps[:_at(steps, LOCKED)])
    shells = re.findall(r"\bbash (scripts/\w+\.sh)", before)
    before += "".join((ROOT / name).read_text(encoding="utf-8") for name in shells)
    scripts = sorted(set(re.findall(r"(?<!series/tools/)\bscripts/\w+\.py", before)))
    assert {"scripts/release_line.py", "scripts/wrapper_on_this_core.py", "scripts/ci_package_round.py"} <= set(scripts)
    # ci_git_network.py only runs git and has no --help: it is given the question git answers without a network
    commands = [[name, "git", "--version"] if name == "scripts/ci_git_network.py" else [name, "--help"] for name in scripts]
    commands.append(["scripts/wrapper_on_this_core.py", "read-wrapper-proof", "--file", "ci/wrapper-proof.json"])
    commands.append(["scripts/ci_regressions.py", "publishable", "--registry", "ci/regressions.json"])
    for command in commands:
        ran = subprocess.run([sys.executable, "-S", "-E", *command], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert "ModuleNotFoundError" not in ran.stderr, ran.stderr
        if command[1] in ("--help", "git"):
            assert ran.returncode == 0, (command, ran.stderr)


def test_every_round_runs_the_tools_step_on_a_version_the_index_does_not_serve():
    job = _jobs("ci.yml")["wheel-carries-the-tables"]
    last = job["steps"][-1]
    lines = last["run"].splitlines()
    assert "if" not in job and "ubuntu-24.04" in job["strategy"]["matrix"]["os"]
    assert last["if"] == "matrix.os == 'ubuntu-24.04'"
    assert lines[1].startswith("echo '__version__ = ") and lines[1].endswith('>> "$RUNNER_TEMP/next-version/src/invisible_core/_version.py"')
    assert lines[3] == '"$RUNNER_TEMP/tools/bin/python" "$RUNNER_TEMP/next-version/scripts/release_lock.py" install --core'
    gate = _jobs("publish.yml")["gate"]["steps"]
    assert gate[_at(gate, LOCKED)]["run"] == "python scripts/release_lock.py install --core"


def test_a_job_that_holds_an_identity_installs_the_list_of_what_it_uses():
    """`package-dist` signs and builds: the build list. `upload` publishes, and builds the tree again to compare it: the whole list."""
    build = _jobs("ci.yml")["package-dist"]
    upload = _jobs("publish.yml")["upload"]
    assert build["permissions"]["id-token"] == "write" and upload["permissions"]["id-token"] == "write"
    assert [s["run"] for s in build["steps"] if "release_lock" in str(s.get("run", ""))] == ["python scripts/release_lock.py install --build"]
    assert [s["run"] for s in upload["steps"] if "release_lock" in str(s.get("run", ""))] == ["python scripts/release_lock.py install --core"]


# ── the lock ─────────────────────────────────────────────────────────────────


def _entries(text: str) -> dict:
    """{name: number of hashes} of a lock; a line that is neither `name==version` nor a hash of one is an error."""
    entries, name = {}, None
    for line in text.splitlines():
        body = line.strip().rstrip("\\").strip()
        if not body or body.startswith("#"):
            continue
        if body.startswith("--hash=sha256:"):
            entries[name] += 1
            continue
        pinned = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==[A-Za-z0-9.!+_-]+(?: ; .+)?$", body)
        assert pinned, "not `name==version`: %r" % body
        name = pinned.group(1).lower().replace("_", "-").replace(".", "-")
        entries.setdefault(name, 0)
    return entries


def test_the_release_lock_is_what_its_sources_say():
    lock = _script("release_lock")
    written = lock.IN_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert written == lock.make_in((ROOT / "pyproject.toml").read_text(encoding="utf-8")), "run `python scripts/release_lock.py write`"
    compiled = lock.TXT_PATH.read_text(encoding="utf-8")
    assert "# input: ci/py-lock/release.in sha256 %s" % lock.sha256_text(written) in compiled
    entries = _entries(compiled)
    assert [name for name, hashes in entries.items() if not hashes] == []
    wanted = {lock.name_of(line) for line in written.splitlines() if not line.startswith("#")}
    assert wanted <= set(entries)


def test_the_build_lock_is_what_its_source_says_and_part_of_the_release_lock():
    """The signed files are built with the versions the publication builds them again with, and with nothing that only uploads."""
    lock = _script("release_lock")
    written = lock.BUILD_IN_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert written == lock.make_build_in(), "run `python scripts/release_lock.py write`"
    compiled = lock.BUILD_TXT_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "# input: ci/py-lock/build.in sha256 %s" % lock.sha256_text(written) in compiled
    release = lock.TXT_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")
    entries = [block for block in re.split(r"\n(?=[A-Za-z0-9])", compiled) if not block.startswith("#")]
    assert entries and [block for block in entries if block.strip() not in release] == []
    names = set(_entries(compiled))
    assert {"build", "hatchling"} <= names
    assert not names & {"twine", "editables", "requests", "keyring"}


def test_the_lock_holds_no_package_of_ours_so_no_version_of_ours_can_miss_from_the_index():
    lock = _script("release_lock")
    assert [name for name in _entries(lock.TXT_PATH.read_text(encoding="utf-8")) if name.startswith("invisible")] == []


def test_a_new_dependency_is_red_until_the_lock_holds_it():
    lock = _script("release_lock")
    moved = (ROOT / "pyproject.toml").read_text(encoding="utf-8").replace('"platformdirs>=4",', '"platformdirs>=4",\n    "something-new>=1",')
    assert "something-new>=1" in lock.make_in(moved).splitlines()
    assert lock.make_in(moved) != lock.IN_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_lock_is_installed_with_hashes_and_the_tree_with_nothing_fetched():
    lock = _script("release_lock")
    tools = lock.commands(core=False)
    assert [c[2:] for c in tools] == [["pip", "install", "--require-hashes", "--only-binary=:all:", "-r", str(lock.TXT_PATH)]]
    core = lock.commands(core=True)
    assert core[0] == tools[0]
    assert [c[2:] for c in core[1:]] == [["pip", "install", "--no-index", "--no-deps", "--no-build-isolation", "-e", str(lock.ROOT)], ["pip", "check"]]
    build = lock.commands(core=False, build=True)
    assert [c[2:] for c in build] == [["pip", "install", "--require-hashes", "--only-binary=:all:", "-r", str(lock.BUILD_TXT_PATH)]]


# ── the signed files ─────────────────────────────────────────────────────────


def _signed_files(tmp_path: Path):
    dist = tmp_path / "dist"
    dist.mkdir()
    files = {"invisible_core-1.0.0-py3-none-any.whl": b"wheel", "invisible_core-1.0.0.tar.gz": b"sdist"}
    for name, data in files.items():
        (dist / name).write_bytes(data)
    predicate = tmp_path / "predicate.json"
    signed = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    predicate.write_text(json.dumps({"package": {"files": signed}}), encoding="utf-8")
    return predicate, dist, signed


def test_the_digests_are_those_the_signed_verdict_lists(tmp_path, capsys, monkeypatch):
    dist_tool = _script("signed_dist")
    predicate, dist, signed = _signed_files(tmp_path)
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert dist_tool.main(["signed", str(predicate), str(dist)]) == 0
    recorded = output.read_text(encoding="utf-8").partition("digests=")[2].strip()
    assert json.loads(recorded) == signed
    assert dist_tool.main(["check", str(dist), recorded]) == 0


@pytest.mark.parametrize("touch,said", [
    (lambda dist: (dist / "invisible_core-1.0.0.tar.gz").write_bytes(b"other"), "sha256"),
    (lambda dist: (dist / "invisible_core-1.0.0.tar.gz").unlink(), "missing"),
    (lambda dist: (dist / "extra.whl").write_bytes(b"extra"), "not one of the signed files"),
])
def test_a_dist_that_is_not_what_was_signed_is_red(tmp_path, capsys, touch, said):
    dist_tool = _script("signed_dist")
    predicate, dist, signed = _signed_files(tmp_path)
    touch(dist)
    assert dist_tool.main(["signed", str(predicate), str(dist)]) == 1
    assert said in capsys.readouterr().out
    assert dist_tool.main(["check", str(dist), json.dumps(signed)]) == 1
    assert said in capsys.readouterr().out


def test_each_refusal_of_the_files_says_the_rule_and_what_to_do(tmp_path, capsys):
    dist_tool = _script("signed_dist")
    predicate, dist, signed = _signed_files(tmp_path)
    (dist / "extra.whl").write_bytes(b"extra")
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    refusals = (["check", str(dist), json.dumps(signed)], ["check", str(dist), ""], ["signed", str(empty), str(dist)])
    for argv in refusals:
        assert dist_tool.main(argv) == 1
        said = capsys.readouterr().out
        assert "Fix: " in said and "Rule: " in said, said


@pytest.mark.parametrize("verdict", [{}, {"package": None}, {"package": {"files": {}}}])
def test_a_verdict_that_lists_no_file_of_a_package_is_red(tmp_path, capsys, verdict):
    dist_tool = _script("signed_dist")
    predicate, dist, _ = _signed_files(tmp_path)
    predicate.write_text(json.dumps(verdict), encoding="utf-8")
    assert dist_tool.main(["signed", str(predicate), str(dist)]) == 1
    assert "lists no file" in capsys.readouterr().out
    assert dist_tool.main(["check", str(dist), ""]) == 1
