"""The pre-push policy, once, for every repository that pins this package.

Each repository's `.githooks/pre-push` is a stub that finds an interpreter and
hands stdin to `main` here; this module is the whole policy. It does not care
how many repositories use it - see WHY HERE below.

WHAT THE HOOK CHECKS. Three guards, and only those: the forbidden-name scan, the
internal-disclosure scan and the identity check (author, committer and tagger
addresses). They are the checks that must happen BEFORE a commit leaves the
machine: a name or an address that was pushed is public as long as GitHub keeps
the object, and a force-push does not take it back. The two scans read maintainer-only
data that lives outside every repository, so they cannot run on GitHub at all.

WHAT THE HOOK DOES NOT CHECK. Anything GitHub already runs on the pushed commit
is not run here a second time, and nothing replaces it locally:

    ruff and pytest        ci.yml, job `tests`
    the English gate       ci.yml `tests` (the core) and the `english` job of
                           the wrapper's tests.yml
    the core pin           the wrapper's tests.yml `core-on-index` and the
                           core's ci.yml `wrapper-job-needed`
                           (`check-wrapper-proof`)
    the publish gate       publish.yml (`python -m invisible_core.release check
                           --verify-index`)

WHY ONE POLICY. A hook copied into each repository drifts: each fix lands in
whichever copy happens to be open, and a gate that one copy lacks reads exactly
like a gate that passed. One implementation, with the few real differences kept
as configuration, leaves nothing to drift. The hook resolves the interpreter
once and uses it for every gate, never a bare `python` that may be a different
one.

WHY HERE. Same reason `invisible_core.release` lives here: every consumer pins
this package exactly, so a module in it is reachable from all of them, whereas a
script in one repository is reachable from one.

WHAT EACH REPOSITORY DECLARES, in its own pyproject under
`[tool.invisible.hooks]`:

    identity     = true|false     refuse author/committer/tagger addresses that
                                  are not GitHub noreply ones (default true)

The keys `pytest`, `pin`, `english`, `lint` and `release_tags` are RETIRED: the
checks they switched now run on GitHub. A retired key is accepted only with its
off value (`false`; `[]` or `false` for `release_tags`) and is refused with any
other value, naming where the check runs, so a repository that still says
`pytest = true` learns that nothing runs locally instead of believing it does.
An absent retired key means off. A repository whose pyproject must pass under an
older invisible-core as well writes the off values: the older core accepts them.

The block is REQUIRED. A missing one is a refusal rather than a default,
because a default here is a policy nobody chose: the wrong one silently skips a
gate, and a skipped gate reads exactly like a passed gate.

WHICH GATES CAN BE SKIPPED. A hook is never skipped, so a gate whose check lives
in the repository has no skip value: `INVISIBLE_IDENTITY_CHECK` set to `skip`
REFUSES the push. A missing NAME or DISCLOSURE scanner REFUSES too: both are
maintainer tools that must be where the workbench walk finds them (or where
their variable points), and an absent one means the workbench moved. Only the
two scanners have `skip`, because their word list and patterns are
maintainer-only data outside every repository, so a public clone cannot run
them; it prints a warning and is declared in the closing summary as skipped,
never as passed.

STDIN. git feeds the refs being pushed on stdin, one line per ref, and it can be
read exactly once. Two gates need it, and a `while read` in the first of them
would starve the second silently - the scan would report "no commit messages
scanned" on every push, correctly, and with no coverage. It is read once, here.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

__all__ = [
    "main",
    "hook_config",
    "push_range",
    "foreign_identities",
    "outside_the_hook",
    "workbench_scripts",
    "HOOK_LOCATION_VARIABLES",
    "GIT_PATH_TRANSLATION_VARIABLES",
    "HOOK_POLICY_VARIABLES",
    "HookConfigError",
]

#: The gate whose whole check lives in this repository, so it runs on every
#: machine and has no value that switches it off: a hook is never skipped.
#: `INVISIBLE_NAME_CHECK` and `INVISIBLE_DISCLOSURE_CHECK` keep `skip` because
#: the word list and the patterns they read are maintainer-only data outside
#: every repository, so a public clone cannot run them. The config switch
#: (`identity`) is repository data and is not a skip.
_NEVER_SKIPPED = (
    ("INVISIBLE_IDENTITY_CHECK", "identity",
     "the check ships inside invisible-core"),
)


def _skip_value_refused(env: Dict[str, str]) -> bool:
    """Say so and return True if a gate that lives in the repository was asked
    to skip: the value is not accepted, because the check runs everywhere."""
    refused = False
    for variable, gate, why in _NEVER_SKIPPED:
        if env.get(variable) == "skip":
            _say("", err=True)
            _say(f"REFUSED - {variable}=skip is not accepted. The {gate} gate "
                 f"cannot be switched off: {why}, so it runs on every machine "
                 f"and a hook is never skipped. Unset {variable} and push "
                 f"again.", err=True)
            refused = True
    return refused


#: What the name scanner is called in the workbench, two levels up from the
#: repository's MAIN checkout (`workbench_scripts` says why the main one and not
#: the checkout being pushed). Not importable and not meant to be: it is a
#: maintainer tool that reads a word list that must never enter a public repo.
_NAME_CHECKER = "check_forbidden_names.py"
#: A third, and it is a different question from the name scan rather than more
#: tokens for it. That one asks "does this name somebody else's product"; this
#: one asks "does this describe our own engine from the inside". Its pattern
#: list is itself internal material - it spells the private sampler package and
#: the seed-pool constants - so like the word list it can never live in a public
#: repo, which is why it is looked up in the workbench, and refused when absent.
_DISCLOSURE_CHECKER = "check_internal_disclosure.py"

#: The one live key, and its default. ⛔ `identity` DEFAULTS TO TRUE, and that
#: direction is the whole point: a check that a repository gets only by asking
#: is a check the next repository will not have.
_DEFAULTS: Dict[str, object] = {"identity": True}

#: The keys that used to switch a check which now runs on GitHub, each with
#: where it runs now. Accepted with the off value (`false`; `[]` or `false` for
#: `release_tags`), so a pyproject written for an older invisible-core keeps
#: passing under this one; refused with any other value, because `pytest = true`
#: would otherwise read as "the suite runs before a push" when it does not.
_RETIRED: Dict[str, str] = {
    "pytest": "ruff and pytest in ci.yml, job `tests`",
    "lint": "ruff and pytest in ci.yml, job `tests`",
    "english": ("the English gate in ci.yml, job `tests` (core), and in the "
                "`english` job of the wrapper's tests.yml"),
    "pin": ("the pin check in the wrapper's tests.yml (job `core-on-index`) "
            "and in the core's ci.yml (job `wrapper-job-needed`, "
            "`check-wrapper-proof`)"),
    "release_tags": ("the publish gate in publish.yml "
                     "(`python -m invisible_core.release check "
                     "--verify-index`)"),
}


def _is_off(key: str, value: object) -> bool:
    """`false`, or for `release_tags` also an empty list. Not `0`, not `""`:
    `0 == False` in Python, and a key that accepted it would accept a value its
    author did not mean as off."""
    return value is False or (key == "release_tags" and value == [] and
                              isinstance(value, list))


class HookConfigError(Exception):
    """The repository did not declare a hook policy, so none can be applied."""


def _say(msg: str, *, err: bool = False, out=None) -> None:
    stream = out if out is not None else (sys.stderr if err else sys.stdout)
    print(f"[pre-push] {msg}", file=stream, flush=True)


def hook_config(root: Path) -> Dict[str, object]:
    """`[tool.invisible.hooks]` from the repo's pyproject.

    Raises rather than defaulting when the block is missing: see the module
    docstring. Individual keys DO default, so adding a gate later does not
    require touching every repo's pyproject before the first push can happen.
    A retired key (`_RETIRED`) is accepted with its off value, refused with any
    other, and is not in the returned dict: absent and off mean the same.
    """
    pyproject = Path(root) / "pyproject.toml"
    try:
        with pyproject.open("rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError as exc:
        raise HookConfigError(f"no pyproject.toml at {pyproject}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise HookConfigError(f"{pyproject} does not parse: {exc}") from exc

    declared = data.get("tool", {}).get("invisible", {}).get("hooks")
    if declared is None:
        raise HookConfigError(
            f"{pyproject} has no [tool.invisible.hooks] block, so this hook "
            f"does not know which gates this repository wants. Declare it - "
            f"identity = true|false - rather than letting a default decide, "
            f"because the wrong default silently skips a gate and a skipped "
            f"gate reads exactly like a passed one.")

    known = sorted((*_DEFAULTS, *_RETIRED))
    unknown = sorted(k for k in declared if k not in known)
    if unknown:
        # A key nobody reads is a gate the author believes they configured. The
        # permissive direction of that mistake - `identty = false` leaving the
        # identity gate silently on - is survivable; the other direction is
        # not, and neither is legible from the outside. Cheaper to refuse and
        # name the typo.
        raise HookConfigError(
            f"[tool.invisible.hooks] declares {', '.join(unknown)}, which "
            f"nothing reads. Known keys: {', '.join(known)}. A "
            f"misspelt key is a gate whose author believes it is configured. "
            f"Or the installed invisible-core is older than this repository's "
            f"pyproject and does not know the key yet: upgrade it (or move the "
            f"`invisible-core==` pin to a release that has it).")

    for key in sorted(k for k in declared if k in _RETIRED):
        if not _is_off(key, declared[key]):
            off = "[] or false" if key == "release_tags" else "false"
            raise HookConfigError(
                f"[tool.invisible.hooks] {key} = {json.dumps(declared[key], default=str)} "
                f"asks for a check that the pre-push hook no longer runs. It "
                f"runs on GitHub now: {_RETIRED[key]}. Set {key} = {off}, or "
                f"drop the key. The hook keeps only the name scan, the "
                f"disclosure scan and the identity check.")

    cfg = dict(_DEFAULTS)
    cfg.update({k: v for k, v in declared.items() if k in _DEFAULTS})
    return cfg


def read_push_refs(stdin=None) -> str:
    """The refs git is pushing, or "" when the hook is run by hand.

    Guarded on a tty so invoking it manually does not hang on input that will
    never arrive.
    """
    stream = stdin if stdin is not None else sys.stdin
    try:
        if stream is None or stream.isatty():
            return ""
        return stream.read()
    except Exception:
        return ""


def _ref_lines(push_refs: str):
    """(local_sha, remote_ref, remote_sha) per pushed ref, deletions dropped.

    An all-zero LOCAL sha is a branch or tag deletion: it pushes no content, so
    there is nothing to scan and nothing to publish.
    """
    for line in push_refs.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        _local_ref, local_sha, remote_ref, remote_sha = parts[:4]
        if local_sha and set(local_sha) == {"0"}:
            continue
        yield local_sha, remote_ref, remote_sha


#: Git's empty tree. Not a constant of ours: it is the SHA-1 of the tree object
#: with no entries, identical in every repository that exists, and it is the base
#: git itself uses for "there was nothing before this".
_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _revision_exists(rev: str, repo: Optional[Path]) -> bool:
    if repo is None:
        return False
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", rev],
            capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return False
    return out.returncode == 0


def _commits_not_on_a_remote(local_sha: str, repo: Optional[Path]) -> list:
    """The commits reachable from `local_sha` that no remote has yet."""
    if repo is None:
        return []
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "rev-list", local_sha, "--not", "--remotes"],
            capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return []
    if out.returncode:
        return []
    return [r for r in out.stdout.split() if r]


def push_range(push_refs: str, repo: Optional[Path] = None) -> str:
    """UN intervallo di revisioni valido per `git diff` e `git rev-list`, o "".

    The return value is always ONE token, and that is the point. A string of
    several tokens (`<sha> --not --remotes`) leaves every caller to guess
    whether to split it, and a caller that hands it to `git diff` as a single
    revision gets `fatal: bad revision`, so the hook refuses the push for a
    fault of its own and a release cannot start.

    The case that tempts it is the ordinary one for a tag: the ref is new on
    the remote (remote sha all zeroes) while the COMMITS are already published.
    The right answer there is not a strange range, it is "there is nothing new to
    read", and that is said with "".

    `repo` is there so this can ask git instead of deducing. Without it the
    function answers the ordinary case and invents nothing: a range it cannot
    verify is a range it does not return.
    """
    for local_sha, _remote_ref, remote_sha in _ref_lines(push_refs):
        if remote_sha and set(remote_sha) == {"0"}:
            nuovi = _commits_not_on_a_remote(local_sha, repo)
            if not nuovi:
                return ""
            piu_vecchio = nuovi[-1]
            if _revision_exists(f"{piu_vecchio}^", repo):
                return f"{piu_vecchio}^..{local_sha}"
            # The oldest one is the ROOT, so it has no parent. The right base is
            # the empty tree - git's canonical hash, the same in every repository
            # - which turns "everything is new" into an ordinary range instead of
            # a special case. Found by the test: without this branch git answers
            # "ambiguous argument <sha>^".
            return f"{_EMPTY_TREE}..{local_sha}"
        return f"{remote_sha}..{local_sha}"
    return ""


#: The only kind of address a commit going to a public repository may carry.
#: ⛔ AN ALLOW-LIST, NOT A DENY-LIST. The address this gate exists to stop is a
#: private one, and naming it here would publish it in the very code meant to
#: keep it out; a deny-list also misses every address nobody thought to list.
#: GitHub's noreply form is what the maintainer signs with, and it identifies
#: the account without disclosing anything about the person.
_PUBLIC_EMAIL_SUFFIX = "@users.noreply.github.com"

#: The committer GitHub itself writes on a squash or merge made through its
#: web flow or API. ⛔ NOT a suffix match, and not optional: a large share of the
#: commits on main carry it. Without this line a branch rebased on a newer main
#: and pushed over its old remote copy is refused, because the range then
#: contains main's merges, which nobody here made.
_GITHUB_WEB_FLOW = "noreply@github.com"


def _is_public(email: str) -> bool:
    return email.endswith(_PUBLIC_EMAIL_SUFFIX) or email == _GITHUB_WEB_FLOW


def _masked(email: str) -> str:
    """The address with its local part hidden, so a refusal is safe to paste."""
    _local, at, domain = email.partition("@")
    return ("***@" + domain) if at else "***"


def _git_out(repo: Path, *args: str) -> Optional[str]:
    # `outside_the_hook` for the same reason `_subprocess_run` uses it: the
    # question is about `repo`, the argument, and an inherited GIT_DIR answers
    # about whichever repository git named to the hook instead. In a real push
    # the two are the same repository; in a test they are not.
    try:
        out = subprocess.run(["git", "-C", str(repo), *args],
                             capture_output=True, text=True, check=False,
                             env=outside_the_hook(dict(os.environ)))
    except FileNotFoundError:
        return None
    return out.stdout if out.returncode == 0 else None


#: The rule the scanner blocks below apply, named in every refusal they print
#: so a reader can find it.
_SKIP_RULE = ("pre-push: a missing block or an unknown key refuses the push; a "
              "skip override prints a warning, the skipped step is declared "
              "skipped, never passed")


def _refuse_a_missing_scanner(variable: str, what: str, scanner: Path,
                              *, configured: bool) -> int:
    """Print why a scanner that cannot be found refuses the push; return 1.

    `configured` is whether the variable named the path (the path is then a
    mistake somebody made) or the path came from the workbench walk (the
    workbench is not where the walk looks). The two read differently on purpose.
    """
    _say("", err=True)
    if configured:
        _say(f"REFUSED - {variable} is set but points at nothing.", err=True)
        _say(f"  looked for: {scanner}", err=True)
        _say(f"Fix the path, or set {variable}=skip to state on the record "
             f"that this push is going out unscanned.", err=True)
    else:
        _say(f"REFUSED - the {what} is not reachable, so this push cannot be "
             f"scanned.", err=True)
        _say(f"  looked for: {scanner}", err=True)
        _say(f"  missing:    {scanner.name}, a maintainer script that lives in "
             f"the workbench and not in this repository.", err=True)
        _say(f"Set {variable} to the path of {scanner.name}, or put the "
             f"workbench where the walk finds it (two levels above the "
             f"repository's main checkout, under scripts/). In a clone outside "
             f"the maintainers' workbench, {variable}=skip states on the record "
             f"that this push goes out unscanned: it prints a warning and the "
             f"closing summary lists the step as skipped.", err=True)
    _say(f"Rule - {_SKIP_RULE}.", err=True)
    return 1


def workbench_scripts(root: Path) -> Path:
    """Where the maintainer gates live: `scripts/` two levels above the MAIN checkout.

    The two-level rule is measured from the MAIN checkout, not from `root`.
    `root.parent.parent` is the workbench only for a checkout that sits at
    `<workbench>/release/<repo>`. A worktree sits wherever it was created, and
    a worktree is where the work happens. Measured from a worktree such as
    `<tmp>/wt-x/invisible_playwright`, the hook would look for `<tmp>/scripts`:
    the name and disclosure scans would refuse over a scanner they could not
    reach, or be declared skipped with a line that reads like a normal one.

    git names the main checkout. From a worktree `--git-common-dir` is the main
    checkout's `.git`; from the main checkout or a plain clone it is the
    repository's own, so nothing changes there. `--path-format=absolute`
    because without it git answers relative to the cwd in one case and
    absolute in the other, and a path that changes shape depending on where you
    stand is not something to join onto another one.

    With no answer from git, `root` itself is the anchor; the gates that need a
    script refuse or say out loud that they skipped when it is not there.
    """
    out = _git_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    common = Path(out.strip()) if out and out.strip() else None
    main_checkout = common.parent if common is not None and common.is_absolute() else root
    return main_checkout.parent.parent / "scripts"


def foreign_identities(push_refs: str, repo: Path) -> List[Tuple[str, str, str]]:
    """Every (sha, role, masked address) in this push that is not a noreply one.

    ⛔ EVERY PUSHED REF, and each one's whole new range - not `push_range`, which
    answers for the first ref only because the scanners need one range to read.
    One branch clean and a tag behind it carrying a foreign committer is still a
    leak.

    ⛔ THE COMMITTER TOO, not only the author. A commit made from a clone outside
    the directory where the maintainer identity is configured has a noreply
    AUTHOR and a private COMMITTER, and everything that looks at the author sees
    nothing wrong. An annotated tag's TAGGER is the third place an address lives.
    """
    found: List[Tuple[str, str, str]] = []
    seen: set = set()
    for local_sha, remote_ref, remote_sha in _ref_lines(push_refs):
        if remote_sha and set(remote_sha) == {"0"}:
            commits = _commits_not_on_a_remote(local_sha, repo)
        else:
            # ⛔ NOT `remote..local` alone: a `git merge origin/main` inside a
            # PR branch puts main's own commits in that range, and one made in
            # the web interface would refuse a push whose own work is clean. A
            # commit a remote already has is public; this
            # gate is about what THIS push makes public. Same exclusion the
            # new-ref case uses (`_commits_not_on_a_remote`), applied here too.
            listed = _git_out(repo, "rev-list", f"{remote_sha}..{local_sha}",
                              "--not", "--remotes")
            commits = (listed or "").split()
        for sha in commits:
            if sha in seen:
                continue
            seen.add(sha)
            line = _git_out(repo, "log", "-1", "--format=%ae%x1f%ce", sha) or ""
            # The unit separator git writes for %x1f, spelled with chr() so
            # no string literal in this file evaluates to a control character.
            author, _sep, committer = line.strip().partition(chr(0x1F))
            for role, email in (("author", author), ("committer", committer)):
                if email and not _is_public(email):
                    found.append((sha, role, _masked(email)))
        if remote_ref.startswith("refs/tags/") and \
                (_git_out(repo, "cat-file", "-t", local_sha) or "").strip() == "tag":
            body = _git_out(repo, "cat-file", "-p", local_sha) or ""
            for tag_line in body.splitlines():
                if not tag_line.startswith("tagger "):
                    continue
                email = tag_line.partition("<")[2].partition(">")[0]
                if email and not _is_public(email):
                    found.append((local_sha, "tagger of " + remote_ref, _masked(email)))
    return found


#: The variables git exports to a hook to say WHICH repository the hook is
#: about. They are right for the hook process itself, whose every git call is
#: meant for this repository, and wrong for anything the hook launches: a test
#: suite that builds a throwaway repository with `git init` inherits them, and
#: with an absolute `GIT_DIR` - which is what git passes from a WORKTREE - its
#: `init`, `add` and `commit` land in OUR repository instead: test commits on a
#: release branch, `core.bare = true` in the shared config, `origin/main` moved.
HOOK_LOCATION_VARIABLES = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX",
    "GIT_NAMESPACE",
)

#: The variables of the MSYS layer of Git for Windows that change how a path is
#: translated between its POSIX form and the Windows one. git is right to obey
#: them in the shell that set them, and wrong in anything that shell launches: a
#: `file:///C:/...` URL reaches `git-upload-pack` as `/C:/...`, untranslated, and
#: every clone or fetch over it fails with "does not appear to be a git
#: repository". A shell that exports `MSYS_NO_PATHCONV=1` (for its own commands)
#: hands it to the hook, to every gate the hook launches and to every test.
GIT_PATH_TRANSLATION_VARIABLES = (
    "MSYS_NO_PATHCONV", "MSYS2_ARG_CONV_EXCL", "MSYS2_ENV_CONV_EXCL",
)

#: Every variable through which the person pushing configures this policy: the
#: interpreter, where each maintainer gate is, and the skip values. They are
#: right for the push that is being judged and wrong for a test that runs the
#: policy on a repository of its own: there a pusher's `INVISIBLE_NAME_CHECK`
#: points the nested hook at a scanner that scans the test's toy range, and a
#: pusher's `=skip` turns off a scanner or refuses the push the test is about,
#: whichever gate it names. The test suite clears
#: them, from this one list; tests/test_hook_policy.py holds it equal to the
#: names this module reads.
HOOK_POLICY_VARIABLES = (
    "INVISIBLE_GATE_PYTHON", "INVISIBLE_NAME_CHECK",
    "INVISIBLE_DISCLOSURE_CHECK", "INVISIBLE_IDENTITY_CHECK",
)


def outside_the_hook(env: Dict[str, str]) -> Dict[str, str]:
    """`env` without the variables that tie a process to the hook's repository,
    and without the ones that change how git translates a path.

    What a gate the hook launches is given, so that its git calls address the
    repositories IT names, the way git addresses them by default, and never the
    one git named to the hook.
    """
    return {k: v for k, v in env.items()
            if k not in HOOK_LOCATION_VARIABLES and k not in GIT_PATH_TRANSLATION_VARIABLES}


def _subprocess_run(cmd: Sequence[str], cwd: Path) -> int:
    try:
        return subprocess.run(list(cmd), cwd=str(cwd),
                              env=outside_the_hook(dict(os.environ))).returncode
    except FileNotFoundError:
        return 127


Runner = Callable[[Sequence[str], Path], int]

def main(
    argv: Optional[Sequence[str]] = None,
    *,
    root: Optional[Path] = None,
    push_refs: Optional[str] = None,
    run: Optional[Runner] = None,
    env: Optional[Dict[str, str]] = None,
    python: Optional[str] = None,
) -> int:
    """Run the whole pre-push policy. 0 lets the push through, 1 refuses.

    Every collaborator is injectable so the policy can be exercised without
    spawning a test suite or touching a network - a gate that has only ever been
    observed printing PASS is not known to be a gate.
    """
    root = Path(root if root is not None else os.getcwd()).resolve()
    env = dict(os.environ if env is None else env)
    run = run or _subprocess_run
    py = python or env.get("INVISIBLE_GATE_PYTHON") or sys.executable
    refs = read_push_refs() if push_refs is None else push_refs

    try:
        cfg = hook_config(root)
    except HookConfigError as exc:
        _say(f"REFUSED - {exc}", err=True)
        return 1

    if _skip_value_refused(env):
        return 1

    ran: List[str] = []
    skipped: List[str] = []
    workbench = workbench_scripts(root)

    # --- names we do not publish ---------------------------------------
    # Naming a protection vendor or a target site in a public repo is a legal
    # and credibility problem, and no test inside these packages can cover it:
    # the scanner needs a word list that deliberately lives outside all of them,
    # so the scanner itself is looked up in the workbench.
    #
    # Four cases, kept apart on purpose:
    #   skip                          warn, declare "name scan" skipped, go on;
    #   variable set, path missing    refuse: somebody meant it to run;
    #   variable unset, path missing  refuse: a scan that cannot run is not a
    #                                 pass; the refusal says where it looked and
    #                                 how to fix it or declare a skip;
    #   scanner found                 run it, after its own known-bad cases.
    setting = env.get("INVISIBLE_NAME_CHECK")
    if setting == "skip":
        _say("WARNING: INVISIBLE_NAME_CHECK=skip. Nothing checked this push for "
             "vendor or target-site names. If one is in the diff it is public "
             "the moment this lands, and a force-push does not remove it - "
             "GitHub keeps the object reachable by SHA.")
        skipped.append("name scan")
    else:
        scanner = Path(setting) if setting else workbench / _NAME_CHECKER
        if not scanner.is_file():
            return _refuse_a_missing_scanner(
                "INVISIBLE_NAME_CHECK", "forbidden-name scanner", scanner,
                configured=bool(setting))
        rng = push_range(refs, root)
        if rng:
            _say(f"scanning files + the commit messages in {rng} ...")
        else:
            _say("scanning files for names we do not publish.")
            _say("NOTE: no push range on stdin, so COMMIT MESSAGES were not "
                 "scanned. A message cannot be reworded once it is pushed.")
        rc = _run_gate_with_its_own_tests(
            scanner, "name scanner", py, root, run,
            args=[".", "--range", rng] if rng else ["."],
            require_tests=True,
            fail_msg="see above. The offending files are named; the tokens "
                     "are not, so this log is safe to paste.")
        if rc:
            return rc
        ran.append("names")

    # --- our own internals, which the word list cannot see ---------------
    # The same four cases as the block above, and a different question: the
    # name scanner reads a list of vendor names, so a page can be clean on every
    # one of them and still print the private sampler's package name or a line
    # number in the patched tree. This scanner is diff-scoped, so it asks
    # whether THIS push discloses something new rather than whether the whole
    # corpus is perfect: a gate that fails on a long-standing phrase is a gate
    # people learn to skip.
    setting = env.get("INVISIBLE_DISCLOSURE_CHECK")
    if setting == "skip":
        _say("WARNING: INVISIBLE_DISCLOSURE_CHECK=skip. Nothing checked this "
             "push for internal symbols, engine source lines or local paths.")
        skipped.append("disclosure scan")
    else:
        scanner = Path(setting) if setting else workbench / _DISCLOSURE_CHECKER
        if not scanner.is_file():
            return _refuse_a_missing_scanner(
                "INVISIBLE_DISCLOSURE_CHECK", "internal-disclosure scanner",
                scanner, configured=bool(setting))
        rng = push_range(refs, root)
        rc = _run_gate_with_its_own_tests(
            scanner, "internal-disclosure", py, root,
            run, args=[".", "--range", rng] if rng else ["."],
            require_tests=True,
            fail_msg="see above. The lines are named and so is what matched, "
                     "because both are already in the diff you are pushing.")
        if rc:
            return rc
        ran.append("internals")

    # --- who the commits say they are ------------------------------------
    # In-process, not a child `python -m`: a child run from a git worktree
    # imports the interpreter's editable install, which may be another
    # checkout. The check is a sibling function of THIS policy, so it runs from
    # the same tree as the policy, whether a worktree, a clone or a runner.
    if not cfg["identity"]:
        skipped.append("identity")
    elif not refs.strip():
        _say("NOTE: no push refs on stdin, so the commit identities were not "
             "checked.")
        skipped.append("identity")
    else:
        foreign = foreign_identities(refs, root)
        if foreign:
            _say("", err=True)
            _say("REFUSED - this push carries addresses that are not a GitHub "
                 "noreply one:", err=True)
            for sha, role, masked in foreign[:20]:
                _say(f"  {sha[:12]} {role}: {masked}", err=True)
            if len(foreign) > 20:
                _say(f"  ... and {len(foreign) - 20} more", err=True)
            _say("Rewrite them with the noreply identity before pushing, and "
                 "set that identity in this clone (`git config user.email`), "
                 "or the next commit will carry the same address.", err=True)
            return 1
        ran.append("identity")

    # --- say exactly what ran, and no more -----------------------------
    _say("push proceeding - " + (", ".join(ran) if ran else "NOTHING was checked")
         + (f" (SKIPPED: {', '.join(skipped)})" if skipped else ""))
    return 0


def _run_gate_with_its_own_tests(
    checker: Path,
    label: str,
    py: str,
    root: Path,
    run: Runner,
    *,
    args: Sequence[str],
    require_tests: bool,
    fail_msg: str,
) -> int:
    """Run a workbench gate, but only after its own known-bad cases pass.

    A gate that has only ever printed PASS is not a gate. A scanner that has
    never been shown a known-bad case can return a clean verdict over surfaces
    it does not read - commit messages among them. Nothing else in any repo that
    pins this package runs these cases, so without this they are a runbook note
    wearing a gate's clothes.
    """
    own_tests = checker.with_name(f"test_{checker.name}")
    if not own_tests.is_file():
        if require_tests:
            _say("", err=True)
            _say(f"REFUSED - {own_tests} is missing, so the {label} gate is "
                 f"unverified. A gate that has only ever printed PASS is not a "
                 f"gate; do not trust this one until its own cases run.", err=True)
            return 1
    else:
        _say(f"running the {label} gate's own known-bad cases...")
        if run([py, str(own_tests)], root):
            _say("", err=True)
            _say(f"REFUSED - the {label} gate's own cases are RED, so its verdict "
                 f"on this push would mean nothing. Fix {own_tests} first.", err=True)
            return 1

    if run([py, str(checker), *args], root):
        _say("", err=True)
        _say(f"REFUSED - {fail_msg}", err=True)
        return 1
    return 0


# ======================================================================
# Arming a clone
# ======================================================================
# git does not version `.git/hooks`, so "we have a pre-push hook" is usually
# false on every machine except the one it was written on. `core.hooksPath` is
# the one setting that makes a checked-in hook directory real.
#
# The arming lives here, in the package every repository pins, rather than in a
# script of one repository: a repository whose hook nothing arms, and nothing
# checks is armed, has a fresh clone with no gates at all and no way to notice.
# Same asymmetry, same fix, as the publish gate.

HOOKS_DIR_NAME = ".githooks"

#: The command that arms a clone: what `install_main` is run by, and what every
#: message that tells a person to arm one prints.
INSTALL_COMMAND = "python -m invisible_core.hooks install"


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args],
                          capture_output=True, text=True)


def hooks_path(root: Path) -> str:
    """This clone's `core.hooksPath`, or "" if unset / not a checkout."""
    p = _git(root, "config", "--get", "core.hooksPath")
    return p.stdout.strip() if p.returncode == 0 else ""


def is_armed(root: Path) -> bool:
    cur = hooks_path(root).replace("\\", "/").rstrip("/")
    wanted = str(Path(root) / HOOKS_DIR_NAME).replace("\\", "/")
    return cur in (HOOKS_DIR_NAME, f"./{HOOKS_DIR_NAME}", wanted)


def install_main(argv: Optional[Sequence[str]] = None,
                 *, root: Optional[Path] = None) -> int:
    """Arm this clone. 0 armed or already armed, 1 --check and not armed, 2 broken.

    Refuses to overwrite a hooksPath somebody else chose: a repo with its own
    hook framework is not ours to hijack, and replacing it would disarm THEIR
    gates to arm ours.
    """
    import argparse

    root = Path(root if root is not None else os.getcwd()).resolve()
    p = argparse.ArgumentParser(prog=INSTALL_COMMAND,
                                description="arm this clone's pre-push gate")
    p.add_argument("--check", action="store_true",
                   help="report only; exit 1 if the hooks are not installed")
    args = p.parse_args(argv)

    hook = root / HOOKS_DIR_NAME / "pre-push"
    if not hook.exists():
        print(f"error: {hook} does not exist", file=sys.stderr)
        return 2
    if _git(root, "rev-parse", "--git-dir").returncode != 0:
        print(f"error: {root} is not a git checkout, so there are no hooks to "
              f"install here.", file=sys.stderr)
        return 2

    cur = hooks_path(root)
    if is_armed(root):
        print(f"hooks already installed: core.hooksPath = {cur}")
        return 0
    if args.check:
        print("HOOKS NOT INSTALLED: the pre-push gates would not run.", file=sys.stderr)
        print(f"  core.hooksPath = {cur or '(unset)'}, wanted {HOOKS_DIR_NAME}",
              file=sys.stderr)
        print(f"  fix: {INSTALL_COMMAND}", file=sys.stderr)
        return 1
    if cur:
        print(f"refusing to overwrite core.hooksPath = {cur}", file=sys.stderr)
        print(f"  Another hook framework owns this clone. Add "
              f"{HOOKS_DIR_NAME}/pre-push to it by hand rather than letting this "
              f"script disarm it.", file=sys.stderr)
        return 2

    r = _git(root, "config", "core.hooksPath", HOOKS_DIR_NAME)
    if r.returncode != 0:
        print(f"error: git config failed: {r.stderr.strip()}", file=sys.stderr)
        return 2

    # The executable bit that matters is the TRACKED one, not this. git refuses
    # to run a hook it does not consider executable - it says so and exits 0, so
    # the push succeeds with every gate inert - and the mode it reads belongs to
    # the index, which chmod-ing the working tree cannot change. This call is
    # still needed because a fresh POSIX checkout needs the bit on disk; the
    # index side is asserted by invisible_core.testing.assert_hook_is_executable.
    import stat
    try:
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass
    print(f"core.hooksPath = {HOOKS_DIR_NAME}")
    print("the pre-push gates are armed for this clone.")
    return 0


if __name__ == "__main__":
    # `python -m invisible_core.hooks install [--check]` arms a clone; with no
    # word it is the pre-push policy, which is what the stub runs.
    if sys.argv[1:2] == ["install"]:
        raise SystemExit(install_main(sys.argv[2:]))
    raise SystemExit(main(sys.argv[1:]))
