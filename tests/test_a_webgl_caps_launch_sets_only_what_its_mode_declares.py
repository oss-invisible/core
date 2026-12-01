"""A WebGL caps launch sets only what its mode declares: nothing, one variable, one preference, or Marionette.

scripts/retail/run_webgl_caps.py starts the official Firefox in one of four modes. No browser starts here: a stand-in plays
the browser, and the test looks at what exists on disk, in the profile and in the install folder, at the moment it is
spawned, and at the command and environment it is given. Held here:

  * `plain` is the launch of run_retail_capture.py (same command, empty profile, no MOZ_* variable); `egl` adds
    MOZ_WEBGL_FORCE_EGL=1 and nothing else; `force` adds a user.js of exactly `webgl.force-enabled` = true and nothing else;
    `info` adds -marionette, a user.js of the Marionette port only, and MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1;
  * the script accepts one preference, `webgl.force-enabled=true`, in mode `force`: any other name, any other value, the
    preference in another mode, or `force` without it, is refused before anything starts (exit status 2);
  * the guard refuses a launch that sets more (a pref, a policy, an automation argument, a MOZ_* variable), also when
    a stand-in browser would have started with it;
  * the runner's own MOZ_* variables are not passed on and their names are recorded;
  * every process of the install folder is ended and counted, and a launch with one left, a timeout or no result is not a pass;
  * the info mode reads, from the chrome, getFeatureStatus of FEATURE_WEBGL and FEATURE_WEBGL2 with their failure ids
    and the adapter, and stores the answer as gfxinfo.
"""
from __future__ import annotations

import http.client
import itertools
import json
import os
import threading
import time
from pathlib import Path

import pytest

from _retail_scripts import ROOT, load

pytestmark = pytest.mark.integration

caps = load("run_webgl_caps")
launcher = load("run_retail_capture")
FIREFOX = "firefox.exe" if os.name == "nt" else "firefox"
RESULT = json.dumps({"format": "webgl-caps/1", "meta": {}, "contexts": {"webgl": {"context": True}, "webgl2": {"context": False}}}).encode()


class FakeTable(launcher.ProcessTable):
    def __init__(self, alive=(101, 102), stubborn=False):
        self.alive, self.stubborn, self.killed = set(alive), stubborn, []

    def under(self, directory):
        return sorted(self.alive)

    def kill_tree(self, pid):
        self.killed.append(pid)
        if not self.stubborn:
            self.alive.discard(pid)


class Browser:
    """Plays Firefox: records what exists when it is spawned, then loads the page and posts a result."""

    def __init__(self, install: Path, answer: bool = True):
        self.install, self.answer, self.seen, self.pid = install, answer, None, 101

    def poll(self):
        return None

    def __call__(self, command, env, **_kw):
        profile = Path(command[command.index("-profile") + 1])
        self.seen = {"command": list(command), "env": dict(env), "profile": sorted(p.name for p in profile.iterdir()),
                     "user_js": (profile / "user.js").read_text(encoding="utf-8") if (profile / "user.js").exists() else None}
        if self.answer and "-marionette" not in command:
            port = int(command[-1].split(":")[2].split("/")[0])
            threading.Thread(target=self._visit, args=(port, command[-1].split("?", 1)[1]), daemon=True).start()
        return self

    @staticmethod
    def _visit(port, label):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/?" + label)
        c.getresponse().read()
        c.request("POST", "/result?" + label, body=RESULT)
        c.getresponse().read()
        c.close()


class Chrome:
    """Plays the Marionette client: records its calls, answers the chrome script with a gfxinfo."""

    INFO = {"format": "webgl-caps-gfxinfo/1", "features": {"WEBGL2": {"status": "BLOCKED_DRIVER_VERSION", "failure_id": "FEATURE_FAILURE_X"}}}

    def __init__(self, port):
        self.port, self.calls = port, []

    def connect(self):
        self.calls.append("connect")

    def new_session(self):
        self.calls.append("new_session")

    def execute_script(self, script, args=None, context=None):
        self.calls.append(("execute_script", context, script))
        return self.INFO

    def delete_session(self):
        self.calls.append("delete_session")

    def close(self):
        self.calls.append("close")


@pytest.fixture
def install(tmp_path):
    core = tmp_path / "core"
    core.mkdir()
    (core / FIREFOX).write_bytes(b"MZ")
    return core


def _launch(install, tmp_path, mode, browser, name="x", pairs=(), table=None, base_env=None, timeout=5.0, **kw):
    ticks = itertools.count()
    return caps.launch(mode, name, install, tmp_path / "out", pairs, timeout, spawn=browser, table=table or FakeTable(),
                       clock=lambda: float(next(ticks)) / 10, sleep=lambda s: time.sleep(0.005),
                       base_env={"PATH": "x"} if base_env is None else base_env, **kw)


def _moz(env):
    return {k: v for k, v in env.items() if k.upper().startswith("MOZ_")}


# --------------------------------------------------------------------------- what each mode launches


def test_the_plain_mode_is_the_launch_of_the_plain_capture_and_stores_the_result(install, tmp_path):
    browser = Browser(install)
    record = _launch(install, tmp_path, "plain", browser, name="a")
    command = browser.seen["command"]
    port = int(command[-1].split(":")[2].split("/")[0])
    assert command == launcher.launch_command(install / FIREFOX, Path(command[3]), port, "1")
    assert browser.seen["profile"] == [] and _moz(browser.seen["env"]) == {}
    assert record["ended"] == "result" and caps.succeeded(record) and record["processes_left"] == 0
    assert json.loads((tmp_path / "out" / "a.json").read_text(encoding="utf-8"))["format"] == "webgl-caps/1"
    assert json.loads((tmp_path / "out" / "launch-a.json").read_text(encoding="utf-8"))["mode"] == "plain"


def test_the_egl_mode_sets_one_variable_and_nothing_else(install, tmp_path):
    browser = Browser(install)
    _launch(install, tmp_path, "egl", browser, name="egl")
    assert browser.seen["profile"] == [] and _moz(browser.seen["env"]) == {"MOZ_WEBGL_FORCE_EGL": "1"}
    assert len(browser.seen["command"]) == 5


def test_the_force_mode_writes_a_user_js_of_exactly_the_one_preference(install, tmp_path):
    browser = Browser(install)
    record = _launch(install, tmp_path, "force", browser, name="a2", pairs=["webgl.force-enabled=true"])
    assert browser.seen["profile"] == ["user.js"]
    assert browser.seen["user_js"] == 'user_pref("webgl.force-enabled", true);\n'
    assert _moz(browser.seen["env"]) == {} and len(browser.seen["command"]) == 5
    assert caps.succeeded(record) and record["preferences"] == {"webgl.force-enabled": True}


def test_the_info_mode_is_marionette_with_its_port_and_its_one_variable_and_reads_the_chrome(install, tmp_path):
    browser, made = Browser(install), []

    def chrome(port):
        made.append(Chrome(port))
        return made[-1]

    record = _launch(install, tmp_path, "info", browser, name="gfxinfo", client_factory=chrome)
    command = browser.seen["command"]
    assert command[1:5] == ["-no-remote", "-profile", command[3], "-marionette"] and command[5] == "about:blank" and len(command) == 6
    assert browser.seen["profile"] == ["user.js"]
    assert browser.seen["user_js"] == f'user_pref("marionette.port", {made[0].port});\n'
    assert _moz(browser.seen["env"]) == {"MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"}
    call = next(c for c in made[0].calls if isinstance(c, tuple))
    assert call[1] == "chrome" and made[0].calls[-1] == "close"
    assert caps.succeeded(record)
    assert json.loads((tmp_path / "out" / "gfxinfo.json").read_text(encoding="utf-8")) == Chrome.INFO


def test_the_chrome_script_reads_the_webgl_feature_statuses_with_their_failure_ids_and_the_adapter():
    script = caps.INFO_SCRIPT
    assert "getFeatureStatus(" in script and "Ci.nsIGfxInfo[\"FEATURE_\" + name]" in script
    assert '"WEBGL", "WEBGL2"' in script and "failure.value" in script and "failure_id" in script
    for key in ("adapterVendorID", "adapterDeviceID", "adapterDriverVersion", "adapterDescription"):
        assert key in script, key


def test_the_runner_s_own_moz_variables_are_not_passed_on_and_their_names_are_recorded(install, tmp_path):
    browser = Browser(install)
    record = _launch(install, tmp_path, "plain", browser, base_env={"PATH": "x", "MOZ_SOMETHING": "1", "moz_lower": "1"})
    assert _moz(browser.seen["env"]) == {} and record["env_not_passed"] == ["MOZ_SOMETHING", "moz_lower"]
    assert caps.succeeded(record)


# --------------------------------------------------------------------------- the one preference


@pytest.mark.parametrize("mode, pairs", [
    ("force", ["webgl.disabled=false"]),
    ("force", ["privacy.resistFingerprinting=true"]),
    ("force", ["webgl.force-enabled=false"]),
    ("force", ["webgl.force-enabled=1"]),
    ("force", ["webgl.force-enabled=true", "webgl.msaa-force=true"]),
    ("force", []),
    ("plain", ["webgl.force-enabled=true"]),
    ("egl", ["webgl.force-enabled=true"]),
    ("info", ["webgl.force-enabled=true"]),
])
def test_a_preference_other_than_webgl_force_enabled_true_in_force_mode_is_refused(mode, pairs):
    with pytest.raises(caps.CapsError):
        caps.parse_prefs(mode, pairs)


def test_the_one_allowed_preference_is_accepted():
    assert caps.parse_prefs("force", ["webgl.force-enabled=true"]) == {"webgl.force-enabled": True}
    assert caps.parse_prefs("plain", []) == {} and caps.parse_prefs("info", []) == {}


def test_the_command_line_refuses_another_preference_with_status_2_before_anything_starts(install, tmp_path, monkeypatch, capsys):
    spawned = []
    monkeypatch.setattr(caps.subprocess, "Popen", lambda *a, **k: spawned.append(a))
    status = caps.main(["launch", "--mode", "force", "--pref", "javascript.enabled=false", "--name", "a2",
                        "--install", str(install), "--out", str(tmp_path / "out")])
    assert status == 2 and spawned == [] and not (tmp_path / "out").exists()
    assert "no other" in capsys.readouterr().err


def test_the_command_line_refuses_a_name_that_is_not_a_plain_file_name(install, tmp_path):
    assert caps.main(["launch", "--mode", "plain", "--name", "../a", "--install", str(install), "--out", str(tmp_path / "out")]) == 2


# --------------------------------------------------------------------------- the guard


def _declared(tmp_path, install, mode, user_js=None, extra_env=None):
    profile = tmp_path / "p"
    profile.mkdir(exist_ok=True)
    port = 4321
    prefs = dict(caps.MODES[mode].prefs)
    if caps.MODES[mode].marionette:
        prefs["marionette.port"] = port
    if prefs:
        (profile / "user.js").write_text(caps.user_js(prefs), encoding="utf-8")
    env = dict(caps.MODES[mode].env, **(extra_env or {}))
    return caps.command_of(mode, install / FIREFOX, profile, port), profile, env, prefs, port


@pytest.mark.parametrize("mode", ["plain", "egl", "force", "info"])
def test_the_guard_accepts_each_declared_launch(install, tmp_path, mode):
    command, profile, env, prefs, port = _declared(tmp_path, install, mode)
    caps.assert_launch(mode, command, profile, install, env, prefs, port)


@pytest.mark.parametrize("mode, mutate, expected", [
    ("plain", lambda p, i, e, c: (p / "user.js").write_text("// x"), "profile is not empty"),
    ("plain", lambda p, i, e, c: (p / "prefs.js").write_text("// x"), "prefs.js"),
    ("plain", lambda p, i, e, c: (p / "policies.json").write_text("{}"), "policies.json"),
    ("plain", lambda p, i, e, c: e.update(MOZ_LOG="x"), "MOZ_*"),
    ("plain", lambda p, i, e, c: e.update(MOZ_REMOTE_ALLOW_SYSTEM_ACCESS="1"), "MOZ_*"),
    ("plain", lambda p, i, e, c: c.insert(3, "-marionette"), "the command is"),
    ("plain", lambda p, i, e, c: ((i / "distribution").mkdir(), (i / "distribution" / "policies.json").write_text("{}")), "distribution/policies.json"),
    ("egl", lambda p, i, e, c: e.pop("MOZ_WEBGL_FORCE_EGL"), "MOZ_*"),
    ("egl", lambda p, i, e, c: e.update(MOZ_WEBGL_FORCE_EGL="0"), "MOZ_*"),
    ("force", lambda p, i, e, c: (p / "user.js").write_text('user_pref("webgl.force-enabled", true);\nuser_pref("webgl.disabled", false);\n'), "user.js is not exactly"),
    ("force", lambda p, i, e, c: (p / "user.js").unlink(), "profile holds"),
    ("info", lambda p, i, e, c: e.update(MOZ_LOG="x"), "MOZ_*"),
    ("info", lambda p, i, e, c: c.pop(), "the command is"),
])
def test_the_guard_refuses_a_launch_that_sets_more_than_its_mode_declares(install, tmp_path, mode, mutate, expected):
    command, profile, env, prefs, port = _declared(tmp_path, install, mode)
    mutate(profile, install, env, command)
    with pytest.raises(caps.CapsError, match=expected):
        caps.assert_launch(mode, command, profile, install, env, prefs, port)


def test_the_guard_runs_before_the_spawn_on_what_would_be_spawned(install, tmp_path, monkeypatch):
    """A launch environment that leaks a MOZ_* variable never reaches the browser: the record says why."""
    monkeypatch.setattr(caps, "launch_env", lambda base, mode: (dict(base, MOZ_MARIONETTE="1"), []))
    browser = Browser(install)
    record = _launch(install, tmp_path, "plain", browser)
    assert browser.seen is None and record["ended"] == "error" and "MOZ_MARIONETTE" in record["error"] and not caps.succeeded(record)


# --------------------------------------------------------------------------- the end of a launch


def test_every_process_of_the_install_folder_is_ended_and_counted(install, tmp_path):
    table = FakeTable()
    record = _launch(install, tmp_path, "plain", Browser(install), table=table)
    assert table.alive == set() and record["processes_left"] == 0 and {101, 102} <= set(table.killed)


def test_a_process_that_will_not_end_is_not_a_pass(install, tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "KILL_ROUNDS", 3)
    record = _launch(install, tmp_path, "plain", Browser(install), table=FakeTable(stubborn=True))
    assert record["processes_left"] == 2 and not caps.succeeded(record)


def test_a_browser_that_never_answers_times_out_and_writes_no_result(install, tmp_path):
    record = _launch(install, tmp_path, "plain", Browser(install, answer=False), name="a", timeout=1.0)
    assert record["ended"] == "timeout" and not caps.succeeded(record)
    assert not (tmp_path / "out" / "a.json").exists() and (tmp_path / "out" / "launch-a.json").exists()


def test_a_chrome_that_cannot_be_reached_is_an_error_and_the_process_is_still_ended(install, tmp_path):
    class Dead(Chrome):
        def connect(self):
            raise OSError("no marionette")

    table = FakeTable()
    record = _launch(install, tmp_path, "info", Browser(install), name="gfxinfo", table=table, client_factory=Dead)
    assert record["ended"] == "error" and "no marionette" in record["error"] and table.alive == set() and not caps.succeeded(record)


def test_the_end_command_counts_the_processes_left(install, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "ProcessTable", lambda: FakeTable(alive=()))
    assert caps.main(["end", "--install", str(install)]) == 0
    assert "left: 0" in capsys.readouterr().out
    monkeypatch.setattr(launcher, "ProcessTable", lambda: FakeTable(stubborn=True))
    monkeypatch.setattr(launcher, "KILL_ROUNDS", 2)
    assert caps.main(["end", "--install", str(install)]) == 1


def test_the_meta_file_names_the_request_and_the_runner_and_no_path(tmp_path):
    (tmp_path / "a.json").write_text("{}", encoding="utf-8")
    meta = caps.write_meta(tmp_path, "windows", ROOT / "captures" / "WEBGL_CAPS_REQUEST.json",
                           {"GITHUB_RUN_ID": "7", "GITHUB_SHA": "abc", "RUNNER_OS": "Windows"})
    assert meta["firefox_version"] == "159.0" and meta["round"] == 1 and meta["platform"] == "windows"
    assert meta["github"]["run_id"] == "7" and meta["files"] == ["a.json"]
    text = (tmp_path / "meta.json").read_text(encoding="utf-8")
    assert "\\" not in text and "Users" not in text
