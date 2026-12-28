#!/usr/bin/env python3
"""The key of a round of ci.yml: everything its verdict depends on (job `wrapper-job-needed`, on a pull request, a merge group, a push to main).

    ci_round_key.py --images DIR --event E --ref REF --ref-type T --head-ref H --line-file F --dir DIR
        reads GH_TOKEN and PR_BODY; writes DIR/round-key.json (read by scripts/ci_reuse_verdict.py), on a pull request and a merge group also
        DIR/core-round.json and DIR/wrapper-round.json where that key exists, and to $GITHUB_OUTPUT `core=`, `wrapper=` and, with a key of
        the wrapper, `keyed-sha=` (its commit in that key; the gate records the key only if the legs tried that commit)

scripts/ci_reuse_verdict.py reuses a verdict, in the merge queue and on main, only where this key is the same: the tree (the judge and the lists
are files of it: `./` actions, ci/), the image of every machine the round runs on (read by the job `images`), the version of every package a step
installs (the core has no lock file, so they are resolved here, for every platform and Python), the things a job downloads by a moving name, and
for the wrapper's jobs the wrapper's commit and what it installs. Every install command of the round is resolved on its own: resolved
together, a constraint of one holds a package back and the key misses the version another command gets. A part that cannot be read leaves the
key empty, and an empty key reuses nothing; the script never fails the run for it. Tested by tests/test_ci_round_key.py, which also reads the
workflows and refuses an install command with no set here.

The wrapper's commit is the one the rule of scripts/wrapper_on_this_core.py chooses, asked here a second time: the step that resolves the commit
of the legs has to be the last of its job, after the decision this key feeds. A wrapper key exists only where the round tries the wrapper's
main, which is the branch the queue and a push to main try; a pull request that tries its twin or a declared branch records none. The commit
read here and the legs' one are asked a moment apart, so the gate records the key only where the two are the same commit.

The distribution packages the shared linux-deps workflow installs are not listed here: its cache entry of .deb files is named by the runner image
and the sha of the package list, and both follow from parts of the key (the images; the tree and the wrapper's Playwright pin). What the key does
not see: that cache entry evicted between the run that recorded and the one that reuses, and a label whose image changes while the round is running.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wrapper_on_this_core as chooser  # noqa: E402 - the sibling scripts, found by the line above
from ci_reuse_verdict import API, fetch  # noqa: E402

FORMAT = 1
#: The runner labels the round runs on: the matrix of the job `images`. The rule of .github/actions/workflow-rules holds that matrix to the
#: labels of the round's jobs, and tests/test_ci_round_key.py holds this list to the matrix.
LABELS = ("ubuntu-latest", "ubuntu-24.04", "windows-latest", "windows-2025", "windows-11-arm")
#: The tool that resolves the packages (the step of ci.yml installs this version).
UV = "uv==0.14.0"
#: The lowest Python the core accepts: `--universal` then covers every platform and every later Python.
PYTHON = "3.11"
#: One set for every way a step of the round installs from the index, worded as the command words it. `.` and `.[dev]` are the core's
#: dependencies, `build-system` the isolated environment that builds the tree (`pip install .`, `-e`, `uv build`).
INSTALLS = (
    ("pip",),
    (".",),
    (".[dev]",),
    (".[dev]", "hatchling"),
    ("build-system",),
    ("pip", "pytest", "packaging"),     # user-install.yml
    (UV,),
    ("pyyaml==6.0.3",),                 # the actions workflow-rules and workflow-map
)
#: What the wrapper's jobs install beyond those: from the wrapper's pyproject at its commit, and the Playwright it pins.
WRAPPER_INSTALLS = (
    ("wrapper/.[dev]",),                # the core is there already: it is the tree
    ("wrapper/build-system",),
    ("playwright==pin",),               # scripts/playwright_pin.txt of the wrapper
)
#: What hatchling asks for on top of the build requirements, for an editable install.
EDITABLE = "editables~=0.3"
SERIES = "oss-invisible/firefox_antidetect_patch"
WRAPPER = "oss-invisible/playwright"
#: What a job downloads by a moving name: the latest release of these repositories.
LATEST_OF = {"uv": "astral-sh/uv", "geoip": "daijro/geoip-all-in-one"}


def images(folder: Path) -> dict[str, str]:
    """The image of every label, or ValueError naming the labels that have none."""
    found, missing = {}, []
    for label in LABELS:
        path = Path(folder) / f"runner-image-{label}" / "image.txt"
        text = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
        if not text or text.startswith("-") or text.endswith("-"):
            missing.append(label)
        found[label] = text
    if missing:
        raise ValueError("no image name for " + ", ".join(missing))
    return found


def _named(requirement: str) -> str:
    return re.split(r"[\s\[<>=!~;@]", requirement.strip(), maxsplit=1)[0].lower().replace("_", "-")


def _sets(installs: tuple, of_tree: dict) -> dict[str, list[str]]:
    return {" ".join(words): [requirement for word in words for requirement in of_tree.get(word, [word])] for words in installs}


def requirement_sets(pyproject_text: str) -> dict[str, list[str]]:
    """{the words of a command of INSTALLS: what it asks the index for}."""
    data = tomllib.loads(pyproject_text)
    project = data.get("project", {})
    runtime = list(project.get("dependencies", []))
    return _sets(INSTALLS, {".": runtime, ".[dev]": runtime + list(project.get("optional-dependencies", {}).get("dev", [])),
                            "build-system": list(data.get("build-system", {}).get("requires", [])) + [EDITABLE]})


def wrapper_requirement_sets(pyproject_text: str, playwright_pin: str) -> dict[str, list[str]]:
    """{the words of a command of WRAPPER_INSTALLS: what it asks the index for}, without the core, which is the tree."""
    data = tomllib.loads(pyproject_text)
    project = data.get("project", {})
    dev = list(project.get("dependencies", [])) + list(project.get("optional-dependencies", {}).get("dev", []))
    return _sets(WRAPPER_INSTALLS, {"wrapper/.[dev]": [r for r in dev if _named(r) != "invisible-core"],
                                    "wrapper/build-system": list(data.get("build-system", {}).get("requires", [])) + [EDITABLE],
                                    "playwright==pin": [f"playwright=={playwright_pin.strip()}"]})


def compile_with_uv(reqs: list[str], run=subprocess.run) -> list[str]:
    """`name==version ; marker` for every platform and Python the round can run on."""
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "requirements.in"
        source.write_text("\n".join(reqs) + "\n", encoding="utf-8")
        done = run(["uv", "pip", "compile", str(source), "--universal", "--python-version", PYTHON, "--no-header", "--no-annotate"],
                   capture_output=True, text=True, encoding="utf-8", check=True)
    lines = [line.strip() for line in done.stdout.splitlines() if "==" in line and not line.lstrip().startswith("#")]
    if not lines:
        raise ValueError("uv pip compile named no package")
    return lines


def resolved(sets: dict[str, list[str]], run=subprocess.run) -> list[str]:
    """`command: name==version ; marker`, every set resolved on its own."""
    return [f"{command}: {line}" for command, wanted in sets.items() for line in compile_with_uv(wanted, run)]


def downloads(get, series_ref: str) -> dict[str, str]:
    found = {name: str(get(f"{API}/repos/{repo}/releases/latest")["tag_name"]) for name, repo in LATEST_OF.items()}
    found["series"] = str(get(f"{API}/repos/{SERIES}/commits/{series_ref}")["sha"])
    return found


def _content(repo: str, path: str, ref: str, get) -> str:
    return base64.b64decode(get(f"{API}/repos/{repo}/contents/{path}?ref={ref}")["content"]).decode("utf-8")


def digest(parts: dict) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()


def engine_line(root: Path) -> str:
    lines = [ln.strip() for ln in (root / "ci" / "engine-line").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
    if len(lines) != 1:
        raise ValueError("ci/engine-line must hold one ref")
    return lines[0]


def keys(root: Path, images_folder: Path, wrapper_sha: str, get, run=subprocess.run) -> dict:
    """{"core": key or "", "wrapper": key or "", "why": [...], "parts": {...}}."""
    answer = {"core": "", "wrapper": "", "why": [], "parts": {}}
    try:
        tree = run(["git", "-C", str(root), "rev-parse", "HEAD^{tree}"], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
        parts = {"format": FORMAT, "tree": tree, "images": images(images_folder),
                 "packages": resolved(requirement_sets((root / "pyproject.toml").read_text(encoding="utf-8")), run),
                 "downloads": downloads(get, engine_line(root))}
        answer["parts"]["core"], answer["core"] = parts, digest(parts)
    except Exception as err:  # a part that cannot be read proves nothing: no key, no reuse, and the run goes on
        answer["why"].append(f"no key of the core: {type(err).__name__}: {err}")
        return answer
    if not wrapper_sha:
        answer["why"].append("no key of the wrapper: no commit of it to key")
        return answer
    try:
        pin = _content(WRAPPER, "scripts/playwright_pin.txt", wrapper_sha, get)
        wparts = {"core": answer["core"], "wrapper": wrapper_sha,
                  "packages": resolved(wrapper_requirement_sets(_content(WRAPPER, "pyproject.toml", wrapper_sha, get), pin), run)}
        answer["parts"]["wrapper"], answer["wrapper"] = wparts, digest(wparts)
    except Exception as err:
        answer["why"].append(f"no key of the wrapper: {type(err).__name__}: {err}")
    return answer


def api_heads(get):
    """What `git ls-remote --heads` of the wrapper's repository says about one branch, asked to the API: the input of the chooser."""
    def ask(branch: str) -> str:
        refs = get(f"{API}/repos/{WRAPPER}/git/matching-refs/heads/{urllib.parse.quote(branch)}")
        return "".join(f"{ref['object']['sha']}\t{ref['ref']}\n" for ref in refs)
    return ask


def api_compare(get):
    """(behind, ahead) of a branch of the wrapper's repository against its main, asked to the API: the other input of the chooser."""
    def ask(main_sha: str, twin_sha: str) -> tuple[int, int]:
        answer = get(f"{API}/repos/{WRAPPER}/compare/{main_sha}...{twin_sha}")
        return int(answer["behind_by"]), int(answer["ahead_by"])
    return ask


def tried_wrapper(event: str, ref_type: str, head_ref: str, line_file: str, body: str, get) -> tuple[str, str]:
    """(sha, "") of the wrapper's main where the round tries it, else ("", why there is no key of the wrapper)."""
    try:
        branch, sha, _, _ = chooser.resolve_wrapper_shas(event, body, ls_remote=api_heads(get), ref_type=ref_type, head_ref=head_ref,
                                                         line_file=line_file, compare=api_compare(get))
    except Exception as err:
        return "", f"no key of the wrapper: its commit could not be read ({type(err).__name__}: {err})"
    if branch != chooser.WRAPPER_DEFAULT_REF:
        return "", (f"no key of the wrapper: this round tries its branch `{branch}`, the queue and a push to main try "
                    f"`{chooser.WRAPPER_DEFAULT_REF}`")
    return sha, ""


def main(argv: list[str] | None = None, get=None, run=subprocess.run) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for flag in ("--images", "--event", "--ref", "--ref-type", "--head-ref", "--line-file", "--dir"):
        parser.add_argument(flag, required=True)
    args = parser.parse_args(argv)
    record = args.event in ("pull_request", "merge_group")
    sha = ""
    if record or (args.event == "push" and args.ref == "refs/heads/main"):
        token = os.environ.get("GH_TOKEN", "")
        ask = get or (lambda url: fetch(url, token))
        sha, why = tried_wrapper(args.event, args.ref_type, args.head_ref, args.line_file, os.environ.get("PR_BODY", ""), ask)
        answer = keys(Path(__file__).resolve().parents[1], Path(args.images), sha, ask, run)
        answer["why"] += [why] if why else []
    else:
        answer = {"core": "", "wrapper": "", "why": [f"a {args.event} of {args.ref} records no verdict and reuses none: no key"], "parts": {}}
    text = json.dumps(answer, indent=2, sort_keys=True)
    folder = Path(args.dir)
    (folder / "round-key.json").write_text(text, encoding="utf-8")
    for which in ("core", "wrapper"):
        if record and answer[which]:
            (folder / f"{which}-round.json").write_text(text, encoding="utf-8")
    for line in answer["why"]:
        print(line)
    print(json.dumps(answer["parts"], indent=2, sort_keys=True))
    print(f"key of the core: {answer['core'] or '(none)'}; key of the wrapper: {answer['wrapper'] or '(none)'}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as handle:
            handle.write(f"core={answer['core']}\nwrapper={answer['wrapper']}\n")
            if answer["wrapper"]:
                handle.write(f"keyed-sha={sha}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
