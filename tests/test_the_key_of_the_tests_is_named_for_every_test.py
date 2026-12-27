"""The run has one tracking key, and its directory is in the environment of every test: of the fixtures of a module, of the test
itself and of the processes it starts (`tests/conftest.py`).

`invisible_core.testing.world` takes the library's variables out of the environment around every test that is not `e2e` and gives
back only what was there before the test. A name set once for the whole run is therefore gone after the first test: the tests
that start a client in a process of its own then failed with "there is no tracking key" from their second test on."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

from invisible_core import environment, tracking

_READ_THE_KEY = ("from invisible_core import environment, tracking; import os, sys; "
                 "sys.exit(0 if tracking.read_key(os.environ.get(environment.TRACKING_DIR, '')) else 1)")


def _named_with_a_key() -> bool:
    folder = os.environ.get(environment.TRACKING_DIR)
    return bool(folder) and tracking.read_key(folder) is not None


@pytest.fixture(scope="module")
def born_in_the_middle_of_the_module():
    return _named_with_a_key()


def test_the_first_test_of_the_module_has_the_key():
    assert _named_with_a_key()


def test_the_test_after_it_has_the_key_too():
    assert _named_with_a_key()


def test_a_module_fixture_born_after_the_first_test_has_the_key(born_in_the_middle_of_the_module):
    assert born_in_the_middle_of_the_module


# Two turns, so that the second is asked for even when this test is run alone (the proof of its registry row): the first test
# of a process is the one that had the key already.
@pytest.mark.parametrize("turn", ["first", "next"])
def test_a_process_a_test_starts_has_the_key(turn):
    done = subprocess.run([sys.executable, "-c", _READ_THE_KEY], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
