"""A directory the core leaves on the disk is readable by the user it was made for, from every terminal (F511).

Since CPython 3.12.4 (CVE-2024-4030) `os.mkdir(mode=0o700)` and `tempfile.mkdtemp` write on Windows a protected DACL of SYSTEM, Administrators and
OWNER RIGHTS. From an administrator terminal the owner is the Administrators group, so the same user, not elevated, cannot even read what was made:
the key made once from there, an engine downloaded from there. So on Windows a directory that stays takes its parent's permissions, and on POSIX it
is 0700. What an earlier core left closed stays closed: the core downloads beside it (the engine's own cases are in `test_seal_download.py`).
"""
from __future__ import annotations

import ast
import os
import re
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import platformdirs
import pytest

from invisible_core import _cached_asset, _geoip_db, tracking
from invisible_core.constants import GEOIP_MMDB_NAME

SOURCES = Path(tracking.__file__).parent

#: Taken before any fixture: the suite gives a launch without the variable the key folder of the tests in place of the person's (`conftest.py`).
THE_PERSON_S_FOLDER = tracking.directory

#: Where `tempfile.mkdtemp` may stay: directories that end with the process that made them, test tooling, and the helper's own POSIX side.
ENDS_WITH_ITS_PROCESS = {"_owned_dirs.py", "_security_state_generate.py", "testing/__init__.py", "_user_dirs.py"}


def takes_its_parents_permissions(path, scratch: Path) -> None:
    """Asserts that the DACL of the directory `path` is not protected and holds inherited entries alone (Windows)."""
    saved = scratch / "dacl.sddl"
    subprocess.run(["icacls", str(path), "/save", str(saved)], check=True, capture_output=True)
    sddl = saved.read_text(encoding="utf-16-le").splitlines()[1]
    flags, aces = re.fullmatch(r"D:([A-Z]*)((?:\([^)]*\))+)(?:S:.*)?", sddl).groups()
    assert "P" not in flags, "protected DACL: %s" % sddl
    assert all("ID" in ace.split(";")[1] for ace in aces[1:-1].split(")(")), "an entry of its own: %s" % sddl


def _key_folder(tmp_path, monkeypatch):
    folder = tmp_path / "tracking"
    tracking.save_key(str(folder), SimpleNamespace(text="a key"))
    return folder


def _usual_tracking_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(platformdirs, "user_data_dir", lambda *args, **kwargs: str(tmp_path / "data"))
    return THE_PERSON_S_FOLDER({})


def _installation_folder(tmp_path, monkeypatch):
    folder = tmp_path / "tracking"
    tracking._ensure_install(str(folder))
    return folder


def _staging_of_a_kept_download(tmp_path, monkeypatch):
    return _cached_asset.new_staging(tmp_path / "kept" / "root", "staged-")    # what becomes a geoip or a security-state version


@pytest.mark.integration
@pytest.mark.parametrize("made", [_key_folder, _usual_tracking_folder, _installation_folder, _staging_of_a_kept_download])
def test_a_directory_that_stays_is_this_user_s_and_never_closed_to_them(tmp_path, monkeypatch, made):
    path = made(tmp_path, monkeypatch)

    if os.name == "nt":
        takes_its_parents_permissions(path, tmp_path)
    else:
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o700


def _calls(name_of_call: set):
    for source in sorted(SOURCES.rglob("*.py")):
        relative = source.relative_to(SOURCES).as_posix()
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) in name_of_call:
                yield relative, node


@pytest.mark.unit
def test_no_source_file_but_the_helper_asks_mkdir_for_a_mode():
    asked = ["%s:%d" % (relative, node.lineno) for relative, node in _calls({"mkdir", "makedirs"}) if relative != "_user_dirs.py"
             and (any(k.arg == "mode" for k in node.keywords) or any(isinstance(a, ast.Constant) and a.value == 0o700 for a in node.args))]

    assert asked == [], "use invisible_core._user_dirs.make_user_dir: %s" % asked


@pytest.mark.unit
def test_mkdtemp_makes_only_directories_that_end_with_their_process():
    elsewhere = ["%s:%d" % (relative, node.lineno) for relative, node in _calls({"mkdtemp"}) if relative not in ENDS_WITH_ITS_PROCESS]

    assert elsewhere == [], "what stays on disk is made with invisible_core._user_dirs.new_kept_dir: %s" % elsewhere


@pytest.mark.integration
def test_a_geoip_database_this_user_cannot_read_is_downloaded_beside_it(tmp_path, monkeypatch, closed_to_this_user):
    tag = "2026.12.23"
    named = tmp_path / "geoip" / tag
    named.mkdir(parents=True)
    (named / GEOIP_MMDB_NAME).write_bytes(b"what an administrator terminal left")
    closed_to_this_user(named)
    monkeypatch.setattr(_geoip_db, "_geoip_root", lambda: tmp_path / "geoip")
    monkeypatch.setattr(_geoip_db, "release_asset_urls", lambda *args: ["a source"])
    asked = []
    monkeypatch.setattr(_geoip_db, "_download_file", lambda sources, archive, attempts: asked.append(Path(archive).write_bytes(b"archive")))
    monkeypatch.setattr(_geoip_db, "_extract", lambda archive, into: (Path(into) / GEOIP_MMDB_NAME).write_bytes(b"the database"))
    monkeypatch.setattr(_geoip_db, "_check_readable", lambda mmdb: None)

    try:
        got = _geoip_db._download_geoip_tag(tag, attempts=1)
    except PermissionError as error:    # the closed directory is taken for the database
        got = error

    assert got == tmp_path / "geoip" / (tag + "-2") / GEOIP_MMDB_NAME and got.read_bytes() == b"the database"
    assert _geoip_db._cached_geoip_mmdb() == got
    assert _geoip_db._download_geoip_tag(tag, attempts=1) == got and len(asked) == 1
