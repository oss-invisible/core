"""The install job (user-install.yml) loads the stack watchdog on a runner that has no dependency of the core.

The job installs pytest and packaging and nothing else: the package goes into a venv that the test builds from the index. Naming the watchdog
``-p invisible_core.testing.stack_watchdog`` imports ``invisible_core`` first and its dependencies with it, so pytest stops while loading the plugin
and no test runs: both install jobs of the publication of invisible-core 79.93.0 were red on ``No module named 'platformdirs'``.

The options of the job's own pytest command are read from the workflow and run here in an interpreter where only the standard library, pytest, what
pytest needs and the files of this tree can be imported, which is what the runner has.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

from invisible_core import install_job

ROOT = Path(__file__).resolve().parents[1]

#: Runs pytest with every installed distribution but pytest and what it needs hidden, as on the runner of the install job.
AS_ON_THE_RUNNER = """
import runpy, sys
from importlib.machinery import PathFinder

INSTALLED_THERE = {"_pytest", "pytest", "py", "pluggy", "iniconfig", "packaging", "pygments", "colorama"}


class NotInstalledThere:
    def find_spec(self, name, path=None, target=None):
        if path is None and name not in INSTALLED_THERE and name not in sys.stdlib_module_names:
            spec = PathFinder.find_spec(name)
            found = [spec.origin, *(spec.submodule_search_locations or [])] if spec else []
            if any(part in str(place) for place in found for part in ("site-packages", "dist-packages")):
                raise ModuleNotFoundError("No module named %r" % name, name=name)
        return None


sys.meta_path.insert(0, NotInstalledThere())
sys.argv = ["pytest", *sys.argv[1:]]
runpy.run_module("pytest", run_name="__main__", alter_sys=True)
"""

TEST_FILE = "tests/test_user_install_e2e.py"

SLOW_TEST = """
import os
import time

import pytest


@pytest.mark.e2e
def test_still_running_past_the_threshold():
    assert "PYTHONPATH" not in os.environ, "the options of the job hand a path to the processes a test starts"
    time.sleep(1.0)
"""


def _options_of_the_install_job() -> list:
    """What the job writes after ``python -m pytest``, up to the pipe."""
    text = (ROOT / install_job.WORKFLOW).read_text(encoding="utf-8")
    [command] = install_job._PYTEST.findall(text)
    words = shlex.split(command.replace("\\\n", " ").split("|")[0])
    assert words[:3] == ["python", "-m", "pytest"] and TEST_FILE in words, words
    return words[3:]


def _as_on_the_runner(*options: str):
    env = {name: value for name, value in os.environ.items() if name not in ("PYTHONPATH", "PYTEST_ADDOPTS", "PYTEST_PLUGINS")}
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"   # the runner of the job has no pytest plugin installed
    return subprocess.run([sys.executable, "-c", AS_ON_THE_RUNNER, *options, "-p", "no:cacheprovider"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)


def test_the_interpreter_of_these_tests_cannot_import_the_core():
    """The instrument itself: with the dependencies hidden, importing the core from this tree fails as it did on the runner."""
    done = _as_on_the_runner("-o", "addopts=", "-o", "pythonpath=src", "-p", "invisible_core.testing.stack_watchdog", "--collect-only", TEST_FILE)
    assert done.returncode != 0 and "ModuleNotFoundError" in done.stderr, done.stdout[-1500:] + done.stderr[-1500:]


def test_the_pytest_command_of_the_install_job_collects_on_the_runner():
    done = _as_on_the_runner(*_options_of_the_install_job(), "--collect-only", "-q")
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]


def test_the_watchdog_the_install_job_loads_writes_the_stack_of_a_slow_test(tmp_path):
    options = _options_of_the_install_job()
    assert "stack_watchdog_after=300" in options, "the limit of the install job is 300 seconds"
    slow = tmp_path / "test_slow.py"
    slow.write_text(SLOW_TEST, encoding="utf-8")
    options[options.index(TEST_FILE)] = str(slow)
    # The ini file of this tree stays the ini file, so that the options mean what they mean in the job; only the threshold is brought down.
    done = _as_on_the_runner(*options, "-c", str(ROOT / "pyproject.toml"), "--rootdir", str(ROOT), "-o", "stack_watchdog_after=0.2")
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]
    assert "Timeout (" in done.stderr and "in test_still_running_past_the_threshold" in done.stderr, done.stderr[-1500:]
