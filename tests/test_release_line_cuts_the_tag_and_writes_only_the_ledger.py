"""A release of a line is cut and recorded by the workflows: what `scripts/release_line.py` decides and what it refuses."""
from __future__ import annotations

import importlib.util
import io
import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("release_line", ROOT / "scripts" / "release_line.py")
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)

ASKS = dict(branch="release/77.x", sha="a" * 40, version="77.92.0", published={"77.91.0"}, wrapper_pin="77.92.0",
            tag_commit=None, tag_is_ancestor=False)


def test_a_new_number_with_its_proof_is_cut():
    assert rl.decide(**ASKS)[0] is True
    assert rl.decide(**{**ASKS, "tag_commit": "a" * 40})[0] is True


@pytest.mark.parametrize("changed", [
    {"published": {"77.92.0"}},
    {"wrapper_pin": "77.91.0"},
    {"wrapper_pin": None},
    {"tag_commit": "b" * 40, "tag_is_ancestor": True},
])
def test_a_commit_that_asks_for_nothing_cuts_nothing(changed):
    assert rl.decide(**{**ASKS, **changed})[0] is False


@pytest.mark.parametrize("changed", [
    {"branch": "release/78.x"},
    {"branch": "main"},
    {"tag_commit": "b" * 40},
])
def test_a_state_that_needs_a_person_is_refused(changed):
    with pytest.raises(rl.Refused):
        rl.decide(**{**ASKS, **changed})


def test_the_record_goes_to_the_line_the_tag_was_cut_from():
    pick = dict(version="77.92.0", default="main")
    assert rl.ledger_branch(**pick, on_default=False, on_line=True) == "release/77.x"
    assert rl.ledger_branch(**pick, on_default=True, on_line=True) == "main"
    assert rl.ledger_branch(**pick, on_default=False, on_line=False) == "main"


@pytest.mark.parametrize("names", [[], ["src/invisible_core/_version.py"], ["PUBLISHED.json", "src/invisible_core/seal.json"]])
def test_a_record_commit_that_is_not_the_record_is_refused(names):
    with pytest.raises(rl.Refused):
        rl.only_the_record(names)


def test_the_next_number_is_raised_once():
    text = "CORE_REVISION = 92\n_seal = 1\n"
    assert rl.next_version_text(text, "77.92.0") == "CORE_REVISION = 93\n_seal = 1\n"
    assert rl.next_version_text(text, "77.91.0") == text


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t", *args], cwd=cwd,
                          capture_output=True, text=True, check=True).stdout


def test_the_record_commit_lands_on_the_head_of_a_line_that_moved(tmp_path, monkeypatch, capsys):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    _git(tmp_path, "init", "--quiet", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "--quiet", str(origin), str(work))
    (work / "src" / "invisible_core").mkdir(parents=True)
    (work / rl.VERSION_FILE).write_bytes(b"CORE_REVISION = 92\n")
    (work / rl.LEDGER).write_text(json.dumps({"released": [{"version": "78.93.0"}]}, indent=1), encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "base")
    _git(work, "push", "--quiet", "origin", "HEAD:main")
    (work / "tagged").write_text("t")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "tagged")
    tagged = _git(work, "rev-parse", "HEAD").strip()
    (work / "later").write_text("l")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "later")
    _git(work, "push", "--quiet", "origin", "HEAD:release/77.x")
    _git(work, "checkout", "--quiet", "--detach", tagged)
    (work / rl.LEDGER).write_text(json.dumps({"released": [{"version": "77.92.0"}, {"version": "78.93.0"}]}, indent=1),
                                  encoding="utf-8")
    monkeypatch.chdir(work)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "t")
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "t")
    assert rl.main(["ledger", "--default", "main"]) == 0
    assert "branch=release/77.x" in capsys.readouterr().out
    assert _git(work, "diff", "--name-only", "HEAD~1").split() == [rl.LEDGER, rl.VERSION_FILE]
    assert (work / "later").exists(), "the commit sits on the head of the line"
    assert (work / rl.VERSION_FILE).read_bytes() == b"CORE_REVISION = 93\n"


def _workflow(name):
    spec = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    spec["on"] = spec.pop(True, spec.get("on"))
    return spec


def test_the_tag_is_cut_last_on_the_commit_that_was_verified_and_uploaded():
    workflow = _workflow("publish.yml")
    # Only a push of a release line (or a run by hand) publishes: a tag starts nothing.
    assert workflow["on"]["push"] == {"branches": ["release/**"]}
    job = workflow["jobs"]["release"]
    assert job["needs"] == ["already-published", "gate", "on-index"]
    assert job["if"] == "${{ !cancelled() && !inputs.dry_run && needs.on-index.result == 'success' }}", \
        "the tag can be cut before the index serves the signed files, or by a dry run"
    assert job["permissions"] == {"contents": "write"}
    step = job["steps"][-1]
    assert step["env"]["SHA"] == "${{ needs.already-published.outputs.sha }}"
    run = step["run"]
    assert 'TAG="v$VERSION"' in run and '--target "$SHA"' in run
    assert '"$at" != "$SHA"' in run, "a tag already on another commit is not refused"
    # Releases are immutable: a draft with the files, published once.
    assert run.index("--draft --target") < run.index("--draft=false")


def test_publish_asks_the_line_for_the_number_and_records_with_the_script():
    text = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    assert "release_line.py ledger" in text
    steps = yaml.safe_load(text)["jobs"]["gate"]["steps"]
    asked = next(step for step in steps if step.get("id") == "asked")
    assert 'release_line.py decide --branch "$GITHUB_REF_NAME"' in asked["run"]
    engine = next(step for step in steps if step.get("id") == "engine")
    assert engine["if"] == "steps.asked.outputs.asked == 'yes'"
    assert 'tag != "firefox-" + version.split(".")[0]' in engine["run"], "the number is not held to the engine's"


# EVERY PLACE OF THE REPOSITORY THAT WRITES A REF OF THE REMOTE, read from the files. A new one is red until it is listed here with
# where it goes: neither line, release/* nor engine/*, takes a push of a workflow or a script. A variable defeats a search for the
# name of a branch, so the list is of the commands, not of the names.
_WRITES_A_REF = (
    r"\bgit\b(?![^\n]*\bstash\b)[^\n]*?(?<![\w-])push(?![\w:-])",       # a shell line
    r"""['"]git['"]\s*,[^\n\]]*?['"]push['"]""",                          # an argument list
    r"""\bgit\(\s*['"]push['"]""",                                          # the wrappers of the scripts
    r"git/refs|createRef|updateRef|\bgh\s+repo\s+sync\b",                  # the API
)


def _ref_writes(text: str) -> list[str]:
    lines = re.sub(r"\\\r?\n\s*", " ", text).splitlines()
    return [line.strip() for line in lines if not line.lstrip().startswith("#") and any(re.search(p, line) for p in _WRITES_A_REF)]


@pytest.mark.parametrize("line", [
    'git push origin "HEAD:refs/heads/release/79.x"',
    'if ! git push -f origin "HEAD:refs/heads/$BRANCH"; then',
    "git -C dir -c a=b push origin engine/firefox-80",
    "git \\\n  push origin HEAD:release/79.x",
    'subprocess.run(["git", "push", "origin", target])',
    'must(["git", "-C", root, "push"])',
    'git("push", "--quiet", "origin", line)',
    "gh api repos/o/r/git/refs -f ref=refs/heads/release/79.x",
    "gh repo sync o/r --branch release/79.x",
])
def test_a_write_of_a_ref_is_seen_however_it_is_spelled(line):
    assert _ref_writes(line), line


@pytest.mark.parametrize("line", [
    'git("stash", "push", "--quiet", "--", LEDGER)',
    "  push:",
    'if event == "push":',
    "# git push origin release/79.x",
])
def test_what_writes_no_ref_is_not_counted(line):
    assert _ref_writes(line) == [], line


def test_no_workflow_and_no_script_pushes_to_a_line():
    found = []
    for folder in (".github", "scripts"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.suffix in (".yml", ".yaml", ".py", ".sh", ".js", ".ps1") and not path.name.startswith("test_"):
                found += [(path.relative_to(ROOT).as_posix(), line) for line in _ref_writes(path.read_text(encoding="utf-8"))]
    assert found == [
        (".github/workflows/publish.yml", 'if ! git push -f origin "HEAD:refs/heads/$LEDGER_BRANCH"; then'),
        ("scripts/release_proof.py",
         """push = shlex.split(args.push) if args.push else ["git", "push", "origin", f"HEAD:refs/heads/{facts['branch']}"]"""),
        ("scripts/release_proof.py", 'ap.add_argument("--push", help="the command that pushes the branch, when it is not `git push`")'),   # words
    ]
    steps = yaml.safe_load((ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8"))["jobs"]["upload"]["steps"]
    push = next(step["run"] for step in steps if step.get("name") == "push the ledger entry")
    assert [line.strip() for line in push.splitlines() if "LEDGER_BRANCH=" in line] == ['LEDGER_BRANCH="ledger/$VERSION"']


@pytest.mark.parametrize("branch", ["release/79.x", "engine/firefox-80", "HEAD"])
def test_the_proof_is_not_pushed_to_a_line(monkeypatch, branch):
    """release_proof.py pushes the branch it runs on, so it refuses to run on a line."""
    spec = importlib.util.spec_from_file_location("release_proof", ROOT / "scripts" / "release_proof.py")
    proof = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proof)
    monkeypatch.chdir(ROOT)
    answers = {("rev-parse", "--abbrev-ref", "HEAD"): branch}
    monkeypatch.setattr(proof, "git", lambda *args: answers.get(args, ""))
    with pytest.raises(proof.Stop, match="run it on the branch of the release pull request"):
        proof.preflight(None)


def test_the_record_leaves_by_a_pull_request_that_a_person_opens():
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8"))["jobs"]
    step = next(step for step in jobs["upload"]["steps"] if step.get("name") == "push the ledger entry")
    run = step["run"]
    assert 'gh pr create -R $REPO --base $BRANCH --head $LEDGER_BRANCH' in run and "$GITHUB_STEP_SUMMARY" in run, run
    assert "curl" not in run and "/pulls" not in run and "secrets." not in str(step), run
    assert jobs["upload"]["permissions"] == {"id-token": "write", "contents": "write", "actions": "read"}


def test_a_change_the_record_commit_would_leave_behind_stops_it(tmp_path, monkeypatch, capsys):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    _git(tmp_path, "init", "--quiet", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "--quiet", str(origin), str(work))
    (work / rl.LEDGER).write_text(json.dumps({"released": []}), encoding="utf-8")
    (work / "other").write_text("o")
    _git(work, "add", "-A")
    _git(work, "commit", "--quiet", "-m", "base")
    _git(work, "push", "--quiet", "origin", "HEAD:main")
    (work / rl.LEDGER).write_text(json.dumps({"released": [{"version": "77.92.0"}]}), encoding="utf-8")
    (work / "other").write_text("changed by the run")
    monkeypatch.chdir(work)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert rl.main(["ledger", "--default", "main"]) == 1
    assert "may touch" in capsys.readouterr().out


@pytest.mark.parametrize("row, published, code", [
    ({"pr": "oss-invisible/x#0"}, [], 1),
    ({"pr": "oss-invisible/x#5", "replaced": {"pr": "oss-invisible/x#0"}}, [], 1),
    ({"pr": "oss-invisible/x#10"}, [], 0),
    ({"pr": "oss-invisible/x#0"}, ["77.66.0"], 0),
])
def test_no_tag_is_cut_while_a_row_of_the_register_has_no_number(tmp_path, monkeypatch, capsys, row, published, code):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(rl, "tree_version", lambda: "77.66.0")
    monkeypatch.setattr(rl, "git", lambda *args, **kw: "")
    monkeypatch.setattr(rl, "wrapper_pin", lambda: "77.66.0")
    (tmp_path / "ci").mkdir()
    (tmp_path / "ci" / "regressions.json").write_text(json.dumps([{"test": "tests/test_x.py::test_x", **row}]), encoding="utf-8")
    (tmp_path / "PUBLISHED.json").write_text(json.dumps({"released": [{"version": v} for v in published]}), encoding="utf-8")
    assert rl.main(["decide", "--branch", "release/77.x", "--sha", "a" * 40]) == code
    out = capsys.readouterr().out
    assert ("tag=v77.66.0" in out) == (code == 0 and not published), out
    assert ("`#0`" in out) == (code == 1), out


# The next release of the core is red while a package is left on an older core of the same engine. The index is a double: what
# it serves is written here, and `followed` reads it as it reads the real one.
PACKAGES = ("invisible-playwright", "invisible-selenium", "invisible-puppeteer")


def _files(*yanked):
    return [{"yanked": y} for y in (yanked or (False,))]


def _pyproject(name, *requires, extra=()):
    return '[project]\nname = "%s"\ndependencies = %s\n[project.optional-dependencies]\ntest = %s\n' % (
        name, json.dumps(list(requires)), json.dumps(list(extra)))


#: The public repositories of the organization as `followed` reads them: the pyproject.toml of each, None where there is none.
REPOSITORIES = {
    "playwright": _pyproject("invisible-playwright", "invisible-core==79.2.0"),
    "selenium": _pyproject("invisible-selenium", "selenium>=4", "invisible_core==79.2.0"),
    "puppeteer": _pyproject("invisible-puppeteer", "invisible-core==79.2.0"),
    "core": '[project]\nname = "invisible-core"\ndynamic = ["version"]\ndependencies = ["requests"]\n',
    "playwright_mcp": _pyproject("invisible-playwright-mcp", "invisible-playwright", extra=["invisible-core==79.2.0"]),
    "dots": '[tool.ruff]\nline-length = 1\n',
    "firefox_antidetect_patch": None,
}


def _github(monkeypatch, repositories):
    """`gh api` answers for the organization from `repositories` ({name: pyproject.toml, None, or an Exception that is the
    error GitHub gives}); `None` for the whole table is a listing that fails. Every other program runs."""
    real = rl.subprocess.run

    def run(command, *args, **kwargs):
        if command[:2] != ["gh", "api"]:
            return real(command, *args, **kwargs)
        path = next(word for word in command if word.startswith(("orgs/", "repos/")))
        if path.startswith("orgs/oss-invisible/repos?"):
            if repositories is None:
                return SimpleNamespace(returncode=1, stdout="", stderr="gh: Server Error (HTTP 500)")
            return SimpleNamespace(returncode=0, stdout="".join(name + "\n" for name in repositories), stderr="")
        said = repositories[path.split("/")[2]]
        if said is None:
            return SimpleNamespace(returncode=1, stdout="", stderr="gh: Not Found (HTTP 404)")
        if isinstance(said, Exception):
            return SimpleNamespace(returncode=1, stdout="", stderr=str(said))
        return SimpleNamespace(returncode=0, stdout=said, stderr="")

    monkeypatch.setattr(rl.subprocess, "run", run)


def _index(monkeypatch, core, packages, repositories=REPOSITORIES):
    """core: {version: files}. packages: {name: {version: (files, requires_dist)}}."""
    _github(monkeypatch, repositories)
    served = {"invisible-core": {"releases": core}}
    for name, versions in packages.items():
        served[name] = {"releases": {v: files for v, (files, _) in versions.items()}}
        for version, (_, requires) in versions.items():
            served[f"{name}/{version}"] = {"info": {"requires_dist": requires}}
    asked = []

    def urlopen(url, timeout):
        key = url.removeprefix("https://pypi.org/pypi/").removesuffix("/json")
        asked.append(key)
        if key not in served:
            raise OSError("HTTP Error 404: Not Found")
        return io.BytesIO(json.dumps(served[key]).encode())

    monkeypatch.setattr(rl.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(rl, "PAUSE", 0)
    return asked


def _pinning(core_version, version="79.5.0"):
    return {version: (_files(), [f"invisible-core=={core_version}", "playwright>=1.55", 'pytest; extra == "dev"'])}


CORE = {"79.1.0": _files(), "79.2.0": _files(), "80.1.0": _files()}


def _followed(monkeypatch, capsys, core=CORE, version="79.3.0", repositories=REPOSITORIES, **changed):
    packages = {name: _pinning("79.2.0") for name in PACKAGES}
    packages.update({"invisible-" + short: value for short, value in changed.items()})
    asked = _index(monkeypatch, core, packages, repositories)
    code = rl.main(["followed", "--version", version])
    return code, capsys.readouterr().out, asked


def test_the_release_goes_on_when_the_three_packages_pin_the_core_before_it(monkeypatch, capsys):
    code, said, asked = _followed(monkeypatch, capsys)
    assert code == 0, said
    assert {f"{name}/79.5.0" for name in PACKAGES} <= set(asked)


def test_a_package_left_on_an_older_core_stops_the_next_release(monkeypatch, capsys):
    code, said, _ = _followed(monkeypatch, capsys, selenium=_pinning("79.1.0"))
    assert code == 1
    assert "invisible-selenium 79.5.0 pins invisible-core 79.1.0" in said
    assert "gh workflow run core-follow.yml -R oss-invisible/selenium -f expect=79.2.0" in said
    assert "invisible-playwright" not in said.split("::error::")[1]


@pytest.mark.parametrize("requires", [
    ["invisible-core>=79.1.0"],
    ["playwright>=1.55"],
    None,
])
def test_a_package_that_pins_no_core_stops_the_next_release(monkeypatch, capsys, requires):
    code, said, _ = _followed(monkeypatch, capsys, puppeteer={"79.5.0": (_files(), requires)})
    assert code == 1
    assert "invisible-puppeteer 79.5.0 does not pin invisible-core" in said


def test_the_newest_version_of_the_line_that_an_install_can_choose_is_the_one_read(monkeypatch, capsys):
    """A yanked version of a package is not what a user gets, a version of another engine is another line, and 79.10.0 is
    after 79.9.0."""
    versions = {"79.9.0": (_files(), ["invisible-core==79.1.0"]),
                "79.10.0": (_files(), ["invisible-core==79.2.0"]),
                "79.11.0": (_files(True, True), ["invisible-core==79.1.0"]),
                "79.12.0": ([], ["invisible-core==79.1.0"]),
                "80.1.0": (_files(), ["invisible-core==80.1.0"])}
    code, said, asked = _followed(monkeypatch, capsys, playwright=versions)
    assert code == 0, said
    assert "invisible-playwright/79.10.0" in asked


def test_a_yanked_core_is_not_one_a_package_has_to_follow(monkeypatch, capsys):
    code, said, _ = _followed(monkeypatch, capsys, core={**CORE, "79.2.0": _files(True, True)},
                              selenium=_pinning("79.1.0"))
    assert code == 0, said


def test_the_first_core_of_an_engine_has_no_core_before_it(monkeypatch, capsys):
    code, said, asked = _followed(monkeypatch, capsys, version="81.1.0")
    assert code == 0, said
    assert asked == ["invisible-core"]


@pytest.mark.parametrize("versions", [
    _pinning("80.1.0", "80.1.0"),                                                     # released on another engine only
    {"79.5.0": (_files(True, True), ["invisible-core==79.2.0"])},                     # every version of the line yanked
    {"79.5.0": ([], ["invisible-core==79.2.0"])},                                     # a version with no file left
])
def test_a_package_with_no_version_on_the_line_stops_the_next_release(monkeypatch, capsys, versions):
    code, said, _ = _followed(monkeypatch, capsys, puppeteer=versions)
    assert code == 1
    assert "invisible-puppeteer has no version on the line 79.x" in said


def test_an_index_that_was_not_read_stops_the_release(monkeypatch, capsys):
    _index(monkeypatch, CORE, {"invisible-playwright": _pinning("79.2.0")})
    assert rl.main(["followed", "--version", "79.3.0"]) == 1
    assert "invisible-selenium were not read from the index" in capsys.readouterr().out


def test_the_gate_of_a_publication_asks_it_before_the_upload_and_no_job_starts_the_packages():
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8"))
    asking = [s for s in workflow["jobs"]["gate"]["steps"] if "release_line.py followed" in str(s.get("run", ""))]
    assert len(asking) == 1
    assert asking[0]["if"] == ("steps.asked.outputs.asked == 'yes' && "
                               "(needs.already-published.outputs.present != 'yes' || (inputs.dry_run && inputs.replay))")
    assert asking[0]["run"] == 'python scripts/release_line.py followed --version "${{ needs.already-published.outputs.version }}"'
    assert asking[0]["env"] == {"GH_TOKEN": "${{ github.token }}"}   # it asks GitHub which repositories require the core
    assert "continue-on-error" not in asking[0]
    assert "follow" not in workflow["jobs"]
    assert not (ROOT / "scripts" / "ci_follow.py").exists()


# ---------------------------------------------------------------- the list of the packages is the one the repositories write

@pytest.mark.parametrize("version", ["79.3.0", "81.1.0"])   # any release, and the first of a line
@pytest.mark.parametrize("repositories,named", [
    ({**REPOSITORIES, "scrapy": _pyproject("invisible-scrapy", "Invisible_Core>=1")}, "invisible-scrapy"),
    ({**REPOSITORIES, "selenium": _pyproject("invisible-selenium", "selenium>=4")}, "invisible-selenium"),
    ({**REPOSITORIES, "puppeteer": None}, "invisible-puppeteer"),
], ids=["a package nobody listed", "a listed package that no longer requires it", "a listed repository with no pyproject"])
def test_a_list_of_packages_that_is_not_what_the_repositories_say_stops_the_release(monkeypatch, capsys, version, repositories, named):
    code, said, _ = _followed(monkeypatch, capsys, version=version, repositories=repositories)
    assert code == 1
    assert "PINNING" in said and named in said


@pytest.mark.parametrize("repositories", [
    None,
    {},
    {**REPOSITORIES, "dots": OSError("gh: Server Error (HTTP 500)")},
    {**REPOSITORIES, "dots": '[project]\nname = "dots"\ndynamic = ["dependencies"]\n'},
], ids=["the listing fails", "no repository listed", "one file is not read", "a list of dependencies that is not written"])
def test_repositories_that_were_not_read_stop_the_release(monkeypatch, capsys, repositories):
    code, said, _ = _followed(monkeypatch, capsys, repositories=repositories)
    assert code == 1
    assert "::error::" in said and "packages followed" not in said


# ---------------------------------------------------------------- the ways past the question of who followed

@pytest.mark.parametrize("requires", [
    ['invisible-core==79.2.0; sys_platform == "nowhere"'],                   # a pin no install ever applies
    ['invisible-core==79.2.0; extra == "dev"'],
    ["invisible-core==79.2.0", "Invisible_Core==79.1.0; python_version < '3'"],  # a second requirement of the same project
    ["invisible-core==79.2.0", "invisible.core>=1"],
    ["invisible-core==79.2.*"],
])
def test_a_pin_that_holds_nobody_does_not_count(monkeypatch, capsys, requires):
    code, said, _ = _followed(monkeypatch, capsys, puppeteer={"79.5.0": (_files(), requires)})
    assert code == 1
    assert "invisible-puppeteer 79.5.0 does not pin invisible-core" in said


@pytest.mark.parametrize("pin", ["79.999.0", "79.2.5", "80.1.0"])   # never published, no file left, another line
def test_a_pin_of_a_core_an_install_cannot_get_on_this_line_does_not_count(monkeypatch, capsys, pin):
    """A number higher than the last release is not a proof by itself: the index has to serve that core, not yanked, on this line."""
    code, said, _ = _followed(monkeypatch, capsys, core={**CORE, "79.2.5": []}, puppeteer=_pinning(pin))
    assert code == 1
    assert "invisible-puppeteer 79.5.0 pins invisible-core %s" % pin in said


@pytest.mark.parametrize("newer", ["79.6.0rc1", "79.6.0.dev1"])
def test_a_pre_release_that_followed_does_not_cover_the_version_an_install_takes(monkeypatch, capsys, newer):
    versions = {**_pinning("79.1.0"), newer: (_files(), ["invisible-core==79.2.0"])}
    code, said, _ = _followed(monkeypatch, capsys, puppeteer=versions)
    assert code == 1
    assert "invisible-puppeteer 79.5.0 pins invisible-core 79.1.0" in said


def test_a_post_release_is_what_an_install_takes(monkeypatch, capsys):
    versions = {**_pinning("79.2.0"), "79.5.0.post1": (_files(), ["invisible-core==79.1.0"])}
    code, said, _ = _followed(monkeypatch, capsys, puppeteer=versions)
    assert code == 1
    assert "invisible-puppeteer 79.5.0.post1 pins invisible-core 79.1.0" in said


@pytest.mark.parametrize("version", ["", "79", "v79.3.0", "79.3.0 "])
def test_a_version_the_road_did_not_name_is_not_the_first_of_a_line(monkeypatch, capsys, version):
    code, said, _ = _followed(monkeypatch, capsys, version=version, puppeteer=_pinning("79.1.0"))
    assert code == 1
    assert "is not a version of invisible-core" in said


def test_the_three_packages_that_pin_the_core_are_all_asked():
    assert rl.PINNING == {"invisible-playwright": "playwright", "invisible-selenium": "selenium", "invisible-puppeteer": "puppeteer"}


def _past_the_question(jobs):
    """What lets an upload go out although the question of who followed said no."""
    out = []
    gate, upload = jobs["gate"], jobs["upload"]
    if gate.get("continue-on-error") or any(s.get("continue-on-error") for s in gate["steps"] if "followed" in str(s.get("run", ""))):
        out.append("its red does not count")
    if "gate" not in upload.get("needs", []):
        out.append("the upload does not wait for the gate")
    if any(word in str(upload.get("if", "")) for word in ("always(", "failure(", "cancelled(", "success(")):
        out.append("the upload runs whatever the gate said")
    return out


def test_no_upload_goes_out_past_a_red_answer():
    def jobs():
        return yaml.safe_load((ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8"))["jobs"]

    assert _past_the_question(jobs()) == []
    for tamper, said in (
            (lambda j: j["gate"].update({"continue-on-error": True}), "its red does not count"),
            (lambda j: j["upload"].update({"needs": ["already-published"]}), "the upload does not wait for the gate"),
            (lambda j: j["upload"].update({"if": "always() && !inputs.dry_run"}), "the upload runs whatever the gate said")):
        broken = jobs()
        tamper(broken)
        assert said in _past_the_question(broken)
