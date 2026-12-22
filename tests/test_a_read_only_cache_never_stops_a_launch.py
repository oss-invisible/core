"""A cache that cannot be written never stops a launch.

A container often runs with its root read-only: the image was prepared with `fetch`, and only the temporary directory takes writes. The official Firefox starts there; the launch
failed on `cache/geoip` with "Read-only file system". What has to be written goes under the temporary directory: a newer database is still asked for when the check is due, and the newer date
of the two places wins; with no network or no room the copy in the cache is used.
"""
from __future__ import annotations

import errno
import tempfile
import zipfile

import pytest
import requests

import invisible_core._geoip_db as dl
from invisible_core import launch
from _tiny_mmdb import tiny_mmdb

TAG = "2026.10.14"
NEWER = "2026.10.21"


@pytest.fixture
def temporary(tmp_path, monkeypatch):
    """The system's temporary directory, moved under the test's."""
    where = tmp_path / "tmp"
    where.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(where))
    monkeypatch.delenv("STEALTHFOX_GEOIP_MMDB", raising=False)
    monkeypatch.setattr(dl, "_CHECKED_THIS_PROCESS", False)
    monkeypatch.setattr(dl, "release_asset_urls", lambda owner, repo, tag, name, direct: [direct])
    return where


def _unwritable_cache(tmp_path, monkeypatch):
    """A cache nothing can be made in, on every system and as every user: its path is a file."""
    cache = tmp_path / "cache"
    cache.write_bytes(b"")
    monkeypatch.setenv("INVISIBLE_PLAYWRIGHT_CACHE_DIR", str(cache))


@pytest.mark.unit
def test_with_no_copy_the_database_is_downloaded_under_the_temporary_directory(tmp_path, monkeypatch, temporary):
    _unwritable_cache(tmp_path, monkeypatch)

    def _download(url, dst, *args, **kwargs):
        with zipfile.ZipFile(dst, "w") as archive:
            archive.writestr(dl.GEOIP_MMDB_NAME, tiny_mmdb())

    monkeypatch.setattr(dl, "_download_file", _download)
    monkeypatch.setattr(dl, "_resolve_latest_geoip_tag", lambda: TAG)

    path = dl.ensure_geoip_mmdb()

    assert temporary in path.parents
    assert path.read_bytes() == tiny_mmdb()


def _read_only_cache_with_a_copy(tmp_path, monkeypatch):
    """A cache holding the database of `TAG` that takes no write, as a prepared image mounted read-only."""
    cache = tmp_path / "cache"
    monkeypatch.setenv("INVISIBLE_PLAYWRIGHT_CACHE_DIR", str(cache))
    copy = cache / "geoip" / TAG / dl.GEOIP_MMDB_NAME
    copy.parent.mkdir(parents=True)
    copy.write_bytes(tiny_mmdb())
    # Read-only for every user, root included, is a property of the mount: said here, not made.
    monkeypatch.setattr(dl._asset, "can_write", lambda root: cache not in root.parents)
    return copy


def _published(url, dst, *args, **kwargs):
    with zipfile.ZipFile(dst, "w") as archive:
        archive.writestr(dl.GEOIP_MMDB_NAME, tiny_mmdb())


@pytest.mark.unit
def test_a_newer_database_lands_in_the_temporary_directory_and_wins_over_the_read_only_copy(tmp_path, monkeypatch, temporary):
    copy = _read_only_cache_with_a_copy(tmp_path, monkeypatch)
    monkeypatch.setattr(dl, "_download_file", _published)
    monkeypatch.setattr(dl, "_resolve_latest_geoip_tag", lambda: NEWER)

    path = dl.ensure_geoip_mmdb()

    assert temporary in path.parents and path.parent.name == NEWER
    assert dl.geoip_mmdb_path() == path
    assert copy.is_file()


@pytest.mark.unit
def test_a_download_that_fails_leaves_the_read_only_copy_in_use(tmp_path, monkeypatch, temporary):
    copy = _read_only_cache_with_a_copy(tmp_path, monkeypatch)

    def _unreachable(*args, **kwargs):
        raise requests.ConnectionError("no network")

    monkeypatch.setattr(dl, "_download_file", _unreachable)
    monkeypatch.setattr(dl, "_resolve_latest_geoip_tag", lambda: NEWER)

    assert dl.ensure_geoip_mmdb() == copy


@pytest.mark.unit
def test_no_room_left_for_a_newer_database_leaves_the_read_only_copy_in_use(tmp_path, monkeypatch, temporary):
    copy = _read_only_cache_with_a_copy(tmp_path, monkeypatch)

    def _full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(dl, "_resolve_latest_geoip_tag", lambda: NEWER)
    monkeypatch.setattr(dl, "_download_file", _full)
    assert dl.ensure_geoip_mmdb() == copy

    # Not even the directory under the temporary one can be made.
    monkeypatch.setattr(dl, "_CHECKED_THIS_PROCESS", False)
    monkeypatch.setattr(dl._asset, "writable_root", _full)
    assert dl.ensure_geoip_mmdb() == copy


@pytest.mark.unit
def test_the_font_manifest_of_a_read_only_cache_goes_under_the_temporary_directory(tmp_path, monkeypatch, temporary):
    _unwritable_cache(tmp_path, monkeypatch)

    path = launch.cached_font_manifest_path("Arial\n")

    assert temporary in path.parents
    assert path.read_bytes() == b"Arial\n"
