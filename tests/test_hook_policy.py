"""The pre-push policy, driven against known-bad inputs.

The hook keeps three guards - the forbidden-name scan, the internal-disclosure
scan and the identity check - and every one of them spent time being a gate that
had only ever printed PASS. The name scanner returned a clean verdict over three
of the four surfaces a public repo publishes. A scanner that cannot be found
used to print a notice and let the push go. None of that was visible from the
outside, because a gate that does not run and a gate that passed produce the
same push.

So the policy takes its collaborators by injection - the interpreter, the runner
that spawns subprocesses, the environment, the refs on stdin - and every test
here drives it with one of them deliberately broken. Nothing spawns pytest,
nothing touches a network, and every assertion is about a decision the policy
made rather than about a string it happened to print.

What the hook does NOT run is asserted too: ruff, pytest, the core pin, the
English gate and the publish gate run on GitHub, and a key that still asks for
one of them is refused by name (`[tool.invisible.hooks]`, retired keys).

The one exception is the closing summary, which IS the product: it is what a
human reads before deciding the push was checked. Its failure mode is claiming
more than ran, so it is asserted as a claim, not as prose.
"""
from __future__ import annotations

import os
import subprocess
import textwrap
from pathlib import Path
from typing import Sequence

import pytest

from invisible_core import hooks

pytestmark = pytest.mark.unit

_NAME = "check_forbidden_names.py"
_DISCLOSURE = "check_internal_disclosure.py"

#: The repositories that run this hook. TWO since 2026-08-18, when
#: `invisible_firefox` was deleted: the GitHub repo is gone and so is the
#: checkout beside this one. The package is still on PyPI, unyanked, but nothing
#: here can read a tree that no longer exists.
#:
#: Defined UP HERE because the parametrised policy test below is decorated with
#: it, and a decorator argument is evaluated at import time. It used to sit next
#: to the stub tests at the bottom with the list spelled out a second time in the
#: decorator; one list is what stops the two from drifting.
#:
#: Dropping the dead name was not cosmetic. `_stub()` and the policy test both
#: `pytest.skip` as soon as ONE listed repo is missing, so the stale entry did
#: not shrink these checks, it disabled them: on 2026-08-18 the byte-comparison
#: of the surviving stubs was skipping on the workbench itself.
_SIBLINGS = ["invisible_core", "invisible_playwright"]

#: Named rather than inlined because writing them inline needs escapes, and the
#: first attempt at tests like these went through a shell heredoc where every
#: backslash-n became a real newline and the module stopped parsing. Constants
#: cost nothing and cannot be corrupted that way.
_A_BRANCH_PUSH ="refs/heads/main aaa refs/heads/main bbb" + chr(10)
_A_RANGE_PUSH = "refs/heads/main NEW refs/heads/main OLD" + chr(10)

#: A repository made with `workbench=False` has no scanner to find, and a scanner
#: that cannot be found refuses the push. A test that is about another gate, and
#: runs where there is no workbench, declares both scanners skipped.
_SCANNERS_SKIPPED = {"INVISIBLE_NAME_CHECK": "skip",
                     "INVISIBLE_DISCLOSURE_CHECK": "skip"}


class FakeRun:
    """Records every command and answers with a canned exit code.

    Keyed on WHAT was invoked - `pytest`, `check_forbidden_names.py`,
    `invisible_core.release` - rather than on a substring of the joined argv. A
    substring match looked fine and was not: pytest's tmp_path is named after
    the running test, so `.../test_the_scan_gets_the_pushed_range_.../scripts/x.py`
    contains both "pytest" and "test_", and three tests silently matched
    commands that had nothing to do with what they were asserting.
    """

    def __init__(self, codes: dict[str, int] | None = None):
        self.calls: list[list[str]] = []
        self.codes = codes or {}

    @staticmethod
    def label(cmd: list[str]) -> str:
        """The script basename or the -m module name. Never a directory."""
        for part in cmd[1:]:
            if part == "-m":
                continue
            if part.endswith(".py"):
                return Path(part).name
            if not part.startswith("-"):
                return part
        return ""

    def __call__(self, cmd, cwd):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        return self.codes.get(self.label(cmd), 0)

    def ran(self, label: str) -> bool:
        return any(self.label(c) == label for c in self.calls)

    def call_for(self, label: str) -> list[str]:
        matches = [c for c in self.calls if self.label(c) == label]
        assert matches, f"{label} was never invoked; ran {[self.label(c) for c in self.calls]}"
        return matches[0]


def make_repo(tmp_path: Path, *, block: str | None = "identity = true",
              workbench: bool = True, untested: "Sequence[str]" = ()) -> Path:
    """A checkout at the real depth, with the workbench two levels above it.

    The depth matters: the policy finds the maintainer scripts two levels above
    the repository's MAIN checkout, which for a repository made here is `root`
    itself, so `<root>/../../scripts`. A test that flattened the layout would
    never exercise the lookup. A worktree placed somewhere else is
    `_a_worktree_of`.
    """
    root = tmp_path / "release" / "pkg"
    root.mkdir(parents=True)
    # A real repository, because the identity check runs IN-PROCESS and asks git
    # about the pushed commits, and the workbench lookup asks git for the main
    # checkout. Nothing is committed, so there is no history to judge.
    subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True,
                   env=hooks.outside_the_hook(dict(os.environ)))
    body = "[project]\nname = \"pkg\"\nversion = \"1.0\"\n"
    if block is not None:
        body += "\n[tool.invisible.hooks]\n" + textwrap.dedent(block) + "\n"
    (root / "pyproject.toml").write_text(body, encoding="utf-8")

    if workbench:
        scripts = tmp_path / "scripts"
        scripts.mkdir(exist_ok=True)
        for name in (_NAME, _DISCLOSURE):
            (scripts / name).write_text("import sys; sys.exit(0)\n", encoding="utf-8")
            if name not in untested:
                (scripts / f"test_{name}").write_text("import sys; sys.exit(0)\n",
                                                      encoding="utf-8")
    return root


def run_policy(root: Path, *, refs: str = "", run=None, **env):
    run = run if run is not None else FakeRun()
    code = hooks.main(root=root, push_refs=refs, run=run, env=env, python="PY")
    return code, run


# ------------------------------------------------------------ the declaration

def test_a_repo_that_declares_no_policy_is_refused_rather_than_defaulted(tmp_path, capsys):
    """The failure a default would hide.

    Defaulting here means every gate's on/off state is decided by whoever wrote
    the default, for a repository that never said what it wanted. Get it wrong
    in the permissive direction and the push goes out unchecked while printing
    the same thing a checked push prints. That is the exact shape of every
    incident this module exists because of, so the absent block is a refusal.
    """
    root = make_repo(tmp_path, block=None)
    code, run = run_policy(root)
    assert code == 1
    assert run.calls == [], "a gate ran before the policy was even known"
    assert "no [tool.invisible.hooks] block" in capsys.readouterr().err


def test_a_pyproject_that_does_not_parse_is_refused(tmp_path, capsys):
    root = make_repo(tmp_path)
    (root / "pyproject.toml").write_text("[project\nbroken", encoding="utf-8")
    code, _ = run_policy(root)
    assert code == 1
    assert "does not parse" in capsys.readouterr().err


def test_a_misspelt_key_is_named_rather_than_ignored(tmp_path, capsys):
    """`identty = false` reads, to its author, as "the identity check is off here".

    Nothing consults that key, so the check would run anyway - the harmless
    direction. The other direction of the same mistake is a gate that silently
    does not run, and neither direction is legible from the outside, which is
    the property this whole module exists to restore. So the typo is named.
    """
    root = make_repo(tmp_path, block="identty = false")
    with pytest.raises(hooks.HookConfigError, match="identty"):
        hooks.hook_config(root)
    assert run_policy(root)[0] == 1
    assert "nothing reads" in capsys.readouterr().err


@pytest.mark.parametrize("repo", _SIBLINGS)
def test_every_repo_that_uses_this_hook_declares_its_policy(repo):
    """The declaration is the only per-repo part left, so it is the only part
    that can go missing. Read from the workbench when it is there; skipped in an
    installed copy, which has no sibling repositories."""
    here = Path(__file__).resolve().parents[2] / repo / "pyproject.toml"
    if not here.is_file():
        pytest.skip("not the workbench - the sibling repos are not here")
    cfg = hooks.hook_config(here.parent)       # raises on a key the policy refuses
    assert cfg["identity"] is True, (
        f"{repo} switches the identity check off: a push of a private address "
        f"is public for as long as GitHub keeps the object.")


# ----------------------------------------------------------- the source of the policy

def test_the_policy_source_never_suggests_bypassing_the_hook():
    """The policy's source is read by the person whose push was just refused, so
    it may not name the flag that skips the hook. The stub's comments follow the
    same rule when both stubs change together."""
    path = Path(__file__).resolve().parents[1] / "src" / "invisible_core" / "hooks.py"
    if not path.is_file():
        pytest.skip("not a source checkout")
    assert "no-verify" not in path.read_text(encoding="utf-8")


# ------------------------------------------------------------ the workbench lookup

def _git_in(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t",
                    *args], check=True, capture_output=True,
                   env=hooks.outside_the_hook(dict(os.environ)))


def _a_worktree_of(root: Path, tmp_path: Path) -> Path:
    """A worktree of `root`, made where worktrees get made: NOT beside it.

    Two levels above it there is no `scripts/`, so a policy that measures from
    the tree being pushed finds nothing there, and one that measures from the
    main checkout finds the workbench `make_repo` built.
    """
    _git_in(root, "add", "-A")
    _git_in(root, "commit", "-qm", "c")
    wt = tmp_path / "elsewhere" / "wt-x" / "pkg"
    _git_in(root, "worktree", "add", "-q", "--detach", str(wt))
    assert not (wt.parent.parent / "scripts").exists(), "the layout proves nothing"
    return wt


def test_the_workbench_is_two_levels_above_the_main_checkout(tmp_path):
    root = make_repo(tmp_path)
    assert hooks.workbench_scripts(root).resolve() == (tmp_path / "scripts").resolve()


def test_from_a_worktree_the_workbench_is_still_the_main_checkouts(tmp_path):
    """The defect, measured on 2026-10-10 pushing from `<tmp>/wt-link/...`: the
    scanners were looked for in `<tmp>/scripts` and refused."""
    root = make_repo(tmp_path)
    wt = _a_worktree_of(root, tmp_path)
    assert hooks.workbench_scripts(wt).resolve() == (tmp_path / "scripts").resolve()


def test_a_push_from_a_worktree_runs_both_workbench_scanners(tmp_path, capsys):
    """The scanners were refused or printed SKIPPED in a line that reads like a
    normal one. Both have to RUN, and from the workbench of the main checkout."""
    root = make_repo(tmp_path)
    wt = _a_worktree_of(root, tmp_path)
    code, run = run_policy(wt)
    out = capsys.readouterr()
    assert code == 0, out.err
    for gate in (_NAME, _DISCLOSURE):
        assert run.ran(gate), f"{gate} did not run from a worktree"
        script = next(Path(part) for part in run.call_for(gate) if part.endswith(gate))
        assert script.resolve() == (tmp_path / "scripts" / gate).resolve()
    skipped = out.out.partition("SKIPPED:")[2].splitlines()[0] if "SKIPPED:" in out.out else ""
    for label in ("name scan", "disclosure scan"):
        assert label not in skipped, f"the summary still says {label} was skipped"


def test_the_lookup_asks_about_its_argument_not_the_hooks_git_dir(tmp_path, monkeypatch):
    """git hands a hook an absolute GIT_DIR. Inherited, it answers about THAT
    repository whatever `-C` says. Here it names a decoy with no workbench."""
    root = make_repo(tmp_path)
    wt = _a_worktree_of(root, tmp_path)
    decoy = tmp_path / "decoy" / "a" / "b"
    decoy.mkdir(parents=True)
    _git_in(decoy, "init", "-q")
    monkeypatch.setenv("GIT_DIR", str(decoy / ".git"))
    assert hooks.workbench_scripts(wt).resolve() == (tmp_path / "scripts").resolve()


def test_with_no_repository_the_anchor_is_the_tree_itself(tmp_path, monkeypatch):
    """No answer from git is not a guess: it is what every checkout used before,
    and the gates that need a script already refuse or say they skipped."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    folder = tmp_path / "a" / "b" / "c"
    folder.mkdir(parents=True)
    assert hooks.workbench_scripts(folder) == folder.parent.parent / "scripts"


def test_the_wiring_helper_needs_no_workbench(tmp_path):
    """The helper judges the stub and the declaration only, so it works in a
    repository that has no workbench, and in one whose pyproject still carries
    the retired keys with their off values."""
    from invisible_core.testing import assert_pre_push_policy_is_wired

    repo = _git_repo(tmp_path, "#!/bin/sh\nexec python -c \"from invisible_core.hooks "
                               "import main; main()\"\n")
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "pkg"\nversion = "1.0"\n\n[tool.invisible.hooks]\n'
        'pytest = false\npin = false\nrelease_tags = []\n', encoding="utf-8")
    (repo / ".gitattributes").write_text(".githooks/** text eol=lf\n", encoding="utf-8")
    assert_pre_push_policy_is_wired(repo)


def test_the_wiring_helper_fails_on_a_declaration_that_asks_for_a_check_that_no_longer_runs(tmp_path):
    from invisible_core.testing import assert_pre_push_policy_is_wired

    repo = _git_repo(tmp_path, "#!/bin/sh\nexec python -c \"from invisible_core.hooks "
                               "import main; main()\"\n")
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "pkg"\nversion = "1.0"\n\n[tool.invisible.hooks]\n'
        'pytest = true\n', encoding="utf-8")
    (repo / ".gitattributes").write_text(".githooks/** text eol=lf\n", encoding="utf-8")
    with pytest.raises(hooks.HookConfigError, match="pytest"):
        assert_pre_push_policy_is_wired(repo)


@pytest.mark.parametrize("gate,label", [(_NAME, "name scanner"),
                                        (_DISCLOSURE, "internal-disclosure")])
def test_a_gate_with_no_cases_at_all_is_refused(tmp_path, capsys, gate, label):
    """Only THIS gate loses its cases, so only this gate can produce the refusal.

    Stripping both let a test about one scanner pass on the other scanner's
    refusal: removing one requirement entirely changed nothing about whether
    this test was green.
    """
    root = make_repo(tmp_path, untested=[gate])
    code, _ = run_policy(root)
    assert code == 1
    err = capsys.readouterr().err
    assert "unverified" in err and f"the {label} gate" in err


# ------------------------------------------------------------------- the names

_SCANNER_CASES = [
    pytest.param("INVISIBLE_NAME_CHECK", _NAME, "forbidden-name scanner",
                 "INVISIBLE_DISCLOSURE_CHECK", id="name"),
    pytest.param("INVISIBLE_DISCLOSURE_CHECK", _DISCLOSURE,
                 "internal-disclosure scanner", "INVISIBLE_NAME_CHECK",
                 id="disclosure"),
]


@pytest.mark.parametrize("variable,script,what,other", _SCANNER_CASES)
def test_a_scanner_missing_from_the_workbench_refuses_the_push(
        tmp_path, capsys, variable, script, what, other):
    """The variable is unset and the workbench has no such scanner: the scan
    cannot run, and a scan that cannot run is not a pass. It used to print a
    notice and let the push go out, with the scan listed as skipped.

    The other scanner is declared skipped so that the refusal under test is the
    only one that can fire."""
    root = make_repo(tmp_path, workbench=False)
    code, run = run_policy(root, **{other: "skip"})
    assert code == 1, "a push went out with no scanner to scan it"
    assert not run.ran(script)
    captured = capsys.readouterr()
    assert "push proceeding" not in captured.out
    err = captured.err
    looked_in = hooks.workbench_scripts(root) / script
    assert "REFUSED" in err and f"the {what} is not reachable" in err
    assert str(looked_in) in err, "the refusal does not say where it looked"
    assert f"Set {variable} to the path of {script}" in err, err
    assert "put the workbench where the walk finds it" in err, err
    assert f"{variable}=skip states on the record" in err, err
    assert "a skip override prints a warning" in err, "the rule is not named"


@pytest.mark.parametrize("variable,script,what,other", _SCANNER_CASES)
def test_a_scanner_found_in_the_workbench_runs(tmp_path, capsys, variable, script,
                                               what, other):
    """The found case: nothing refuses and nothing is skipped."""
    root = make_repo(tmp_path)
    code, run = run_policy(root)
    assert code == 0, capsys.readouterr().err
    assert run.ran(f"test_{script}") and run.ran(script)
    line = [row for row in capsys.readouterr().out.splitlines()
            if "push proceeding" in row][0]
    claimed, _, declared = line.partition("(SKIPPED:")
    assert "names" in claimed and "internals" in claimed, line
    assert "scan" not in declared, line


@pytest.mark.parametrize("variable,script,what,other", _SCANNER_CASES)
def test_a_scanner_the_variable_names_runs_from_there(tmp_path, variable, script,
                                                      what, other):
    """The variable wins over the workbench: with no workbench at all, the
    scanner it names is the one that runs."""
    root = make_repo(tmp_path, workbench=False)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / script).write_text("", encoding="utf-8")
    (elsewhere / f"test_{script}").write_text("", encoding="utf-8")
    code, run = run_policy(root, **{variable: str(elsewhere / script), other: "skip"})
    assert code == 0
    assert run.ran(script)


@pytest.mark.parametrize("variable,script,what,other", _SCANNER_CASES)
def test_skipping_a_scanner_is_a_warning_and_a_declared_skip(
        tmp_path, capsys, variable, script, what, other):
    """What `=skip` is for: a clone outside the workbench says, on the record,
    that this push goes out unscanned. A warning, a declared skip, no run."""
    root = make_repo(tmp_path, workbench=False)
    code, run = run_policy(root, **{variable: "skip", other: "skip"})
    assert code == 0
    assert not run.ran(script)
    out = capsys.readouterr().out
    assert f"WARNING: {variable}=skip" in out
    line = [row for row in out.splitlines() if "push proceeding" in row][0]
    claimed = line.split("(SKIPPED:")[0]
    assert "names" not in claimed and "internals" not in claimed, line
    assert "name scan" in line.split("(SKIPPED:")[1], line
    assert "disclosure scan" in line.split("(SKIPPED:")[1], line


def test_a_scanner_that_was_configured_and_is_missing_is_a_refusal(tmp_path, capsys):
    """Setting the variable is somebody saying "run this". Not finding it then
    is a broken gate, not an absent one, and the two must not look alike."""
    root = make_repo(tmp_path, workbench=False)
    code, _ = run_policy(root, INVISIBLE_NAME_CHECK=str(tmp_path / "nowhere.py"))
    assert code == 1
    err = capsys.readouterr().err
    assert "REFUSED" in err and "points at nothing" in err


def test_a_disclosure_scanner_that_was_configured_and_is_missing_is_a_refusal(
        tmp_path, capsys):
    root = make_repo(tmp_path, workbench=False)
    code, _ = run_policy(root, INVISIBLE_NAME_CHECK="skip",
                         INVISIBLE_DISCLOSURE_CHECK=str(tmp_path / "nowhere.py"))
    assert code == 1
    err = capsys.readouterr().err
    assert "REFUSED" in err and "INVISIBLE_DISCLOSURE_CHECK is set but points" in err


def test_a_red_scanner_stops_an_ordinary_branch_push(tmp_path):
    """Not release-tag-only, unlike the publish gate: a forbidden name is public
    as soon as the BRANCH lands, and a force-push does not take it back - GitHub
    keeps the object reachable by SHA."""
    root = make_repo(tmp_path)
    code, _ = run_policy(root, refs="refs/heads/main aaa refs/heads/main bbb\n",
                         run=FakeRun({_NAME: 1}))
    assert code == 1


def test_a_red_disclosure_scanner_refuses_the_push(tmp_path):
    """The twin of the name-scanner case above, and it was missing.

    Written because a mutation survived: replacing the `return rc` after the
    internal-disclosure gate with `pass` left the whole hook suite green, so
    the hook could run the gate, be told REFUSED, and push anyway. Running a
    gate and ignoring its verdict is worse than not running it, because the
    summary line then claims it ran."""
    root = make_repo(tmp_path)
    code, run = run_policy(root, refs=_A_BRANCH_PUSH,
                           run=FakeRun({_DISCLOSURE: 1}))
    assert code == 1, "a refused disclosure scan let the push through"
    assert run.ran(_DISCLOSURE)


def test_skipping_the_disclosure_scan_says_so(tmp_path, capsys):
    root = make_repo(tmp_path)
    code, run = run_policy(root, INVISIBLE_DISCLOSURE_CHECK="skip")
    assert code == 0
    assert not run.ran(_DISCLOSURE)
    out = capsys.readouterr().out
    assert "INVISIBLE_DISCLOSURE_CHECK=skip" in out
    assert "SKIPPED: disclosure scan" in out


def test_the_disclosure_scan_is_diff_scoped_when_a_range_exists(tmp_path):
    """Whole-corpus mode would fail on a long-standing phrase, and a gate that
    refuses things nobody just wrote is a gate people switch off."""
    root = make_repo(tmp_path)
    _, run = run_policy(root, refs=_A_RANGE_PUSH)
    call = run.call_for(_DISCLOSURE)
    assert "--range" in call and "OLD..NEW" in call


def test_skipping_the_scan_says_what_it_costs(tmp_path, capsys):
    root = make_repo(tmp_path)
    code, run = run_policy(root, INVISIBLE_NAME_CHECK="skip")
    assert code == 0
    assert not run.ran(_NAME)
    out = capsys.readouterr().out
    assert "INVISIBLE_NAME_CHECK=skip" in out
    assert "force-push does not remove it" in out
    assert "SKIPPED: name scan" in out


def test_the_scan_gets_the_pushed_range_when_git_supplies_one(tmp_path):
    """Commit messages are one of the four surfaces, and the surface ten of our
    own names went out on. They are only scannable with a range, and a range
    only exists when the hook is invoked by git."""
    root = make_repo(tmp_path)
    _, run = run_policy(root, refs="refs/heads/main NEW refs/heads/main OLD\n")
    call = run.call_for(_NAME)
    assert "--range" in call and "OLD..NEW" in call


def test_no_range_is_stated_out_loud_rather_than_passed_as_empty(tmp_path, capsys):
    """`--range ""` would scan nothing while looking like a message scan. With
    no range the policy scans files and says which surface it could not cover."""
    root = make_repo(tmp_path)
    _, run = run_policy(root, refs="")
    call = run.call_for(_NAME)
    assert "--range" not in call
    assert "COMMIT MESSAGES were not" in capsys.readouterr().out


# ----------------------------------------------------------------- the ranges

@pytest.mark.parametrize("refs,expected", [
    ("refs/heads/main NEW refs/heads/main OLD\n", "OLD..NEW"),
    # The remote has never seen this ref. With no repo to ask, the function
    # does not invent a range it cannot verify: it answers "".
    # The two real cases - with and without new commits - are tested at the end.
    ("refs/heads/f NEW refs/heads/f 0000000\n", ""),
    # A branch deletion pushes no content, so there is nothing to scan. Taking
    # it would build `X..0000000`, which git reads as a range going backwards.
    ("refs/heads/f 0000000 refs/heads/f OLD\n", ""),
    ("", ""),
])
def test_push_range(refs, expected):
    assert hooks.push_range(refs) == expected


# ----------------------------------------------------------- the publish gate


# --------------------------------------------------------- the closing summary

def test_the_summary_never_claims_a_gate_that_did_not_run(tmp_path, capsys):
    """The old closing line was `all tests green, pin matches, no forbidden
    names - push proceeding`, printed unconditionally in one of the three hooks
    and from a variable set in three places and read in none in another. It is
    the sentence a human reads before believing the push was checked.

    The scenario is "nothing ran": both scanners declared skipped and no refs on
    stdin, so not even the identity check has anything to read.
    """
    root = make_repo(tmp_path, workbench=False)
    code, _ = run_policy(root, **_SCANNERS_SKIPPED)
    assert code == 0
    line = [l for l in capsys.readouterr().out.splitlines() if "push proceeding" in l][0]
    # ⛔ A CLAIM LIVES BEFORE `(SKIPPED:`, AND ONLY THERE. Searching the whole
    # line conflates the two halves, which say opposite things: naming a gate in
    # the SKIPPED list is the honest disclosure this test exists to require, not
    # the false claim it exists to forbid. It read the whole line until
    # 2026-09-15 and survived only because no skip label happened to contain a
    # claim label.
    claimed = line.split("(SKIPPED:")[0]
    for absent in ("tests", "pin", "names", "publish", "language"):
        assert f"- {absent}" not in claimed and f", {absent}" not in claimed, (
            f"the summary claims {absent!r} ran: {line}")
    assert "NOTHING was checked" in claimed


def test_the_summary_lists_exactly_what_ran(tmp_path, capsys):
    root = make_repo(tmp_path)
    code, _ = run_policy(root, refs="x NEW refs/tags/v1.0 0000\n")
    assert code == 0
    line = [l for l in capsys.readouterr().out.splitlines() if "push proceeding" in l][0]
    ran = line.partition("push proceeding - ")[2].split(" (SKIPPED:")[0].split(", ")
    assert ran == ["names", "internals", "identity"], (
        "the summary does not list exactly the three guards that ran: " + line)
    assert "SKIPPED" not in line


# ------------------------------------------------------------------ the stubs
#
# `_SIBLINGS` is defined at the top of this module: the policy test above is
# parametrised on it, and a decorator runs at import time.


def _stub(repo: str) -> Path:
    p = Path(__file__).resolve().parents[2] / repo / ".githooks" / "pre-push"
    if not p.is_file():
        pytest.skip("not the workbench - the sibling repos are not here")
    return p


def test_every_repo_ships_the_same_stub():
    """The property the whole module buys, asserted as bytes.

    743 lines of shell across three files, 207 of 211 comparable lines identical
    between two of them, and nine of the eleven differences accidental. They
    diverged because a copy is the kind of thing you fix in whichever file
    happens to be open, and nothing anywhere compared them.

    Those counts are from the measurement that bought this test, when there were
    three stubs. `invisible_firefox` was deleted on 2026-08-18 and the property
    is unchanged for the two that remain: two copies of a shell script drift for
    exactly the same reason three did.
    """
    texts = {r: _stub(r).read_text(encoding="utf-8") for r in _SIBLINGS}
    distinct = set(texts.values())
    assert len(distinct) == 1, (
        "the pre-push stubs have diverged again:\n  " +
        "\n  ".join(f"{r}: {len(t.splitlines())} lines, "
                    f"{sum(1 for a, b in zip(t.splitlines(), texts['invisible_core'].splitlines()) if a != b)}"
                    f" lines differ from the core's" for r, t in texts.items()))


@pytest.mark.parametrize("repo", _SIBLINGS)
def test_the_stub_carries_no_policy(repo):
    """A stub that starts deciding things is three copies again, one commit at
    a time. It may find an interpreter and hand over stdin; the moment it names
    a gate, the divergence has somewhere to happen."""
    text = _stub(repo).read_text(encoding="utf-8")
    body = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    assert "invisible_core.hooks" in body, "the stub does not reach the policy"
    for token in ("pytest", "sync_core_pin", "check_forbidden_names",
                  "invisible_core.release", "verify-index", "INVISIBLE_PIN_CHECK",
                  "INVISIBLE_NAME_CHECK", "refs/tags"):
        assert token not in body, (
            f"{repo}'s stub decides something about {token!r}. That decision "
            f"now exists in three places and will be fixed in one of them.")


@pytest.mark.parametrize("repo", _SIBLINGS)
def test_the_stub_is_tracked_as_executable(repo):
    """git refuses to run a non-executable hook: it prints that it ignored it
    and exits 0, so the push succeeds with every gate inert. All three were
    tracked 100644, and it survived because core.fileMode is false on Windows."""
    from invisible_core.testing import assert_hook_is_executable

    assert_hook_is_executable(_stub(repo).parents[1])


# ------------------------------------------- the helpers, on known-bad clones
#
# Three assertions run in every repo that pins this package through
# `invisible_core.testing` (three repos when this was written, two since
# invisible_firefox was deleted 2026-08-18), which means one silent mistake in
# any of them disarms every suite that shares it at once. A gate that has only
# ever printed PASS is not a gate, and that goes double for one shared this
# widely - so each is driven here against a clone deliberately in the state it
# exists to catch.

def _git_repo(tmp_path: Path, hook_text: str = "x\n") -> Path:
    import subprocess
    repo = tmp_path / "clone"
    (repo / ".githooks").mkdir(parents=True)
    (repo / ".githooks" / "pre-push").write_text(hook_text, encoding="utf-8")
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "pkg"\nversion = "1.0"\n\n[tool.invisible.hooks]\n'
        'identity = true\n', encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
    return repo


def test_the_armed_helper_fails_on_a_clone_that_is_not_armed(tmp_path):
    """The state every fresh clone starts in, and the state two of the three
    repos had no way to notice they were in."""
    from invisible_core.testing import assert_hooks_are_armed

    repo = _git_repo(tmp_path)
    with pytest.raises(AssertionError, match="not armed"):
        assert_hooks_are_armed(repo)

    import subprocess
    subprocess.run(["git", "-C", str(repo), "config", "core.hooksPath", ".githooks"],
                   check=True, capture_output=True)
    assert_hooks_are_armed(repo)            # and it passes once armed


def test_the_executable_helper_fails_on_the_mode_git_ignores(tmp_path):
    """100644 is what all three were tracked as. git prints that it ignored the
    hook and exits 0, so the push succeeds with every gate inert."""
    import subprocess

    from invisible_core.testing import assert_hook_is_executable

    repo = _git_repo(tmp_path)
    subprocess.run(["git", "-C", str(repo), "update-index", "--chmod=-x",
                    ".githooks/pre-push"], capture_output=True)
    with pytest.raises(AssertionError, match="100644"):
        assert_hook_is_executable(repo)

    subprocess.run(["git", "-C", str(repo), "update-index", "--chmod=+x",
                    ".githooks/pre-push"], check=True, capture_output=True)
    assert_hook_is_executable(repo)


@pytest.mark.parametrize("stub,why", [
    ("#!/bin/sh\necho hello\n", "does not hand over"),
    # A stub that reaches the policy AND decides something itself is how three
    # copies come back, one commit at a time.
    ("#!/bin/sh\npython -m pytest -q\nexec python -c \"from invisible_core.hooks "
     "import main; main()\"\n", "decides something"),
])
def test_the_wiring_helper_fails_on_a_stub_that_is_not_one(tmp_path, stub, why):
    from invisible_core.testing import assert_pre_push_policy_is_wired

    with pytest.raises(AssertionError, match=why):
        assert_pre_push_policy_is_wired(_git_repo(tmp_path, stub))


# ------------------------------------------------ the ref new on the remote

def _repo_with_commits(tmp_path, n):
    """A repo with n commits and no remote: every commit is "new"."""
    import subprocess
    r = tmp_path / "r"
    r.mkdir()

    def run(*a):
        subprocess.run(["git", "-C", str(r), *a], check=True,
                       capture_output=True)

    run("init", "-q")
    run("config", "user.email", "t@t")
    run("config", "user.name", "t")
    for i in range(n):
        (r / ("f%d.txt" % i)).write_text("x")
        run("add", "-A")
        run("commit", "-qm", "c%d" % i)
    sha = subprocess.run(["git", "-C", str(r), "rev-list", "-1", "HEAD"],
                         capture_output=True, text=True).stdout.strip()
    return r, sha


def test_push_range_on_a_new_ref_is_one_token_that_git_diff_accepts(tmp_path):
    """ONE token, always. This is the defect that refused a release.

    This case used to return the string "<sha> --not --remotes": three tokens in
    one. The name scanner survived it, the disclosure gate handed it to
    `git diff` as a SINGLE revision and got "fatal: bad revision", and the hook
    refused the push over an error of its own. Measured 2026-08-11 pushing the
    tag v18.14.0, which could not go out.
    """
    import subprocess
    repo, sha = _repo_with_commits(tmp_path, 3)
    refs = "refs/heads/f %s refs/heads/f %s" % (sha, "0" * 40)

    rng = hooks.push_range(refs, repo)

    assert rng, "with new commits there has to be a range"
    assert len(rng.split()) == 1, (
        "push_range must return ONE token: %r has %d, and whoever receives it "
        "cannot know whether to split it" % (rng, len(rng.split())))
    out = subprocess.run(["git", "-C", str(repo), "diff", "--name-only", rng],
                         capture_output=True, text=True)
    assert out.returncode == 0, (
        "git diff refuses the range produced: %s" % out.stderr.strip())


def test_push_range_is_empty_when_the_commits_are_already_published(tmp_path):
    """A TAG on an already published commit: nothing new to read.

    This is the real case that blocked v18.14.0. The ref is new on the remote
    (remote sha all zeroes) but the COMMITS are not, so the right answer is "",
    and any range in its place refuses a legitimate push.
    """
    import subprocess
    repo, sha = _repo_with_commits(tmp_path, 2)
    subprocess.run(["git", "-C", str(repo), "update-ref",
                    "refs/remotes/origin/main", sha], check=True)
    refs = "refs/tags/v1.0.0 %s refs/tags/v1.0.0 %s" % (sha, "0" * 40)

    assert hooks.push_range(refs, repo) == "", (
        "the commits are already on a remote: there is nothing to scan, and "
        "saying so with an odd range makes the push be refused")


# ------------------------------------------------ what the hook hands a gate

_LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
             "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
             "GIT_PREFIX", "GIT_NAMESPACE")


def test_a_gate_the_hook_launches_is_not_told_which_repository_the_hook_is_about(
        tmp_path, monkeypatch):
    """git exports `GIT_DIR` and its siblings to a hook, and from a WORKTREE
    the value is absolute. A test suite the hook launches builds throwaway
    repositories with `git init`; with those variables inherited, its `init`,
    `add` and `commit` land in the hook's repository instead of the throwaway
    one. Measured 2026-09-14 on a refused push of this package: five test
    commits on the release branch, `core.bare = true` in the shared config and
    `origin/main` moved - all from a suite that thought it was working in
    `tmp_path`.

    EXECUTED through the real runner with a real child process: the child
    reports which of those variables it can see, and the answer has to be
    none of them. The runner is the one place the hook spawns anything, so it
    is the one place this can be true for every gate at once.

    Known-bad: drop the `env=` from `_subprocess_run` and inherit the
    environment again.
    """
    import json
    import os
    import subprocess
    import sys

    for name in _LOCATION:
        monkeypatch.setenv(name, str(tmp_path / "hook-repo" / ".git" / "worktrees" / "x"))
    monkeypatch.setenv("INVISIBLE_UNRELATED", "kept")
    report = tmp_path / "seen.json"
    code = hooks._subprocess_run(
        [sys.executable, "-c",
         "import json, os, sys; json.dump({k: v for k, v in os.environ.items() "
         "if k.startswith('GIT_') or k == 'INVISIBLE_UNRELATED'}, "
         "open(sys.argv[1], 'w'))", str(report)],
        tmp_path)
    assert code == 0
    seen = json.loads(report.read_text(encoding="utf-8"))

    leaked = sorted(k for k in seen if k in _LOCATION)
    assert leaked == [], (
        "the gate the hook launches is told which repository the hook is about, "
        "so its throwaway repositories are ours: %s" % leaked)
    assert seen.get("INVISIBLE_UNRELATED") == "kept", (
        "the runner drops more than the repository location, so a gate loses "
        "the environment it was configured with")
    assert set(hooks.HOOK_LOCATION_VARIABLES) == set(_LOCATION)
    # And the shape of the incident, with git itself: a throwaway `init` and
    # `commit` run through the runner while an absolute GIT_DIR names a decoy
    # repository must leave the decoy exactly as it was.
    decoy = tmp_path / "hook-repo"
    subprocess.run(["git", "init", "-q", str(decoy)], check=True, capture_output=True,
                   env={k: v for k, v in os.environ.items() if k not in _LOCATION})
    quiet = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                 GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    quiet = {k: v for k, v in quiet.items() if k not in _LOCATION}
    subprocess.run(["git", "-C", str(decoy), "commit", "-q", "--allow-empty", "-m", "decoy"],
                   check=True, capture_output=True, env=quiet)
    before = subprocess.run(["git", "-C", str(decoy), "rev-parse", "HEAD"],
                            check=True, capture_output=True, text=True, env=quiet).stdout
    monkeypatch.setenv("GIT_DIR", str(decoy / ".git"))
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "t" if "NAME" in name else "t@t")
    throwaway = tmp_path / "throwaway"
    assert hooks._subprocess_run(["git", "init", "-q", str(throwaway)], tmp_path) == 0
    assert hooks._subprocess_run(["git", "-C", str(throwaway), "commit", "-q",
                                  "--allow-empty", "-m", "c0"], tmp_path) == 0
    after = subprocess.run(["git", "-C", str(decoy), "rev-parse", "HEAD"],
                           check=True, capture_output=True, text=True, env=quiet).stdout
    assert after == before, "the throwaway commit landed in the hook's repository"
    assert (throwaway / ".git").is_dir(), "the throwaway repository was never made"


# ------------------------------------------- what the hook no longer runs
#
# Lint, the suite, the core pin, the English gate and the publish gate run on
# GitHub (ci.yml `tests`, the wrapper's tests.yml, publish.yml). The hook does
# not run them a second time, and a declaration that still asks for one is
# refused by name rather than believed.

#: Each retired key with an ON value, and a word of the refusal that says where
#: the check runs now. The first five are the known-bad inputs; the rest are the
#: other ways of writing "on" (`0` is not `false`, a bare string is not `[]`).
_RETIRED_ON = [
    ("pytest", "true", "ci.yml"),
    ("pin", "true", "core-on-index"),
    ("english", "true", "english"),
    ("lint", '"F821"', "ci.yml"),
    ("release_tags", '["v"]', "publish.yml"),
    ("pytest", "0", "ci.yml"),
    ("lint", "true", "ci.yml"),
    ("lint", '["F821", "F811"]', "ci.yml"),
    ("release_tags", '"v"', "publish.yml"),
    ("release_tags", "true", "publish.yml"),
]


@pytest.mark.parametrize("key,value,where", _RETIRED_ON)
def test_a_retired_key_with_an_on_value_is_refused_naming_the_key_and_where_it_runs_now(
        tmp_path, capsys, key, value, where):
    """`pytest = true` in a pyproject read, to its author, as "the suite runs
    before a push". It does not, so the declaration is refused: the message names
    the key, says the check now runs on GitHub and where, and says to set the off
    value or drop the key."""
    root = make_repo(tmp_path, block=f"{key} = {value}")
    with pytest.raises(hooks.HookConfigError) as refused:
        hooks.hook_config(root)
    assert key in str(refused.value) and where in str(refused.value), str(refused.value)
    code, run = run_policy(root)
    err = capsys.readouterr().err
    assert code == 1
    assert run.calls == [], "a gate ran although the declaration was refused"
    assert f"{key} = " in err and "GitHub" in err and where in err, err
    assert "or drop the key" in err, err


_RETIRED_OFF = [
    "pytest = false", "pin = false", "english = false", "lint = false",
    "release_tags = []", "release_tags = false",
    "pytest = false\npin = false\nenglish = false\nlint = false\nrelease_tags = []",
]


@pytest.mark.parametrize("block", _RETIRED_OFF)
def test_a_retired_key_with_its_off_value_is_accepted(tmp_path, block):
    """The wrapper pins an older core and writes these values now: its pyproject
    has to pass under both the old core and this one. Off keys are not in the
    returned declaration, because absent and off mean the same."""
    root = make_repo(tmp_path, block=block, workbench=False)
    assert hooks.hook_config(root) == {"identity": True}
    code, run = run_policy(root, **_SCANNERS_SKIPPED)
    assert code == 0
    assert run.calls == []


def test_an_absent_retired_key_means_off(tmp_path):
    root = make_repo(tmp_path, block="identity = true", workbench=False)
    assert hooks.hook_config(root) == {"identity": True}
    code, run = run_policy(root, **_SCANNERS_SKIPPED)
    assert code == 0
    assert run.calls == []


def test_identity_stays_a_live_key_that_defaults_to_on(tmp_path):
    assert hooks.hook_config(make_repo(tmp_path, block="release_tags = []"))["identity"] is True
    assert hooks.hook_config(make_repo(tmp_path / "off", block="identity = false"))["identity"] is False


def test_the_pre_push_of_this_repository_runs_no_test_and_no_check_that_github_runs(monkeypatch):
    """The real pyproject of this repository, through the real `main()`, with a
    runner that records every command: a push of a branch and a push of a
    release tag launch no pytest, no ruff, no build, no `invisible_core.release`
    and no `sync_core_pin`, and the English gate is not called either.

    Known-bad: the old pyproject said `pytest = true` (and `lint = "F821,F811,F601"`
    and `release_tags = ["v", "release-"]`), so `main()` ran `python -m pytest`, then
    ruff, then the publish gate on a tag."""
    from invisible_core import english

    repo = Path(__file__).resolve().parents[1]
    if not (repo / "pyproject.toml").is_file():
        pytest.skip("not a source checkout")
    english_calls = []
    monkeypatch.setattr(english, "main", lambda *a, **k: english_calls.append(a) or 0)
    for refs in ("refs/heads/main a refs/heads/main b\n",
                 "refs/tags/v9.9.9 a refs/tags/v9.9.9 " + "0" * 40 + "\n"):
        run = FakeRun()
        code = hooks.main(root=repo, push_refs=refs, run=run, env=dict(_SCANNERS_SKIPPED),
                          python="PY")
        assert code == 0, refs
        words = {w for call in run.calls for w in call}
        for launched in ("pytest", "ruff", "build", "invisible_core.release", "sync_core_pin.py"):
            assert launched not in words and not any(w.endswith(launched) for w in words), (
                f"the pre-push launched {launched}: {run.calls}")
        assert run.calls == [], f"the pre-push launched {run.calls}"
    assert english_calls == [], "the pre-push ran the English gate, which runs on GitHub"


_NEVER_SKIPPED_GATES = [
    ("INVISIBLE_IDENTITY_CHECK", "identity"),
]


@pytest.mark.parametrize("variable,gate", _NEVER_SKIPPED_GATES)
def test_a_gate_that_lives_in_the_repository_has_no_skip_value(
        tmp_path, capsys, variable, gate):
    """This check runs entirely from the repository, so `skip` is refused
    before anything else runs, and the refusal names the variable, says the value
    is not accepted and why, and says to unset it."""
    root = make_repo(tmp_path)
    run = FakeRun()
    code, _ = run_policy(root, run=run, **{**_SCANNERS_SKIPPED, variable: "skip"})
    err = capsys.readouterr().err
    assert code == 1
    assert run.calls == [], "something ran before the skip value was refused"
    assert f"{variable}=skip is not accepted" in err, err
    assert f"The {gate} gate cannot be switched off" in err, err
    assert "a hook is never skipped" in err, err
    assert f"Unset {variable}" in err, err


def test_a_skip_value_is_refused_even_when_the_gate_is_off_in_the_config(
        tmp_path, capsys):
    root = make_repo(tmp_path, block="identity = false")
    code, _ = run_policy(root, INVISIBLE_IDENTITY_CHECK="skip")
    assert code == 1
    assert "INVISIBLE_IDENTITY_CHECK=skip is not accepted" in capsys.readouterr().err


@pytest.mark.parametrize("variable,label", [
    ("INVISIBLE_NAME_CHECK", "name scan"),
    ("INVISIBLE_DISCLOSURE_CHECK", "disclosure scan"),
])
def test_the_maintainer_only_scans_still_accept_skip_and_declare_it(
        tmp_path, capsys, variable, label):
    """Their word list and patterns are maintainer-only data outside every
    repository, so a public clone cannot run them: `skip` stays, as a declared
    warning in the summary."""
    root = make_repo(tmp_path)
    code, _run = run_policy(root, **{variable: "skip"})
    out = capsys.readouterr().out
    assert code == 0
    assert f"{variable}=skip" in out
    assert label in out.split("(SKIPPED:")[1], out


def test_an_unknown_key_also_says_the_installed_core_may_be_older(tmp_path, capsys):
    """A repository that declares a key a newer core added is refused by an older
    core as a typo. The refusal keeps its typo wording and adds the other cause,
    with the fix, because the reader of that line has no way to tell them apart."""
    root = make_repo(tmp_path, block="pytest = false\nsome_new_gate = true")
    assert run_policy(root)[0] == 1
    err = capsys.readouterr().err
    assert "nothing reads" in err and "misspelt key" in err
    assert "installed invisible-core is older" in err
    assert "upgrade it" in err and "pin" in err


def test_a_gate_the_hook_launches_translates_paths_the_way_git_does_by_default(tmp_path, monkeypatch):
    """A shell that exports `MSYS_NO_PATHCONV=1` (or another variable of the MSYS layer of Git for Windows that turns path
    translation off) hands it to the hook; the gates the hook launches are given the environment without them, and keep the rest.

    Known-bad: drop `GIT_PATH_TRANSLATION_VARIABLES` from `outside_the_hook`: the gate then sees the variables, and on Windows its
    clones over a `file:///C:/...` URL fail with "does not appear to be a git repository"."""
    import json
    import sys

    assert set(hooks.GIT_PATH_TRANSLATION_VARIABLES) == {"MSYS_NO_PATHCONV", "MSYS2_ARG_CONV_EXCL", "MSYS2_ENV_CONV_EXCL"}
    for name in hooks.GIT_PATH_TRANSLATION_VARIABLES:
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("INVISIBLE_UNRELATED", "kept")
    report = tmp_path / "seen.json"
    code = hooks._subprocess_run(
        [sys.executable, "-c",
         "import json, os, sys; json.dump({k: v for k, v in os.environ.items() "
         "if k.startswith('MSYS') or k == 'INVISIBLE_UNRELATED'}, open(sys.argv[1], 'w'))", str(report)],
        tmp_path)
    assert code == 0
    seen = json.loads(report.read_text(encoding="utf-8"))
    leaked = sorted(k for k in seen if k in hooks.GIT_PATH_TRANSLATION_VARIABLES)
    assert leaked == [], "the gate the hook launches is told to stop translating paths: %s" % leaked
    assert seen.get("INVISIBLE_UNRELATED") == "kept", "the runner drops more than the path-translation variables"


def test_the_policy_variables_are_every_variable_the_hook_reads():
    """`HOOK_POLICY_VARIABLES` is what the test suite clears so that a pusher's configuration never reaches a test that runs the
    policy on its own repository. A variable the hook starts reading and the list does not name would leak again."""
    import re
    source = Path(hooks.__file__).read_text(encoding="utf-8")
    read = set(re.findall(r"""env(?:iron)?(?:\.get\(|\[)["'](INVISIBLE_[A-Z_]+)["']""", source))
    assert read, "the pattern finds none of the variables the hook reads"
    assert read <= set(hooks.HOOK_POLICY_VARIABLES), "the hook reads %s, which HOOK_POLICY_VARIABLES does not name" % sorted(read - set(hooks.HOOK_POLICY_VARIABLES))
