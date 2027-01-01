"""The security state of a profile is ONE road: downloaded and verified by `fetch`, generated once by the engine, kept in the cache, and COPIED into every profile.

A retail Firefox has the intermediates of the public web, OneCRL and the CRLite filters in `cert_storage` from its first second. The core downloads the three collections of
Mozilla's bucket `security-state` only when the changes feed says something is newer, has the engine's generate mode import them once, and every launch copies what the
engine wrote into its profile: no pref, no network while the generation is 24 hours old or less, a renewal when it is older. Nothing here reaches Mozilla or the real engine: the transport (`_intermediates._get`, the one
network seam of the core) is a fake service that serves the feed, the three collections and the attachments and records every URL it was asked, and the engine is the stand-in
of `_fake_security_state_engine.py` (which refuses whatever the generate contract forbids), reached through the one seam of the module (`_security_state._engine_for`).

No test measures a time and none reads a clock: the time of a fetch and the "now" of every decision (the age in the warning) are passed as data, and a launch that is given none reads
`ss._now`, which the `cache` fixture fixes at `T0`. Every refusal is judged by the TREE of the cache, which must be exactly what it was.

The rules of what a launch places come from Firefox 159's cert_storage (security/manager/ssl/cert_storage/src/lib.rs): `note_crlite_update_time` stores now() (:446), so a generation made
from cached data would carry the time of the generation; an update reuses the data of the profile, with no version check, and recreates the database only when it cannot open it
(:222-231); the engine itself ignores a CRLite filter installed ten days ago or more (:464-481). So the engine runs only on data downloaded or confirmed current in the same call, and a
launch places the newest generation whole, whatever its age and the build that made it.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from _exit_support import an_exit
from invisible_core import _cached_asset as asset
from invisible_core import _intermediates as im
from invisible_core import _security_state as ss
from invisible_core import _security_state_generate as gen
from invisible_core import download
from invisible_core.constants import (
    CRLITE_PREF,
    INTERMEDIATES_BUNDLE_PATH,
    INTERMEDIATES_PREF,
    INTERMEDIATES_SERVER_INFO_URL,
    ONECRL_PREF,
    SECURITY_STATE_CHANGESET_URL_TEMPLATE,
    SECURITY_STATE_DIR_NAME,
    SECURITY_STATE_GENERATE_PREF,
    SECURITY_STATE_LATEST_URL,
    SECURITY_STATE_RESULT_NAME,
)
from invisible_core.juggler import connection
from invisible_core.launch import write_user_js
from test_revocations_are_built_as_firefox_reads_them import BASE, crlite as crlite_record, payload
from test_the_intermediates_are_declared import Mozilla as Intermediates

FAKE = Path(__file__).with_name("_fake_security_state_engine.py")
#: A renewal runs in a thread: a test that waits for one that never ends is ended by the timeout, not by a bound of its own.
pytestmark = pytest.mark.timeout(300)

#: The function the launch calls, as it is in the package: the conftest of the suite stubs it for every test that is not about it.
REAL_ENSURE = ss.ensure_security_state
REAL_ENGINE_FOR = ss._engine_for

T0 = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc)
T0_UTC = "2026-11-20T10:00:00Z"
BUILD_A = "20261119174916"
BUILD_B = "20270101000000"
PREFS_OF_THE_SECURITY_STATE = (SECURITY_STATE_GENERATE_PREF, INTERMEDIATES_PREF, ONECRL_PREF, CRLITE_PREF)


def changeset_url(collection: str, expected: int) -> str:
    return SECURITY_STATE_CHANGESET_URL_TEMPLATE.format(collection=collection, expected=expected)


class Service:
    """Mozilla's Remote Settings, as the transport answers it: the feed, the three collections, the server's info, the bundle and the attachments. `calls` is every URL asked."""

    def __init__(self):
        self.calls: list = []
        self.offline = False
        self.hidden: set = set()                 # collections the feed does not list
        self.corrupt_attachments = False         # the CRLite files come with other bytes than the record's hash
        self.inter = Intermediates(timestamp=1000)
        self.onecrl_ts = 1100
        self.onecrl = [{"id": "o1", "enabled": False, "issuerName": "TUZZeA==", "serialNumber": "AMvc+g1kEScJzxS35IWCUA=="}]
        self.crlite_ts = 1200
        self.crlite = [crlite_record("f", 1, incremental=False), crlite_record("d1", 2, incremental=True)]

    def add_delta(self, rid: str, n: int) -> dict:
        record = crlite_record(rid, n, incremental=True)
        self.crlite.append(record)
        return record

    def stamps(self) -> dict:
        return {"intermediates": self.inter.timestamp, "onecrl": self.onecrl_ts, "cert-revocations": self.crlite_ts}

    def feed(self) -> bytes:
        changes = [{"bucket": "main", "collection": "some-other", "last_modified": 5}]
        changes += [{"bucket": "security-state", "collection": c, "last_modified": t} for c, t in self.stamps().items() if c not in self.hidden]
        return json.dumps({"timestamp": 9, "changes": changes}).encode()

    def attachment_urls(self) -> list:
        return [BASE + r["attachment"]["location"] for r in self.crlite]

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        if self.offline:
            raise requests.ConnectionError("no route to host")
        if url == SECURITY_STATE_LATEST_URL:
            return self.feed()
        if url == changeset_url("onecrl", self.onecrl_ts):
            return json.dumps({"timestamp": self.onecrl_ts, "metadata": {}, "changes": self.onecrl}).encode()
        if url == changeset_url("cert-revocations", self.crlite_ts):
            return json.dumps({"timestamp": self.crlite_ts, "metadata": {}, "changes": self.crlite}).encode()
        for record in self.crlite:
            if url == BASE + record["attachment"]["location"]:
                n = int(record["attachment"]["location"].split("/")[-1].split(".")[0])
                data = payload(n)
                return data[:-1] + b"?" if self.corrupt_attachments else data
        return self.inter(url)


class Engine:
    """The stand-in for the engine, behind the module's seam. `runs` is the build id of every generation it was asked for; `args` is what the callers gave as `engine=`."""

    def __init__(self):
        self.build_id = BUILD_A
        self.mode = "ok"
        self.runs: list = []
        self.args: list = []
        self.argvs: list = []   # what the callers gave as `engine_argv=`


@pytest.fixture
def cache(tmp_path, monkeypatch) -> Path:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setenv("INVISIBLE_PLAYWRIGHT_CACHE_DIR", str(cache_dir))
    monkeypatch.delenv("STEALTHFOX_SECURITY_STATE", raising=False)
    monkeypatch.setattr(ss, "ensure_security_state", REAL_ENSURE)
    monkeypatch.setattr(ss, "_WARNED", False)
    monkeypatch.setattr(ss, "_AGE_WARNED", False)
    monkeypatch.setattr(ss, "_now", lambda: T0)   # the one clock of the module: a launch with no `now` is at T0
    monkeypatch.setattr(ss, "_SLOT", asset.FlightSlot())
    monkeypatch.setattr(download, "_SLEEP", lambda seconds: None)   # the retries ask again at once
    monkeypatch.setattr(download, "_note", lambda message: None)
    monkeypatch.setattr(ss, "_RENEWAL", None, raising=False)
    monkeypatch.setattr(ss, "_RENEWAL_SAID", False, raising=False)
    yield cache_dir
    renewal_done()


@pytest.fixture
def service(cache, monkeypatch) -> Service:
    s = Service()
    monkeypatch.setattr(im, "_get", s)
    return s


@pytest.fixture
def engine(cache, monkeypatch) -> Engine:
    e = Engine()

    def seam(given, engine_argv=None):
        e.args.append(given)
        e.argvs.append(engine_argv)
        argv = list(engine_argv) if engine_argv is not None else [sys.executable, "-I", str(FAKE), "-headless", "-no-remote"]
        return argv, gen.EngineId(version="159.0", build_id=e.build_id)

    real_generate = ss.generate

    def counting(command, inputs, eid, out_dir, **kw):
        e.runs.append(eid.build_id)
        monkeypatch.setenv("FAKE_ENGINE_MODE", e.mode)
        monkeypatch.setenv("FAKE_ENGINE_VERSION", "159.0")
        monkeypatch.setenv("FAKE_ENGINE_BUILD_ID", e.build_id)
        return real_generate(command, inputs, eid, out_dir, **kw)

    monkeypatch.setattr(ss, "_engine_for", seam)
    monkeypatch.setattr(ss, "generate", counting)
    return e


def renewal_done() -> None:
    """Waits for the renewal thread of the last launch, when there was one."""
    if getattr(ss, "_RENEWAL", None) is not None:
        ss._RENEWAL[0].join()
        assert not ss._RENEWAL[0].is_alive(), "the renewal did not end"


def said_beside_the_renewal(err: str) -> str:
    """What stderr says once the lines of a renewal that failed are taken out."""
    return "".join(line for line in err.splitlines(True) if "could not update the security state" not in line)


def root_of(cache: Path) -> Path:
    return cache / "security-state"


def versions_of(cache: Path) -> list:
    root = root_of(cache)
    return sorted(p.name for p in root.iterdir() if p.is_dir()) if root.exists() else []


def snapshot(base: Path) -> dict:
    """Every path under `base` with the sha256 of its bytes (None for a directory): what 'the cache is exactly as it was' means."""
    out = {}
    for p in sorted(base.rglob("*")):
        out[p.relative_to(base).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
    return out


def with_the_failure_of(before: dict, now: datetime) -> dict:
    """What the cache is after a launch at `now` whose renewal failed: as it was, and the record of that failure."""
    record = json.dumps({"failed_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ")}).encode()
    return {**before, "security-state/renewal-failed.json": hashlib.sha256(record).hexdigest()}


def state_files(directory: Path) -> dict:
    """The `security_state/` directory of a ready or a profile: name -> bytes."""
    return {p.name: p.read_bytes() for p in sorted((directory / SECURITY_STATE_DIR_NAME).iterdir())}


def user_js_of(profile: Path) -> str:
    return (profile / "user.js").read_text(encoding="utf-8")


def ready_of(cache: Path, version: str, build_id: str = BUILD_A) -> Path:
    return root_of(cache) / version / ("generated-" + build_id)


def filter_names(service: Service) -> list:
    return sorted(r["attachment"]["filename"] for r in service.crlite)


# --- a cold `fetch`: the three collections, one generation, the version in place -----------------------------------------------------------------------

@pytest.mark.integration
def test_a_cold_fetch_downloads_the_three_collections_generates_once_and_puts_the_version_in_place(cache, service, engine):
    path, changed = ss.update_security_state(now=T0)
    assert changed is True
    assert path == ready_of(cache, "1000-1100-1200")
    assert engine.runs == [BUILD_A]
    version = root_of(cache) / "1000-1100-1200"
    assert sorted(p.name for p in version.iterdir()) == sorted(
        ["intermediates.json", "onecrl.json", "crlite.json", "manifest.json", "generated-" + BUILD_A] + filter_names(service))
    assert json.loads((version / "manifest.json").read_text()) == {
        "format": 1, "version": "1000-1100-1200", "updated_utc": T0_UTC,
        "collections": {"intermediates": 1000, "onecrl": 1100, "cert-revocations": 1200}}
    assert sorted(p.name for p in path.iterdir()) == sorted([SECURITY_STATE_RESULT_NAME, SECURITY_STATE_DIR_NAME])
    state = state_files(path)
    assert sorted(state) == sorted(["data.safe.bin", "crlite.filter", "20261112-0-default.filter.delta"])
    assert json.loads((path / SECURITY_STATE_RESULT_NAME).read_text())["engine"]["build_id"] == BUILD_A
    # the three collections were each asked once, through the one feed
    asked = service.calls
    assert asked[0] == SECURITY_STATE_LATEST_URL
    assert changeset_url("intermediates", 1000) in asked and changeset_url("onecrl", 1100) in asked and changeset_url("cert-revocations", 1200) in asked
    assert sorted(p.name for p in cache.iterdir()) == ["security-state"], "nothing is left beside the root"


@pytest.mark.integration
def test_a_second_fetch_with_the_same_feed_asks_only_the_feed_and_generates_nothing(cache, service, engine):
    first, _ = ss.update_security_state(now=T0)
    service.calls.clear()
    before = snapshot(cache)
    path, changed = ss.update_security_state(now=T0 + timedelta(hours=24))
    assert (path, changed) == (first, False)
    assert service.calls == [SECURITY_STATE_LATEST_URL], "the user's command asks the feed every time, and nothing else"
    assert engine.runs == [BUILD_A]
    assert snapshot(cache) == before


@pytest.mark.integration
def test_a_newer_crlite_downloads_only_its_new_delta_and_copies_the_other_two_collections(cache, service, engine):
    """The known-bad is a fetch that downloads the three collections again when one moved (or one that reuses nothing of the filters it already holds): here only the
    changeset of `cert-revocations`, the server's info and the NEW delta are asked, intermediates.json and onecrl.json are copies (never links), and the engine runs once more."""
    ss.update_security_state(now=T0)
    service.add_delta("d2", 3)
    service.crlite_ts = 1300
    service.calls.clear()
    later = T0 + timedelta(days=2)
    path, changed = ss.update_security_state(now=later)
    assert changed is True and path == ready_of(cache, "1000-1100-1300")
    assert service.calls == [SECURITY_STATE_LATEST_URL, changeset_url("cert-revocations", 1300), INTERMEDIATES_SERVER_INFO_URL, service.attachment_urls()[2]]
    assert engine.runs == [BUILD_A, BUILD_A]
    new, old = root_of(cache) / "1000-1100-1300", root_of(cache) / "1000-1100-1200"
    assert json.loads((new / "manifest.json").read_text())["updated_utc"] == "2026-11-22T10:00:00Z"
    assert json.loads((new / "manifest.json").read_text())["collections"] == {"intermediates": 1000, "onecrl": 1100, "cert-revocations": 1300}
    for name in ("intermediates.json", "onecrl.json"):
        assert (new / name).read_bytes() == (old / name).read_bytes()
        assert os.stat(new / name).st_nlink == 1 and os.stat(old / name).st_nlink == 1, "a copy, never a link"
    assert sorted(state_files(path)) == sorted(["data.safe.bin", "crlite.filter", "20261112-0-default.filter.delta", "20261113-0-default.filter.delta"])
    assert versions_of(cache) == ["1000-1100-1200", "1000-1100-1300"], "the previous version stays beside the newest"


@pytest.mark.integration
def test_a_newer_intermediates_alone_downloads_only_the_intermediates(cache, service, engine):
    ss.update_security_state(now=T0)
    service.inter.timestamp = 1050
    service.calls.clear()
    path, changed = ss.update_security_state(now=T0)
    assert changed is True and path == ready_of(cache, "1050-1100-1200")
    assert service.calls == [SECURITY_STATE_LATEST_URL, changeset_url("intermediates", 1050), INTERMEDIATES_SERVER_INFO_URL, BASE + INTERMEDIATES_BUNDLE_PATH]
    new, old = root_of(cache) / "1050-1100-1200", root_of(cache) / "1000-1100-1200"
    for name in ["onecrl.json", "crlite.json"] + filter_names(service):
        assert (new / name).read_bytes() == (old / name).read_bytes()


@pytest.mark.integration
def test_only_the_two_newest_versions_are_kept(cache, service, engine):
    for i in range(3):
        service.onecrl_ts = 1100 + i
        ss.update_security_state(now=T0)
    assert versions_of(cache) == ["1000-1101-1200", "1000-1102-1200"]
    assert ss._newest(root_of(cache)).stamps == (1000, 1102, 1200)


# --- the engine changed: the newest generation is placed whole, with no engine and no network ------------------------------------------------------------

@pytest.mark.integration
def test_an_engine_that_changed_reuses_the_newest_generation_runs_no_engine_and_asks_nobody(cache, service, engine):
    """cert_storage/src/lib.rs:222-231: a retail Firefox that updates reuses the data of its profile, with no version check. The known-bad is a launch that runs the engine again on
    the cached data (lib.rs:446: the generation would be dated now, whatever the age of the data), one that downloads again, or one that hands the browser nothing: the engine
    of another build gets the generation of the build that made it, the engine is NOT run, the transport is not touched, and no `generated-<build>` of the new build appears."""
    first, _ = ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    service.calls.clear()
    before = snapshot(cache)
    ready = REAL_ENSURE(now=T0)
    assert ready is not None and ready.path == first
    assert service.calls == []
    assert engine.runs == [BUILD_A], "the engine was not run for the new build"
    assert not ready_of(cache, "1000-1100-1200", BUILD_B).exists() and snapshot(cache) == before
    assert ready.updated_utc == T0_UTC
    assert REAL_ENSURE(now=T0).path == first and engine.runs == [BUILD_A], "and it is the same on the next launch"
    assert json.loads((ready.path / SECURITY_STATE_RESULT_NAME).read_text())["engine"]["build_id"] == BUILD_A


@pytest.mark.unit
def test_with_several_generations_in_the_newest_version_the_one_of_the_highest_build_is_placed(cache):
    """The newest generation of the newest version, made by any build, is what an engine with none of its own gets: the highest build id (they are timestamps)."""
    _make_version(cache, (2000, 1, 1), BUILD_B)
    older = root_of(cache) / "2000-1-1" / "generated-20240101000000"
    older.mkdir()
    (older / SECURITY_STATE_RESULT_NAME).write_text("{}")
    ready = ss._placeable(root_of(cache), ss._Engine(None, gen.EngineId("159.0", BUILD_A)))
    assert ready is not None and ready.path == ready_of(cache, "2000-1-1", BUILD_B) and ready.made_by_another_build is True
    own = ss._placeable(root_of(cache), ss._Engine(None, gen.EngineId("159.0", "20240101000000")))
    assert own is not None and own.path == older and own.made_by_another_build is False


@pytest.mark.integration
def test_a_fetch_after_an_engine_change_with_nothing_newer_asks_the_feed_and_generates(cache, service, engine):
    ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    service.calls.clear()
    path, changed = ss.update_security_state(now=T0)
    assert (path, changed) == (ready_of(cache, "1000-1100-1200", BUILD_B), False)
    assert service.calls == [SECURITY_STATE_LATEST_URL]
    assert engine.runs == [BUILD_A, BUILD_B]


@pytest.mark.integration
def test_a_fetch_whose_generation_fails_leaves_the_version_as_it_was_and_the_launch_places_the_previous_one(cache, service, engine, capsys):
    """A fetch with nothing newer confirms the data current and generates for the new engine (lib.rs:446: dated now, which is true of data just confirmed). When that generation
    fails the cache is exactly as it was, the fetch says so in one line and returns the generation that was ready, and a launch of the new engine places that one whole
    (lib.rs:222-231: no version check), running no engine."""
    first, _ = ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    engine.mode = "exit1"
    before = snapshot(cache)
    capsys.readouterr()
    assert ss.update_security_state(now=T0) == (first, False)
    assert snapshot(cache) == before
    err = capsys.readouterr().err
    assert err.count("could not update the security state") == 1 and "the one in the cache stays" in err
    ready = REAL_ENSURE(now=T0)
    assert ready is not None and ready.path == first
    assert engine.runs == [BUILD_A, BUILD_B], "only the fetch ran the engine, and it failed"
    assert capsys.readouterr().err == ""


# --- every launch copies ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.integration
def test_every_launch_copies_the_generated_directory_into_its_profile_and_writes_no_pref(cache, service, engine, tmp_path):
    """The known-bad is a launch that does not copy (the profile starts with an empty cert_storage), one that links (a session would write into the cache and into every other
    profile), or one that writes a pref for it. Two launches, two profiles: each has `security_state/` equal to the cache's, every file a real copy, and no line of the
    four prefs of the security state in `user.js`; the transport was not touched."""
    ready, _ = ss.update_security_state(now=T0)
    service.calls.clear()
    runs = list(engine.runs)
    cached = state_files(ready)
    for name in ("p1", "p2"):
        profile = tmp_path / name
        user_js = write_user_js(profile, {"a": 1, "b": "x"})
        assert state_files(profile) == cached
        for f in (profile / SECURITY_STATE_DIR_NAME).iterdir():
            assert os.stat(f).st_nlink == 1 and not f.is_symlink(), "a copy, never a link: %s" % f
        text = user_js.read_text(encoding="utf-8")
        assert text == 'user_pref("a", 1);\nuser_pref("b", "x");\n' + generated_at_line(T0)
        assert not [p for p in PREFS_OF_THE_SECURITY_STATE if '"%s"' % p in text]
    assert service.calls == [] and engine.runs == runs
    (tmp_path / "p1" / SECURITY_STATE_DIR_NAME / "crlite.filter").write_bytes(b"a session rewrote its own copy")
    assert state_files(ready) == cached and state_files(tmp_path / "p2") == cached, "no session writes into the cache or into another profile"
    write_user_js(tmp_path / "p1", {"a": 1})
    assert state_files(tmp_path / "p1") == cached, "a launch of the same profile puts the state back, whole"


def _plan_user_js(monkeypatch, tmp_path: Path, **launch_kw) -> Path:
    """`build_launch_plan`, hermetic like tests/test_launch.py; the profile it wrote."""
    import invisible_core._fpforge as _fp
    import invisible_core._geo as _geo
    import invisible_core._proxy as _proxy
    import invisible_core.download as _dl
    import invisible_core.prefs as _prefs
    from invisible_core._geo import SessionGeo
    from invisible_core._locale import decide_session_locale
    from invisible_core.launch import build_launch_plan

    monkeypatch.setattr(_dl, "ensure_binary", lambda ver=None: "/fake/firefox")
    monkeypatch.setattr(_geo, "prepare_session_geo",
                        lambda tz, proxy, locale="auto", **_kw: SessionGeo("America/New_York", an_exit("198.51.100.4"), locale=decide_session_locale("en-US")))
    monkeypatch.setattr(_fp, "generate_profile", lambda seed, pin=None, viewport=None: SimpleNamespace(windows_version="10.0.26300.9711"))
    monkeypatch.setattr(_prefs, "translate_profile_to_prefs", lambda fp, **kw: {"zoom.stealth.screen.dpr": 1.25})
    monkeypatch.setattr(_proxy, "configure_proxy", lambda proxy, prefs: None)
    pdir = tmp_path / "plan_profile"
    build_launch_plan(42, profile_dir=pdir, timezone="auto", locale="auto", **launch_kw)
    return pdir


class _Stop(Exception):
    pass


def _instance_profile(monkeypatch, tmp_path: Path, **launch_kw) -> Path:
    """`instance.launch` (the core's own client): the profile as it is when `connection.launch` is called, which then stops the launch."""
    from invisible_core.juggler import instance

    seen = {}

    def stop(executable, profile_dir, **kw):
        seen["profile"] = Path(profile_dir)
        raise _Stop()

    monkeypatch.setattr(connection, "launch", stop)
    with pytest.raises(_Stop):
        instance.launch("my-firefox", prefs={"a": 1}, profile_dir=str(tmp_path / "instance_profile"), exit=None, **launch_kw)
    return seen["profile"]


ROADS = {"build_launch_plan": (_plan_user_js, "/fake/firefox"), "instance.launch": (_instance_profile, "my-firefox")}


@pytest.mark.integration
@pytest.mark.parametrize("road", sorted(ROADS))
def test_every_road_of_the_core_s_launch_places_the_state_once_with_the_engine_it_runs(cache, service, engine, monkeypatch, tmp_path, road):
    """The known-bad is a copy made in `connection.launch` only, or with no word of which engine the launch runs: `build_launch_plan` writes its profile and the caller
    spawns the browser itself. Both roads end in `write_user_js`, the one writer, which passes the binary it was given."""
    ready, _ = ss.update_security_state(now=T0)
    service.calls.clear()
    engine.args.clear()
    build, binary = ROADS[road]
    profile = build(monkeypatch, tmp_path)
    assert state_files(profile) == state_files(ready)
    assert not [p for p in PREFS_OF_THE_SECURITY_STATE if '"%s"' % p in user_js_of(profile)]
    assert engine.args == [binary]
    assert service.calls == []


@pytest.mark.unit
def test_the_four_prefs_are_written_in_one_place_of_the_package_and_the_launch_writes_none():
    """One declaration of each name (the constants); the generate mode writes them on its own work profile, and `launch.py` names none."""
    src = Path(ss.__file__).parent
    for pref in PREFS_OF_THE_SECURITY_STATE:
        places = sorted(p.relative_to(src).as_posix() for p in src.rglob("*.py") if pref in p.read_text(encoding="utf-8"))
        assert places == ["constants.py"], (pref, places)
    assert "_PREF" not in (src / "launch.py").read_text(encoding="utf-8")


# --- the warning at ten days ------------------------------------------------------------------------------------------------------------------------

TEN_DAYS = timedelta(days=10)
ONE_SECOND = timedelta(seconds=1)


@pytest.mark.integration
def test_data_ten_days_old_or_more_is_a_warning_on_stderr_once_and_just_under_ten_days_is_not(cache, service, engine, tmp_path, capsys):
    """lib.rs:464-481: the engine ignores a CRLite filter installed ten days ago or more, so from exactly ten days the warning says it ignores the filter,
    with the age in days and `invisible-playwright fetch`. Ten days less a second says nothing. The profile gets the state whole in every case (lib.rs:222-231: a retail profile
    keeps its data)."""
    ready, _ = ss.update_security_state(now=T0)
    cached = state_files(ready)
    service.offline = True   # the renewal of a state this old cannot reach the server: what is placed is what there is
    capsys.readouterr()
    assert ss.place_security_state(tmp_path / "a", now=T0 + TEN_DAYS - ONE_SECOND) is True
    assert said_beside_the_renewal(capsys.readouterr().err) == "", "ten days less a second is fresh"
    assert ss.place_security_state(tmp_path / "b", now=T0 + TEN_DAYS) is True
    err = capsys.readouterr().err
    assert err.count("security state was generated 10 days ago") == 1 and "ignores the CRLite filter" in err and "invisible-playwright fetch" in err, "exactly ten days is stale"
    assert "another engine build" not in err
    assert ss.place_security_state(tmp_path / "c", now=T0 + timedelta(days=30)) is True
    assert said_beside_the_renewal(capsys.readouterr().err) == "", "once per process"
    assert state_files(tmp_path / "c") == cached and state_files(tmp_path / "b") == cached and state_files(tmp_path / "a") == cached


@pytest.mark.integration
@pytest.mark.parametrize("age", [TEN_DAYS, TEN_DAYS + ONE_SECOND, timedelta(days=45)])
def test_a_launch_with_stale_data_copies_everything_the_crlite_filter_and_the_deltas_included(cache, service, engine, tmp_path, capsys, age):
    """(b) lib.rs:222-231 and :464-481: a retail Firefox keeps the data of its profile and the engine itself ignores a CRLite filter that is ten days old or more. The known-bad is a
    stale profile that is stripped of `crlite.filter` and the deltas: with data ten days old (exactly: it is stale) or more the profile has the state whole, and the cache is as it was."""
    ready, _ = ss.update_security_state(now=T0)
    cached = state_files(ready)
    assert "crlite.filter" in cached and any(n.endswith(".delta") for n in cached)
    service.calls.clear()
    service.offline = True
    capsys.readouterr()
    before = snapshot(cache)
    assert ss.place_security_state(tmp_path / "p", now=T0 + age) is True
    assert state_files(tmp_path / "p") == cached
    err = capsys.readouterr().err
    assert "ignores the CRLite filter" in err and "invisible-playwright fetch" in err and "%d days ago" % age.days in err
    assert snapshot(cache) == with_the_failure_of(before, T0 + age), "the cache is as it was, the failure remembered"
    assert service.calls == [SECURITY_STATE_LATEST_URL], "the feed was tried once"


@pytest.mark.integration
def test_a_launch_with_data_ten_days_less_a_second_old_copies_everything_and_says_nothing(cache, service, engine, tmp_path, capsys):
    ready, _ = ss.update_security_state(now=T0)
    service.offline = True
    capsys.readouterr()
    assert ss.place_security_state(tmp_path / "p", now=T0 + TEN_DAYS - ONE_SECOND) is True
    assert state_files(tmp_path / "p") == state_files(ready)
    assert said_beside_the_renewal(capsys.readouterr().err) == ""


ELEVEN_DAYS = timedelta(days=11)


@pytest.mark.integration
@pytest.mark.parametrize("age", [TEN_DAYS, TEN_DAYS + ONE_SECOND])
def test_an_engine_that_changed_places_the_previous_generation_whole_and_says_so_when_the_cached_data_is_stale(cache, service, engine, tmp_path, capsys, age):
    """(a) lib.rs:446 and :222-231: a generation made now from old data would be dated now, and a retail profile keeps its data after an update. The known-bad is a launch that
    refuses, or runs the engine on the old data: ten days exactly, and ten days and a second, the engine is not run, nothing is asked, the cache is as it was, and the profile gets
    the previous generation whole. The warning (lib.rs:464-481) gives the age, that the engine ignores the CRLite filter, that another build made it, and fetch."""
    first, _ = ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    service.calls.clear()
    service.offline = True
    capsys.readouterr()
    before = snapshot(cache)
    ready = REAL_ENSURE(now=T0 + age)
    assert ready is not None and ready.path == first
    assert ss.place_security_state(tmp_path / "p", now=T0 + age) is True
    assert state_files(tmp_path / "p") == state_files(first)
    assert engine.runs == [BUILD_A], "no generation was run"
    assert service.calls == [SECURITY_STATE_LATEST_URL], "the first launch tried the feed; the second remembered that it failed"
    assert snapshot(cache) == with_the_failure_of(before, T0 + age)
    err = capsys.readouterr().err
    assert err.count("security state was generated %d days ago" % age.days) == 1 and "ignores the CRLite filter" in err
    assert "another engine build" in err and "invisible-playwright fetch" in err and err.count("warning") == 1, "one warning per process"


@pytest.mark.integration
def test_an_engine_that_changed_places_the_previous_generation_when_the_cached_data_is_ten_days_less_a_second_old(cache, service, engine, tmp_path, capsys):
    """lib.rs:446 and :222-231: fresh data and a new engine build is not a reason to run the engine either. The previous generation is placed whole, no engine is run, and nothing
    is said: the generation is under ten days old, so the engine uses its filter (lib.rs:464-481), whichever build made it."""
    first, _ = ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    service.calls.clear()
    service.offline = True
    capsys.readouterr()
    ready = REAL_ENSURE(now=T0 + TEN_DAYS - ONE_SECOND)
    assert ready is not None and ready.path == first
    assert engine.runs == [BUILD_A], "no generation was run"
    assert service.calls == [SECURITY_STATE_LATEST_URL]
    assert ss.place_security_state(tmp_path / "p", now=T0 + TEN_DAYS - ONE_SECOND) is True
    assert state_files(tmp_path / "p") == state_files(first)
    assert said_beside_the_renewal(capsys.readouterr().err) == ""


@pytest.mark.integration
def test_an_engine_that_changed_places_the_previous_generation_whole_when_the_data_is_eleven_days_old(cache, service, engine, tmp_path, capsys):
    """(a) The state of a profile after an engine update, as a retail Firefox keeps it (cert_storage/src/lib.rs:222-231: the data of the profile is reused, no version check), and
    a generation made now from eleven-day-old data would be dated now (lib.rs:446). The previous generation is placed WHOLE, the CRLite filter and the deltas included, the engine
    is not run and the network is not asked."""
    first, _ = ss.update_security_state(now=T0)
    cached = state_files(first)
    assert "crlite.filter" in cached and any(n.endswith(".delta") for n in cached)
    engine.build_id = BUILD_B
    service.calls.clear()
    service.offline = True
    capsys.readouterr()
    before = snapshot(cache)
    assert ss.place_security_state(tmp_path / "p", now=T0 + ELEVEN_DAYS) is True
    assert state_files(tmp_path / "p") == cached
    assert engine.runs == [BUILD_A], "the engine was not run"
    assert service.calls == [SECURITY_STATE_LATEST_URL], "the feed was tried once"
    assert snapshot(cache) == with_the_failure_of(before, T0 + ELEVEN_DAYS)


@pytest.mark.integration
def test_the_same_engine_with_data_eleven_days_old_places_the_crlite_filter_and_the_deltas(cache, service, engine, tmp_path, capsys):
    """(b) lib.rs:464-481: it is the engine that ignores a CRLite filter installed ten days ago or more; the core does not strip it from the profile. With the
    same engine and data eleven days old the profile gets `crlite.filter` and every delta, and the warning says the engine ignores the filter."""
    ready, _ = ss.update_security_state(now=T0)
    cached = state_files(ready)
    assert "crlite.filter" in cached and "20261112-0-default.filter.delta" in cached
    service.calls.clear()
    service.offline = True
    capsys.readouterr()
    assert ss.place_security_state(tmp_path / "p", now=T0 + ELEVEN_DAYS) is True
    state = state_files(tmp_path / "p")
    assert "crlite.filter" in state and "20261112-0-default.filter.delta" in state
    assert state == cached
    err = capsys.readouterr().err
    assert "security state was generated 11 days ago" in err and "ignores the CRLite filter" in err and "another engine build" not in err
    assert service.calls == [SECURITY_STATE_LATEST_URL] and engine.runs == [BUILD_A]


@pytest.mark.integration
def test_an_engine_that_changed_with_fresh_data_reuses_the_generation_and_runs_no_engine(cache, service, engine, tmp_path, capsys):
    """(c) lib.rs:446: the engine is not run on cached data because the build changed (the generation would be dated now); lib.rs:222-231: the data of the profile is reused. With
    fresh data and a new build the generation of the previous one is the answer, the engine is not run, the network is not asked, and no `generated-<build>` of the new build is made."""
    first, _ = ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    service.calls.clear()
    capsys.readouterr()
    moment = T0 + timedelta(days=1)
    ready = REAL_ENSURE(now=moment)
    assert ready is not None and ready.path == first
    assert engine.runs == [BUILD_A], "the engine was not run"
    assert service.calls == [], "the network was not asked"
    assert not ready_of(cache, "1000-1100-1200", BUILD_B).exists()
    assert ss.place_security_state(tmp_path / "p", now=moment) is True
    assert state_files(tmp_path / "p") == state_files(first)
    assert capsys.readouterr().err == "", "a generation under ten days old, from whichever build, gets no warning"


@pytest.mark.integration
def test_the_age_of_a_placed_state_is_the_age_of_its_generation_not_of_its_data(cache, service, engine, tmp_path, capsys):
    """cert_storage/src/lib.rs:446 stamps the filters with the moment they are written, and :464-481 judges them by it. A fetch thirty days after the data was downloaded, with nothing
    newer and a new engine build, generates for it from data the feed has just confirmed current: that generation is fresh, so its launch gets the state whole and no warning, while
    the generation of the old build, made thirty days ago, is the one that warns."""
    first, _ = ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    later = T0 + timedelta(days=30)
    path, changed = ss.update_security_state(now=later)
    assert (path, changed) == (ready_of(cache, "1000-1100-1200", BUILD_B), False)
    assert json.loads((path / SECURITY_STATE_RESULT_NAME).read_text())["generated_utc"] == "2026-12-20T10:00:00Z"
    assert json.loads((first / SECURITY_STATE_RESULT_NAME).read_text())["generated_utc"] == T0_UTC
    capsys.readouterr()
    assert ss.place_security_state(tmp_path / "p", now=later + ONE_SECOND) is True
    assert state_files(tmp_path / "p") == state_files(path)
    assert capsys.readouterr().err == ""
    engine.build_id = BUILD_A
    service.offline = True
    ready_a = REAL_ENSURE(now=later)
    assert ready_a is not None and ready_a.path == first and ready_a.updated_utc == T0_UTC


@pytest.mark.unit
def test_a_generation_is_aged_from_its_own_record_and_from_the_date_of_its_data_when_it_has_none(cache):
    """The moment a generation was made is `generated_utc` of its result file; one that records none (a generation of an older core) is aged by the `updated_utc` of its version."""
    _make_version(cache, (1000, 1, 1), BUILD_A)
    eng = ss._Engine(None, gen.EngineId("159.0", BUILD_A))
    assert ss._lookup(root_of(cache), eng).updated_utc == T0_UTC
    result = root_of(cache) / "1000-1-1" / ("generated-" + BUILD_A) / SECURITY_STATE_RESULT_NAME
    result.write_text(json.dumps({"generated_utc": "2026-12-01T00:00:00Z"}))
    assert ss._lookup(root_of(cache), eng).updated_utc == "2026-12-01T00:00:00Z"
    result.write_text(json.dumps({"generated_utc": "yesterday"}))
    assert ss._lookup(root_of(cache), eng).updated_utc == T0_UTC, "a record that is no date is no record"
    other = ss._placeable(root_of(cache), ss._Engine(None, gen.EngineId("159.0", BUILD_B)))
    assert other is not None and other.made_by_another_build is True and other.updated_utc == T0_UTC


@pytest.mark.integration
@pytest.mark.parametrize("age", [TEN_DAYS, TEN_DAYS + ONE_SECOND])
def test_a_fetch_with_nothing_newer_after_an_engine_change_generates_from_the_data_the_feed_confirmed(cache, service, engine, capsys, age):
    """lib.rs:446: a generation is dated now, which is true of data the changes feed has just confirmed current. `update_security_state` asks the feed, finds nothing newer and
    generates for the new engine from the cached data, whatever the `updated_utc` of that data: only the feed was asked."""
    ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    service.calls.clear()
    capsys.readouterr()
    assert ss.update_security_state(now=T0 + age) == (ready_of(cache, "1000-1100-1200", BUILD_B), False)
    assert engine.runs == [BUILD_A, BUILD_B]
    assert service.calls == [SECURITY_STATE_LATEST_URL], "only the feed was asked"
    assert capsys.readouterr().err == ""


@pytest.mark.integration
def test_a_fetch_with_nothing_newer_ten_days_less_a_second_after_an_engine_change_generates(cache, service, engine):
    ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    assert ss.update_security_state(now=T0 + TEN_DAYS - ONE_SECOND) == (ready_of(cache, "1000-1100-1200", BUILD_B), False)
    assert engine.runs == [BUILD_A, BUILD_B]


@pytest.mark.integration
def test_a_fetch_that_builds_a_new_version_after_a_long_time_generates_from_its_own_fresh_data(cache, service, engine):
    """The data of a fetch has `updated_utc` = the fetch's own `now`, so it is fresh whatever the age of the previous version."""
    ss.update_security_state(now=T0)
    service.onecrl_ts += 1
    path, changed = ss.update_security_state(now=T0 + timedelta(days=60))
    assert changed is True and path == ready_of(cache, "1000-1101-1200")
    assert engine.runs == [BUILD_A, BUILD_A]


@pytest.mark.unit
def test_a_state_the_user_gave_has_no_age_and_no_warning(cache, service, tmp_path, monkeypatch, capsys):
    given = tmp_path / "given"
    (given / SECURITY_STATE_DIR_NAME).mkdir(parents=True)
    (given / SECURITY_STATE_DIR_NAME / "data.safe.bin").write_bytes(b"mine")
    (given / SECURITY_STATE_DIR_NAME / "crlite.filter").write_bytes(b"filter")
    (given / SECURITY_STATE_DIR_NAME / "1.filter.delta").write_bytes(b"delta")
    (given / SECURITY_STATE_RESULT_NAME).write_text("{}")
    monkeypatch.setenv("STEALTHFOX_SECURITY_STATE", str(given))
    assert ss.place_security_state(tmp_path / "p", now=T0 + timedelta(days=3650)) is True
    assert capsys.readouterr().err == ""
    assert state_files(tmp_path / "p") == {"data.safe.bin": b"mine", "crlite.filter": b"filter", "1.filter.delta": b"delta"}, "a directory the user gave is copied whole, whatever the date"


# --- nothing that fails changes the cache --------------------------------------------------------------------------------------------------------

def _a_crlite_file_with_other_bytes(service, engine):
    service.corrupt_attachments = True


def _a_onecrl_record_that_is_not_base64(service, engine):
    service.onecrl[0]["issuerName"] = "!!not base64!!"


def _a_generation_that_fails(service, engine):
    engine.mode = "exit1"


def _a_feed_without_a_collection(service, engine):
    service.hidden.add("cert-revocations")


@pytest.mark.integration
@pytest.mark.parametrize("fail", [_a_crlite_file_with_other_bytes, _a_onecrl_record_that_is_not_base64, _a_generation_that_fails, _a_feed_without_a_collection])
def test_a_fetch_that_does_not_add_up_leaves_the_cache_exactly_as_it_was(cache, service, engine, fail, capsys):
    """The known-bad is a version kept (or half kept) although one check failed: the tree of the cache, the root AND beside it, is byte for byte what it was, no staging
    directory is left, the call does not raise, says it in one line on stderr and returns the generation that was ready and `False`."""
    ready, _ = ss.update_security_state(now=T0)
    service.onecrl_ts += 1
    service.add_delta("d2", 3)
    service.crlite_ts += 1
    fail(service, engine)
    before = snapshot(cache)
    capsys.readouterr()
    assert ss.update_security_state(now=T0 + timedelta(days=1)) == (ready, False)
    assert snapshot(cache) == before
    assert [p.name for p in cache.iterdir() if p.name.startswith(".tmp")] == []
    err = capsys.readouterr().err
    assert err.count("could not update the security state") == 1 and len(err.splitlines()) == 1


@pytest.mark.integration
def test_a_cold_fetch_that_fails_leaves_no_version_and_no_staging(cache, service, engine, capsys):
    engine.mode = "exit1"
    assert ss.update_security_state(now=T0) == (None, False)
    assert versions_of(cache) == [] and [p.name for p in cache.iterdir() if p.name.startswith(".tmp")] == []
    assert "there is none in the cache" in capsys.readouterr().err


@pytest.mark.unit
def test_a_fetch_with_no_network_keeps_the_cache_and_says_so_without_raising(cache, service, engine, capsys):
    ready, _ = ss.update_security_state(now=T0)
    service.offline = True
    before = snapshot(cache)
    capsys.readouterr()
    assert ss.update_security_state(now=T0) == (ready, False)
    assert snapshot(cache) == before
    assert capsys.readouterr().err.count("the one in the cache stays") == 1


# --- the date of the state, for the engine --------------------------------------------------------------------------------------------------------

def generated_at_line(moment: datetime) -> str:
    return 'user_pref("zoom.stealth.securitystate.generated_at", %d);\n' % int(moment.timestamp())


@pytest.mark.integration
def test_the_profile_says_when_its_state_was_made(cache, service, engine, tmp_path, monkeypatch):
    """The engine takes the state for ours for seven days from this date. A generated state: the moment it was generated, not the moment of the launch. A ready directory
    the user gave: the moment of the launch. Nothing copied: 0, written too, because `prefs.js` of a reused profile keeps the previous value."""
    ready, _ = ss.update_security_state(now=T0)
    later = T0 + timedelta(hours=20)
    monkeypatch.setattr(ss, "_now", lambda: later)
    assert write_user_js(tmp_path / "generated", {}).read_text(encoding="utf-8").endswith(generated_at_line(T0))
    monkeypatch.setenv("STEALTHFOX_SECURITY_STATE", str(ready))
    assert write_user_js(tmp_path / "given", {}).read_text(encoding="utf-8").endswith(generated_at_line(later))
    monkeypatch.setattr(ss, "ensure_security_state", lambda *a, **kw: None)
    assert write_user_js(tmp_path / "given", {}).read_text(encoding="utf-8").endswith('user_pref("zoom.stealth.securitystate.generated_at", 0);\n')


@pytest.mark.integration
def test_a_launch_with_a_proxy_never_hands_the_sync_to_the_browser(cache, service, engine, tmp_path, monkeypatch):
    """The known-bad is a date of 0, or one eight days old, in the profile of a proxied launch: the engine then runs Mozilla's whole sync, about 32 MB, through the
    user's proxy at every launch of a fresh profile. With a proxy the date is the moment of the launch; with none it stays the generation's, or 0."""
    proxy = {"server": "socks5://127.0.0.1:9"}
    service.offline = True
    nothing = _instance_profile(monkeypatch, tmp_path / "nothing", proxy=proxy)
    assert user_js_of(nothing).endswith(generated_at_line(T0)) and not (nothing / SECURITY_STATE_DIR_NAME).exists()
    assert write_user_js(tmp_path / "direct", {}).read_text(encoding="utf-8").endswith('user_pref("zoom.stealth.securitystate.generated_at", 0);\n')
    service.offline = False
    monkeypatch.setattr(ss, "_SLOT", asset.FlightSlot())
    ss.update_security_state(now=T0)
    later = T0 + timedelta(days=8)
    monkeypatch.setattr(ss, "_now", lambda: later)
    service.offline = True
    old = _instance_profile(monkeypatch, tmp_path / "old", proxy=proxy)
    assert user_js_of(old).endswith(generated_at_line(later))
    renewal_done()
    assert write_user_js(tmp_path / "plain", {}).read_text(encoding="utf-8").endswith(generated_at_line(T0))
    for direct in ({"server": ""}, {"server": "direct://"}):
        assert user_js_of(_instance_profile(monkeypatch, tmp_path / ("d%d" % len(direct["server"])), proxy=direct)).endswith(generated_at_line(T0))


# --- the launch with a cold cache -----------------------------------------------------------------------------------------------------------------

@pytest.mark.unit
def test_a_cold_launch_with_no_network_starts_without_the_state_and_says_so_once(cache, service, engine, tmp_path, capsys):
    """The known-bad is a launch that fails (or hangs) because Mozilla cannot be reached: the browser starts like a retail one with a new profile, `user.js` is written, there is
    no `security_state/`, the warning is said once per process, and nothing is left in the cache."""
    service.offline = True
    profile = tmp_path / "profile"
    user_js = write_user_js(profile, {"a": 1})
    assert user_js.read_text(encoding="utf-8") == 'user_pref("a", 1);\nuser_pref("zoom.stealth.securitystate.generated_at", 0);\n'
    assert not (profile / SECURITY_STATE_DIR_NAME).exists()
    assert capsys.readouterr().err.count("could not be made") == 1
    assert REAL_ENSURE() is None
    assert capsys.readouterr().err == "", "the warning is once per process"
    assert versions_of(cache) == [] and [p.name for p in cache.iterdir() if p.name.startswith(".tmp")] == []
    assert engine.runs == []


@pytest.mark.integration
def test_a_cold_launch_downloads_and_generates_once_in_line_and_the_next_one_only_copies(cache, service, engine, tmp_path):
    write_user_js(tmp_path / "p1", {"a": 1})
    assert versions_of(cache) == ["1000-1100-1200"] and engine.runs == [BUILD_A]
    asked = len(service.calls)
    write_user_js(tmp_path / "p2", {"a": 1})
    assert len(service.calls) == asked and engine.runs == [BUILD_A]
    assert state_files(tmp_path / "p1") == state_files(tmp_path / "p2")
    assert json.loads((root_of(cache) / "1000-1100-1200" / "manifest.json").read_text())["updated_utc"].endswith("Z")


@pytest.mark.integration
def test_the_callers_of_a_cold_cache_in_one_process_share_one_generation(cache, service, engine):
    results: list = []
    errors: list = []

    def call():
        try:
            results.append(REAL_ENSURE())
        except BaseException as exc:   # the thread must report, not die quietly
            errors.append(exc)

    threads = [threading.Thread(target=call) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert engine.runs == [BUILD_A], "one generation for four callers"
    assert len({r.path for r in results}) == 1 and len(results) == 4


# --- the user's own state (STEALTHFOX_SECURITY_STATE) ------------------------------------------------------------------------------------------------

@pytest.mark.unit
def test_a_state_the_user_gave_is_copied_as_it_is_and_nothing_is_asked(cache, service, engine, tmp_path, monkeypatch):
    given = tmp_path / "given"
    (given / SECURITY_STATE_DIR_NAME).mkdir(parents=True)
    (given / SECURITY_STATE_DIR_NAME / "data.safe.bin").write_bytes(b"mine")
    (given / SECURITY_STATE_DIR_NAME / "crlite.filter").write_bytes(b"filter")
    (given / SECURITY_STATE_RESULT_NAME).write_text("{}")
    monkeypatch.setenv("STEALTHFOX_SECURITY_STATE", str(given))
    ready = REAL_ENSURE()
    assert ready is not None and ready.path == given and ready.updated_utc is None
    write_user_js(tmp_path / "p", {"a": 1})
    assert state_files(tmp_path / "p") == {"data.safe.bin": b"mine", "crlite.filter": b"filter"}
    assert ss.update_security_state(now=T0) == (given, False)
    assert service.calls == [] and engine.runs == [] and not root_of(cache).exists()


@pytest.mark.unit
def test_a_state_the_user_gave_with_no_data_copies_nothing(cache, service, engine, tmp_path, monkeypatch):
    """A result and no `security_state/`: a launch copies nothing and does not fail."""
    given = tmp_path / "given"
    given.mkdir()
    (given / SECURITY_STATE_RESULT_NAME).write_text("{}")
    monkeypatch.setenv("STEALTHFOX_SECURITY_STATE", str(given))
    assert ss.place_security_state(tmp_path / "p") is False
    assert not (tmp_path / "p" / SECURITY_STATE_DIR_NAME).exists()


@pytest.mark.unit
def test_a_state_the_user_gave_that_is_not_there_is_an_error(cache, service, engine, tmp_path, monkeypatch):
    monkeypatch.setenv("STEALTHFOX_SECURITY_STATE", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="securitystate-result.json"):
        REAL_ENSURE()
    with pytest.raises(RuntimeError, match="securitystate-result.json"):
        write_user_js(tmp_path / "p", {"a": 1})
    (tmp_path / "empty").mkdir()
    monkeypatch.setenv("STEALTHFOX_SECURITY_STATE", str(tmp_path / "empty"))
    with pytest.raises(RuntimeError, match="securitystate-result.json"):
        REAL_ENSURE()
    assert service.calls == []


# --- what the cache calls complete, and the order of its versions ------------------------------------------------------------------------------------

def _make_version(cache: Path, stamps, build_id=BUILD_A, *, manifest=True, generated=True, name=None) -> Path:
    version = root_of(cache) / (name or "-".join(str(s) for s in stamps))
    version.mkdir(parents=True)
    if manifest:
        (version / "manifest.json").write_text(json.dumps({
            "format": 1, "version": "-".join(str(s) for s in stamps), "updated_utc": T0_UTC,
            "collections": dict(zip(["intermediates", "onecrl", "cert-revocations"], stamps))}))
    if generated:
        (version / ("generated-" + build_id)).mkdir()
        (version / ("generated-" + build_id) / SECURITY_STATE_RESULT_NAME).write_text("{}")
    return version


@pytest.mark.unit
def test_the_newest_version_is_the_highest_tuple_of_three_numbers_not_the_last_name(cache):
    for stamps in [(999, 5, 5), (1000, 1, 1), (1000, 1, 20), (1000, 1, 3)]:
        _make_version(cache, stamps)
    assert [v.stamps for v in ss._versions(root_of(cache))] == [(999, 5, 5), (1000, 1, 1), (1000, 1, 3), (1000, 1, 20)]
    assert ss._newest(root_of(cache)).stamps == (1000, 1, 20)


@pytest.mark.unit
@pytest.mark.parametrize("how", ["no manifest", "no generation", "a generation with no result", "a manifest that names another version", "a name that is not a version"])
def test_a_directory_is_a_version_only_when_it_is_complete(cache, how):
    stamps = (1000, 1100, 1200)
    if how == "no manifest":
        _make_version(cache, stamps, manifest=False)
    elif how == "no generation":
        _make_version(cache, stamps, generated=False)
    elif how == "a generation with no result":
        v = _make_version(cache, stamps, generated=False)
        (v / ("generated-" + BUILD_A)).mkdir()
    elif how == "a manifest that names another version":
        v = _make_version(cache, stamps)
        (v / "manifest.json").write_text(json.dumps({"format": 1, "version": "1-2-3", "updated_utc": T0_UTC,
                                                     "collections": {"intermediates": 1, "onecrl": 2, "cert-revocations": 3}}))
    else:
        _make_version(cache, stamps, name="latest")
    assert ss._versions(root_of(cache)) == []


@pytest.mark.unit
def test_a_launch_finds_nothing_in_an_incomplete_version_and_takes_the_newest_complete_one(cache):
    _make_version(cache, (1000, 1, 1), BUILD_A)
    _make_version(cache, (2000, 1, 1), BUILD_B, generated=False)
    eng = ss._Engine(None, gen.EngineId("159.0", BUILD_A))
    ready = ss._lookup(root_of(cache), eng)
    assert ready == ss.Ready(root_of(cache) / "1000-1-1" / ("generated-" + BUILD_A), T0_UTC)
    assert ss._lookup(root_of(cache), ss._Engine(None, gen.EngineId("159.0", BUILD_B))) is None


@pytest.mark.unit
def test_the_newest_version_decides_even_when_an_older_one_has_the_engine(cache):
    """A launch reads the newest version: the generation of another engine in an older one is not used with newer data."""
    _make_version(cache, (1000, 1, 1), BUILD_B)
    _make_version(cache, (2000, 1, 1), BUILD_A)
    assert ss._lookup(root_of(cache), ss._Engine(None, gen.EngineId("159.0", BUILD_B))) is None


@pytest.mark.unit
def test_the_names_of_the_old_road_are_gone_and_the_new_ones_are_exported():
    import invisible_core

    assert not hasattr(invisible_core, "ensure_intermediates")
    assert invisible_core.ensure_security_state is REAL_ENSURE
    assert invisible_core.update_security_state is ss.update_security_state
    assert not hasattr(invisible_core, "update_intermediates"), "the package exports one name for the update, `update_security_state`"
    assert "update_intermediates" not in invisible_core.__all__
    assert "update_security_state" in invisible_core.__all__
    assert "security-state" in download.STATE_DIRS and "intermediates" not in download.STATE_DIRS


# --- the launch line is the caller's -----------------------------------------------------------------------------------------------------------------

def _minapp_line(tmp_path: Path, monkeypatch) -> list:
    """A caller's launch line of another layout than the invisible one, and the fake told to expect exactly it (plus `-profile <dir>`)."""
    tail = ["-app", str(tmp_path / "minapp"), "-headless", "-no-remote"]
    monkeypatch.setenv("FAKE_ENGINE_EXPECT_ARGS", json.dumps(tail))
    return [sys.executable, "-I", str(FAKE)] + tail


@pytest.mark.unit
def test_the_seam_takes_the_identity_from_the_engine_when_given_else_from_the_first_word_of_the_line(cache, monkeypatch):
    read = []

    def identity(binary):
        read.append(str(binary))
        return gen.EngineId(version="159.0", build_id=BUILD_A)

    monkeypatch.setattr(ss, "engine_id_of", identity)
    line = ["/x/engine/firefox", "-app", "/x/engine/minapp", "-headless", "-no-remote"]
    assert REAL_ENGINE_FOR(None, line) == (line, gen.EngineId("159.0", BUILD_A))
    assert read == ["/x/engine/firefox"]
    read.clear()
    assert REAL_ENGINE_FOR("/y/bin/firefox", line) == (line, gen.EngineId("159.0", BUILD_A))
    assert read == ["/y/bin/firefox"]
    read.clear()
    assert REAL_ENGINE_FOR("/y/bin/firefox") == (["/y/bin/firefox", "-headless", "-no-remote"], gen.EngineId("159.0", BUILD_A))
    assert read == ["/y/bin/firefox"]


@pytest.mark.integration
def test_a_fetch_generates_with_the_callers_launch_line(cache, service, engine, monkeypatch, tmp_path):
    line = _minapp_line(tmp_path, monkeypatch)
    path, changed = ss.update_security_state(engine_argv=line, now=T0)
    assert changed is True and path == ready_of(cache, "1000-1100-1200")
    assert engine.argvs == [line] and engine.runs == [BUILD_A]


@pytest.mark.integration
def test_a_launch_generates_in_line_with_the_callers_launch_line(cache, service, engine, monkeypatch, tmp_path):
    line = _minapp_line(tmp_path, monkeypatch)
    ready = ss.ensure_security_state(engine_argv=line, now=T0)
    assert ready is not None and ready.path == ready_of(cache, "1000-1100-1200")
    assert engine.argvs == [line] and engine.runs == [BUILD_A]


@pytest.mark.integration
def test_write_user_js_passes_the_launch_line_to_the_generation(cache, service, engine, monkeypatch, tmp_path):
    line = _minapp_line(tmp_path, monkeypatch)
    profile = tmp_path / "p"
    write_user_js(profile, {"a": 1}, engine_argv=line)
    assert engine.argvs == [line] and engine.runs == [BUILD_A]
    assert sorted(state_files(profile)) == sorted(["data.safe.bin", "crlite.filter", "20261112-0-default.filter.delta"])


@pytest.mark.integration
def test_write_user_js_with_no_launch_line_gives_none_to_the_seam(cache, service, engine, tmp_path):
    write_user_js(tmp_path / "p", {"a": 1}, engine="/y/bin/firefox")
    assert engine.args == ["/y/bin/firefox"] and engine.argvs == [None]


def _fresh_data_for_an_engine_that_changed(engine, service) -> None:
    """Fresh cached data with a generation for the old build only; the launch under test runs the new one. The transport and the recording start clean."""
    ss.update_security_state(now=T0)
    engine.build_id = BUILD_B
    service.calls.clear()
    engine.runs.clear()
    engine.args.clear()
    engine.argvs.clear()


@pytest.mark.integration
@pytest.mark.parametrize("road", sorted(ROADS))
def test_a_launch_of_a_changed_engine_carries_the_callers_launch_line_to_the_seam_runs_no_engine_and_asks_nobody(cache, service, engine, monkeypatch, tmp_path, road):
    """The known-bad is a public launch that does not carry `engine_argv`: the identity of the engine in use is read from the caller's line. With fresh data and no generation for the
    engine (lib.rs:446, :222-231) the launch places the previous generation and runs no engine, so the line is only the seam's."""
    _fresh_data_for_an_engine_that_changed(engine, service)   # first: the fake is told to expect the caller's line only after the old build was generated
    line = _minapp_line(tmp_path, monkeypatch)
    build, binary = ROADS[road]
    profile = build(monkeypatch, tmp_path, engine_argv=line)
    assert engine.argvs == [line] and engine.runs == []
    assert engine.args == [binary]
    assert state_files(profile), "the previous generation is in the profile"
    assert service.calls == []


@pytest.mark.integration
@pytest.mark.parametrize("road", sorted(ROADS))
def test_a_launch_with_no_launch_line_gives_none_to_the_seam_and_runs_no_engine_for_a_changed_engine(cache, service, engine, monkeypatch, tmp_path, road):
    """The guard: without `engine_argv` the seam is told None (the core's own line, `default_argv` of the engine, is what a generation uses when one is made); a changed engine
    makes none (lib.rs:446, :222-231)."""
    _fresh_data_for_an_engine_that_changed(engine, service)
    build, binary = ROADS[road]
    build(monkeypatch, tmp_path)
    assert engine.argvs == [None] and engine.runs == [] and engine.args == [binary]
    assert service.calls == []


# --- the renewal of a launch ---------------------------------------------------------------------------------------------------------------------------
# cert_storage/src/lib.rs:464-481: the engine ignores a CRLite filter from ten days, and nothing in the browser brings a newer one, so the core renews what a launch places.

HOUR = timedelta(hours=1)


def gated(monkeypatch, service) -> threading.Event:
    """The server answers only after the returned event is set."""
    gate = threading.Event()

    def get(url):
        gate.wait()
        return service(url)

    monkeypatch.setattr(im, "_get", get)
    return gate


@pytest.mark.integration
@pytest.mark.parametrize("age", [timedelta(0), 23 * HOUR, 24 * HOUR])
def test_a_launch_with_a_generation_of_a_day_or_less_asks_nothing(cache, service, engine, age):
    first, _ = ss.update_security_state(now=T0)
    service.calls.clear()
    assert REAL_ENSURE(now=T0 + age).path == first
    assert ss._RENEWAL is None and service.calls == [] and engine.runs == [BUILD_A]


@pytest.mark.integration
def test_a_launch_with_a_generation_of_25_hours_does_not_wait_and_the_next_one_has_the_renewed_state(cache, service, engine, monkeypatch, capsys):
    """The known-bad is a launch that asks nothing: the state ages for ever and from ten days the engine ignores its filter."""
    first, _ = ss.update_security_state(now=T0)
    service.calls.clear()
    gate = gated(monkeypatch, service)
    later = T0 + 25 * HOUR
    capsys.readouterr()
    assert REAL_ENSURE(now=later).path == first, "the launch does not wait for the renewal"
    assert capsys.readouterr().err == "", "a launch that waits says that the server did not answer"
    gate.set()
    renewal_done()
    assert service.calls == [SECURITY_STATE_LATEST_URL], "nothing newer: the feed is the only request"
    assert engine.runs == [BUILD_A, BUILD_A], "and the data it confirmed current is generated again"
    renewed = REAL_ENSURE(now=later)
    assert renewed.path != first and renewed.updated_utc == "2026-11-21T11:00:00Z"
    assert first.is_dir(), "the generation a launch may be copying stays"


@pytest.mark.integration
def test_a_renewal_with_newer_data_on_the_server_downloads_it_for_the_next_launch(cache, service, engine):
    ss.update_security_state(now=T0)
    service.add_delta("d2", 3)
    service.crlite_ts += 1
    REAL_ENSURE(now=T0 + 25 * HOUR)
    renewal_done()
    assert versions_of(cache) == ["1000-1100-1200", "1000-1100-1201"]
    assert REAL_ENSURE(now=T0 + 25 * HOUR).path == ready_of(cache, "1000-1100-1201")


@pytest.mark.integration
def test_a_launch_with_a_generation_of_six_days_waits_and_places_the_renewed_state(cache, service, engine, tmp_path, capsys):
    """A program that runs for a few seconds only would end before a background renewal did."""
    first, _ = ss.update_security_state(now=T0)
    capsys.readouterr()
    later = T0 + timedelta(days=6)
    ready = REAL_ENSURE(now=later)
    assert ready.path != first and ready.updated_utc == "2026-11-26T10:00:00Z"
    assert capsys.readouterr().err == ""


@pytest.mark.integration
def test_ten_launches_together_renew_once(cache, service, engine, monkeypatch, capsys):
    first, _ = ss.update_security_state(now=T0)
    service.calls.clear()
    gate = gated(monkeypatch, service)
    got: list = []
    launches = [threading.Thread(target=lambda: got.append(REAL_ENSURE(now=T0 + 25 * HOUR))) for _ in range(10)]
    for t in launches:
        t.start()
    for t in launches:
        t.join()
    assert capsys.readouterr().err == "", "none of them waited"
    gate.set()
    renewal_done()
    assert [r.path for r in got] == [first] * 10
    assert service.calls == [SECURITY_STATE_LATEST_URL] and engine.runs == [BUILD_A, BUILD_A]


@pytest.mark.integration
def test_without_the_machine_lock_nothing_is_asked_and_the_launch_goes_on(cache, service, engine, monkeypatch, capsys):
    first, _ = ss.update_security_state(now=T0)
    service.calls.clear()
    monkeypatch.setattr(asset, "LOCK_WAIT_S", 0.2)
    with asset.machine_lock(root_of(cache), 0) as held:
        assert held is True
        with asset.machine_lock(root_of(cache), 0) as second:
            assert second is False
        assert REAL_ENSURE(now=T0 + timedelta(days=6)).path == first
        renewal_done()
    assert service.calls == [] and engine.runs == [BUILD_A]
    assert "another process holds the lock" in capsys.readouterr().err


@pytest.mark.integration
def test_a_server_that_does_not_answer_delays_an_old_launch_only_by_its_bound(cache, service, engine, monkeypatch, capsys):
    first, _ = ss.update_security_state(now=T0)
    gate = gated(monkeypatch, service)
    monkeypatch.setattr(ss, "RENEW_ANSWER_S", 0.2)
    capsys.readouterr()
    assert REAL_ENSURE(now=T0 + timedelta(days=6)).path == first
    assert ss._RENEWAL[0].is_alive(), "the launch went on while the server was still silent"
    assert "is not renewed after" in capsys.readouterr().err
    gate.set()


@pytest.mark.integration
@pytest.mark.parametrize("age", [25 * HOUR, timedelta(days=6)], ids=("25h", "6d"))
def test_where_the_cache_cannot_be_written_nobody_is_asked_and_no_launch_waits(cache, service, engine, monkeypatch, capsys, age):
    """An image prepared with `fetch` and mounted read-only: a renewal there can keep neither what it makes nor that it failed, so every launch
    asked Mozilla again and, from five days on, waited for the answer."""
    first, _ = ss.update_security_state(now=T0)
    service.calls.clear()
    real = ss.Path.mkdir

    def refused(self, *args, **kwargs):
        if self.name.startswith(".write-probe"):
            raise PermissionError(13, "read-only", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(ss.Path, "mkdir", refused)
    capsys.readouterr()
    assert REAL_ENSURE(now=T0 + age).path == first
    assert ss._RENEWAL is None and service.calls == [] and engine.runs == [BUILD_A]
    assert capsys.readouterr().err == ""


@pytest.mark.integration
def test_the_look_at_a_cache_that_can_be_written_leaves_nothing_in_it(cache, service, engine):
    ss.update_security_state(now=T0)
    root = root_of(cache)
    before = sorted(p.name for each in (root, root.parent) for p in each.iterdir())
    assert ss._can_be_written(root) is True and ss._can_be_written(root / "none") is False
    assert sorted(p.name for each in (root, root.parent) for p in each.iterdir()) == before


@pytest.mark.integration
def test_a_renewal_that_fails_lets_the_launch_start_and_says_so(cache, service, engine, capsys):
    first, _ = ss.update_security_state(now=T0)
    service.offline = True
    capsys.readouterr()
    assert REAL_ENSURE(now=T0 + timedelta(days=6)).path == first
    assert "could not update the security state" in capsys.readouterr().err


@pytest.mark.integration
def test_a_state_the_user_gave_is_never_renewed(cache, service, engine, tmp_path, monkeypatch):
    given = tmp_path / "given"
    given.mkdir()
    (given / SECURITY_STATE_RESULT_NAME).write_text('{"generated_utc": "2020-01-01T00:00:00Z"}', encoding="utf-8")
    monkeypatch.setenv("STEALTHFOX_SECURITY_STATE", str(given))
    assert REAL_ENSURE(now=T0).path == given
    assert ss._RENEWAL is None and service.calls == [] and engine.runs == []


@pytest.mark.integration
def test_the_two_newest_generations_of_an_engine_are_kept(cache, service, engine):
    ss.update_security_state(now=T0)
    for days in (2, 4, 6):
        ss.update_security_state(now=T0 + timedelta(days=days))
    kept = sorted(g.name for g in (root_of(cache) / "1000-1100-1200").glob("generated-*"))
    assert kept == ["generated-%s.%s" % (BUILD_A, stamp) for stamp in ("20261124T100000Z", "20261126T100000Z")]


@pytest.mark.integration
def test_a_renewal_removes_what_a_program_that_ended_inside_one_left(cache, service, engine):
    ss.update_security_state(now=T0)
    old, young = (root_of(cache).parent / (ss.STAGING_PREFIX + n) for n in ("old", "young"))
    old.mkdir()
    young.mkdir()
    then = old.stat().st_mtime - ss.STAGING_STALE_S - 60
    os.utime(old, (then, then))
    ss.update_security_state(now=T0)
    assert not old.exists() and young.is_dir()


@pytest.mark.integration
def test_a_program_that_is_ending_starts_no_engine(cache, service, engine, monkeypatch):
    first, _ = ss.update_security_state(now=T0)
    ending = threading.Event()
    ending.set()
    monkeypatch.setattr(ss, "_EXITING", ending)
    REAL_ENSURE(now=T0 + 25 * HOUR)
    renewal_done()
    assert engine.runs == [BUILD_A]
    assert REAL_ENSURE(now=T0 + HOUR).path == first


@pytest.mark.integration
@pytest.mark.parametrize("newer", [False, True], ids=["a new generation", "a new version"])
def test_the_lock_the_exit_waits_for_is_held_until_the_generation_is_in_place(cache, service, engine, monkeypatch, newer):
    """A program that ends between the generation and the rename would lose what it has just waited for."""
    ss.update_security_state(now=T0)
    if newer:
        service.add_delta("d2", 3)
        service.crlite_ts += 1
    real = asset.put_in_place
    held: list = []

    def watched(staging, dst, complete):
        held.append(ss._GENERATING.locked())
        real(staging, dst, complete)

    monkeypatch.setattr(asset, "put_in_place", watched)
    ss.update_security_state(now=T0 + 25 * HOUR)
    assert held == [True]


def _another_process(monkeypatch) -> None:
    """What a second process of the machine starts with: the same cache, nothing in memory."""
    monkeypatch.setattr(ss, "_RENEWAL", None)
    monkeypatch.setattr(ss, "_RENEWAL_SAID", False)
    monkeypatch.setattr(ss, "_SLOT", asset.FlightSlot())


@pytest.mark.integration
def test_after_a_silent_server_no_launch_of_the_machine_waits_again_for_an_hour(cache, service, engine, monkeypatch, capsys):
    first, _ = ss.update_security_state(now=T0)
    gate = gated(monkeypatch, service)
    monkeypatch.setattr(ss, "RENEW_ANSWER_S", 0.2)
    later = T0 + timedelta(days=6)
    capsys.readouterr()
    assert REAL_ENSURE(now=later).path == first
    assert "is not renewed after" in capsys.readouterr().err, "the first launch waited up to the bound"
    thread = ss._RENEWAL[0]
    waited: list = []
    monkeypatch.setattr(ss, "_RENEWAL", (thread, SimpleNamespace(wait=lambda limit: waited.append(limit) or False)))
    assert REAL_ENSURE(now=later + timedelta(minutes=59)).path == first
    assert waited == [] and capsys.readouterr().err == "", "the second launch starts at once"
    assert REAL_ENSURE(now=later + HOUR + ONE_SECOND).path == first
    assert waited == [0.2], "after an hour a launch waits again"
    assert capsys.readouterr().err == "", "said once in a process"
    _another_process(monkeypatch)
    assert REAL_ENSURE(now=later + HOUR + timedelta(minutes=30)).path == first
    assert ss._RENEWAL is None and capsys.readouterr().err == "", "a second process starts at once and starts no renewal"
    gate.set()
    thread.join()


@pytest.mark.integration
def test_a_renewal_that_failed_is_not_tried_again_for_an_hour_and_is_forgotten_by_one_that_succeeds(cache, service, engine, monkeypatch, capsys):
    first, _ = ss.update_security_state(now=T0)
    later = T0 + timedelta(days=6)
    service.offline = True
    REAL_ENSURE(now=later)
    renewal_done()
    assert (root_of(cache) / ss.FAILURE_NAME).is_file()
    _another_process(monkeypatch)
    service.calls.clear()
    assert REAL_ENSURE(now=later + timedelta(minutes=59)).path == first
    assert ss._RENEWAL is None and service.calls == []
    service.offline = False
    renewed = REAL_ENSURE(now=later + HOUR + ONE_SECOND)
    renewal_done()
    assert renewed.path != first
    assert not (root_of(cache) / ss.FAILURE_NAME).exists()


@pytest.mark.integration
def test_a_download_that_is_slow_holds_a_launch_only_for_the_total_bound(cache, service, engine, monkeypatch, capsys):
    first, _ = ss.update_security_state(now=T0)
    service.add_delta("d2", 3)
    service.crlite_ts += 1
    gate = threading.Event()

    def get(url):
        if url != SECURITY_STATE_LATEST_URL:
            gate.wait()
        return service(url)

    monkeypatch.setattr(im, "_get", get)
    monkeypatch.setattr(ss, "RENEW_TOTAL_S", 0.2)
    later = T0 + timedelta(days=6)
    capsys.readouterr()
    assert REAL_ENSURE(now=later).path == first
    assert ss._RENEWAL[0].is_alive(), "the launch went on while the download was still going"
    assert "is not renewed after" in capsys.readouterr().err
    gate.set()
    renewal_done()
    assert REAL_ENSURE(now=later).path == ready_of(cache, "1000-1100-1201"), "the thread finished by itself"
    assert not (root_of(cache) / ss.FAILURE_NAME).exists()


def _no_locks_here(monkeypatch, cache, how: str) -> None:
    if how == "the filesystem has no locks":
        def refuse(*args):
            raise OSError(errno.ENOLCK, "no locks available")
        if os.name == "nt":
            import msvcrt
            monkeypatch.setattr(msvcrt, "locking", refuse)
        else:
            import fcntl
            monkeypatch.setattr(fcntl, "flock", refuse)
    else:
        (root_of(cache) / asset.LOCK_NAME).mkdir(parents=True)

    def slept(seconds):
        raise AssertionError("the lock was waited for")

    monkeypatch.setattr(asset, "time", SimpleNamespace(monotonic=time.monotonic, time=time.time, sleep=slept))


@pytest.mark.integration
@pytest.mark.parametrize("how", ["the filesystem has no locks", "the lock file cannot be opened"])
def test_where_no_lock_can_be_taken_the_fetch_downloads_at_once(cache, service, engine, monkeypatch, how):
    _no_locks_here(monkeypatch, cache, how)
    with asset.machine_lock(root_of(cache), asset.LOCK_WAIT_S) as locked:
        assert locked is None
    path, changed = ss.update_security_state(now=T0)
    assert changed and path == ready_of(cache, "1000-1100-1200")


@pytest.mark.integration
def test_a_generation_this_user_cannot_read_is_made_again_beside_it(cache, service, engine, closed_to_this_user):
    """F511: a generation an administrator terminal left closed is no generation; the next update makes one under a name with the moment."""
    first, _ = ss.update_security_state(now=T0)
    closed_to_this_user(first)

    path, changed = ss.update_security_state(now=T0)

    assert changed is False
    assert path is not None, "the closed generation is taken for the only one, and no other is made"
    assert path.parent == first.parent and path.name.startswith(first.name + ".")
    assert state_files(path)
    assert engine.runs == [BUILD_A, BUILD_A]
