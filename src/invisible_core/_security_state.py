"""The security state of a profile, ONE road: what a retail Firefox has in `cert_storage` (the intermediates, OneCRL, the CRLite filters) from its first second.

The core downloads the three collections of Mozilla's bucket `security-state` (`_intermediates.py`, `_revocations.py`), has the engine import them ONCE in its generate
mode (`_security_state_generate.py`), keeps what the engine wrote, and every launch COPIES it, whole, into its profile. A launch writes NO pref of the security state, asks nobody
on a warm cache, runs no engine to place it and starts no thread. A retail Firefox keeps the security state in its own profile and reuses it when it updates
(cert_storage/src/lib.rs:222-231: it recreates the database only when it cannot open it, and checks no version); the profile of a launch gets the same, a copy of the newest state the cache has.

THE CACHE, `download.state_dir("security-state")`:

    <root>/<intermediates_ts>-<onecrl_ts>-<crlite_ts>/        one DATA version: the three collection timestamps
        intermediates.json  onecrl.json  crlite.json + the CRLite filter files the manifest names   (the inputs of the generate mode)
        manifest.json       {"format":1,"version":..,"updated_utc":"YYYY-MM-DDTHH:MM:SSZ","collections":{"intermediates":ts,"onecrl":ts,"cert-revocations":ts}}
        generated-<build_id>/                               one per engine build: `security_state/` + `securitystate-result.json`, as `generate` wrote them

A version is COMPLETE with `manifest.json` AND at least one `generated-*`. It is built in a staging directory beside the root, its generation for the current engine
INCLUDED, and renamed into the root in one step: a reader sees a whole version or none, and a download, a verification or a generation that fails deletes the staging
directory and leaves the cache exactly as it was. A `generated-<build_id>` for another engine is built the same way (a staging directory, one rename) and is immutable once in
place. The newest two versions are kept (a launch may be copying from the previous one); the newest is the highest tuple of the three timestamps. `updated_utc` is the clock
of the fetch that built the version. A generation's own `securitystate-result.json` carries `generated_utc`, the moment it was made, which is the time the engine stamps on the
filters (lib.rs:446) and what the age in the warning is read from; a generation that records none (an older one) is aged by the `updated_utc` of its version.

WHEN THE ENGINE RUNS. A generation is made only on data downloaded, or confirmed current by the changes feed, in the same call: a cold cache (a launch) and `update_security_state`
(`invisible-playwright fetch`). It is never made from cached data because the engine build changed: cert_storage dates a write with the moment it is made (`note_crlite_update_time`
stores now(): lib.rs:446), so a generation made now from old data would look fresh.

WHAT A LAUNCH PLACES. The newest version's generation for the engine in use; when it has none (the engine changed), the newest existing generation of that version, made by any
build, whole, with no engine run. Data ten days old or more is placed whole too, the CRLite filter and the deltas included, and the core never changes the files' times: the engine
itself ignores a CRLite filter installed ten days ago or more, and falls back to OCSP (lib.rs:464-481). Nothing in the browser refreshes the state: Remote Settings does not sync these
collections in this engine, so only the core renews it. A warning on stderr, once per process (`_security_state_generate.age_warning`), says when the placed GENERATION is ten days old
or more, counted from the moment it was made. A ready directory the user gave has no age: copied whole, no warning.

RENEWAL. The age is that of the generation a launch is about to place (`generated_utc`). Up to RENEW_AFTER_S (24 hours) nothing is asked. Older, a daemon thread runs the same work as
`update_security_state` and the launch does not wait: what it makes enters the cache by a rename and serves the next launch. Older than RENEW_IN_LINE_AFTER_S (5 days) the launch waits
for it, so that a program that only ever runs for a few seconds is renewed too: it waits at most RENEW_ANSWER_S for the changes feed to answer and at most RENEW_TOTAL_S in all, and
then starts with what there is while the thread goes on. A renewal that fails, or that a launch stopped waiting for, is remembered in the root (FAILURE_NAME): for
RENEW_RETRY_S no launch of the machine starts or waits for another, and it is said once per process. Where the cache cannot be written (an image mounted read-only) a renewal could keep
nothing, not even its failure: none is started, nobody is asked and no launch waits. With nothing newer on the server, a generation older than 24 hours is generated again from the
data the server just confirmed current. One renewal at a time in a process and, by the lock, on a machine: while another process holds the lock nothing is downloaded. Where no lock can be taken (a root that cannot be written, a filesystem with no locks) the work goes on without one.

THE ROADS:
  * `update_security_state` is what `invisible-playwright fetch` calls, because the user asked: it reads the changes feed (one request, a few hundred bytes) EVERY time, and
    only when a collection is newer than the newest version does it download, and only that collection (an unchanged one is copied from the newest version, never linked;
    the CRLite files already held are not downloaded again). With nothing newer the feed has just confirmed the cached data current, so an engine with no generation, or with one
    older than 24 hours, gets one from that data (no other request). There is no schedule and no state file.
  * `ensure_security_state` / `place_security_state` is what a launch calls BEFORE the browser starts (`launch.write_user_js`, the one writer). A warm cache is answered with no
    request while the generation is 24 hours old or less, and is renewed as above when it is older. A cold cache downloads and generates once, in line. With nothing ever generated
    and a download or a generation that fails there is no state, one warning per process, and the browser starts like a retail one with a new profile and no network.
  * `STEALTHFOX_SECURITY_STATE` names a ready directory (`securitystate-result.json` and, when it has data, `security_state/`): it is copied as it is and nothing is asked,
    downloaded or generated.

The requests of the core are made by this Python process with its own HTTP client (the system proxy settings of the environment apply), not by the browser and not through the
proxy of a launch. A launch with a proxy does not hand the sync to the browser either (`place_and_date`, `proxied`): where the machine has no direct road to Mozilla's
servers the lists do not renew by themselves, and they are prepared with `invisible-playwright fetch` where there is a network, or with `STEALTHFOX_SECURITY_STATE`.
"""
from __future__ import annotations

import atexit
import json
import os
import platform
import re
import shutil
import sys
import hashlib
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

from . import _cached_asset as _asset
from . import _intermediates as _im
from . import _revocations as _rv
from . import download, environment
from ._security_state_generate import (
    GENERATE_TIMEOUT_S,
    EngineId,
    GenerationError,
    Inputs,
    age_warning,
    default_argv,
    engine_id_of,
    generate,
    place_in_profile,
    _stamp_of as _date_of,
)
from .constants import (
    CRLITE_COLLECTION_ID,
    CRLITE_FILE_NAME,
    INTERMEDIATES_COLLECTION_ID,
    INTERMEDIATES_FILE_NAME,
    ONECRL_COLLECTION_ID,
    ONECRL_FILE_NAME,
    SECURITY_STATE_BUCKET,
    SECURITY_STATE_DIR_NAME,
    SECURITY_STATE_GENERATED_AT_PREF,
    SECURITY_STATE_LATEST_URL,
    SECURITY_STATE_RESULT_NAME,
)
from .seal import active_seal
from ._user_dirs import is_closed
from ._waits import about_to_wait

__all__ = ["Ready", "SecurityStateError", "ensure_security_state", "place_security_state", "update_security_state"]

#: The directory of the cache, a name of `download.STATE_DIRS`.
ROOT_NAME = "security-state"
MANIFEST_NAME = "manifest.json"
GENERATED_PREFIX = "generated-"
#: The staging directories live BESIDE the root (`_cached_asset.new_staging`), with this prefix.
STAGING_PREFIX = ".tmp-security-state-"
#: How many data versions stay: the newest, and the one a launch may still be copying from.
KEEP_VERSIONS = 2
#: The three collections, in the order of the version's name.
COLLECTIONS = (INTERMEDIATES_COLLECTION_ID, ONECRL_COLLECTION_ID, CRLITE_COLLECTION_ID)

_VERSION = re.compile(r"(\d+)-(\d+)-(\d+)")
_BUILD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")

#: The one cold generation in flight in this process: the callers of a cold or regenerating cache share it.
_SLOT = _asset.FlightSlot()
#: Each warning is printed once per process.
_WARNED = False
_AGE_WARNED = False


class SecurityStateError(RuntimeError):
    """The feed or the cache says something the core cannot use. The caller's cache stays as it was."""


@dataclass(frozen=True)
class Ready:
    """A generated security state ready to be copied: the `generated-<build_id>` directory, the moment it was made (`generated_utc` of its result file, else the `updated_utc` of
    its version's data; None for a ready directory the user gave) and whether it was made by another engine build than the one in use."""

    path: Path
    updated_utc: Optional[str]
    made_by_another_build: bool = False


class _Version(NamedTuple):
    stamps: Tuple[int, int, int]
    path: Path


@dataclass
class _Engine:
    """The engine a generation is tied to. `argv` is its launch line without the profile, None until a generation needs it: the sealed engine is only resolved (downloaded, if need be) then."""

    argv: Optional[List[str]]
    id: EngineId

    def resolved(self) -> Tuple[List[str], EngineId]:
        if self.argv is not None:
            return self.argv, self.id
        binary = download.ensure_binary()
        real = engine_id_of(binary)
        if real.build_id != self.id.build_id:
            raise GenerationError("the sealed engine's build id is %r, the engine at %s says %r" % (self.id.build_id, binary, real.build_id))
        self.argv, self.id = default_argv(binary), real
        return self.argv, real


def _engine_for(engine: "Optional[str | os.PathLike[str]]", engine_argv: Optional[Sequence[str]] = None) -> Tuple[Optional[List[str]], EngineId]:
    """THE SEAM to the engine: `(argv, id)`, the launch line without the profile and the identity a generation is tied to.
    `engine_argv` given -> that line as it is (the core appends `-profile <work profile>` and nothing else), the identity read (`application.ini`) from `engine` when given, else
    from `engine_argv[0]`. Only `engine` given -> its identity and `default_argv(engine)`. Neither -> the sealed engine: its build id is the seal's for this platform (no file is
    read, no download made) and the argv is None until a generation needs the binary (`default_argv`). A test replaces this function."""
    if engine_argv is not None:
        argv = [str(a) for a in engine_argv]
        if not argv:
            raise GenerationError("the engine's launch line is empty")
        return argv, engine_id_of(engine if engine is not None else argv[0])
    if engine is not None:
        return default_argv(engine), engine_id_of(engine)
    seal = active_seal()
    asset = seal.asset_for(sys.platform, platform.machine())
    if not asset.build_id:
        raise GenerationError("the seal names no build id for this platform")
    return None, EngineId(version=seal.upstream_version, build_id=asset.build_id)


def _the_engine(engine, engine_argv: Optional[Sequence[str]] = None) -> _Engine:
    argv, eid = _engine_for(engine, engine_argv)
    return _Engine(argv, eid)


#: A generation older than this is renewed by the launch that places it.
RENEW_AFTER_S = 24 * 3600
#: Older than this the launch waits for the renewal (the engine ignores a CRLite filter at ten days).
RENEW_IN_LINE_AFTER_S = 5 * 24 * 3600
#: How long a launch that waits gives the changes feed to answer: the bound the GeoIP check of a launch has.
RENEW_ANSWER_S = 5.0
#: The most a launch that waits spends on a renewal, the answer of the feed included.
RENEW_TOTAL_S = 60.0
#: After a renewal that failed, no launch of the machine starts or waits for another one for this long.
RENEW_RETRY_S = 3600
#: In the root: when the last renewal of the machine failed. Removed by the next update that succeeds.
FAILURE_NAME = "renewal-failed.json"
#: A staging directory older than this was left by a process that ended inside a renewal.
STAGING_STALE_S = 3600

_RENEWAL_LOCK = threading.Lock()
_RENEWAL: "Optional[Tuple[threading.Thread, threading.Event]]" = None
_GENERATING = threading.Lock()
_EXITING = threading.Event()
_RENEWAL_SAID = False


class _LockHeld(RuntimeError):
    """Another process holds the lock of the security state: nothing failed, it is doing the work."""


def _record_failure(root: Path, now: datetime) -> None:
    """Writes down, best effort, that a renewal failed: the processes of the machine read it before they try again."""
    path = root / FAILURE_NAME
    tmp = path.with_name(path.name + ".%d.tmp" % os.getpid())
    try:
        root.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"failed_utc": _utc(now)}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def _forget_failure(root: Path) -> None:
    try:
        (root / FAILURE_NAME).unlink()
    except OSError:
        pass


def _failed_lately(root: Path, now: datetime) -> bool:
    try:
        stamp = json.loads((root / FAILURE_NAME).read_bytes().decode("utf-8"))["failed_utc"]
        return not _older_than(stamp, now, RENEW_RETRY_S)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _say_renewal_once(message: str) -> None:
    global _RENEWAL_SAID
    if _RENEWAL_SAID:
        return
    _RENEWAL_SAID = True
    print("invisible_core: " + message, file=sys.stderr, flush=True)


@atexit.register
def _finish_generating() -> None:
    """At exit a renewal thread is ended where it is; one that is running the engine is waited for, so that no engine process and no work profile outlives the program."""
    _EXITING.set()
    about_to_wait()
    if _GENERATING.acquire(timeout=GENERATE_TIMEOUT_S + 10):
        _GENERATING.release()


def _can_be_written(root: Path) -> bool:
    """Whether what a renewal makes can be put in place: it is built beside the root and renamed into it. A directory is made and removed in each
    of the two, because `os.access` answers yes on Windows for a directory that refuses every write."""
    for each in (root, root.parent):
        probe = each / (".write-probe.%d.%d" % (os.getpid(), threading.get_ident()))
        try:
            probe.mkdir()
            probe.rmdir()
        except FileExistsError:
            pass
        except OSError:
            return False
    return True


def _older_than(updated_utc: Optional[str], now: datetime, limit_s: float) -> bool:
    """True when the moment `updated_utc` is more than `limit_s` before `now`, or is no moment, or is that far in the future."""
    try:
        made = datetime.strptime(updated_utc or "", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    moment = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    return abs((moment - made).total_seconds()) > limit_s


def _generated_name(eid: EngineId) -> str:
    if _BUILD_ID.fullmatch(eid.build_id or "") is None:
        raise GenerationError("the engine's build id is not a plain name: %r" % (eid.build_id,))
    return GENERATED_PREFIX + eid.build_id


def _warn_once(message: str) -> None:
    global _WARNED
    if _WARNED:
        return
    _WARNED = True
    print("invisible_core: " + message, file=sys.stderr, flush=True)


def _now() -> datetime:
    """THE ONE READ OF THE CLOCK of this module, for the public entry points called with no `now`; everything below them is given the moment as data. A test replaces it."""
    return datetime.now(timezone.utc)


def _utc(now: datetime) -> str:
    moment = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _root() -> Path:
    return download.state_dir(ROOT_NAME)


# --- the cache -----------------------------------------------------------------------------------------------------------------------------------------

def _version_name(stamps: Sequence[int]) -> str:
    return "-".join(str(n) for n in stamps)


def _read_manifest(directory: Path) -> Optional[dict]:
    """The manifest of a version directory, or None when it is not one that says what its name says."""
    m = _VERSION.fullmatch(directory.name)
    if m is None:
        return None
    try:
        data = json.loads((directory / MANIFEST_NAME).read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return None
    stamps = tuple(int(g) for g in m.groups())
    collections = data.get("collections") if isinstance(data, dict) else None
    if (not isinstance(data, dict) or data.get("format") != 1 or data.get("version") != directory.name
            or not isinstance(collections, dict) or tuple(collections.get(c) for c in COLLECTIONS) != stamps):
        return None
    return data


def _generated_ok(directory: Path) -> bool:
    try:
        return directory.is_dir() and (directory / SECURITY_STATE_RESULT_NAME).is_file()
    except OSError:
        return False    # one an earlier core left closed to this user (see _user_dirs) is no generation


def _is_complete(directory: Path) -> bool:
    """A version is whole with its manifest and at least one generation, one left closed to this user (see _user_dirs) included: the data is there,
    and `_ensure_generated` makes a generation this user can read."""
    if _read_manifest(directory) is None:
        return False
    return any(_generated_ok(g) or is_closed(g) for g in directory.glob(GENERATED_PREFIX + "*"))


def _versions(root: Path) -> List[_Version]:
    """The complete versions of the cache, the oldest first (the order is the tuple of the three timestamps)."""
    found: List[_Version] = []
    if not root.is_dir():
        return found
    for d in root.iterdir():
        m = _VERSION.fullmatch(d.name)
        if m is not None and d.is_dir() and _is_complete(d):
            found.append(_Version(tuple(int(g) for g in m.groups()), d))
    return sorted(found, key=lambda v: v.stamps)


def _newest(root: Path) -> Optional[_Version]:
    versions = _versions(root)
    return versions[-1] if versions else None


def _made_utc(generated: Path, manifest: dict) -> Optional[str]:
    """When a generation was made: the `generated_utc` its result file records, else the `updated_utc` of its version (a generation of an older core records none)."""
    try:
        recorded = json.loads((generated / SECURITY_STATE_RESULT_NAME).read_bytes().decode("utf-8")).get("generated_utc")
    except (OSError, ValueError, AttributeError):
        recorded = None
    if isinstance(recorded, str) and _UTC.fullmatch(recorded):
        return recorded
    return manifest.get("updated_utc")


def _generation(version: Path, eid: EngineId) -> Optional[Path]:
    """The newest generation of a version for this engine: `generated-<build_id>`, or a later one of the same engine, `generated-<build_id>.<moment>`."""
    name = _generated_name(eid)
    found = sorted(g for g in version.glob(name + "*") if (g.name == name or g.name.startswith(name + ".")) and _generated_ok(g))
    return found[-1] if found else None


def _lookup(root: Path, eng: _Engine) -> Optional[Ready]:
    """What a launch finds on a warm cache: the newest version's generation for this engine. No request, no file but the directory's own."""
    newest = _newest(root)
    if newest is None:
        return None
    generated = _generation(newest.path, eng.id)
    if generated is None:
        return None
    manifest = _read_manifest(newest.path) or {}
    return Ready(generated, _made_utc(generated, manifest))


def _placeable(root: Path, eng: _Engine) -> Optional[Ready]:
    """What a launch places: the generation for this engine (`_lookup`) or, when the newest version has none (the engine changed), the newest generation the newest version holds,
    made by any build, WHOLE (the highest build id: they are timestamps). No request, no engine, no file but the directories' own; None only on a cache with no complete version."""
    have = _lookup(root, eng)
    if have is not None:
        return have
    newest = _newest(root)
    if newest is None:
        return None
    generations = sorted(g for g in newest.path.glob(GENERATED_PREFIX + "*") if _generated_ok(g))
    if not generations:
        return None
    manifest = _read_manifest(newest.path) or {}
    return Ready(generations[-1], _made_utc(generations[-1], manifest), made_by_another_build=True)


def _prune(root: Path) -> None:
    for old in _versions(root)[:-KEEP_VERSIONS]:
        shutil.rmtree(old.path, ignore_errors=True)


# --- the feed -------------------------------------------------------------------------------------------------------------------------------------------

def _latest(attempts: int) -> Dict[str, int]:
    """The timestamps of the three collections, from the changes feed (one request). A collection the feed does not list is an error: the version would be a guess."""
    feed = _im._get_json(SECURITY_STATE_LATEST_URL, attempts)
    found: Dict[str, int] = {}
    for entry in feed.get("changes", []) if isinstance(feed, dict) else []:
        if not isinstance(entry, dict) or entry.get("bucket") != SECURITY_STATE_BUCKET or entry.get("collection") not in COLLECTIONS:
            continue
        stamp = entry.get("last_modified")
        if isinstance(stamp, int) and not isinstance(stamp, bool) and stamp > 0:
            found[entry["collection"]] = stamp
    missing = [c for c in COLLECTIONS if c not in found]
    if missing:
        raise SecurityStateError("the changes feed does not list the collection(s) %s" % ", ".join(missing))
    return found


# --- building a version ---------------------------------------------------------------------------------------------------------------------------------

def _stamp_of(path: Path) -> int:
    value = json.loads(path.read_bytes().decode("utf-8")).get("collection_timestamp")
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise SecurityStateError("%s has no collection_timestamp" % path.name)
    return value


def _held_filters(previous: Optional[_Version]) -> Dict[str, Path]:
    """sha256 -> file, for the CRLite filters the newest version already holds: what `fetch_crlite` is allowed to copy instead of downloading."""
    held: Dict[str, Path] = {}
    if previous is None:
        return held
    try:
        manifest = json.loads((previous.path / CRLITE_FILE_NAME).read_bytes().decode("utf-8"))
        for part in [manifest.get("full")] + list(manifest.get("deltas") or []):
            held[part["sha256"].lower()] = previous.path / part["file"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    return held


def _copy_crlite(previous: _Version, staging: Path) -> None:
    """An unchanged `cert-revocations` is COPIED from the newest version: the manifest and every file it names, each checked again against the manifest."""
    manifest = json.loads((previous.path / CRLITE_FILE_NAME).read_bytes().decode("utf-8"))
    for part in [manifest["full"]] + list(manifest.get("deltas") or []):
        raw = (previous.path / part["file"]).read_bytes()
        if len(raw) != part["size"] or hashlib.sha256(raw).hexdigest() != part["sha256"]:
            raise SecurityStateError("the cached CRLite file %s is not what the manifest says" % part["file"])
        (staging / part["file"]).write_bytes(raw)
    shutil.copyfile(previous.path / CRLITE_FILE_NAME, staging / CRLITE_FILE_NAME)


def _inputs_in(directory: Path) -> Inputs:
    return Inputs(directory / INTERMEDIATES_FILE_NAME, directory / ONECRL_FILE_NAME, directory / CRLITE_FILE_NAME)


@contextmanager
def _generating() -> Iterator[None]:
    """Held from the start of a generation until it is in place in the cache: the exit of the program waits for both (`_finish_generating`)."""
    with _GENERATING:
        if _EXITING.is_set():
            raise GenerationError("the program is ending")
        yield


def _generate_into(out_dir: Path, data_dir: Path, eng: _Engine, now: datetime) -> None:
    argv, eid = eng.resolved()
    generate(argv, _inputs_in(data_dir), eid, out_dir, generated_utc=_utc(now))


def _ensure_generated(version: Path, eng: _Engine, now: datetime) -> Path:
    """The generation of a version for this engine that is 24 hours old or less, made from the version's own files when there is none (no network). It is built in a staging
    directory and renamed in under a name of its own, so a generation is immutable once in place and a launch that is copying the previous one is not disturbed; the two newest of
    the engine are kept. Called only on data the changes feed has confirmed current, or has just downloaded, in the same call (`update_security_state`, `_build_version`): a launch
    never calls it on unconfirmed data, because a generation made now from old data would be dated now (cert_storage/src/lib.rs:446). The result file records `now` as the moment
    of the generation."""
    have = _generation(version, eng.id)
    if have is not None and not _older_than(_made_utc(have, _read_manifest(version) or {}), now, RENEW_AFTER_S):
        return have
    name = _generated_name(eng.id)
    plain = have is None and not is_closed(version / name)
    destination = version / (name if plain else "%s.%s" % (name, _utc(now).replace("-", "").replace(":", "")))
    if not _generated_ok(destination):
        staging = _asset.new_staging(_root(), STAGING_PREFIX)
        try:
            with _generating():
                _generate_into(staging, version, eng, now)
                _asset.put_in_place(staging, destination, _generated_ok)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    if not _generated_ok(destination):
        raise SecurityStateError("the generation is not in %s after it was put in place" % destination)
    for old in sorted(g for g in version.glob(name + "*") if g.name == name or g.name.startswith(name + "."))[:-2]:
        shutil.rmtree(old, ignore_errors=True)
    return destination


def _build_version(root: Path, previous: Optional[_Version], feed: Dict[str, int], now: datetime, eng: _Engine, attempts: int) -> Path:
    """Download what is newer than `previous`, copy what is not, verify, generate for `eng`, and put the version in place; the version's directory. Raises on anything that
    does not add up, with the cache as it was and the staging directory gone."""
    utc = _utc(now)
    staging = _asset.new_staging(root, STAGING_PREFIX)
    try:
        def unchanged(collection: str) -> bool:
            return previous is not None and feed[collection] <= previous.stamps[COLLECTIONS.index(collection)]

        if unchanged(INTERMEDIATES_COLLECTION_ID):
            shutil.copyfile(previous.path / INTERMEDIATES_FILE_NAME, staging / INTERMEDIATES_FILE_NAME)
        else:
            _im.fetch_intermediates(staging, feed[INTERMEDIATES_COLLECTION_ID], attempts)
        if unchanged(ONECRL_COLLECTION_ID):
            shutil.copyfile(previous.path / ONECRL_FILE_NAME, staging / ONECRL_FILE_NAME)
        else:
            changeset = _rv.fetch_changeset(ONECRL_COLLECTION_ID, feed[ONECRL_COLLECTION_ID], attempts)
            _rv.write_onecrl(staging, _rv.build_onecrl(changeset, updated_utc=utc))
        if unchanged(CRLITE_COLLECTION_ID):
            _copy_crlite(previous, staging)
        else:
            changeset = _rv.fetch_changeset(CRLITE_COLLECTION_ID, feed[CRLITE_COLLECTION_ID], attempts)
            base = _im._attachments_base(attempts)
            _rv.fetch_crlite(staging, changeset, base, reuse=_held_filters(previous).get, attempts=attempts, updated_utc=utc)

        stamps = tuple(_stamp_of(staging / name) for name in (INTERMEDIATES_FILE_NAME, ONECRL_FILE_NAME, CRLITE_FILE_NAME))
        name = _version_name(stamps)
        destination = root / name
        if _is_complete(destination):
            # The data is a version the cache already holds (the feed was ahead of the collection's own timestamp): nothing new, only perhaps this engine's generation.
            _ensure_generated(destination, eng, now)
            return destination
        with _generating():
            _generate_into(staging / _generated_name(eng.id), staging, eng, now)
            collections = dict(zip(COLLECTIONS, stamps))
            (staging / MANIFEST_NAME).write_bytes(_im._compact({"format": 1, "version": name, "updated_utc": utc, "collections": collections}))
            _asset.put_in_place(staging, destination, _is_complete)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    if not _is_complete(destination):
        raise SecurityStateError("the security state is not in %s after it was put in place" % destination)
    _prune(root)
    return destination


# --- the user's `fetch` ---------------------------------------------------------------------------------------------------------------------------------

def update_security_state(*, engine: "Optional[str | os.PathLike[str]]" = None, engine_argv: Optional[Sequence[str]] = None,
                          now: Optional[datetime] = None) -> Tuple[Optional[Path], bool]:
    """Ask whether the bucket has anything newer than the cache's newest version and, if so, download it, verify it, generate it for the engine and put the version in place.
    `(path, changed)`: the ready `generated-<build_id>` directory (None when there is none) and whether this call put a new DATA version in the cache.

    `engine_argv` is the caller's launch line of the engine without the profile (the core appends `-profile <work profile>`); None is `default_argv` of `engine` or of the sealed
    engine. The identity a generation is tied to is read from `engine` when given, else from `engine_argv[0]`.

    Called by `invisible-playwright fetch`, so it asks the changes feed EVERY time and downloads only what is newer; with nothing newer the feed has just confirmed the cached
    data current, so it generates for the engine when the newest version has no generation for it, or one older than 24 hours, from that data and with no other request. One process of the
    machine at a time: while another one holds the machine lock nothing is downloaded. `STEALTHFOX_SECURITY_STATE` set -> nothing is asked: `(that directory,
    False)`. `now` is the clock of the fetch (what the version's `updated_utc` says); None is the real clock, and only here. Never raises: no network, or anything that does
    not add up, leaves the cache as it was, says so in one line on stderr and returns what is ready."""
    override = os.environ.get(environment.SECURITY_STATE)
    if override:
        return Path(override), False
    root = _root()
    eng: Optional[_Engine] = None
    try:
        eng = _the_engine(engine, engine_argv)
        return _update(root, eng, _now() if now is None else now, download.DOWNLOAD_ATTEMPTS)
    except Exception as exc:
        return _not_updated(root, eng, exc), False


def _update(root: Path, eng: _Engine, now: datetime, attempts: int, *, only_when_old: bool = False,
            answered: Optional[threading.Event] = None) -> Tuple[Optional[Path], bool]:
    """The work of `update_security_state` and of a renewal, under the machine lock; while another process holds it nothing is downloaded (where no lock can be
    taken at all, the work goes on without one). `only_when_old` (a renewal) does nothing when what
    another process left while this one waited is 24 hours old or less. `answered` is set when the changes feed has answered."""
    with _asset.machine_lock(root, _asset.LOCK_WAIT_S) as locked:
        if locked is False:
            raise _LockHeld("another process holds the lock of the security state")
        if only_when_old:
            have = _placeable(root, eng)
            if have is not None and not _older_than(have.updated_utc, now, RENEW_AFTER_S):
                _forget_failure(root)
                return have.path, False
        _drop_stale_staging(root)
        feed = _latest(attempts)
        if answered is not None:
            answered.set()
        newest = _newest(root)
        if newest is not None and all(feed[c] <= newest.stamps[i] for i, c in enumerate(COLLECTIONS)):
            generated = _ensure_generated(newest.path, eng, now)
            _forget_failure(root)
            return generated, False
        built = _build_version(root, newest, feed, now, eng, attempts)
        _forget_failure(root)
        return _generation(built, eng.id), built != getattr(newest, "path", None)


def _drop_stale_staging(root: Path) -> None:
    """Removes what a process that ended inside a renewal left beside the root (the times compared are file times: the machine's clock)."""
    for left in root.parent.glob(STAGING_PREFIX + "*"):
        try:
            if time.time() - left.stat().st_mtime > STAGING_STALE_S:
                shutil.rmtree(left, ignore_errors=True)
        except OSError:
            pass


def _not_updated(root: Path, eng: Optional[_Engine], exc: Exception, say: Callable[[str], None] = lambda line: print(
        "invisible_core: " + line, file=sys.stderr, flush=True)) -> Optional[Path]:
    """Says in one line that the state could not be updated; the ready directory that stays, or None."""
    kept = None
    try:
        ready = _placeable(root, eng) if eng is not None else None
        kept = ready.path if ready is not None else None
    except Exception:
        kept = None
    say("could not update the security state (%s); %s" % (
        exc, "the one in the cache stays" if kept is not None else "there is none in the cache, and the browser starts without it"))
    return kept


def _renewal(root: Path, eng: _Engine, now: datetime, answered: threading.Event) -> None:
    try:
        _update(root, eng, now, 1, only_when_old=True, answered=answered)
    except Exception as exc:
        if not isinstance(exc, _LockHeld):
            _record_failure(root, now)
        _not_updated(root, eng, exc, _say_renewal_once)
    finally:
        answered.set()


def _renew_if_old(root: Path, eng: _Engine, ready: Ready, now: datetime) -> Ready:
    """What a launch places, after the renewal its age asks for (see RENEWAL at the top): `ready` itself unless the launch waited and a newer one is in the cache."""
    global _RENEWAL
    if not _older_than(ready.updated_utc, now, RENEW_AFTER_S) or _failed_lately(root, now) or not _can_be_written(root):
        return ready
    with _RENEWAL_LOCK:
        if _RENEWAL is None or not _RENEWAL[0].is_alive():
            answered = threading.Event()
            thread = threading.Thread(target=_renewal, args=(root, eng, now, answered), name="invisible-security-state", daemon=True)
            thread.start()
            _RENEWAL = (thread, answered)
        thread, answered = _RENEWAL
    if not _older_than(ready.updated_utc, now, RENEW_IN_LINE_AFTER_S):
        return ready
    started = time.monotonic()
    waited = RENEW_ANSWER_S
    about_to_wait()
    if answered.wait(RENEW_ANSWER_S):
        thread.join(max(0.0, RENEW_TOTAL_S - (time.monotonic() - started)))
        if not thread.is_alive():
            return _placeable(root, eng) or ready
        waited = RENEW_TOTAL_S
    _record_failure(root, now)
    _say_renewal_once("the security state is not renewed after %d seconds; this launch starts with the one in the cache. To avoid the wait, run `invisible-playwright fetch` "
                      "(for a container, when its image is built) or set %s to a ready directory." % (waited, environment.SECURITY_STATE))
    return ready


# --- the launch -----------------------------------------------------------------------------------------------------------------------------------------

def _override_ready(override: str) -> Ready:
    p = Path(override)
    if not (p / SECURITY_STATE_RESULT_NAME).is_file():
        raise RuntimeError(f"{environment.SECURITY_STATE} points to a directory with no {SECURITY_STATE_RESULT_NAME}: {p}")
    return Ready(p, None)


def _make_ready(root: Path, eng: _Engine, now: datetime) -> Ready:
    """What a launch finds when it has to make it: only a cold cache gets here (`_placeable` answers every other), and it is downloaded and generated once, in line, one process
    of the machine at a time. Whoever gets the lock after another finished uses what that one left."""
    with _asset.machine_lock(root, _asset.LOCK_WAIT_S):
        have = _placeable(root, eng)
        if have is not None:
            return have
        _build_version(root, None, _latest(download.DOWNLOAD_ATTEMPTS), now, eng, download.DOWNLOAD_ATTEMPTS)
        made = _lookup(root, eng)
    if made is None:
        raise SecurityStateError("no generation for the engine is in the cache after it was made")
    return made


def _ensure(engine, engine_argv, now: datetime) -> Optional[Ready]:
    override = os.environ.get(environment.SECURITY_STATE)
    if override:
        return _override_ready(override)
    try:
        eng = _the_engine(engine, engine_argv)
        root = _root()
        ready = _asset.ensure_once(
            _SLOT,
            cached=lambda: _placeable(root, eng),
            check_due=lambda: False,   # a generation in the cache is the answer: its age decides the renewal below
            mark_checked=lambda: None,
            fetch=lambda: _make_ready(root, eng, now),
        )
    except Exception as exc:
        _warn_once("the security state (intermediates, OneCRL, CRLite) could not be made (%s); the browser starts like a retail one with a new profile. "
                   "Connect once to download it, or set %s to a ready directory." % (exc, environment.SECURITY_STATE))
        return None
    try:
        return _renew_if_old(root, eng, ready, now)
    except Exception as exc:
        _not_updated(root, eng, exc)
        return ready


def ensure_security_state(*, engine: "Optional[str | os.PathLike[str]]" = None, engine_argv: Optional[Sequence[str]] = None,
                          now: Optional[datetime] = None) -> Optional[Ready]:
    """The ready security state of this engine, or None. `engine_argv` is the caller's launch line without the profile (see `update_security_state`). `now` is the moment the age in the warning is judged at, and the time recorded in a cold generation; None is the real clock, and only here.

    Resolution order:
      1. ``STEALTHFOX_SECURITY_STATE`` -> that directory (user-supplied / CI), as `Ready(dir, None)`; one that does not hold `securitystate-result.json` is an error.
      2. The newest version in the cache has a generation for this engine -> it, with no request while it is 24 hours old or less; older, it is renewed (see RENEWAL at the top).
      3. The newest version has no generation for this engine (the engine changed) -> its newest generation, made by any build, whole: no engine is run on unconfirmed data
         (a generation made now from old data would be dated now: cert_storage/src/lib.rs:446), and the renewal of 2 applies. `Ready.made_by_another_build` says so.
      4. A cold cache -> downloaded and generated once, in line (the callers of one process share it, other processes wait for the machine lock and read what it left).
      5. Nothing was ever generated and the download or the generation fails -> a warning on stderr once per process, and None: the browser starts like a retail one with a new
         profile and no network."""
    return _ensure(engine, engine_argv, _now() if now is None else now)


def _age_warn_once(ready: Ready, now: datetime) -> None:
    global _AGE_WARNED
    if ready.updated_utc is None or _AGE_WARNED:
        return
    text = age_warning(ready.updated_utc, now, made_by_another_build=ready.made_by_another_build)
    if text is None:
        return
    _AGE_WARNED = True
    print(text, file=sys.stderr, flush=True)


def place_security_state(profile_dir: "str | os.PathLike[str]", *, engine: "Optional[str | os.PathLike[str]]" = None, engine_argv: Optional[Sequence[str]] = None,
                         now: Optional[datetime] = None) -> bool:
    """What a launch calls: puts a COPY of the ready `security_state/` in `profile_dir`; True when something was copied.

    `engine_argv` is the caller's launch line of the engine without the profile (None: the invisible launch).

    `ensure_security_state` (looked up in this module's globals, so a test that stubs it stubs the launch) and `place_in_profile` (a copy, whole, never a link: the engine rewrites the
    files in place). Nothing is left out of the copy whatever the age of the data, and the core never changes the files' times: the engine ignores a CRLite filter installed ten days
    ago or more (cert_storage/src/lib.rs:464-481), and only the core renews the state (see RENEWAL at the top). A warning of `age_warning` is printed once per process, only when the generation
    is ten days old or more (counted from when it was made): the age in days, what the engine does with a filter that old, and that another engine build made it. A ready directory the user gave has no age: copied whole, no warning. With
    nothing ready, or nothing to copy (a ready directory with no data), the profile is not touched. A copy that fails is removed whole and said once: half a `cert_storage` is worse
    than none. `now` is the clock of the decision; None is the real clock, and only here."""
    moment = _now() if now is None else now
    return _place(profile_dir, engine, engine_argv, moment) is not None


def place_and_date(profile_dir: "str | os.PathLike[str]", *, engine: "Optional[str | os.PathLike[str]]" = None, engine_argv: Optional[Sequence[str]] = None,
                   now: Optional[datetime] = None, proxied: bool = False) -> Dict[str, int]:
    """`place_security_state`, answering the pref of the profile that dates the state (`SECURITY_STATE_GENERATED_AT_PREF`), in seconds since the epoch: the moment the
    copied generation was made; for a ready directory the user gave, the moment of the launch; 0 when nothing was copied, or the generation records no date that can be read.

    A PROXIED LAUNCH (`proxied`) NEVER HANDS THE SYNC TO THE BROWSER: its date is the moment of the launch, whatever was copied. On 0, or on a date older than seven
    days, the engine runs Mozilla's whole sync, about 32 MB, at every launch of a fresh profile, and it would go through the user's proxy, where a retail profile
    pays it once. Behind a proxy the state is renewed by the core alone."""
    moment = _now() if now is None else now
    ready = _place(profile_dir, engine, engine_argv, moment)
    made = moment if proxied else None
    if ready is not None and not proxied:
        made = moment if os.environ.get(environment.SECURITY_STATE) else _date_of(ready.updated_utc)
    return {SECURITY_STATE_GENERATED_AT_PREF: 0 if made is None else int(made.timestamp())}


def _place(profile_dir: "str | os.PathLike[str]", engine: "Optional[str | os.PathLike[str]]", engine_argv: Optional[Sequence[str]], moment: datetime) -> Optional[Ready]:
    """The copy of `place_security_state`; the state that was copied, None when nothing was."""
    ready = ensure_security_state(engine=engine, engine_argv=engine_argv, now=moment)
    if ready is None:
        return None
    try:
        copied = place_in_profile(ready.path, Path(profile_dir))
    except Exception as exc:
        shutil.rmtree(Path(profile_dir) / SECURITY_STATE_DIR_NAME, ignore_errors=True)
        _warn_once("the security state could not be copied into the profile (%s); the browser starts like a retail one with a new profile" % (exc,))
        return None
    _age_warn_once(ready, moment)
    return ready if copied else None
