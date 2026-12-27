"""A test that builds a toy git repository works in that repository, whatever the environment it was started from names.

Defect, with its fixture in `tests/conftest.py`:

  * git exports `GIT_DIR` and its siblings to a hook (pre-push sets it), and a person can set one by hand. With one inherited, the
    `git init` and `git commit` of every test that builds a toy repository address THAT repository: the commits land in the real
    clone and `core.bare` is set there. Only the hook cleared the variables, for the gates it launches, so a suite started any other
    way was not safe. The fixture deletes every variable of `invisible_core.hooks.HOOK_LOCATION_VARIABLES` for every default test.
  * A Git Bash that exports `MSYS_NO_PATHCONV=1` hands it to every test. Git for Windows then passes a `file:///C:/...` URL to
    `git-upload-pack` as `/C:/...`, untranslated, and the tests that clone a toy repository over a file URL (the only way to make a
    shallow clone of it) fail with "does not appear to be a git repository". The fixture deletes every variable of
    `invisible_core.hooks.GIT_PATH_TRANSLATION_VARIABLES` too.

Each case runs a real pytest session with the repository's own `tests/conftest.py`, and reads the verdict and the state it left.
A case that cannot fail is not a check: with the fixture taken out of the conftest, every one of these goes red.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

from invisible_core.hooks import HOOK_LOCATION_VARIABLES as _LOCATION
from invisible_core.hooks import GIT_PATH_TRANSLATION_VARIABLES as _TRANSLATION

pytestmark = pytest.mark.unit

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFTEST = ROOT / "tests" / "conftest.py"

#: One test per way the toy repositories are built: the helper that gives `git` its identity, the one that does not, a script run
#: against its own clone, the hook's own tests, and the gates that read `git ls-files` of this repository.
THE_TOY_REPOSITORIES = [
    "tests/test_regressions_prove.py::test_a_fix_the_clone_lacks_is_fetched_from_origin",
    "tests/test_regressions_registry.py::test_a_due_row_with_its_result_passed_is_green",
    "tests/test_regressions_registry.py::test_a_shallow_clone_that_cannot_decide_is_red",
    "tests/test_a_release_is_proved_with_the_wrapper_that_ships_with_it.py::test_on_a_tag_an_equal_base_is_green",
    "tests/test_hook_policy.py::test_a_push_from_a_worktree_runs_both_workbench_scanners",
    "tests/test_english.py::test_the_green_says_what_it_looked_at",
    "tests/test_no_machine_paths_in_the_repo.py::test_every_allowance_is_still_needed",
]

_IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@users.noreply.github.com",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@users.noreply.github.com"}


def _clean_env():
    env = {k: v for k, v in os.environ.items() if k not in _LOCATION}
    env.update(_IDENTITY)
    return env


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=str(cwd), env=_clean_env(), capture_output=True,
                          text=True, check=True).stdout.strip()


def _sentinel(path):
    """A repository standing for the one the hook is about: one commit, not bare."""
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "commit", "-q", "--allow-empty", "-m", "sentinel")
    return path


def _state(repo):
    return {"head": _git(repo, "rev-parse", "HEAD"), "commits": _git(repo, "rev-list", "--count", "--all"),
            "bare": _git(repo, "config", "core.bare"), "status": _git(repo, "status", "--porcelain")}


def _session(directory, *args, extra_env=None):
    env = dict(os.environ, **(extra_env or {}))
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args], cwd=str(directory), env=env,
                          capture_output=True, text=True, timeout=600)


def _out(r):
    return r.stdout + r.stderr


def _inner(tmp_path, tests):
    """A rootdir laid out as this repository is: its `tests/conftest.py`, the one file of the core that conftest loads by its
    path, and `tests` as the one test file."""
    folder = tmp_path / "inner"
    loaded = folder / "src" / "invisible_core" / "testing"
    loaded.mkdir(parents=True)
    (loaded / "hidden_keys.py").write_bytes((ROOT / "src" / "invisible_core" / "testing" / "hidden_keys.py").read_bytes())
    (folder / "tests").mkdir()
    (folder / "pytest.ini").write_bytes(b"[pytest]\nmarkers =\n    e2e: needs the world\n    unit: pure\n")
    (folder / "tests" / "conftest.py").write_bytes(CONFTEST.read_bytes())
    (folder / "tests" / "test_inner.py").write_bytes(textwrap.dedent(tests).encode())
    return folder


def test_a_toy_repository_is_built_where_the_test_says_whatever_git_dir_names(tmp_path):
    """The shape of the incident, with git itself. `GIT_DIR` and `GIT_WORK_TREE` name the hook's repository; a test builds a toy
    one and commits in it. The toy repository gets the commit and the named one is left exactly as it was.

    Known-bad: take the fixture `_git_in_a_test_is_nobodys_git` out of the conftest. The toy `init` then lands in the sentinel,
    `core.bare` changes there and the toy repository is never made."""
    sentinel = _sentinel(tmp_path / "hooks-repository")
    before = _state(sentinel)
    folder = _inner(tmp_path, '''
        import os
        import subprocess

        def test_the_toy_repository_gets_the_commit(tmp_path):
            assert "GIT_DIR" not in os.environ and "GIT_WORK_TREE" not in os.environ
            toy = tmp_path / "toy"
            toy.mkdir()
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@users.noreply.github.com",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@users.noreply.github.com")
            for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "toy"]):
                subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=toy, env=env, check=True, capture_output=True)
            assert (toy / ".git").is_dir(), "the toy repository was never made"
            assert subprocess.run(["git", "-C", str(toy), "log", "--format=%s"], env=env, check=True, capture_output=True,
                                  text=True).stdout.split() == ["toy"]
    ''')
    r = _session(folder, extra_env={"GIT_DIR": str(sentinel / ".git"), "GIT_WORK_TREE": str(sentinel)})
    assert r.returncode == 0 and "1 passed" in _out(r), _out(r)
    assert _state(sentinel) == before, "the toy commit landed in the repository the environment named"


def test_the_suite_is_safe_to_start_with_the_hooks_variables_set(tmp_path):
    """The tests of this repository that build toy repositories, and the ones that ask git about this one, started with every
    location variable naming a sentinel: all pass, and the sentinel is as it was.

    Known-bad: take the fixture out of the conftest. `pytest` then fails these tests and the sentinel holds the toy commits."""
    sentinel = _sentinel(tmp_path / "hooks-repository")
    before = _state(sentinel)
    r = _session(ROOT, *THE_TOY_REPOSITORIES,
                 extra_env={"GIT_DIR": str(sentinel / ".git"), "GIT_WORK_TREE": str(sentinel),
                            "GIT_INDEX_FILE": str(sentinel / ".git" / "index"),
                            "GIT_OBJECT_DIRECTORY": str(sentinel / ".git" / "objects")})
    assert r.returncode == 0 and "%d passed" % len(THE_TOY_REPOSITORIES) in _out(r), _out(r)[-3000:]
    assert _state(sentinel) == before, "a toy repository's commit landed in the repository the environment named"


def test_a_global_git_configuration_is_not_read(tmp_path):
    """The user's configuration (`user.name`, `init.defaultBranch`, `commit.gpgsign`...) decides nothing in a toy repository.
    The inner test reads a key that only the machine's configuration could hold, through the same `git` a test would run."""
    mine = tmp_path / "gitconfig"
    mine.write_bytes(b"[user]\n\tname = somebody-on-this-machine\n")
    folder = _inner(tmp_path, '''
        import subprocess

        def test_the_name_of_the_machine_is_not_known_to_git(tmp_path):
            out = subprocess.run(["git", "config", "--global", "--get", "user.name"], cwd=tmp_path, capture_output=True, text=True)
            assert out.stdout.strip() == "", out.stdout
    ''')
    r = _session(folder, extra_env={"GIT_CONFIG_GLOBAL": str(mine)})
    assert r.returncode == 0 and "1 passed" in _out(r), _out(r)


#: The toy repositories that are cloned over a `file://` URL: a shallow clone of a local repository is made only that way.
THE_FILE_URL_CLONES = [
    "tests/test_regressions_prove.py::test_a_fix_the_clone_lacks_is_fetched_from_origin",
    "tests/test_regressions_registry.py::test_a_shallow_clone_that_cannot_decide_is_red",
]


def test_a_toy_repository_is_cloned_over_a_file_url_whatever_the_shell_says_about_path_translation(tmp_path):
    """The tests that clone a toy repository over a `file://` URL, started with every variable of the MSYS layer that turns path
    translation off: both pass. These variables mean something only to Git for Windows; on Linux git ignores them, so the case is
    a check on Windows and a plain pass on Linux.

    Known-bad: take `GIT_PATH_TRANSLATION_VARIABLES` out of the fixture. On Windows both tests then fail at their `git clone`:
    "fatal: '/C:/...' does not appear to be a git repository"."""
    r = _session(ROOT, *THE_FILE_URL_CLONES, extra_env={name: "1" if name == "MSYS_NO_PATHCONV" else "*" for name in _TRANSLATION})
    assert r.returncode == 0 and "%d passed" % len(THE_FILE_URL_CLONES) in _out(r), _out(r)[-3000:]


#: The tests that run the pre-push policy, or its stub, on a repository of their own.
THE_NESTED_HOOKS = ["tests/test_release_wiring.py", "tests/test_hook_policy.py", "tests/test_identity_gate.py"]


def test_a_pushers_hook_configuration_does_not_reach_a_test_that_runs_the_hook(tmp_path):
    """The tests that run the hook on their own toy repositories, started with every variable of the pusher's hook configuration
    set (a scanner path that exists, a declared skip, an interpreter): all pass.

    Known-bad: take `HOOK_POLICY_VARIABLES` out of the fixture. The nested hook then scans the toy range with the pusher's scanner
    ("cannot read the range b..a"), or a pusher's `=skip` turns off the gate a test is about."""
    from invisible_core.hooks import HOOK_POLICY_VARIABLES
    scanner = tmp_path / "scanner.py"
    scanner.write_bytes(b"import sys\nsys.exit(0)\n")
    pusher = {name: "skip" for name in HOOK_POLICY_VARIABLES if name.endswith("_CHECK")}
    pusher.update({"INVISIBLE_NAME_CHECK": str(scanner), "INVISIBLE_DISCLOSURE_CHECK": str(scanner),
                   "INVISIBLE_GATE_PYTHON": sys.executable})
    r = _session(ROOT, *THE_NESTED_HOOKS, extra_env=pusher)
    assert r.returncode == 0 and " failed" not in _out(r) and " error" not in _out(r), _out(r)[-3000:]
