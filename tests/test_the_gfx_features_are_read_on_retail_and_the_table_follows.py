"""data/machine/win_gfx_devices.json holds, per device, the status official Firefox gives each graphics feature.

It is the blocklist of one release, so a port reads it again: scripts/retail/gfx_features.py measures official
Firefox on a GitHub Windows runner (workflow retail-gfx-features, started by captures/GFX_REQUEST.json) and writes
the table from what it read. What is held here: the table and the request are of the release the branch serves,
the measurement is compared entry by entry, and the table is written only from a measurement of its devices.
"""
from __future__ import annotations

import json

import pytest
import yaml

from _retail_scripts import ROOT, load

pytestmark = pytest.mark.unit

gfx = load("gfx_features")
port_release = load("port_release")

FEATURE_DEFS = """
GFXINFO_FEATURE(ALL, "all")
GFXINFO_FEATURE(OPTIONAL, "optional")
GFXINFO_FEATURE(WEBGPU, "webgpu")
GFXINFO_FEATURE_RETIRED(WEBGL_MSAA, "webgl.msaa")
GFXINFO_FEATURE_ALLOWLIST(HW_DECODED_VIDEO_ZERO_COPY, "hw-video-zero-copy")
GFXINFO_FEATURE_MISMATCHED(GL_NORM16_TEXTURES, GL_NORM16, "gl.norm16-textures")
"""
STATUS_DEFS = """
GFXINFO_FEATURE_STATUS(STATUS_OK)
GFXINFO_FEATURE_STATUS(STATUS_UNKNOWN)
GFXINFO_FEATURE_STATUS(BLOCKED_DEVICE)
"""
DEVICE = {"label": "card", "vendor_id": "0x10de", "device_id": "0x2503", "driver_version": "32.0.16.2101",
          "feature_status": "WEBGPU|1,HW_DECODED_VIDEO_ZERO_COPY|3|FEATURE_FAILURE_X,GL_NORM16_TEXTURES|1"}


def _table():
    return {"_meta": {"source": "official Firefox 159.0 build 1 on Windows 11", "script": None,
                      "no script": "by hand", "features": ["WEBGPU"]},
            "by_renderer": {"R": [dict(DEVICE)]}}


def _defs():
    return gfx.parse_features(FEATURE_DEFS), gfx.parse_statuses(STATUS_DEFS)


def test_the_committed_table_is_of_the_release_the_branch_serves():
    assert gfx.table_version(gfx.load_table()) == port_release.served()


def test_the_committed_request_names_the_release_the_branch_serves():
    committed = json.loads(gfx.REQUEST.read_text(encoding="utf-8"))
    assert committed == {"firefox_version": port_release.served()}


def test_a_rewrite_of_the_table_keeps_its_layout():
    assert gfx.render_table(gfx.load_table()) == gfx.TABLE.read_bytes()


def test_the_request_command_names_the_release_of_the_table_and_the_one_asked():
    assert gfx.request_versions({"firefox_version": "162.0.2"}, _table()) == ["159.0", "162.0.2"]
    assert gfx.request_versions({"firefox_version": "159.0"}, _table()) == ["159.0"]
    for bad in ({"firefox_version": "162.0b1"}, {}, {"firefox_version": "162.0", "extra": 1}, ["162.0"]):
        with pytest.raises(gfx.GfxError):
            gfx.request_versions(bad, _table())


def test_the_features_are_the_live_ones_by_the_name_the_blocklist_knows():
    features, statuses = _defs()
    assert features == [("WEBGPU", "WEBGPU"), ("HW_DECODED_VIDEO_ZERO_COPY", "HW_DECODED_VIDEO_ZERO_COPY"),
                        ("GL_NORM16_TEXTURES", "GL_NORM16")]
    assert statuses == {"STATUS_OK": 1, "STATUS_UNKNOWN": 2, "BLOCKED_DEVICE": 3}
    line = gfx.status_line(features, statuses,
                           [["STATUS_OK", ""], ["BLOCKED_DEVICE", "FEATURE_FAILURE_X"], ["STATUS_OK", ""]])
    assert line == DEVICE["feature_status"]
    with pytest.raises(gfx.GfxError, match="answers"):
        gfx.status_line(features, statuses, [["STATUS_OK", ""]])
    with pytest.raises(gfx.GfxError, match="not a status"):
        gfx.status_line(features, statuses, [["STATUS_OK", ""], ["ERROR", ""], ["STATUS_OK", ""]])


def test_every_status_that_differs_and_every_feature_one_side_lacks_is_a_difference():
    same = [{"label": "card", "feature_status": DEVICE["feature_status"]}]
    assert gfx.compare(_table(), same) == []
    moved = [{"label": "card", "feature_status": "WEBGPU|3,GL_NORM16_TEXTURES|1,NEW_ONE|1"}]
    assert gfx.compare(_table(), moved) == [
        {"label": "card", "feature": "WEBGPU", "table": "1", "retail": "3"},
        {"label": "card", "feature": "HW_DECODED_VIDEO_ZERO_COPY", "table": "3|FEATURE_FAILURE_X", "retail": None},
        {"label": "card", "feature": "NEW_ONE", "table": None, "retail": "1"}]


def test_the_device_is_declared_to_firefox_and_no_other_moz_variable_is():
    env = gfx.launch_env({"PATH": "p", "MOZ_HEADLESS": "1", "moz_log": "x"}, DEVICE)
    assert env == {"PATH": "p", "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1",
                   "MOZ_GFX_SPOOF_WINDOWS_VERSION": "10,0,26100,0", "MOZ_GFX_SPOOF_VENDOR_ID": "0x10de",
                   "MOZ_GFX_SPOOF_DEVICE_ID": "0x2503", "MOZ_GFX_SPOOF_DRIVER_VERSION": "32.0.16.2101"}


def _measured(answer_device=DEVICE):
    features, statuses = _defs()
    build = {"firefox_version": "162.0.2", "build_id": "20261218144139", "installer_sha256": "ab"}

    def ask(names, device):
        assert names == ["WEBGPU", "HW_DECODED_VIDEO_ZERO_COPY", "GL_NORM16"]
        return {"vendor_id": answer_device["vendor_id"], "device_id": answer_device["device_id"],
                "driver_version": answer_device["driver_version"],
                "answers": [["STATUS_UNKNOWN", ""], ["STATUS_OK", ""], ["STATUS_OK", ""]]}

    return gfx.measure(_table(), build, features, statuses, ask)


def test_a_measurement_says_what_differs_from_the_table():
    raw = _measured()
    assert [(d["feature"], d["table"], d["retail"]) for d in raw["differences"]] == [
        ("WEBGPU", "1", "2"), ("HW_DECODED_VIDEO_ZERO_COPY", "3|FEATURE_FAILURE_X", "1")]
    assert gfx.summary(raw)[0] == "WEBGPU: table 1 -> 162.0.2 2 (1: card)"


def test_a_device_the_browser_does_not_report_is_not_measured():
    with pytest.raises(gfx.GfxError, match="device_id"):
        _measured(dict(DEVICE, device_id="0x0000"))


def test_the_table_is_written_from_a_measurement_of_its_devices_and_says_where_from():
    raw = _measured()
    table = gfx.written(_table(), raw)
    assert table["by_renderer"]["R"][0]["feature_status"] == raw["devices"][0]["feature_status"]
    assert table["_meta"]["script"] == "scripts/retail/gfx_features.py" and table["_meta"]["sha256"] == "ab"
    assert "no script" not in table["_meta"] and table["_meta"]["features"] == raw["features"]
    assert gfx.table_version(table) == "162.0.2"
    # a feature the table did not list entered with this release, and writing the same measurement again keeps what it says
    assert table["_meta"]["features_since"] == {name: 162 for name in raw["features"] if name != "WEBGPU"}
    assert gfx.written(table, raw)["_meta"] == table["_meta"]
    assert gfx.compare(table, raw["devices"]) == []
    with pytest.raises(gfx.GfxError, match="devices"):
        gfx.written(_table(), dict(raw, devices=[]))


def test_one_command_writes_the_release_into_the_gfx_request_too(tmp_path):
    for path in (port_release.REQUEST, port_release.GFX):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_bytes(b'{"firefox_version": "159.0"}\n')
    assert port_release.main(["--captures", "162.0.2"], tmp_path) == 0
    assert (tmp_path / port_release.GFX).read_bytes() == b'{"firefox_version": "159.0"}\n'
    assert port_release.main(["--captures", "162.0.2", "--gfx"], tmp_path) == 0
    assert (tmp_path / port_release.GFX).read_bytes() == b'{"firefox_version": "162.0.2"}\n'


def test_the_workflow_runs_on_the_request_and_keeps_what_it_read():
    spec = yaml.safe_load((ROOT / ".github" / "workflows" / "retail-gfx-features.yml").read_text(encoding="utf-8"))
    on = spec.get("on", spec.get(True))  # PyYAML reads the key `on` as a boolean
    paths = ["captures/GFX_REQUEST.json"]
    assert on == {"push": {"branches": ["main"], "paths": paths}, "pull_request": {"paths": paths}}
    measure = spec["jobs"]["measure"]
    assert measure["runs-on"] == "windows-latest" and measure["strategy"]["matrix"] == {
        "version": "${{ fromJSON(needs.request.outputs.versions) }}"}
    runs = " ".join(step.get("run", "") for step in measure["steps"])
    assert "gfx_features.py measure" in runs and "firefox_build.py fetch" in runs
    assert measure["steps"][-1]["if"] == "always()"
