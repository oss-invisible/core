"""Every table of the generator is what its script writes from its pinned source, byte for byte (#419).

A table edited by hand, a source changed without its tables written again, or a script that writes otherwise than its
tables say, fails here, on every system: the scripts write LF line ends, and git converts neither the tables nor the
sources (.gitattributes). mozilla_hardware.py and processor_threads.py
read files of the repository and run into a temporary folder. from_the_tables_of_main.py reads a commit of main, which
a shallow clone does not have: its tables are checked where the commit is there.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from invisible_core._fpforge.profile import _TABLES

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "invisible_core" / "_fpforge" / "data"
SCRIPTS = ROOT / "scripts" / "tables"


def _script(name):
    spec = importlib.util.spec_from_file_location(f"_tables_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _same(written: Path, kept: Path) -> None:
    assert written.read_bytes() == kept.read_bytes(), f"{kept.name} is not what its script writes"


@pytest.mark.parametrize("script, tables", [("mozilla_hardware", ("gpu_personas", "gpu_devices")),
                                            ("processor_threads", ("threads",))])
def test_a_table_is_what_its_script_writes(tmp_path, script, tables):
    """Known-bad: a weight of gpu_devices.json changed by hand, or the processors file changed without threads.json."""
    _script(script).write(tmp_path)
    for name in tables:
        _same(tmp_path / f"{name}.json", DATA / f"{name}.json")


def test_the_tables_of_main_are_what_their_script_writes(tmp_path, monkeypatch):
    main = _script("from_the_tables_of_main")
    there = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{main.COMMIT}^{{commit}}"],
                           capture_output=True).returncode == 0
    if not there:
        pytest.skip(f"commit {main.COMMIT} of main is not in this clone")
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "SOURCES", tmp_path)
    for step in ("render_noise_seeds", "screens", "threads", "media_enumeration", "browsing_history"):
        getattr(main, step)()
    for written in tmp_path.iterdir():
        kept = (SCRIPTS / "sources" if written.name == "windows-threads-of-main.json" else DATA) / written.name
        _same(written, kept)


def test_every_table_names_its_script_and_the_script_writes_it():
    """Known-bad: a table whose _meta names a script that is gone, or another script than the one that writes it."""
    for name, table in _TABLES.items():
        script = ROOT / table.meta["script"]
        assert script.is_file(), (name, table.meta["script"])
        assert f'"{name}"' in script.read_text(encoding="utf-8") or f"{name}.json" in script.read_text(
            encoding="utf-8"), (name, table.meta["script"])


def test_the_sources_and_the_tables_have_lf_line_ends_in_every_checkout():
    """A table names the sha256 of its source, so the bytes are the same everywhere: LF as written, and no conversion
    by git (.gitattributes). Known-bad: a Windows checkout with core.autocrlf, which rewrote both with CRLF."""
    for path in sorted((SCRIPTS / "sources").glob("*.json")) + sorted(DATA.glob("*.json")):
        assert b"\r\n" not in path.read_bytes(), path.name
        json.loads(path.read_text(encoding="utf-8"))
    rules = [line.split() for line in (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    for folder in ("src/invisible_core/_fpforge/data/**", "scripts/tables/sources/**"):
        assert [folder, "-text"] in rules, folder
