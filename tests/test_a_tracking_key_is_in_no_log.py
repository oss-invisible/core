"""A tracking key is a secret and the log of a run of a public repository is public: no repr and no message shows one, the
runner is told to hide the one a run makes, and no report or junit file of a suite holds one."""
from __future__ import annotations

import base64
import os
import subprocess
import sys

import pytest

from invisible_core import environment, tracking
from invisible_core.testing import tracking as lab

pytestmark = pytest.mark.unit

#: Of the shape of a key, and opening nothing.
FAKE = "tk1." + "A" * 60 + "." + "b" * 86


def test_a_key_is_in_no_repr_and_no_message():
    key = tracking.Key(FAKE, "p1", "lab", 1, 2, "http://127.0.0.1:9")
    for shown in (repr(key), str(key), "%s" % (key,), repr([key]), str(tracking.TrackingError(key)),
                  repr(ValueError("renewing", key))):
        assert "tk1." not in shown and "bbbbbbbb" not in shown, shown
    assert "kind='lab'" in repr(key), "it still says which key it is"


@pytest.mark.parametrize("actions", [True, False], ids=["github", "a-machine"])
def test_a_run_of_github_is_told_to_hide_the_key_it_makes(monkeypatch, capsys, tmp_path, actions):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    seed = Ed25519PrivateKey.generate().private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    monkeypatch.setattr(lab, "_taken", "")
    monkeypatch.setenv(lab.SECRET, base64.urlsafe_b64encode(seed).decode("ascii").rstrip("="))
    if actions:
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    else:
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    folder = str(tmp_path / "key")
    assert lab.main([folder]) == 0
    out, err = capsys.readouterr()
    key = tracking.ensure_key(folder)
    assert out == "%s=%s\n" % (environment.TRACKING_DIR, folder), "stdout goes to the environment of the steps after"
    assert err == ("::add-mask::%s\n" % key.text if actions else "")


#: Failures of the shapes that show a key: a dataclass that holds the header, what the test printed, a value computed from
#: the key inside the assert, two keys compared, and two that differ in the middle.
_RED = '''
import dataclasses
import hashlib

KEY = "tk1." + "A" * 60 + "." + "b" * 86


@dataclasses.dataclass
class Diary:
    headers: dict


def test_the_repr_of_what_holds_the_header_and_a_print():
    print("sent with " + KEY)
    assert not Diary({"authorization": "Bearer " + KEY})


def test_a_value_computed_from_the_key_inside_the_assert():
    assert hashlib.sha256(KEY.encode("ascii")).hexdigest() == ""


def test_two_keys_compared():
    assert KEY == KEY[:-1] + "c"


def test_two_keys_that_differ_in_the_middle():
    assert KEY == KEY.replace("A.b", "C.b")
'''


@pytest.mark.parametrize("verbosity", ["-v", "-q"])
def test_no_report_and_no_junit_file_holds_a_key(tmp_path, verbosity):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_red.py").write_text(_RED, encoding="utf-8")
    env = {name: value for name, value in os.environ.items() if name not in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")}
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "invisible_core.testing.hidden_keys", "-p", "no:cacheprovider",
         "-p", "no:randomly", verbosity, "--tb=short", "-rfEs", "--junitxml=report.xml", "test_red.py"],
        cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=120)
    assert ran.returncode == 1 and "4 failed" in ran.stdout, ran.stdout[-2000:] + ran.stderr[-2000:]
    junit = (tmp_path / "report.xml").read_text(encoding="utf-8")
    for written, said in ((ran.stdout + ran.stderr, "<hidden>"), (junit, "&lt;hidden&gt;")):
        assert "A" * 40 not in written, "no key"
        assert "b" * 40 not in written, "no signature, with its tk1. or without"
        assert "tk1." + said in written


def test_the_reports_of_this_suite_are_rewritten(request):
    """The conftest of this suite loads the hook from its file, not by a plugin name: it is registered all the same."""
    hooks = request.config.pluginmanager.hook.pytest_runtest_makereport.get_hookimpls()
    assert "pytest_no_key_in_a_report" in [one.function.__name__ for one in hooks]
