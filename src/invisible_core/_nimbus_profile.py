"""The Nimbus state a returning release user has, written into a NEW profile before the browser first starts.

A retail Firefox of the release channel is enrolled, by Remote Settings, in a few rollouts that every user of that version
and system gets (data/retail/nimbus_rollouts.json, generated from the pinned record and the pinned Firefox source). A user
who has run it before has them in two stores, and Firefox applies their prefs ITSELF at startup from what it reads there:

  * the NimbusEnrollments table of the shared profiles datastore, `<ProfD>/<toolkit.profiles.storeID>.sqlite` (read at
    startup because `nimbus.profilesdatastoreservice.read.enabled` is true in a release build): one row per rollout, with
    the recipe, the prefs it set (`setPrefs`: name, branch, feature, variable, the value before the rollout) and `active`;
  * `ExperimentStoreData.json`: the same enrollments as the ExperimentStore keeps them (the two agree, as they do for a
    user who has run the browser).

Plus the prefs that make the profile a returning one: `toolkit.profiles.storeID`, `nimbus.profileId`, and the
`nimbus.migrations.<phase>` counters (a profile that has run the migrations does not run them again).

⛔ NOTHING HERE SETS A ROLLOUT'S PREF. Not in `user.js` (which Firefox applies at every start and which would hide that the
rollout had not set it), not in `prefs.js`. `_restoreEnrollmentPrefs` sets the default-branch prefs of every active
rollout at startup, from the row it reads; this module writes the row. The one thing it cannot give is a user-branch pref a
rollout set (Firefox persisted those in `prefs.js` when it enrolled and does not set them again at startup: its restore
skips the user branch): the enrollments carry them with the value `null` they had before, and the pref itself stays at its
default.

⛔ ONLY A NEW PROFILE. A profile that has a `prefs.js` has been run: its stores are its own and nothing is written.

The ids come from the seed (two hashes with distinct tags): the same seed gives the same profile, two seeds give ids
that are not related. The table is read from the data file on every call (the core keeps no cache).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from . import _retail
from .session_seed import new_seed

#: The prefs the profile ids are stored in (the names Firefox reads them from).
STORE_ID_PREF = "toolkit.profiles.storeID"
PROFILE_ID_PREF = "nimbus.profileId"

#: The tags of the two hashes of the seed: distinct, so the ids are two independent functions of it.
STORE_ID_TAG = "invisible-core/nimbus/store-id"
PROFILE_ID_TAG = "invisible-core/nimbus/profile-id"

#: The store of the enrollments the ExperimentStore keeps in the profile (SharedDataMap: `<sharedDataKey>.json`).
EXPERIMENT_STORE_FILE = "ExperimentStoreData.json"

PathLike = Union[str, Path]


# --------------------------------------------------------------------------- the ids


def _digest(seed: int, tag: str) -> bytes:
    return hashlib.sha256(f"{tag}:{int(seed)}".encode("utf-8")).digest()


def store_id(seed: int) -> str:
    """8 lowercase hex digits: what `maybeCreateStoreID` makes (the first group of a UUID)."""
    return _digest(seed, STORE_ID_TAG)[:4].hex()


def profile_id(seed: int) -> str:
    """A lowercase UUID without braces, version 4 and variant 1 as a random one has them (`Services.uuid.generateUUID()`
    with the braces cut off)."""
    raw = bytearray(_digest(seed, PROFILE_ID_TAG)[:16])
    raw[6] = (raw[6] & 0x0F) | 0x40
    raw[8] = (raw[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(raw)))


# --------------------------------------------------------------------------- JSONB


_JSONB_NULL, _JSONB_TRUE, _JSONB_FALSE, _JSONB_INT, _JSONB_TEXT, _JSONB_TEXTJ, _JSONB_ARRAY, _JSONB_OBJECT = 0, 1, 2, 3, 7, 8, 11, 12


def _node(kind: int, payload: bytes) -> bytes:
    size = len(payload)
    if size <= 11:
        return bytes([(size << 4) | kind]) + payload
    for nibble, width in ((12, 1), (13, 2), (14, 4), (15, 8)):
        if size < 1 << (8 * width):
            return bytes([(nibble << 4) | kind]) + size.to_bytes(width, "big") + payload
    raise ValueError("a JSON value too large")


def _js_json_string(text: str) -> str:
    """`JSON.stringify` of a string: the escapes it makes, and no others (non-ASCII characters are kept)."""
    return json.dumps(text, ensure_ascii=False)


def jsonb(value: Any) -> bytes:
    """SQLite's JSONB of a JSON value, byte for byte what `jsonb(<JSON.stringify(value)>)` gives. The record has no
    non-integral number, and one is refused rather than written in a form that is not Firefox's."""
    if value is None:
        return _node(_JSONB_NULL, b"")
    if value is True:
        return _node(_JSONB_TRUE, b"")
    if value is False:
        return _node(_JSONB_FALSE, b"")
    if isinstance(value, int):
        return _node(_JSONB_INT, str(value).encode("ascii"))
    if isinstance(value, float):
        if value != int(value) or abs(value) >= 1e21:
            raise ValueError(f"{value!r}: a number that is written differently by JavaScript is not stored")
        return _node(_JSONB_INT, str(int(value)).encode("ascii"))
    if isinstance(value, str):
        quoted = _js_json_string(value)[1:-1]
        return _node(_JSONB_TEXTJ if "\\" in quoted else _JSONB_TEXT, quoted.encode("utf-8"))
    if isinstance(value, list):
        return _node(_JSONB_ARRAY, b"".join(jsonb(v) for v in value))
    if isinstance(value, dict):
        return _node(_JSONB_OBJECT, b"".join(jsonb(str(k)) + jsonb(v) for k, v in value.items()))
    raise TypeError(f"{type(value).__name__} is not JSON")


def _stringify(value: Any) -> str:
    """`JSON.stringify(value)`."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


# --------------------------------------------------------------------------- the enrollments


def _to_json_date(moment: datetime) -> str:
    """`new Date().toJSON()`: ISO-8601 in UTC with milliseconds and a Z."""
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (moment.microsecond // 1000)


def enrollment_of(rollout: Dict[str, Any], shapes: Dict[str, Any], last_seen: str) -> Dict[str, Any]:
    """The enrollment object Firefox builds for a rollout (`createIncompleteEnrollment`, then `prefs`), as the
    ExperimentStore keeps it. A key the recipe lacks is left out, as `JSON.stringify` leaves out `undefined`."""
    recipe = rollout["recipe"]
    branch = next(b for b in recipe["branches"] if b["slug"] == rollout["branch"]["slug"])
    set_by_code = {"source": shapes["source"], "lastSeen": last_seen, "active": True, "branch": branch}
    out: Dict[str, Any] = {}

    def put(key: str) -> None:
        if key in set_by_code:
            out[key] = set_by_code[key]
        elif key in recipe:
            out[key] = recipe[key]
        elif key in shapes["recipe_defaults"]:
            out[key] = shapes["recipe_defaults"][key]

    for key in shapes["enrollment_keys"]:
        put(key)
    if "isFirefoxLabsOptIn" in recipe:
        for key in shapes["enrollment_labs_keys"]:
            put(key)
    out["prefs"] = [dict(p) for p in rollout["set_prefs"]]
    return out


# --------------------------------------------------------------------------- the files


def _remove_datastore(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(path) + suffix).unlink(missing_ok=True)


def _write_datastore(path: Path, table: Dict[str, Any], profile: str, enrollments: List[Dict[str, Any]],
                     rollouts: List[Dict[str, Any]]) -> None:
    """The datastore as Firefox leaves it: the schema it creates (pragmas, steps, user_version) and the rows of
    NimbusEnrollments, closed complete (no -wal, no -shm)."""
    schema, columns = table["schema"], table["stores"]["insert_columns"]
    _remove_datastore(path)
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        for pragma in schema["pragmas"]:
            conn.execute(pragma)
        for step in schema["steps"]:
            conn.execute("BEGIN")
            for statement in step["statements"]:
                conn.execute(statement)
            conn.execute("COMMIT")
            conn.execute("PRAGMA user_version = %d" % int(step["user_version"]))
        insert = "INSERT INTO NimbusEnrollments VALUES(null, %s)" % ", ".join("?" for _ in columns)
        conn.execute("BEGIN")
        for rollout, enrollment in zip(rollouts, enrollments):
            row = {
                "profileId": profile,
                "slug": enrollment["slug"],
                "branchSlug": enrollment["branch"]["slug"],
                "recipe": jsonb(rollout["recipe"]),
                "active": 1,
                "unenrollReason": None,
                "lastSeen": enrollment["lastSeen"],
                "setPrefs": jsonb(enrollment["prefs"]),
                "prefFlips": None,
                "source": enrollment["source"],
            }
            conn.execute(insert, [row[c] for c in columns])
        conn.execute("COMMIT")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    for suffix in ("-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)


def _pref_line(name: str, value: Union[int, str]) -> str:
    literal = str(value) if isinstance(value, int) else json.dumps(value)
    return f"user_pref({json.dumps(name)}, {literal});"


def prefs_of(table: Dict[str, Any], store: str, profile: str) -> Dict[str, Union[int, str]]:
    """The prefs of the profile: the two ids and the migration counters. No pref of a rollout."""
    out: Dict[str, Union[int, str]] = {STORE_ID_PREF: store, PROFILE_ID_PREF: profile}
    out.update(table["migrations"])
    return out


def write_nimbus_profile(profile_dir: PathLike, seed: Optional[int], *, now: Optional[datetime] = None) -> bool:
    """Write the Nimbus state of a returning release user into `profile_dir`, when the profile is new. Returns whether it did.

    New means there is no `prefs.js` there: then nothing is written at all. `seed` is the session's; without one (a launch
    that was given none) the ids are drawn at random, like the rest of a session without a seed. `now` is the moment of the
    enrollments' `lastSeen` (default: now). Call it before `user.js` is written.
    """
    directory = Path(profile_dir)
    if (directory / "prefs.js").exists():
        return False
    table = _retail.table("nimbus_rollouts")
    seed = new_seed() if seed is None else int(seed)
    store, profile = store_id(seed), profile_id(seed)
    last_seen = _to_json_date(now or datetime.now(timezone.utc))
    rollouts = table["selected"]
    enrollments = [enrollment_of(r, table["stores"], last_seen) for r in rollouts]
    directory.mkdir(parents=True, exist_ok=True)
    _write_datastore(directory / f"{store}.sqlite", table, profile, enrollments, rollouts)
    (directory / EXPERIMENT_STORE_FILE).write_bytes(_stringify({e["slug"]: e for e in enrollments}).encode("utf-8"))
    values = prefs_of(table, store, profile)
    text = "".join(_pref_line(name, values[name]) + "\n" for name in sorted(values))
    # prefs.js last, and by a rename: it is what says the profile has been set up
    staging = directory / "prefs.js.nimbus-new"
    staging.write_bytes(text.encode("utf-8"))
    staging.replace(directory / "prefs.js")
    return True
