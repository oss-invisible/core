"""The Nimbus rollouts every Windows release user has are generated with what Firefox itself stores for them.

A returning release user's profile holds each rollout as Firefox wrote it: a row of the NimbusEnrollments table of the
shared datastore, with the prefs it set (`setPrefs`: name, branch, feature, variable, and the value the pref had before
the rollout). The generator reads all of it from the Firefox source of the engine's release, pinned exactly as at the tag
(captures/firefox-<version>-source/), and from the extract of the pinned record (captures/nimbus/):

  * the pinned files are the bytes of the tag: their git blob sha1 and their sha256 are recomputed here from the content;
  * a rollout of a feature the manifest of that Firefox lacks is not enrolled by Firefox and is not selected;
  * two selected rollouts of one feature that does not allow co-enrollment make the generator refuse;
  * `setPrefs` are the variables of the rollout that the manifest says set a pref, with the original value of a RELEASE
    build on Windows (the evaluator of the release conditions, which refuses what it cannot decide);
  * the migration prefs, the schema and the pragmas of the datastore are the source's;
  * the two prefs of #651 changed at runtime on retail in the lab run, so their original value is false.

The expected values come from the source files, the extract and the rules, never from what the generator prints.
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import importlib.util
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SEAL = ROOT / "src" / "invisible_core" / "seal.json"
DATA = ROOT / "src" / "invisible_core" / "data" / "retail" / "nimbus_rollouts.json"
EXTRACT = ROOT / "captures" / "nimbus" / "nimbus-desktop-experiments.extract.20261211.json"
LAB = ROOT / "tests" / "data" / "nimbus_lab_run_48741926862_retail_pref_changes.json"
LAB_RUN_ID = "48741926862"
VERSION = json.loads(SEAL.read_text(encoding="utf-8"))["upstream_version"]
SOURCE_DIR = ROOT / "captures" / f"firefox-{VERSION}-source"


def _load_gen():
    scripts = str(ROOT / "scripts" / "retail")
    sys.path.insert(0, scripts)
    try:
        spec = importlib.util.spec_from_file_location("retail_gen_tables_nimbus_firefox", ROOT / "scripts" / "retail" / "gen_tables.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(scripts)
    return module


gen = _load_gen()
rules = gen.nimbus
ff = gen.ff_nimbus
prefs = ff.prefs


def _source(path: str) -> str:
    return gzip.decompress((SOURCE_DIR / f"{path}.gz").read_bytes()).decode("utf-8")


@pytest.fixture(scope="module")
def table():
    return json.loads(DATA.read_bytes())


@pytest.fixture(scope="module")
def manifest():
    return yaml.safe_load(_source("toolkit/components/nimbus/FeatureManifest.yaml"))


@pytest.fixture(scope="module")
def extract():
    return json.loads(EXTRACT.read_bytes())


# --------------------------------------------------------------------------- the pinned source


def test_the_pinned_files_are_the_bytes_of_the_tag_and_both_hashes_are_recomputed_from_the_content():
    paths = ff.SOURCE_PATHS
    assert len(paths) == len(set(paths)) >= 10
    for required in ("toolkit/components/nimbus/FeatureManifest.yaml", "modules/libpref/init/StaticPrefList.yaml",
                     "modules/libpref/init/all.js", "browser/app/profile/firefox.js",
                     "toolkit/profile/ProfilesDatastoreService.sys.mjs", "toolkit/components/nimbus/lib/Migrations.sys.mjs",
                     "toolkit/components/nimbus/lib/Enrollments.sys.mjs", "toolkit/components/nimbus/lib/ExperimentManager.sys.mjs",
                     "toolkit/components/nimbus/lib/ExperimentStore.sys.mjs", "toolkit/components/nimbus/lib/SharedDataMap.sys.mjs"):
        assert required in paths
    tag = f"FIREFOX_{VERSION.replace('.', '_')}_RELEASE"
    for path in paths:
        content = gzip.decompress((SOURCE_DIR / f"{path}.gz").read_bytes())
        meta = json.loads((SOURCE_DIR / f"{path}.meta.json").read_text(encoding="utf-8"))
        assert meta["path"] == path and meta["tag"] == tag and re.fullmatch(r"[0-9a-f]{40}", meta["commit"])
        assert meta["size"] == len(content)
        assert meta["sha256"] == hashlib.sha256(content).hexdigest(), f"{path}: the content is not the sha256 it names"
        assert meta["git_blob_sha1"] == hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest(), (
            f"{path}: the content is not the git blob it names")
        assert b"\r\n" not in content


def test_the_pinned_files_are_of_one_commit_and_the_registry_names_each_gz():
    metas = [json.loads((SOURCE_DIR / f"{p}.meta.json").read_text(encoding="utf-8")) for p in ff.SOURCE_PATHS]
    assert len({m["commit"] for m in metas}) == 1 and len({m["tag"] for m in metas}) == 1
    registry = json.loads((ROOT / "captures" / "pinned.json").read_text(encoding="utf-8"))["entries"]
    entry = next(e for e in registry if e["id"] == "N01")
    named = {s["record"]: s["sha256"] for s in entry["sources"]}
    for path in ff.SOURCE_PATHS:
        rel = f"firefox-{VERSION}-source/{path}.gz"
        assert named[rel] == hashlib.sha256((ROOT / "captures" / rel).read_bytes()).hexdigest()
    assert set(named) == {f"nimbus/{EXTRACT.name}"} | {f"firefox-{VERSION}-source/{p}.gz" for p in ff.SOURCE_PATHS}


def test_a_pinned_file_that_was_changed_is_refused(tmp_path, monkeypatch):
    pin = gen.pinned_source
    shutil_dir = tmp_path / f"firefox-{VERSION}-source" / "x"
    shutil_dir.mkdir(parents=True)
    content = b"hello\n"
    (shutil_dir / "f.gz").write_bytes(gzip.compress(content))
    meta = {"path": "x/f", "size": len(content), "sha256": hashlib.sha256(content).hexdigest(),
            "git_blob_sha1": pin.blob_sha1(content)}
    (shutil_dir / "f.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    monkeypatch.setattr(pin, "CAPTURES", tmp_path)
    assert pin.read_pinned(VERSION, "x/f") == content
    (shutil_dir / "f.gz").write_bytes(gzip.compress(b"hellO\n"))
    with pytest.raises(SystemExit):
        pin.read_pinned(VERSION, "x/f")


# --------------------------------------------------------------------------- selection by the manifest


def test_a_rollout_of_a_feature_the_manifest_lacks_is_not_selected(table, manifest):
    selected = {r["slug"] for r in table["selected"]}
    reasons = {e["slug"]: e["reason"] for e in table["excluded"]}
    absent = {slug: why.rsplit(": ", 1)[1] for slug, why in reasons.items() if why.startswith("feature not in Firefox ")}
    assert absent, "the record has a rollout of a feature this Firefox does not have"
    for slug, feature in absent.items():
        assert feature not in manifest and slug not in selected, f"{slug} sets {feature}, which Firefox {VERSION} does not have"
    for slug, why in [("enable-nimbus-unenrollment-synchronization", "nimbusStore"), ("visual-card-updates", "newtabRefinedCardsLayout")]:
        assert absent[slug] == why and slug not in selected
        assert reasons[slug] == f"feature not in Firefox {VERSION}: {why}"
    for r in table["selected"]:  # and every feature a selected rollout sets is in the manifest
        assert all(f in manifest for f in r["feature_ids"]), r["slug"]


def test_the_same_rollout_is_selected_when_the_manifest_has_its_feature(manifest):
    """The manifest alone decides: the features of the two rollouts of the record that Firefox lacks, once the manifest has them."""
    assert "nimbusStore" not in manifest and "newtabRefinedCardsLayout" not in manifest
    for feature in ("nimbusStore", "newtabRefinedCardsLayout"):
        recipe = _recipe("a", feature)
        kept, _ = rules.select([recipe], VERSION, dict(manifest, **{feature: {"variables": {}}}))
        without, excluded = rules.select([recipe], VERSION, manifest)
        assert [r["slug"] for r in kept] == ["a"]
        assert without == [] and excluded == [{"slug": "a", "reason": f"feature not in Firefox {VERSION}: {feature}"}]


def _recipe(slug, feature="someFeature", **changes):
    recipe = {"slug": slug, "isRollout": True, "appName": "firefox_desktop", "channel": "",
              "bucketConfig": {"count": 10000, "total": 10000}, "isEnrollmentPaused": False, "isFirefoxLabsOptIn": False,
              "endDate": None, "enrollmentEndDate": None, "locales": None, "featureIds": [feature],
              "branches": [{"slug": "b", "ratio": 1, "features": [{"featureId": feature, "value": {"on": True}}]}],
              "targeting": "true"}
    recipe.update(changes)
    return recipe


def test_a_feature_missing_from_the_manifest_is_a_reason_in_the_synthetic_case():
    selected, excluded = rules.select([_recipe("a", "noSuchFeature")], VERSION, {"someFeature": {}})
    assert selected == [] and excluded == [{"slug": "a", "reason": f"feature not in Firefox {VERSION}: noSuchFeature"}]
    selected, _ = rules.select([_recipe("a")], VERSION, {"someFeature": {}})
    assert [r["slug"] for r in selected] == ["a"]


def test_two_rollouts_of_a_feature_that_does_not_allow_coenrollment_make_the_generator_refuse():
    both = [_recipe("a"), _recipe("b")]
    with pytest.raises(rules.CoenrollmentRefused) as err:
        rules.select(both, VERSION, {"someFeature": {}})
    assert "someFeature" in str(err.value) and "a, b" in str(err.value)
    with pytest.raises(rules.CoenrollmentRefused):
        rules.select(both, VERSION, {"someFeature": {"allowCoenrollment": False}})
    selected, _ = rules.select(both, VERSION, {"someFeature": {"allowCoenrollment": True}})
    assert [r["slug"] for r in selected] == ["a", "b"]
    # one of them excluded for another reason: nothing to refuse
    selected, _ = rules.select([_recipe("a"), _recipe("b", isEnrollmentPaused=True)], VERSION, {"someFeature": {}})
    assert [r["slug"] for r in selected] == ["a"]


def test_every_feature_two_selected_rollouts_share_allows_coenrollment(table, manifest):
    assert table["feature_overlaps"], "the record has features shared by selected rollouts"
    for feature in table["feature_overlaps"]:
        assert manifest[feature].get("allowCoenrollment") is True, feature


# --------------------------------------------------------------------------- setPrefs


def _expected_set_prefs(rollout, manifest):
    """The variables of a rollout that set a pref, by the manifest's own text (name and branch), in the rollout's order."""
    out = []
    for feature in rollout["branch"]["features"]:
        variables = manifest[feature["featureId"]].get("variables") or {}
        for variable in feature["value"]:
            set_pref = (variables.get(variable) or {}).get("setPref")
            if set_pref:
                out.append((set_pref["pref"], set_pref["branch"], feature["featureId"], variable))
    return out


def test_set_prefs_are_the_variables_that_set_a_pref_in_the_order_firefox_stores_them(table, manifest):
    seen = 0
    for rollout in table["selected"]:
        got = [(p["name"], p["branch"], p["featureId"], p["variable"]) for p in rollout["set_prefs"]]
        assert got == _expected_set_prefs(rollout, manifest), rollout["slug"]
        for entry in rollout["set_prefs"]:
            assert list(entry) == ["name", "branch", "featureId", "variable", "originalValue"]
            seen += 1
            if entry["branch"] == "user":
                assert entry["originalValue"] is None, "a new profile has no user value: PrefUtils.getPrefStrict gives null"
            else:
                assert entry["branch"] == "default" and isinstance(entry["originalValue"], bool), entry
    assert seen >= 4


def test_a_rollout_that_sets_no_pref_stores_the_empty_list(table):
    assert table["stores"]["set_prefs_when_a_rollout_sets_none"] == []
    empty = [r for r in table["selected"] if not r["set_prefs"]]
    assert empty and all(r["set_prefs"] == [] for r in empty)


def test_the_two_prefs_of_the_issue_are_default_branch_true_with_original_value_false(table):
    by_pref = {p["name"]: (r, p) for r in table["selected"] for p in r["set_prefs"]}
    for name, variable in (("network.http.happy_eyeballs_enabled", "happyEyeballsEnabled"),
                           ("network.http.dictionaries.enable", "enableDictionaries")):
        rollout, entry = by_pref[name]
        assert entry["branch"] == "default" and entry["originalValue"] is False and entry["variable"] == variable
        value = next(f["value"] for f in rollout["branch"]["features"] if f["featureId"] == entry["featureId"])
        assert value[variable] is True


def test_no_two_selected_rollouts_set_one_pref(table):
    names = [p["name"] for r in table["selected"] for p in r["set_prefs"]]
    assert len(names) == len(set(names))


# --------------------------------------------------------------------------- the release conditions of a pref's default


def _static(*entries):
    return "\n".join(entries) + "\n"


def _default(name, static="", all_js="", firefox_js=""):
    return prefs.default_value(name, static, all_js, firefox_js)


def test_the_nightly_macros_are_false_and_the_not_nightly_macros_true_on_release():
    entry = "- name: a.b\n  type: RelaxedAtomicBool\n  value: %s\n  mirror: always\n"
    assert _default("a.b", entry % "@IS_NIGHTLY_BUILD@") is False
    assert _default("a.b", entry % "@IS_NOT_NIGHTLY_BUILD@") is True
    assert _default("a.b", entry % "@IS_EARLY_BETA_OR_EARLIER@") is False
    assert _default("a.b", entry % "@IS_NOT_RELEASE_OR_BETA@") is False
    assert _default("a.b", entry % "@IS_XP_WIN@") is True
    assert _default("a.b", entry % "@IS_NOT_XP_MACOSX@") is True
    assert _default("a.b", entry % "true") is True


def test_blocks_select_the_windows_release_definition():
    text = _static("#ifdef XP_MACOSX", "- name: a.b", "  type: bool", "  value: true", "#elif defined(XP_WIN)",
                   "- name: a.b", "  type: bool", "  value: false", "#else", "- name: a.b", "  type: bool", "  value: true",
                   "#endif")
    assert _default("a.b", text) is False
    text = _static("- name: a.n", "  type: uint32_t", "#ifdef NIGHTLY_BUILD", "  value: 1", "#else", "  value: 7", "#endif")
    assert _default("a.n", text) == 7
    text = _static("#if defined(XP_WIN) && !defined(NIGHTLY_BUILD)", "- name: a.s", "  type: String", '  value: "x"', "#endif")
    assert _default("a.s", text) == "x"


def test_a_js_pref_line_is_read_with_its_conditions():
    js = 'pref("a.b", 1);\n#ifdef XP_WIN\npref("a.c", true);\n#else\npref("a.c", false);\n#endif\n// pref("a.d", 3);\n'
    assert _default("a.b", all_js=js) == 1
    assert _default("a.c", firefox_js=js) is True
    assert _default("a.c", all_js=js) is True
    with pytest.raises(prefs.Undecidable):
        _default("a.d", all_js=js)  # in a comment: no active definition


def test_a_pref_with_two_definitions_has_the_value_of_the_one_Firefox_reads_last():
    """modules/libpref/Preferences.cpp:6062-6064 (InitInitialObjects): the static prefs are set first "so that the
    latter will override the former", then greprefs.js (all.js), then defaults/preferences (firefox.js)."""
    entry = "- name: a.b\n  type: bool\n  value: true\n"
    assert _default("a.b", entry, 'pref("a.b", false);\n') is False                       # all.js over the static list
    assert _default("a.b", entry, 'pref("a.b", false);\n', 'pref("a.b", true);\n') is True   # firefox.js over all.js
    assert _default("a.b", entry, 'pref("a.b", false);\npref("a.b", 7);\n') == 7           # in a file, the later line


def test_a_slash_star_inside_a_string_does_not_open_a_comment():
    """all.js:3159 has a URL pattern `https://*` in a string: it is not the start of a block comment, so the prefs after it
    are decided (and a `/*` outside a string still is one)."""
    js = 'pref("a.url", "https://*.example/");\npref("a.b", 1);\n'
    assert _default("a.b", all_js=js) == 1
    with pytest.raises(prefs.Undecidable):
        _default("a.b", all_js='/* open\npref("a.b", 1);\n*/\n')


def test_the_build_of_the_retail_release_has_the_health_report_and_data_reporting():
    """browser/moz.configure:6 and toolkit/moz.configure:3544-3557: MOZ_SERVICES_HEALTHREPORT and MOZ_DATA_REPORTING are
    defined in an official browser build, so the `#ifdef` around datareporting.healthreport.uploadEnabled (all.js:3751-3759) is on."""
    js = '#ifdef MOZ_SERVICES_HEALTHREPORT\npref("a.b", true);\n#endif\n#ifdef MOZ_DATA_REPORTING\npref("a.c", true);\n#endif\n'
    assert _default("a.b", all_js=js) is True and _default("a.c", all_js=js) is True


def test_what_cannot_be_decided_is_an_error_and_never_a_guess():
    entry = "- name: a.b\n  type: bool\n  value: true\n"
    with pytest.raises(prefs.Undecidable):
        _default("a.missing", entry)                       # no definition
    with pytest.raises(prefs.Undecidable):
        _default("a.b", "#ifdef MOZ_SOME_FLAG\n" + entry + "#endif\n")   # a flag the build is not known to have
    with pytest.raises(prefs.Undecidable):
        _default("a.b", "- name: a.b\n  type: bool\n  value: @IS_SOMETHING_UNKNOWN@\n")
    with pytest.raises(prefs.Undecidable):
        _default("a.b", "- name: a.b\n  type: bool\n  value: 1 << 2\n")
    with pytest.raises(prefs.Undecidable):
        _default("a.b", "- name: a.b\n  type: bool\n  value: 3\n")      # a number for a boolean
    with pytest.raises(prefs.Undecidable):
        _default("a.b", "- name: a.b\n  type: float\n  value: 1\n")


def test_only_the_conditions_around_the_pref_are_evaluated():
    text = _static("#ifdef SOME_FLAG_NOBODY_KNOWS", "- name: x.y", "  type: bool", "  value: true", "#endif",
                   "- name: a.b", "  type: bool", "  value: false")
    assert _default("a.b", text) is False


def test_the_original_value_of_every_default_branch_pref_is_what_the_source_gives(table):
    static = _source(ff.STATIC_PREFS)
    for rollout in table["selected"]:
        for entry in rollout["set_prefs"]:
            if entry["branch"] == "default":
                m = re.search(r"- name: %s\n  type: \w+\n  value: (@\w+@|true|false)\n" % re.escape(entry["name"]), static)
                assert m, entry["name"]
                want = {"@IS_NIGHTLY_BUILD@": False, "@IS_NOT_NIGHTLY_BUILD@": True, "true": True, "false": False}[m.group(1)]
                assert entry["originalValue"] is want


# --------------------------------------------------------------------------- migrations


def test_the_migration_prefs_are_the_index_of_the_last_migration_of_each_phase(table):
    text = _source(ff.MIGRATIONS)
    section = text[text.index("MIGRATIONS: {"):]
    counts = {}
    for key, value in re.findall(r'^  ([A-Z_]+): "([a-z-]+)",$', text[:text.index("export const LEGACY")], re.M):
        body = re.search(r"\[Phase\.%s\]: \[\n(.*?)\n    \],\n" % key, section, re.S).group(1)
        counts[f"nimbus.migrations.{value}"] = len(re.findall(r"^      migration\(", body, re.M)) - 1
    assert counts and table["migrations"] == dict(sorted(counts.items()))
    assert table["migrations"] == {"nimbus.migrations.after-remote-settings-update": 0,
                                   "nimbus.migrations.after-store-initialized": 6,
                                   "nimbus.migrations.init-started": 2}


# --------------------------------------------------------------------------- the schema


def _build_datastore(schema):
    conn = sqlite3.connect(":memory:", isolation_level=None)
    for step in schema["steps"]:
        conn.execute("BEGIN")
        for statement in step["statements"]:
            conn.execute(statement)
        conn.execute("COMMIT")
        conn.execute(f"PRAGMA user_version = {int(step['user_version'])}")
    return conn


def test_the_datastore_schema_builds_with_the_user_version_and_the_tables_the_source_lists(table):
    schema = table["schema"]
    text = _source(ff.DATASTORE)
    assert schema["user_version"] == int(re.search(r"currentVersion == (\d+)\) \{\s*return;", text).group(1)) == 7
    assert schema["pragmas"] == ["PRAGMA journal_mode = WAL", "PRAGMA wal_autocheckpoint = 16"]
    conn = _build_datastore(schema)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == schema["user_version"]
    listed = re.findall(r'CREATE TABLE IF NOT EXISTS "(\w+)"', text)
    assert listed == ["Profiles", "SharedPrefs", "NimbusEnrollments", "Heartbeats", "MessagingSystemMessageImpressions",
                      "MessagingSystemMessageBlocklist", "NimbusSyncTimestamps"]
    assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid")] == listed
    block = re.search(r'CREATE TABLE IF NOT EXISTS "NimbusEnrollments" \((.*?)\n\s*\);', text, re.S).group(1)
    columns = [m.group(1) for m in re.finditer(r"^\s+(\w+)\s+(?:INTEGER|TEXT|JSONB|BOOLEAN)\b", block, re.M)]
    assert [r[1] for r in conn.execute('PRAGMA table_info("NimbusEnrollments")')] == columns == [
        "id", "profileId", "slug", "branchSlug", "recipe", "active", "unenrollReason", "lastSeen", "setPrefs", "prefFlips", "source"]
    # the insert Firefox writes names the columns after the id, in this order
    assert table["stores"]["insert_columns"] == columns[1:]


def test_the_store_shapes_are_the_ones_the_source_builds(table):
    shapes = table["stores"]
    assert shapes["source"] == "rs-loader"
    assert shapes["enrollment_keys"] == ["slug", "source", "userFacingName", "userFacingDescription", "lastSeen", "featureIds",
                                         "isRollout", "active", "branch", "localizations"]
    assert shapes["enrollment_labs_keys"] == ["isFirefoxLabsOptIn", "firefoxLabsTitle", "firefoxLabsDescription",
                                              "firefoxLabsDescriptionLinks", "firefoxLabsGroup", "requiresRestart"]
    assert shapes["recipe_defaults"] == {"isRollout": False, "localizations": None}


# --------------------------------------------------------------------------- what the retail lab run shows


def test_the_retail_lines_are_copied_with_the_sha256_of_the_gz_they_came_from():
    lab = json.loads(LAB.read_text(encoding="utf-8"))
    assert lab["run_id"] == LAB_RUN_ID and LAB_RUN_ID in lab["excerpt_folder"]
    for pref, lines in lab["prefs"].items():
        assert lines, pref
        for line in lines:
            assert line["file"].rsplit("/", 1)[-1].startswith("mozlog-retail-"), "only the retail arm is copied"
            assert re.fullmatch(r"[0-9a-f]{64}", line["source_gz_sha256"])
            assert line["excerpt_line"] == f"{line['file']}:{line['line']}: {line['text']}"
            assert f"nsHttpHandler::PrefsChanged [pref={pref}]" in line["text"]


def test_each_default_branch_pref_of_the_rollouts_changed_at_runtime_on_retail_so_its_original_value_is_false(table):
    """Firefox tells a pref observer only when the value CHANGES: a boolean that changed to the rollout's `true` was false.
    The retail arm of the lab run shows the observer of the HTTP handler told about both prefs, in its main process too."""
    lab = json.loads(LAB.read_text(encoding="utf-8"))
    default_prefs = {p["name"]: p for r in table["selected"] for p in r["set_prefs"] if p["branch"] == "default"}
    assert set(lab["prefs"]) == set(default_prefs), "the lab shows exactly the default-branch prefs the rollouts set"
    for name, entry in default_prefs.items():
        lines = lab["prefs"][name]
        assert any("[Parent " in l["text"] for l in lines), f"{name}: the main process of retail was not told"
        assert entry["originalValue"] is False
    assert copy.deepcopy(lab["run_id"]) == LAB_RUN_ID
