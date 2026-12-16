"""Write, from the artifacts of one retail Firefox run, the environment its Nimbus update was evaluated in.

    python scripts/retail/build_nimbus_environment.py --run <run dir> --extract <extract> --out-environment <file> --out-expected <file>

The run directory holds `result.json` (what the runner measured) and `profile/` (the profile the retail Firefox used:
`targeting.snapshot.json`, `prefs.js`, `user.js`, `ExperimentStoreData.json`, `datareporting/archived/**/*.jsonlz4`,
`storage/permanent/chrome/idb/*.sqlite`). Every file read is named in the output with its sha256; no value is typed here.
What each part is read from:

  attributes       `targeting.snapshot.json`: the environment of ASRouter Firefox wrote at the end of the second launch
                   (ASRouterTargeting.getEnvironmentSnapshot), which is what `ASRouterTargeting.Environment` answers
  version, channel, platform, os
                   a main ping of the archive (`application.displayVersion`, `application.channel`, `environment.system.os`)
                   and the snapshot (`platformName`); the `os.*` members of ClientEnvironment.sys.mjs:206-296 from them
  user_prefs       `user.js` and `prefs.js`, without the prefs the enrollments themselves wrote on the user branch
                   (their `prefs` annotation in `ExperimentStoreData.json`) and the one the first update writes when it ends
                   (`nimbus.firstUpdateComplete`): the prefs the profile had when the update began
  now              the first `lastSeen` of the enrollments: an instant inside the update
  defined_attributes
                   the names Firefox defines in the three contexts a targeting is evaluated in, read from the pinned source
                   (ASRouterTargeting.sys.mjs, Targeting.sys.mjs, ExperimentManager.sys.mjs)
  manager          `isFirstStartup` and `isNonStubFirstRun`, from the code (see MANAGER_FACTS) and the launch

It also checks that the Remote Settings database of the profile holds the two collections at the timestamps and with the
record ids of the extract: the run saw the same records the selection is made from.

`--out-expected` is the set the run enrolled at 100% of the bucket: the rollouts the run has active that the extract's recipes
give a bucket of `count == total`, and the ones left out of this step with the reason.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture_format as cf  # noqa: E402
import extract_nimbus_collections as ex  # noqa: E402
from pin_firefox_source import read_pinned  # noqa: E402

FORMAT = "nimbus-environment/1"
ASROUTER = "browser/components/asrouter/modules/ASRouterTargeting.sys.mjs"
TARGETING = "toolkit/components/messaging-system/targeting/Targeting.sys.mjs"
MANAGER = "toolkit/components/nimbus/lib/ExperimentManager.sys.mjs"
CLIENT_ENVIRONMENT = "toolkit/components/utils/ClientEnvironment.sys.mjs"
SEAL_FILE = cf.REPO / "src" / "invisible_core" / "seal.json"


# --------------------------------------------------------------------------- formats


def lz4_block(src: bytes, size: int) -> bytes:
    out = bytearray()
    i = 0
    while i < len(src):
        token = src[i]
        i += 1
        length = token >> 4
        if length == 15:
            while True:
                b = src[i]
                i += 1
                length += b
                if b != 255:
                    break
        out += src[i:i + length]
        i += length
        if i >= len(src):
            break
        offset = src[i] | src[i + 1] << 8
        i += 2
        match = token & 15
        if match == 15:
            while True:
                b = src[i]
                i += 1
                match += b
                if b != 255:
                    break
        for _ in range(match + 4):
            out.append(out[-offset])
    if len(out) != size:
        raise SystemExit("an lz4 block is not the size its header names")
    return bytes(out)


def read_mozlz4(path: Path) -> bytes:
    data = path.read_bytes()
    if data[:8] != b"mozLz40\0":
        raise SystemExit(f"{path.name}: not a mozLz4 file")
    return lz4_block(data[12:], struct.unpack("<I", data[8:12])[0])


def snappy(src: bytes) -> bytes:
    i = n = shift = 0
    while True:
        b = src[i]
        i += 1
        n |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            break
    out = bytearray()
    while i < len(src):
        tag = src[i]
        i += 1
        kind = tag & 3
        if kind == 0:
            length = tag >> 2
            if length >= 60:
                count = length - 59
                length = int.from_bytes(src[i:i + count], "little")
                i += count
            length += 1
            out += src[i:i + length]
            i += length
            continue
        if kind == 1:
            length, offset = ((tag >> 2) & 7) + 4, ((tag >> 5) << 8) | src[i]
            i += 1
        elif kind == 2:
            length, offset = (tag >> 2) + 1, int.from_bytes(src[i:i + 2], "little")
            i += 2
        else:
            length, offset = (tag >> 2) + 1, int.from_bytes(src[i:i + 4], "little")
            i += 4
        for _ in range(length):
            out.append(out[-offset])
    if len(out) != n:
        raise SystemExit("a snappy block is not the size its header names")
    return bytes(out)


# --------------------------------------------------------------------------- the Remote Settings database of the profile


def _idb_key(raw: bytes) -> bytes:
    """The key of an IndexedDB row as stored: each byte of a string is stored plus one (the order of the keys is that of the bytes)."""
    return bytes(b - 1 if b > 1 else b for b in raw)


def remote_settings_state(profile: Path) -> Tuple[Dict[str, Dict[str, Any]], List[Path]]:
    """({collection id (`main/<name>`): {"timestamp": ms, "ids": [record ids]}}, the database files they were read from)
    of the Remote Settings database of the profile."""
    found: Dict[str, Dict[str, Any]] = {}
    read_from: List[Path] = []
    dbs = [p for p in (profile / "storage" / "permanent" / "chrome" / "idb").glob("*.sqlite")]
    with tempfile.TemporaryDirectory() as tmp:
        for db in dbs:
            for part in ("", "-wal", "-shm"):
                if (db.parent / (db.name + part)).exists():
                    shutil.copy(db.parent / (db.name + part), Path(tmp) / (db.name + part))
            con = sqlite3.connect(str(Path(tmp) / db.name))
            try:
                stores = {name: sid for sid, name in con.execute("SELECT id, name FROM object_store")}
                if "timestamps" not in stores or "records" not in stores:
                    continue
                for key, data in con.execute("SELECT key, data FROM object_data WHERE object_store_id=?", (stores["timestamps"],)):
                    blob = snappy(data)
                    cid = _idb_key(key)[1:].decode("ascii", "replace")
                    if not cid.startswith("main/nimbus-"):
                        continue
                    if db not in read_from:
                        read_from.append(db)
                    for offset in range(len(blob) - 8):
                        value = struct.unpack_from("<d", blob, offset)[0]
                        if 1e12 < value < 4e12 and float(value).is_integer() and blob[offset - 1:offset] != b"" and cid.encode() in blob[:offset]:
                            found.setdefault(cid, {})["timestamp"] = int(value)
                for key, in con.execute("SELECT key FROM object_data WHERE object_store_id=?", (stores["records"],)):
                    raw = _idb_key(key)
                    m = re.match(rb"^.(main/nimbus-[a-z-]+)\x00/(.*)$", raw, re.S)
                    if m:
                        found.setdefault(m.group(1).decode(), {}).setdefault("ids", []).append(m.group(2).decode("utf-8"))
            finally:
                con.close()
    for entry in found.values():
        entry["ids"].sort()
    return found, read_from


# --------------------------------------------------------------------------- the prefs


_PREF = re.compile(r'^user_pref\("((?:[^"\\]|\\.)*)",\s*(.*)\);\s*$')


def read_prefs(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for line in text.splitlines():
        m = _PREF.match(line)
        if m:
            out[json.loads('"' + m.group(1) + '"')] = json.loads(m.group(2))
    return out


# --------------------------------------------------------------------------- what Firefox defines


def _object_members(text: str, start_marker: str) -> List[str]:
    """The names of the members of the object literal that begins at `start_marker` (members at two spaces of indent)."""
    at = text.index(start_marker)
    end = text.index("\n};\n", at)
    names = re.findall(r"^  (?:async\s+)?(?:get\s+)?([A-Za-z_]\w*)\s*(?:\(\)|:|,|$)", text[at:end], re.M)
    return list(dict.fromkeys(names))


def defined_names(version: str) -> Dict[str, List[str]]:
    asr = read_pinned(version, ASROUTER).decode("utf-8")
    tgt = read_pinned(version, TARGETING).decode("utf-8")
    mgr = read_pinned(version, MANAGER).decode("utf-8")
    environment = _object_members(asr, "const TargetingGetters = {")
    targeting = _object_members(tgt, "const TargetingEnvironment = {")
    fn = mgr[mgr.index("  createTargetingContext() {"):mgr.index("  async onStartup(")]
    manager = re.findall(r"^      (isFirstStartup|isNonStubFirstRun):", fn, re.M) + re.findall(r"^      get (currentDate)\(\)", fn, re.M)
    manager += re.findall(r'Object\.defineProperty\(context, "(\w+)"', fn)
    if "...this.extraContext," not in fn or not (environment and targeting and manager):
        raise SystemExit("the pinned source is not in the form this script reads the defined names from")
    return {"environment": environment, "targeting_environment": targeting, "manager": manager}


#: Facts of the code about a launch the way the runner makes it, each with where it is read.
MANAGER_FACTS = {
    # BrowserContentHandler.sys.mjs:706-712 calls FirstStartup.init only for the `--first-startup` flag and
    # ExperimentManager.sys.mjs:249 reads `FirstStartup.state === IN_PROGRESS`: the runner passes no such flag
    "isFirstStartup": False,
    # ExperimentManager.sys.mjs:251-253: `!getBoolPref("nimbus.firstUpdateComplete", false)`; the first update sets it when it
    # ends (RemoteSettingsExperimentLoader.sys.mjs:491), and `prefs.js` of the profile has it true
    "isNonStubFirstRun": True,
}


# --------------------------------------------------------------------------- the build


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(run: Path, extract_path: Path, command: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    profile = run / "profile"
    version = json.loads(SEAL_FILE.read_text(encoding="utf-8"))["upstream_version"]
    files: List[Dict[str, str]] = []

    def used(path: Path, what: str) -> Path:
        files.append({"file": path.relative_to(run).as_posix(), "sha256": _sha(path), "used_for": what})
        return path

    result = json.loads(used(run / "result.json", "the rollouts the run had active, and when the first update ran").read_text(encoding="utf-8"))
    snapshot = json.loads(used(profile / "targeting.snapshot.json", "attributes").read_text(encoding="utf-8"))
    store = json.loads(used(profile / "ExperimentStoreData.json", "the prefs the enrollments wrote, and the instant of the update").read_text(encoding="utf-8"))
    prefs = read_prefs(used(profile / "prefs.js", "user_prefs").read_text(encoding="utf-8"))
    prefs.update(read_prefs(used(profile / "user.js", "user_prefs").read_text(encoding="utf-8")))
    pings = sorted((profile / "datareporting" / "archived").glob("*/*.main.jsonlz4"))
    ping = json.loads(read_mozlz4(used(pings[0], "version, channel, os")))
    extract = ex.read_extract(extract_path)

    if snapshot.get("version") != 1:
        raise SystemExit("targeting.snapshot.json: not a version 1 snapshot")
    attributes = snapshot["environment"]
    app, os_ping = ping["application"], ping["environment"]["system"]["os"]

    # what the enrollments themselves wrote on the user branch is not in the profile the update began with
    written = {p["name"] for e in store.values() for p in e.get("prefs") or [] if p["branch"] == "user"} | {"nimbus.firstUpdateComplete"}
    user_prefs = {k: v for k, v in sorted(prefs.items()) if k not in written}

    # ClientEnvironment.sys.mjs:206-212, :250-258: windowsVersion is parseFloat of the first two parts of the version
    parts = os_ping["version"].split(".")[:2]
    platform = attributes["platformName"]
    os_facts = {"isWindows": platform == "win", "isMac": platform == "macosx", "isLinux": platform == "linux",
                "version": os_ping["version"], "windowsVersion": float(".".join(parts)) if "." in ".".join(parts) else int(parts[0]),
                "windowsBuildNumber": os_ping["windowsBuildNumber"]}
    if float(os_facts["windowsVersion"]).is_integer():
        os_facts["windowsVersion"] = int(os_facts["windowsVersion"])

    # the record the run saw is the one the extract was made from
    state, databases = remote_settings_state(profile)
    for database in databases:
        used(database, "the Remote Settings database: timestamps and record ids")
        if database.with_name(database.name + "-wal").exists():
            used(database.with_name(database.name + "-wal"), "the Remote Settings database: its write-ahead log")
    seen = []
    for src in extract["source"]["collections"]:
        cid = f"main/{src['collection']}"
        got = state.get(cid)
        if not got or got.get("timestamp") != src["changeset_timestamp"]:
            raise SystemExit(f"{cid}: the run's database has the timestamp {got and got.get('timestamp')}, the extract's changeset {src['changeset_timestamp']}")
        seen.append({"collection": src["collection"], "timestamp": got["timestamp"], "records": len(got["ids"])})
        if len(got["ids"]) != src["record_count"]:
            raise SystemExit(f"{cid}: the run's database has {len(got['ids'])} records, the changeset {src['record_count']}")

    names = defined_names(version)
    missing = sorted(set(attributes) - set(names["environment"]) - {"currentDate"})
    if missing:
        raise SystemExit(f"attributes of the snapshot that Firefox does not define: {missing}")

    environment = {
        "format": FORMAT,
        "origin": {"files": files, "remote_settings": seen, "command": command},
        "version": app["displayVersion"],
        "channel": app["channel"],
        "platform": platform,
        "os": os_facts,
        "manager": dict(MANAGER_FACTS),
        "now": min(e["lastSeen"] for e in store.values()),
        "attributes": attributes,
        "user_prefs": user_prefs,
        "defined_attributes": names,
    }

    active = {r["slug"]: r for r in result["launches"][-1]["c_nimbus"]["rollouts"]}
    recipes = {r["slug"]: r for r in extract["candidates"]}
    at_100, left_out = [], {}
    for slug in sorted(active):
        bucket = (recipes.get(slug) or {}).get("bucketConfig") or {}
        if bucket.get("count") == bucket.get("total"):
            at_100.append(slug)
        else:
            left_out[slug] = f"bucket is {bucket.get('count')} of {bucket.get('total')}, not 100%"
    experiments = [e["slug"] for e in result["launches"][-1]["c_nimbus"]["experiments"]]
    expected = {
        "format": "nimbus-expected/1",
        "origin": {"files": [f for f in files if f["file"] == "result.json"], "command": command},
        "rollouts_at_100": at_100,
        "rollouts_left_out_of_this_step": left_out,
        "experiments_enrolled": experiments,
        "enrollment_order": [slug for slug, _ in sorted(store.items(), key=lambda kv: kv[1]["lastSeen"])],
    }
    return environment, expected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--extract", type=Path, required=True)
    parser.add_argument("--out-environment", type=Path, required=True)
    parser.add_argument("--out-expected", type=Path, required=True)
    args = parser.parse_args()
    command = (f"python scripts/retail/build_nimbus_environment.py --run {args.run.name} --extract {args.extract.name} "
               f"--out-environment {args.out_environment.name} --out-expected {args.out_expected.name}")
    environment, expected = build(args.run, args.extract, command)
    for path, doc in ((args.out_environment, environment), (args.out_expected, expected)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=1, ensure_ascii=True) + "\n", encoding="ascii", newline="\n")
        print(f"wrote {path.name}")


if __name__ == "__main__":
    main()
