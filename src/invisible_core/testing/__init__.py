"""Test support shared by the packages that pin this one.

WHY IT SHIPS. `invisible_playwright` pins `invisible-core==` exactly and is
released on its own cadence, so this is the only place the two suites can share
anything. Without it, a helper both need has nowhere to live except in a copy
each, and two copies means two acceptance sets that drift apart.

A consumer pinning an exact version cannot import a helper that is not inside
the version it pinned, which is why the helpers ship here.

WHAT IS SHARED, AND WHAT IS NOT. The line is drawn by overlap, not by theme:

  * the throwaway-venv harness (`run_checked`, `venv_python`, `make_venv`,
    `throwaway_venv`) is shared. One body of code replaces a fixture name that
    meant two different things in two files (the install inside the fixture in
    one, inside each test in the other); `throwaway_venv` names the difference
    instead of implying it.
  * the wrapper's release and upgrade e2e tests use the same helpers but are
    different jobs, not copies of each other.
  * the stub-core harness is NOT shared: the overlap between its variants is a
    small part of each, and one abstraction over several partial overlaps would
    fit none of them.

`testing.e2e` is the clients' full e2e run against a binary, one copy for all of
them; each keeps `scripts/run_e2e.py` as its entry.

MAINTAINER-FACING. Nothing here is part of the product's public API and nothing
in `invisible_core/` imports it. It adds no dependency to the product, so it
costs a wheel almost nothing; that is the price of the consumers being able to
import it at all. `testing.tracking` signs a laboratory key with `cryptography`,
a test dependency imported only when the run has the laboratory secret.
`testing.hidden_keys` keeps the keys of a suite out of its log and its junit file.
"""
from __future__ import annotations

import contextlib
import subprocess
from pathlib import Path

__all__ = ["tracked_file_mode", "assert_hook_is_executable",
           "assert_pre_push_policy_is_wired", "assert_hooks_are_armed",
           "run_checked", "venv_python", "make_venv", "throwaway_venv"]

#: Tokens whose presence in a `.githooks/pre-push` means the stub has started
#: deciding things again. The stub is allowed to find an interpreter and hand
#: over stdin, and nothing else; a decision made there is a copy that drifts.
_POLICY_TOKENS = ("pytest", "sync_core_pin", "check_forbidden_names",
                  "invisible_core.release", "verify-index", "refs/tags")


def tracked_file_mode(repo_root: Path, rel_path: str) -> str | None:
    """The mode git has recorded in the INDEX, or None outside a checkout.

    The index, not the filesystem. `os.access(X_OK)` is meaningless on Windows
    and answers True for a hook that git will ignore.
    """
    out = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "-s", rel_path],
        capture_output=True, text=True)
    if out.returncode != 0 or not out.stdout.strip():
        return None
    return out.stdout.split()[0]


def assert_hook_is_executable(repo_root: Path,
                              rel_path: str = ".githooks/pre-push") -> None:
    """Fail if git will silently ignore the hook.

    A hook tracked as `100644` is not run: git refuses to run a non-executable
    hook - it prints "the '.githooks/pre-push' hook was ignored because it's not
    set as executable" and exits 0, so the push succeeds and every gate behind
    the hook is inert. Mode 644 gives `push rc=0` with the hook never running;
    755 gives a refusal.

    It goes unnoticed where `core.fileMode` is false, as on Windows. The mode
    belongs to the index, so chmod-ing the working tree never fixes it. A fresh
    clone inherits the tracked mode, so every clone repeats it.

    Raises nothing outside a git checkout: an installed copy has no hook to
    check, and failing there would make `pytest` red for someone who merely
    installed the package.
    """
    mode = tracked_file_mode(repo_root, rel_path)
    if mode is None:
        return
    assert mode == "100755", (
        f"{rel_path} is tracked as {mode}, so git silently ignores it on every "
        f"clone where core.fileMode is honoured - which is every POSIX clone, "
        f"including CI and WSL. Fix with:\n"
        f"  git update-index --chmod=+x {rel_path}\n"
        f"and commit. Chmod-ing the working tree does not change the tracked mode.")


def assert_pre_push_policy_is_wired(repo_root: Path,
                                    rel_path: str = ".githooks/pre-push") -> None:
    """Fail if the pre-push hook of this repository is not the shared policy.

    The property, not the prose: the stub hands over to `invisible_core.hooks`
    and decides nothing itself, it is pinned to LF, and the repository's
    `[tool.invisible.hooks]` block is one the policy accepts. A repository that
    still asks for a check the hook no longer runs (`pytest = true`, a `pin`, a
    `lint` rule list, `release_tags`) is refused here by the policy's own
    refusal, which names where that check runs now.

    A check that reads the stub's TEXT for a gate's name is a copy of the shell
    it is checking: it goes red when the hook matches tags with awk instead of
    a glob, for a hook that is correct. So the stub is judged by the tokens it
    must not contain, and the policy is judged by loading the declaration.
    """
    from .. import hooks

    hook = Path(repo_root) / rel_path
    if not hook.is_file():
        return          # an installed copy has no hook; nothing to check

    body = "\n".join(l for l in hook.read_text(encoding="utf-8").splitlines()
                     if not l.lstrip().startswith("#"))
    assert "invisible_core.hooks" in body, (
        f"{rel_path} does not hand over to the shared policy, so this repo has "
        f"its own copy of the pre-push rules again")
    for token in _POLICY_TOKENS:
        assert token not in body, (
            f"{rel_path} decides something about {token!r}. That decision "
            f"belongs to the shared policy in invisible_core.hooks; deciding it "
            f"here again is a second copy that will be fixed in only one of "
            f"the two places the next time it changes.")

    # git must never hand a shell script to a POSIX shell with CRLF endings:
    # `/bin/sh^M: bad interpreter` is how a gate stops running on a machine
    # where nothing else looks wrong. These repos are developed on Windows with
    # core.autocrlf=true, so only a pinned eol keeps the checkout LF. Asked of
    # `git check-attr`, which is what git will actually apply, rather than of a
    # .gitattributes line, which is one spelling of it.
    eol = subprocess.run(
        ["git", "-C", str(repo_root), "check-attr", "eol", "--", rel_path],
        capture_output=True, text=True)
    if eol.returncode == 0 and eol.stdout.strip():
        assert eol.stdout.strip().endswith("eol: lf"), (
            f"{rel_path} is not pinned to LF ({eol.stdout.strip()}), so a clone "
            f"with core.autocrlf=true gets a shell script with CRLF endings and "
            f"the hook dies on its own shebang.\n"
            f"    add `.githooks/** text eol=lf` to .gitattributes")

    hooks.hook_config(Path(repo_root))      # raises on a declaration it refuses


def assert_hooks_are_armed(repo_root: Path) -> None:
    """Fail if this clone would push with every gate inert.

    git does not version `.git/hooks`, so a checked-in hook directory does
    nothing until `core.hooksPath` points at it, and git will not do that for
    you. A repository with no installer and no reminder of its own has a fresh
    clone that is ungated and silent about it; both live in the core.

    Running the suite is the one thing a developer does constantly, so the suite
    is where the reminder belongs. Skipped outside a git checkout: an sdist or a
    CI job that unpacked a tarball has no hooks to arm and no push to make.
    """
    from .. import hooks

    root = Path(repo_root)
    if subprocess.run(["git", "-C", str(root), "rev-parse", "--git-dir"],
                      capture_output=True).returncode != 0:
        return
    assert hooks.is_armed(root), (
        f"core.hooksPath = {hooks.hooks_path(root) or '(unset)'} in {root}, so "
        f"the pre-push gates are not armed in this clone: the forbidden-name "
        f"scan, the internal-disclosure scan and the identity check would all "
        f"be skipped, and the push would look exactly like a checked one.\n"
        f"    {hooks.INSTALL_COMMAND}")


# ======================================================================
# A throwaway venv
# ======================================================================
# A venv harness copied into each consumer differs only in a temp-dir prefix and
# in whether it pre-installs the distribution, and drifts the way copies do: one
# keeps the install in the fixture and another moves it into each test, so the
# same-named fixture means two different things depending on which file you are
# reading. One body here, with the difference as a parameter.

def run_checked(cmd, *, timeout: int = 600, check: bool = True,
                env=None, cwd=None):
    """Run a command and, on failure, raise with BOTH streams attached.

    The tails matter: pip's actual complaint is usually the last thing on
    stdout, and a bare CalledProcessError in a CI log tells you a number.

    `env` and `cwd` are here so that one signature serves every caller. A
    superset with defaults costs nothing; several functions with the same name
    and different signatures cost a reader every time.
    """
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                       timeout=timeout, env=env,
                       cwd=str(cwd) if cwd is not None else None)
    if check and r.returncode != 0:
        raise AssertionError(
            f"{' '.join(str(c) for c in cmd)} exited {r.returncode}\n"
            f"--- stdout ---\n{r.stdout[-3000:]}\n"
            f"--- stderr ---\n{r.stderr[-3000:]}")
    return r


def make_venv(target, *, upgrade_pip: bool = True):
    """Create a venv at `target` and return its interpreter.

    Separate from `throwaway_venv` because two wrapper tests build their venv
    inside a workspace that outlives it - the engine tarball and a private
    cache dir live in the same directory, and re-downloading 110 MB per test is
    what the shared workspace exists to avoid.
    """
    import sys

    target = Path(target)
    run_checked([sys.executable, "-m", "venv", target], timeout=300)
    py = venv_python(target)
    assert py.exists(), f"no venv python at {py}"
    if upgrade_pip:
        run_checked([py, "-m", "pip", "install", "--upgrade", "pip", "--quiet"],
                    timeout=300)
    return py


def venv_python(venv_dir: Path) -> Path:
    """The interpreter inside a venv, on either platform."""
    import os
    bindir = "Scripts" if os.name == "nt" else "bin"
    name = "python.exe" if os.name == "nt" else "python"
    return Path(venv_dir) / bindir / name


@contextlib.contextmanager
def throwaway_venv(prefix: str, *, install=None, timeout: int = 900):
    """An empty venv with nothing but pip, removed on the way out.

    `install` is a distribution to pre-install, or None to leave the
    environment empty so a test can install into it and watch that happen.
    Both shapes are needed; naming the difference is cheaper than two fixtures
    that share a name and do not share a meaning.
    """
    import shutil
    import tempfile

    root = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        py = make_venv(root / "venv")
        if install:
            run_checked([py, "-m", "pip", "install", "--no-cache-dir", install],
                        timeout=timeout)
        yield py
    finally:
        shutil.rmtree(root, ignore_errors=True)
