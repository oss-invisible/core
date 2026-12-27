"""A variable a test assigns to `os.environ` is gone when the test ends.

`monkeypatch` gives back only what it set. A library call that assigns the variable itself, or a test that writes `os.environ` by
hand, leaves it set for every test after it, in whatever file comes next: a result that depends on the order and passes alone. The
fixture `_the_environment_is_given_back` in `tests/conftest.py` puts back, after each test, what the test changed.

Each case runs a real pytest session with the repository's own `tests/conftest.py`. A case that cannot fail is not a check: with the
fixture taken out of the conftest, both go red.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

pytestmark = pytest.mark.unit

CONFTEST = pathlib.Path(__file__).resolve().parents[1] / "tests" / "conftest.py"


def _session(directory, extra_env=None):
    env = dict(os.environ, **(extra_env or {}))
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=str(directory), env=env,
                          capture_output=True, text=True, timeout=600)


def _out(r):
    return r.stdout + r.stderr


def _inner(tmp_path, tests):
    """A rootdir laid out as this repository is: its `tests/conftest.py`, the one file of the core that conftest loads by its
    path, and `tests` as the one test file."""
    folder = tmp_path / "inner"
    loaded = folder / "src" / "invisible_core" / "testing"
    loaded.mkdir(parents=True)
    (loaded / "hidden_keys.py").write_bytes((CONFTEST.parents[1] / "src" / "invisible_core" / "testing" / "hidden_keys.py").read_bytes())
    (folder / "tests").mkdir()
    (folder / "pytest.ini").write_text("[pytest]\nmarkers =\n    e2e: needs the world\n    unit: pure\n", encoding="utf-8", newline="\n")
    (folder / "tests" / "conftest.py").write_bytes(CONFTEST.read_bytes())
    (folder / "tests" / "test_inner.py").write_bytes(textwrap.dedent(tests).encode())
    return folder


def test_a_variable_a_test_assigns_is_gone_in_the_test_after_it(tmp_path):
    """The order-dependent shape, run in the order that leaks: the first test writes `os.environ` itself, the second must not see it.

    Known-bad: take the fixture `_the_environment_is_given_back` out of the conftest. The second test then reads the variable."""
    folder = _inner(tmp_path, '''
        import os

        def test_a_first_leaks():
            os.environ["LEAKED_BY_THE_FIRST_TEST"] = "1"

        def test_b_second_reads():
            assert "LEAKED_BY_THE_FIRST_TEST" not in os.environ
    ''')
    r = _session(folder)
    assert r.returncode == 0 and "2 passed" in _out(r), _out(r)


def test_what_a_test_found_in_the_environment_is_still_there_after_it(tmp_path):
    """Giving back is not wiping: a variable the shell set, that a test removes, is back for the next one."""
    folder = _inner(tmp_path, '''
        import os

        def test_a_removes_it():
            del os.environ["SET_BY_THE_SHELL"]

        def test_b_finds_it():
            assert os.environ["SET_BY_THE_SHELL"] == "kept"
    ''')
    r = _session(folder, {"SET_BY_THE_SHELL": "kept"})
    assert r.returncode == 0 and "2 passed" in _out(r), _out(r)
