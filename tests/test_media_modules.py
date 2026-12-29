"""A new profile starts with the media modules the browser archive ships (OpenH264 and Widevine).

A retail a user has had for a while holds them in its profile; a new profile has neither until Firefox has downloaded them, so the H.264
codecs and the EME access a first page reads are not the retail's. The archive carries them in `media-modules/`, beside the binary, and the
writer of the profile copies them in and writes into `prefs.js` what Firefox needs to know them as installed.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path

import pytest

from invisible_core.launch import write_user_js

BUILD_ID = "20261229101010"
DATE = "2026-12-29"
EPOCH = int(datetime(2026, 12, 29, tzinfo=timezone.utc).timestamp())
ABI = "x86_64-msvc-x64"
OPENH264, WIDEVINE = "gmp-gmpopenh264", "gmp-widevinecdm"
MODULES = {
    OPENH264: {"version": "2.7.0", "sha512": "a" * 128, "files": {"gmpopenh264.info": b"Name: h264\n", "gmpopenh264.dll": b"MZ\x00h264"}},
    WIDEVINE: {"version": "4.10.3112.0", "sha512": "b" * 128,
               "files": {"manifest.json": b"{}\n", "widevinecdm.dll": b"MZ\x00cdm", "widevinecdm.dll.sig": b"\x00sig"}},
}


def _engine(tmp_path, *, modules=True):
    """A browser tree as the package leaves it: the executable, its ini files and, beside them, `media-modules/`."""
    folder = tmp_path / "engine"
    folder.mkdir()
    (folder / "application.ini").write_text("[App]\nName=Firefox\nVersion=162.0.2\nBuildID=%s\n" % BUILD_ID, encoding="utf-8")
    (folder / "platform.ini").write_text("[Build]\nBuildID=%s\nMilestone=162.0.2\n" % BUILD_ID, encoding="utf-8")
    exe = folder / "firefox.exe"
    exe.write_bytes(b"")
    if modules:
        root = folder / "media-modules"
        said = {}
        for name, of in MODULES.items():
            (root / name / of["version"]).mkdir(parents=True)
            for file, data in of["files"].items():
                (root / name / of["version"] / file).write_bytes(data)
            said[name] = {"version": of["version"], "sha512": of["sha512"]}
        (root / "modules.json").write_text(json.dumps({"abi": ABI, "date": DATE, "modules": said}), encoding="utf-8")
    return exe


def _prefs_of(path):
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        name, value = line[len("user_pref("):-len(");")].split(", ", 1)
        out[json.loads(name)] = json.loads(value)
    return out


def _expected(*names):
    prefs = {"media.gmp-manager.lastCheck": EPOCH, "media.gmp-manager.buildID": BUILD_ID, "media.gmp.storage.version.observed": 1}
    for name in names:
        prefs.update({
            "media.%s.version" % name: MODULES[name]["version"],
            "media.%s.hashValue" % name: MODULES[name]["sha512"],
            "media.%s.abi" % name: ABI,
            "media.%s.lastUpdate" % name: EPOCH,
        })
    return prefs


def _copied(profile):
    """{relative path: bytes} of the module folders of a profile."""
    return {p.relative_to(profile).as_posix(): p.read_bytes() for name in MODULES for p in (profile / name).rglob("*") if p.is_file()}


def _files(*names):
    return {"%s/%s/%s" % (name, MODULES[name]["version"], file): data for name in names for file, data in MODULES[name]["files"].items()}


def test_a_new_profile_gets_the_modules_and_the_prefs_that_say_they_are_installed(tmp_path):
    profile = tmp_path / "profile"
    out = write_user_js(profile, {"some.pref": True}, engine=_engine(tmp_path))
    assert _copied(profile) == _files(OPENH264, WIDEVINE)
    assert _prefs_of(profile / "prefs.js") == _expected(OPENH264, WIDEVINE)
    # In prefs.js alone: user.js is read at every start and would set the date of the check back at each one.
    assert [name for name in _prefs_of(out) if name.startswith("media.gmp")] == []
    if os.name != "nt":   # the mode Firefox gives the files it extracts
        assert {stat.S_IMODE((profile / rel).stat().st_mode) for rel in _files(OPENH264, WIDEVINE)} == {0o700}


def test_an_engine_without_modules_gets_no_prefs_js(tmp_path):
    profile = tmp_path / "profile"
    write_user_js(profile, {}, engine=_engine(tmp_path, modules=False))
    assert sorted(p.name for p in profile.iterdir()) == ["user.js"]


def test_a_launch_that_names_no_engine_places_nothing(tmp_path):
    profile = tmp_path / "profile"
    write_user_js(profile, {})
    assert sorted(p.name for p in profile.iterdir()) == ["user.js"]


def test_a_profile_that_has_been_used_is_left_alone(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "prefs.js").write_bytes(b'user_pref("media.gmp-manager.lastCheck", 1);\n')
    write_user_js(profile, {}, engine=_engine(tmp_path))
    assert (profile / "prefs.js").read_bytes() == b'user_pref("media.gmp-manager.lastCheck", 1);\n'
    assert sorted(p.name for p in profile.iterdir()) == ["prefs.js", "user.js"]


@pytest.mark.parametrize("off, left", [
    ({"media.%s.enabled" % WIDEVINE: False}, [OPENH264]),
    ({"media.%s.visible" % WIDEVINE: False}, [OPENH264]),
    ({"media.eme.enabled": False}, [OPENH264]),
    ({"media.%s.enabled" % OPENH264: False}, [WIDEVINE]),
    ({"media.gmp-provider.enabled": False}, []),
    ({"media.%s.enabled" % OPENH264: False, "media.eme.enabled": False}, []),
], ids=["widevine-off", "widevine-hidden", "eme-off", "openh264-off", "provider-off", "both-off"])
def test_a_module_the_caller_turned_off_is_not_placed(tmp_path, off, left):
    profile = tmp_path / "profile"
    write_user_js(profile, off, engine=_engine(tmp_path))
    assert _copied(profile) == _files(*left)
    if left:
        assert _prefs_of(profile / "prefs.js") == _expected(*left)
    else:
        assert not (profile / "prefs.js").exists()


def test_a_copy_that_stops_half_way_leaves_no_pref_and_the_next_launch_completes_it(tmp_path, monkeypatch):
    profile, engine, real, copied = tmp_path / "profile", _engine(tmp_path), shutil.copyfile, []

    def full_disk(source, target, **kwargs):
        if len(copied) == 2:
            raise OSError(28, "No space left on device")
        copied.append(Path(target))
        return real(source, target, **kwargs)

    monkeypatch.setattr(shutil, "copyfile", full_disk)
    with pytest.raises(OSError):
        write_user_js(profile, {}, engine=engine)
    assert len(copied) == 2 and not (profile / "prefs.js").exists()
    monkeypatch.setattr(shutil, "copyfile", real)
    write_user_js(profile, {}, engine=engine)
    assert _copied(profile) == _files(OPENH264, WIDEVINE)
    assert _prefs_of(profile / "prefs.js") == _expected(OPENH264, WIDEVINE)
