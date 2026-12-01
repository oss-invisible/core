"""One launch of the official retail Firefox that records what a page can read of WebGL, and the matching helpers.

    python scripts/retail/run_webgl_caps.py launch --mode plain|egl|force|info --name NAME --install DIR --out DIR
                                                   [--pref webgl.force-enabled=true] [--timeout 300]
    python scripts/retail/run_webgl_caps.py end --install DIR
    python scripts/retail/run_webgl_caps.py meta --out DIR --platform windows|linux [--request FILE]

`--install` is the extracted build (scripts/retail/firefox_build.py makes it): `core` on Windows, `firefox` on
Linux. Each launch gets a fresh, empty profile directory and writes OUT/NAME.json and OUT/launch-NAME.json.

The modes, and the only thing each one sets (`assert_launch` refuses a launch that sets anything else, before the
process is spawned):

  plain   `firefox -no-remote -profile <empty directory> http://127.0.0.1:<port>/?dpr1`, exactly the launch of
          scripts/retail/run_retail_capture.py: no preference, no policy, no automation, no MOZ_* variable. The page is
          captures/pages/webgl-caps-1.html; its result is NAME.json.
  egl     the plain launch with the one variable MOZ_WEBGL_FORCE_EGL=1 (Linux: EGL instead of GLX).
  force   the plain launch with a profile whose only file is a user.js holding `webgl.force-enabled` = true. That
          preference skips the blocklist gate on WebGL2 and changes no capability; it is allowed here and only here
          (a caps reference, not a persona capture), and it is the only preference the script accepts: `--pref` takes
          exactly `webgl.force-enabled=true`, and no other name or value.
  info    `firefox -no-remote -profile <directory> -marionette about:blank`, a user.js with `marionette.port` only, and
          the one variable MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1 that Marionette needs to run chrome script. It reads, from
          the chrome, nsIGfxInfo: getFeatureStatus of the WebGL features with their failure ids, and the adapter.

MOZ_* variables of the runner's environment are not passed on; their names are recorded in launch-NAME.json. Every
process of the install folder is ended, tree by tree, and counted when the launch is over; the exit status is 0 only
with a result and no process left.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import capture_server  # noqa: E402
import run_retail_capture as launcher  # noqa: E402

REPO = HERE.parents[1]
PAGE = REPO / "captures" / "pages" / "webgl-caps-1.html"
REQUEST = REPO / "captures" / "WEBGL_CAPS_REQUEST.json"
POLL_SECONDS = launcher.POLL_SECONDS
EXIT_CHECK_POLLS = launcher.EXIT_CHECK_POLLS
#: The page's URL query is `dpr1` (the plain launch of run_retail_capture.py): the file the capture server stores its result under.
RESULT_LABEL = "1"
MARIONETTE_ENV = {"MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"}
#: The one preference this script writes, in `force` mode: it skips the WebGL2 blocklist gate and changes no capability.
ALLOWED_PREFS: Dict[str, Any] = {"webgl.force-enabled": True}


class Mode:
    def __init__(self, env: Dict[str, str], prefs: Dict[str, Any], marionette: bool) -> None:
        self.env, self.prefs, self.marionette = env, prefs, marionette


MODES: Dict[str, Mode] = {
    "plain": Mode({}, {}, False),
    "egl": Mode({"MOZ_WEBGL_FORCE_EGL": "1"}, {}, False),
    "force": Mode({}, dict(ALLOWED_PREFS), False),
    "info": Mode(dict(MARIONETTE_ENV), {}, True),
}


class CapsError(Exception):
    """The launch is not one of the declared modes, or the run did not end clean."""


# --------------------------------------------------------------------------- declared launch


def parse_prefs(mode: str, pairs: Sequence[str]) -> Dict[str, Any]:
    """The preferences of `--pref NAME=VALUE` arguments. `force` takes exactly `webgl.force-enabled=true`; every other mode takes none."""
    if mode not in MODES:
        raise CapsError(f"unknown mode {mode!r}: one of {', '.join(MODES)}")
    prefs: Dict[str, Any] = {}
    for pair in pairs:
        name, _, value = pair.partition("=")
        if mode != "force":
            raise CapsError(f"--pref {pair}: mode {mode} sets no preference; only mode force takes `webgl.force-enabled=true`")
        if name not in ALLOWED_PREFS:
            raise CapsError(f"--pref {pair}: this script writes one preference, {', '.join(ALLOWED_PREFS)}, and no other "
                            "(a caps reference is not a persona capture)")
        if value != "true":
            raise CapsError(f"--pref {pair}: {name} is set to true and to nothing else")
        prefs[name] = ALLOWED_PREFS[name]
    if mode == "force" and prefs != ALLOWED_PREFS:
        raise CapsError("mode force sets webgl.force-enabled: pass --pref webgl.force-enabled=true")
    return prefs


def user_js(prefs: Mapping[str, Any]) -> str:
    return "".join(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n" for name, value in sorted(prefs.items()))


def launch_env(base: Mapping[str, str], mode: str) -> Tuple[Dict[str, str], List[str]]:
    """The runner's environment without its MOZ_* variables, plus the mode's own. Returns it and the names left out."""
    left_out = sorted(k for k in base if k.upper().startswith("MOZ_"))
    env = {k: v for k, v in base.items() if not k.upper().startswith("MOZ_")}
    env.update(MODES[mode].env)
    return env, left_out


def command_of(mode: str, exe: Path, profile: Path, port: int) -> List[str]:
    if MODES[mode].marionette:
        return [str(exe), "-no-remote", "-profile", str(profile), "-marionette", "about:blank"]
    return launcher.launch_command(exe, profile, port, RESULT_LABEL)


def assert_launch(mode: str, command: Sequence[str], profile: Path, install_dir: Path, env: Mapping[str, str],
                  prefs: Mapping[str, Any], port: int) -> None:
    """Refuse a launch that sets anything the mode does not declare. Run before the spawn, on exactly what will be spawned."""
    if mode not in MODES:
        raise CapsError(f"unknown mode {mode!r}")
    spec = MODES[mode]
    problems: List[str] = []
    expected = command_of(mode, Path(command[0]), profile, port)
    if list(command) != expected:
        problems.append(f"the command is {list(command)}, not {expected}")
    declared = dict(spec.prefs)
    if spec.marionette:
        declared["marionette.port"] = port
    if dict(prefs) != declared:
        problems.append(f"the preferences are {dict(prefs)}, not {declared}")
    names = sorted(p.name for p in profile.iterdir()) if profile.exists() else []
    if declared:
        if names != ["user.js"]:
            problems.append(f"the profile holds {names}, not just user.js")
        elif (profile / "user.js").read_text(encoding="utf-8") != user_js(declared):
            problems.append("user.js is not exactly the declared preferences")
    elif names:
        problems.append(f"the profile is not empty: {names}")
    for name in launcher.FORBIDDEN_IN_PROFILE:
        if name != "user.js" and (profile / name).exists():
            problems.append(f"the profile has {name}")
    for relative in launcher.FORBIDDEN_IN_INSTALL:
        if (install_dir / relative).exists():
            problems.append(f"the install folder has {relative.as_posix()}")
    moz = {k: v for k, v in env.items() if k.upper().startswith("MOZ_")}
    if moz != spec.env:
        problems.append(f"the MOZ_* environment is {moz}, not {spec.env}")
    if problems:
        raise CapsError(f"not the declared {mode} launch: " + "; ".join(problems))


# --------------------------------------------------------------------------- the chrome script of mode info

#: nsIGfxInfo as the chrome sees it: the status and failure id of each WebGL feature, the adapter, the WebGL prefs.
INFO_SCRIPT = r"""
const gi = Cc["@mozilla.org/gfx/info;1"].getService(Ci.nsIGfxInfo);
const features = {};
for (const name of ["WEBGL", "WEBGL2", "WEBGL_OPENGL", "WEBGL_ANGLE", "WEBGL_USE_HARDWARE", "DMABUF_WEBGL"]) {
  const row = {};
  try {
    const failure = {};
    row.status_number = gi.getFeatureStatus(Ci.nsIGfxInfo["FEATURE_" + name], failure);
    row.failure_id = failure.value === undefined ? null : failure.value;
    row.status = gi.getFeatureStatusStr(name, {});
    row.suggested_driver_version = gi.getFeatureSuggestedDriverVersionStr(name);
  } catch (e) { row.error = String(e); }
  features[name] = row;
}
const adapter = {};
for (const key of ["adapterVendorID", "adapterDeviceID", "adapterSubsysID", "adapterRAM", "adapterDriver", "adapterDriverVendor",
    "adapterDriverVersion", "adapterDriverDate", "adapterDescription", "adapterVendorID2", "adapterDeviceID2", "adapterDriverVersion2",
    "adapterDescription2", "isHeadless", "windowProtocol", "desktopEnvironment", "DWriteVersion", "usingGPUProcess"]) {
  try { adapter[key] = gi[key]; } catch (e) { adapter[key] = "ERR " + String(e); }
}
const prefs = {};
for (const name of ["webgl.force-enabled", "webgl.disabled", "webgl.enable-webgl2", "webgl.out-of-process"]) {
  try { prefs[name] = Services.prefs.getPrefType(name) === Services.prefs.PREF_INVALID ? null : Services.prefs.getBoolPref(name); } catch (e) { prefs[name] = "ERR " + String(e); }
}
let info = null;
try { info = gi.getInfo(); } catch (e) { info = "ERR " + String(e); }
return JSON.parse(JSON.stringify({format: "webgl-caps-gfxinfo/1", features, adapter, prefs, info,
  application: {version: Services.appinfo.version, buildID: Services.appinfo.appBuildID}}));
"""


def _load_marionette() -> Any:
    """The Marionette client of the window-geometry capture, loaded by its file so no sibling module name is shadowed."""
    path = HERE / "window_geometry" / "marionette.py"
    spec = importlib.util.spec_from_file_location("webgl_caps_marionette", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --------------------------------------------------------------------------- the launch


def launch(mode: str, name: str, install_dir: Path, out_dir: Path, pairs: Sequence[str] = (), timeout: float = 300.0,
           spawn: Callable[..., Any] = subprocess.Popen, table: Optional[launcher.ProcessTable] = None,
           clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
           base_env: Optional[Mapping[str, str]] = None, page: Path = PAGE,
           client_factory: Optional[Callable[[int], Any]] = None) -> Dict[str, Any]:
    """One launch. Writes OUT/NAME.json (the page's result, or the chrome's gfxinfo) and OUT/launch-NAME.json; returns the latter."""
    prefs = parse_prefs(mode, pairs)
    table = table or launcher.ProcessTable()
    env, left_out = launch_env(dict(os.environ if base_env is None else base_env), mode)
    exe = install_dir / ("firefox.exe" if os.name == "nt" else "firefox")
    out_dir.mkdir(parents=True, exist_ok=True)
    record: Dict[str, Any] = {"name": name, "mode": mode, "preferences": prefs, "env_set": dict(MODES[mode].env),
                              "env_not_passed": left_out, "ended": None, "error": None}
    started, process, port, result = clock(), None, 0, None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        scratch = Path(tmp)
        profile = scratch / "profile"
        profile.mkdir()
        http = tls = recorder = client = None
        try:
            if MODES[mode].marionette:
                port = free_port()
                written = dict(prefs, **{"marionette.port": port})
            else:
                http, tls, recorder = capture_server.start(page, scratch / "served")
                port = http.server_address[1]
                written = dict(prefs)
            if written:
                (profile / "user.js").write_text(user_js(written), encoding="utf-8")
            command = command_of(mode, exe, profile, port)
            assert_launch(mode, command, profile, install_dir, env, written, port)
            process = spawn(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if MODES[mode].marionette:
                client = (client_factory or (lambda p: _load_marionette().Client(p)))(port)
                client.connect()
                client.new_session()
                result = client.execute_script(INFO_SCRIPT, context="chrome")
                client.delete_session()
                record["ended"] = "result"
            else:
                polls = 0
                while not recorder.result_event.is_set():
                    if clock() - started > timeout:
                        record["ended"] = "timeout"
                        break
                    polls += 1
                    if polls % EXIT_CHECK_POLLS == 0 and process.poll() is not None and not table.under(install_dir):
                        record["ended"] = "exited"
                        break
                    sleep(POLL_SECONDS)
                else:
                    record["ended"] = "result"
                    result = json.loads((scratch / "served" / f"dpr{RESULT_LABEL}.json").read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - the record says what failed (a refused launch, a Marionette error)
            record["ended"], record["error"] = "error", f"{type(exc).__name__}: {exc}"
        finally:
            if client is not None:
                client.close()
            left = launcher.end_all(table, install_dir, getattr(process, "pid", None), sleep=sleep)
            for server in (http, tls):
                if server is not None:
                    capture_server.stop(server)
    record["processes_left"] = len(left)
    record["seconds"] = round(clock() - started, 1)
    if result is not None:
        (out_dir / f"{name}.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out_dir / f"launch-{name}.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return record


def succeeded(record: Mapping[str, Any]) -> bool:
    return record["ended"] == "result" and record["processes_left"] == 0


def write_meta(out_dir: Path, platform: str, request: Path = REQUEST, env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """OUT/meta.json: what the capture is of and where it ran. No path of a machine."""
    env = os.environ if env is None else env
    asked = json.loads(Path(request).read_text(encoding="utf-8"))
    names = (("run_id", "GITHUB_RUN_ID"), ("sha", "GITHUB_SHA"), ("repository", "GITHUB_REPOSITORY"), ("runner_os", "RUNNER_OS"),
             ("runner_arch", "RUNNER_ARCH"), ("image_os", "ImageOS"), ("image_version", "ImageVersion"))
    meta = {"format": "retail-webgl-caps-meta/1", "platform": platform, "firefox_version": asked.get("firefox_version"),
            "round": asked.get("round"), "github": {k: env.get(v) for k, v in names},
            "files": sorted(p.name for p in Path(out_dir).glob("*.json") if p.name != "meta.json")}
    (Path(out_dir) / "meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return meta


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    one = sub.add_parser("launch")
    one.add_argument("--mode", required=True, choices=sorted(MODES))
    one.add_argument("--name", required=True)
    one.add_argument("--install", type=Path, required=True)
    one.add_argument("--out", type=Path, required=True)
    one.add_argument("--pref", action="append", default=[])
    one.add_argument("--timeout", type=float, default=300.0)
    end = sub.add_parser("end")
    end.add_argument("--install", type=Path, required=True)
    meta = sub.add_parser("meta")
    meta.add_argument("--out", type=Path, required=True)
    meta.add_argument("--platform", required=True, choices=["windows", "linux"])
    meta.add_argument("--request", type=Path, default=REQUEST)
    args = ap.parse_args(argv)
    if args.cmd == "launch":
        if not args.name.replace("-", "").replace("_", "").isalnum():
            print(f"run_webgl_caps: the name {args.name!r} is not a plain file name", file=sys.stderr)
            return 2
        try:
            record = launch(args.mode, args.name, args.install.resolve(), args.out, args.pref, args.timeout)
        except CapsError as exc:
            print(f"run_webgl_caps: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(record, indent=2, sort_keys=True))
        return 0 if succeeded(record) else 1
    if args.cmd == "end":
        left = launcher.end_all(launcher.ProcessTable(), args.install.resolve(), None)
        print(f"processes of {args.install.name} left: {len(left)}")
        return 0 if not left else 1
    print(json.dumps(write_meta(args.out, args.platform, args.request), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
