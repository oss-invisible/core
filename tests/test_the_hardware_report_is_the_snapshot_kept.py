"""`fetch` of the hardware tables checks the snapshot kept; it does not rewrite it with whatever the report serves (#419).

The tables carry the sha256 of sources/mozilla-hardware-report.json, so the file keeps its bytes while the report and
the week are the ones kept, and only `--update` keeps another. The reports here are files in a temporary folder: no
case touches the network.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "tables" / "mozilla_hardware.py"
WEEK, OTHER_WEEK = "2026-11-30", "2026-12-07"


def _module(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("_tables_mozilla_hardware_kept", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "EXTRACT", tmp_path / "kept.json")
    return module


def _report(tmp_path, name, share):
    path = tmp_path / name
    path.write_bytes(json.dumps([{"date": WEEK, "gpuVendor_Intel": share}, {"date": OTHER_WEEK, "gpuVendor_Intel": share}
                                 ]).encode())
    return str(path)


def _kept(module, tmp_path):
    """The snapshot of a first report, with a date of keeping that today's fetch would change."""
    module.fetch(WEEK, _report(tmp_path, "first.json", 0.5))
    text = module.EXTRACT.read_text(encoding="utf-8")
    kept_on = json.loads(text)["_meta"]["kept on"]
    module.EXTRACT.write_bytes(text.replace(kept_on, "2026-01-01").encode())
    return module.EXTRACT.read_bytes()


def test_the_first_fetch_keeps_the_snapshot_with_the_sha256_of_the_report(tmp_path, monkeypatch):
    """Known-bad: a kept file that records the sha256 of anything but the bytes of the report."""
    module = _module(tmp_path, monkeypatch)
    report = _report(tmp_path, "first.json", 0.5)
    module.fetch(WEEK, report)
    kept = json.loads(module.EXTRACT.read_text(encoding="utf-8"))
    assert kept["_meta"]["sha256 of the report"] == hashlib.sha256(Path(report).read_bytes()).hexdigest()
    assert kept["_meta"]["week"] == WEEK
    assert kept["figures"] == {"gpuVendor_Intel": 0.5}


def test_the_same_report_and_week_leave_the_snapshot_kept_as_it_is(tmp_path, monkeypatch):
    """Known-bad: fetch rewriting the kept file every time, so its bytes (and the sha256 the tables carry) change."""
    module = _module(tmp_path, monkeypatch)
    before = _kept(module, tmp_path)
    module.fetch(WEEK, _report(tmp_path, "again.json", 0.5))
    assert module.EXTRACT.read_bytes() == before


def test_a_report_with_other_bytes_than_the_snapshot_kept_is_refused_without_update(tmp_path, monkeypatch):
    """Known-bad: fetch rewriting the kept snapshot with whatever the report serves, so a changed source goes unseen."""
    module = _module(tmp_path, monkeypatch)
    before = _kept(module, tmp_path)
    with pytest.raises(SystemExit, match="--update"):
        module.fetch(WEEK, _report(tmp_path, "changed.json", 0.6))
    assert module.EXTRACT.read_bytes() == before


def test_another_week_than_the_snapshot_kept_is_refused_without_update(tmp_path, monkeypatch):
    """Known-bad: fetch keeping the figures of another week than the one the tables were written from."""
    module = _module(tmp_path, monkeypatch)
    before = _kept(module, tmp_path)
    with pytest.raises(SystemExit, match="--update"):
        module.fetch(OTHER_WEEK, _report(tmp_path, "first.json", 0.5))
    assert module.EXTRACT.read_bytes() == before


def test_update_keeps_the_snapshot_of_the_changed_report(tmp_path, monkeypatch):
    """Known-bad: an update that keeps the old snapshot, or records the sha256 of the old report."""
    module = _module(tmp_path, monkeypatch)
    _kept(module, tmp_path)
    changed = _report(tmp_path, "changed.json", 0.6)
    module.fetch(WEEK, changed, update=True)
    kept = json.loads(module.EXTRACT.read_text(encoding="utf-8"))
    assert kept["_meta"]["sha256 of the report"] == hashlib.sha256(Path(changed).read_bytes()).hexdigest()
    assert kept["figures"] == {"gpuVendor_Intel": 0.6}
