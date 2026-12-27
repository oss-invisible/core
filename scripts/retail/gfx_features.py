#!/usr/bin/env python3
"""What official Firefox answers, on Windows, for every feature of every device of data/machine/win_gfx_devices.json
(nsIGfxInfo), and that table written from those answers.

The table is what zoom.stealth.gfx.feature_status declares: the blocklist outcome of one release for one device. It
depends on the release, so a port measures it again, on a Windows runner and never on a development machine:

    python scripts/retail/gfx_features.py request                  prints the releases the workflow measures
    python scripts/retail/gfx_features.py measure --install DIR --build build.json --out OUT
    python scripts/retail/gfx_features.py write --raw OUT/gfx_features.json

For each device Firefox starts on a fresh profile with MOZ_GFX_SPOOF_VENDOR_ID, _DEVICE_ID, _DRIVER_VERSION and
_WINDOWS_VERSION (Windows 11, build 26100), and SETTLE_SECONDS after the session starts a chrome script asks
getFeatureStatusStr for every live feature of widget/GfxInfoFeatureDefs.inc at the release's tag.

captures/GFX_REQUEST.json ({"firefox_version": "162.0.2"}) starts the workflow. It measures the release the table
was read on, which proves this method reproduces the table, and the release requested: `measure` writes what it
read and exits 1 when it is not what the table holds.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "window_geometry")]
import capture_request  # noqa: E402
import firefox_build  # noqa: E402
import marionette  # noqa: E402
import run_retail_capture as launcher  # noqa: E402

ROOT = HERE.parents[1]
TABLE = ROOT / "src" / "invisible_core" / "data" / "machine" / "win_gfx_devices.json"
REQUEST = ROOT / "captures" / "GFX_REQUEST.json"
DEFS_URL = "https://raw.githubusercontent.com/mozilla-firefox/firefox/{tag}/widget/{name}"
FEATURE_DEFS = "GfxInfoFeatureDefs.inc"
STATUS_DEFS = "GfxInfoFeatureStatusDefs.inc"
#: Windows 11 24H2 as MOZ_GFX_SPOOF_WINDOWS_VERSION reads it: major, minor, build, revision.
WINDOWS_VERSION = "10,0,26100,0"
SETTLE_SECONDS = 5.0
#: The two entries of the feature list that are not features of their own.
NOT_FEATURES = ("ALL", "OPTIONAL")
ASK = """
const [names] = arguments;
const gfx = Cc["@mozilla.org/gfx/info;1"].getService(Ci.nsIGfxInfo);
const answers = names.map(name => {
  const failure = {};
  return [gfx.getFeatureStatusStr(name, failure), failure.value || ""];
});
return {answers, vendor_id: gfx.adapterVendorID, device_id: gfx.adapterDeviceID,
        driver_version: gfx.adapterDriverVersion};
"""


class GfxError(Exception):
    """The measurement or the table could not be taken as asked."""


# --------------------------------------------------------------------------- the definitions of the release


def tag(version: str) -> str:
    return f"FIREFOX_{version.replace('.', '_')}_RELEASE"


def parse_features(text: str) -> List[Tuple[str, str]]:
    """(id, name the blocklist knows it by) of every live feature, in the order of the file."""
    out = []
    for macro, args in re.findall(r"^GFXINFO_FEATURE(|_ALLOWLIST|_MISMATCHED|_RETIRED)\(([^)]*)\)", text, re.M):
        if macro == "_RETIRED":
            continue
        fields = [f.strip() for f in args.split(",")]
        name = fields[1] if macro == "_MISMATCHED" else fields[0]
        if fields[0] not in NOT_FEATURES:
            out.append((fields[0], name))
    if not out:
        raise GfxError(f"{FEATURE_DEFS} names no feature")
    return out


def parse_statuses(text: str) -> Dict[str, int]:
    """The number of each status: the enum counts them from 1, in the order of the file."""
    names = re.findall(r"^GFXINFO_FEATURE_STATUS\((\w+)\)", text, re.M)
    if not names:
        raise GfxError(f"{STATUS_DEFS} names no status")
    return {name: number for number, name in enumerate(names, 1)}


def definitions(version: str, folder: Optional[Path] = None) -> Tuple[List[Tuple[str, str]], Dict[str, int]]:
    def text(name: str) -> str:
        if folder is not None:
            return (folder / name).read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            target = Path(tmp) / name
            firefox_build.download(DEFS_URL.format(tag=tag(version), name=name), target)  # it tries three times
            return target.read_text(encoding="utf-8")
    return parse_features(text(FEATURE_DEFS)), parse_statuses(text(STATUS_DEFS))


# --------------------------------------------------------------------------- the table and the request


def load_table(path: Path = TABLE) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def render_table(table: Mapping[str, Any]) -> bytes:
    return (json.dumps(table, indent=1) + "\n").encode("utf-8")


def table_version(table: Mapping[str, Any]) -> str:
    """The release the table was read on, as its source says."""
    found = re.search(r"official Firefox (\d+(?:\.\d+)+) build", table["_meta"]["source"])
    if not found:
        raise GfxError("the source of the table names no release")
    return found.group(1)


def devices(table: Mapping[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    return [(renderer, device) for renderer, group in table["by_renderer"].items() for device in group]


def request_versions(request: Any, table: Mapping[str, Any]) -> List[str]:
    """The releases to measure for `request`: the table's own, which proves the method, and the one asked."""
    if not isinstance(request, dict) or set(request) != {"firefox_version"}:
        raise GfxError('GFX_REQUEST.json must be {"firefox_version": "..."}')
    version = request["firefox_version"]
    if not isinstance(version, str) or not capture_request.VERSION.fullmatch(version):
        raise GfxError(f"firefox_version {version!r} is not a release version like 159.0")
    return list(dict.fromkeys([table_version(table), version]))


# --------------------------------------------------------------------------- the measurement


def status_line(features: Sequence[Tuple[str, str]], statuses: Mapping[str, int],
                answers: Sequence[Sequence[str]]) -> str:
    """"ID|status" or "ID|status|FAILURE_ID" of each feature, joined by commas: the form the table and the engine
    pref use."""
    if len(answers) != len(features):
        raise GfxError(f"{len(answers)} answers for {len(features)} features")
    out = []
    for (identifier, _), (status, failure) in zip(features, answers):
        if status not in statuses:
            raise GfxError(f"{identifier} answered {status!r}, not a status of this release")
        out.append("|".join([identifier, str(statuses[status])] + ([failure] if failure else [])))
    return ",".join(out)


def parse_line(line: str) -> Dict[str, str]:
    return dict(entry.split("|", 1) for entry in line.split(","))


def compare(table: Mapping[str, Any], measured: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Every (device, feature) whose status the table does not hold as measured; a feature only one side has is
    a difference with None on the other."""
    held = {device["label"]: parse_line(device["feature_status"]) for _, device in devices(table)}
    out = []
    for read in measured:
        before, after = held.get(read["label"], {}), parse_line(read["feature_status"])
        for feature in list(before) + [f for f in after if f not in before]:
            if before.get(feature) != after.get(feature):
                out.append({"label": read["label"], "feature": feature,
                            "table": before.get(feature), "retail": after.get(feature)})
    return out


def launch_env(base: Mapping[str, str], device: Mapping[str, Any]) -> Dict[str, str]:
    """The runner's environment without any MOZ_* variable, plus the device declared and what Marionette's chrome
    context needs."""
    env = {k: v for k, v in base.items() if not k.upper().startswith("MOZ_")}
    env.update({"MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1",
                "MOZ_GFX_SPOOF_WINDOWS_VERSION": WINDOWS_VERSION,
                "MOZ_GFX_SPOOF_VENDOR_ID": device["vendor_id"],
                "MOZ_GFX_SPOOF_DEVICE_ID": device["device_id"],
                "MOZ_GFX_SPOOF_DRIVER_VERSION": device["driver_version"]})
    return env


def ask_firefox(install_dir: Path, names: Sequence[str], device: Mapping[str, Any]) -> Dict[str, Any]:
    exe = install_dir / "firefox.exe"
    table = launcher.ProcessTable()
    for relative in launcher.FORBIDDEN_IN_INSTALL:
        if (install_dir / relative).exists():
            raise GfxError(f"the install folder has {relative.as_posix()}")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        profile = Path(tmp) / "profile"
        profile.mkdir()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        (profile / "user.js").write_text(f'user_pref("marionette.port", {port});\n', encoding="utf-8")
        client, process = marionette.Client(port), None
        try:
            process = subprocess.Popen([str(exe), "-no-remote", "-profile", str(profile), "-marionette", "about:blank"],
                                       env=launch_env(os.environ, device), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            client.connect()
            client.new_session()
            time.sleep(SETTLE_SECONDS)
            answered = client.execute_script(ASK, [list(names)], context="chrome")
            client.delete_session()
        finally:
            client.close()
            left = launcher.end_all(table, install_dir, getattr(process, "pid", None))
        if left:
            raise GfxError(f"{len(left)} processes of the install folder are still alive")
    return answered


def measure(table: Mapping[str, Any], build: Mapping[str, Any], features: Sequence[Tuple[str, str]],
            statuses: Mapping[str, int], ask: Callable[[Sequence[str], Mapping[str, Any]], Dict[str, Any]]
            ) -> Dict[str, Any]:
    names = [name for _, name in features]
    read = []
    for renderer, device in devices(table):
        answered = ask(names, device)
        for key in ("vendor_id", "device_id", "driver_version"):
            if str(answered[key]).lower() != str(device[key]).lower():
                raise GfxError(f"{device['label']}: {key} reads {answered[key]!r}, declared {device[key]!r}")
        read.append({"renderer": renderer, "label": device["label"],
                     "feature_status": status_line(features, statuses, answered["answers"])})
        print(f"{device['label']}: read", flush=True)
    return {**{key: build[key] for key in ("firefox_version", "build_id", "installer_sha256")},
            "windows_version_declared": WINDOWS_VERSION, "features": [identifier for identifier, _ in features],
            "devices": read, "differences": compare(table, read)}


def summary(raw: Mapping[str, Any]) -> List[str]:
    """One line per (feature, table value, retail value), with the devices that share it."""
    grouped: Dict[Tuple[str, Any, Any], List[str]] = {}
    for d in raw["differences"]:
        grouped.setdefault((d["feature"], d["table"], d["retail"]), []).append(d["label"])
    return [f"{feature}: table {before} -> {raw['firefox_version']} {after} ({len(labels)}: {', '.join(labels)})"
            for (feature, before, after), labels in grouped.items()]


# --------------------------------------------------------------------------- the table written


def written(table: Mapping[str, Any], raw: Mapping[str, Any]) -> Dict[str, Any]:
    """`table` with every feature status, its feature list and its provenance from the measurement `raw`."""
    read = {d["label"]: d["feature_status"] for d in raw["devices"]}
    labels = [device["label"] for _, device in devices(table)]
    if sorted(read) != sorted(labels):
        raise GfxError("the measurement is not of the devices of the table")
    out = json.loads(json.dumps(table))
    for _, device in devices(out):
        device["feature_status"] = read[device["label"]]
    said = (f"official Firefox {raw['firefox_version']} build {raw['build_id']}, Windows 11 26100 declared "
            f"(MOZ_GFX_SPOOF_*), every live feature of widget/{FEATURE_DEFS}, read {SETTLE_SECONDS:g} s after start")
    meta = out["_meta"]
    meta.pop("no script", None)
    features = list(raw["features"])
    # A feature the table did not list entered with this release: an engine of an older major is not told its row
    # (`_webgl_personas.feature_status_read_by`).
    major = int(raw["firefox_version"].split(".")[0])
    since = dict(meta.get("features_since", {}))
    since.update({name: major for name in features if name not in meta["features"]})
    meta.update({"source": said, "measured": said, "script": "scripts/retail/gfx_features.py",
                 "sha256": raw["installer_sha256"], "features": features,
                 "features_since": {name: since[name] for name in sorted(since) if name in features}})
    out["_meta"] = meta
    return out


# --------------------------------------------------------------------------- command line


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="gfx_features.py")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("request")
    m = commands.add_parser("measure")
    m.add_argument("--install", type=Path, required=True)
    m.add_argument("--build", type=Path, required=True)
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--defs", type=Path, help="a folder with the two .inc files, instead of the release tag's")
    w = commands.add_parser("write")
    w.add_argument("--raw", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "request":
        request = json.loads(REQUEST.read_text(encoding="utf-8"))
        print("versions=" + json.dumps(request_versions(request, load_table()), separators=(",", ":")))
        return 0
    if args.command == "write":
        TABLE.write_bytes(render_table(written(load_table(), json.loads(args.raw.read_text(encoding="utf-8")))))
        return 0

    build = json.loads(args.build.read_text(encoding="utf-8"))
    features, statuses = definitions(build["firefox_version"], args.defs)
    install = args.install.resolve()
    raw = measure(load_table(), build, features, statuses, lambda names, device: ask_firefox(install, names, device))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "gfx_features.json").write_text(json.dumps(raw, indent=1) + "\n", encoding="utf-8")
    for line in summary(raw):
        print(line)
    print(f"{len(raw['differences'])} differences from the table over {len(raw['devices'])} devices")
    return 1 if raw["differences"] else 0


if __name__ == "__main__":
    sys.exit(main())
