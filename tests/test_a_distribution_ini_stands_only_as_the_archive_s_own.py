"""A distribution.ini in the install folder stands only when it is the official archive's own, and a policy never does.

The official Linux archive of Firefox ships `distribution/distribution.ini`; the Windows installer ships none. The one
guard of every capture launcher, `install_problems` of scripts/retail/run_retail_capture.py (the plain launch, the
window-geometry launch and the WebGL caps launch all call it), refuses `distribution/policies.json` always, and accepts
the ini only when BOTH hold:

  * its bytes are those of the member of the verified archive, whose sha256 and text scripts/retail/firefox_build.py
    recorded in build.json (`distribution_ini`): a missing record, or other bytes, is a refusal;
  * its INI has no [Preferences] and no [LocalizablePreferences] section, in any case: those set preferences. This is
    checked even when the sha256 matches.

The Windows path (no ini in the folder) is as before. The guard is reached through each launcher's own entry point, so a
launcher that went back to its own copy of the list would show here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from _retail_scripts import load, load_window_geometry

pytestmark = pytest.mark.unit

launcher = load("run_retail_capture")
caps = load("run_webgl_caps")
measure = load_window_geometry("measure")

PLAIN_INI = b"[Global]\nid=mozilla-linux\nversion=1.0\nabout=Mozilla Firefox for Linux\n"
EXE = "firefox"
REFUSED = "not the archive's member"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_install(tmp_path: Path, ini: bytes | None = PLAIN_INI, recorded: bytes | None = PLAIN_INI, record: bool = True) -> Path:
    """WORK/extracted/firefox with an ini of `ini`, and WORK/build.json recording `recorded` as the archive's member."""
    work = tmp_path / "work"
    install = work / "extracted" / "firefox"
    (install / "distribution").mkdir(parents=True)
    (install / EXE).write_bytes(b"\x7fELF")
    if ini is not None:
        (install / "distribution" / "distribution.ini").write_bytes(ini)
    member = None
    if record and recorded is not None:
        member = {"member": "firefox/distribution/distribution.ini", "sha256": sha(recorded), "text": recorded.decode()}
    info = {"platform": "linux-x86_64", "archive_url": "https://archive.mozilla.org/x", "archive_sha256": "0" * 64,
            "distribution_ini": member}
    (work / "build.json").write_text(json.dumps(info), encoding="utf-8")
    return install


def geometry_launch(tmp_path: Path, install: Path) -> None:
    profile = tmp_path / "geometry-profile"
    profile.mkdir(exist_ok=True)
    (profile / "user.js").write_text(measure.user_js({"marionette.port": 5}), encoding="utf-8")
    measure.assert_launch([str(install / EXE), "-no-remote", "-profile", str(profile), "-marionette", "http://127.0.0.1:1/"],
                          profile, install, {"MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"}, {"marionette.port": 5})


def test_a_plain_ini_that_is_the_recorded_archive_member_is_accepted(tmp_path):
    assert launcher.install_problems(make_install(tmp_path)) == []


def test_the_plain_launch_the_caps_launch_and_the_geometry_launch_all_accept_it(tmp_path):
    install = make_install(tmp_path)
    profile = tmp_path / "profile"
    profile.mkdir()
    command = launcher.launch_command(install / EXE, profile, 4321, "1")
    launcher.assert_plain_launch(command, profile, install, {}, 4321, "1")
    caps.assert_launch("plain", command, profile, install, {}, {}, 4321)
    geometry_launch(tmp_path, install)


def test_an_ini_whose_bytes_differ_from_the_record_is_refused(tmp_path):
    install = make_install(tmp_path, ini=PLAIN_INI + b"extra=1\n")
    problems = launcher.install_problems(install)
    assert len(problems) == 1 and REFUSED in problems[0] and sha(PLAIN_INI) in problems[0]


@pytest.mark.parametrize("how", ["no_build_json", "no_key", "null_record", "no_sha"])
def test_an_ini_without_a_record_of_the_archive_member_is_refused(tmp_path, how):
    install = make_install(tmp_path)
    build = install.parent.parent / "build.json"
    if how == "no_build_json":
        build.unlink()
    elif how == "no_key":
        build.write_text("{}", encoding="utf-8")
    elif how == "null_record":
        build.write_text(json.dumps({"distribution_ini": None}), encoding="utf-8")
    else:
        build.write_text(json.dumps({"distribution_ini": {"text": PLAIN_INI.decode()}}), encoding="utf-8")
    problems = launcher.install_problems(install)
    assert len(problems) == 1 and "records no distribution/distribution.ini of the official archive" in problems[0]


@pytest.mark.parametrize("section", ["Preferences", "LocalizablePreferences", "preferences", "LOCALIZABLEPREFERENCES"])
def test_an_ini_with_a_preference_section_is_refused_even_when_its_sha_matches_the_record(tmp_path, section):
    ini = PLAIN_INI + f"\n[{section}]\nbrowser.startup.homepage=\"x\"\n".encode()
    install = make_install(tmp_path, ini=ini, recorded=ini)
    problems = launcher.install_problems(install)
    assert len(problems) == 1 and "preference section" in problems[0] and section in problems[0]


def test_an_ini_that_cannot_be_read_as_an_ini_is_refused(tmp_path):
    ini = b"[Global\nid=x\n"
    assert any("not an INI file" in p for p in launcher.install_problems(make_install(tmp_path, ini=ini, recorded=ini)))


def test_a_policy_is_refused_even_with_a_matching_ini_record_and_without_an_ini(tmp_path):
    install = make_install(tmp_path)
    (install / "distribution" / "policies.json").write_text("{}", encoding="utf-8")
    assert launcher.install_problems(install) == ["the install folder has distribution/policies.json"]
    bare = make_install(tmp_path / "bare", ini=None)
    (bare / "distribution" / "policies.json").write_text("{}", encoding="utf-8")
    assert launcher.install_problems(bare) == ["the install folder has distribution/policies.json"]


def test_a_folder_without_a_distribution_ini_is_as_before(tmp_path):
    """The Windows installer ships none: no record is needed and none is read."""
    install = make_install(tmp_path, ini=None, record=False)
    (install.parent.parent / "build.json").unlink()
    assert launcher.install_problems(install) == []


def test_each_launcher_refuses_a_changed_ini_and_a_policy_through_its_own_entry_point(tmp_path):
    install = make_install(tmp_path, ini=PLAIN_INI + b"x=1\n")
    profile = tmp_path / "profile"
    profile.mkdir()
    command = launcher.launch_command(install / EXE, profile, 4321, "1")
    with pytest.raises(launcher.LaunchError, match=REFUSED):
        launcher.assert_plain_launch(command, profile, install, {}, 4321, "1")
    with pytest.raises(caps.CapsError, match=REFUSED):
        caps.assert_launch("plain", command, profile, install, {}, {}, 4321)
    with pytest.raises(measure.MeasureError, match=REFUSED):
        geometry_launch(tmp_path, install)
    policy = make_install(tmp_path / "p")
    (policy / "distribution" / "policies.json").write_text("{}", encoding="utf-8")
    with pytest.raises(caps.CapsError, match="distribution/policies.json"):
        caps.assert_launch("plain", command, profile, policy, {}, {}, 4321)


def test_the_recorded_text_of_the_archive_member_is_the_text_the_sha_is_of(tmp_path):
    """build.json carries the member's full text: the sha256 is of those bytes, so the record can be read without the archive."""
    record = json.loads((make_install(tmp_path).parent.parent / "build.json").read_text(encoding="utf-8"))["distribution_ini"]
    assert sha(record["text"].encode("utf-8")) == record["sha256"]
