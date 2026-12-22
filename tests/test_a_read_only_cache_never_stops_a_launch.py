"""A cache that cannot be written never stops a launch.

A container often runs with its root read-only: the image was prepared with `fetch`, and only the temporary directory takes writes. The official Firefox starts there; the launch
failed on `cache/geoip` with "Read-only file system". The copy in the cache is used as it is, and what has to be written goes under the temporary directory.
"""
from __future__ import annotations

import tempfile
import zipfile

import pytest

import invisible_core._geoip_db as dl
from invisible_core import launch
from _tiny_mmdb import tiny_mmdb

TAG = "2026.10.14"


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


@pytest.mark.unit
def test_a_copy_in_a_read_only_cache_is_used_and_nothing_is_asked(tmp_path, monkeypatch, temporary):
    cache = tmp_path / "cache"
    monkeypatch.setenv("INVISIBLE_PLAYWRIGHT_CACHE_DIR", str(cache))
    copy = cache / "geoip" / TAG / dl.GEOIP_MMDB_NAME
    copy.parent.mkdir(parents=True)
    copy.write_bytes(tiny_mmdb())
    # Read-only for every user, root included, is a property of the mount: said here, not made.
    monkeypatch.setattr(dl._asset, "can_write", lambda root: cache not in root.parents)

    def _asked():
        raise AssertionError("a read-only copy was checked for a newer one")

    monkeypatch.setattr(dl, "_resolve_latest_geoip_tag", _asked)

    assert dl.ensure_geoip_mmdb() == copy


@pytest.mark.unit
def test_the_font_manifest_of_a_read_only_cache_goes_under_the_temporary_directory(tmp_path, monkeypatch, temporary):
    _unwritable_cache(tmp_path, monkeypatch)

    path = launch.cached_font_manifest_path("Arial\n")

    assert temporary in path.parents
    assert path.read_bytes() == b"Arial\n"
