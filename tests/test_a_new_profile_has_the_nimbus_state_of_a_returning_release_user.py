"""A NEW profile is born with the Nimbus state a returning release user has, written by the core before Firefox starts.

Every release user is enrolled by Remote Settings in the rollouts of data/retail/nimbus_rollouts.json. Firefox applies their
prefs itself at startup, from its own stores; a profile that never ran it has none and the rollouts would reach the running
browser mid-session, from the network (the regression: the prefs of #651, `network.http.happy_eyeballs_enabled` and
`network.http.dictionaries.enable`, changed under a page that had already started to load). The core therefore writes, for a
new profile only:

  * `prefs.js`: the two ids and the migration counters, and nothing else;
  * `<storeID>.sqlite`: the datastore with one NimbusEnrollments row per selected rollout;
  * `ExperimentStoreData.json`: the same enrollments, as the ExperimentStore keeps them.

and no pref of a rollout, anywhere (`user.js` included). Both launch paths do it, before `user.js`.
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone

import pytest

from invisible_core import _nimbus_profile as nimbus_profile
from invisible_core import _retail
from invisible_core.launch import write_user_js

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 11, 17, 45, 9, 123456, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def table():
    return _retail.table("nimbus_rollouts")


def _written(tmp_path, seed=1561645783, name="profile", now=NOW):
    profile = tmp_path / name
    assert nimbus_profile.write_nimbus_profile(profile, seed, now=now) is True
    return profile


def _decode_jsonb(blob: bytes):
    """A reader of SQLite's JSONB, written from its documentation, for the cross-check of what the core writes."""
    def node(at):
        head = blob[at]
        kind, size, at = head & 0x0F, head >> 4, at + 1
        if size >= 12:
            width = {12: 1, 13: 2, 14: 4, 15: 8}[size]
            size, at = int.from_bytes(blob[at:at + width], "big"), at + width
        payload = blob[at:at + size]
        end = at + size
        if kind == 0:
            return None, end
        if kind in (1, 2):
            return kind == 1, end
        if kind == 3:
            return int(payload), end
        if kind == 7:
            return payload.decode("utf-8"), end
        if kind == 8:
            return json.loads('"' + payload.decode("utf-8") + '"'), end
        if kind in (11, 12):
            items, pos = [], at
            while pos < end:
                value, pos = node(pos)
                items.append(value)
            return (items, end) if kind == 11 else (dict(zip(items[::2], items[1::2])), end)
        raise AssertionError(f"JSONB type {kind}")

    value, end = node(0)
    assert end == len(blob)
    return value


# --------------------------------------------------------------------------- prefs.js


def test_a_new_profile_gets_prefs_js_with_the_two_ids_and_the_migration_counters_and_nothing_else(tmp_path, table):
    profile = _written(tmp_path)
    lines = (profile / "prefs.js").read_text(encoding="utf-8").split("\n")
    assert lines[-1] == "" and b"\r" not in (profile / "prefs.js").read_bytes()
    lines = lines[:-1]
    parsed = {}
    for line in lines:
        m = re.fullmatch(r'user_pref\("([^"]+)", ("[^"]*"|-?\d+)\);', line)
        assert m, f"a line that is not a pref line: {line!r}"
        parsed[m.group(1)] = json.loads(m.group(2))
    assert [re.match(r'user_pref\("([^"]+)"', l).group(1) for l in lines] == sorted(parsed), "sorted as Firefox writes them"
    assert set(parsed) == {"toolkit.profiles.storeID", "nimbus.profileId"} | set(table["migrations"])
    assert {k: parsed[k] for k in table["migrations"]} == table["migrations"]
    assert re.fullmatch(r"[0-9a-f]{8}", parsed["toolkit.profiles.storeID"])
    pid = parsed["nimbus.profileId"]
    assert pid == pid.lower() and not pid.startswith("{") and re.fullmatch(r"[0-9a-f-]{36}", pid)
    assert uuid.UUID(pid).version == 4 and uuid.UUID(pid).variant == uuid.RFC_4122


def test_no_pref_of_a_rollout_is_written_by_the_core_in_prefs_js_or_user_js(tmp_path, table):
    profile = _written(tmp_path)
    write_user_js(profile, {"intl.accept_languages": "en-US, en"})
    names = {p["name"] for r in table["selected"] for p in r["set_prefs"]}
    assert {"network.http.happy_eyeballs_enabled", "network.http.dictionaries.enable"} <= names
    for file in ("prefs.js", "user.js"):
        text = (profile / file).read_text(encoding="utf-8")
        assert not [n for n in names if n in text], f"{file} sets a pref of a rollout"
    assert "true" not in (profile / "prefs.js").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- the datastore


def test_the_datastore_has_the_schema_the_version_and_one_row_per_rollout(tmp_path, table):
    profile = _written(tmp_path)
    prefs_js = (profile / "prefs.js").read_text(encoding="utf-8")
    store = re.search(r'"toolkit\.profiles\.storeID", "([0-9a-f]{8})"', prefs_js).group(1)
    profile_id = re.search(r'"nimbus\.profileId", "([^"]+)"', prefs_js).group(1)
    assert sorted(p.name for p in profile.iterdir()) == sorted(["prefs.js", "ExperimentStoreData.json", f"{store}.sqlite"]), (
        "the datastore is closed complete: no -wal, no -shm, no staging file")
    path = profile / f"{store}.sqlite"
    assert path.read_bytes()[:16] == b"SQLite format 3\x00"
    assert path.read_bytes()[18:20] == b"\x02\x02", "the file is in the WAL journal mode, as Firefox opens it"
    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == table["schema"]["user_version"] == 7
        assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid")] == [
            "Profiles", "SharedPrefs", "NimbusEnrollments", "Heartbeats", "MessagingSystemMessageImpressions",
            "MessagingSystemMessageBlocklist", "NimbusSyncTimestamps"]
        rows = conn.execute("SELECT id, profileId, slug, branchSlug, recipe, active, unenrollReason, lastSeen, setPrefs, "
                            "prefFlips, source, typeof(recipe), typeof(setPrefs), typeof(active) FROM NimbusEnrollments ORDER BY id").fetchall()
        assert conn.execute("SELECT count(*) FROM Profiles").fetchone()[0] == 0
        if sqlite3.sqlite_version_info >= (3, 45, 0):  # SQLite's own reading of what was written
            theirs = {r[0]: json.loads(r[1]) for r in conn.execute("SELECT slug, json(recipe) FROM NimbusEnrollments")}
            assert theirs == {r["slug"]: r["recipe"] for r in table["selected"]}
    finally:
        conn.close()
    assert [r[2] for r in rows] == [r["slug"] for r in table["selected"]]
    assert len(rows) == len(table["selected"]) >= 8
    for row, rollout in zip(rows, table["selected"]):
        (_id, pid, slug, branch_slug, recipe, active, reason, last_seen, set_prefs, flips, source, t_recipe, t_prefs, t_active) = row
        assert pid == profile_id and branch_slug == rollout["branch"]["slug"]
        assert t_recipe == "blob" and _decode_jsonb(recipe) == rollout["recipe"], "json(recipe) is the record's object"
        assert t_prefs == "blob" and _decode_jsonb(set_prefs) == rollout["set_prefs"]
        assert (active, t_active) == (1, "integer") and reason is None and flips is None and source == "rs-loader"
        assert last_seen == "2026-12-11T17:45:09.123Z"


def test_a_rollout_that_sets_no_pref_has_the_empty_list_as_its_setprefs(tmp_path, table):
    profile = _written(tmp_path)
    store = re.search(r'"toolkit\.profiles\.storeID", "([0-9a-f]{8})"', (profile / "prefs.js").read_text(encoding="utf-8")).group(1)
    conn = sqlite3.connect(str(profile / f"{store}.sqlite"))
    try:
        empty = [r["slug"] for r in table["selected"] if not r["set_prefs"]]
        assert empty
        for slug in empty:
            blob = conn.execute("SELECT setPrefs FROM NimbusEnrollments WHERE slug = ?", (slug,)).fetchone()[0]
            assert blob == b"\x0b" and _decode_jsonb(blob) == []
    finally:
        conn.close()


def test_the_jsonb_the_core_writes_is_what_sqlite_writes_for_the_same_text(table):
    values = [r["recipe"] for r in table["selected"]] + [r["set_prefs"] for r in table["selected"]] + [
        None, True, False, 0, -7, 123456789, "", "a", 'quote " and \\ and \n and é and \u2028 and \x01', [], {}, [[], {}],
        {"a": {"b": [1, {"c": None}]}}, "x" * 300, ["y" * 70000]]
    if sqlite3.sqlite_version_info < (3, 45, 0):
        assert nimbus_profile.jsonb(None) == b"\x00" and nimbus_profile.jsonb([]) == b"\x0b"
        assert nimbus_profile.jsonb("a") == b"\x17a" and nimbus_profile.jsonb(5) == b"\x13" + b"5"
        return
    conn = sqlite3.connect(":memory:")
    try:
        for value in values:
            text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            assert nimbus_profile.jsonb(value) == conn.execute("SELECT jsonb(?)", (text,)).fetchone()[0], text[:60]
    finally:
        conn.close()


def test_a_number_javascript_writes_differently_is_refused():
    with pytest.raises(ValueError):
        nimbus_profile.jsonb(0.5)
    assert nimbus_profile.jsonb(3.0) == nimbus_profile.jsonb(3)


# --------------------------------------------------------------------------- the ExperimentStore file


def test_the_experiment_store_holds_the_same_enrollments_as_the_datastore(tmp_path, table):
    profile = _written(tmp_path)
    data = json.loads((profile / "ExperimentStoreData.json").read_text(encoding="utf-8"))
    assert list(data) == [r["slug"] for r in table["selected"]]
    shapes = table["stores"]
    for rollout in table["selected"]:
        e = data[rollout["slug"]]
        recipe = rollout["recipe"]
        assert e["slug"] == rollout["slug"] and e["source"] == "rs-loader" and e["active"] is True and e["isRollout"] is True
        assert e["lastSeen"] == "2026-12-11T17:45:09.123Z"
        assert e["branch"] == next(b for b in recipe["branches"] if b["slug"] == rollout["branch"]["slug"])
        assert e["featureIds"] == recipe["featureIds"] and e["prefs"] == rollout["set_prefs"]
        assert e["localizations"] == recipe.get("localizations")
        assert "unenrollReason" not in e and "prefFlips" not in e
        keys = [k for k in shapes["enrollment_keys"] + shapes["enrollment_labs_keys"] + ["prefs"] if k in e]
        assert list(e) == keys, "the keys are in the order Firefox builds the object"
        if "isFirefoxLabsOptIn" in recipe:
            assert e["isFirefoxLabsOptIn"] is False and "requiresRestart" in e
    # the same two enrollments in both stores, as for a user who has run the browser
    store = re.search(r'"toolkit\.profiles\.storeID", "([0-9a-f]{8})"', (profile / "prefs.js").read_text(encoding="utf-8")).group(1)
    conn = sqlite3.connect(str(profile / f"{store}.sqlite"))
    try:
        rows = {r[0]: (r[1], r[2], _decode_jsonb(r[3])) for r in conn.execute("SELECT slug, branchSlug, lastSeen, setPrefs FROM NimbusEnrollments")}
    finally:
        conn.close()
    assert set(rows) == set(data)
    for slug, (branch_slug, last_seen, set_prefs) in rows.items():
        assert (branch_slug, last_seen, set_prefs) == (data[slug]["branch"]["slug"], data[slug]["lastSeen"], data[slug]["prefs"])


# --------------------------------------------------------------------------- only a new profile


def test_a_profile_that_has_a_prefs_js_is_left_exactly_as_it_is(tmp_path):
    profile = tmp_path / "old"
    profile.mkdir()
    (profile / "prefs.js").write_bytes(b'user_pref("a.b", 1);\n')
    (profile / "other.txt").write_bytes(b"x")
    before = {p.name: p.read_bytes() for p in profile.iterdir()}
    assert nimbus_profile.write_nimbus_profile(profile, 5, now=NOW) is False
    assert {p.name: p.read_bytes() for p in profile.iterdir()} == before


def test_a_directory_that_does_not_exist_yet_is_made(tmp_path):
    assert nimbus_profile.write_nimbus_profile(tmp_path / "a" / "b", 3, now=NOW) is True
    assert (tmp_path / "a" / "b" / "prefs.js").is_file()


# --------------------------------------------------------------------------- the seed


def test_the_same_seed_gives_the_same_prefs_js_and_the_same_ids(tmp_path):
    a = _written(tmp_path, seed=42, name="a")
    b = _written(tmp_path, seed=42, name="b", now=datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert (a / "prefs.js").read_bytes() == (b / "prefs.js").read_bytes()
    assert nimbus_profile.store_id(42) == nimbus_profile.store_id(42) and nimbus_profile.profile_id(42) == nimbus_profile.profile_id(42)
    assert sorted(p.name for p in a.iterdir()) == sorted(p.name for p in b.iterdir())


def test_two_seeds_give_ids_that_are_not_related():
    stores = {s: nimbus_profile.store_id(s) for s in range(300)}
    profiles = {s: nimbus_profile.profile_id(s) for s in range(300)}
    assert len(set(stores.values())) == 300 and len(set(profiles.values())) == 300
    # one function of the seed per tag: the store id is not the first group of the profile id, and neighbours do not share a prefix
    assert all(stores[s] != profiles[s].split("-")[0] for s in stores)
    assert sum(stores[s][:2] == stores[s + 1][:2] for s in range(299)) < 10
    assert all(uuid.UUID(p).version == 4 and uuid.UUID(p).variant == uuid.RFC_4122 and p == p.lower() for p in profiles.values())
    assert nimbus_profile.STORE_ID_TAG != nimbus_profile.PROFILE_ID_TAG


def test_a_launch_without_a_seed_still_writes_the_state(tmp_path):
    assert nimbus_profile.write_nimbus_profile(tmp_path / "p", None, now=NOW) is True
    assert re.search(r'"toolkit\.profiles\.storeID", "[0-9a-f]{8}"', (tmp_path / "p" / "prefs.js").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- both launch paths


def test_the_direct_launch_writes_it_before_user_js(tmp_path, monkeypatch):
    import invisible_core._fpforge as _fp
    import invisible_core._geo as _geo
    import invisible_core._proxy as _proxy
    import invisible_core.download as _dl
    import invisible_core.launch as launch
    import invisible_core.prefs as _prefs
    from _exit_support import an_exit
    from invisible_core._geo import SessionGeo
    from invisible_core._locale import decide_session_locale

    calls = []
    monkeypatch.setattr(_dl, "ensure_binary", lambda ver=None: "/fake/firefox")
    monkeypatch.setattr(_geo, "prepare_session_geo", lambda tz, proxy, locale="auto", **kw: SessionGeo(
        "America/New_York", an_exit("198.51.100.4"), locale=decide_session_locale("en-US")))
    monkeypatch.setattr(_fp, "generate_profile", lambda seed, pin=None: object())
    monkeypatch.setattr(_prefs, "translate_profile_to_prefs", lambda fp, **kw: {"a.b": 1})
    monkeypatch.setattr(_proxy, "configure_proxy", lambda proxy, prefs: None)
    monkeypatch.setattr(launch, "write_nimbus_profile", lambda profile, seed: calls.append(("nimbus", str(profile), seed)))
    real_write_user_js = launch.write_user_js
    monkeypatch.setattr(launch, "write_user_js", lambda *a, **k: (calls.append(("user.js",)), real_write_user_js(*a, **k))[1])
    launch.build_launch_plan(777, profile_dir=tmp_path / "p", timezone="auto", locale="auto")
    assert calls == [("nimbus", str(tmp_path / "p"), 777), ("user.js",)]


def test_the_juggler_launch_writes_it_before_user_js(tmp_path, monkeypatch):
    from invisible_core.juggler import instance

    calls = []

    class _Stop(Exception):
        pass

    def stop(*a, **k):
        raise _Stop

    monkeypatch.setattr(instance, "write_nimbus_profile", lambda profile, seed: calls.append(("nimbus", str(profile), seed)))
    monkeypatch.setattr(instance, "write_user_js", lambda *a, **k: calls.append(("user.js",)))
    monkeypatch.setattr(instance.connection, "launch", stop)
    with pytest.raises(_Stop):
        instance.launch("firefox", prefs={instance.SESSION_SEED_PREF: 4242}, profile_dir=str(tmp_path / "p"))
    assert calls == [("nimbus", str(tmp_path / "p"), 4242), ("user.js",)]


def test_a_real_juggler_launch_leaves_no_pref_of_a_rollout_in_the_user_js(tmp_path, monkeypatch, table):
    from invisible_core.juggler import instance

    class _Stop(Exception):
        pass

    def stop(*a, **k):
        raise _Stop

    monkeypatch.setattr(instance.connection, "launch", stop)
    profile = tmp_path / "p"
    with pytest.raises(_Stop):
        instance.launch("firefox", prefs={instance.SESSION_SEED_PREF: 9, "a.b": 1}, profile_dir=str(profile))
    assert (profile / "prefs.js").is_file() and (profile / "ExperimentStoreData.json").is_file()
    names = {p["name"] for r in table["selected"] for p in r["set_prefs"]}
    user_js = (profile / "user.js").read_text(encoding="utf-8")
    assert 'user_pref("a.b", 1);' in user_js and not [n for n in names if n in user_js]
    assert not [n for n in names if n in (profile / "prefs.js").read_text(encoding="utf-8")]
